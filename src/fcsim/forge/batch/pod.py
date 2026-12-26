"""A pod's games on Forge, several at once, each written down as it ends."""

from __future__ import annotations

import secrets
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from ...agents import Budget, Halt, LimitReached, Runner
from ...cards import CardDatabase
from ..analysis.aggregate import aggregate_forge
from ..analysis.directory import BatchDirectory
from ..analysis.report import render_report
from ..engine.pool import WorkerPool, each
from ..engine.worker import ForgeWorker
from ..seat.pilots import Pilot, RandomPilot, SeatAgent, recorded_answers, telemetry
from ..seat.prompt import build_system_prompt
from .decks import load_pod_decks, piloted_seats
from .seating import Dealt, deal
from .settings import PlaySettings


def play_batch(
    decks: Sequence[str | Path],
    database: CardDatabase,
    settings: PlaySettings,
    *,
    games: int = 1,
    seed: int | None = None,
    own: int = 0,
    out_root: str | Path = "games",
    pool: WorkerPool | None = None,
    budget: Budget | None = None,
    runners: Callable[[int], Runner] | None = None,
    takes: Mapping[str, str] | None = None,
    recorded: Path | None = None,
    watch: Callable[[dict], None] | None = None,
    echo: Callable[[str], None] = lambda line: print(line, flush=True),
) -> dict:
    """Play `games` games of a pod of two to four decks and write them to a directory of their own under `out_root`. Returns
    what they came to (`aggregate_forge`), with `directory`, `names` (the decks' names at the table, in the order given) and,
    if it stopped early, why (`halted`).

    A pilot that can go no further (`Halt`: a subscription limit, the budget spent, an API that refuses every request) stops
    the batch: the game it came in is recorded as stopped and left out of the win rates, and no more games are begun.

    `pool`: the JVMs to play on, for a run of several batches; by default the batch has its own. `budget` and `runners` are the
    settings' own unless given (`own`: the deck that is under test). `takes`: for cards of the first deck, the card whose place
    in the shuffled library each has. `recorded` is the decisions log of this same game, broken off before its end: the
    models' answers in it are given again, and the game goes on from there. `watch` is shown each question before its pilot is.
    """
    if not 2 <= len(decks) <= 4:
        raise ValueError("A Forge Commander pod takes 2 to 4 decks.")
    if recorded is not None and (games != 1 or seed is None or settings.pilot != "llm"):
        raise ValueError("A recorded game goes on as one game, on its own seed, with models for pilots.")
    pod = load_pod_decks(decks, database, primers=settings.primers, allow_illegal=settings.allow_illegal)
    names = [deck.name for deck in pod]
    piloted = piloted_seats(settings.llm_seats, names)
    budget = budget or settings.budget()
    runners = runners or settings.runners(budget, own=own)
    answers = recorded_answers(recorded) if recorded is not None else {}
    seed = seed if seed is not None else secrets.randbelow(2**31)
    keep_log = settings.save_logs if settings.save_logs is not None else bool(piloted) or (games <= 5 and not settings.compact_jsonl)

    kept = BatchDirectory(out_root, names, seed, compact=settings.compact_jsonl)
    facts = {
        "engine": "forge", "created_at": datetime.now().isoformat(timespec="seconds"), "games_requested": games,
        "workers": min(settings.workers, games), "base_seed": seed, "max_rounds": settings.max_rounds, "pilot": settings.pilot,
        "ai_simulation": settings.ai_simulation, "shuffle_seats": settings.shuffle_seats, "latin_square": settings.latin_square,
        "compact_jsonl": settings.compact_jsonl, **({"takes": dict(takes)} if takes else {}),
        "seats": [{"name": deck.name, "path": deck.path, "commanders": deck.commanders, "tags": list(deck.tags),
                   "mode": "llm" if i in piloted else "ai", "has_primer": bool(deck.primer)} for i, deck in enumerate(pod)],
    }
    kept.describe(facts)
    printing, stop = threading.Lock(), threading.Event()
    halted: list[str] = []

    def say(line: str) -> None:
        with printing:
            echo(line)

    def pilots_of(game: Dealt, log: Path) -> dict[int, Pilot]:
        """The pilots at the table, by their place at it."""
        made: dict[int, Pilot] = {}
        for place, i in enumerate(game.order):
            if i not in piloted:
                continue
            common = {"seat_index": place, "name": names[i], "decisions_log": log, "echo": say if games == 1 else None, "notify": say}
            if settings.pilot == "random":
                made[place] = RandomPilot(**common, seed=f"pilot-{game.seed}-{place}")
            else:
                deck = pod[i]
                made[place] = SeatAgent(**common, runner=runners(i), wait_for_limit=settings.wait_for_limit,
                                        system_prompt=build_system_prompt(deck.name, deck.commanders, deck.listed, deck.primer),
                                        recorded=answers.get(deck.name) or deque())
        return made

    def play(worker: ForgeWorker, game: Dealt) -> dict:
        game_id = f"game-{game.number:03d}"
        pilots = pilots_of(game, kept.decisions(game_id)) if piloted else {}

        def decide(frame: dict) -> dict:
            pilot = pilots.get(int(frame.get("seat", -1)))
            if pilot is None:
                return {"fallback_ai": True}
            if watch is not None:
                watch(frame)
            return pilot.decide(frame)

        try:
            result = worker.run_game(
                game_id=game_id, seed=game.seed, max_rounds=settings.max_rounds, timeout_seconds=settings.timeout,
                seats=[pod[i].seat(piloted=i in piloted, takes=takes if i == 0 else None) for i in game.order],
                watchdog_seconds=settings.watchdog, include_log=keep_log, ai_simulation=settings.ai_simulation,
                on_decision=decide if pilots else None)
        except Halt as exc:
            stop.set()
            why = str(exc)
            result = {"kind": "game_result", "game_id": game_id, "seed": game.seed}
            if isinstance(exc, LimitReached):
                hours, minutes = divmod(exc.seconds // 60, 60)
                halted.append(f"game {game.number}: subscription limit reached, resets in about {hours}h{minutes:02d}m: {why[:300].rstrip('.')}")
                result |= {"stopped": f"subscription limit: {why[:500]}", "resets_in_seconds": exc.seconds}
            else:
                halted.append(f"game {game.number}: {why[:300].rstrip('.')}")
                result |= {"stopped": f"{type(exc).__name__}: {why[:500]}"}
        finally:
            for pilot in pilots.values():
                pilot.close()
        tags = {deck.name: list(deck.tags) for deck in pod}
        for seat in (result.get("stats") or {}).get("seats") or []:
            seat["tags"] = tags.get(seat["name"], [])
        if pilots:
            result["llm"] = telemetry(pilots.values())
        kept.save(result, result.pop("log", None) or [])
        say(f"  [{game.number:>3}/{games}] seed={game.seed} -> {_outcome(result)}")
        return result

    def job(game: Dealt) -> dict:
        with pool.worker() as worker:
            return play(worker, game) if not stop.is_set() else {}

    started = time.monotonic()
    with settings.pool() if pool is None else nullcontext(pool) as pool:
        say(f"{games} game(s), {min(games, pool.size)} at once: " + ", ".join(f"{name}({'LLM' if i in piloted else 'AI'})" for i, name in enumerate(names)))
        dealt = deal(games, seed, len(pod), shuffle=settings.shuffle_seats, latin=settings.latin_square)
        played = [game for game in each(dealt, job, at_once=pool.size, stop=stop) if game]
    if halted:
        say(f"Stopped early, {games - len(played)} game(s) not played: " + "; ".join(halted)
            + (". Run again after the reset, or with --wait-for-limit to wait for it." if any("subscription limit" in h for h in halted) else "."))

    summary = aggregate_forge([kept.path])
    summary |= {"directory": str(kept.path), "names": names, "wall_seconds": round(time.monotonic() - started, 2),
                **({"halted": halted} if halted else {}), "budget": budget.to_dict()}
    kept.report(render_report(summary))
    kept.describe(facts | {"wall_seconds": summary["wall_seconds"], "summary": {k: v for k, v in summary.items() if k != "cards"}})
    return summary


def _outcome(game: dict) -> str:
    """A game in a line, as it is said when it ends."""
    if game.get("stopped"):
        return f"STOPPED: {game['stopped'][:200]}"
    line = f"{game.get('winner') or 'DRAW':<16} R{(game.get('stats') or {}).get('rounds', 0):<2} ({(game.get('elapsed_ms') or 0) / 1000:.1f}s)"
    if llm := game.get("llm"):
        cost = llm["estimated_cost_usd"]
        line += f" | LLM {llm['calls']} calls ({'cost unknown' if cost is None else f'${cost:.2f}'})"
    return line
