"""Two lists of a deck on the same pods: each pod is played once with either, on one seed and shuffled alike.

The two games of a pod share their opponents, their seats and the luck of the draw, so what is compared is the difference
within each pod: it takes fewer games to see than two win rates side by side.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from ...cards import CardDatabase
from ..analysis.records import game_records
from ..analysis.significance import one_sample_t, p_text, standard_error, t_interval
from .config import TuningConfig
from .games import Echo, GameRun, Planned, dealt_opponents, read_run
from .lists import deck_diff_vs_base, load_base_deck

LISTS = ("new", "old")


def _outcome(planned: Planned, game: dict, names: list[str]) -> dict:
    (record,) = game_records([game], names[0])
    return {"deck": names[0], "won": record["won"], "borda": record["borda"], "rounds": game["stats"].get("rounds"),
            "fallbacks": record["own_fallbacks"] + record["other_fallbacks"]}


def run_compare(config: TuningConfig, old: Path, pods: int, *, player: Callable[..., dict] | None = None,
                echo: Echo = lambda line: print(line, flush=True)) -> dict:
    """Play `config.base_deck` and `old`, an earlier list of it, on the same `pods`. The same command again goes on from the
    games in `out_dir`, and more pods add to them."""
    card_db = CardDatabase()
    new_list, old_list = (load_base_deck(path, card_db)[:2] for path in (config.base_deck, old))
    if new_list[0] != old_list[0]:
        raise ValueError(f"The lists have different commanders: {', '.join(new_list[0])}, and {', '.join(old_list[0])}.")
    changed = deck_diff_vs_base(old_list[1], new_list[1])
    # A card of the new list only lies in the library where one of the old list only did
    takes = dict(zip([c for c in changed["added"] if c not in old_list[1]], [c for c in changed["removed"] if c not in new_list[1]], strict=False))
    run = GameRun(config, {"old": str(Path(old).resolve()), **changed})
    planned = [Planned(f"{pod:03d}-{which}", {"pod": pod, "list": which}, config.seed + pod, dealt_opponents(config.opponents, config.seed, pod), deck=deck,
                       takes=takes if which == "new" else {})
               for pod in range(pods) for which, deck in zip(LISTS, (config.base_deck, old), strict=True)]
    halted = run.play(planned, _outcome, echo=echo, card_db=card_db, player=player)
    summary = compare_summary(run.design, run.rows)
    return run.conclude(summary, render_compare(summary), halted, echo)


def read_compare(out_dir: str | Path) -> dict:
    """The summary of the games a run has played so far, finished or not."""
    return compare_summary(*read_run(out_dir))


def compare_summary(design: Mapping, rows: Sequence[dict]) -> dict:
    """What each list did, and the difference within the pods that both have played."""
    played = {which: {r["pod"]: r for r in rows if r["kind"] == "played" and r["list"] == which} for which in LISTS}
    both = sorted(played["new"].keys() & played["old"].keys())

    def difference(measure: str) -> dict:
        within = [float(played["new"][pod][measure]) - float(played["old"][pod][measure]) for pod in both]
        interval = t_interval(within)
        return {"mean": sum(within) / len(within) if within else None, "se": standard_error(within),
                "ci95": list(interval) if interval else None, "p": one_sample_t(within, 0.0)[1]}

    def total(which: str) -> dict:
        games = list(played[which].values())
        return {"games": len(games), "wins": sum(g["won"] for g in games), "borda": sum(g["borda"] for g in games) / len(games) if games else None,
                "fallbacks": sum(g["fallbacks"] for g in games)}

    won = [(played["new"][pod]["won"], played["old"][pod]["won"]) for pod in both]
    return {
        "deck": next((r["deck"] for r in rows if r["kind"] == "played"), None), "added": design["added"], "removed": design["removed"],
        "pods": len(both), "lists": {which: total(which) for which in LISTS},
        "won": {"both": won.count((True, True)), "new only": won.count((True, False)), "old only": won.count((False, True)), "neither": won.count((False, False))},
        "wins": difference("won"), "borda": difference("borda"),
        "left_out_errors": sum(r["kind"] == "error" for r in rows), "llm_calls": sum(r["llm_calls"] for r in rows),
        "estimated_cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
    }


def render_compare(summary: dict) -> str:
    lines = [f"COMPARED: two lists of {summary['deck'] or 'the deck'} on {summary['pods']} pod(s), each played once with either"
             + (f"; {summary['left_out_errors']} game(s) broken off and left out" if summary["left_out_errors"] else ""),
             f"  In the new list: {', '.join(summary['added']) or 'nothing else'}", f"  In the old list: {', '.join(summary['removed']) or 'nothing else'}", ""]
    for which, row in summary["lists"].items():
        if row["games"]:
            lines.append(f"  {which}: won {row['wins']} of {row['games']} ({row['wins'] / row['games'] * 100:.0f}%), Borda {row['borda'] * 100:.1f}%, "
                         f"{row['fallbacks']} decisions left to Forge's AI")
    if summary["pods"]:
        lines += ["", "  Pods won: " + ", ".join(f"{who} {n}" for who, n in summary["won"].items())]
        for name, found in (("win rate", summary["wins"]), ("Borda", summary["borda"])):
            spread = (f" ±{found['se'] * 100:.1f} (95% CI {found['ci95'][0] * 100:+.1f} to {found['ci95'][1] * 100:+.1f}, p {p_text(found['p']).strip()})"
                      if found["ci95"] else "")
            lines.append(f"  New minus old, {name}: {found['mean'] * 100:+.1f} points{spread}")
    lines.append(f"  In all {summary['llm_calls']} model calls, ${summary['estimated_cost_usd']:.2f} estimated.")
    return "\n".join(lines)
