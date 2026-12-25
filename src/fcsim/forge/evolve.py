"""Evolutionary / genetic deck-optimization engine for MTG Forge + LLM Commander playtesting.

Designed specifically for noisy, expensive 4-player Commander simulations:
- Common Random Numbers (CRN): all candidates within a generation & stage face the exact same
  opponent pods, seat rotations, and RNG seeds.
- Successive Halving: evaluates the full population on a short Stage 1 block, then advances only
  the top candidates to deeper Stage 2+ evaluation blocks.
- Composite Borda + Win-Rate fitness: leverages lower-variance placement signal alongside wins.
- Attribution-guided mutation: uses `stratified_card_attribution` from prior games, each card's delta shrunk by its
  standard error, to target underperforming cards for cuts while protecting strong performers, locked cards and the
  pieces of the base deck's declared combos.
- Role-preserving & curve-aware swaps with strict Commander legality, singleton, land-count, and
  Dec 14, 2026 WotC Bracket compliance (declared combos included) on every mutant and crossover child.
- Package-aware crossover combining non-overlapping winning diffs from two parent lists.
- The final best is chosen among decks measured on the same games, then confirmed against the base deck on fresh
  shared seeds: a paired difference with its standard error.
- Atomic checkpointing and resume from `out_dir/evolve_state.json`, refused when the settings that fix the seeds or
  the constraints differ; the budget counts across resumes, and a halted batch stops the run.
"""

from __future__ import annotations

import json
import math
import os
import random
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from ..agents import Budget, make_runner
from ..agents.stream import SESSION_TURNS
from ..cards import CardDatabase, Decklist, Entry, normalize_name, parse_decklist, read_decklist, resolve
from ..cards.brackets import classify_bracket, fits_bracket
from ..workshop.project import DeckProject, deck_argument
from ..workshop.static import primary_type, roles
from .pod import play_forge_batch
from .report import load_games
from .runtime import ForgeWorker
from .stats import _two_sided_t_p, borda_scores, extract_finish_order, stratified_card_attribution
from .tags import read_deck_combos

BASIC_LANDS: frozenset[str] = frozenset(
    {
        "Plains",
        "Island",
        "Swamp",
        "Mountain",
        "Forest",
        "Wastes",
        "Snow-Covered Plains",
        "Snow-Covered Island",
        "Snow-Covered Swamp",
        "Snow-Covered Mountain",
        "Snow-Covered Forest",
        "Snow-Covered Wastes",
    }
)
_BASIC_LANDS_NORM: frozenset[str] = frozenset(normalize_name(n) for n in BASIC_LANDS)

_BRACKET_LIMITS: dict[int, tuple[int | None, int | None]] = {
    # bracket: (max_game_changers, max_permanent_fast_mana); None = unlimited
    1: (0, 0),
    2: (0, 0),
    3: (3, 0),
    4: (6, 3),
    5: (None, None),
}

_INTERACTION_ROLES = frozenset({"removal", "counterspell", "wipe"})

# Cards that wait in hand for something to answer: interaction, and protection cast at instant speed. Held unplayed and
# seldom cast is how they look when they work, so neither counts against them.
_REACTIVE_ROLES = _INTERACTION_ROLES | {"protection"}
_PROTECTION = re.compile(r"\b(?:gains?|have|has)\b[^.]*?\b(?:hexproof|indestructible|shroud|protection from)\b|\bphases? out\b",
                         re.IGNORECASE)


def grants_protection(oracle_text: str) -> bool:
    """Whether a card's text protects permanents or a player: hexproof, indestructible, shroud, protection, phasing out."""
    return bool(_PROTECTION.search(oracle_text))


def _card_roles(card: Any) -> set[str]:
    """`workshop.static.roles`, and `protection` for a protection spell cast at instant speed (Heroic Intervention,
    Teferi's Protection): an equipment that grants hexproof is not held for a response."""
    found = roles(card)
    if ("Instant" in card.types or "Flash" in card.keywords) and grants_protection(card.text):
        found.add("protection")
    return found

DECK_SIZE = 100  # a Commander deck: its commanders and its main deck together

# The rules text that lifts the singleton rule for a card: "A deck can have any number of cards named Relentless Rats",
# "A deck can have up to nine cards named Nazgûl".
_COPY_LIMIT = re.compile(r"\bA deck can have (?:any number of|up to (\w+)) cards? named\b", re.IGNORECASE)
_NUMBER_WORDS = {word: n for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split())}


def copy_limit(oracle_text: str) -> int | None:
    """How many cards of one name a deck may have by the card's own text: None for any number, 1 when the text says
    nothing (the singleton rule). A number the text spells in a way not understood here counts as 1, the strict reading."""
    found = _COPY_LIMIT.search(oracle_text)
    if found is None:
        return 1
    if found.group(1) is None:
        return None
    word = found.group(1).lower()
    return int(word) if word.isdigit() else _NUMBER_WORDS.get(word, 1)


def _bracket_signals(card_names: Sequence[str], card_db: CardDatabase | None) -> tuple[bool, int]:
    """Detect mass land denial and extra-turn card counts when `card_db` is available."""
    if card_db is None:
        return False, 0
    has_mld = False
    extra_turns = 0
    for name in card_names:
        card = card_db.find(name)
        if card is None:
            continue
        card_roles = roles(card)
        if "mass_land_denial" in card_roles:
            has_mld = True
        if "extra_turn" in card_roles:
            extra_turns += 1
    return has_mld, extra_turns


def two_card_combo_present(card_names: Sequence[str], combos: Sequence[Sequence[str]] | None) -> bool | None:
    """Whether a declared two-card combo is wholly in the deck; None when no combos were declared (unchecked)."""
    if combos is None:
        return None
    names = {normalize_name(card) for card in card_names}
    return any(len(combo) == 2 and all(normalize_name(card) in names for card in combo) for combo in combos)


def combo_locks(combos: Sequence[Sequence[str]] | None, main_cards: Sequence[str]) -> frozenset[str]:
    """The pieces of the declared combos that the deck runs. Locked, so no mutation or crossover splits a combo: a combo
    piece is judged by its combo, which a per-card cut cannot see."""
    in_deck = {normalize_name(card): card for card in main_cards}
    return frozenset(in_deck[norm] for combo in combos or () for card in combo if (norm := normalize_name(card)) in in_deck)


def classify_deck_bracket(card_names: Sequence[str], *, card_db: CardDatabase | None = None,
                          combos: Sequence[Sequence[str]] | None = None) -> dict:
    """Classify a Commander deck under Dec 14, 2026 WotC bracket rules via `fcsim.cards.brackets`."""
    has_mld, extra_turns = _bracket_signals(card_names, card_db)
    return classify_bracket(card_names, has_mld=has_mld, extra_turn_count=extra_turns,
                            has_two_card_combo=two_card_combo_present(card_names, combos))


def check_bracket_compliance(
    card_names: Sequence[str],
    target_bracket: int,
    *,
    card_db: CardDatabase | None = None,
    combos: Sequence[Sequence[str]] | None = None,
) -> tuple[bool, list[str]]:
    """Return `(ok, reasons)` checking whether `card_names` fits `target_bracket`."""
    if target_bracket not in _BRACKET_LIMITS:
        return False, [f"Unknown target bracket {target_bracket!r}; expected 1..5."]
    has_mld, extra_turns = _bracket_signals(card_names, card_db)
    return fits_bracket(card_names, target_bracket, has_mld=has_mld, extra_turn_count=extra_turns,
                        has_two_card_combo=two_card_combo_present(card_names, combos))


# ---------------------------------------------------------------------------
# Configuration & Pool Loading
# ---------------------------------------------------------------------------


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


def load_pool_file(path: str | Path) -> list[str]:
    """Load candidate pool card names from a plain list or MTGO/Moxfield decklist file.

    Ignores blank lines and `#` / `//` comment lines, strips optional quantities and set tags,
    and deduplicates while preserving order.
    """
    raw_text = Path(path).read_text(encoding="utf-8-sig")
    cleaned_lines: list[str] = []
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        cleaned_lines.append(line)
    if not cleaned_lines:
        return []
    dl = parse_decklist("\n".join(cleaned_lines))
    names: list[str] = []
    seen: set[str] = set()
    for entry in (*dl.main, *dl.sideboard, *dl.commanders):
        norm = normalize_name(entry.name)
        if norm not in seen:
            seen.add(norm)
            names.append(entry.name)
    return names


def validate_pool_cards(
    pool_cards: Sequence[str],
    commanders: Sequence[str],
    *,
    card_db: CardDatabase | None = None,
    forge_root: str | Path | None = None,
    check_forge: bool = False,
) -> tuple[list[str], list[str]]:
    """Filter a candidate gene pool for singleton, color identity, Commander legality, and Forge DB availability.

    Returns `(valid_cards, rejection_notes)`.
    """
    commander_norms = {normalize_name(c) for c in commanders}
    commander_identity: frozenset[str] = frozenset()
    if card_db is not None and commanders:
        colors: set[str] = set()
        for cname in commanders:
            card = card_db.find(cname)
            if card is not None:
                colors.update(card.color_identity)
        commander_identity = frozenset(colors)

    valid: list[str] = []
    rejected: list[str] = []
    seen: set[str] = set()

    for raw_name in pool_cards:
        name = raw_name.strip()
        if not name:
            continue
        norm = normalize_name(name)
        if norm in seen:
            rejected.append(f"{name}: duplicate in pool")
            continue
        if norm in commander_norms:
            rejected.append(f"{name}: already in command zone")
            continue
        seen.add(norm)

        if card_db is not None:
            card = card_db.find(name) or card_db.alias(name, online=False)
            if card is None:
                rejected.append(f"{name}: unknown card in CardDatabase")
                continue
            if card.legality != "legal":
                rejected.append(f"{card.name}: not legal in Commander ({card.legality})")
                continue
            if commanders and (extra := set(card.color_identity) - commander_identity):
                rejected.append(f"{card.name}: color identity {'/'.join(sorted(extra))} outside commander identity")
                continue
            canonical_norm = normalize_name(card.name)
            if canonical_norm in commander_norms:
                rejected.append(f"{card.name}: already in command zone")
                continue
            valid.append(card.name)
        else:
            valid.append(name)

    if check_forge and valid:
        with ForgeWorker(forge_root) as worker:
            res = worker.check_cards(valid)
        missing = {normalize_name(m) for m in (res.get("missing") or [])}
        if missing:
            kept: list[str] = []
            for card_name in valid:
                if normalize_name(card_name) in missing:
                    rejected.append(f"{card_name}: missing in MTG Forge card database")
                else:
                    kept.append(card_name)
            valid = kept

    return valid, rejected


# ---------------------------------------------------------------------------
# Role, Land, and Decklist Helpers
# ---------------------------------------------------------------------------


def _is_basic_land(name: str, card_db: CardDatabase | None = None) -> bool:
    if normalize_name(name) in _BASIC_LANDS_NORM:
        return True
    if card_db is not None:
        card = card_db.find(name)
        if card is not None:
            return card.is_basic
    return False


def _is_land_name(
    name: str,
    *,
    card_db: CardDatabase | None = None,
    land_cards: AbstractSet[str] | None = None,
    role_map: dict[str, Any] | None = None,
) -> bool:
    norm = normalize_name(name)
    if land_cards is not None and (name in land_cards or norm in {normalize_name(c) for c in land_cards}):
        return True
    if role_map is not None:
        info = role_map.get(name)
        if isinstance(info, str):
            if info.casefold() == "land":
                return True
        elif isinstance(info, dict):
            if info.get("is_land") is True or str(info.get("role", "")).casefold() == "land":
                return True
            if info.get("is_land") is False:
                return False
    if card_db is not None:
        card = card_db.find(name)
        if card is not None:
            return card.is_land
    return norm in _BASIC_LANDS_NORM


def _extract_role_and_mv(
    name: str,
    *,
    role_map: dict[str, Any] | None = None,
    card_db: CardDatabase | None = None,
) -> tuple[str, float | None, bool]:
    """Return `(coarse_role, mana_value_or_none, is_land)` for a card."""
    if role_map is not None and name in role_map:
        entry = role_map[name]
        if isinstance(entry, str):
            r = entry.casefold()
            return r, None, (r == "land")
        if isinstance(entry, dict):
            r = str(entry.get("role") or "synergy").casefold()
            mv = entry.get("mana_value")
            mv_f = float(mv) if mv is not None else None
            is_l = bool(entry.get("is_land", r == "land"))
            return r, mv_f, is_l

    if card_db is not None:
        card = card_db.find(name)
        if card is not None:
            if card.is_land:
                return "land", 0.0, True
            found = _card_roles(card)
            if "ramp" in found:
                coarse = "ramp"
            elif found & _INTERACTION_ROLES:
                coarse = "interaction"
            elif "draw" in found:
                coarse = "draw"
            elif "tutor" in found:
                coarse = "tutor"
            else:
                coarse = "synergy"
            return coarse, float(card.mana_value), False

    if normalize_name(name) in _BASIC_LANDS_NORM:
        return "land", 0.0, True
    return "synergy", None, False


def build_role_map(card_names: Iterable[str], card_db: CardDatabase | None = None) -> dict[str, dict]:
    """Classify cards into functional roles (`land`, `ramp`, `interaction`, `draw`, `tutor`, `synergy`) + mana value."""
    out: dict[str, dict] = {}
    for name in card_names:
        if name in out:
            continue
        if card_db is not None and (card := card_db.find(name)) is not None:
            found = _card_roles(card)
            if card.is_land:
                coarse = "land"
            elif "ramp" in found:
                coarse = "ramp"
            elif found & _INTERACTION_ROLES:
                coarse = "interaction"
            elif "draw" in found:
                coarse = "draw"
            elif "tutor" in found:
                coarse = "tutor"
            else:
                coarse = "synergy"
            out[name] = {
                "role": coarse,
                "roles": sorted(found),
                "is_land": card.is_land,
                "mana_value": float(card.mana_value),
                "primary_type": primary_type(card),
            }
        else:
            is_l = normalize_name(name) in _BASIC_LANDS_NORM
            out[name] = {
                "role": "land" if is_l else "synergy",
                "roles": [],
                "is_land": is_l,
                "mana_value": 0.0 if is_l else None,
                "primary_type": "Land" if is_l else "Other",
            }
    return out


def format_decklist_mtgo(commanders: Sequence[str], main_cards: Sequence[str]) -> str:
    """Serialize `(commanders, main_cards)` into canonical MTGO decklist text."""
    main_counts = Counter(main_cards)
    cmd_entries = tuple(Entry(1, name, 0) for name in commanders)
    main_entries = tuple(Entry(count, name, 0) for name, count in main_counts.items())
    return Decklist(commanders=cmd_entries, main=main_entries).to_mtgo()


def deck_diff_vs_base(base_main: Sequence[str], cand_main: Sequence[str]) -> dict[str, list[str]]:
    """Compute exact multiset diff `(removed, added)` of `cand_main` relative to `base_main`."""
    base_c = Counter(base_main)
    cand_c = Counter(cand_main)
    removed = sorted((base_c - cand_c).elements())
    added = sorted((cand_c - base_c).elements())
    return {"removed": removed, "added": added}


def _deck_signature(main_cards: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted(normalize_name(c) for c in main_cards))


def compute_fitness(win_rate: float, avg_borda: float, *, borda_weight: float = 0.6) -> float:
    """Composite Commander fitness combining lower-variance Borda placement and binary win rate."""
    return round(borda_weight * float(avg_borda) + (1.0 - borda_weight) * float(win_rate), 6)


# ---------------------------------------------------------------------------
# Core Genetic Operators (Pure, Unit-Testable)
# ---------------------------------------------------------------------------


def validate_candidate(
    commanders: Sequence[str],
    main_cards: Sequence[str],
    *,
    target_bracket: int | None = 3,
    locked_cards: AbstractSet[str] = frozenset(),
    land_bounds: tuple[int, int] | None = None,
    card_db: CardDatabase | None = None,
    land_cards: AbstractSet[str] | None = None,
    role_map: dict[str, Any] | None = None,
    combos: Sequence[Sequence[str]] | None = None,
) -> tuple[bool, list[str]]:
    """Validate a candidate Commander deck against size, singleton, locked cards, land bounds, legality, and bracket rules.
    `combos` are the base deck's declared combos (deck.toml): without them two-card combos go unchecked."""
    issues: list[str] = []

    if not commanders:
        issues.append("Deck must have at least 1 commander.")
    elif len(commanders) > 2:
        issues.append(f"Deck has {len(commanders)} commanders; maximum is 2.")

    total = len(commanders) + len(main_cards)
    if total != DECK_SIZE:
        issues.append(f"Deck has {total} cards including commanders; expected exactly {DECK_SIZE}.")

    # Singleton check: basic lands are exempt, and a card's own text may allow more copies (when card_db is available)
    norm_counts: Counter[str] = Counter()
    display_name: dict[str, str] = {}
    for name in (*commanders, *main_cards):
        norm = normalize_name(name)
        norm_counts[norm] += 1
        display_name.setdefault(norm, name)

    for norm, count in norm_counts.items():
        if count <= 1:
            continue
        name = display_name[norm]
        if _is_basic_land(name, card_db=card_db):
            continue
        card = card_db.find(name) if card_db is not None else None
        limit = copy_limit(card.text) if card is not None else 1
        if limit is None or count <= limit:
            continue
        allowed = "" if limit == 1 else f" (its text allows {limit})"
        issues.append(f"Singleton violation: {count} copies of {name}{allowed}.")

    # Locked cards check
    if locked_cards:
        present = set(norm_counts.keys())
        for locked in sorted(locked_cards):
            if normalize_name(locked) not in present:
                issues.append(f"Locked card missing: {locked}.")

    # Land bounds check
    if land_bounds is not None:
        lo, hi = land_bounds
        n_lands = sum(
            1
            for name in main_cards
            if _is_land_name(name, card_db=card_db, land_cards=land_cards, role_map=role_map)
        )
        if not (lo <= n_lands <= hi):
            issues.append(f"Land count {n_lands} outside allowed bounds [{lo}, {hi}].")

    # CardDatabase legality & color identity check (only for cards present in card_db)
    if card_db is not None:
        cmd_cards = [card_db.find(c) for c in commanders]
        resolved_cmds = [c for c in cmd_cards if c is not None]
        identity = frozenset(col for c in resolved_cmds for col in c.color_identity) if resolved_cmds else None
        for name in main_cards:
            card = card_db.find(name)
            if card is None:
                continue
            if card.legality != "legal":
                issues.append(f"{card.name} is not legal in Commander ({card.legality}).")
            if identity is not None and (extra := set(card.color_identity) - identity):
                issues.append(
                    f"{card.name} color identity ({'/'.join(sorted(extra))}) outside commander identity."
                )

    # Dec 14, 2026 WotC Bracket compliance check
    if target_bracket is not None:
        ok_b, b_reasons = check_bracket_compliance([*commanders, *main_cards], target_bracket, card_db=card_db,
                                                   combos=combos)
        if not ok_b:
            issues.extend(b_reasons)

    return len(issues) == 0, issues


def reactive_cards(
    card_names: Iterable[str],
    *,
    role_map: dict[str, Any] | None = None,
    card_db: CardDatabase | None = None,
) -> frozenset[str]:
    """The reactive cards among `card_names`: removal, counterspells, wipes and instant-speed protection."""
    found: set[str] = set()
    for name in card_names:
        entry = role_map.get(name) if role_map is not None else None
        if isinstance(entry, str):
            card_roles = {entry.casefold()}
        elif isinstance(entry, dict):
            card_roles = {str(entry.get("role") or "").casefold(), *map(str, entry.get("roles") or ())}
        elif card_db is not None and (card := card_db.find(name)) is not None:
            card_roles = _card_roles(card)
        else:
            card_roles = set()
        if card_roles & (_REACTIVE_ROLES | {"interaction"}):
            found.add(name)
    return frozenset(found)


# A card's effect on winning and its standard error, best estimand first: the initial-position ITT is unconfounded by
# draw speed, the draw-turn stratified delta is not. A delta that comes without its error is not used.
_CARD_EFFECTS = (("pos_itt_wr_delta", "pos_itt_wr_se"), ("stratified_wr_delta", "stratified_wr_se"))


def shrunk_card_effects(attribution: dict[str, dict] | None) -> dict[str, float]:
    """Each card's win-rate delta, shrunk toward zero by its standard error (empirical Bayes), by normalized name:
    delta * tau² / (tau² + se²), where tau², the spread of the cards' true effects, is how far the deck's deltas spread
    beyond their errors (method of moments). A card seen in three games has a wide error and keeps little of its delta.
    When the deltas spread no wider than their errors, tau² is 0 and every effect is 0: below the noise floor, single
    cards cannot be told apart, and the cut chances say so."""
    measured: dict[str, tuple[float, float]] = {}
    for name, stats in (attribution or {}).items():
        if not isinstance(stats, dict):
            continue
        for delta_key, se_key in _CARD_EFFECTS:
            delta, se = stats.get(delta_key), stats.get(se_key)
            if delta is not None and se is not None and float(se) > 0.0:
                measured[normalize_name(name)] = (float(delta), float(se))
                break
    if not measured:
        return {}
    n = len(measured)
    tau2 = max(0.0, sum(d * d for d, _ in measured.values()) / n - sum(se * se for _, se in measured.values()) / n)
    return {norm: delta * tau2 / (tau2 + se * se) for norm, (delta, se) in measured.items()}


def compute_cut_weights(
    main_cards: Sequence[str],
    attribution: dict[str, dict] | None,
    *,
    locked_cards: AbstractSet[str] = frozenset(),
    land_cards: AbstractSet[str] = frozenset(),
    reactive: AbstractSet[str] = frozenset(),
) -> list[float]:
    """Compute per-slot cut weights guided by `stratified_card_attribution`.

    - Locked cards always receive weight `0.0` (never cut).
    - When `attribution` is empty/None, all unlocked cards receive uniform weight `1.0`.
    - Otherwise a card's weight is `exp(-4 * effect)`, its win-rate delta shrunk by its standard error
      (`shrunk_card_effects`): measured losers are cut more, measured winners less, and noise moves nothing.
    - A card held dead in hand, or seen and never cast, is cut more, unless it is `reactive` (removal, counterspells,
      wipes, instant-speed protection): waiting for something to answer is their job, and how often they are cast
      measures how often that came, not what they are worth.
    """
    locked_norms = {normalize_name(c) for c in locked_cards}
    land_norms = {normalize_name(c) for c in land_cards}
    reactive_norms = {normalize_name(c) for c in reactive}

    if not attribution:
        return [0.0 if normalize_name(c) in locked_norms else 1.0 for c in main_cards]

    attr_by_norm: dict[str, dict] = {normalize_name(k): v for k, v in attribution.items() if isinstance(v, dict)}
    effects = shrunk_card_effects(attribution)

    weights: list[float] = []
    for name in main_cards:
        norm = normalize_name(name)
        if norm in locked_norms:
            weights.append(0.0)
            continue

        stats = attr_by_norm.get(norm)
        if not stats:
            weights.append(0.5 if norm in land_norms else 1.0)
            continue

        w = math.exp(-4.0 * effects.get(norm, 0.0))

        if norm not in reactive_norms:
            seen = stats.get("seen")
            conf = min(1.0, float(seen) / 5.0) if (seen is not None and seen > 0) else 1.0
            dead = stats.get("avg_dead_turns")
            if dead is not None and float(dead) > 1.0:
                w *= 1.0 + 0.4 * min(float(dead) - 1.0, 5.0) * conf
            played = stats.get("played")
            if seen is not None and seen >= 2 and played is not None and played == 0:
                w *= 1.3

        if norm in land_norms:
            # Dampen land churn relative to spells unless the land has poor stats
            w *= 0.5

        weights.append(max(0.05, min(10.0, round(w, 6))))

    return weights


def mutate_deck(
    parent_main: Sequence[str],
    pool_cards: Sequence[str],
    *,
    rng: random.Random,
    n_swaps: int = 1,
    attribution: dict[str, dict] | None = None,
    locked_cards: AbstractSet[str] = frozenset(),
    role_map: dict[str, Any] | None = None,
    preserve_roles: bool = True,
    target_bracket: int | None = 3,
    land_bounds: tuple[int, int] | None = None,
    commanders: Sequence[str] = (),
    card_db: CardDatabase | None = None,
    combos: Sequence[Sequence[str]] | None = None,
    max_attempts: int = 80,
) -> tuple[list[str], list[tuple[str, str]]]:
    """Mutate `parent_main` by performing up to `n_swaps` valid swaps from `pool_cards`.

    Guarantees that if the parent is valid, the returned deck satisfies singleton, locked cards,
    land bounds, and Dec 14, 2026 WotC bracket rules. Prefers same-role and curve-adjacent
    replacements when `preserve_roles=True`.
    """
    current = list(parent_main)
    swaps: list[tuple[str, str]] = []
    if n_swaps <= 0 or not current or not pool_cards:
        return current, swaps

    cmd_norms = {normalize_name(c) for c in commanders}
    locked_norms = {normalize_name(c) for c in locked_cards}

    all_names = set(current) | set(pool_cards)
    land_cards = {
        name
        for name in all_names
        if _is_land_name(name, card_db=card_db, role_map=role_map)
    }

    # Check whether the parent starts valid (so we can repair an invalid parent if needed)
    parent_valid, parent_issues = validate_candidate(
        commanders,
        current,
        target_bracket=target_bracket,
        locked_cards=locked_cards,
        land_bounds=land_bounds,
        card_db=card_db,
        land_cards=land_cards,
        role_map=role_map,
        combos=combos,
    )
    current_issue_count = len(parent_issues)

    protected_indices: set[int] = set()  # don't immediately re-cut cards added in this same mutation
    reactive = reactive_cards(all_names, role_map=role_map, card_db=card_db)

    for _ in range(n_swaps):
        weights = compute_cut_weights(
            current,
            attribution,
            locked_cards=locked_cards,
            land_cards=land_cards,
            reactive=reactive,
        )
        for idx in protected_indices:
            if 0 <= idx < len(weights):
                weights[idx] = 0.0

        # If parent currently violates bracket rules, strongly prioritize cutting violating cards
        if not parent_valid and target_bracket is not None:
            info = classify_deck_bracket([*commanders, *current], card_db=card_db, combos=combos)
            max_gc, max_pfm = _BRACKET_LIMITS[target_bracket]
            violating: set[str] = set()
            if max_pfm is not None and len(info.get("permanent_fast_mana") or []) > max_pfm:
                violating.update(normalize_name(c) for c in (info.get("permanent_fast_mana") or []))
            if max_gc is not None and len(info.get("game_changers") or []) > max_gc:
                violating.update(normalize_name(c) for c in (info.get("game_changers") or []))
            if violating:
                for i, name in enumerate(current):
                    if normalize_name(name) in violating and normalize_name(name) not in locked_norms and i not in protected_indices:
                        weights[i] = max(weights[i], 1.0) * 10.0

        eligible_indices = [i for i, w in enumerate(weights) if w > 0.0]
        if not eligible_indices:
            break

        current_norms = {normalize_name(c) for c in current}
        avail_pool = [
            c
            for c in pool_cards
            if normalize_name(c) not in cmd_norms
            and (_is_basic_land(c, card_db=card_db) or normalize_name(c) not in current_norms)
        ]
        if not avail_pool:
            break

        current_lands = sum(1 for c in current if c in land_cards)
        swapped_this_step = False

        for _attempt in range(max_attempts):
            cut_idx = rng.choices(eligible_indices, weights=[weights[i] for i in eligible_indices], k=1)[0]
            cut_card = current[cut_idx]
            cut_role, cut_mv, cut_is_land = _extract_role_and_mv(cut_card, role_map=role_map, card_db=card_db)

            # Respect land bounds proactively to avoid wasted retries
            pool_for_cut = avail_pool
            if land_bounds is not None:
                lo, hi = land_bounds
                if cut_is_land and current_lands - 1 < lo:
                    pool_for_cut = [c for c in avail_pool if c in land_cards]
                elif not cut_is_land and current_lands + 1 > hi:
                    pool_for_cut = [c for c in avail_pool if c not in land_cards]
            if not pool_for_cut:
                continue

            # Tiered role-preserving candidate selection
            add_card = _pick_replacement_card(
                pool_for_cut,
                cut_role=cut_role,
                cut_mv=cut_mv,
                cut_is_land=cut_is_land,
                preserve_roles=preserve_roles,
                role_map=role_map,
                card_db=card_db,
                rng=rng,
            )
            if add_card is None or normalize_name(add_card) == normalize_name(cut_card):
                continue

            trial = list(current)
            trial[cut_idx] = add_card
            ok, trial_issues = validate_candidate(
                commanders,
                trial,
                target_bracket=target_bracket,
                locked_cards=locked_cards,
                land_bounds=land_bounds,
                card_db=card_db,
                land_cards=land_cards,
                role_map=role_map,
                combos=combos,
            )
            if ok or (not parent_valid and len(trial_issues) < current_issue_count):
                current = trial
                swaps.append((cut_card, add_card))
                protected_indices.add(cut_idx)
                parent_valid = ok
                current_issue_count = len(trial_issues)
                swapped_this_step = True
                break

        if not swapped_this_step:
            break

    return current, swaps


def _pick_replacement_card(
    candidates: Sequence[str],
    *,
    cut_role: str,
    cut_mv: float | None,
    cut_is_land: bool,
    preserve_roles: bool,
    role_map: dict[str, Any] | None,
    card_db: CardDatabase | None,
    rng: random.Random,
) -> str | None:
    """Choose a replacement card from `candidates`, preferring same role & curve-adjacent MV when enabled."""
    if not candidates:
        return None
    if not preserve_roles or (role_map is None and card_db is None):
        return rng.choice(candidates)

    tier1: list[tuple[str, float]] = []  # exact same role + same land/nonland class
    tier2: list[tuple[str, float]] = []  # same land/nonland class, any role
    tier3: list[tuple[str, float]] = []  # fallback

    for cand in candidates:
        c_role, c_mv, c_is_land = _extract_role_and_mv(cand, role_map=role_map, card_db=card_db)
        if cut_mv is not None and c_mv is not None:
            curve_w = 1.0 / (1.0 + 0.75 * abs(c_mv - cut_mv))
        else:
            curve_w = 1.0
        if c_is_land == cut_is_land and c_role == cut_role:
            tier1.append((cand, curve_w))
        elif c_is_land == cut_is_land:
            tier2.append((cand, curve_w))
        else:
            tier3.append((cand, curve_w))

    # Strongly prefer same-role tier when available, with small exploration fallback if tier1 is empty
    chosen_tier = tier1 or tier2 or tier3
    names = [c for c, _ in chosen_tier]
    wts = [w for _, w in chosen_tier]
    return rng.choices(names, weights=wts, k=1)[0]


def _extract_swap_packages(
    base_main: Sequence[str],
    parent_main: Sequence[str],
    *,
    card_db: CardDatabase | None = None,
    role_map: dict[str, Any] | None = None,
) -> list[tuple[str, str]]:
    """Pair a parent's `(removed, added)` multiset diffs into 1-for-1 `(out, in)` swap packages."""
    base_c = Counter(base_main)
    par_c = Counter(parent_main)
    removed = list((base_c - par_c).elements())
    added = list((par_c - base_c).elements())
    if not removed or not added:
        return []

    # Pair same-role / land-with-land swaps first so package semantics are preserved
    rem_pool = list(removed)
    add_pool = list(added)
    packages: list[tuple[str, str]] = []

    for out_card in list(rem_pool):
        out_role, _, out_land = _extract_role_and_mv(out_card, role_map=role_map, card_db=card_db)
        match_idx: int | None = None
        for idx, in_card in enumerate(add_pool):
            in_role, _, in_land = _extract_role_and_mv(in_card, role_map=role_map, card_db=card_db)
            if in_land == out_land and in_role == out_role:
                match_idx = idx
                break
        if match_idx is not None:
            packages.append((out_card, add_pool.pop(match_idx)))
            rem_pool.remove(out_card)

    for out_card, in_card in zip(rem_pool, add_pool, strict=False):
        packages.append((out_card, in_card))
    return packages


def crossover_decks(
    parent_a: Sequence[str],
    parent_b: Sequence[str],
    base_main: Sequence[str],
    *,
    rng: random.Random,
    locked_cards: AbstractSet[str] = frozenset(),
    target_bracket: int | None = 3,
    land_bounds: tuple[int, int] | None = None,
    commanders: Sequence[str] = (),
    card_db: CardDatabase | None = None,
    role_map: dict[str, Any] | None = None,
    combos: Sequence[Sequence[str]] | None = None,
) -> tuple[list[str], dict]:
    """Package-aware crossover combining non-overlapping diffs `(parent_a - base)` and `(parent_b - base)`.

    Swaps are one-for-one, so the child keeps the base's size; it is held to singleton, locked cards, land bounds and
    bracket compliance. Returns `(child_main, metadata)`.
    """
    swaps_a = _extract_swap_packages(base_main, parent_a, card_db=card_db, role_map=role_map)
    swaps_b = _extract_swap_packages(base_main, parent_b, card_db=card_db, role_map=role_map)

    all_names = set(base_main) | set(parent_a) | set(parent_b)
    land_cards = {
        name for name in all_names if _is_land_name(name, card_db=card_db, role_map=role_map)
    }

    # Partition into shared swaps, A-only swaps, and B-only swaps
    ca = Counter(swaps_a)
    cb = Counter(swaps_b)
    shared = list((ca & cb).elements())
    only_a = list((ca - cb).elements())
    only_b = list((cb - ca).elements())

    # Resolve direct conflicts (cutting the same base card or adding the same non-basic card)
    chosen_a: list[tuple[str, str]] = []
    chosen_b: list[tuple[str, str]] = []

    b_remaining = list(only_b)
    for sw_a in only_a:
        out_a, in_a = normalize_name(sw_a[0]), normalize_name(sw_a[1])
        conflicts = [
            sw_b
            for sw_b in b_remaining
            if normalize_name(sw_b[0]) == out_a
            or (not _is_basic_land(sw_a[1], card_db=card_db) and normalize_name(sw_b[1]) == in_a)
        ]
        if conflicts:
            for c_sw in conflicts:
                b_remaining.remove(c_sw)
            if rng.random() < 0.5:
                chosen_a.append(sw_a)
            else:
                chosen_b.append(conflicts[0])
        else:
            chosen_a.append(sw_a)
    chosen_b.extend(b_remaining)

    # Combine non-overlapping packages: when many exist, sample subsets while guaranteeing >= 1 from each parent
    def _sample_subset(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
        if len(items) <= 2:
            return list(items)
        picked = [it for it in items if rng.random() < 0.75]
        if not picked:
            picked = [rng.choice(items)]
        return picked

    sel_a = _sample_subset(chosen_a)
    sel_b = _sample_subset(chosen_b)

    # Interleave A and B swaps so greedy constraint enforcement keeps balanced contributions from both parents
    ordered_swaps: list[tuple[str, tuple[str, str]]] = [("shared", sw) for sw in shared]
    max_len = max(len(sel_a), len(sel_b))
    for i in range(max_len):
        if i < len(sel_a):
            ordered_swaps.append(("a", sel_a[i]))
        if i < len(sel_b):
            ordered_swaps.append(("b", sel_b[i]))

    def _apply_swaps(swap_list: Sequence[tuple[str, str]]) -> list[str]:
        deck = list(base_main)
        for out_c, in_c in swap_list:
            out_norm = normalize_name(out_c)
            for idx, existing in enumerate(deck):
                if normalize_name(existing) == out_norm:
                    deck[idx] = in_c
                    break
        return deck

    # First try applying all combined swaps at once (handles cancelling land count changes cleanly)
    all_selected = [sw for _, sw in ordered_swaps]
    candidate = _apply_swaps(all_selected)
    ok, _ = validate_candidate(
        commanders,
        candidate,
        target_bracket=target_bracket,
        locked_cards=locked_cards,
        land_bounds=land_bounds,
        card_db=card_db,
        land_cards=land_cards,
        role_map=role_map,
        combos=combos,
    )
    if ok:
        return candidate, {
            "shared": list(shared),
            "from_a": list(sel_a),
            "from_b": list(sel_b),
            "dropped": [],
            "valid": True,
        }

    # Greedy constraint-preserving assembly (retaining every swap that keeps the deck valid)
    accepted: list[tuple[str, tuple[str, str]]] = []
    dropped: list[tuple[str, str]] = []
    current_deck = list(base_main)
    for src, sw in ordered_swaps:
        trial_swaps = [s for _, s in accepted] + [sw]
        trial_deck = _apply_swaps(trial_swaps)
        trial_ok, _ = validate_candidate(
            commanders,
            trial_deck,
            target_bracket=target_bracket,
            locked_cards=locked_cards,
            land_bounds=land_bounds,
            card_db=card_db,
            land_cards=land_cards,
            role_map=role_map,
            combos=combos,
        )
        if trial_ok:
            accepted.append((src, sw))
            current_deck = trial_deck
        else:
            dropped.append(sw)

    final_ok, _ = validate_candidate(
        commanders,
        current_deck,
        target_bracket=target_bracket,
        locked_cards=locked_cards,
        land_bounds=land_bounds,
        card_db=card_db,
        land_cards=land_cards,
        role_map=role_map,
        combos=combos,
    )
    return current_deck, {
        "shared": [sw for src, sw in accepted if src == "shared"],
        "from_a": [sw for src, sw in accepted if src == "a"],
        "from_b": [sw for src, sw in accepted if src == "b"],
        "dropped": dropped,
        "valid": final_ok,
    }


# ---------------------------------------------------------------------------
# Selection & Next Generation Breeding
# ---------------------------------------------------------------------------


def _candidate_rank_key(cand: dict) -> tuple:
    """Sort key putting higher-stage finalists and higher composite fitness first."""
    return (
        -int(cand.get("stage_reached", 0)),
        -float(cand.get("fitness", 0.0)),
        -float(cand.get("avg_borda", 0.0)),
        -float(cand.get("win_rate", 0.0)),
        str(cand.get("id", "")),
    )


def _merge_attributions(candidates: Sequence[dict]) -> dict[str, dict]:
    """Fallback pooled attribution across top candidates when a specific parent lacks card data."""
    merged: dict[str, dict] = {}
    for cand in candidates:
        attr = cand.get("attribution") or {}
        for card, stats in attr.items():
            if not isinstance(stats, dict):
                continue
            if card not in merged or int(stats.get("seen", 0)) > int(merged[card].get("seen", 0)):
                merged[card] = stats
    return merged


def select_next_generation(
    evaluated_population: Sequence[dict],
    base_main: Sequence[str],
    pool_cards: Sequence[str],
    *,
    config: EvolutionConfig,
    rng: random.Random,
    commanders: Sequence[str] = (),
    role_map: dict[str, Any] | None = None,
    card_db: CardDatabase | None = None,
    generation: int = 1,
    combos: Sequence[Sequence[str]] | None = None,
) -> list[dict]:
    """Produce generation `generation` of size `config.population_size` via elitism, crossover, and mutation."""
    ranked = sorted(evaluated_population, key=_candidate_rank_key)
    if not ranked:
        raise ValueError("Cannot select next generation from an empty evaluated population.")

    pooled_attr = _merge_attributions(ranked[: max(2, config.elites)])
    next_pop: list[dict] = []
    seen_sigs: set[tuple[str, ...]] = set()

    def _make_cand(
        idx: int,
        main: list[str],
        origin: str,
        parents: list[str],
        extra: dict | None = None,
    ) -> dict:
        cand = {
            "id": f"gen-{generation:03d}-cand-{idx:02d}",
            "generation": generation,
            "index": idx,
            "origin": origin,
            "parents": parents,
            "commanders": list(commanders),
            "main": list(main),
            "diff_vs_base": deck_diff_vs_base(base_main, main),
        }
        if extra:
            cand.update(extra)
        return cand

    # 1. Elites carried verbatim
    for elite in ranked[: config.elites]:
        sig = _deck_signature(elite["main"])
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)
        next_pop.append(
            _make_cand(
                len(next_pop),
                list(elite["main"]),
                origin="elite",
                parents=[elite["id"]],
                extra={"prior_fitness": elite.get("fitness"), "prior_attribution": elite.get("attribution") or {}},
            )
        )

    # Breeding pool weighted by rank (top performers get higher parent probability)
    breeders = ranked[: max(2, min(len(ranked), max(config.elites + 2, math.ceil(len(ranked) * 0.6))))]
    breeder_weights = [1.0 / (rank + 1) for rank in range(len(breeders))]

    def _pick_parent() -> dict:
        return rng.choices(breeders, weights=breeder_weights, k=1)[0]

    # 2. Fill remaining slots with crossover children and attribution-guided mutants
    while len(next_pop) < config.population_size:
        idx = len(next_pop)
        made_unique = False

        for _retry in range(12):
            use_crossover = len(breeders) >= 2 and rng.random() < config.crossover_rate
            if use_crossover:
                pa = _pick_parent()
                other_breeders = [b for b in breeders if b["id"] != pa["id"]]
                other_weights = [1.0 / (r + 1) for r, b in enumerate(breeders) if b["id"] != pa["id"]]
                pb = rng.choices(other_breeders, weights=other_weights, k=1)[0]
                child_main, meta = crossover_decks(
                    pa["main"],
                    pb["main"],
                    base_main,
                    rng=rng,
                    locked_cards=config.locked_cards,
                    target_bracket=config.target_bracket,
                    land_bounds=config.land_bounds,
                    commanders=commanders,
                    card_db=card_db,
                    role_map=role_map,
                    combos=combos,
                )
                sig = _deck_signature(child_main)
                if sig in seen_sigs:
                    # Slight nudge mutation so crossover duplicates still explore
                    child_main, extra_swaps = mutate_deck(
                        child_main,
                        pool_cards,
                        rng=rng,
                        n_swaps=1,
                        attribution=pa.get("attribution") or pooled_attr,
                        locked_cards=config.locked_cards,
                        role_map=role_map,
                        preserve_roles=config.preserve_roles,
                        target_bracket=config.target_bracket,
                        land_bounds=config.land_bounds,
                        commanders=commanders,
                        card_db=card_db,
                        combos=combos,
                    )
                    meta["nudge_swaps"] = extra_swaps
                    sig = _deck_signature(child_main)
                if sig not in seen_sigs:
                    seen_sigs.add(sig)
                    next_pop.append(
                        _make_cand(
                            idx,
                            child_main,
                            origin="crossover",
                            parents=[pa["id"], pb["id"]],
                            extra={"crossover": meta},
                        )
                    )
                    made_unique = True
                    break
            else:
                parent = _pick_parent()
                n_swaps = rng.randint(config.swaps_per_mutation[0], config.swaps_per_mutation[1])
                attr = parent.get("attribution") or parent.get("prior_attribution") or pooled_attr
                mutant_main, swaps = mutate_deck(
                    parent["main"],
                    pool_cards,
                    rng=rng,
                    n_swaps=n_swaps,
                    attribution=attr,
                    locked_cards=config.locked_cards,
                    role_map=role_map,
                    preserve_roles=config.preserve_roles,
                    target_bracket=config.target_bracket,
                    land_bounds=config.land_bounds,
                    commanders=commanders,
                    card_db=card_db,
                    combos=combos,
                )
                sig = _deck_signature(mutant_main)
                if sig not in seen_sigs:
                    seen_sigs.add(sig)
                    next_pop.append(
                        _make_cand(
                            idx,
                            mutant_main,
                            origin="mutation",
                            parents=[parent["id"]],
                            extra={"swaps": swaps},
                        )
                    )
                    made_unique = True
                    break

        if not made_unique:
            # Pool exhausted or tightly constrained: allow a fallback mutation from best parent
            parent = ranked[0]
            mutant_main, swaps = mutate_deck(
                parent["main"],
                pool_cards,
                rng=rng,
                n_swaps=1,
                attribution=parent.get("attribution") or pooled_attr,
                locked_cards=config.locked_cards,
                role_map=role_map,
                preserve_roles=False,
                target_bracket=config.target_bracket,
                land_bounds=config.land_bounds,
                commanders=commanders,
                card_db=card_db,
                combos=combos,
            )
            seen_sigs.add(_deck_signature(mutant_main))
            next_pop.append(
                _make_cand(
                    idx,
                    mutant_main,
                    origin="mutation",
                    parents=[parent["id"]],
                    extra={"swaps": swaps},
                )
            )

    return next_pop


# ---------------------------------------------------------------------------
# Opponent Gauntlet Rotation & Default Forge Evaluator
# ---------------------------------------------------------------------------


def select_pod_opponents(opponents: Sequence[Path], *, generation: int, stage: int, seed: int) -> list[Path]:
    """Deterministically select a 3-opponent pod from the gauntlet for `(generation, stage)`.

    All candidates in the same `(generation, stage)` receive the exact same 3 opponents (CRN).
    When `len(opponents) > 3`, pods rotate evenly across generations and stages.
    """
    m = len(opponents)
    if m < 3:
        raise ValueError(f"Evolution gauntlet requires at least 3 opponents (got {m}).")
    if m == 3:
        return list(opponents)
    rng = random.Random(f"evolve-gauntlet-{seed}-{generation}-{stage}")
    indices = list(range(m))
    rng.shuffle(indices)
    return [opponents[i] for i in indices[:3]]


def stage_blocks(config: "EvolutionConfig", *, generation: int, stage: int, games: int) -> list[tuple[str, int, list[Path], int]]:
    """`(key, seed, pod, games)` for each block of a stage, the same for every candidate (common random numbers). With
    `pod_games` 0, or a stage no longer than it, one block against one pod (key ""), as before; otherwise blocks of about
    `pod_games` games, each against its own pod and seeds, so a stage's verdict is not one pod's."""
    stage_seed = config.seed + generation * 100_000 + stage * 10_000
    if config.pod_games <= 0 or games <= config.pod_games:
        return [("", stage_seed, select_pod_opponents(config.opponents, generation=generation, stage=stage, seed=config.seed),
                 games)]
    n_blocks = math.ceil(games / config.pod_games)
    sizes = [games // n_blocks + (1 if k < games % n_blocks else 0) for k in range(n_blocks)]
    return [(f"{k}:", stage_seed + k * 100,
             select_pod_opponents(config.opponents, generation=generation, stage=stage * 1_000 + k + 1, seed=config.seed), n)
            for k, n in enumerate(sizes)]


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _prepare_candidate_deck_arg(
    cand: dict,
    cand_txt_path: Path,
    base_project: DeckProject | None,
    *,
    use_primers: bool,
) -> Path:
    """Return the path to pass to `play_forge_batch`, inheriting `primer.md` when `base_project` has one."""
    if not use_primers or base_project is None or not base_project.primer():
        return cand_txt_path
    proj_dir = cand_txt_path.with_suffix("")
    proj_dir.mkdir(parents=True, exist_ok=True)

    def place(src: Path, name: str) -> None:
        # a candidate's batches may be played at once, each placing these files: replace whole, never truncate one
        # that another batch is reading
        part = proj_dir / f".{name}.{threading.get_ident()}"
        shutil.copyfile(src, part)
        os.replace(part, proj_dir / name)

    place(cand_txt_path, "current.txt")
    for name in ("deck.toml", "primer.md"):
        if (base_project.path / name).is_file():
            place(base_project.path / name, name)
    return proj_dir


def game_records(games: Sequence[dict], deck_name: str) -> list[dict]:
    """One record per finished game of `deck_name`: whether it won, its Borda score, and how often its own seat and the
    others fell back to Forge's AI (`ai_fallbacks` in the seat stats). A game a limit stopped is not finished."""
    records: list[dict] = []
    for game in games:
        if game.get("stopped"):
            continue
        seats = (game.get("stats") or {}).get("seats") or []
        own = next((seat for seat in seats if seat.get("name") == deck_name), None)
        if own is None:
            continue
        winner = game.get("winner")
        records.append({
            "game": str(game.get("game_id") or len(records)),
            "won": not (game.get("is_draw") or winner is None) and winner == deck_name,
            "borda": borda_scores(extract_finish_order(game)).get(deck_name, 0.5),
            "own_fallbacks": int(own.get("ai_fallbacks") or 0),
            "other_fallbacks": sum(int(seat.get("ai_fallbacks") or 0) for seat in seats if seat is not own),
        })
    return sorted(records, key=lambda record: record["game"])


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


def _build_default_evaluator(
    config: EvolutionConfig,
    card_db: CardDatabase,
    base_project: DeckProject | None,
    budget: Budget | None,
    echo: Callable[[str], None],
) -> Callable[..., dict]:
    """Create the default MTG Forge evaluator backed by `play_forge_batch`."""

    def _evaluate(
        *,
        candidate: dict,
        opponents: list[Path],
        games: int,
        seed: int,
        generation: int,
        stage: int,
    ) -> dict:
        cand_path = Path(candidate["deck_path"])
        deck_arg = _prepare_candidate_deck_arg(
            candidate,
            cand_path,
            base_project,
            use_primers=config.primers,
        )
        eval_out = (Path(candidate["eval_dir"]) if candidate.get("eval_dir")
                    else config.out_dir / f"gen-{generation:03d}" / "evals" / f"stage-{stage}" / candidate["id"])
        eval_out.mkdir(parents=True, exist_ok=True)

        needs_runner = config.pilot == "llm" and config.llm_seats.strip().lower() not in ("", "none", "ai", "off")
        # What this batch spent, counted by its own share of the run's budget (batches may be played at once): the summary
        # leaves out the games a limit stopped, which cost too
        batch_budget = budget.child() if budget is not None else None
        summary = play_forge_batch(
            [deck_arg, *opponents],
            card_db,
            games=games,
            workers=config.workers,
            seed=seed,
            llm_seats=config.llm_seats,
            runner_factory=pilot_runners(config, batch_budget) if needs_runner else None,
            budget=batch_budget,
            max_rounds=config.max_rounds,
            timeout_seconds=config.timeout,
            watchdog_seconds=config.watchdog,
            latin_square=config.latin_square,
            deck_primers=config.primers,
            compact_jsonl=config.compact_jsonl,
            ai_simulation=config.ai_simulation,
            forge_root=config.forge_root,
            heap_mb=config.heap_mb,
            out_root=eval_out,
            wait_for_limit=config.wait_for_limit,
            pilot=config.pilot,
            echo=echo,
        )

        # Identify seat 0 reliably from batch.json (even if an opponent shares commander prefix)
        seat0_name: str | None = None
        batch_dir = Path(summary["directory"])
        batch_meta_file = batch_dir / "batch.json"
        if batch_meta_file.is_file():
            meta = json.loads(batch_meta_file.read_text(encoding="utf-8"))
            seats = meta.get("seats") or []
            if seats:
                seat0_name = seats[0].get("name")
        if not seat0_name or seat0_name not in summary.get("decks", {}):
            decks = summary.get("decks") or {}
            seat0_name = next(iter(decks), "")

        # Fitness and card attribution from the games the deck's own pilot played throughout: where it fell back to
        # Forge's AI, part of the game measured Forge's play of the deck, not the pilot's
        played = load_games([batch_dir])
        per_game = game_records(played, seat0_name)
        piloted = {record["game"] for record in per_game if not record["own_fallbacks"]}
        attribution = stratified_card_attribution([g for g in played if str(g.get("game_id")) in piloted], seat0_name)

        return {
            "per_game": per_game,
            "attribution": attribution,
            "estimated_cost_usd": batch_budget.cost_usd if batch_budget is not None
            else float(summary.get("estimated_cost_usd") or 0.0),
            "llm_calls": batch_budget.calls if batch_budget is not None else int(summary.get("llm_calls") or 0),
            "batch_dir": str(batch_dir),
            "halted": summary.get("halted"),
        }

    return _evaluate


# ---------------------------------------------------------------------------
# Main Evolutionary Loop (Successive Halving + CRN + Checkpointing / Resume)
# ---------------------------------------------------------------------------


def _normalize_eval_result(raw: dict, requested_games: int) -> dict:
    """Normalize an evaluator return dict into standard fields. With per-game records (`per_game`, as `game_records`
    gives them), the games in which the deck under test fell back to Forge's AI are left out of `games`, `wins` and
    `avg_borda` and counted in `excluded_games`; `fallback_games` counts the games in which any seat fell back."""
    per_game = raw.get("per_game")
    if per_game is not None:
        counted = [record for record in per_game if not record.get("own_fallbacks")]
        games = len(counted)
        wins = sum(1 for record in counted if record.get("won"))
        win_rate = wins / games if games else 0.0
        avg_borda = sum(float(record.get("borda", 0.5)) for record in counted) / games if games else 0.0
        excluded = len(per_game) - games
        fallback_games = sum(1 for record in per_game if record.get("own_fallbacks") or record.get("other_fallbacks"))
    else:
        games = int(raw.get("games") if raw.get("games") is not None else requested_games)
        if "wins" in raw and raw["wins"] is not None:
            wins = int(raw["wins"])
            win_rate = float(raw["win_rate"]) if raw.get("win_rate") is not None else (wins / games if games else 0.0)
        else:
            win_rate = float(raw.get("win_rate") or 0.0)
            wins = round(win_rate * games)
        avg_borda = float(raw["avg_borda"]) if raw.get("avg_borda") is not None else win_rate
        excluded = int(raw.get("excluded_games") or 0)
        fallback_games = int(raw.get("fallback_games") or 0)
    return {
        "games": games,
        "wins": wins,
        "win_rate": round(win_rate, 6),
        "avg_borda": round(avg_borda, 6),
        "excluded_games": excluded,
        "fallback_games": fallback_games,
        "per_game": per_game,
        "attribution": raw.get("attribution") or {},
        "estimated_cost_usd": float(raw.get("estimated_cost_usd") or 0.0),
        "llm_calls": int(raw.get("llm_calls") or 0),
        "batch_dir": raw.get("batch_dir"),
        "halted": raw.get("halted"),
    }


def _load_base_deck(
    base_deck_path: Path,
    card_db: CardDatabase | None,
) -> tuple[list[str], list[str], DeckProject | None]:
    """Load commanders and flat main-deck card list from a deck project or `.txt` file."""
    list_path, project = deck_argument(base_deck_path)
    dl = read_decklist(list_path)
    if card_db is not None:
        resolved = resolve(dl, card_db, online=False)
        if not resolved.unknown and resolved.commanders:
            commanders = [c.name for c in resolved.commanders]
            main_cards = [c.name for c, qty in resolved.cards for _ in range(qty)]
            return commanders, main_cards, project
    commanders = [e.name for e in dl.commanders for _ in range(e.count)]
    main_cards = [e.name for e in dl.main for _ in range(e.count)]
    return commanders, main_cards, project


def _best_record(cand: dict, base_main: Sequence[str]) -> dict:
    """A generation's best finalist, as best.txt and the confirmation take it."""
    keys = ("id", "generation", "origin", "stage_reached", "games", "wins", "win_rate", "avg_borda", "fitness", "excluded_games")
    return {**{key: cand.get(key) for key in keys}, "commanders": list(cand["commanders"]), "main": list(cand["main"]),
            "diff_vs_base": deck_diff_vs_base(base_main, cand["main"])}


# The confirmation's seeds start far past any generation's (gen * 100_000 + stage * 10_000), so the best is measured on
# games it was not chosen on.
_CONFIRM_SEED_OFFSET = 50_000_000


def _confirmation_pods(config: EvolutionConfig) -> list[tuple[int, list[Path], int]]:
    """`(seed, pod, games)` for each block of the confirmation. A gauntlet of three is one pod; a larger one is split into
    pods of about ten games, rotated as the generations' are, so the verdict is not one pod's."""
    if len(config.opponents) == 3:
        return [(config.seed + _CONFIRM_SEED_OFFSET, list(config.opponents), config.confirm_games)]
    # pods of about ten games, or of `pod_games` when the stages are split so, which lets blocks be played at once
    n_pods = max(1, math.ceil(config.confirm_games / config.pod_games) if config.pod_games > 0
                 else round(config.confirm_games / 10))
    sizes = [config.confirm_games // n_pods + (1 if k < config.confirm_games % n_pods else 0) for k in range(n_pods)]
    return [
        (config.seed + _CONFIRM_SEED_OFFSET + k * 1_000, select_pod_opponents(config.opponents, generation=-1, stage=k, seed=config.seed), n)
        for k, n in enumerate(sizes)
        if n
    ]


def _t_critical_95(df: int) -> float:
    """Student's t two-sided 95% critical value, by bisection on its p-value."""
    lo, hi = 0.0, 1_000.0
    for _ in range(100):
        mid = (lo + hi) / 2.0
        lo, hi = (mid, hi) if _two_sided_t_p(mid, df) > 0.05 else (lo, mid)
    return hi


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
    se = ci = None
    if n >= 2:
        se = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1) / n)
        half = _t_critical_95(n - 1) * se
        ci = [round(mean - half, 6), round(mean + half, 6)]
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
    if any(r.get("per_game") is None for r in (*best, *base)):
        diff = totals["best_fitness"] - totals["base_fitness"]
        return {**totals, "pairs": 0, "mean_diff": round(diff, 6), "se": None, "ci95": None, "distinguishable": False,
                "verdict": f"{diff:+.3f} fitness against {against}, but without per-game records there is no standard "
                           f"error: not distinguishable from {against} on this evidence."}

    def games_of(label: str) -> list[dict]:  # a game is known by its block and its id: same seed, seats and pod
        return [{**record, "game": f"{k}:{record['game']}"} for k in blocks for record in results[f"{k}:{label}"]["per_game"]]

    return {**totals, **paired_difference(games_of("best"), games_of("base"), borda_weight=borda_weight, against=against)}


def _render_best_diff(
    best: dict,
    base_main: Sequence[str],
    commanders: Sequence[str],
    *,
    card_db: CardDatabase | None = None,
    combos: Sequence[Sequence[str]] | None = None,
    confirmation: dict | None = None,
) -> str:
    """Render a readable Markdown diff of the best evolved deck vs the base deck."""
    diff = deck_diff_vs_base(base_main, best["main"])
    bracket_info = classify_deck_bracket([*commanders, *best["main"]], card_db=card_db, combos=combos)
    lines = [
        f"# Best Evolved Deck: {best['id']}",
        "",
        f"- **Commander(s):** {', '.join(commanders)}",
        f"- **Chosen in generation:** {best['generation']} ({best['origin']}), the best of its finalists, all measured on the same games",
        f"- **Fitness where chosen:** {best['fitness']:.4f} (Borda {best['avg_borda'] * 100:.1f}%, WR {best['win_rate'] * 100:.1f}%, "
        f"{best['wins']}/{best['games']} games); biased upward, since it is the best of several on those games",
        f"- **Against the base on fresh games:** {confirmation['verdict'] if confirmation else 'not confirmed yet'}",
        f"- **Bracket:** {bracket_info.get('min_bracket', bracket_info.get('bracket', '?'))} "
        f"({bracket_info.get('bracket_name', '')}) "
        f"(GCs: {len(bracket_info.get('game_changers') or [])}, PFM: {len(bracket_info.get('permanent_fast_mana') or [])})",
        f"- **Cards changed vs base:** {len(diff['removed'])}",
        "",
        "## Diff vs Base Deck",
        "",
    ]
    if not diff["removed"] and not diff["added"]:
        lines.append("_No changes from base deck._")
    else:
        for card in diff["removed"]:
            lines.append(f"- `- {card}`")
        for card in diff["added"]:
            lines.append(f"- `+ {card}`")
    return "\n".join(lines) + "\n"


def _write_best_artifacts(
    out_dir: Path,
    best: dict,
    base_main: Sequence[str],
    commanders: Sequence[str],
    *,
    card_db: CardDatabase | None = None,
    combos: Sequence[Sequence[str]] | None = None,
    confirmation: dict | None = None,
) -> None:
    (out_dir / "best.txt").write_text(format_decklist_mtgo(commanders, best["main"]), encoding="utf-8")
    (out_dir / "best_diff.md").write_text(
        _render_best_diff(best, base_main, commanders, card_db=card_db, combos=combos, confirmation=confirmation),
        encoding="utf-8",
    )


def _build_initial_population(
    commanders: Sequence[str],
    base_main: Sequence[str],
    pool_cards: Sequence[str],
    *,
    config: EvolutionConfig,
    rng: random.Random,
    role_map: dict[str, Any] | None,
    card_db: CardDatabase | None,
    combos: Sequence[Sequence[str]] | None = None,
) -> list[dict]:
    """Create Generation 0: Candidate 0 is the unmodified base deck; rest are valid mutants."""
    pop: list[dict] = [
        {
            "id": "gen-000-cand-00",
            "generation": 0,
            "index": 0,
            "origin": "base",
            "parents": [],
            "commanders": list(commanders),
            "main": list(base_main),
            "diff_vs_base": {"removed": [], "added": []},
        }
    ]
    seen_sigs = {_deck_signature(base_main)}

    for idx in range(1, config.population_size):
        created: tuple[list[str], list[tuple[str, str]]] | None = None
        for _ in range(15):
            n_swaps = rng.randint(config.swaps_per_mutation[0], config.swaps_per_mutation[1])
            mutant_main, swaps = mutate_deck(
                base_main,
                pool_cards,
                rng=rng,
                n_swaps=n_swaps,
                attribution=None,
                locked_cards=config.locked_cards,
                role_map=role_map,
                preserve_roles=config.preserve_roles,
                target_bracket=config.target_bracket,
                land_bounds=config.land_bounds,
                commanders=commanders,
                card_db=card_db,
                combos=combos,
            )
            sig = _deck_signature(mutant_main)
            if sig not in seen_sigs:
                seen_sigs.add(sig)
                created = (mutant_main, swaps)
                break
        if created is None:
            mutant_main, swaps = mutate_deck(
                base_main,
                pool_cards,
                rng=rng,
                n_swaps=1,
                attribution=None,
                locked_cards=config.locked_cards,
                role_map=role_map,
                preserve_roles=False,
                target_bracket=config.target_bracket,
                land_bounds=config.land_bounds,
                commanders=commanders,
                card_db=card_db,
                combos=combos,
            )
            created = (mutant_main, swaps)
            seen_sigs.add(_deck_signature(mutant_main))

        m_main, m_swaps = created
        pop.append(
            {
                "id": f"gen-000-cand-{idx:02d}",
                "generation": 0,
                "index": idx,
                "origin": "mutation",
                "parents": ["gen-000-cand-00"],
                "swaps": m_swaps,
                "commanders": list(commanders),
                "main": m_main,
                "diff_vs_base": deck_diff_vs_base(base_main, m_main),
            }
        )
    return pop


def _write_generation_decks(gen_dir: Path, population: Sequence[dict]) -> None:
    gen_dir.mkdir(parents=True, exist_ok=True)
    for cand in population:
        deck_path = gen_dir / f"cand-{cand['index']:02d}.txt"
        deck_path.write_text(format_decklist_mtgo(cand["commanders"], cand["main"]), encoding="utf-8")
        cand["deck_path"] = str(deck_path)


def run_evolution(
    config: EvolutionConfig,
    *,
    evaluator: Callable[..., dict] | None = None,
    card_db: CardDatabase | None = None,
    role_map: dict[str, Any] | None = None,
    echo: Callable[[str], None] = lambda line: print(line, flush=True),
) -> dict:
    """Run multi-generation evolutionary deck optimization with CRN + Successive Halving + resume.

    If `config.out_dir / "evolve_state.json"` already exists, automatically resumes from the last
    checkpoint (skipping completed generations and even completed stage/candidate evaluations).
    """
    t0 = time.monotonic()
    out_dir = config.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    state_path = out_dir / "evolve_state.json"

    if len(config.opponents) < 3:
        raise ValueError(f"Evolution gauntlet requires at least 3 opponent decks (got {len(config.opponents)}).")

    owns_db = False
    if evaluator is None and card_db is None:
        card_db = CardDatabase()
        owns_db = True

    try:
        resuming = state_path.is_file()
        if resuming:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if mismatches := resume_mismatches(state.get("config") or {}, config.to_snapshot()):
                raise ValueError(
                    f"Cannot resume the evolution in {out_dir}: these settings differ from the run's, and its candidates "
                    "would no longer share seeds, pods or constraints:\n" + "".join(f"  - {m}\n" for m in mismatches)
                    + "Pass the run's own settings, or choose another --out."
                )
            state.pop("halted", None)  # a resume goes on from where a halt left it
            commanders = list(state["commanders"])
            base_main = list(state["base_main"])
            pool_cards = list(state["pool_cards"])
            combos = state.get("combos")
            _, base_project = deck_argument(config.base_deck)
            echo(
                f"Resuming evolution in {out_dir} from generation {state.get('completed_generations', 0)}/{config.generations}"
            )
        else:
            commanders, base_main, base_project = _load_base_deck(config.base_deck, card_db)
            if not commanders:
                raise ValueError(f"Base deck {config.base_deck} has no commander.")
            combos = read_deck_combos(config.base_deck)
            # Before anything is spent: every candidate descends from the base, and an invalid one makes invalid children
            base_ok, base_issues = validate_candidate(
                commanders,
                base_main,
                target_bracket=config.target_bracket,
                locked_cards=config.locked_cards | combo_locks(combos, base_main),
                land_bounds=config.land_bounds,
                card_db=card_db,
                role_map=role_map if role_map is not None else build_role_map(base_main, card_db=card_db),
                combos=combos,
            )
            if not base_ok and not config.allow_invalid_base:
                raise ValueError(
                    f"The base deck {config.base_deck} fails validation, so nothing was played:\n"
                    + "".join(f"  - {issue}\n" for issue in base_issues)
                    + "Fix the list or the constraints, or pass --allow-invalid-base to evolve it as it is."
                )
            pool_cards, rejected_pool = validate_pool_cards(
                config.pool_cards,
                commanders,
                card_db=card_db,
                forge_root=config.forge_root,
                check_forge=(evaluator is None and config.check_forge_pool),
            )
            if not pool_cards:
                detail = f" ({len(rejected_pool)} rejected: {'; '.join(rejected_pool[:5])})" if rejected_pool else ""
                raise ValueError(f"No valid pool cards available for evolution{detail}.")

            state = {
                "schema": 1,
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "updated_at": datetime.now().isoformat(timespec="seconds"),
                "config": config.to_snapshot(),
                "commanders": commanders,
                "base_main": base_main,
                "pool_cards": pool_cards,
                "combos": combos,  # as declared when the run began: the constraints stay those every candidate met
                "rejected_pool": rejected_pool,
                "base_validation": {"valid": base_ok, "issues": base_issues},
                "completed_generations": 0,
                "generations_history": [],
                "last_population": [],
                "partial_generation": None,
                "best_candidate": None,
                "confirmation": None,
                "total_games": 0,
                "total_excluded_games": 0,
                "total_llm_calls": 0,
                "total_cost_usd": 0.0,
                "wall_seconds": 0.0,
            }
            _write_json_atomic(state_path, state)

        effective_role_map = role_map if role_map is not None else build_role_map([*base_main, *pool_cards], card_db=card_db)
        # The run's constraints: the owner's locks and every piece of a declared combo the base runs
        run_config = replace(config, locked_cards=config.locked_cards | combo_locks(combos, base_main))

        eval_fn = evaluator
        if eval_fn is None:
            assert card_db is not None
            # The limits are the run's, resumes included: the budget starts from what the checkpoint has spent
            budget = Budget(max_calls=config.max_calls, max_cost_usd=config.max_cost_usd,
                            calls=int(state.get("total_llm_calls", 0)), cost_usd=float(state.get("total_cost_usd", 0.0)))
            eval_fn = _build_default_evaluator(config, card_db, base_project, budget, echo)

        def over_budget() -> str | None:
            calls, cost = int(state.get("total_llm_calls", 0)), float(state.get("total_cost_usd", 0.0))
            if calls >= config.max_calls:
                return (f"the run's limit of {config.max_calls} model calls is used up ({calls} made by this run and the "
                        "runs it resumes); raise --max-calls to go on")
            if config.max_cost_usd is not None and cost >= config.max_cost_usd:
                return (f"the run's limit of ${config.max_cost_usd:.2f} (estimated) is used up (${cost:.2f} spent by this "
                        "run and the runs it resumes); raise --max-cost to go on")
            return None

        def halt(reasons: list[str]) -> None:
            state["halted"] = reasons
            state["updated_at"] = datetime.now().isoformat(timespec="seconds")
            _write_json_atomic(state_path, state)
            echo(f"Evolution stopped; run the same command again to resume from here: {'; '.join(reasons)}")

        lock = threading.RLock()
        stopped = threading.Event()  # a halt: no batch starts after it, and those already playing finish and are kept

        def evaluate(cache: dict, key: str, *, candidate: dict, opponents: list[Path], games: int, seed: int,
                     generation: int, stage: int) -> dict | None:
            """One candidate's batch, from the checkpoint if it was played before. None when the run must stop: the
            budget is used up, or the batch came back halted (a subscription limit, the budget). A halted batch is not
            kept, so a resume plays the candidate's whole batch again on the same seeds and pods."""
            with lock:  # batches may be played at once (`pod_games`): the state and checkpoint are shared
                if key in cache:
                    return cache[key]
                if stopped.is_set():
                    return None
                if why := over_budget():
                    halt([why])
                    stopped.set()
                    return None
            res = _normalize_eval_result(
                eval_fn(candidate=candidate, opponents=opponents, games=games, seed=seed, generation=generation, stage=stage),
                games,
            )
            with lock:
                # Spent is spent, whether or not the batch finished
                state["total_llm_calls"] = int(state.get("total_llm_calls", 0)) + res["llm_calls"]
                state["total_cost_usd"] = round(float(state.get("total_cost_usd", 0.0)) + res["estimated_cost_usd"], 4)
                if res.get("halted"):
                    halt(list(res["halted"]))
                    stopped.set()
                    return None
                cache[key] = res
                state["total_games"] = int(state.get("total_games", 0)) + res["games"] + res["excluded_games"]
                state["total_excluded_games"] = int(state.get("total_excluded_games", 0)) + res["excluded_games"]
                state["updated_at"] = datetime.now().isoformat(timespec="seconds")
                _write_json_atomic(state_path, state)
                return res

        start_gen = int(state.get("completed_generations", 0))
        if start_gen >= config.generations:
            echo(f"Evolution already completed {start_gen}/{config.generations} generation(s).")

        for gen in range(start_gen, config.generations):
            gen_dir = out_dir / f"gen-{gen:03d}"
            gen_rng = random.Random(f"evolve-gen-{config.seed}-{gen}")

            partial = state.get("partial_generation")
            if isinstance(partial, dict) and partial.get("generation") == gen and partial.get("population"):
                population = partial["population"]
                cached_stage_results: dict[str, dict] = partial.get("stage_results") or {}
            else:
                if gen == 0:
                    population = _build_initial_population(
                        commanders,
                        base_main,
                        pool_cards,
                        config=run_config,
                        rng=gen_rng,
                        role_map=effective_role_map,
                        card_db=card_db,
                        combos=combos,
                    )
                else:
                    population = select_next_generation(
                        state["last_population"],
                        base_main,
                        pool_cards,
                        config=run_config,
                        rng=gen_rng,
                        commanders=commanders,
                        role_map=effective_role_map,
                        card_db=card_db,
                        generation=gen,
                        combos=combos,
                    )
                cached_stage_results = {}

            _write_generation_decks(gen_dir, population)
            state["partial_generation"] = {
                "generation": gen,
                "population": population,
                "stage_results": cached_stage_results,
            }
            _write_json_atomic(state_path, state)

            # Initialize per-candidate accumulators
            acc: dict[str, dict] = {
                c["id"]: {
                    "games": 0,
                    "wins": 0,
                    "borda_sum": 0.0,
                    "stage_reached": 0,
                    "stages": [],
                    "attribution": {},
                    "llm_calls": 0,
                    "cost_usd": 0.0,
                    "excluded_games": 0,
                    "fallback_games": 0,
                }
                for c in population
            }

            active_ids = [c["id"] for c in population]
            cand_by_id = {c["id"]: c for c in population}
            stage_logs: list[dict] = []
            gen_seed_base = config.seed + gen * 100_000

            for stage_idx, stage_n_games in enumerate(config.stage_games):
                stage_seed = gen_seed_base + stage_idx * 10_000
                blocks = stage_blocks(config, generation=gen, stage=stage_idx, games=stage_n_games)
                pod_opponents = blocks[0][2]
                echo(
                    f"[Gen {gen:02d} Stage {stage_idx + 1}/{len(config.stage_games)}] "
                    f"Evaluating {len(active_ids)} candidate(s) x {stage_n_games} game(s) (seed={stage_seed}"
                    + (f", {len(blocks)} pods" if len(blocks) > 1 else "") + ")"
                )

                def play(job: tuple[str, tuple[str, int, list[Path], int]], stage_idx: int = stage_idx) -> dict | None:
                    cid, (block_key, block_seed, block_pod, block_games) = job
                    candidate = cand_by_id[cid]
                    if block_key:
                        candidate = {**candidate, "eval_dir": str(gen_dir / "evals" / f"stage-{stage_idx}"
                                                                  / f"pod-{block_key[:-1]}" / cid)}
                    return evaluate(cached_stage_results, f"{stage_idx}:{block_key}{cid}", candidate=candidate,
                                    opponents=block_pod, games=block_games, seed=block_seed, generation=gen, stage=stage_idx)

                jobs = [(cid, block) for cid in active_ids for block in blocks]
                at_once = max(1, config.workers // config.pod_games) if config.pod_games > 0 else 1
                outcomes: list[dict | None] = []
                if at_once > 1 and len(jobs) > 1:
                    with ThreadPoolExecutor(max_workers=min(at_once, len(jobs))) as pool:
                        outcomes = list(pool.map(play, jobs))
                else:
                    for job in jobs:
                        outcomes.append(play(job))
                        if outcomes[-1] is None:
                            break
                if len(outcomes) < len(jobs) or any(norm_res is None for norm_res in outcomes):
                    return state

                for (cid, block), norm_res in zip(jobs, outcomes):
                    a = acc[cid]
                    a["games"] += norm_res["games"]
                    a["wins"] += norm_res["wins"]
                    a["borda_sum"] += norm_res["avg_borda"] * norm_res["games"]
                    a["stage_reached"] = stage_idx + 1
                    a["llm_calls"] += norm_res["llm_calls"]
                    a["cost_usd"] = round(a["cost_usd"] + norm_res["estimated_cost_usd"], 4)
                    a["excluded_games"] += norm_res["excluded_games"]
                    a["fallback_games"] += norm_res["fallback_games"]
                    a["stages"].append(
                        {
                            "stage": stage_idx,
                            "pod": block[0][:-1] or None,
                            "seed": block[1],
                            "games": norm_res["games"],
                            "excluded_games": norm_res["excluded_games"],
                            "wins": norm_res["wins"],
                            "win_rate": norm_res["win_rate"],
                            "avg_borda": norm_res["avg_borda"],
                        }
                    )
                    if norm_res.get("attribution"):
                        # Keep attribution from deepest/largest sample for each card
                        for cname, cstats in norm_res["attribution"].items():
                            prev = a["attribution"].get(cname)
                            if prev is None or int(cstats.get("seen", 0)) >= int(prev.get("seen", 0)):
                                a["attribution"][cname] = cstats

                # Compute cumulative fitness for currently active candidates
                for cid in active_ids:
                    a = acc[cid]
                    g_tot = a["games"]
                    wr = (a["wins"] / g_tot) if g_tot else 0.0
                    borda = (a["borda_sum"] / g_tot) if g_tot else 0.0
                    a["win_rate"] = round(wr, 6)
                    a["avg_borda"] = round(borda, 6)
                    a["fitness"] = compute_fitness(wr, borda, borda_weight=config.borda_weight)

                stage_ranking = sorted(
                    active_ids,
                    key=lambda cid: (
                        -acc[cid]["fitness"],
                        -acc[cid]["avg_borda"],
                        -acc[cid]["win_rate"],
                        cid,
                    ),
                )

                # Successive Halving: prune bottom half before next stage
                advanced_ids = list(stage_ranking)
                pruned_ids: list[str] = []
                if stage_idx < len(config.stage_games) - 1 and len(stage_ranking) > 1:
                    half = math.ceil(len(stage_ranking) / 2)
                    keep = max(1, min(len(stage_ranking) - 1, max(config.elites, half)))
                    advanced_ids = stage_ranking[:keep]
                    pruned_ids = stage_ranking[keep:]

                stage_logs.append(
                    {
                        "stage": stage_idx,
                        "games_per_candidate": stage_n_games,
                        "seed": stage_seed,
                        "opponents": [str(p) for p in pod_opponents],
                        **({"pods": [[str(p) for p in block[2]] for block in blocks]} if len(blocks) > 1 else {}),
                        "evaluated": stage_ranking,
                        "advanced": advanced_ids,
                        "pruned": pruned_ids,
                    }
                )
                active_ids = advanced_ids

            # Finalize candidate records for this generation
            evaluated_pop: list[dict] = []
            for cand in population:
                a = acc[cand["id"]]
                rec = {
                    **cand,
                    "games": a["games"],
                    "wins": a["wins"],
                    "win_rate": a.get("win_rate", 0.0),
                    "avg_borda": a.get("avg_borda", 0.0),
                    "fitness": a.get("fitness", 0.0),
                    "stage_reached": a["stage_reached"],
                    "stages": a["stages"],
                    "attribution": a["attribution"],
                    "llm_calls": a["llm_calls"],
                    "cost_usd": a["cost_usd"],
                    # games left out of fitness because this deck's pilot fell back to Forge's AI, and games in
                    # which any seat did
                    "excluded_games": a["excluded_games"],
                    "fallback_games": a["fallback_games"],
                }
                evaluated_pop.append(rec)

            evaluated_pop.sort(key=_candidate_rank_key)
            gen_best = evaluated_pop[0]
            mean_fit = round(sum(c["fitness"] for c in evaluated_pop) / len(evaluated_pop), 6)
            finalists = [c["id"] for c in evaluated_pop if c["stage_reached"] == len(config.stage_games)]

            gen_summary = {
                "generation": gen,
                "population_size": len(evaluated_pop),
                "finalists": finalists,
                "mean_fitness": mean_fit,
                "best_id": gen_best["id"],
                "best_fitness": gen_best["fitness"],
                "best_win_rate": gen_best["win_rate"],
                "best_borda": gen_best["avg_borda"],
                "best_origin": gen_best["origin"],
                "excluded_games": sum(c["excluded_games"] for c in evaluated_pop),
                "stages": stage_logs,
                "candidates": [
                    {k: v for k, v in c.items() if k != "attribution"}
                    for c in evaluated_pop
                ],
            }
            _write_json_atomic(gen_dir / "summary.json", gen_summary)

            # The best is chosen among this generation's finalists only: they played the same games. A best kept across
            # generations compares scores from different pods, and the luckiest of many draws wins it (winner's curse).
            best = _best_record(gen_best, base_main)
            _write_best_artifacts(out_dir, best, base_main, commanders, card_db=card_db, combos=combos)

            state["completed_generations"] = gen + 1
            state["generations_history"].append(
                {
                    "generation": gen,
                    "population_size": len(evaluated_pop),
                    "finalists": len(finalists),
                    "mean_fitness": mean_fit,
                    "best_id": gen_best["id"],
                    "best_fitness": gen_best["fitness"],
                    "best_win_rate": gen_best["win_rate"],
                    "best_borda": gen_best["avg_borda"],
                    "best_origin": gen_best["origin"],
                    "excluded_games": sum(c["excluded_games"] for c in evaluated_pop),
                }
            )
            state["last_population"] = evaluated_pop
            state["partial_generation"] = None
            state["best_candidate"] = best
            state["wall_seconds"] = round(float(state.get("wall_seconds", 0.0)) + (time.monotonic() - t0), 2)
            t0 = time.monotonic()
            state["updated_at"] = datetime.now().isoformat(timespec="seconds")
            _write_json_atomic(state_path, state)

            echo(
                f"  -> Gen {gen:02d} complete: best={gen_best['id']} ({gen_best['origin']}) "
                f"fit={gen_best['fitness']:.4f} borda={gen_best['avg_borda'] * 100:.1f}% "
                f"WR={gen_best['win_rate'] * 100:.1f}% | mean={mean_fit:.4f}"
            )

        # Confirmation: the best against the base on fresh seeds and pods that both decks play, game for game. The best
        # won a selection on its generation's games, so its score there is biased upward; on games it was not chosen
        # on, the paired difference is not.
        best = state.get("best_candidate")
        if best is None or config.confirm_games == 0:
            return state
        against_main, against_name, against_key = base_main, "the base deck", None
        if config.confirm_against is not None:
            against_commanders, against_main, _ = _load_base_deck(Path(config.confirm_against), card_db)
            if sorted(against_commanders) != sorted(commanders):
                raise ValueError(f"--confirm-against {config.confirm_against} has commanders {against_commanders}, "
                                 f"not the base deck's {commanders}.")
            against_name, against_key = Path(config.confirm_against).name, str(config.confirm_against)
        confirmation = state.get("confirmation") or {}
        if (confirmation.get("best_id") != best["id"] or confirmation.get("games") != config.confirm_games
                or confirmation.get("against") != against_key):
            confirmation = {"best_id": best["id"], "games": config.confirm_games, "against": against_key, "results": {},
                            "summary": None}
            state["confirmation"] = confirmation
        if confirmation["summary"] is None:
            if _deck_signature(best["main"]) == _deck_signature(against_main):
                confirmation["summary"] = {"same_as_base": True, "distinguishable": False,
                                           "verdict": f"The best deck is {against_name}: there is nothing to confirm."}
            else:
                confirm_dir = out_dir / "confirm"
                confirm_dir.mkdir(parents=True, exist_ok=True)
                decks: dict[str, dict] = {}
                for label, main in (("base", against_main), ("best", best["main"])):
                    path = confirm_dir / f"{label}.txt"
                    path.write_text(format_decklist_mtgo(commanders, main), encoding="utf-8")
                    decks[label] = {"id": f"confirm-{label}", "generation": -1, "origin": label,
                                    "commanders": list(commanders), "main": list(main), "deck_path": str(path)}
                echo(f"[Confirmation] {best['id']} against {against_name}, {config.confirm_games} game(s) each on shared seeds")
                def confirm(job: tuple[int, tuple[int, list[Path], int], str]) -> dict | None:
                    block, (seed, pod, n_games), label = job
                    return evaluate(confirmation["results"], f"{block}:{label}",
                                    candidate={**decks[label], "eval_dir": str(confirm_dir / "evals" / f"pod-{block}" / label)},
                                    opponents=pod, games=n_games, seed=seed, generation=-1, stage=block)

                jobs = [(block, pod, label) for block, pod in enumerate(_confirmation_pods(config)) for label in decks]
                at_once = max(1, config.workers // config.pod_games) if config.pod_games > 0 else 1
                if at_once > 1 and len(jobs) > 1:
                    with ThreadPoolExecutor(max_workers=min(at_once, len(jobs))) as pool:
                        outcomes = list(pool.map(confirm, jobs))
                else:
                    outcomes = []
                    for job in jobs:
                        outcomes.append(confirm(job))
                        if outcomes[-1] is None:
                            break
                if len(outcomes) < len(jobs) or any(res is None for res in outcomes):
                    return state
                confirmation["summary"] = {**confirmation_summary(confirmation["results"], borda_weight=config.borda_weight,
                                                                  against=against_name),
                                           **({"against": against_key} if against_key else {})}
            state["wall_seconds"] = round(float(state.get("wall_seconds", 0.0)) + (time.monotonic() - t0), 2)
            state["updated_at"] = datetime.now().isoformat(timespec="seconds")
            _write_json_atomic(state_path, state)
            _write_best_artifacts(out_dir, best, base_main, commanders, card_db=card_db, combos=combos,
                                  confirmation=confirmation["summary"])
            echo(f"[Confirmation] {confirmation['summary']['verdict']}")
        return state
    finally:
        if owns_db and card_db is not None:
            card_db.close()


# ---------------------------------------------------------------------------
# Terminal Report Renderer
# ---------------------------------------------------------------------------


def render_evolution_report(state: dict) -> str:
    """Render a crisp terminal summary report for an evolution state dict."""
    history = state.get("generations_history") or []
    best = state.get("best_candidate")
    cfg = state.get("config") or {}
    target_b = cfg.get("target_bracket")
    bracket_lbl = f"Bracket {target_b}" if target_b is not None else "Unrestricted"
    total_games = int(state.get("total_games") or 0)
    best_fit = f"{best['fitness']:.4f}" if best else "-"

    lines = [
        f"FORGE EVOLUTION REPORT  {len(history)} generation(s) | {total_games} game(s) | {bracket_lbl} | Best fitness: {best_fit}",
    ]
    if excluded := int(state.get("total_excluded_games") or 0):
        lines.append(f"  {excluded} game(s) left out of fitness: the deck under test fell back to Forge's AI in them")
    if state.get("halted"):
        lines.append(f"  STOPPED: {'; '.join(state['halted'])}")
    if state.get("total_llm_calls") or state.get("total_cost_usd"):
        lines.append(
            f"  LLM telemetry: {state.get('total_llm_calls', 0)} call(s), "
            f"${float(state.get('total_cost_usd', 0.0)):.2f} est. | Wall time: {float(state.get('wall_seconds', 0.0)):.1f}s"
        )

    if history:
        lines.append("")
        lines.append("GEN  cands  finalists  best_fit  best_borda  best_wr   mean_fit  best_id")
        for row in history:
            lines.append(
                f" {row['generation']:>2}  {row['population_size']:>5}  {row['finalists']:>9}  "
                f"{row['best_fitness']:>8.4f}  {row['best_borda'] * 100:>9.1f}%  {row['best_win_rate'] * 100:>6.1f}%  "
                f"{row['mean_fitness']:>8.4f}  {row['best_id']} ({row.get('best_origin', '')})"
            )

    summary = (state.get("confirmation") or {}).get("summary")
    if best:
        lines.append("")
        lines.append(f"BEST  {best['id']}, the best finalist of generation {best['generation']} on the games they shared "
                     f"(fitness {best['fitness']:.4f} there, biased upward by the choice)")
        if summary:
            lines.append(f"CONFIRMATION  {summary['verdict']}")
        elif int(cfg.get("confirm_games") or 0) > 0:
            lines.append("CONFIRMATION  not run yet: resume the run to play it")
    if best:
        diff = best.get("diff_vs_base") or {}
        removed = diff.get("removed") or []
        added = diff.get("added") or []
        lines.append("")
        lines.append(f"BEST DECK DIFF VS BASE ({best['id']}, {len(added)} swap(s)):")
        if not removed and not added:
            lines.append("  (identical to base deck)")
        else:
            for card in removed:
                lines.append(f"  - {card}")
            for card in added:
                lines.append(f"  + {card}")

    return "\n".join(lines)


__all__ = [
    "BASIC_LANDS",
    "DECK_SIZE",
    "EvolutionConfig",
    "build_role_map",
    "check_bracket_compliance",
    "classify_deck_bracket",
    "combo_locks",
    "compute_cut_weights",
    "compute_fitness",
    "confirmation_summary",
    "copy_limit",
    "crossover_decks",
    "deck_diff_vs_base",
    "format_decklist_mtgo",
    "game_records",
    "grants_protection",
    "load_pool_file",
    "mutate_deck",
    "paired_difference",
    "reactive_cards",
    "render_evolution_report",
    "resume_mismatches",
    "run_evolution",
    "select_next_generation",
    "select_pod_opponents",
    "shrunk_card_effects",
    "validate_candidate",
    "validate_pool_cards",
]
