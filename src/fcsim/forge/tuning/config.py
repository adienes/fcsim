"""How a tuning run plays its games and what it holds fixed, and what a resumed run must share with the run it resumes."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..batch.settings import PlaySettings
from .rules import _BRACKET_LIMITS


@dataclass(kw_only=True)
class TuningConfig(PlaySettings):
    """What every run that compares lists or pilots is given: the deck, its opponents, where to write, and what a list of
    the deck must be."""

    base_deck: Path
    opponents: list[Path]
    out_dir: Path
    seed: int = 42
    target_bracket: int | None = 3
    locked_cards: frozenset[str] = frozenset()
    land_bounds: tuple[int, int] | None = (34, 40)
    check_forge_pool: bool = True
    compact_jsonl: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        self.base_deck, self.out_dir = Path(self.base_deck), Path(self.out_dir)
        self.opponents = [Path(p) for p in self.opponents]
        self.locked_cards = frozenset(self.locked_cards)
        if self.target_bracket is not None and self.target_bracket not in _BRACKET_LIMITS:
            raise ValueError(f"target_bracket must be 1..5 or None (got {self.target_bracket!r}).")
        if self.land_bounds is not None:
            low, high = self.land_bounds = (int(self.land_bounds[0]), int(self.land_bounds[1]))
            if low < 0 or high < low:
                raise ValueError("land_bounds must be (min_lands, max_lands) with 0 <= min <= max.")


@dataclass(kw_only=True)
class EvolutionConfig(TuningConfig):
    """What an evolution is given besides."""

    pool_cards: list[str]
    generations: int = 5
    population_size: int = 6
    elites: int = 2
    swaps_per_mutation: tuple[int, int] = (1, 3)
    crossover_rate: float = 0.4
    stage_games: tuple[int, ...] = (4, 8)
    preserve_roles: bool = True
    borda_weight: float = 0.6
    latin_square: bool = True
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
        super().__post_init__()
        self.pool_cards = list(self.pool_cards)
        self.swaps_per_mutation = (int(self.swaps_per_mutation[0]), int(self.swaps_per_mutation[1]))
        self.stage_games = tuple(int(g) for g in self.stage_games)
        for held, rule in (
            (self.generations >= 1, "generations must be >= 1."),
            (self.population_size >= 1, "population_size must be >= 1."),
            (0 <= self.elites <= self.population_size, "elites must satisfy 0 <= elites <= population_size."),
            (1 <= self.swaps_per_mutation[0] <= self.swaps_per_mutation[1], "swaps_per_mutation must be (min_swaps, max_swaps) with 1 <= min <= max."),
            (0.0 <= self.crossover_rate <= 1.0, "crossover_rate must be in [0.0, 1.0]."),
            (self.stage_games and min(self.stage_games) >= 1, "stage_games must be a non-empty tuple of positive integers."),
            (self.confirm_games >= 0, "confirm_games must be >= 0."),
            (0 <= self.pod_games <= 100, "pod_games must be in 0..100."),
            (0.0 <= self.borda_weight <= 1.0, "borda_weight must be in [0.0, 1.0]."),
        ):
            if not held:
                raise ValueError(rule)

    @property
    def batches_at_once(self) -> int:
        """How many batches may play together: with the games split into pods, as many as fill the workers."""
        return max(1, self.workers // self.pod_games) if self.pod_games else 1

    def to_snapshot(self) -> dict:
        return {**super().to_snapshot(), "pool_cards": sorted(self.pool_cards)}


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
