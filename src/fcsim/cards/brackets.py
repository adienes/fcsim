"""Official December 14, 2026 WotC Commander Brackets rules and Game Changers list."""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache

BRACKET_RULES_DATE = "2026-12-14"

BRACKET_NAMES: dict[int, str] = {
    1: "Exhibition",
    2: "Battlecruiser",
    3: "Clash",
    4: "High-Power",
    5: "Unlimited",
}

GAME_CHANGERS_BY_CATEGORY: dict[str, frozenset[str]] = {
    "disruption": frozenset((
        "Aura Shards",
        "Braids, Cabal Minion",
        "Cyclonic Rift",
        "Drannith Magistrate",
        "Farewell",
        "Fierce Guardianship",
        "Force of Will",
        "Glacial Chasm",
        "Grand Arbiter Augustin IV",
        "Humility",
        "Narset, Parter of Veils",
        "Notion Thief",
        "Opposition Agent",
        "Orcish Bowmasters",
        "Teferi's Protection",
        "Tergrid, God of Fright",
        "The Tabernacle at Pendrell Vale",
    )),
    "tutors": frozenset((
        "Crop Rotation",
        "Demonic Consultation",
        "Demonic Tutor",
        "Enlightened Tutor",
        "Entomb",
        "Gamble",
        "Gifts Ungiven",
        "Imperial Seal",
        "Intuition",
        "Mystical Tutor",
        "Natural Order",
        "Survival of the Fittest",
        "Tainted Pact",
        "Vampiric Tutor",
        "Worldly Tutor",
    )),
    "resource_advantage": frozenset((
        "Bolas's Citadel",
        "Field of the Dead",
        "Griselbrand",
        "Jeska's Will",
        "Mana Drain",
        "Necropotence",
        "Rhystic Study",
        "Seedborn Muse",
        "Smothering Tithe",
        "Sylvan Primordial",
        "The One Ring",
    )),
    "permanent_fast_mana": frozenset((
        "Ancient Tomb",
        "Chrome Mox",
        "Gaea's Cradle",
        "Gemstone Caverns",
        "Grim Monolith",
        "Lion's Eye Diamond",
        "Mana Vault",
        "Mishra's Workshop",
        "Mox Amber",
        "Mox Diamond",
        "Mox Opal",
        "Serra's Sanctum",
    )),
    "combo_pieces": frozenset((
        "Ad Nauseam",
        "Displacer Kitten",
        "Thassa's Oracle",
        "Underworld Breach",
    )),
}

PERMANENT_FAST_MANA: frozenset[str] = GAME_CHANGERS_BY_CATEGORY["permanent_fast_mana"]
GAME_CHANGERS: frozenset[str] = frozenset().union(*GAME_CHANGERS_BY_CATEGORY.values())

_WHITESPACE = re.compile(r"\s+")
_SPLIT_SEP = re.compile(r"\s*//\s*")

# Per-bracket hard limits (None means unlimited).
_BRACKET_LIMITS: dict[int, dict[str, int | bool | None]] = {
    # Brackets 1-3 allow no intent to take more than one extra turn: the announcement's test is "more than one
    # extra-turn card in your deck". Bracket 4 still bans mass land denial; only Bracket 5 has no restrictions.
    1: {"max_gc": 0, "max_pfm": 0, "allow_two_card_combo": False, "allow_mld": False, "max_extra_turns": 1},
    2: {"max_gc": 0, "max_pfm": 0, "allow_two_card_combo": False, "allow_mld": False, "max_extra_turns": 1},
    3: {"max_gc": 3, "max_pfm": 0, "allow_two_card_combo": False, "allow_mld": False, "max_extra_turns": 1},
    4: {"max_gc": 6, "max_pfm": 3, "allow_two_card_combo": True, "allow_mld": False, "max_extra_turns": None},
    5: {"max_gc": None, "max_pfm": None, "allow_two_card_combo": True, "allow_mld": True, "max_extra_turns": None},
}


def _normalize(name: str) -> str:
    text = name.replace("’", "'").replace("‘", "'").strip().casefold()
    return _WHITESPACE.sub(" ", text)


_CATEGORY_BY_NORM: dict[str, str] = {}
_CANONICAL_BY_NORM: dict[str, str] = {}
for _category, _cards in GAME_CHANGERS_BY_CATEGORY.items():
    for _card in _cards:
        _norm = _normalize(_card)
        _CATEGORY_BY_NORM[_norm] = _category
        _CANONICAL_BY_NORM[_norm] = _card


@lru_cache(maxsize=None)
def _lookup_norm(name: str) -> str | None:
    """Resolve a card name (or front face of a split/DFC separated by ` // `) to its normalized GC key."""
    if not name:
        return None
    norm = _normalize(name)
    if norm in _CATEGORY_BY_NORM:
        return norm
    if "//" in norm:
        front = _SPLIT_SEP.split(norm, maxsplit=1)[0]
        if front in _CATEGORY_BY_NORM:
            return front
    return None


def game_changer_category(name: str) -> str | None:
    """Return the official Game Changer category for a card name, or None if it is not a Game Changer."""
    key = _lookup_norm(name)
    return _CATEGORY_BY_NORM[key] if key is not None else None


def is_game_changer(name: str) -> bool:
    """Return True if the card is on the December 14, 2026 WotC Game Changers list."""
    return _lookup_norm(name) is not None


def is_permanent_fast_mana(name: str) -> bool:
    """Return True if the card is in the Permanent Fast Mana Game Changer category."""
    return game_changer_category(name) == "permanent_fast_mana"


def _collect_game_changers(card_names: Iterable[str]) -> tuple[list[str], list[str], dict[str, list[str]]]:
    """Deduplicate and categorize canonical Game Changers present in `card_names`."""
    found_by_cat: dict[str, set[str]] = {cat: set() for cat in GAME_CHANGERS_BY_CATEGORY}
    for raw in card_names:
        key = _lookup_norm(raw)
        if key is not None:
            found_by_cat[_CATEGORY_BY_NORM[key]].add(_CANONICAL_BY_NORM[key])

    by_category = {
        cat: sorted(cards)
        for cat, cards in found_by_cat.items()
        if cards
    }
    game_changers = sorted(card for cards in by_category.values() for card in cards)
    permanent_fast_mana = list(by_category.get("permanent_fast_mana", ()))
    return game_changers, permanent_fast_mana, by_category


def classify_bracket(
    card_names: Iterable[str],
    *,
    has_two_card_combo: bool | None = None,
    has_mld: bool = False,
    extra_turn_count: int = 0,
) -> dict:
    """Classify the minimum official Commander Bracket (Dec 14, 2026 rules) required for a deck.

    Two-card combos are not found from the card text: `has_two_card_combo` is None until someone says (a deck.toml's
    `combos`), and the result then lists them under `unchecked` rather than passing them as absent."""
    game_changers, permanent_fast_mana, by_category = _collect_game_changers(card_names)
    gc_count = len(game_changers)
    pfm_count = len(permanent_fast_mana)

    min_bracket = 1
    reasons: list[str] = []

    if gc_count > 6:
        min_bracket = max(min_bracket, 5)
        reasons.append(f"{gc_count} Game Changers (exceeds Bracket 4 max of 6)")
    elif gc_count > 3:
        min_bracket = max(min_bracket, 4)
        reasons.append(f"{gc_count} Game Changers (exceeds Bracket 3 max of 3)")
    elif gc_count > 0:
        min_bracket = max(min_bracket, 3)
        noun = "Game Changer" if gc_count == 1 else "Game Changers"
        reasons.append(f"{gc_count} {noun} (Brackets 1-2 allow 0)")

    if pfm_count > 3:
        min_bracket = max(min_bracket, 5)
        reasons.append(
            f"{pfm_count} Permanent Fast Mana ({', '.join(permanent_fast_mana)}; exceeds Bracket 4 max of 3)"
        )
    elif pfm_count > 0:
        min_bracket = max(min_bracket, 4)
        reasons.append(
            f"{pfm_count} Permanent Fast Mana ({', '.join(permanent_fast_mana)}; Bracket 3 allows 0)"
        )

    if has_two_card_combo:
        min_bracket = max(min_bracket, 4)
        reasons.append("2-card combo (requires Bracket 4+)")

    if has_mld:
        min_bracket = max(min_bracket, 5)
        reasons.append("mass land denial (requires Bracket 5)")

    if extra_turn_count >= 2:
        min_bracket = max(min_bracket, 4)
        reasons.append(f"{extra_turn_count} extra-turn cards (Brackets 1-3: no intent to take multiple extra turns)")

    return {
        "min_bracket": min_bracket,
        "bracket_name": BRACKET_NAMES[min_bracket],
        "rules_date": BRACKET_RULES_DATE,
        "game_changers": game_changers,
        "gc_count": gc_count,
        "permanent_fast_mana": permanent_fast_mana,
        "pfm_count": pfm_count,
        "by_category": by_category,
        "reasons": reasons,
        "unchecked": ["two-card combos"] if has_two_card_combo is None else [],
    }


def over_limit(card_names: Iterable[str], target_bracket: int) -> list[str]:
    """The Game Changers of which `target_bracket` allows fewer than there are: some of these must go."""
    limits = _BRACKET_LIMITS[target_bracket]
    game_changers, permanent_fast_mana, _ = _collect_game_changers(card_names)
    return [name for kind, most in ((permanent_fast_mana, limits["max_pfm"]), (game_changers, limits["max_gc"]))
            if most is not None and len(kind) > most for name in kind]


def fits_bracket(
    card_names: Iterable[str],
    target_bracket: int,
    *,
    has_two_card_combo: bool | None = None,
    has_mld: bool = False,
    extra_turn_count: int = 0,
) -> tuple[bool, list[str]]:
    """Return `(fits, violations)` checking whether a deck satisfies `target_bracket` (1..5)."""
    if target_bracket not in _BRACKET_LIMITS:
        raise ValueError(f"Unknown Commander bracket {target_bracket!r}; expected 1..5.")

    limits = _BRACKET_LIMITS[target_bracket]
    label = f"Bracket {target_bracket} ({BRACKET_NAMES[target_bracket]})"
    game_changers, permanent_fast_mana, _ = _collect_game_changers(card_names)
    gc_count = len(game_changers)
    pfm_count = len(permanent_fast_mana)

    violations: list[str] = []

    max_gc = limits["max_gc"]
    if isinstance(max_gc, int) and gc_count > max_gc:
        violations.append(f"{gc_count} Game Changers exceeds {label} limit of {max_gc}")

    max_pfm = limits["max_pfm"]
    if isinstance(max_pfm, int) and pfm_count > max_pfm:
        violations.append(
            f"{pfm_count} Permanent Fast Mana ({', '.join(permanent_fast_mana)}) exceeds {label} limit of {max_pfm}"
        )

    if has_two_card_combo and not limits["allow_two_card_combo"]:
        violations.append(f"2-card combos are not allowed in {label}")

    if has_mld and not limits["allow_mld"]:
        violations.append(f"mass land denial is not allowed in {label}")

    max_extra_turns = limits["max_extra_turns"]
    if isinstance(max_extra_turns, int) and extra_turn_count > max_extra_turns:
        violations.append(f"{extra_turn_count} extra-turn cards exceeds {label} limit of {max_extra_turns}")

    return len(violations) == 0, violations
