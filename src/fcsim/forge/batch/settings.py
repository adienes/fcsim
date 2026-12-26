"""How a run's games are played, whatever the run makes of them."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from ...agents import Budget, Runner, make_runner
from ...agents.stream import SESSION_TURNS
from ..engine.pool import WorkerPool
from ..seat.frames import ANSWER_FORM


@dataclass(kw_only=True)
class PlaySettings:
    """Who answers for the seats, with which model and at what cost, and how the games are dealt, ended and kept."""

    llm_seats: str = "0"  # the seats a pilot answers for (`decks.piloted_seats` reads it); Forge's AI plays the others
    pilot: str = "llm"  # that pilot: a model, or "random", a seeded random choice among the legal options
    backend: str = "claude"
    model: str | None = None
    effort: str | None = "medium"
    opponent_backend: str | None = None  # for the seats besides the one under test, where they are to differ from it
    opponent_model: str | None = None
    opponent_effort: str | None = None
    stream_json: bool = True  # a conversation is kept for each seat, and begun anew after `session_turns` decisions
    session_turns: int = SESSION_TURNS
    primers: bool | frozenset[str] = False  # for every deck that has one, or for these projects; they measured no better than none (2026-12)
    max_calls: int = 1800
    max_cost_usd: float | None = 10.0
    wait_for_limit: bool = False  # wait for a subscription limit to reset, where it would stop the run

    workers: int = 4
    max_rounds: int = 15
    timeout: int = 1800  # seconds of Forge's own time in a game, 0 for no limit; what a pilot takes to answer is not counted
    watchdog: float | None = None  # seconds after which a JVM that says nothing is killed (default: `timeout` and a minute)
    shuffle_seats: bool = True
    latin_square: bool = False  # every deck at every place at the table, in blocks of as many games as there are decks
    allow_illegal: bool = False
    ai_simulation: bool = False
    compact_jsonl: bool = False  # a line a game (`directory`)
    save_logs: bool | None = None  # Forge's log of each game; None: where a pilot plays, and in batches of a few games
    heap_mb: int = 2048
    forge_root: Path | None = None

    def __post_init__(self) -> None:
        if self.pilot not in ("llm", "random"):
            raise ValueError(f"Unknown pilot {self.pilot!r}: expected 'llm' or 'random'.")
        if self.latin_square and not self.shuffle_seats:
            raise ValueError("The seats cannot be kept and rotated (latin_square) at once.")
        if self.forge_root is not None:
            self.forge_root = Path(self.forge_root)

    def budget(self, *, calls: int = 0, cost_usd: float = 0.0) -> Budget:
        """The run's budget, with what it has spent before already counted."""
        return Budget(max_calls=self.max_calls, max_cost_usd=self.max_cost_usd, calls=calls, cost_usd=cost_usd)

    def pool(self) -> WorkerPool:
        return WorkerPool(self.workers, self.forge_root, heap_mb=self.heap_mb)

    def runners(self, budget: Budget, *, own: int = 0) -> Callable[[int], Runner]:
        """Makes the runner of each deck, by its place in the pod as given: `model` plays the one at place `own` (the deck
        under test comes first), `opponent_model` the others. A model belongs to its backend: on another it is that one's default."""

        def make(place: int) -> Runner:
            backend, model, effort = self.backend, self.model, self.effort
            if place != own:
                backend = self.opponent_backend or backend
                model = self.opponent_model or (model if backend == self.backend else None)
                effort = self.opponent_effort or effort
            return make_runner(backend, model=model, effort=effort, budget=budget, timeout=max(120, self.timeout),
                               persistent=self.stream_json, max_turns=self.session_turns, answer_form=ANSWER_FORM)

        return make

    def to_snapshot(self) -> dict:
        """The settings as a run's checkpoint has them."""
        return {f.name: _plain(getattr(self, f.name)) for f in fields(self)}


def _plain(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value.resolve())
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value
