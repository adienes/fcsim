"""Statistical engine for Commander playtesting: Plackett-Luce, mSPRT, e-BH, Plackett-Burman, Latin-Square, and card attribution."""

from __future__ import annotations

import math
from collections import Counter


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _two_sided_normal_p(z: float) -> float:
    return max(0.0, min(1.0, 2.0 * (1.0 - _normal_cdf(abs(z)))))


def _betacf(a: float, b: float, x: float) -> float:
    """Lentz continued fraction for regularized incomplete beta I_x(a, b)."""
    max_it = 200
    eps = 3.0e-12
    fpmin = 1.0e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_it + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _regularized_beta(x: float, a: float, b: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _two_sided_t_p(t_stat: float, df: float) -> float:
    """Exact two-sided Student-t p-value for ``|T| >= |t_stat|`` with ``df`` degrees of freedom."""
    if df <= 0.0:
        return 1.0
    if not math.isfinite(t_stat):
        return 0.0
    x = df / (df + t_stat * t_stat)
    return max(0.0, min(1.0, _regularized_beta(x, 0.5 * df, 0.5)))


def _invert_matrix(mat: list[list[float]]) -> list[list[float]] | None:
    """Gauss-Jordan inverse for small symmetric positive-definite matrices; returns None if singular."""
    n = len(mat)
    aug = [list(mat[i]) + [1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for col in range(n):
        pivot_row = max(range(col, n), key=lambda r: abs(aug[r][col]))
        pivot = aug[pivot_row][col]
        if abs(pivot) < 1e-14:
            return None
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
        inv_p = 1.0 / pivot
        row_c = aug[col]
        for j in range(2 * n):
            row_c[j] *= inv_p
        for r in range(n):
            if r == col:
                continue
            factor = aug[r][col]
            if factor == 0.0:
                continue
            row_r = aug[r]
            for j in range(2 * n):
                row_r[j] -= factor * row_c[j]
    return [row[n:] for row in aug]


# ---------------------------------------------------------------------------
# Placement / Finish-Order / Borda / Plackett-Luce
# ---------------------------------------------------------------------------


def extract_finish_order(game: dict) -> list[list[str]]:
    """Extract 1st-to-last tie groups from a game result dict.

    Uses ``stats.finish_order`` when emitted by ``GameTracker``, and otherwise reconstructs
    tie groups from ``winner``, ``is_draw``, and per-seat elimination telemetry so older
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
    max_iter: int = 100,
    tol: float = 1e-8,
    prior: float = 0.05,
) -> dict[str, dict]:
    """Fit L2-penalized Plackett-Luce strength parameters via damped Newton-Raphson with Breslow tie handling.

    Compresses identical ranking patterns via ``Counter`` so fitting scales with unique patterns rather
    than raw game count. Maximizes ``ell(theta) - (prior/2) * sum(theta_i^2)``, which is strictly concave,
    identifies the sum-to-zero gauge without post-hoc renormalization distortion, and yields marginal
    standard errors ``SE(theta_i) = sqrt((H^-1)_ii)`` from the full inverted observed-information matrix.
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
                "elo_se": 0.0,
                "implied_win_prob_4p": 0.25,
                "converged": True,
                "iterations": 0,
                "cov": {name: 0.0},
            }
        }

    idx = {name: i for i, name in enumerate(players_set)}

    # Compress identical ranking patterns (O(unique_patterns) instead of O(games))
    pattern_counts: Counter[tuple[tuple[int, ...], ...]] = Counter()
    for r in rankings:
        encoded = tuple(tuple(idx[name] for name in g if name in idx) for g in r)
        encoded = tuple(g for g in encoded if g)
        if len(encoded) >= 2:
            pattern_counts[encoded] += 1

    # Pre-encode weighted stages: (group_tuple, risk_tuple, total_weight)
    stage_weights: dict[tuple[tuple[int, ...], tuple[int, ...]], float] = {}
    wins = [0.0] * m
    for pat, count in pattern_counts.items():
        flat = [i for g in pat for i in g]
        offset = 0
        for g in pat[:-1]:
            risk = tuple(flat[offset:])
            key = (g, risk)
            stage_weights[key] = stage_weights.get(key, 0.0) + count
            for i in g:
                wins[i] += count
            offset += len(g)

    stages = [(g, risk, wt) for (g, risk), wt in stage_weights.items()]
    lam = max(prior, 1e-6)

    def eval_obj_grad_hess(theta: list[float]) -> tuple[float, list[float], list[list[float]]]:
        # Clamp exponents slightly for overflow safety while preserving exact derivatives in normal range
        gamma = [math.exp(max(-30.0, min(30.0, t))) for t in theta]
        obj = sum(wins[i] * theta[i] for i in range(m)) - 0.5 * lam * sum(t * t for t in theta)
        grad = [wins[i] - lam * theta[i] for i in range(m)]
        hess = [[lam if i == j else 0.0 for j in range(m)] for i in range(m)]  # negative Hessian (positive definite)

        for g, risk, wt in stages:
            k_wt = len(g) * wt
            s = sum(gamma[j] for j in risk)
            if s <= 0.0:
                continue
            obj -= k_wt * math.log(s)
            inv_s = 1.0 / s
            probs = [gamma[j] * inv_s for j in risk]
            for a_pos, j in enumerate(risk):
                pj = probs[a_pos]
                grad[j] -= k_wt * pj
                hess[j][j] += k_wt * pj * (1.0 - pj)
                for b_pos in range(a_pos + 1, len(risk)):
                    l_idx = risk[b_pos]
                    off = -k_wt * pj * probs[b_pos]
                    hess[j][l_idx] += off
                    hess[l_idx][j] += off
        return obj, grad, hess

    theta = [0.0] * m
    converged = not stages
    iterations = 0
    if stages:
        for it in range(1, max_iter + 1):
            iterations = it
            obj, grad, neg_hess = eval_obj_grad_hess(theta)
            if max(abs(g) for g in grad) < tol:
                converged = True
                break
            inv_h = _invert_matrix(neg_hess)
            if inv_h is None:
                break
            step = [sum(inv_h[i][j] * grad[j] for j in range(m)) for i in range(m)]
            # Backtracking line search for guaranteed monotone ascent
            alpha_ls = 1.0
            accepted = False
            while alpha_ls >= 1e-6:
                cand = [theta[i] + alpha_ls * step[i] for i in range(m)]
                cand_obj, _, _ = eval_obj_grad_hess(cand)
                if cand_obj >= obj - 1e-12:
                    max_delta = max(abs(cand[i] - theta[i]) for i in range(m))
                    theta = cand
                    accepted = True
                    if max_delta < tol:
                        converged = True
                    break
                alpha_ls *= 0.5
            if converged or not accepted:
                break

    _, _, final_neg_hess = eval_obj_grad_hess(theta)
    raw_cov = _invert_matrix(final_neg_hess)
    # Project covariance onto the sum-to-zero constraint subspace (P = I - (1/m) 1 1^T)
    # so SE(theta_i) reflects the constrained marginal variance rather than the arbitrary 1/(m*prior) gauge shift.
    proj_cov: list[list[float]] | None = None
    if raw_cov is not None:
        row_means = [sum(raw_cov[i]) / m for i in range(m)]
        grand_mean_cov = sum(row_means) / m
        proj_cov = [[raw_cov[i][j] - row_means[i] - row_means[j] + grand_mean_cov for j in range(m)] for i in range(m)]

    gamma = [math.exp(max(-30.0, min(30.0, t))) for t in theta]
    sum_gamma = sum(gamma)
    elo_scale = 400.0 / math.log(10.0)

    out: dict[str, dict] = {}
    for i, name in enumerate(players_set):
        se = math.sqrt(max(0.0, proj_cov[i][i])) if proj_cov is not None else (1.0 / math.sqrt(max(final_neg_hess[i][i], 1e-9)))
        avg_other = (sum_gamma - gamma[i]) / (m - 1) if m > 1 else 1.0
        implied_4p = gamma[i] / (gamma[i] + 3.0 * avg_other) if (gamma[i] + 3.0 * avg_other) > 0 else 0.25
        out[name] = {
            "log_worth": round(theta[i], 4),
            "worth": round(gamma[i], 4),
            "se": round(se, 4),
            "elo": round(1500.0 + elo_scale * theta[i], 1),
            "elo_se": round(elo_scale * se, 1),
            "implied_win_prob_4p": round(implied_4p, 4),
            "converged": converged,
            "iterations": iterations,
            # log-worth covariances with every player, for the SE of a difference (see pl_difference)
            "cov": {other: round(proj_cov[i][j], 6) for j, other in enumerate(players_set)} if proj_cov is not None else {},
        }
    return out


def pl_difference(ratings: dict[str, dict], a: str, b: str) -> tuple[float, float] | None:
    """Elo difference of ``a`` over ``b`` from one Plackett-Luce fit, and its SE.

    The two ratings come from the same games, so they are correlated: the SE comes from the fit's covariance matrix,
    ``Var(a - b) = Var(a) + Var(b) - 2 Cov(a, b)``, not from the two SEs alone.
    """
    ra, rb = ratings.get(a), ratings.get(b)
    if not ra or not rb or b not in (ra.get("cov") or {}):
        return None
    var = ra["cov"][a] + rb["cov"][b] - 2.0 * ra["cov"][b]
    scale = 400.0 / math.log(10.0)
    return scale * (ra["log_worth"] - rb["log_worth"]), scale * math.sqrt(max(0.0, var))


# ---------------------------------------------------------------------------
# Sequential Testing: mSPRT (Always-Valid), e-BH FDR Control, & Trinomial SPRT
# ---------------------------------------------------------------------------


def msprt_paired(
    diffs: list[float],
    *,
    alpha: float = 0.05,
    tau: float = 0.15,
    mu0: float = 0.0,
    min_n: int = 10,
    prior_var: float = 0.25,
    prior_df: float = 4.0,
    futility_margin: float | None = None,
) -> dict:
    """Always-valid mixture Sequential Probability Ratio Test (mSPRT) for paired bounded differences.

    Maintains a conservative variance floor ``max(shrunk_var, prior_var)`` to avoid anti-conservative
    small-sample variance underestimation, and tracks the running intersection of ``(1 - alpha)``
    confidence sequences so ``always_valid_p <= alpha`` is strictly consistent with ``mu0`` falling
    outside ``[ci_low, ci_high]``.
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

    mean_k = 0.0
    m2_k = 0.0
    max_log_lambda = 0.0
    last_log_lambda = 0.0
    sigma2_n = prior_var
    running_ci_low = -1.0
    running_ci_high = 1.0

    for k, x in enumerate(diffs, start=1):
        delta = x - mean_k
        mean_k += delta / k
        m2_k += delta * (x - mean_k)
        s2_k = m2_k / (k - 1) if k > 1 else prior_var
        shrunk_k = ((k - 1) * s2_k + prior_df * prior_var) / ((k - 1) + prior_df)
        # Conservative variance proxy prevents small-n anti-conservative peeking inflation
        sigma2_k = max(shrunk_k, prior_var, 1e-6)
        sigma2_n = sigma2_k

        if k >= min_n:
            denom = sigma2_k + k * tau2
            log_lam = 0.5 * math.log(sigma2_k / denom) + (k * k * tau2 * ((mean_k - mu0) ** 2)) / (
                2.0 * sigma2_k * denom
            )
            last_log_lambda = log_lam
            if log_lam > max_log_lambda:
                max_log_lambda = log_lam

            rad_sq = (
                (sigma2_k * denom)
                / (k * k * tau2)
                * (2.0 * log_inv_alpha + math.log(denom / sigma2_k))
            )
            rad = math.sqrt(max(0.0, rad_sq))
            running_ci_low = max(running_ci_low, mean_k - rad)
            running_ci_high = min(running_ci_high, mean_k + rad)

    e_value = math.exp(min(last_log_lambda, 700.0)) if n >= min_n else 1.0
    max_e_value = math.exp(min(max_log_lambda, 700.0))
    always_valid_p = min(1.0, 1.0 / max_e_value) if max_e_value > 0.0 else 1.0

    if n < min_n:
        denom_n = sigma2_n + n * tau2
        rad_sq = (
            (sigma2_n * denom_n)
            / (n * n * tau2)
            * (2.0 * log_inv_alpha + math.log(denom_n / sigma2_n))
        )
        rad = math.sqrt(max(0.0, rad_sq))
        running_ci_low = max(-1.0, mean_k - rad)
        running_ci_high = min(1.0, mean_k + rad)

    se = math.sqrt(sigma2_n / n)

    if n < min_n:
        decision = "continue"
    elif always_valid_p <= alpha:
        decision = "reject_h0"
    elif futility_margin is not None and running_ci_high < mu0 + futility_margin:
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
        "ci_low": round(running_ci_low, 6),
        "ci_high": round(running_ci_high, 6),
        "alpha": alpha,
        "tau": tau,
        "mu0": mu0,
        "decision": decision,
    }


def ebh_reject(e_values: list[float], *, alpha: float = 0.05) -> list[bool]:
    """Wang & Ramdas (2022) e-BH procedure for FDR control at level ``alpha`` across multiple swaps.

    Valid under arbitrary dependence between e-values (e.g., multiple swaps evaluated on the same base games).
    """
    k = len(e_values)
    if k == 0:
        return []
    indexed = sorted(enumerate(e_values), key=lambda pair: -pair[1])
    k_star = 0
    for rank, (_, ev) in enumerate(indexed, start=1):
        if ev >= k / (alpha * rank):
            k_star = rank
    rejected = [False] * k
    for rank in range(k_star):
        rejected[indexed[rank][0]] = True
    return rejected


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
    """Trinomial SPRT for paired comparison outcomes (win = variant won & base lost, loss = vice versa, draw = tied).

    Tests ``H0: E[score] = score0`` vs ``H1: E[score] = score1`` where ``score = (wins + 0.5*draws) / N``.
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

    w_p = (wins + 0.5) / (n + 1.5)
    d_p = (draws + 0.5) / (n + 1.5)
    l_p = (losses + 0.5) / (n + 1.5)
    mu = w_p + 0.5 * d_p
    var = w_p * ((1.0 - mu) ** 2) + d_p * ((0.5 - mu) ** 2) + l_p * ((0.0 - mu) ** 2)
    var = max(var, 1e-6)

    obs_score = (wins + 0.5 * draws) / n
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
    h = [[1]]
    while len(h) < order:
        h = [row + row for row in h] + [row + [-v for v in row] for row in h]
    return h


def _pb_matrix(n_runs: int) -> list[list[int]]:
    if n_runs == 16:
        h = _hadamard_matrix(16)
        return [row[1:] for row in h]
    if n_runs not in _PB_GENERATORS:
        raise ValueError(f"Unsupported Plackett-Burman size {n_runs}; choose from 8, 12, 16, 20.")
    gen = _PB_GENERATORS[n_runs]
    k = n_runs - 1
    rows: list[list[int]] = []
    for shift in range(k):
        row = [gen[(j - shift) % k] for j in range(k)]
        rows.append(row)
    rows.append([-1] * k)
    return rows


def plackett_burman_design(
    swaps: list[tuple[str, str]],
    *,
    foldover: bool = False,
) -> dict:
    """Generate a Plackett-Burman orthogonal screening design for 1..19 independent candidate swaps.

    Rejects swaps that share the same ``out`` card (which cannot be toggled independently).
    """
    k = len(swaps)
    if k == 0:
        raise ValueError("Provide at least 1 swap for Plackett-Burman screening.")
    if k > 19:
        raise ValueError(f"Plackett-Burman supports up to 19 swaps at once (got {k}).")
    out_cards = [a.casefold() for a, _ in swaps]
    if len(set(out_cards)) != len(out_cards):
        raise ValueError("Plackett-Burman swaps must have distinct 'out' cards to be independently toggled.")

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
    """Analyze outcomes from a Plackett-Burman screening design using Student-t inference.

    Uses exact replicate variance (``df = sum(m_i - 1)``) when replicates are supplied, unassigned
    dummy columns (``df = len(dummies)``) when >= 2 dummy columns exist, or Lenth's Pseudo Standard
    Error (``df = max(1, n_cols // 3)``). Guards zero-SE cases cleanly with ``insufficient_df = True``.
    """
    runs = design["runs"]
    n_runs = len(runs)
    if len(outcomes) != n_runs:
        raise ValueError(f"Expected {n_runs} run outcomes, got {len(outcomes)}.")

    replicated = isinstance(outcomes[0], (list, tuple))
    rep_df = 0
    if replicated:
        rep_lists = [list(map(float, row)) for row in outcomes]  # type: ignore[arg-type]
        if any(len(r) == 0 for r in rep_lists):
            raise ValueError("Every run must have at least one replicate outcome.")
        means = [sum(r) / len(r) for r in rep_lists]
        rep_df = sum(max(0, len(r) - 1) for r in rep_lists)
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

    all_effects = [
        (2.0 / n_runs) * sum(runs[i]["all_levels"][j] * means[i] for i in range(n_runs))
        for j in range(n_cols)
    ]

    dummy_effects = all_effects[k:]
    if se_from_reps is not None and rep_df > 0:
        se = se_from_reps
        df = float(rep_df)
        se_method = "replicates"
    elif len(dummy_effects) >= 2:
        se = math.sqrt(sum(e * e for e in dummy_effects) / len(dummy_effects))
        df = float(len(dummy_effects))
        se_method = "dummy_columns"
    else:
        abs_eff = sorted(abs(e) for e in all_effects)
        mid = len(abs_eff) // 2
        med = abs_eff[mid] if len(abs_eff) % 2 == 1 else 0.5 * (abs_eff[mid - 1] + abs_eff[mid])
        s0 = 1.5 * med
        trimmed = [e for e in abs_eff if e < 2.5 * s0] if s0 > 0.0 else []
        if trimmed:
            tmid = len(trimmed) // 2
            tmed = trimmed[tmid] if len(trimmed) % 2 == 1 else 0.5 * (trimmed[tmid - 1] + trimmed[tmid])
            se = 1.5 * tmed
        else:
            se = s0
        df = float(max(1, n_cols // 3))
        se_method = "lenth_pse"

    insufficient_df = se <= 1e-12
    grand_mean = sum(means) / n_runs
    factor_rows = []
    for j in range(k):
        eff = all_effects[j]
        if insufficient_df:
            t_stat = None
            p_val = None
        else:
            t_stat_val = eff / se
            t_stat = round(t_stat_val, 4)
            p_val = round(_two_sided_t_p(t_stat_val, df), 6)
        sw = design["swaps"][j]
        factor_rows.append(
            {
                "index": j,
                "out": sw["out"],
                "in": sw["in"],
                "effect": round(eff, 6),
                "se": round(se, 6),
                "t_stat": t_stat,
                "p_value": p_val,
            }
        )

    factor_rows.sort(key=lambda r: -r["effect"])
    return {
        "grand_mean": round(grand_mean, 6),
        "n_runs": n_runs,
        "se": round(se, 6),
        "df": df,
        "se_method": se_method,
        "insufficient_df": insufficient_df,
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

    For 4-player Commander pods, uses the 4x4 Williams Latin square so each deck occupies every
    seat ``0..3`` exactly once per pod seed and linear adjacency is balanced (note: exact cyclic
    neighbour balance is mathematically impossible in 4 rows since 16 cyclic adjacencies cannot
    divide evenly across 12 ordered pairs).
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
    """Align two equal-sized deck main-card lists into slot-matched 1-qty entries for CRN synchronization.

    Every card shared between ``base_main`` and ``variant_main`` is placed at the exact same slot
    index in both decks, and each swapped-in card is placed at the exact slot index of its
    corresponding swapped-out card. Raises ``ValueError`` if deck sizes differ.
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
    if len(base_cards) != len(var_cards):
        raise ValueError(
            f"align_deck_slots requires equal main-deck sizes (got {len(base_cards)} vs {len(var_cards)})."
        )

    base_counts = Counter(base_cards)
    var_counts = Counter(var_cards)
    common_left = base_counts & var_counts

    removed_slots: list[int] = []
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

    added: list[str] = []
    used_var_common: Counter[str] = Counter()
    for name in var_cards:
        if used_var_common[name] < common_left[name]:
            used_var_common[name] += 1
        else:
            added.append(name)

    for slot_idx, new_name in zip(removed_slots, added, strict=True):
        aligned_var[slot_idx] = new_name

    return (
        [{"name": c, "qty": 1} for c in aligned_base],
        [{"name": c, "qty": 1} for c in aligned_var],
    )


# ---------------------------------------------------------------------------
# Card Attribution: Draw-Turn Stratified (Cluster-Robust SE) + Initial-Position ITT
# ---------------------------------------------------------------------------


def _mh_cluster_se(
    strata: list[tuple[float, list[int], list[int], dict[str, float]]],
    records: list[dict],
    key: str,
    delta: float,
    w_sum: float,
) -> float:
    """SE of the Mantel-Haenszel difference ``delta``: the larger of a game-clustered sandwich and a pooled-variance one.

    Most strata hold one or two drawn games. In the sandwich, a drawn game's residual is taken against its stratum's
    control mean plus ``delta``, since a one-game arm centred on its own mean has residual 0 and its variance would drop
    out; each game's terms are summed across the strata it sits in before squaring, since one game is a control in many.
    With a handful of drawn games of a 0/1 outcome (all of them lost, say) the sandwich still comes out near zero, so the
    pooled one, every game's variance taken as the outcome's variance over all games, sets a floor: at 40 games the
    sandwich alone covered 80% under the null, the larger of the two 95 to 97%.
    """
    psi = [0.0] * len(records)
    coef = [0.0] * len(records)
    for wt, d_idx, c_idx, control_means in strata:
        ref = control_means[key]
        for gi in d_idx:
            psi[gi] += wt / len(d_idx) * (records[gi][key] - ref - delta)
            coef[gi] += wt / len(d_idx)
        for gi in c_idx:
            psi[gi] -= wt / len(c_idx) * (records[gi][key] - ref)
            coef[gi] -= wt / len(c_idx)
    n = len(records)
    robust = math.sqrt(n / (n - 1.0) * sum(v * v for v in psi)) / w_sum
    ys = [r[key] for r in records]
    mean_y = sum(ys) / n
    s2 = sum((y - mean_y) ** 2 for y in ys) / (n - 1.0)
    model = math.sqrt(s2 * sum(c * c for c in coef)) / w_sum
    return max(robust, model)


def stratified_card_attribution(
    games: list[dict],
    deck_name: str,
    *,
    early_pos_cutoff: int = 20,
) -> dict[str, dict]:
    """Compute card attribution for ``deck_name`` combining:

    1. **Randomized Initial Library Position ITT** (when ``card_initial_pos`` is emitted by ``CrnShuffler``):
       compares ``E[Win | initial_pos < early_pos_cutoff] - E[Win | initial_pos >= early_pos_cutoff]``.
       Because initial post-shuffle position is randomized before play begins, this estimand is
       strictly unconfounded by game length, draw velocity, or elimination timing.
    2. **Draw-Turn Stratified Attribution** (when ``card_first_seen_round`` is emitted by ``GameTracker``):
       within each turn stratum ``t = 0..T``, restricts to seats that survived to take turn ``t``
       (``seat_turns >= t``) and had not yet seen card ``c`` prior to turn ``t``, comparing
       ``DrawTurn_c == t`` vs ``DrawTurn_c != t``, pooled by Mantel-Haenszel weights with a
       game-level cluster-robust sandwich SE (accounting for repeated control appearances across strata).
       Note: residual draw-velocity confounding can still affect draw-turn stratification in decks with
       large draw engines; prefer ``pos_itt_wr_delta`` when ``card_initial_pos`` is available.
    3. **Opening-Hand WR** and **Dead-Card Turns** (turns held unplayed in hand from ``turns_log``).

    Skips both ``stopped`` and ``error`` (e.g. WatchdogTimeout) game records.
    """
    records: list[dict] = []
    all_cards: set[str] = set()

    for g in games:
        if g.get("stopped") or g.get("error"):
            continue
        winner = g.get("winner")
        is_draw = bool(g.get("is_draw")) or winner is None
        stats = g.get("stats") or {}
        fo = extract_finish_order(g)
        borda_map = borda_scores(fo)

        for seat in stats.get("seats") or []:
            if seat.get("name") != deck_name:
                continue
            won = 1.0 if ((not is_draw) and winner == deck_name) else 0.0
            borda = borda_map.get(deck_name, 0.5)
            # Seat's own turn count (survived to take turn t, avoiding death-before-own-draw-step bias)
            seat_turns = int(seat.get("turns") or 0)

            seen_set = {str(c) for c in (seat.get("cards_seen") or [])}
            played_set = {str(c) for c in (seat.get("cards_played") or [])}
            stuck_set = {str(c) for c in (seat.get("nonlands_in_hand_at_end") or [])}

            raw_first = seat.get("card_first_seen_round")
            has_first_seen = isinstance(raw_first, dict)
            first_seen = {str(k): int(v) for k, v in raw_first.items()} if has_first_seen else {}

            raw_open = seat.get("opening_hand")
            opening_hand: set[str] = (
                {str(c) for c in raw_open}
                if isinstance(raw_open, list)
                else ({c for c, r in first_seen.items() if r == 0} if has_first_seen else set())
            )
            has_opening = isinstance(raw_open, list) or has_first_seen

            raw_pos = seat.get("card_initial_pos")
            initial_pos = {str(k): int(v) for k, v in raw_pos.items()} if isinstance(raw_pos, dict) else {}

            turns_log = seat.get("turns_log") or []
            held = Counter(str(c) for row in turns_log for c in set(row.get("hand") or []))
            has_log = bool(turns_log)

            all_cards.update(seen_set | played_set | set(first_seen) | set(initial_pos))
            records.append(
                {
                    "won": won,
                    "borda": borda,
                    "seat_turns": seat_turns,
                    "seen": seen_set,
                    "played": played_set,
                    "stuck": stuck_set,
                    "has_first_seen": has_first_seen,
                    "first_seen": first_seen,
                    "has_opening": has_opening,
                    "opening": opening_hand,
                    "initial_pos": initial_pos,
                    "held": held,
                    "has_log": has_log,
                }
            )

    n_games = len(records)
    if n_games == 0:
        return {}

    base_wr = sum(r["won"] for r in records) / n_games
    fs_records = [r for r in records if r["has_first_seen"]]
    max_turn = max((r["seat_turns"] for r in fs_records), default=0)

    # Precompute per-turn alive indices for fast O(N) per-card stratification
    alive_indices_by_turn: list[list[int]] = [
        [i for i, r in enumerate(fs_records) if t == 0 or r["seat_turns"] >= t]
        for t in range(max_turn + 1)
    ]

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

        pos_early_w: list[float] = []
        pos_late_w: list[float] = []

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
                    dead_turns += h if not in_played else max(0, h - 1)
            if in_played:
                played_n += 1
                won_played += int(r["won"])
            if cname in r["stuck"]:
                stuck_n += 1

            if r["has_opening"]:
                if cname in r["opening"]:
                    open_n += 1
                    open_wins += r["won"]
                else:
                    non_open_n += 1
                    non_open_wins += r["won"]

            if cname in r["initial_pos"]:
                if r["initial_pos"][cname] < early_pos_cutoff:
                    pos_early_w.append(r["won"])
                else:
                    pos_late_w.append(r["won"])

        # Randomized initial-position ITT (strictly unconfounded by velocity/survival)
        pos_itt_delta: float | None = None
        pos_itt_se: float | None = None
        if len(pos_early_w) >= 2 and len(pos_late_w) >= 2:
            n_e = len(pos_early_w)
            n_l = len(pos_late_w)
            p_e = sum(pos_early_w) / n_e
            p_l = sum(pos_late_w) / n_l
            pos_itt_delta = p_e - p_l
            ve = sum((x - p_e) ** 2 for x in pos_early_w) / (n_e - 1) / n_e
            vl = sum((x - p_l) ** 2 for x in pos_late_w) / (n_l - 1) / n_l
            # The early group is small (a fifth of the games), and when all of its games went the same way its variance
            # is 0: the pooled variance of both groups sets a floor, as in _mh_cluster_se.
            both = pos_early_w + pos_late_w
            mean_all = sum(both) / len(both)
            pooled = sum((x - mean_all) ** 2 for x in both) / (len(both) - 1)
            pos_itt_se = max(math.sqrt(ve + vl), math.sqrt(pooled * (1.0 / n_e + 1.0 / n_l)))

        # Draw-turn stratified attribution with game-level cluster-robust sandwich SE
        w_sum = 0.0
        wr_num = 0.0
        borda_num = 0.0
        strat_drawn_n = 0
        strata_used = 0
        n_fs = len(fs_records)
        strata: list[tuple[float, list[int], list[int], dict[str, float]]] = []

        for t in range(max_turn + 1):
            d_idx: list[int] = []
            c_idx: list[int] = []
            for gi in alive_indices_by_turn[t]:
                fs = fs_records[gi]["first_seen"].get(cname)
                if fs is not None and fs < t:
                    continue
                if fs == t:
                    d_idx.append(gi)
                else:
                    c_idx.append(gi)

            n1 = len(d_idx)
            n0 = len(c_idx)
            if n1 < 1 or n0 < 1:
                continue

            strata_used += 1
            strat_drawn_n += n1
            wt = (n1 * n0) / (n1 + n0)
            p1 = sum(fs_records[gi]["won"] for gi in d_idx) / n1
            p0 = sum(fs_records[gi]["won"] for gi in c_idx) / n0
            b1 = sum(fs_records[gi]["borda"] for gi in d_idx) / n1
            b0 = sum(fs_records[gi]["borda"] for gi in c_idx) / n0

            w_sum += wt
            wr_num += wt * (p1 - p0)
            borda_num += wt * (b1 - b0)
            strata.append((wt, d_idx, c_idx, {"won": p0, "borda": b0}))

        wr_seen = won_seen / seen_n if seen_n else 0.0
        open_wr = (open_wins / open_n) if open_n else None
        open_delta = (
            (open_wins / open_n - non_open_wins / non_open_n)
            if (open_n > 0 and non_open_n > 0)
            else None
        )
        strat_wr_delta = (wr_num / w_sum) if w_sum > 0.0 else None
        strat_borda_delta = (borda_num / w_sum) if w_sum > 0.0 else None
        if w_sum > 0.0 and n_fs > 1:
            strat_wr_se = _mh_cluster_se(strata, fs_records, "won", strat_wr_delta, w_sum)
            strat_borda_se = _mh_cluster_se(strata, fs_records, "borda", strat_borda_delta, w_sum)
        else:
            strat_wr_se = None
            strat_borda_se = None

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
            "pos_early_n": len(pos_early_w),
            "pos_itt_wr_delta": round(pos_itt_delta, 4) if pos_itt_delta is not None else None,
            "pos_itt_wr_se": round(pos_itt_se, 4) if pos_itt_se is not None else None,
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
