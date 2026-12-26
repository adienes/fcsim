"""Whether the best of an evolution beats the deck it came from: both on the same fresh games, compared game for game."""

from __future__ import annotations

from collections.abc import Sequence

from ..analysis.significance import standard_error, t_interval


def compute_fitness(win_rate: float, avg_borda: float, *, borda_weight: float) -> float:
    """Placement (Borda), which varies less, joined with wins."""
    return round(borda_weight * float(avg_borda) + (1.0 - borda_weight) * float(win_rate), 6)


def paired_difference(best_games: Sequence[dict], base_games: Sequence[dict], *, borda_weight: float,
                      against: str = "the base deck") -> dict:
    """The best deck's fitness minus the base's, game by game on the same games (same seed, seats and pod, paired by
    `game`), with its standard error and 95% interval. A pair in which either deck's pilot fell back to Forge's AI is
    left out, as fitness leaves such games out."""
    base_by_game = {record["game"]: record for record in base_games}
    diffs: list[float] = []
    dropped = 0
    for record in best_games:
        other = base_by_game.get(record["game"])
        if other is None:
            continue
        if record.get("own_fallbacks") or other.get("own_fallbacks"):
            dropped += 1
            continue
        diffs.append(compute_fitness(float(record["won"]), float(record["borda"]), borda_weight=borda_weight)
                     - compute_fitness(float(other["won"]), float(other["borda"]), borda_weight=borda_weight))
    n = len(diffs)
    mean = sum(diffs) / n if n else None
    se, interval = standard_error(diffs), t_interval(diffs)
    ci = [round(end, 6) for end in interval] if interval else None
    distinguishable = ci is not None and (ci[0] > 0.0 or ci[1] < 0.0)
    dropped_note = f"; {dropped} pair(s) left out for AI fallbacks" if dropped else ""
    if ci is None:
        verdict = f"Too few paired games ({n}) for an interval; the best cannot be told apart from {against}{dropped_note}."
    elif not distinguishable:
        verdict = (f"Not distinguishable from {against}: {mean:+.3f} fitness per game, 95% CI {ci[0]:+.3f} to "
                   f"{ci[1]:+.3f} includes zero ({n} paired games{dropped_note}).")
    else:
        verdict = (f"The best deck {'beat' if mean > 0 else 'did worse than'} {against}: {mean:+.3f} fitness per game, "
                   f"95% CI {ci[0]:+.3f} to {ci[1]:+.3f} ({n} paired games{dropped_note}).")
    return {"pairs": n, "dropped_fallback_pairs": dropped, "mean_diff": round(mean, 6) if mean is not None else None,
            "se": round(se, 6) if se is not None else None, "ci95": ci, "distinguishable": distinguishable, "verdict": verdict}


def confirmation_summary(results: dict[str, dict], *, borda_weight: float, against: str = "the base deck") -> dict:
    """The confirmation's verdict from its batches, keyed `"<block>:base"` and `"<block>:best"`."""
    blocks = sorted({key.split(":", 1)[0] for key in results}, key=int)
    best = [results[f"{k}:best"] for k in blocks]
    base = [results[f"{k}:base"] for k in blocks]

    def pooled_fitness(batches: list[dict]) -> float:
        games = sum(r["games"] for r in batches)
        if not games:
            return 0.0
        return compute_fitness(sum(r["wins"] for r in batches) / games,
                               sum(r["avg_borda"] * r["games"] for r in batches) / games, borda_weight=borda_weight)

    totals = {"best_fitness": pooled_fitness(best), "base_fitness": pooled_fitness(base),
              "games_each": sum(r["games"] + r["excluded_games"] for r in best)}

    def games_of(label: str) -> list[dict]:  # a game is known by its block and its id: same seed, seats and pod
        return [{**record, "game": f"{k}:{record['game']}"} for k in blocks for record in results[f"{k}:{label}"]["per_game"]]

    return {**totals, **paired_difference(games_of("best"), games_of("base"), borda_weight=borda_weight, against=against)}
