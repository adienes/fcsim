"""Statistical engine for Commander playtesting: Plackett-Luce, mSPRT, Plackett-Burman, Latin-Square, and stratified attribution."""

from __future__ import annotations

import math
from collections import Counter


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _two_sided_normal_p(z: float) -> float:
    return max(0.0, min(1.0, 2.0 * (1.0 - _normal_cdf(abs(z)))))


# ---------------------------------------------------------------------------
# Placement / Finish-Order / Borda / Plackett-Luce
# ---------------------------------------------------------------------------


def extract_finish_order(game: dict) -> list[list[str]]:
    """Extract 1st-to-last tie groups from a game result dict.

    Uses ``stats.finish_order`` when emitted by ``GameTracker``, and otherwise reconstructs
    exact tie groups from ``winner``, ``is_draw``, and per-seat elimination telemetry so older
    ``result.json`` files work seamlessly.
    """
    stats = game.get("stats") or {}
    fo = stats.get("finish_order")
    if isinstance(fo, list) and fo and all(isinstance(g, list) and g for g in fo):
        return [[str(name) for name in g] for g in fo]

    seats = stats.get("seats") or []
    if not seats:
        return []

    winner = game.get("winner")
    is_draw = bool(game.get("is_draw")) or winner is None

    winners: list[str] = []
    other_survivors: list[str] = []
    elim_buckets: dict[tuple[int, int, int], list[str]] = {}

    for s in seats:
        name = str(s["name"])
        elim_order = int(s.get("eliminated_order") or 0)
        elim_turn = int(s.get("eliminated_turn") or 0)
        elim_round = int(s.get("eliminated_round") or 0)
        alive = s.get("alive")
        if alive is None:
            alive = elim_round == 0 and elim_order == 0

        if not is_draw and winner == name:
            winners.append(name)
        elif alive and elim_order == 0 and elim_round == 0:
            other_survivors.append(name)
        else:
            key = (elim_order, elim_turn, elim_round)
            elim_buckets.setdefault(key, []).append(name)

    groups: list[list[str]] = []
    if winners:
        groups.append(winners)
    if other_survivors:
        groups.append(other_survivors)
    for key in sorted(elim_buckets, reverse=True):
        groups.append(elim_buckets[key])
    return groups


def finish_ranks(finish_order: list[list[str]]) -> dict[str, float]:
    """Map each player name to their 1-based fractional/midrank (1.0 = 1st, 4.0 = 4th)."""
    ranks: dict[str, float] = {}
    pos = 1
    for group in finish_order:
        avg_rank = pos + (len(group) - 1) / 2.0
        for name in group:
            ranks[name] = avg_rank
        pos += len(group)
    return ranks


def borda_scores(finish_order: list[list[str]]) -> dict[str, float]:
    """Normalized Borda placement score in [0.0, 1.0]: 1st=1.0, 2nd=2/3, 3rd=1/3, 4th=0.0 (averaged on ties)."""
    n = sum(len(g) for g in finish_order)
    if n == 0:
        return {}
    if n == 1:
        return {finish_order[0][0]: 0.5}
    ranks = finish_ranks(finish_order)
    return {name: (n - rank) / (n - 1.0) for name, rank in ranks.items()}


def fit_plackett_luce(
    rankings: list[list[list[str]]],
    *,
    max_iter: int = 300,
    tol: float = 1e-8,
    prior: float = 0.01,
) -> dict[str, dict]:
    """Fit Plackett-Luce strength parameters from full 1st..Nth tie-group rankings via Hunter's MM algorithm.

    Uses Petroni-Breslow tie handling and a small symmetric Bradley-Terry prior ``prior`` against unit worth
    so 0%-win or 100%-win decks remain finite and well-conditioned.

    Returns per-player dict with ``log_worth`` (sum-to-zero), ``worth``, ``se``, ``elo``, and ``implied_win_prob_4p``.
    """
    players_set: list[str] = []
    seen: set[str] = set()
    for r in rankings:
        for group in r:
            for name in group:
                if name not in seen:
                    seen.add(name)
                    players_set.append(name)

    m = len(players_set)
    if m == 0:
        return {}
    if m == 1:
        name = players_set[0]
        return {
            name: {
                "log_worth": 0.0,
                "worth": 1.0,
                "se": 0.0,
                "elo": 1500.0,
                "implied_win_prob_4p": 0.25,
            }
        }

    idx = {name: i for i, name in enumerate(players_set)}

    # Pre-encode rankings into stages: (group_indices, remaining_indices)
    stages: list[tuple[list[int], list[int]]] = []
    wins = [0.0] * m
    for r in rankings:
        non_empty = [[idx[name] for name in g if name in idx] for g in r]
        non_empty = [g for g in non_empty if g]
        if len(non_empty) < 2:
            continue
        remaining: list[int] = [i for g in non_empty for i in g]
        offset = 0
        # All stages except the final (last-place) group contribute to the Plackett-Luce likelihood
        for g in non_empty[:-1]:
            risk = remaining[offset:]
            stages.append((g, risk))
            for i in g:
                wins[i] += 1.0
            offset += len(g)

    gamma = [1.0] * m
    if stages:
        for _ in range(max_iter):
            denom = [0.0] * m
            for g, risk in stages:
                s = sum(gamma[j] for j in risk)
                if s <= 0.0:
                    continue
                weight = len(g) / s
                for j in risk:
                    denom[j] += weight

            new_gamma = [1.0] * m
            for i in range(m):
                num_i = wins[i] + prior
                den_i = denom[i] + (2.0 * prior) / (gamma[i] + 1.0)
                new_gamma[i] = num_i / den_i if den_i > 0.0 else 1.0

            # Normalize geometric mean of gamma to 1.0 (sum of log-worth = 0)
            mean_log = sum(math.log(max(g, 1e-300)) for g in new_gamma) / m
            scale = math.exp(-mean_log)
            new_gamma = [g * scale for g in new_gamma]

            max_diff = max(abs(math.log(new_gamma[i]) - math.log(gamma[i])) for i in range(m))
            gamma = new_gamma
            if max_diff < tol:
                break

    # Observed Fisher information diagonal for approximate SE of theta_i = log(gamma_i)
    fisher_diag = [(2.0 * prior * gamma[i]) / ((1.0 + gamma[i]) ** 2) for i in range(m)]
    for g, risk in stages:
        s = sum(gamma[j] for j in risk)
        if s <= 0.0:
            continue
        k = len(g)
        s2 = s * s
        for j in risk:
            fisher_diag[j] += k * gamma[j] * (s - gamma[j]) / s2

    sum_gamma = sum(gamma)
    elo_scale = 400.0 / math.log(10.0)
    out: dict[str, dict] = {}
    for i, name in enumerate(players_set):
        theta = math.log(max(gamma[i], 1e-300))
        se = 1.0 / math.sqrt(max(fisher_diag[i], 1e-9))
        avg_other = (sum_gamma - gamma[i]) / (m - 1) if m > 1 else 1.0
        implied_4p = gamma[i] / (gamma[i] + 3.0 * avg_other) if (gamma[i] + 3.0 * avg_other) > 0 else 0.25
        out[name] = {
            "log_worth": round(theta, 4),
            "worth": round(gamma[i], 4),
            "se": round(se, 4),
            "elo": round(1500.0 + elo_scale * theta, 1),
            "implied_win_prob_4p": round(implied_4p, 4),
        }
    return out


# ---------------------------------------------------------------------------
# Sequential Testing: mSPRT (Always-Valid) & Fishtest-style Trinomial SPRT
# ---------------------------------------------------------------------------


def msprt_paired(
    diffs: list[float],
    *,
    alpha: float = 0.05,
    tau: float = 0.15,
    mu0: float = 0.0,
    min_n: int = 10,
    prior_var: float = 0.25,
    prior_df: float = 2.0,
    futility_margin: float | None = None,
) -> dict:
    """Always-valid mixture Sequential Probability Ratio Test (mSPRT) for paired differences.

    Suitable for paired win/loss/draw differences ``d_i in {-1, 0, +1}``, paired Borda placement
    differences ``d_i in [-1, 1]``, or Branch-at-Draw counterfactual differences.

    Uses a normal mixing distribution ``N(0, tau^2)`` with stabilized empirical variance
    ``((n-1)*s^2 + prior_df*prior_var) / ((n-1) + prior_df)`` so small samples or zero-variance
    streaks never divide by zero or explode the e-value.
    """
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must be in (0, 1)")
    if tau <= 0.0:
        raise ValueError("tau must be > 0")

    n = len(diffs)
    nonzero = sum(1 for d in diffs if abs(d - mu0) > 1e-12)
    if n == 0:
        return {
            "n": 0,
            "nonzero_pairs": 0,
            "mean": 0.0,
            "se": 0.0,
            "e_value": 1.0,
            "max_e_value": 1.0,
            "always_valid_p": 1.0,
            "ci_low": -1.0,
            "ci_high": 1.0,
            "alpha": alpha,
            "tau": tau,
            "mu0": mu0,
            "decision": "continue",
        }

    tau2 = tau * tau
    log_inv_alpha = math.log(1.0 / alpha)

    # Track running prefix mSPRT via Welford's online algorithm for a monotone always-valid p-value
    mean_k = 0.0
    m2_k = 0.0
    max_log_lambda = 0.0
    last_log_lambda = 0.0
    sigma2_n = prior_var

    for k, x in enumerate(diffs, start=1):
        delta = x - mean_k
        mean_k += delta / k
        m2_k += delta * (x - mean_k)
        s2_k = m2_k / (k - 1) if k > 1 else prior_var
        sigma2_k = ((k - 1) * s2_k + prior_df * prior_var) / ((k - 1) + prior_df)
        sigma2_k = max(sigma2_k, 1e-6)
        sigma2_n = sigma2_k

        if k >= min_n:
            denom = sigma2_k + k * tau2
            log_lam = 0.5 * math.log(sigma2_k / denom) + (k * k * tau2 * ((mean_k - mu0) ** 2)) / (
                2.0 * sigma2_k * denom
            )
            last_log_lambda = log_lam
            if log_lam > max_log_lambda:
                max_log_lambda = log_lam

    e_value = math.exp(min(last_log_lambda, 700.0)) if n >= min_n else 1.0
    max_e_value = math.exp(min(max_log_lambda, 700.0))
    always_valid_p = min(1.0, 1.0 / max_e_value) if max_e_value > 0.0 else 1.0

    # Always-valid (1 - alpha) confidence sequence radius at n
    denom_n = sigma2_n + n * tau2
    rad_sq = (
        (sigma2_n * denom_n)
        / (n * n * tau2)
        * (2.0 * log_inv_alpha + math.log(denom_n / sigma2_n))
    )
    radius = math.sqrt(max(0.0, rad_sq))
    ci_low = mean_k - radius
    ci_high = mean_k + radius
    se = math.sqrt(sigma2_n / n)

    if n < min_n:
        decision = "continue"
    elif always_valid_p <= alpha:
        decision = "reject_h0"
    elif futility_margin is not None and ci_high < mu0 + futility_margin:
        decision = "futility"
    else:
        decision = "continue"

    return {
        "n": n,
        "nonzero_pairs": nonzero,
        "mean": round(mean_k, 6),
        "se": round(se, 6),
        "e_value": round(e_value, 4),
        "max_e_value": round(max_e_value, 4),
        "always_valid_p": round(always_valid_p, 6),
        "ci_low": round(ci_low, 6),
        "ci_high": round(ci_high, 6),
        "alpha": alpha,
        "tau": tau,
        "mu0": mu0,
        "decision": decision,
    }


def sprt_trinomial(
    wins: int,
    draws: int,
    losses: int,
    *,
    score0: float = 0.50,
    score1: float = 0.55,
    alpha: float = 0.05,
    beta: float = 0.05,
) -> dict:
    """Fishtest-style trinomial SPRT for paired win/draw/loss counts.

    Tests ``H0: E[score] = score0`` vs ``H1: E[score] = score1`` where ``score = (wins + 0.5*draws) / N``
    using the exact trinomial maximum-likelihood variance model (equivalent to Fishtest's normalized LLR).
    """
    if not (0.0 < score0 < score1 < 1.0):
        raise ValueError("Require 0 < score0 < score1 < 1")
    if not (0.0 < alpha < 1.0 and 0.0 < beta < 1.0):
        raise ValueError("alpha and beta must be in (0, 1)")

    n = wins + draws + losses
    upper = math.log((1.0 - beta) / alpha)
    lower = math.log(beta / (1.0 - alpha))

    if n == 0:
        return {
            "n": 0,
            "wins": 0,
            "draws": 0,
            "losses": 0,
            "score": 0.5,
            "llr": 0.0,
            "lower_bound": round(lower, 4),
            "upper_bound": round(upper, 4),
            "decision": "continue",
        }

    # Regularize slightly to avoid degenerate 0-variance when all observations are draws
    w_p = (wins + 0.5) / (n + 1.5)
    d_p = (draws + 0.5) / (n + 1.5)
    l_p = (losses + 0.5) / (n + 1.5)
    mu = w_p + 0.5 * d_p
    var = w_p * ((1.0 - mu) ** 2) + d_p * ((0.5 - mu) ** 2) + l_p * ((0.0 - mu) ** 2)
    var = max(var, 1e-6)

    obs_score = (wins + 0.5 * draws) / n
    # Log-likelihood ratio of Gaussian-approximated trinomial mean under H1 vs H0
    llr = n * (score1 - score0) * (obs_score - 0.5 * (score0 + score1)) / var

    if llr >= upper:
        decision = "accept_h1"
    elif llr <= lower:
        decision = "accept_h0"
    else:
        decision = "continue"

    return {
        "n": n,
        "wins": wins,
        "draws": draws,
        "losses": losses,
        "score": round(obs_score, 6),
        "llr": round(llr, 4),
        "lower_bound": round(lower, 4),
        "upper_bound": round(upper, 4),
        "decision": decision,
    }


# ---------------------------------------------------------------------------
# Plackett-Burman Orthogonal Screening Design & Analysis
# ---------------------------------------------------------------------------

_PB_GENERATORS: dict[int, list[int]] = {
    8: [1, 1, 1, -1, 1, -1, -1],
    12: [1, 1, -1, 1, 1, 1, -1, -1, -1, 1, -1],
    20: [1, 1, -1, -1, 1, 1, 1, 1, -1, 1, -1, 1, -1, -1, -1, -1, 1, 1, -1],
}


def _hadamard_matrix(order: int) -> list[list[int]]:
    """Sylvester Hadamard matrix of power-of-two order (first column is all +1)."""
    h = [[1]]
    while len(h) < order:
        h = [row + row for row in h] + [row + [-v for v in row] for row in h]
    return h


def _pb_matrix(n_runs: int) -> list[list[int]]:
    """Return an ``n_runs x (n_runs - 1)`` orthogonal {-1, +1} Plackett-Burman design matrix."""
    if n_runs == 16:
        h = _hadamard_matrix(16)
        return [row[1:] for row in h]
    if n_runs not in _PB_GENERATORS:
        raise ValueError(f"Unsupported Plackett-Burman size {n_runs}; choose from 8, 12, 16, 20.")
    gen = _PB_GENERATORS[n_runs]
    k = n_runs - 1
    rows: list[list[int]] = []
    for shift in range(k):
        # Cyclic right-shift by `shift`
        row = [gen[(j - shift) % k] for j in range(k)]
        rows.append(row)
    rows.append([-1] * k)
    return rows


def plackett_burman_design(
    swaps: list[tuple[str, str]],
    *,
    foldover: bool = False,
) -> dict:
    """Generate a Plackett-Burman orthogonal screening design for 1..19 candidate swaps.

    Each row in ``runs`` specifies which swaps are active (``+1`` -> use ``in`` card;
    ``-1`` -> keep base ``out`` card). Optional ``foldover=True`` appends the negated design
    to de-alias main effects from all 2-factor interactions.
    """
    k = len(swaps)
    if k == 0:
        raise ValueError("Provide at least 1 swap for Plackett-Burman screening.")
    if k > 19:
        raise ValueError(f"Plackett-Burman supports up to 19 swaps at once (got {k}).")

    for size in (8, 12, 16, 20):
        if k <= size - 1:
            n_base = size
            break
    else:  # pragma: no cover
        raise ValueError("Unreachable")

    full_matrix = _pb_matrix(n_base)
    if foldover:
        full_matrix = full_matrix + [[-v for v in row] for row in full_matrix]

    n_runs = len(full_matrix)
    n_cols = n_base - 1
    runs = []
    for r_idx, row in enumerate(full_matrix):
        active_swaps = [
            {"index": j, "out": swaps[j][0], "in": swaps[j][1]}
            for j in range(k)
            if row[j] == 1
        ]
        runs.append(
            {
                "run_id": r_idx,
                "levels": row[:k],
                "all_levels": row,
                "active_swaps": active_swaps,
            }
        )

    return {
        "n_runs": n_runs,
        "n_factors": k,
        "n_dummy_columns": n_cols - k,
        "foldover": foldover,
        "swaps": [{"index": j, "out": a, "in": b} for j, (a, b) in enumerate(swaps)],
        "runs": runs,
    }


def analyze_plackett_burman(design: dict, outcomes: list[float] | list[list[float]]) -> dict:
    """Analyze outcomes from a Plackett-Burman screening design.

    ``outcomes`` may be either one scalar metric per run (e.g. winrate or mean Borda score)
    or a list of per-game replicate outcomes for each run. When replicates are supplied,
    uses exact pooled replicate variance; otherwise uses unassigned dummy columns (if >= 2)
    or Lenth's Pseudo Standard Error (PSE).
    """
    runs = design["runs"]
    n_runs = len(runs)
    if len(outcomes) != n_runs:
        raise ValueError(f"Expected {n_runs} run outcomes, got {len(outcomes)}.")

    replicated = isinstance(outcomes[0], (list, tuple))
    if replicated:
        rep_lists = [list(map(float, row)) for row in outcomes]  # type: ignore[arg-type]
        if any(len(r) == 0 for r in rep_lists):
            raise ValueError("Every run must have at least one replicate outcome.")
        means = [sum(r) / len(r) for r in rep_lists]
        # Variance of each run mean: s_i^2 / m_i
        run_mean_vars = [
            (sum((x - m) ** 2 for x in r) / (len(r) - 1)) / len(r) if len(r) > 1 else 0.0
            for r, m in zip(rep_lists, means, strict=True)
        ]
        se_from_reps = math.sqrt(4.0 * sum(run_mean_vars) / (n_runs * n_runs))
    else:
        means = [float(x) for x in outcomes]  # type: ignore[arg-type]
        se_from_reps = None

    k = design["n_factors"]
    n_cols = len(runs[0]["all_levels"])

    # Contrast effect for every column j: mean(y | x_j = +1) - mean(y | x_j = -1) = (2/N) * sum(x_ij * y_i)
    all_effects = [
        (2.0 / n_runs) * sum(runs[i]["all_levels"][j] * means[i] for i in range(n_runs))
        for j in range(n_cols)
    ]

    dummy_effects = all_effects[k:]
    if se_from_reps is not None and se_from_reps > 0.0:
        se = se_from_reps
        se_method = "replicates"
    elif len(dummy_effects) >= 2:
        se = math.sqrt(sum(e * e for e in dummy_effects) / len(dummy_effects))
        se_method = "dummy_columns"
    else:
        # Lenth's PSE on all contrast effects
        abs_eff = sorted(abs(e) for e in all_effects)
        mid = len(abs_eff) // 2
        med = abs_eff[mid] if len(abs_eff) % 2 == 1 else 0.5 * (abs_eff[mid - 1] + abs_eff[mid])
        s0 = 1.5 * med
        trimmed = [e for e in abs_eff if e < 2.5 * s0]
        if trimmed:
            tmid = len(trimmed) // 2
            tmed = trimmed[tmid] if len(trimmed) % 2 == 1 else 0.5 * (trimmed[tmid - 1] + trimmed[tmid])
            se = 1.5 * tmed
        else:
            se = s0
        se_method = "lenth_pse"

    grand_mean = sum(means) / n_runs
    factor_rows = []
    for j in range(k):
        eff = all_effects[j]
        t_stat = eff / se if se > 1e-12 else (math.copysign(float("inf"), eff) if abs(eff) > 1e-12 else 0.0)
        p_val = _two_sided_normal_p(t_stat) if math.isfinite(t_stat) else 0.0
        sw = design["swaps"][j]
        factor_rows.append(
            {
                "index": j,
                "out": sw["out"],
                "in": sw["in"],
                "effect": round(eff, 6),
                "se": round(se, 6),
                "t_stat": round(t_stat, 4) if math.isfinite(t_stat) else None,
                "p_value": round(p_val, 6),
            }
        )

    factor_rows.sort(key=lambda r: -r["effect"])
    return {
        "grand_mean": round(grand_mean, 6),
        "n_runs": n_runs,
        "se": round(se, 6),
        "se_method": se_method,
        "factors": factor_rows,
    }


# ---------------------------------------------------------------------------
# 4-Seat Latin-Square Seat-Rotation Schedule & CRN Slot Alignment
# ---------------------------------------------------------------------------

_WILLIAMS_LATIN_4 = (
    (0, 1, 2, 3),
    (1, 3, 0, 2),
    (2, 0, 3, 1),
    (3, 2, 1, 0),
)


def latin_square_schedule(n_seats: int, seeds: list[int]) -> list[dict]:
    """Generate a seat-balanced Latin-Square schedule across pod seeds.

    For 4-player Commander pods, uses the balanced Williams Latin square so each deck occupies
    every seat ``0..3`` exactly once AND immediately follows every other deck in turn order
    exactly once per pod seed.
    """
    if n_seats < 2:
        raise ValueError("n_seats must be >= 2")
    if n_seats == 4:
        square = [list(row) for row in _WILLIAMS_LATIN_4]
    else:
        square = [[(r + c) % n_seats for c in range(n_seats)] for r in range(n_seats)]

    schedule: list[dict] = []
    game_num = 0
    for block_idx, seed in enumerate(seeds):
        for rot_idx, order in enumerate(square):
            game_num += 1
            schedule.append(
                {
                    "game_num": game_num,
                    "block_idx": block_idx,
                    "rotation": rot_idx,
                    "seed": seed,
                    "seat_order": list(order),
                }
            )
    return schedule


def align_deck_slots(base_main: list[dict], variant_main: list[dict]) -> tuple[list[dict], list[dict]]:
    """Align two deck main-card lists into slot-matched 1-qty entries for CRN synchronization.

    Every card shared between ``base_main`` and ``variant_main`` is placed at the exact same slot
    index in both decks, and each swapped-in card is placed at the exact slot index of its
    corresponding swapped-out card.
    """
    def expand(entries: list[dict]) -> list[str]:
        out: list[str] = []
        for e in entries:
            name = e["name"] if isinstance(e, dict) else str(e)
            qty = int(e.get("qty", 1)) if isinstance(e, dict) else 1
            out.extend([name] * qty)
        return out

    base_cards = expand(base_main)
    var_cards = expand(variant_main)

    base_counts = Counter(base_cards)
    var_counts = Counter(var_cards)

    # Preserve base order for common cards; pair removed slots with added cards in order
    removed_slots: list[int] = []
    common_left = base_counts & var_counts
    aligned_base: list[str] = []
    aligned_var: list[str] = []

    used_common: Counter[str] = Counter()
    for name in base_cards:
        idx = len(aligned_base)
        aligned_base.append(name)
        if used_common[name] < common_left[name]:
            used_common[name] += 1
            aligned_var.append(name)
        else:
            aligned_var.append("")
            removed_slots.append(idx)

    # Added cards in variant order
    added: list[str] = []
    used_var_common: Counter[str] = Counter()
    for name in var_cards:
        if used_var_common[name] < common_left[name]:
            used_var_common[name] += 1
        else:
            added.append(name)

    for slot_idx, new_name in zip(removed_slots, added):
        aligned_var[slot_idx] = new_name

    # Handle different deck sizes gracefully
    aligned_var = [c for c in aligned_var if c]
    if len(added) > len(removed_slots):
        aligned_var.extend(added[len(removed_slots):])

    return (
        [{"name": c, "qty": 1} for c in aligned_base],
        [{"name": c, "qty": 1} for c in aligned_var],
    )


# ---------------------------------------------------------------------------
# Unconfounded Draw-Turn Stratified Card Attribution
# ---------------------------------------------------------------------------


def _infer_first_seen_rounds(seat: dict) -> tuple[dict[str, int], set[str]]:
    """Return ``(first_seen_round_by_card, opening_hand_set)`` from seat telemetry.

    Prefers ``card_first_seen_round`` + ``opening_hand`` emitted by ``GameTracker``, and falls
    back cleanly to ``turns_log`` for historical results.
    """
    raw_first = seat.get("card_first_seen_round")
    raw_open = seat.get("opening_hand")
    if isinstance(raw_first, dict):
        first_seen = {str(k): int(v) for k, v in raw_first.items()}
        if isinstance(raw_open, list):
            opening = {str(c) for c in raw_open}
        else:
            opening = {c for c, r in first_seen.items() if r == 0}
        return first_seen, opening

    # Fallback: infer from turns_log (turn 1 hand is pre-draw = opening hand = round 0)
    first_seen = {}
    opening = set()
    turns_log = seat.get("turns_log") or []
    for row in turns_log:
        turn_no = int(row.get("turn") or 0)
        rnd = int(row.get("round") or turn_no)
        hand = row.get("hand") or []
        if turn_no == 1:
            for c in hand:
                cs = str(c)
                opening.add(cs)
                first_seen.setdefault(cs, 0)
        else:
            # A card appearing for the first time at the start of turn `turn_no` was drawn on round `max(1, rnd - 1)`
            draw_r = max(1, rnd - 1)
            for c in hand:
                first_seen.setdefault(str(c), draw_r)
    return first_seen, opening


def stratified_card_attribution(games: list[dict], deck_name: str) -> dict[str, dict]:
    """Compute unconfounded draw-turn stratified card attribution for ``deck_name``.

    For each card ``c`` and each round stratum ``t = 0, 1, ...``:
      - Stratum ``t = 0`` (opening hand): compares ``P(Win | OpeningHand_c)`` vs
        ``P(Win | NotOpeningHand_c)`` across all games.
      - Stratum ``t >= 1``: restricts to games where ``deck_name`` is ``AliveAt t`` and has not
        yet seen ``c`` before round ``t`` (at-risk set), comparing ``DrawTurn_c == t`` vs
        ``DrawTurn_c != t`` (i.e. not drawn on round ``t``). Under the null of a blank card,
        this is a natural randomized experiment with 0% game-length confounding.

    Strata are pooled using Cochran-Mantel-Haenszel weights ``w_t = (n1_t * n0_t) / (n1_t + n0_t)``.
    Also computes opening-hand WR, stratified Borda placement delta, and dead-card turns.
    """
    records: list[dict] = []
    all_cards: set[str] = set()

    for g in games:
        if g.get("stopped"):
            continue
        winner = g.get("winner")
        is_draw = bool(g.get("is_draw")) or winner is None
        stats = g.get("stats") or {}
        game_rounds = int(stats.get("rounds") or 0)
        fo = extract_finish_order(g)
        borda_map = borda_scores(fo)

        for seat in stats.get("seats") or []:
            if seat.get("name") != deck_name:
                continue
            won = 1.0 if ((not is_draw) and winner == deck_name) else 0.0
            borda = borda_map.get(deck_name, 0.5)
            elim_round = int(seat.get("eliminated_round") or 0)
            alive_rounds = elim_round if elim_round > 0 else max(game_rounds, int(seat.get("turns") or 0))

            seen_set = {str(c) for c in (seat.get("cards_seen") or [])}
            played_set = {str(c) for c in (seat.get("cards_played") or [])}
            stuck_set = {str(c) for c in (seat.get("nonlands_in_hand_at_end") or [])}
            first_seen, opening_hand = _infer_first_seen_rounds(seat)

            turns_log = seat.get("turns_log") or []
            held = Counter(str(c) for row in turns_log for c in set(row.get("hand") or []))
            has_log = bool(turns_log)

            all_cards.update(seen_set | played_set | set(first_seen))
            records.append(
                {
                    "won": won,
                    "borda": borda,
                    "alive_rounds": alive_rounds,
                    "seen": seen_set,
                    "played": played_set,
                    "stuck": stuck_set,
                    "first_seen": first_seen,
                    "opening": opening_hand,
                    "held": held,
                    "has_log": has_log,
                }
            )

    n_games = len(records)
    if n_games == 0:
        return {}

    base_wr = sum(r["won"] for r in records) / n_games
    max_round = max((r["alive_rounds"] for r in records), default=0)

    out: dict[str, dict] = {}
    for cname in sorted(all_cards):
        seen_n = 0
        played_n = 0
        won_seen = 0
        won_played = 0
        stuck_n = 0
        seen_logged = 0
        turns_held = 0
        dead_turns = 0

        open_n = 0
        open_wins = 0.0
        non_open_n = 0
        non_open_wins = 0.0

        # Collect per-stratum stats for t = 0..max_round
        w_sum = 0.0
        wr_num = 0.0
        wr_var_num = 0.0
        borda_num = 0.0
        borda_var_num = 0.0
        strat_drawn_n = 0
        strata_used = 0

        for r in records:
            in_seen = cname in r["seen"]
            in_played = cname in r["played"]
            if in_seen:
                seen_n += 1
                won_seen += int(r["won"])
                if r["has_log"]:
                    seen_logged += 1
                    h = r["held"][cname]
                    turns_held += h
                    # Dead turns: turns the card sat unplayed in hand (0 if cast on the turn drawn / opening-hand turn 1)
                    dead_turns += h if not in_played else max(0, h - 1)
            if in_played:
                played_n += 1
                won_played += int(r["won"])
            if cname in r["stuck"]:
                stuck_n += 1

            if cname in r["opening"]:
                open_n += 1
                open_wins += r["won"]
            else:
                non_open_n += 1
                non_open_wins += r["won"]

        for t in range(0, max_round + 1):
            d_w: list[float] = []
            c_w: list[float] = []
            d_b: list[float] = []
            c_b: list[float] = []
            for r in records:
                if t > 0 and r["alive_rounds"] < t:
                    continue
                fs = r["first_seen"].get(cname)
                if fs is not None and fs < t:
                    # Already drawn before round t -> not in the at-risk set for round t
                    continue
                if fs == t:
                    d_w.append(r["won"])
                    d_b.append(r["borda"])
                else:
                    c_w.append(r["won"])
                    c_b.append(r["borda"])

            n1 = len(d_w)
            n0 = len(c_w)
            if n1 < 1 or n0 < 1:
                continue

            strata_used += 1
            strat_drawn_n += n1
            wt = (n1 * n0) / (n1 + n0)
            p1 = sum(d_w) / n1
            p0 = sum(c_w) / n0
            b1 = sum(d_b) / n1
            b0 = sum(c_b) / n0

            v1_w = p1 * (1.0 - p1) / n1
            v0_w = p0 * (1.0 - p0) / n0
            v1_b = (sum((x - b1) ** 2 for x in d_b) / (n1 - 1) / n1) if n1 > 1 else (0.0833 / n1)
            v0_b = (sum((x - b0) ** 2 for x in c_b) / (n0 - 1) / n0) if n0 > 1 else (0.0833 / n0)

            w_sum += wt
            wr_num += wt * (p1 - p0)
            wr_var_num += (wt * wt) * (v1_w + v0_w)
            borda_num += wt * (b1 - b0)
            borda_var_num += (wt * wt) * (v1_b + v0_b)

        wr_seen = won_seen / seen_n if seen_n else 0.0
        open_wr = (open_wins / open_n) if open_n else None
        open_delta = (
            (open_wins / open_n - non_open_wins / non_open_n)
            if (open_n > 0 and non_open_n > 0)
            else None
        )
        strat_wr_delta = (wr_num / w_sum) if w_sum > 0.0 else None
        strat_wr_se = (math.sqrt(wr_var_num) / w_sum) if w_sum > 0.0 else None
        strat_borda_delta = (borda_num / w_sum) if w_sum > 0.0 else None
        strat_borda_se = (math.sqrt(borda_var_num) / w_sum) if w_sum > 0.0 else None

        entry: dict = {
            "seen": seen_n,
            "played": played_n,
            "won_when_seen": won_seen,
            "won_when_played": won_played,
            "stuck_at_end": stuck_n,
            "naive_wr_delta": round(wr_seen - base_wr, 4) if seen_n else 0.0,
            "opening_hand_n": open_n,
            "opening_hand_wins": int(open_wins),
            "opening_hand_wr": round(open_wr, 4) if open_wr is not None else None,
            "opening_hand_delta": round(open_delta, 4) if open_delta is not None else None,
            "stratified_n": strat_drawn_n,
            "stratified_strata": strata_used,
            "stratified_wr_delta": round(strat_wr_delta, 4) if strat_wr_delta is not None else None,
            "stratified_wr_se": round(strat_wr_se, 4) if strat_wr_se is not None else None,
            "stratified_borda_delta": round(strat_borda_delta, 4) if strat_borda_delta is not None else None,
            "stratified_borda_se": round(strat_borda_se, 4) if strat_borda_se is not None else None,
        }
        if seen_logged:
            entry["seen_logged"] = seen_logged
            entry["turns_held"] = turns_held
            entry["dead_turns"] = dead_turns
            entry["avg_dead_turns"] = round(dead_turns / seen_logged, 2)
        out[cname] = entry

    return out
