"""How a tuning run plays its games and what it holds fixed, and what a resumed run must share with the run it resumes."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...agents import Budget, make_runner
from ...agents.stream import SESSION_TURNS
from .rules import _BRACKET_LIMITS


@dataclass
class EvolutionConfig:
    """Configuration for evolutionary Commander deck optimization on MTG Forge."""

    base_deck: Path
    pool_cards: list[str]
    opponents: list[Path]
    out_dir: Path
    generations: int = 5
    population_size: int = 6
    elites: int = 2
    swaps_per_mutation: tuple[int, int] = (1, 3)
    crossover_rate: float = 0.4
    stage_games: tuple[int, ...] = (4, 8)
    target_bracket: int | None = 3
    locked_cards: frozenset[str] = frozenset()
    land_bounds: tuple[int, int] | None = (34, 40)
    preserve_roles: bool = True
    borda_weight: float = 0.6
    seed: int = 42
    pilot: str = "llm"
    llm_seats: str = "0"
    workers: int = 4
    max_rounds: int = 15
    timeout: int = 1800
    watchdog: float | None = None
    primers: bool = False  # primers measured no better than none (2026-12); `--primers` turns them on
    stream_json: bool = True
    session_turns: int = SESSION_TURNS
    latin_square: bool = True
    compact_jsonl: bool = True
    ai_simulation: bool = False
    heap_mb: int = 2048
    forge_root: Path | None = None
    backend: str = "claude"
    model: str | None = None
    effort: str = "medium"
    max_calls: int = 1800
    max_cost_usd: float | None = 10.0
    opponent_backend: str | None = None
    opponent_model: str | None = None
    opponent_effort: str | None = None
    wait_for_limit: bool = False
    check_forge_pool: bool = True
    allow_invalid_base: bool = False  # evolve a base deck that fails validation; mutations then repair what swaps can
    confirm_games: int = 40  # the final best against the base, on games both play and neither was chosen on; 0 for none
    # The deck the confirmation measures the best against, when not the base: an earlier list, so that a run started from
    # a revised base still answers whether its result beats the list before the revision. Same commanders as the base.
    confirm_against: Path | None = None
    # Games per opponent pod inside a stage: a stage's games are split into blocks of about this many, each against its
    # own pod and seeds, every candidate on the same ones; blocks and candidates are played at once, up to `workers`
    # games. 0 plays a stage's games against one pod, one candidate at a time.
    pod_games: int = 0

    def __post_init__(self) -> None:
        self.base_deck = Path(self.base_deck)
        self.out_dir = Path(self.out_dir)
        self.opponents = [Path(p) for p in self.opponents]
        self.pool_cards = list(self.pool_cards)
        self.locked_cards = frozenset(self.locked_cards)
        self.swaps_per_mutation = (int(self.swaps_per_mutation[0]), int(self.swaps_per_mutation[1]))
        self.stage_games = tuple(int(g) for g in self.stage_games)
        if self.forge_root is not None:
            self.forge_root = Path(self.forge_root)
        if self.land_bounds is not None:
            self.land_bounds = (int(self.land_bounds[0]), int(self.land_bounds[1]))

        if self.generations < 1:
            raise ValueError("generations must be >= 1.")
        if self.population_size < 1:
            raise ValueError("population_size must be >= 1.")
        if not (0 <= self.elites <= self.population_size):
            raise ValueError("elites must satisfy 0 <= elites <= population_size.")
        if self.swaps_per_mutation[0] < 1 or self.swaps_per_mutation[1] < self.swaps_per_mutation[0]:
            raise ValueError("swaps_per_mutation must be (min_swaps, max_swaps) with 1 <= min <= max.")
        if not (0.0 <= self.crossover_rate <= 1.0):
            raise ValueError("crossover_rate must be in [0.0, 1.0].")
        if not self.stage_games or any(g < 1 for g in self.stage_games):
            raise ValueError("stage_games must be a non-empty tuple of positive integers.")
        if self.confirm_games < 0:
            raise ValueError("confirm_games must be >= 0.")
        if not (0 <= self.pod_games <= 100):
            raise ValueError("pod_games must be in 0..100.")
        if not (0.0 <= self.borda_weight <= 1.0):
            raise ValueError("borda_weight must be in [0.0, 1.0].")
        if self.pilot not in ("llm", "random"):
            raise ValueError(f"Unknown pilot {self.pilot!r}: expected 'llm' or 'random'.")
        if self.target_bracket is not None and self.target_bracket not in _BRACKET_LIMITS:
            raise ValueError(f"target_bracket must be 1..5 or None (got {self.target_bracket!r}).")
        if self.land_bounds is not None and (self.land_bounds[0] < 0 or self.land_bounds[1] < self.land_bounds[0]):
            raise ValueError("land_bounds must be (min_lands, max_lands) with 0 <= min <= max.")

    def to_snapshot(self) -> dict:
        return {
            "base_deck": str(self.base_deck.resolve()),
            "opponents": [str(p.resolve()) for p in self.opponents],
            "pool_cards": sorted(self.pool_cards),
            "out_dir": str(self.out_dir),
            "generations": self.generations,
            "population_size": self.population_size,
            "elites": self.elites,
            "swaps_per_mutation": list(self.swaps_per_mutation),
            "crossover_rate": self.crossover_rate,
            "stage_games": list(self.stage_games),
            "target_bracket": self.target_bracket,
            "locked_cards": sorted(self.locked_cards),
            "land_bounds": list(self.land_bounds) if self.land_bounds is not None else None,
            "preserve_roles": self.preserve_roles,
            "borda_weight": self.borda_weight,
            "seed": self.seed,
            "pilot": self.pilot,
            "llm_seats": self.llm_seats,
            "workers": self.workers,
            "max_rounds": self.max_rounds,
            "timeout": self.timeout,
            "primers": self.primers,
            "stream_json": self.stream_json,
            "latin_square": self.latin_square,
            "compact_jsonl": self.compact_jsonl,
            "backend": self.backend,
            "model": self.model,
            "effort": self.effort,
            "opponent_backend": self.opponent_backend,
            "opponent_model": self.opponent_model,
            "opponent_effort": self.opponent_effort,
            "session_turns": self.session_turns,
            "allow_invalid_base": self.allow_invalid_base,
            "confirm_games": self.confirm_games,
            "confirm_against": str(self.confirm_against) if self.confirm_against is not None else None,
            "pod_games": self.pod_games,
            "max_calls": self.max_calls,
            "max_cost_usd": self.max_cost_usd,
        }


# What a resumed run must share with the run it resumes: what fixes the seeds, pods and seats every candidate is measured
# on (common random numbers), the constraints every candidate is held to, and how games are played and scored. The
# budget, workers and timeouts may change, and so may the number of generations, which a resume extends.
_RESUME_KEYS = (
    "base_deck", "opponents", "pool_cards", "population_size", "elites", "swaps_per_mutation", "crossover_rate",
    "stage_games", "target_bracket", "locked_cards", "land_bounds", "preserve_roles", "allow_invalid_base",
    "borda_weight", "seed", "pilot", "llm_seats", "max_rounds", "primers", "latin_square", "session_turns",
    "backend", "model", "effort", "opponent_backend", "opponent_model", "opponent_effort", "pod_games",
)
_PATH_KEYS = frozenset({"base_deck", "opponents"})


def resume_mismatches(saved: dict, current: dict, *, keys: Sequence[str] = _RESUME_KEYS) -> list[str]:
    """The settings a resume would change, one line each; a checkpoint written before a key was recorded is not held to it."""

    def comparable(key: str, value: Any) -> Any:
        if key in _PATH_KEYS and value is not None:  # a checkpoint from before paths were stored resolved
            return [str(Path(v).resolve()) for v in value] if isinstance(value, list) else str(Path(value).resolve())
        return json.loads(json.dumps(value))  # tuples and lists alike, as the checkpoint has them

    return [
        f"{key}: {saved[key]!r} when the run began, {current.get(key)!r} now"
        for key in keys
        if key in saved and comparable(key, saved[key]) != comparable(key, current.get(key))
    ]


def pilot_runners(config: EvolutionConfig, budget: Budget | None, *, own: int = 0) -> Callable[[int, str], Any]:
    """Makes each deck's model runner as the config says: `model` plays the deck at place `own` of the pod as given (the
    deck under test comes first), `opponent_model` the others."""

    def make(orig_index: int, seat_name: str) -> Any:
        is_opp = orig_index != own
        backend = config.opponent_backend if (is_opp and config.opponent_backend) else config.backend
        model = (
            config.opponent_model
            if (is_opp and config.opponent_model)
            else (config.model if backend == config.backend else None)
        )
        return make_runner(
            backend,
            model=model,
            effort=config.opponent_effort if (is_opp and config.opponent_effort) else config.effort,
            budget=budget,
            timeout=max(120, config.timeout),
            persistent=config.stream_json,
            max_turns=config.session_turns,
        )

    return make


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
