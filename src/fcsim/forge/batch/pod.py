"""A pod's games on Forge, several at once, each written down as it ends."""

from __future__ import annotations

import secrets
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from ...agents import Budget, Halt, LimitReached, Runner
from ...cards import CardDatabase
from ..analysis.aggregate import aggregate_forge
from ..analysis.directory import BatchDirectory
from ..analysis.report import render_report
from ..engine.pool import WorkerPool, each
from ..engine.worker import ForgeWorker
from ..seat.pilots import Pilot, RandomPilot, RecordMismatch, SeatAgent, recorded_answers, telemetry
from ..seat.prompt import build_system_prompt
from .decks import load_pod_decks, piloted_seats
from .seating import Dealt, deal
from .settings import PlaySettings


class _Batch:
    """The pod, who pilots it, and what its games share while they are played: the directory, the budget, a reason to stop."""

    def __init__(self, decks: Sequence[str | Path], database: CardDatabase, settings: PlaySettings, *, games: int, seed: int, dealt: Sequence[Dealt] | None,
                 out_root: str | Path, go_on: bool, budget: Budget, runners: Callable[[int], Runner], takes: Mapping[str, str] | None, recorded: Path | None,
                 watch: Callable[[dict], None] | None, echo: Callable[[str], None]) -> None:
        self.settings, self.seed, self.takes = settings, seed, takes
        self.budget, self.runners, self.recorded, self.watch, self.echo = budget, runners, recorded, watch, echo
        self.pod = load_pod_decks(decks, database, primers=settings.primers, allow_illegal=settings.allow_illegal)
        self.names = [deck.name for deck in self.pod]
        self.piloted = piloted_seats(settings.llm_seats, self.names)
        self.dealt = dealt or deal(games, seed, len(self.pod), shuffle=settings.shuffle_seats, latin=settings.latin_square)
        self.keep_log = settings.save_logs if settings.save_logs is not None else bool(self.piloted) or (len(self.dealt) <= 5 and not settings.compact_jsonl)
        begun = BatchDirectory.begun(out_root, self.facts()) if go_on else None
        self.goes_on, self.done = begun is not None, begun.go_on() if begun else {}
        self.kept = begun or BatchDirectory.new(out_root, self.names, seed, compact=settings.compact_jsonl)
        self.printing, self.stop = threading.Lock(), threading.Event()
        self.halted: list[str] = []

    def facts(self) -> dict:
        s = self.settings
        return {
            "engine": "forge", "created_at": datetime.now().isoformat(timespec="seconds"), "games_requested": len(self.dealt),
            "workers": min(s.workers, len(self.dealt)), "base_seed": self.seed, "dealt": [asdict(game) for game in self.dealt], "max_rounds": s.max_rounds, "pilot": s.pilot,
            "ai_simulation": s.ai_simulation, "shuffle_seats": s.shuffle_seats, "latin_square": s.latin_square,
            "compact_jsonl": s.compact_jsonl, **({"takes": dict(self.takes)} if self.takes else {}),
            "seats": [{"name": deck.name, "path": deck.path, "commanders": deck.commanders, "tags": list(deck.tags),
                       "mode": "llm" if i in self.piloted else "ai", "has_primer": bool(deck.primer)} for i, deck in enumerate(self.pod)],
        }

    def say(self, line: str) -> None:
        with self.printing:
            self.echo(line)

    def play(self, worker: ForgeWorker, game: Dealt) -> dict:
        """The game, or, where the batch goes on with one broken off, the rest of it."""
        log = self.kept.decisions(_id(game)) if self.piloted else None
        try:
            return self._play(worker, game, log)
        except RecordMismatch as exc:
            self.say(f"  game {game.number}, seed={game.seed}, cannot go on from its record, so it is played again from the start: {exc}")
            log.rename(log.with_suffix(".unusable"))
            return self._play(worker, game, log)

    def _play(self, worker: ForgeWorker, game: Dealt, log: Path | None) -> dict:
        s = self.settings
        pilots = self._pilots(game, log) if log else {}

        def decide(frame: dict) -> dict:
            pilot = pilots.get(int(frame.get("seat", -1)))
            if pilot is None:
                return {"fallback_ai": True}
            if self.watch is not None:
                self.watch(frame)
            return pilot.decide(frame)

        try:
            result = worker.run_game(
                game_id=_id(game), seed=game.seed, max_rounds=s.max_rounds, timeout_seconds=s.timeout,
                seats=[self.pod[i].seat(piloted=i in self.piloted, takes=self.takes if i == 0 else None) for i in game.order],
                watchdog_seconds=s.watchdog, include_log=self.keep_log, ai_simulation=s.ai_simulation, on_decision=decide if pilots else None)
        except Halt as exc:
            if self.goes_on and isinstance(exc, RecordMismatch):
                raise
            result = {"kind": "game_result", "game_id": _id(game), "seed": game.seed} | self._halt(game, exc)
        finally:
            for pilot in pilots.values():
                pilot.close()
        tags = {deck.name: list(deck.tags) for deck in self.pod}
        for seat in (result.get("stats") or {}).get("seats") or []:
            seat["tags"] = tags.get(seat["name"], [])
        if pilots:
            result["llm"] = telemetry(pilots.values())
        self.kept.save(result, result.pop("log", None) or [])
        self.say(f"  [{game.number:>3}/{len(self.dealt)}] seed={game.seed} -> {_outcome(result)}")
        return result

    def _pilots(self, game: Dealt, log: Path) -> dict[int, Pilot]:
        """The pilots at the table, by their place at it, each with the answers it gave when this game was broken off."""
        past = recorded_answers(self.recorded or log) if self.recorded or self.goes_on and self.settings.pilot == "llm" else {}
        made: dict[int, Pilot] = {}
        for place, i in enumerate(game.order):
            if i not in self.piloted:
                continue
            deck = self.pod[i]
            common = {"seat_index": place, "name": deck.name, "decisions_log": log, "echo": self.say if len(self.dealt) == 1 else None, "notify": self.say}
            if self.settings.pilot == "random":
                made[place] = RandomPilot(**common, seed=f"pilot-{game.seed}-{place}")
            else:
                made[place] = SeatAgent(**common, runner=self.runners(i), wait_for_limit=self.settings.wait_for_limit,
                                        system_prompt=build_system_prompt(deck.name, deck.commanders, deck.listed, deck.primer),
                                        recorded=past.get(deck.name) or deque(), logged=not self.recorded)
        return made

    def _halt(self, game: Dealt, exc: Halt) -> dict:
        """A pilot can go no further: no more games are begun. What the game it came in is recorded with."""
        self.stop.set()
        why = str(exc)
        if isinstance(exc, LimitReached):
            hours, minutes = divmod(exc.seconds // 60, 60)
            self.halted.append(f"game {game.number}: subscription limit reached, resets in about {hours}h{minutes:02d}m: {why[:300].rstrip('.')}")
            return {"stopped": f"subscription limit: {why[:500]}", "resets_in_seconds": exc.seconds}
        self.halted.append(f"game {game.number}: {why[:300].rstrip('.')}")
        return {"stopped": f"{type(exc).__name__}: {why[:500]}"}


def _id(game: Dealt) -> str:
    return f"game-{game.number:03d}"


def play_batch(
    decks: Sequence[str | Path],
    database: CardDatabase,
    settings: PlaySettings,
    *,
    games: int = 1,
    seed: int | None = None,
    dealt: Sequence[Dealt] | None = None,
    own: int = 0,
    out_root: str | Path = "games",
    go_on: bool = False,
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

    `go_on`: with the same batch in `out_root`, where it was begun and broken off: its finished games stand, and one a limit or
    a kill stopped goes on from its last answer, at no cost up to there. Where Forge now asks something else than it did then
    (`RecordMismatch`), that game is played again from its start.

    `dealt`: the games to play, in the place of `games` from `seed` on. `pool`: the JVMs to play on, for a run of several batches; by default the batch has its own. `budget` and `runners` are the
    settings' own unless given (`own`: the deck that is under test). `takes`: for cards of the first deck, the card whose place
    in the shuffled library each has. `recorded`: the decisions log of this one game, whose answers are given again. `watch` is
    shown each question before its pilot is.
    """
    if not 2 <= len(decks) <= 4:
        raise ValueError("A Forge Commander pod takes 2 to 4 decks.")
    if recorded is not None and (len(dealt or ()) != 1 or settings.pilot != "llm"):
        raise ValueError("A recorded game is played again as one game, as it was dealt, with models for pilots.")
    seed = dealt[0].seed if dealt else seed if seed is not None else secrets.randbelow(2**31)
    budget = budget or settings.budget()
    batch = _Batch(decks, database, settings, games=games, seed=seed, dealt=dealt, out_root=out_root, go_on=go_on, budget=budget,
                   runners=runners or settings.runners(budget, own=own), takes=takes, recorded=recorded, watch=watch, echo=echo)
    facts = batch.facts()
    batch.kept.describe(facts)

    def job(game: Dealt) -> dict:
        with pool.worker() as worker:
            return batch.play(worker, game) if not batch.stop.is_set() else {}

    started = time.monotonic()
    with settings.pool() if pool is None else nullcontext(pool) as pool:
        todo = [game for game in batch.dealt if _id(game) not in batch.done]
        batch.say(f"{len(todo)} game(s)" + (f" of {len(batch.dealt)}, the others being played" if batch.done else "") + f", {min(len(todo), pool.size)} at once: "
                  + ", ".join(f"{name}({'LLM' if i in batch.piloted else 'AI'})" for i, name in enumerate(batch.names)))
        played = [game for game in each(todo, job, at_once=pool.size, stop=batch.stop) if game]
    if batch.halted:
        batch.say(f"Stopped early, {len(todo) - len(played)} game(s) not played: " + "; ".join(batch.halted)
                  + (". Run again after the reset, or with --wait-for-limit to wait for it." if any("subscription limit" in h for h in batch.halted) else "."))

    summary = aggregate_forge([batch.kept.path])
    summary |= {"directory": str(batch.kept.path), "names": batch.names, "wall_seconds": round(time.monotonic() - started, 2),
                **({"halted": batch.halted} if batch.halted else {}), "budget": budget.to_dict()}
    batch.kept.report(render_report(summary))
    batch.kept.describe(facts | {"wall_seconds": summary["wall_seconds"], "summary": {k: v for k, v in summary.items() if k != "cards"}})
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
