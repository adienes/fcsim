"""Tests, intervals and corrections: what tells a difference from noise."""

from __future__ import annotations

import math


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def normal_p(z: float) -> float:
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


def t_p(t_stat: float, df: float) -> float:
    """Exact two-sided Student-t p-value for ``|T| >= |t_stat|`` with ``df`` degrees of freedom."""
    if df <= 0.0:
        return 1.0
    if not math.isfinite(t_stat):
        return 0.0
    x = df / (df + t_stat * t_stat)
    return max(0.0, min(1.0, _regularized_beta(x, 0.5 * df, 0.5)))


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


def wilson_ci(wins: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score 95% confidence interval for a win proportion."""
    if total <= 0:
        return 0.0, 0.0
    p = wins / total
    denom = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total) / denom
    return max(0.0, center - half), min(1.0, center + half)


def one_sample_t(
    values: list[float],
    mu0: float,
    *,
    null_var: float | None = None,
) -> tuple[float | None, float | None]:
    """One-sample Student-t test against `mu0`, returning `(t_stat, two_sided_p)`."""
    n = len(values)
    if n < 2:
        return None, None
    mean_v = sum(values) / n
    s2 = sum((x - mean_v) ** 2 for x in values) / (n - 1)
    if s2 > 1e-12:
        t_val = (mean_v - mu0) / math.sqrt(s2 / n)
        return round(t_val, 4), round(t_p(t_val, float(n - 1)), 6)
    if abs(mean_v - mu0) <= 1e-12:
        return 0.0, 1.0
    if null_var is not None and null_var > 0.0:
        t_val = (mean_v - mu0) / math.sqrt(null_var / n)
        return round(t_val, 4), round(t_p(t_val, float(n - 1)), 6)
    return None, None


def welch_t(
    xs: list[float],
    ys: list[float],
    *,
    null_var: float | None = None,
) -> tuple[float | None, float | None]:
    """Two-sample Welch t-test comparing `xs` vs `ys`, returning `(t_stat, two_sided_p)`."""
    n1, n2 = len(xs), len(ys)
    if n1 < 2 or n2 < 2:
        return None, None
    m1 = sum(xs) / n1
    m2 = sum(ys) / n2
    v1 = sum((x - m1) ** 2 for x in xs) / (n1 - 1)
    v2 = sum((y - m2) ** 2 for y in ys) / (n2 - 1)
    se2 = v1 / n1 + v2 / n2
    if se2 > 1e-12:
        t_val = (m1 - m2) / math.sqrt(se2)
        den = ((v1 / n1) ** 2) / (n1 - 1) + ((v2 / n2) ** 2) / (n2 - 1)
        df = (se2 * se2) / den if den > 1e-18 else float(n1 + n2 - 2)
        return round(t_val, 4), round(t_p(t_val, df), 6)
    if abs(m1 - m2) <= 1e-12:
        return 0.0, 1.0
    if null_var is not None and null_var > 0.0:
        t_val = (m1 - m2) / math.sqrt(null_var * (1.0 / n1 + 1.0 / n2))
        return round(t_val, 4), round(t_p(t_val, float(n1 + n2 - 2)), 6)
    return None, None


def p_text(p: float | None) -> str:
    if p is None:
        return "     -"
    if p < 0.001:
        return "<0.001"
    return f"{p:6.3f}"


def holm(pvalues: list[float | None]) -> list[float | None]:
    """Holm's step-down adjustment across the rows of one table (rows without a p-value keep None)."""
    given = sorted((p, i) for i, p in enumerate(pvalues) if p is not None)
    m = len(given)
    out: list[float | None] = [None] * len(pvalues)
    running = 0.0
    for rank, (p, i) in enumerate(given):
        running = max(running, min(1.0, (m - rank) * p))
        out[i] = round(running, 6)
    return out


def within_game_z(terms: list[tuple[float, float]]) -> tuple[float | None, float | None]:
    """z-test from per-game (excess, null variance) terms. Seats of one game are not independent (at most one wins),
    so each game gives one term: its tagged seats' summed excess over the game's mean, whose variance under the null
    (the tag lands on k of the game's m seats as if at random) is k(m-k)/(m(m-1)) times the game's sum of squares."""
    var = sum(v for _, v in terms)
    if var <= 1e-12:
        return None, None
    z = sum(x for x, _ in terms) / math.sqrt(var)
    return round(z, 4), round(normal_p(z), 6)


def mean_and_var(values: list[float]) -> tuple[float, float]:
    n = len(values)
    mean = sum(values) / n
    return mean, sum((x - mean) ** 2 for x in values) / (n - 1)


def binomial_p(wins: int, n: int, share: float) -> float | None:
    """Two-sided exact p: how often chance alone gives a count of wins no likelier than this one."""
    if not n:
        return None
    chances = [math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) + k * math.log(share)
                        + (n - k) * math.log(1 - share)) for k in range(n + 1)]
    return min(1.0, sum(c for c in chances if c <= chances[wins] * (1 + 1e-9)))


def _t_critical_95(df: int) -> float:
    """Student's t two-sided 95% critical value, by bisection on its p-value."""
    lo, hi = 0.0, 1_000.0
    for _ in range(100):
        mid = (lo + hi) / 2.0
        lo, hi = (mid, hi) if t_p(mid, df) > 0.05 else (lo, mid)
    return hi
