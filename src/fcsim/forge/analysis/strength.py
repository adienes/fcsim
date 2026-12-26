"""How strong each deck is, from who finished ahead of whom: a Plackett-Luce fit."""

from __future__ import annotations

import math
from collections import Counter


def _inverse(matrix: list[list[float]]) -> list[list[float]]:
    """By Gauss-Jordan elimination, for a small matrix that has one."""
    n = len(matrix)
    rows = [[*row, *(float(i == j) for j in range(n))] for i, row in enumerate(matrix)]
    for col in range(n):
        best = max(range(col, n), key=lambda r: abs(rows[r][col]))
        rows[col], rows[best] = rows[best], rows[col]
        scale = 1.0 / rows[col][col]
        rows[col] = [x * scale for x in rows[col]]
        for r in range(n):
            if r != col and (factor := rows[r][col]):
                rows[r] = [x - factor * y for x, y in zip(rows[r], rows[col], strict=True)]
    return [row[n:] for row in rows]


def _exp(x: float) -> float:
    return math.exp(max(-30.0, min(30.0, x)))


class _Likelihood:
    """The finishes, as a function of the log of each deck's strength. A game is as many choices as it has places: the deck
    that finished first out of all, the second out of the rest. Decks that finish together are each chosen out of the same
    (Breslow's way with ties). The prior draws every strength a little towards the mean, so that a deck that won every game
    has a finite one, fixes their sum at 0, and leaves the information no direction without any: it has an inverse."""

    def __init__(self, rankings: list[list[list[str]]], prior: float) -> None:
        self.decks = list(dict.fromkeys(name for ranking in rankings for group in ranking for name in group))
        self.prior = prior
        self.won = [0.0] * len(self.decks)
        self.choices: Counter[tuple[tuple[int, ...], tuple[int, ...]]] = Counter()  # (who was chosen, out of whom), so many times
        at = {name: i for i, name in enumerate(self.decks)}
        for ranking in rankings:
            groups = [tuple(at[name] for name in group) for group in ranking if group]
            for place, group in enumerate(groups[:-1]):
                self.choices[group, tuple(i for later in groups[place:] for i in later)] += 1
                for i in group:
                    self.won[i] += 1

    def at(self, theta: list[float]) -> tuple[float, list[float], list[list[float]]]:
        """Its logarithm there, the gradient, and the information (the negative of the second derivatives)."""
        worth = [_exp(x) for x in theta]
        value = sum(won * x for won, x in zip(self.won, theta, strict=True)) - 0.5 * self.prior * sum(x * x for x in theta)
        slope = [won - self.prior * x for won, x in zip(self.won, theta, strict=True)]
        information = [[self.prior if i == j else 0.0 for j in range(len(theta))] for i in range(len(theta))]
        for (chosen, field), times in self.choices.items():
            weight, whole = len(chosen) * times, sum(worth[i] for i in field)
            value -= weight * math.log(whole)
            for a, i in enumerate(field):
                share = worth[i] / whole
                slope[i] -= weight * share
                information[i][i] += weight * share * (1.0 - share)
                for j in field[a + 1:]:
                    both = weight * share * worth[j] / whole
                    information[i][j] -= both
                    information[j][i] -= both
        return value, slope, information


def _highest(likelihood: _Likelihood, most: int, close: float) -> tuple[list[float], bool, int]:
    """Where it is highest, by Newton's method with the step halved until it goes up; whether that was reached; the steps."""
    theta = [0.0] * len(likelihood.decks)
    if not likelihood.choices:
        return theta, True, 0
    for step in range(1, most + 1):
        value, slope, information = likelihood.at(theta)
        if max(map(abs, slope)) < close:
            return theta, True, step
        ahead = [sum(a * b for a, b in zip(row, slope, strict=True)) for row in _inverse(information)]
        part = 1.0
        while likelihood.at(further := [x + part * d for x, d in zip(theta, ahead, strict=True)])[0] < value - 1e-12:
            part *= 0.5
            if part < 1e-6:
                return theta, False, step
        moved = max(abs(a - b) for a, b in zip(further, theta, strict=True))
        theta = further
        if moved < close:
            return theta, True, step
    return theta, False, most


def fit_plackett_luce(rankings: list[list[list[str]]], *, max_iter: int = 100, tol: float = 1e-8, prior: float = 0.05) -> dict[str, dict]:
    """Each deck's strength from the games' finishes, each a list of places from first to last with the decks that share them:
    its logarithm, with the standard error, and as an Elo rating; what it would win of four-player games against average
    decks; and the covariances with every other deck, which the error of a difference needs (`pl_difference`)."""
    likelihood = _Likelihood(rankings, max(prior, 1e-6))
    m = len(likelihood.decks)
    if m == 0:
        return {}
    theta, converged, steps = _highest(likelihood, max_iter, tol)
    # Of the covariances what is left when the strengths' sum is held at 0, which the prior alone holds only loosely
    raw = _inverse(likelihood.at(theta)[2])
    means = [sum(row) / m for row in raw]
    cov = [[raw[i][j] - means[i] - means[j] + sum(means) / m for j in range(m)] for i in range(m)]
    worth, elo = [_exp(x) for x in theta], 400.0 / math.log(10.0)
    out = {}
    for i, name in enumerate(likelihood.decks):
        se = math.sqrt(max(0.0, cov[i][i]))
        others = (sum(worth) - worth[i]) / (m - 1) if m > 1 else worth[i]
        out[name] = {
            "log_worth": round(theta[i], 4), "worth": round(worth[i], 4), "se": round(se, 4),
            "elo": round(1500.0 + elo * theta[i], 1), "elo_se": round(elo * se, 1),
            "implied_win_prob_4p": round(worth[i] / (worth[i] + 3.0 * others), 4),
            "converged": converged, "iterations": steps,
            "cov": {other: round(cov[i][j], 6) for j, other in enumerate(likelihood.decks)},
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
