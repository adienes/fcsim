"""A run of single games to a design settled before the first: what `screen`, `compare` and `calibrate` share.

A run has a directory: the design (`design.json`), a folder for each game, a line for each game played (`games.jsonl`), and
what they came to (`summary.json`, `report.md`). The same command again goes on from there: games that ended are not played
again, one broken off goes on from its last answer, and what was spent counts.
"""

from __future__ import annotations

import random
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ...agents import Budget
from ...cards import CardDatabase
from ...files import add_line, read_json, read_lines, write_json
from ..analysis.directory import load_games
from ..analysis.records import errored
from ..batch.pod import play_batch
from ..engine.pool import WorkerPool, each
from .config import TuningConfig, resume_mismatches

Echo = Callable[[str], None]

# What a resumed run must share with the run it resumes; the games, budget, workers and timeouts may change
_SAME = ("base_deck", "opponents", "seed", "pilot", "llm_seats", "max_rounds", "primers", "session_turns", "backend", "model",
         "effort", "opponent_backend", "opponent_model", "opponent_effort")


def dealt_opponents(opponents: Sequence[Path], seed: int, pod: int) -> list[Path]:
    """A pod's three opponents: the gauntlet is dealt out in threes, reshuffled each time it runs out."""
    if len(opponents) < 3:
        raise ValueError(f"At least 3 opponent decks are needed (got {len(opponents)}).")
    pods = len(opponents) // 3
    order = list(opponents)
    random.Random(f"screen-pods-{seed}-{pod // pods}").shuffle(order)
    return order[3 * (pod % pods):][:3]


@dataclass(frozen=True)
class Planned:
    """A game of the design. `key` is what its row says of it, and no other game's; `label` names its folder."""

    label: str
    key: dict
    seed: int
    opponents: list[Path]
    deck: Path | None = None  # the first deck of the pod, where it is a file already
    listed: str = ""  # else its list, which is written to the game's folder
    own: int = 0  # the deck that `config.model` plays
    takes: Mapping[str, str] = field(default_factory=dict)  # see `play_batch`
    told: dict = field(default_factory=dict)  # what else its row says of how it was drawn


class GameRun:
    """The run in `config.out_dir`, begun or gone on with. Raises if the games there were played to another design."""

    def __init__(self, config: TuningConfig, design: dict, *, also: Sequence[str] = (), folder: str = "games") -> None:
        """`design`: what fixes the games besides the settings they are played with; `also`: settings that must stay as they
        were, besides those of every run. The games' folders are in `folder`."""
        self.config, self.folder = config, folder
        self.out_dir = config.out_dir
        self.design = {"schema": 1, "created_at": datetime.now().isoformat(timespec="seconds"), "config": config.to_snapshot(), **design}
        self.begun = (self.out_dir / "design.json").is_file()
        if self.begun:
            saved = read_json(self.out_dir / "design.json")
            differ = resume_mismatches(saved["config"], self.design["config"], keys=(*_SAME, *also))
            differ += [f"{key} changed" for key in design if saved[key] != design[key]]
            if differ:
                raise ValueError(f"Cannot go on with the run in {self.out_dir}: its games were played with other settings:\n"
                                 + "".join(f"  - {d}\n" for d in differ) + "Pass the run's own settings, or choose another --out.")
        self.rows: list[dict] = read_lines(self.out_dir / "games.jsonl")

    def keep_design(self) -> None:
        if not self.begun:
            write_json(self.out_dir / "design.json", self.design)
            self.begun = True

    def play(self, games: Sequence[Planned], outcome: Callable[[Planned, dict, list[str]], dict], *, echo: Echo,
             card_db: CardDatabase | None = None, player: Callable[..., dict] | None = None) -> list[str]:
        """Play those of the games that have no row yet, `config.workers` at once, adding each one's row as it ends; `outcome`
        gives what the row says of a finished game, from the game and the names of its decks. Returns why the run stopped
        early, if it did: a limit was reached, and the games already begun were finished. `player` stands in for Forge."""
        self.keep_design()
        done = {tuple(row[name] for name in games[0].key) for row in self.rows if row["kind"] != "stopped"} if games else set()
        todo = [game for game in games if tuple(game.key.values()) not in done]
        echo(f"{len(todo)} game(s) to play, {len(done)} already played")
        if not todo:
            return []
        budget = self.config.budget(calls=sum(r["llm_calls"] for r in self.rows), cost_usd=sum(r["cost_usd"] for r in self.rows))
        lock, stop = threading.Lock(), threading.Event()
        halted: list[str] = []
        with self.config.pool() as pool:
            player = player or ForgePlayer(self.config, card_db or CardDatabase(), budget, pool).play

            def one(game: Planned) -> None:
                where = self.out_dir / self.folder / game.label
                where.mkdir(parents=True, exist_ok=True)
                deck = game.deck or where / "deck.txt"
                if game.deck is None:
                    deck.write_text(game.listed, encoding="utf-8")
                played = player(decks=[deck, *game.opponents], own=game.own, takes=game.takes, seed=game.seed, out_dir=where,
                                echo=_quieter(echo, game.label))
                row = {**game.key, **game.told, "seed": game.seed, **_row(game, played, outcome), "cost_usd": played["cost_usd"],
                       "llm_calls": played["llm_calls"], "batch_dir": played["batch_dir"]}
                with lock:
                    self.rows.append(row)
                    add_line(self.out_dir / "games.jsonl", row)
                    if played["halted"] or row["kind"] == "stopped":
                        halted.extend(played["halted"] or [])
                        stop.set()

            each(todo, one, at_once=self.config.workers, stop=stop)
        return halted

    def conclude(self, summary: dict, report: str, halted: Sequence[str], echo: Echo) -> dict:
        """Write what the games came to."""
        if halted:
            summary = {**summary, "halted": list(halted)}
            echo(f"Stopped early; run the same command again to go on: {'; '.join(halted)}")
        write_json(self.out_dir / "summary.json", summary)
        (self.out_dir / "report.md").write_text(report + "\n", encoding="utf-8")
        return summary


def read_run(out_dir: str | Path) -> tuple[dict, list[dict]]:
    """A run's design and its rows so far, finished or not."""
    return read_json(Path(out_dir) / "design.json"), read_lines(Path(out_dir) / "games.jsonl")


def _row(game: Planned, played: dict, outcome: Callable[[Planned, dict, list[str]], dict]) -> dict:
    """`kind` is "played", "error" (the engine broke off) or "stopped" (a limit)."""
    result = next(iter(played["games"]), None)
    if result is None or result.get("stopped"):
        return {"kind": "stopped"}
    if errored(result):
        return {"kind": "error", "error": str(result.get("error") or result.get("win_condition"))[:300]}
    return {"kind": "played", **outcome(game, result, played["names"])}


def _quieter(echo: Echo, label: str) -> Echo:
    """What a run of many games says of one: its result, and a game that is going on long."""
    return lambda line: echo(f"[{label}] {line.strip()}") if "seed=" in line or "topped" in line else None


@dataclass(frozen=True)
class ForgePlayer:
    """Plays one game on Forge, on one of the run's JVMs and its budget."""

    config: TuningConfig
    card_db: CardDatabase
    budget: Budget
    pool: WorkerPool

    def play(self, *, decks: Sequence[Path], seed: int, out_dir: Path, echo: Echo, own: int = 0, takes: Mapping[str, str] | None = None) -> dict:
        """The game, the decks' names at the table in the order given, and what it cost now. One broken off in `out_dir` (a
        limit, the budget, a kill) goes on from its last answer."""
        past = _broken_off(out_dir) if self.config.pilot == "llm" else None
        spent = self.budget.child()  # what this game spent; games are played at once
        summary = play_batch(decks, self.card_db, self.config, seed=seed, own=own, out_root=out_dir, pool=self.pool, budget=spent,
                             takes=takes, recorded=past, echo=echo)
        games = load_games([summary["directory"]])
        if past is not None and any(str(game.get("stopped", "")).startswith("RecordMismatch") for game in games):
            echo(f"seed={seed} cannot go on from its record, so it is played again from the start: {'; '.join(summary.get('halted') or [])}")
            for log in out_dir.glob("*/decisions/*.jsonl"):
                log.rename(log.with_suffix(".unusable"))
            return self.play(decks=decks, seed=seed, out_dir=out_dir, echo=echo, own=own, takes=takes)
        return {"games": games, "names": summary["names"], "batch_dir": summary["directory"], "halted": summary.get("halted"),
                "cost_usd": spent.cost_usd, "llm_calls": spent.calls}


def _broken_off(where: Path) -> Path | None:
    """The decisions log to go on from, for a game that has no result yet: the longest, since each attempt's log begins with
    the answers it was given from the one before."""
    logs = [(sum(1 for _ in log.open("rb")), log) for log in where.glob("*/decisions/*.jsonl")]
    return max(logs)[1] if logs else None
