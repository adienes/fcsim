"""Games played one at a time to a drawn design, their rows written as they end: what `screen` and `calibrate` share."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from ...agents import Budget
from ...cards import CardDatabase
from ..batch.pod import play_forge_batch
from ..batch.records import load_games
from .config import EvolutionConfig, pilot_runners


def play_one(config: EvolutionConfig, card_db: CardDatabase, budget: Budget, decks: Sequence[Path], *, seed: int, out_dir: Path,
             echo: Callable[[str], None], own: int = 0, takes: Mapping[str, str] | None = None) -> dict:
    """One game of a pod as the config says, `model` playing the deck at place `own`: the game, the decks' names at the
    table in the order given, and what it cost now. A game broken off in `out_dir` (a limit, the budget, a kill) goes on
    from its last answer."""
    past = broken_off(out_dir) if config.pilot == "llm" else None
    spent = budget.child()  # what this game spent; games are played at once
    needs_runner = config.pilot == "llm" and config.llm_seats.strip().lower() not in ("", "none", "ai", "off")
    summary = play_forge_batch(
        list(decks), card_db, games=1, workers=1, seed=seed, llm_seats=config.llm_seats,
        runner_factory=pilot_runners(config, spent, own=own) if needs_runner else None, budget=spent, max_rounds=config.max_rounds,
        timeout_seconds=config.timeout, watchdog_seconds=config.watchdog, compact_jsonl=True, forge_root=config.forge_root,
        heap_mb=config.heap_mb, out_root=out_dir, wait_for_limit=config.wait_for_limit, pilot=config.pilot,
        library_keys=takes, save_logs=True, recorded=past, echo=echo,
    )
    batch = Path(summary["directory"])
    if past is not None and any(str(game.get("stopped", "")).startswith("RecordMismatch") for game in load_games([batch])):
        echo(f"seed={seed} cannot go on from its record, so it is played again from the start: {'; '.join(summary.get('halted') or [])}")
        for log in out_dir.glob("*/decisions/*.jsonl"):
            log.rename(log.with_suffix(".unusable"))
        return play_one(config, card_db, budget, decks, seed=seed, out_dir=out_dir, echo=echo, own=own, takes=takes)
    names = [seat["name"] for seat in json.loads((batch / "batch.json").read_text(encoding="utf-8"))["seats"]]
    return {"games": load_games([batch]), "names": names, "batch_dir": str(batch), "halted": summary.get("halted"),
            "cost_usd": spent.cost_usd, "llm_calls": spent.calls}


def broken_off(where: Path) -> Path | None:
    """The decisions log to go on from, for a game that has no result yet: the longest, since each attempt's log begins with
    the answers it was given from the one before."""
    logs = [(sum(1 for _ in log.open("rb")), log) for log in where.glob("*/decisions/*.jsonl")]
    return max(logs)[1] if logs else None


def play_out(jobs: Sequence, play: Callable[[Any], tuple[dict, list[str] | None]], rows: list[dict], rows_path: Path, *,
             workers: int) -> list[str]:
    """Play the jobs, several at once, adding each game's row to `rows` and its file as it ends. `play` gives the row and
    why the run must stop, if it must (a limit was reached): the games already begun finish, no more are begun, and the
    reasons are returned."""
    lock, stopped, halted = threading.Lock(), threading.Event(), []

    def one(job: Any) -> None:
        if stopped.is_set():
            return
        try:
            row, halt = play(job)
        except BaseException:
            stopped.set()  # a fault of the run, not of a game: the others finish, and it is raised
            raise
        with lock:
            rows.append(row)
            with rows_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            if halt or row["kind"] == "stopped":
                halted.extend(halt or [])
                stopped.set()

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for future in as_completed([pool.submit(one, job) for job in jobs]):
            future.result()
    return halted


def spent_budget(config: EvolutionConfig, rows: Sequence[Mapping]) -> Budget:
    """The run's budget with what its games have cost so far already counted."""
    return Budget(max_calls=config.max_calls, max_cost_usd=config.max_cost_usd, calls=sum(r["llm_calls"] for r in rows),
                  cost_usd=sum(r["cost_usd"] for r in rows))


def game_echo(echo: Callable[[str], None], label: str) -> Callable[[str], None]:
    """What a run of many games says of one: its result, and a game that is going on long."""
    return lambda line: echo(f"[{label}] {line.strip()}") if "seed=" in line or "topped" in line else None


def read_rows(path: Path) -> list[dict]:
    """The games played so far; a last line cut short by a kill is dropped, and its game played again."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows
