"""Tests, intervals and corrections: what tells a difference from noise."""

from __future__ import annotations

import math
from collections.abc import Sequence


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


def mean_and_var(values: Sequence[float]) -> tuple[float, float]:
    """The mean and the sample variance of two values or more."""
    n = len(values)
    mean = sum(values) / n
    return mean, sum((x - mean) ** 2 for x in values) / (n - 1)


def standard_error(values: Sequence[float]) -> float | None:
    """Of their mean; None for fewer than two values."""
    return math.sqrt(mean_and_var(values)[1] / len(values)) if len(values) > 1 else None


def t_interval(values: Sequence[float]) -> tuple[float, float] | None:
    """Student's 95% interval for the mean the values were drawn from; None for fewer than two."""
    if (error := standard_error(values)) is None:
        return None
    low, high = 0.0, 1_000.0  # the critical value, by bisection on its p-value
    for _ in range(100):
        middle = (low + high) / 2.0
        low, high = (middle, high) if t_p(middle, len(values) - 1) > 0.05 else (low, middle)
    mean = sum(values) / len(values)
    return mean - high * error, mean + high * error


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
    mean_v, s2 = mean_and_var(values)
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
    (m1, v1), (m2, v2) = mean_and_var(xs), mean_and_var(ys)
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


def binomial_p(wins: int, n: int, share: float) -> float | None:
    """Two-sided exact p: how often chance alone gives a count of wins no likelier than this one."""
    if not n:
        return None
    chances = [math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) + k * math.log(share)
                        + (n - k) * math.log(1 - share)) for k in range(n + 1)]
    return min(1.0, sum(c for c in chances if c <= chances[wins] * (1 + 1e-9)))
