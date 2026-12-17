"""Compiled Deck Brain: offline synthesis, strict card validation, telemetry refinement, and loading.

"Build, Don't Play": compile a Commander deck's strategic plan ONCE with a frontier model (e.g. Opus 5.5)
into an inspectable, card-validated `brain.json`, and execute it inside `SearchPlayerController` at
0 runtime tokens/game.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import unicodedata
from collections import Counter
from collections.abc import Collection
from pathlib import Path
from typing import Any

from ..agents import Budget, ClaudeCodeRunner, Reply, Runner
from ..cards import Card, CardDatabase, Deck, read_decklist, resolve
from ..workshop.project import DeckProject, deck_argument
from .report import aggregate_forge, load_games

BRAIN_SCHEMA_VERSION = 1

CARD_LOCATION_OPS = frozenset({
    "in_hand", "not_in_hand",
    "in_play", "not_in_play",
    "in_graveyard", "not_in_graveyard",
    "in_library", "not_in_library",
    "in_exile", "not_in_exile",
})
BOOL_OPS = frozenset({
    "commander_out",
    "is_my_turn",
    "stack_empty",
    "opp_stack_threat",
})
TYPE_COUNT_OPS = frozenset({
    "type_in_play_ge",
    "type_in_play_lt",
    "in_graveyard_type_ge",
})
NUMERIC_OPS = frozenset({
    "lands_lt", "lands_ge",
    "mana_ge", "mana_lt",
    "untapped_mana_ge", "untapped_mana_lt",
    "pool_mana_ge", "pool_mana_lt",
    "turn_ge", "turn_lt",
    "round_ge", "round_lt",
    "opp_creatures_ge", "opp_creatures_lt", "max_opp_creatures_ge",
    "my_creatures_ge", "my_creatures_lt",
    "min_opp_life_le", "min_opp_life_ge",
    "my_life_le", "my_life_ge",
    "hand_size_le", "hand_size_ge",
})
VALID_CONDITION_OPS = CARD_LOCATION_OPS | BOOL_OPS | TYPE_COUNT_OPS | NUMERIC_OPS
VALID_COLORS = frozenset({"W", "U", "B", "R", "G"})
VALID_ZONES = frozenset({"battlefield", "hand", "graveyard", "any"})
VALID_SWEEPER_AFFECTS = frozenset({"all_creatures", "all_nonland", "all_nonland_nonlegendary", "target_player"})
BASIC_LAND_NAMES = frozenset({"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"})

_TOP_KEYS = frozenset({
    "schema_version", "deck_name", "commanders", "notes", "deck_digest",
    "mulligan", "tutors", "synergy_weights", "timing_guards", "priority_whitelist", "combo_loops",
})
_MULLIGAN_KEYS = frozenset({
    "min_lands", "max_lands", "min_colors", "required_colors", "keep_score", "keep_at_cards",
    "ramp_cards", "early_plays", "engine_cards", "avoid_in_opener", "bottom_priority", "keep_priority",
})
_TUTOR_KEYS = frozenset({"name", "source", "when", "gifts_pile", "targets"})
_COND_KEYS = frozenset({"op", "card", "type", "value"})
_SYNERGY_KEYS = frozenset({"card", "zone", "base", "target_bonus", "when"})
_TIMING_KEYS = frozenset({"hold_for_opponent_turn", "sweeper_restraint"})
_HOLD_KEYS = frozenset({
    "card", "allow_if_lethal", "allow_if_stack_threat", "allow_on_own_stack",
    "allow_in_combat", "allow_if_opp_creatures_ge", "allow_if_life_le",
})
_SWEEPER_KEYS = frozenset({
    "card", "affects", "min_opp_creatures", "min_opp_nonlands",
    "max_own_advantage", "nonlegendary_only", "ignore_if_life_le",
})
_LOOP_KEYS = frozenset({
    "name", "requires_in_play", "requires_in_hand", "when", "steps",
    "repeat", "float_mana", "only_my_main", "stop_at_pool_mana",
    "max_triggers_per_turn", "max_triggers_per_game",
})
_STEP_KEYS = frozenset({"card", "ability_contains", "is_spell", "target_opponent"})


_CONDITION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "op": {"type": "string", "enum": sorted(VALID_CONDITION_OPS)},
        "card": {"type": "string", "description": "Exact card name from deck (for card-location ops)."},
        "type": {"type": "string", "description": "Type/subtype filter (e.g. 'Legendary Wizard', 'Instant,Sorcery') for type count ops."},
        "value": {"type": ["integer", "boolean"], "description": "Numeric threshold or boolean value."},
    },
    "required": ["op"],
    "additionalProperties": False,
}

BRAIN_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "schema_version": {"type": "integer", "enum": [BRAIN_SCHEMA_VERSION]},
        "deck_name": {"type": "string"},
        "commanders": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string"},
        "deck_digest": {"type": "string"},
        "mulligan": {
            "type": "object",
            "properties": {
                "min_lands": {"type": "integer", "minimum": 0, "maximum": 7},
                "max_lands": {"type": "integer", "minimum": 1, "maximum": 7},
                "min_colors": {"type": "integer", "minimum": 0, "maximum": 5},
                "required_colors": {"type": "array", "items": {"type": "string", "enum": ["W", "U", "B", "R", "G"]}},
                "keep_score": {
                    "type": "number",
                    "description": "Minimum rubric score to keep a 7-card hand (3-4 lands=+1.0, ramp=+1.5, early_play=+1.0, engine=+1.0, other <=3mv=+0.5, avoid=-0.75, missing min_colors=-1.5; typical threshold 1.5-2.5).",
                },
                "keep_at_cards": {
                    "type": "integer",
                    "minimum": 4,
                    "maximum": 7,
                    "description": "Auto-keep playable hands (1..max_lands lands) once mulliganed down to this size (default 5; never set >=6 unless disabling mulligans).",
                },
                "ramp_cards": {"type": "array", "items": {"type": "string"}},
                "early_plays": {"type": "array", "items": {"type": "string"}},
                "engine_cards": {"type": "array", "items": {"type": "string"}},
                "avoid_in_opener": {"type": "array", "items": {"type": "string"}},
                "bottom_priority": {"type": "array", "items": {"type": "string"}},
                "keep_priority": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["min_lands", "max_lands", "keep_score"],
            "additionalProperties": False,
        },
        "tutors": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "source": {"type": "string", "description": "Exact tutor card name or '*' for any library tutor."},
                    "when": {"type": "array", "items": _CONDITION_SCHEMA},
                    "gifts_pile": {
                        "type": "array",
                        "items": {"type": "string"},
                        "maxItems": 4,
                        "description": "Ordered 4-card distinct pile for multi-card opponent-split tutors.",
                    },
                    "targets": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Ordered priority list of cards to fetch from library.",
                    },
                },
                "required": ["name", "source", "targets"],
                "additionalProperties": False,
            },
        },
        "synergy_weights": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "card": {"type": "string"},
                    "zone": {
                        "type": "string",
                        "enum": ["battlefield", "hand", "graveyard", "any"],
                        "description": "Use 'battlefield' or 'graveyard' for rollout base bonuses. Use 'hand' ONLY with base=0 for target_bonus (never put positive base on hand cards or rollouts will hoard them).",
                    },
                    "base": {"type": "number", "minimum": -1.0, "maximum": 1.0},
                    "target_bonus": {"type": "integer", "minimum": -500, "maximum": 500},
                    "when": {"type": "array", "items": _CONDITION_SCHEMA},
                },
                "required": ["card", "base"],
                "additionalProperties": False,
            },
        },
        "timing_guards": {
            "type": "object",
            "properties": {
                "hold_for_opponent_turn": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "card": {"type": "string"},
                            "allow_if_lethal": {"type": "boolean"},
                            "allow_if_stack_threat": {"type": "boolean"},
                            "allow_on_own_stack": {"type": "boolean"},
                            "allow_in_combat": {"type": "boolean"},
                            "allow_if_opp_creatures_ge": {"type": "integer", "minimum": 1},
                            "allow_if_life_le": {"type": "integer", "minimum": 0},
                        },
                        "required": ["card"],
                        "additionalProperties": False,
                    },
                },
                "sweeper_restraint": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "card": {"type": "string"},
                            "affects": {
                                "type": "string",
                                "enum": ["all_creatures", "all_nonland", "all_nonland_nonlegendary", "target_player"],
                                "description": "What permanents the sweeper removes ('target_player' for one-sided bounces/wipes that never hit our own board).",
                            },
                            "min_opp_creatures": {"type": "integer", "minimum": 0},
                            "min_opp_nonlands": {"type": "integer", "minimum": 0},
                            "max_own_advantage": {"type": "integer"},
                            "nonlegendary_only": {"type": "boolean"},
                            "ignore_if_life_le": {"type": "integer", "minimum": 0},
                        },
                        "required": ["card"],
                        "additionalProperties": False,
                    },
                },
            },
            "additionalProperties": False,
        },
        "priority_whitelist": {"type": "array", "items": {"type": "string"}},
        "combo_loops": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "requires_in_play": {"type": "array", "items": {"type": "string"}},
                    "requires_in_hand": {"type": "array", "items": {"type": "string"}},
                    "when": {"type": "array", "items": _CONDITION_SCHEMA},
                    "steps": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "properties": {
                                "card": {"type": "string"},
                                "ability_contains": {"type": "string"},
                                "is_spell": {"type": "boolean"},
                                "target_opponent": {"type": "boolean"},
                            },
                            "required": ["card"],
                            "additionalProperties": False,
                        },
                    },
                    "repeat": {"type": "integer", "minimum": 1, "maximum": 100},
                    "float_mana": {"type": "boolean"},
                    "only_my_main": {"type": "boolean"},
                    "stop_at_pool_mana": {"type": "integer", "minimum": 0},
                    "max_triggers_per_turn": {"type": "integer", "minimum": 1},
                    "max_triggers_per_game": {"type": "integer", "minimum": 1},
                },
                "required": ["name", "requires_in_play", "steps"],
                "additionalProperties": False,
            },
        },
    },
    "required": [
        "schema_version",
        "deck_name",
        "commanders",
        "mulligan",
        "tutors",
        "synergy_weights",
        "timing_guards",
        "priority_whitelist",
        "combo_loops",
    ],
    "additionalProperties": False,
}


def _norm(name: str) -> str:
    cleaned = name.strip().replace("\u2019", "'").replace("\u2018", "'")
    nfkd = unicodedata.normalize("NFKD", cleaned)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def _front_face(name: str) -> str:
    return name.split(" // ", 1)[0].strip()


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_finite_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def deck_digest(deck: Deck) -> str:
    """Stable SHA-256 prefix over the deck's sorted commanders and card multiset."""
    parts = sorted([f"C:{_norm(c.name)}" for c in deck.commanders] + [f"{qty}:{_norm(c.name)}" for c, qty in deck.cards])
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def brain_sha256(brain: dict[str, Any]) -> str:
    """Stable SHA-256 prefix of a canonicalized brain dictionary."""
    raw = json.dumps(brain, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _build_deck_card_map(deck: Deck | Collection[str] | None) -> dict[str, str] | None:
    if deck is None:
        return None
    mapping: dict[str, str] = {}
    if isinstance(deck, Deck):
        cards: list[Card] = [*deck.commanders, *(c for c, _ in deck.cards)]
        for card in cards:
            mapping[_norm(card.name)] = card.name
            mapping[_norm(_front_face(card.name))] = card.name
            for face in card.faces:
                mapping[_norm(face.name)] = card.name
    else:
        for raw in deck:
            mapping[_norm(raw)] = raw
            mapping[_norm(_front_face(raw))] = raw
    return mapping


def validate_brain(
    brain: dict[str, Any],
    deck: Deck | Collection[str] | None = None,
    *,
    strict_cards: bool = True,
) -> dict[str, Any]:
    """Strictly validate and canonicalize a compiled `brain.json` dict (matching Java `DeckBrain.fromJson`).

    Rejects unknown keys, bool-as-int, NaN/Inf, out-of-range fields, and any card name not in `deck`.
    """
    if not isinstance(brain, dict):
        raise ValueError("DeckBrain must be a JSON object.")

    out = copy.deepcopy(brain)
    errors: list[str] = []
    card_map = _build_deck_card_map(deck) if strict_cards else None

    def check_keys(obj: dict[str, Any], valid: frozenset[str], where: str) -> None:
        unknown = sorted(set(obj) - valid)
        if unknown:
            errors.append(f"{where}: unknown key(s): {', '.join(unknown)}")

    check_keys(out, _TOP_KEYS, "root")

    version = out.get("schema_version", BRAIN_SCHEMA_VERSION)
    if not _is_int(version) or version != BRAIN_SCHEMA_VERSION:
        errors.append(f"schema_version must be {BRAIN_SCHEMA_VERSION}, got {version!r}")
    else:
        out["schema_version"] = BRAIN_SCHEMA_VERSION

    def check_card(raw: Any, where: str) -> str:
        if not isinstance(raw, str) or not raw.strip():
            errors.append(f"{where}: card name must be a non-empty string")
            return ""
        if card_map is None:
            return raw.strip()
        key = _norm(raw)
        if key in card_map:
            return card_map[key]
        fkey = _norm(_front_face(raw))
        if fkey in card_map:
            return card_map[fkey]
        errors.append(f"{where}: card {raw!r} is not in the deck")
        return raw.strip()

    def check_card_list(items: Any, where: str) -> list[str]:
        if items is None:
            return []
        if not isinstance(items, list):
            errors.append(f"{where}: must be a list of card names")
            return []
        return [check_card(item, f"{where}[{i}]") for i, item in enumerate(items)]

    def check_int_field(obj: dict[str, Any], key: str, where: str, lo: int | None = None, hi: int | None = None) -> None:
        if key not in obj or obj[key] is None:
            return
        v = obj[key]
        if not _is_int(v):
            errors.append(f"{where}.{key}: must be an integer, got {v!r}")
            return
        if lo is not None and v < lo:
            errors.append(f"{where}.{key}: must be >= {lo}, got {v}")
        if hi is not None and v > hi:
            errors.append(f"{where}.{key}: must be <= {hi}, got {v}")

    def check_bool_field(obj: dict[str, Any], key: str, where: str) -> None:
        if key not in obj or obj[key] is None:
            return
        if not isinstance(obj[key], bool):
            errors.append(f"{where}.{key}: must be a boolean, got {obj[key]!r}")

    def check_conditions(conds: Any, where: str) -> list[dict[str, Any]]:
        if conds is None:
            return []
        if not isinstance(conds, list):
            errors.append(f"{where}: must be a list of conditions")
            return []
        cleaned = []
        for i, cond in enumerate(conds):
            loc = f"{where}[{i}]"
            if not isinstance(cond, dict):
                errors.append(f"{loc}: condition must be an object")
                continue
            check_keys(cond, _COND_KEYS, loc)
            op = cond.get("op")
            if not isinstance(op, str) or op.lower() not in VALID_CONDITION_OPS:
                errors.append(f"{loc}: unknown condition op {op!r}")
                continue
            op_l = op.lower()
            entry: dict[str, Any] = {"op": op_l}
            if op_l in CARD_LOCATION_OPS:
                entry["card"] = check_card(cond.get("card"), f"{loc}.card")
            elif op_l in BOOL_OPS:
                val = cond.get("value", True)
                if not isinstance(val, bool):
                    errors.append(f"{loc}.value: must be boolean for {op_l}")
                else:
                    entry["value"] = val
            elif op_l in TYPE_COUNT_OPS:
                ts = cond.get("type")
                if not isinstance(ts, str) or not ts.strip():
                    errors.append(f"{loc}.type: non-empty type string required for {op_l}")
                else:
                    entry["type"] = ts.strip()
                val = cond.get("value", 1)
                if not _is_int(val):
                    errors.append(f"{loc}.value: integer required for {op_l}")
                else:
                    entry["value"] = val
            else:
                val = cond.get("value")
                if not _is_int(val):
                    errors.append(f"{loc}.value: integer required for {op_l}")
                else:
                    entry["value"] = val
            cleaned.append(entry)
        return cleaned

    if "commanders" in out and out["commanders"] is not None:
        out["commanders"] = check_card_list(out["commanders"], "commanders")

    # 1. Mulligan
    if "mulligan" in out and out["mulligan"] is not None:
        m = out["mulligan"]
        if not isinstance(m, dict):
            errors.append("mulligan: must be an object")
        else:
            check_keys(m, _MULLIGAN_KEYS, "mulligan")
            check_int_field(m, "min_lands", "mulligan", 0, 7)
            check_int_field(m, "max_lands", "mulligan", 1, 7)
            check_int_field(m, "min_colors", "mulligan", 0, 5)
            check_int_field(m, "keep_at_cards", "mulligan", 4, 7)
            min_l = m.get("min_lands", 2)
            max_l = m.get("max_lands", 5)
            if _is_int(min_l) and _is_int(max_l) and max_l < min_l:
                errors.append(f"mulligan: max_lands ({max_l}) < min_lands ({min_l})")
            if "keep_score" in m and m["keep_score"] is not None:
                if not _is_finite_number(m["keep_score"]):
                    errors.append(f"mulligan.keep_score: must be a finite number, got {m['keep_score']!r}")
            req_cols = m.get("required_colors", [])
            if not isinstance(req_cols, list) or any(not isinstance(c, str) or c.upper() not in VALID_COLORS for c in req_cols):
                errors.append(f"mulligan.required_colors: must be subset of {sorted(VALID_COLORS)}")
            else:
                m["required_colors"] = [c.upper() for c in req_cols]
            for field in ("ramp_cards", "early_plays", "engine_cards", "avoid_in_opener", "bottom_priority", "keep_priority"):
                if field in m:
                    m[field] = check_card_list(m[field], f"mulligan.{field}")

    # 2. Tutors
    if "tutors" in out and out["tutors"] is not None:
        if not isinstance(out["tutors"], list):
            errors.append("tutors: must be a list")
        else:
            for i, rule in enumerate(out["tutors"]):
                loc = f"tutors[{i}]"
                if not isinstance(rule, dict):
                    errors.append(f"{loc}: must be an object")
                    continue
                check_keys(rule, _TUTOR_KEYS, loc)
                src = rule.get("source", "*")
                if not isinstance(src, str) or not src.strip():
                    errors.append(f"{loc}.source: must be a card name or '*'")
                elif src.strip() != "*":
                    rule["source"] = check_card(src, f"{loc}.source")
                if "when" in rule:
                    rule["when"] = check_conditions(rule["when"], f"{loc}.when")
                if "gifts_pile" in rule and rule["gifts_pile"] is not None:
                    pile = check_card_list(rule["gifts_pile"], f"{loc}.gifts_pile")
                    if len(pile) > 4:
                        errors.append(f"{loc}.gifts_pile: at most 4 cards allowed")
                    if len({_norm(c) for c in pile}) != len(pile):
                        errors.append(f"{loc}.gifts_pile: cards must have distinct names")
                    rule["gifts_pile"] = pile
                targets = check_card_list(rule.get("targets", []), f"{loc}.targets")
                rule["targets"] = targets
                if not targets and not rule.get("gifts_pile"):
                    errors.append(f"{loc}: must provide at least one target or gifts_pile card")

    # 3. Synergy weights
    if "synergy_weights" in out and out["synergy_weights"] is not None:
        if not isinstance(out["synergy_weights"], list):
            errors.append("synergy_weights: must be a list")
        else:
            for i, sw in enumerate(out["synergy_weights"]):
                loc = f"synergy_weights[{i}]"
                if not isinstance(sw, dict):
                    errors.append(f"{loc}: must be an object")
                    continue
                check_keys(sw, _SYNERGY_KEYS, loc)
                sw["card"] = check_card(sw.get("card"), f"{loc}.card")
                zone = str(sw.get("zone", "battlefield")).strip().lower()
                if zone not in VALID_ZONES:
                    errors.append(f"{loc}.zone: must be one of {sorted(VALID_ZONES)}, got {zone!r}")
                else:
                    sw["zone"] = zone
                base = sw.get("base", 0.0)
                if not _is_finite_number(base) or not (-1.0 <= float(base) <= 1.0):
                    errors.append(f"{loc}.base: must be a finite number in [-1.0, 1.0]")
                elif zone == "hand" and float(base) != 0.0:
                    errors.append(f"{loc}.base: zone='hand' must use base=0 (hand bonuses incentivize hoarding over casting)")
                check_int_field(sw, "target_bonus", loc, -500, 500)
                if "when" in sw:
                    sw["when"] = check_conditions(sw["when"], f"{loc}.when")

    # 4. Timing guards
    if "timing_guards" in out and out["timing_guards"] is not None:
        tg = out["timing_guards"]
        if not isinstance(tg, dict):
            errors.append("timing_guards: must be an object")
        else:
            check_keys(tg, _TIMING_KEYS, "timing_guards")
            if "hold_for_opponent_turn" in tg and tg["hold_for_opponent_turn"] is not None:
                if not isinstance(tg["hold_for_opponent_turn"], list):
                    errors.append("timing_guards.hold_for_opponent_turn: must be a list")
                else:
                    for i, entry in enumerate(tg["hold_for_opponent_turn"]):
                        loc = f"timing_guards.hold_for_opponent_turn[{i}]"
                        if isinstance(entry, str):
                            tg["hold_for_opponent_turn"][i] = check_card(entry, loc)
                        elif isinstance(entry, dict):
                            check_keys(entry, _HOLD_KEYS, loc)
                            entry["card"] = check_card(entry.get("card"), f"{loc}.card")
                            for bf in ("allow_if_lethal", "allow_if_stack_threat", "allow_on_own_stack", "allow_in_combat"):
                                check_bool_field(entry, bf, loc)
                            check_int_field(entry, "allow_if_opp_creatures_ge", loc, 1)
                            check_int_field(entry, "allow_if_life_le", loc, 0)
                        else:
                            errors.append(f"{loc}: must be a card name or object")
            if "sweeper_restraint" in tg and tg["sweeper_restraint"] is not None:
                if not isinstance(tg["sweeper_restraint"], list):
                    errors.append("timing_guards.sweeper_restraint: must be a list")
                else:
                    for i, entry in enumerate(tg["sweeper_restraint"]):
                        loc = f"timing_guards.sweeper_restraint[{i}]"
                        if isinstance(entry, str):
                            tg["sweeper_restraint"][i] = check_card(entry, loc)
                        elif isinstance(entry, dict):
                            check_keys(entry, _SWEEPER_KEYS, loc)
                            entry["card"] = check_card(entry.get("card"), f"{loc}.card")
                            if "affects" in entry and entry["affects"] is not None:
                                aff = str(entry["affects"]).strip().lower()
                                if aff not in VALID_SWEEPER_AFFECTS:
                                    errors.append(f"{loc}.affects: must be one of {sorted(VALID_SWEEPER_AFFECTS)}, got {aff!r}")
                                else:
                                    entry["affects"] = aff
                            check_int_field(entry, "min_opp_creatures", loc, 0)
                            check_int_field(entry, "min_opp_nonlands", loc, 0)
                            check_int_field(entry, "max_own_advantage", loc)
                            check_int_field(entry, "ignore_if_life_le", loc, 0)
                            check_bool_field(entry, "nonlegendary_only", loc)
                        else:
                            errors.append(f"{loc}: must be a card name or object")

    # 5. Priority whitelist
    if "priority_whitelist" in out and out["priority_whitelist"] is not None:
        out["priority_whitelist"] = check_card_list(out["priority_whitelist"], "priority_whitelist")

    # 6. Combo loops
    if "combo_loops" in out and out["combo_loops"] is not None:
        if not isinstance(out["combo_loops"], list):
            errors.append("combo_loops: must be a list")
        else:
            for i, loop in enumerate(out["combo_loops"]):
                loc = f"combo_loops[{i}]"
                if not isinstance(loop, dict):
                    errors.append(f"{loc}: must be an object")
                    continue
                check_keys(loop, _LOOP_KEYS, loc)
                if "requires_in_play" in loop:
                    loop["requires_in_play"] = check_card_list(loop["requires_in_play"], f"{loc}.requires_in_play")
                if "requires_in_hand" in loop:
                    loop["requires_in_hand"] = check_card_list(loop["requires_in_hand"], f"{loc}.requires_in_hand")
                if "when" in loop:
                    loop["when"] = check_conditions(loop["when"], f"{loc}.when")
                check_int_field(loop, "repeat", loc, 1, 100)
                check_int_field(loop, "stop_at_pool_mana", loc, 0)
                check_int_field(loop, "max_triggers_per_turn", loc, 1)
                check_int_field(loop, "max_triggers_per_game", loc, 1)
                check_bool_field(loop, "float_mana", loc)
                check_bool_field(loop, "only_my_main", loc)
                steps = loop.get("steps")
                if not isinstance(steps, list) or not steps:
                    errors.append(f"{loc}.steps: must be a non-empty list")
                else:
                    for j, st in enumerate(steps):
                        sloc = f"{loc}.steps[{j}]"
                        if not isinstance(st, dict):
                            errors.append(f"{sloc}: must be an object")
                            continue
                        check_keys(st, _STEP_KEYS, sloc)
                        st["card"] = check_card(st.get("card"), f"{sloc}.card")
                        check_bool_field(st, "is_spell", sloc)
                        check_bool_field(st, "target_opponent", sloc)

    if errors:
        raise ValueError("Invalid DeckBrain:\n  - " + "\n  - ".join(errors))
    return out


def load_brain(path: str | Path, deck: Deck | Collection[str] | None = None, *, strict_cards: bool = True) -> dict[str, Any]:
    """Read a `brain.json` file and validate it (including deck card membership when `deck` is given)."""
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"DeckBrain file not found: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in DeckBrain {p}: {exc}") from exc
    return validate_brain(data, deck=deck, strict_cards=strict_cards)


def _format_card_entry(card: Card, qty: int = 1) -> str:
    prefix = f"{qty}x " if qty > 1 else ""
    faces_text = []
    for face in card.faces:
        cost = f" {face.mana_cost}" if face.mana_cost else ""
        pt = f" [{face.power}/{face.toughness}]" if face.power is not None and face.toughness is not None else ""
        loy = f" [Loyalty {face.loyalty}]" if face.loyalty is not None else ""
        text = face.oracle_text.replace("\n", " | ").strip()
        faces_text.append(f"{face.name}{cost} — {face.type_line}{pt}{loy}: {text}")
    if faces_text:
        return prefix + " // ".join(faces_text)
    return f"{prefix}{card.name} {card.mana_cost} — {card.type_line}"


def deck_card_catalog(deck: Deck) -> str:
    """Format commander(s), all non-basic cards with full Scryfall oracle text, and a basic land count."""
    lines: list[str] = ["### Commanders"]
    for c in deck.commanders:
        lines.append("- " + _format_card_entry(c))

    basics: list[str] = []
    nonbasics: list[tuple[Card, int]] = []
    for card, qty in deck.cards:
        if card.name in BASIC_LAND_NAMES or ("Basic" in card.type_line and "Land" in card.type_line):
            basics.append(f"{qty}x {card.name}")
        else:
            nonbasics.append((card, qty))

    lines.append("")
    lines.append(f"### Non-Basic Cards ({len(nonbasics)} distinct)")
    for card, qty in sorted(nonbasics, key=lambda item: (item[0].mana_value, item[0].name)):
        lines.append("- " + _format_card_entry(card, qty))

    if basics:
        lines.append("")
        lines.append("### Basic Lands")
        lines.append("- " + ", ".join(sorted(basics)))
    return "\n".join(lines)


def summarize_telemetry(games_dir: str | Path, deck_name: str | None = None) -> str:
    """Summarize recent Forge game results, brain rule utilization, and stuck/play rates for `--refine`.

    Raises `ValueError` if `deck_name` is provided and matches no deck in `games_dir`.
    """
    summary = aggregate_forge([games_dir])
    games = [g for g in load_games([games_dir]) if not g.get("stopped")]
    if not games:
        raise ValueError(f"No completed games found in {games_dir}.")

    target = None
    if deck_name:
        for name in summary["decks"]:
            if name.casefold() == deck_name.casefold():
                target = name
                break
        if target is None:
            for name in summary["decks"]:
                if deck_name.casefold() in name.casefold():
                    target = name
                    break
        if target is None:
            raise ValueError(
                f"Deck {deck_name!r} not found in {games_dir}; available seats: {sorted(summary['decks'])}."
            )
    elif summary["decks"]:
        target = next(iter(summary["decks"]))

    lines = [
        f"Recent telemetry from {games_dir}: {summary['games']} game(s) "
        f"({summary['decided']} decided, {summary['draws']} draws, avg {summary['avg_rounds']:.1f} rounds).",
    ]
    if target and target in summary["decks"]:
        d = summary["decks"][target]
        lo, hi = d["ci95"]
        lines.append(
            f"Target deck '{target}': {d['wins']}/{d['games']} wins ({d['win_rate'] * 100:.1f}%, "
            f"95% CI [{lo * 100:.1f}%, {hi * 100:.1f}%]), avg spells={d['avg_spells']:.1f}, "
            f"avg commander casts={d['avg_commander_casts']:.1f}, avg lands={d['avg_lands']:.1f}, "
            f"avg winR={d['avg_win_round']}, avg elimR={d['avg_elim_round']}."
        )
        brain_totals: Counter[str] = Counter()
        brain_games = 0
        for g in games:
            for seat in (g.get("stats") or {}).get("seats") or []:
                if seat.get("name") == target and isinstance(seat.get("brain"), dict):
                    brain_games += 1
                    for k, v in seat["brain"].items():
                        if isinstance(v, (int, float)):
                            brain_totals[k] += int(v)
        if brain_games:
            lines.append(
                f"Brain stats across {brain_games} games: "
                + ", ".join(f"{k}={v}" for k, v in sorted(brain_totals.items()))
            )

        deck_cards = summary["cards"].get(target) or {}
        # Focus on structural play/stuck telemetry (reliable even in small batches) and only quote win deltas
        # when sample size is meaningful so the compiler does not chase singleton noise.
        stuck_rows = []
        for cname, c in deck_cards.items():
            if c["seen"] < 2:
                continue
            play_pct = c["played"] / c["seen"]
            stuck_rate = c["stuck_at_end"] / c["seen"]
            if stuck_rate > 0 or play_pct < 0.5:
                stuck_rows.append((stuck_rate, 1.0 - play_pct, c["seen"], cname, play_pct, c["stuck_at_end"]))
        if stuck_rows:
            stuck_rows.sort(reverse=True)
            lines.append("Most frequently stuck / rarely cast cards (check timing_guards, priority_whitelist, or mulligan avoid_in_opener):")
            for stuck_rate, _, seen, cname, play_pct, stuck in stuck_rows[:10]:
                lines.append(
                    f"  - {cname}: seen={seen}, play%={play_pct * 100:.0f}%, stuck_at_end={stuck} ({stuck_rate * 100:.0f}%)"
                )

        min_seen_for_wr = max(8, int(0.2 * d["games"]))
        wr_rows = []
        base_wr = d["win_rate"]
        for cname, c in deck_cards.items():
            if c["seen"] < min_seen_for_wr:
                continue
            wr_seen = c["won_when_seen"] / c["seen"]
            play_pct = c["played"] / c["seen"]
            wr_rows.append((wr_seen - base_wr, c["seen"], cname, play_pct, wr_seen))
        if wr_rows:
            wr_rows.sort()
            lines.append(f"High-sample card win%|seen (min {min_seen_for_wr} seen; interpret cautiously for reactive/combo cards):")
            for delta, seen, cname, play_pct, wr_seen in wr_rows[:6]:
                lines.append(f"  - {cname}: seen={seen}, play%={play_pct * 100:.0f}%, win%|seen={wr_seen * 100:.1f}% ({delta * 100:+.1f}%)")
    return "\n".join(lines)


_COMPILER_SYSTEM = """\
You are a high-power Commander strategy compiler.
Compile a Commander deck's strategic gameplan ONCE into a clean, compact, strictly validated `brain.json`
executed inside an MTG Forge rollout search engine at zero runtime token cost.

Rules you MUST obey:
1. EVERY card name emitted in any field MUST appear verbatim in the decklist provided below. Never invent,
   abbreviate, or reference a card not in the deck.
2. Focus on high-leverage rules that close the realism gap between a short-horizon rollout bot and an expert pilot:
   - `mulligan`: realistic land bounds (typically 2-5), required colors, `keep_score` on the rubric scale
     (3-4 lands=+1.0, each ramp card=+1.5, each early_play=+1.0, each engine=+1.0, other <=3mv=+0.5, each
     avoid_in_opener=-0.75, missing min_colors=-1.5; typical threshold is 1.5 to 2.5), `keep_at_cards` (typically 5),
     fast mana/ramp (`ramp_cards`), cheap early plays (`early_plays`), core engines (`engine_cards`), clunky
     finishers to avoid in openers (`avoid_in_opener`), and ordered `bottom_priority` / `keep_priority`.
   - `tutors`: ordered conditional rules from most specific (combo completion, multi-card opponent-split tutor
     piles in `gifts_pile` of up to 4 distinct cards) to general fallback (ramp/engine/answer).
   - `synergy_weights`: modest additive rollout utility bonuses (`base` in 0.05..0.25) for battlefield engines/enablers
     and graveyard payoffs (`zone: "battlefield"` or `zone: "graveyard"`), plus `target_bonus` (-500..500) to rank
     beneficial targets (such as graveyard recursion targets or spell-copy targets). NEVER set non-zero `base` on
     `zone: "hand"` (holding cards in hand must not be rewarded over casting them; use `base: 0` if specifying a
     hand `target_bonus`).
   - `timing_guards`:
     - `hold_for_opponent_turn`: instant-speed wipes/bounces, counterspells, redirect/copy instants (use
       `allow_on_own_stack: true` when copying your own spells is a plan), and combat/protection instants (use
       `allow_in_combat: true`, `allow_if_lethal: true`, `allow_if_stack_threat: true`) that a short-horizon bot
       would otherwise jam in empty-stack own Main 1.
     - `sweeper_restraint`: wraths and board bounces with explicit `affects` (`all_creatures`, `all_nonland`,
       `all_nonland_nonlegendary` for legendary-preserving wraths, or `target_player` for one-sided bounces that
       never touch our own board) plus realistic `min_opp_creatures` or `min_opp_nonlands` thresholds.
   - `priority_whitelist`: high-impact combo, tutor, or engine spells that Forge's heuristic AI undervalues or ignores.
   - `combo_loops`: ONLY include true deterministic repeatable activated-ability loops actually present in the deck.
     Leave `combo_loops: []` if the deck has no repeatable activated infinite loop.
3. Output ONLY valid JSON matching the provided schema.
"""


def build_compile_prompt(
    deck: Deck,
    *,
    primer: str = "",
    telemetry: str = "",
    existing_brain: dict[str, Any] | None = None,
) -> str:
    parts = [
        f"Compile a `brain.json` (schema_version {BRAIN_SCHEMA_VERSION}) for this Commander deck.",
        "",
        deck_card_catalog(deck),
    ]
    if primer.strip():
        parts += ["", "### Deck Primer", primer.strip()]
    if existing_brain is not None:
        parts += [
            "",
            "### Current brain.json (to refine)",
            json.dumps(existing_brain, indent=2, ensure_ascii=False),
        ]
    if telemetry.strip():
        parts += [
            "",
            "### Recent Game Telemetry (diagnose structural weaknesses and refine rules accordingly)",
            telemetry.strip(),
        ]
    return "\n".join(parts)


def compile_brain(
    deck_path: str | Path,
    database: CardDatabase,
    *,
    runner: Runner | None = None,
    model: str = "claude-opus-5-5",
    effort: str = "high",
    out_path: str | Path | None = None,
    refine_from: str | Path | None = None,
    from_brain: str | Path | None = None,
    existing_brain: dict[str, Any] | None = None,
    online: bool = True,
    max_cost_usd: float | None = 2.0,
) -> tuple[dict[str, Any], Path | None, Reply]:
    """Compile (or refine) a deck's `brain.json` via a structured LLM call and validate every card."""
    list_path, project = deck_argument(deck_path)
    deck = resolve(read_decklist(list_path), database, online=online)
    if deck.unknown or not deck.commanders:
        raise ValueError(f"{list_path} has unrecognized cards or no commander; run `fcsim deck check` first.")

    primer = project.primer() if project is not None else ""
    dest: Path | None = Path(out_path) if out_path is not None else (project.path / "brain.json" if project is not None else None)

    prior = existing_brain
    if prior is None and from_brain is not None:
        prior = load_brain(from_brain, deck=deck, strict_cards=False)
    elif prior is None and refine_from is not None:
        for candidate in (project.path / "brain.json" if project is not None else None, dest):
            if candidate is not None and candidate.is_file():
                prior = json.loads(candidate.read_text(encoding="utf-8"))
                break
        if prior is None:
            raise ValueError(
                "--refine requires an existing brain.json; pass --from FILE or compile a baseline brain first."
            )

    deck_short = deck.commanders[0].name.split(",")[0].split(" the ")[0]
    telemetry = summarize_telemetry(refine_from, deck_name=deck_short) if refine_from is not None else ""

    prompt = build_compile_prompt(deck, primer=primer, telemetry=telemetry, existing_brain=prior)
    active_runner = runner or ClaudeCodeRunner(
        model=model,
        effort=effort,
        budget=Budget(max_calls=2, max_cost_usd=max_cost_usd),
    )

    last_error: ValueError | None = None
    reply: Reply | None = None
    validated: dict[str, Any] | None = None
    for attempt in range(2):
        ask_prompt = prompt
        if last_error is not None:
            ask_prompt = (
                prompt
                + "\n\n### Validation Error on Previous Attempt (FIX EVERY ISSUE)\n"
                + str(last_error)
            )
        reply = active_runner.ask(_COMPILER_SYSTEM, ask_prompt, schema=BRAIN_JSON_SCHEMA)
        try:
            if not isinstance(reply.data, dict):
                raise ValueError("Model did not return a JSON object for brain.json.")
            validated = validate_brain(reply.data, deck=deck, strict_cards=True)
            break
        except ValueError as exc:
            last_error = exc
            if attempt == 1:
                raise

    assert validated is not None and reply is not None
    validated["deck_digest"] = deck_digest(deck)
    if dest is not None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(validated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return validated, dest, reply


def parse_brain_overrides(overrides: list[str] | None, seat_names: list[str]) -> dict[int, Path]:
    """Parse `--brain SEAT=PATH` arguments where SEAT is a 0-based index or deck name substring."""
    parsed: dict[int, Path] = {}
    if not overrides:
        return parsed
    for raw in overrides:
        if "=" not in raw:
            raise ValueError(f"--brain expects SEAT=PATH (e.g. '0=brain.json' or 'gandalf=brain.json'), got {raw!r}.")
        seat_tok, path_str = raw.split("=", 1)
        seat_tok = seat_tok.strip()
        path = Path(path_str.strip()).expanduser()
        if not seat_tok:
            raise ValueError(f"--brain missing seat identifier in {raw!r}.")
        if seat_tok.isdigit():
            idx = int(seat_tok)
            if not 0 <= idx < len(seat_names):
                raise ValueError(f"--brain seat index {idx} out of range (0..{len(seat_names) - 1}).")
            parsed[idx] = path
        else:
            matches = [i for i, n in enumerate(seat_names) if seat_tok.casefold() in n.casefold()]
            if not matches:
                raise ValueError(f"--brain seat token {seat_tok!r} matched no seat name in {seat_names}.")
            for idx in matches:
                parsed[idx] = path
    return parsed


def resolve_seat_brains(
    decks: list[Deck],
    projects: list[DeckProject | None],
    seat_names: list[str],
    *,
    auto_brains: bool = False,
    brain_overrides: list[str] | dict[int, str | Path | dict[str, Any]] | None = None,
    allowed_indices: set[int] | None = None,
) -> dict[int, dict[str, Any]]:
    """Load and validate per-seat `brain.json` dictionaries for `play_forge_batch`.

    When `allowed_indices` is provided (the indices of seats running in `"search"` mode), `--brains` auto-loads
    only onto those seats, and explicit `brain_overrides` targeting a non-search seat raise `ValueError`.
    """
    result: dict[int, dict[str, Any]] = {}
    if auto_brains:
        for idx, (deck, proj) in enumerate(zip(decks, projects, strict=True)):
            if allowed_indices is not None and idx not in allowed_indices:
                continue
            if proj is not None and (proj.path / "brain.json").is_file():
                result[idx] = load_brain(proj.path / "brain.json", deck=deck)

    if isinstance(brain_overrides, list):
        by_idx = parse_brain_overrides(brain_overrides, seat_names)
        for idx, path in by_idx.items():
            if allowed_indices is not None and idx not in allowed_indices:
                raise ValueError(
                    f"--brain attached to seat {idx} ({seat_names[idx]}), which is not a --pilot search seat."
                )
            result[idx] = load_brain(path, deck=decks[idx])
    elif isinstance(brain_overrides, dict):
        for idx, val in brain_overrides.items():
            if not 0 <= idx < len(decks):
                raise ValueError(f"Brain seat index {idx} out of range (0..{len(decks) - 1}).")
            if allowed_indices is not None and idx not in allowed_indices:
                raise ValueError(
                    f"Brain attached to seat {idx} ({seat_names[idx]}), which is not a --pilot search seat."
                )
            if isinstance(val, dict):
                result[idx] = validate_brain(val, deck=decks[idx])
            else:
                result[idx] = load_brain(val, deck=decks[idx])
    return result
