"""How much the pilot matters: one seat a game, drawn at random, is played by the pilot under test, the others by another.

Every game is a different pod (one deck is in all of them, its three opponents are dealt from a gauntlet). The draw is what
makes the comparison fair: over the games the pilot under test gets good decks and bad ones, early turns and late, as
often as the pilots it plays against, so a pilot no better than theirs wins one game in four. The draw is evened out in
blocks of four games, in which the pilot under test sits once at each place at the table, and plays the deck that is in
every pod once. The place mattered while every pilot saw the same player listed first (until 2026-12-22), whom Haiku attacked
too often; who takes the first turn is Forge's own draw.
"""

from __future__ import annotations

import itertools
import json
import math
import random
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path

from ..cards import CardDatabase
from .evolve import EvolutionConfig, _write_json_atomic, game_records, resume_mismatches
from .pod import seat_order
from .report import _errored, _format_pval, _one_sample_t_test, wilson_ci
from .screen import game_echo, pair_opponents, play_one, play_out, read_rows, spent_budget

SEATS = 4
# What a resumed run must share with the run it resumes; the games, budget, workers and timeouts may change
_SAME = ("base_deck", "opponents", "seed", "pilot", "llm_seats", "max_rounds", "primers", "session_turns", "backend", "model",
         "effort", "opponent_backend", "opponent_model", "opponent_effort")


def drawn_decks(seed: int, block: int) -> list[int]:
    """For each game of a block of four, which of the pod's decks (0 is the one in every pod) the pilot under test plays:
    a different place at the table each game, and the deck in every pod once where the block's seatings allow it."""
    seatings = [seat_order(seed + SEATS * block + game, SEATS) for game in range(SEATS)]
    draws = [[seating[place] for seating, place in zip(seatings, places, strict=True)]
             for places in itertools.permutations(range(SEATS))]
    nearest = min(abs(draw.count(0) - 1) for draw in draws)
    return random.Random(f"pilots-{seed}-{block}").choice([draw for draw in draws if abs(draw.count(0) - 1) == nearest])


def _game_row(result: Mapping, own: int) -> dict:
    """What the comparison needs of one game: every seat's outcome, and which was played by the pilot under test."""
    game = next(iter(result["games"]), None)
    if game is None or game.get("stopped"):
        return {"kind": "stopped"}
    if _errored(game):
        return {"kind": "error", "error": str(game.get("error") or game.get("win_condition"))[:300]}
    models = (game.get("llm") or {}).get("by_seat") or {}
    seats = []
    for place, seat in enumerate(game["stats"]["seats"]):
        (record,) = game_records([game], seat["name"])
        used = models.get(seat["name"]) or {}
        seats.append({"deck": seat["name"], "place": place, "tested": seat["name"] == result["names"][own],
                      "in_every_pod": seat["name"] == result["names"][0], "won": record["won"], "borda": record["borda"],
                      "fallbacks": record["own_fallbacks"], "model": used.get("model"), "calls": used.get("calls"),
                      "cost_usd": used.get("estimated_cost_usd")})
    return {"kind": "played", "rounds": game["stats"].get("rounds"), "win_condition": game.get("win_condition"), "seats": seats}


def run_pilots(config: EvolutionConfig, games: int, *, player: Callable[..., dict] | None = None,
               card_db: CardDatabase | None = None, echo: Callable[[str], None] = lambda line: print(line, flush=True)) -> dict:
    """Play `games` games (rounded up to whole blocks of four), `config.model` in one seat and `config.opponent_model` in
    the others; `config.base_deck` is in every pod. The same command again goes on from the games in `out_dir`."""
    if len(config.opponents) < SEATS - 1:
        raise ValueError(f"At least {SEATS - 1} opponent decks are needed (got {len(config.opponents)}).")
    out_dir = config.out_dir
    design_path, rows_path = out_dir / "design.json", out_dir / "games.jsonl"
    snapshot = config.to_snapshot()
    if design_path.is_file():
        if differ := resume_mismatches(json.loads(design_path.read_text(encoding="utf-8"))["config"], snapshot, keys=_SAME):
            raise ValueError(f"Cannot go on with the run in {out_dir}: its games were played with other settings:\n"
                             + "".join(f"  - {d}\n" for d in differ) + "Pass the run's own settings, or choose another --out.")
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        _write_json_atomic(design_path, {"schema": 1, "created_at": datetime.now().isoformat(timespec="seconds"), "config": snapshot})

    blocks = max(1, math.ceil(games / SEATS))
    jobs = [(SEATS * block + i, own) for block in range(blocks) for i, own in enumerate(drawn_decks(config.seed, block))]
    rows = read_rows(rows_path)
    done = {r["game"] for r in rows if r["kind"] != "stopped"}
    todo = [job for job in jobs if job[0] not in done]
    if player is None:
        card_db = card_db or CardDatabase()
        budget = spent_budget(config, rows)

        def player(**game) -> dict:
            return play_one(config, card_db, budget, **game)

    def play(job: tuple[int, int]) -> tuple[dict, list[str] | None]:
        number, own = job
        where = out_dir / "games" / f"{number:03d}"
        where.mkdir(parents=True, exist_ok=True)
        seed = config.seed + number
        result = player(decks=[config.base_deck, *pair_opponents(config.opponents, config.seed, number)], own=own, seed=seed,
                        out_dir=where, echo=game_echo(echo, f"{number:03d}"))
        return {"game": number, "seed": seed, **_game_row(result, own), "cost_usd": result["cost_usd"],
                "llm_calls": result["llm_calls"], "batch_dir": result["batch_dir"]}, result["halted"]

    echo(f"{len(todo)} game(s) to play, {len(done)} already played")
    halted = play_out(todo, play, rows, rows_path, workers=config.workers)
    summary = pilots_summary(snapshot, rows, planned=len(jobs))
    if halted:
        summary["halted"] = halted
        echo(f"Stopped early; run the same command again to go on: {'; '.join(halted)}")
    _write_json_atomic(out_dir / "summary.json", summary)
    (out_dir / "report.md").write_text(render_pilots(summary) + "\n", encoding="utf-8")
    return summary


def read_pilots(out_dir: str | Path) -> dict:
    """The summary of the games a run has played so far, finished or not."""
    out_dir = Path(out_dir)
    config = json.loads((out_dir / "design.json").read_text(encoding="utf-8"))["config"]
    return pilots_summary(config, read_rows(out_dir / "games.jsonl"))


def _binomial_p(wins: int, n: int, share: float) -> float | None:
    """Two-sided exact p: how often chance alone gives a count of wins no likelier than this one."""
    if not n:
        return None
    chances = [math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) + k * math.log(share)
                        + (n - k) * math.log(1 - share)) for k in range(n + 1)]
    return min(1.0, sum(c for c in chances if c <= chances[wins] * (1 + 1e-9)))


def _strength(share: float) -> float | None:
    """How many times a rival's chance of winning a player has who wins this share of four-player games."""
    return (SEATS - 1) * share / (1 - share) if share < 1 else None


def _tally(seats: Sequence[Mapping]) -> dict:
    n = len(seats)
    return {"games": n, "wins": sum(s["won"] for s in seats), "borda": sum(s["borda"] for s in seats) / n if n else None,
            "fallbacks": sum(s["fallbacks"] for s in seats), "calls": sum(s["calls"] or 0 for s in seats),
            "cost_usd": round(sum(s["cost_usd"] or 0 for s in seats), 4)}


def pilots_summary(config: Mapping, rows: Sequence[dict], *, planned: int | None = None) -> dict:
    """The wins of the pilot under test against its even share of the games somebody won, and its Borda against par."""
    played = [r for r in rows if r["kind"] == "played"]
    tested = [s for r in played for s in r["seats"] if s["tested"]]
    others = [s for r in played for s in r["seats"] if not s["tested"]]
    decided = sum(any(s["won"] for s in r["seats"]) for r in played)
    wins = sum(s["won"] for s in tested)
    borda = [s["borda"] for s in tested]
    _, borda_p = _one_sample_t_test(borda, 0.5)
    mean = sum(borda) / len(borda) if borda else None
    low, high = wilson_ci(wins, decided)
    return {
        "tested": f"{config['model']} ({config['effort']})",
        "others": f"{config['opponent_model'] or config['model']} ({config['opponent_effort'] or config['effort']})",
        "games": len(played), "planned": planned, "decided": decided, "left_out_errors": sum(r["kind"] == "error" for r in rows),
        "wins": wins, "expected_wins": decided / SEATS, "win_ci": [low, high], "win_p": _binomial_p(wins, decided, 1 / SEATS),
        "strength": [_strength(x) for x in (wins / decided, low, high)] if decided else None,
        "borda": mean, "borda_p": borda_p,
        "borda_se": math.sqrt(sum((b - mean) ** 2 for b in borda) / (len(borda) - 1) / len(borda)) if len(borda) > 1 else None,
        "by_pilot": {"tested": _tally(tested), "others": _tally(others)},
        "deck_in_every_pod": {"name": next((s["deck"] for s in (*tested, *others) if s["in_every_pod"]), None),
                              "tested": _tally([s for s in tested if s["in_every_pod"]]),
                              "others": _tally([s for s in others if s["in_every_pod"]])},
        "by_place": [_tally([s for s in tested if s["place"] == place]) for place in range(SEATS)],
        "llm_calls": sum(r["llm_calls"] for r in rows), "estimated_cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
    }


def render_pilots(summary: dict) -> str:
    lines = [f"PILOTS: {summary['tested']} in one seat drawn at random, {summary['others']} in the others; {summary['games']} game(s)"
             + (f" of {summary['planned']} planned" if summary.get("planned") else "")
             + (f"; {summary['left_out_errors']} broken off and left out" if summary["left_out_errors"] else "")]
    if not summary["decided"]:
        return lines[0]

    def rate(tally: dict) -> str:
        if not tally["games"]:
            return "no games"
        return f"{tally['wins']} of {tally['games']} won ({tally['wins'] / tally['games'] * 100:.0f}%), Borda {tally['borda'] * 100:.1f}%"

    wins, n = summary["wins"], summary["decided"]
    low, high = summary["win_ci"]
    strength = [f"{x:.1f}" if x is not None else "any number of" for x in summary["strength"]]
    lines += [
        f"It won {wins} of the {n} games somebody won ({wins / n * 100:.0f}%, 95% CI {low * 100:.0f}-{high * 100:.0f}%), where an equal "
        f"pilot would win {summary['expected_wins']:.0f} (25%): {wins / summary['expected_wins']:.2f} times its share, p {_format_pval(summary['win_p']).strip()}.",
        f"That is {strength[0]} times each rival's chance of winning (95% CI {strength[1]}-{strength[2]}).",
        f"Its Borda is {summary['borda'] * 100:.1f}%" + (f" ±{summary['borda_se'] * 100:.1f}" if summary["borda_se"] is not None else "")
        + f" (par 50%), p {_format_pval(summary['borda_p']).strip()}.",
        "",
        f"  The pilot under test: {rate(summary['by_pilot']['tested'])}",
        f"  The others:           {rate(summary['by_pilot']['others'])}",
    ]
    deck = summary["deck_in_every_pod"]
    lines += [f"  {deck['name']}, played by it:    {rate(deck['tested'])}", f"  {deck['name']}, by the others:  {rate(deck['others'])}"]
    lines += [f"  It, listed {name}: {rate(tally)}" for name, tally in zip(("first", "second", "third", "last"), summary["by_place"], strict=True)]
    lines += ["", *(f"  {label}: {t['calls']} model calls, ${t['cost_usd']:.2f} estimated, {t['fallbacks']} decisions left to Forge's AI"
                    for label, t in (("Pilot under test", summary["by_pilot"]["tested"]), ("Others", summary["by_pilot"]["others"])))]
    lines.append(f"  In all {summary['llm_calls']} model calls, ${summary['estimated_cost_usd']:.2f} estimated.")
    return "\n".join(lines)
