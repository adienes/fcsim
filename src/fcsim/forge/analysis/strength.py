"""How strong each deck is, from who finished ahead of whom: a Plackett-Luce fit."""

from __future__ import annotations

import math
from collections import Counter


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
