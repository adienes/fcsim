"""Compiled Deck Brain: offline synthesis, strict card validation, telemetry refinement, and loading.

"Build, Don't Play": compile a Commander deck's strategic plan ONCE with a frontier model (e.g. Opus 5.5)
into an inspectable, card-validated `brain.json`, and execute it inside `SearchPlayerController` at
0 runtime tokens/game and <0.1 ms/decision.
"""

from __future__ import annotations

import copy
import json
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
BASIC_LAND_NAMES = frozenset({"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"})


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
        "mulligan": {
            "type": "object",
            "properties": {
                "min_lands": {"type": "integer", "minimum": 0, "maximum": 7},
                "max_lands": {"type": "integer", "minimum": 1, "maximum": 7},
                "min_colors": {"type": "integer", "minimum": 0, "maximum": 5},
                "required_colors": {"type": "array", "items": {"type": "string", "enum": ["W", "U", "B", "R", "G"]}},
                "keep_score": {
                    "type": "number",
                    "description": "Minimum rubric score to keep a 7-card hand (3-4 lands=+1.0, ramp=+1.5, early_play=+1.0, engine=+1.0, other <=3mv=+0.5, avoid=-0.75; typical threshold 1.5-2.5).",
                },
                "keep_at_cards": {"type": "integer", "minimum": 4, "maximum": 7},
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
                    "source": {"type": "string", "description": "Exact tutor card name or '*' for any tutor."},
                    "when": {"type": "array", "items": _CONDITION_SCHEMA},
                    "gifts_pile": {
                        "type": "array",
                        "items": {"type": "string"},
                        "maxItems": 4,
                        "description": "Ordered 4-card pile for Gifts Ungiven / multi-card tutors.",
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
                    "zone": {"type": "string", "enum": ["battlefield", "hand", "graveyard", "any"]},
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
    nfkd = unicodedata.normalize("NFKD", name.strip())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).casefold()


def _front_face(name: str) -> str:
    return name.split(" // ", 1)[0].strip()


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
    """Validate and canonicalize a compiled `brain.json` dict.

    Every referenced card name is checked against `deck` when provided (and `strict_cards=True`).
    Raises `ValueError` with a detailed summary of all schema or card-membership errors.
    """
    if not isinstance(brain, dict):
        raise ValueError("DeckBrain must be a JSON object.")

    out = copy.deepcopy(brain)
    errors: list[str] = []
    card_map = _build_deck_card_map(deck) if strict_cards else None

    version = out.get("schema_version", BRAIN_SCHEMA_VERSION)
    if not isinstance(version, int) or isinstance(version, bool) or version != BRAIN_SCHEMA_VERSION:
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
                if not isinstance(val, int) or isinstance(val, bool):
                    errors.append(f"{loc}.value: integer required for {op_l}")
                else:
                    entry["value"] = val
            else:
                val = cond.get("value")
                if not isinstance(val, int) or isinstance(val, bool):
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
            min_l = m.get("min_lands", 2)
            max_l = m.get("max_lands", 5)
            if not isinstance(min_l, int) or not isinstance(max_l, int) or min_l < 0 or max_l < min_l or max_l > 7:
                errors.append(f"mulligan: invalid min_lands/max_lands ({min_l}, {max_l})")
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
                sw["card"] = check_card(sw.get("card"), f"{loc}.card")
                zone = str(sw.get("zone", "battlefield")).strip().lower()
                if zone not in VALID_ZONES:
                    errors.append(f"{loc}.zone: must be one of {sorted(VALID_ZONES)}, got {zone!r}")
                else:
                    sw["zone"] = zone
                base = sw.get("base", 0.0)
                if not isinstance(base, (int, float)) or isinstance(base, bool) or not (-1.0 <= float(base) <= 1.0):
                    errors.append(f"{loc}.base: must be a number in [-1.0, 1.0]")
                if "when" in sw:
                    sw["when"] = check_conditions(sw["when"], f"{loc}.when")

    # 4. Timing guards
    if "timing_guards" in out and out["timing_guards"] is not None:
        tg = out["timing_guards"]
        if not isinstance(tg, dict):
            errors.append("timing_guards: must be an object")
        else:
            for key in ("hold_for_opponent_turn", "hold_until_threat"):
                if key in tg and tg[key] is not None:
                    if not isinstance(tg[key], list):
                        errors.append(f"timing_guards.{key}: must be a list")
                        continue
                    for i, entry in enumerate(tg[key]):
                        loc = f"timing_guards.{key}[{i}]"
                        if isinstance(entry, str):
                            tg[key][i] = check_card(entry, loc)
                        elif isinstance(entry, dict):
                            entry["card"] = check_card(entry.get("card"), f"{loc}.card")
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
                            entry["card"] = check_card(entry.get("card"), f"{loc}.card")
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
                if "requires_in_play" in loop:
                    loop["requires_in_play"] = check_card_list(loop["requires_in_play"], f"{loc}.requires_in_play")
                if "requires_in_hand" in loop:
                    loop["requires_in_hand"] = check_card_list(loop["requires_in_hand"], f"{loc}.requires_in_hand")
                if "when" in loop:
                    loop["when"] = check_conditions(loop["when"], f"{loc}.when")
                steps = loop.get("steps")
                if not isinstance(steps, list) or not steps:
                    errors.append(f"{loc}.steps: must be a non-empty list")
                else:
                    for j, st in enumerate(steps):
                        sloc = f"{loc}.steps[{j}]"
                        if not isinstance(st, dict):
                            errors.append(f"{sloc}: must be an object")
                            continue
                        st["card"] = check_card(st.get("card"), f"{sloc}.card")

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
    """Summarize recent Forge game results, card performance, and brain stats for `--refine`."""
    summary = aggregate_forge([games_dir])
    games = [g for g in load_games([games_dir]) if not g.get("stopped")]
    if not games:
        return f"No completed games found in {games_dir}."

    target = None
    if deck_name:
        for name in summary["decks"]:
            if deck_name.casefold() in name.casefold():
                target = name
                break
    if target is None and summary["decks"]:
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
        # Aggregate DeckBrain telemetry across games for this seat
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
        base_wr = d["win_rate"]
        rows = []
        for cname, c in deck_cards.items():
            if c["seen"] < 2:
                continue
            wr_seen = c["won_when_seen"] / c["seen"]
            play_pct = c["played"] / c["seen"]
            rows.append((wr_seen - base_wr, c["seen"], cname, play_pct, wr_seen, c["stuck_at_end"]))
        if rows:
            rows.sort()
            lines.append("Lowest win-delta / most stuck cards (consider adjusting synergy_weights, tutors, or timing_guards):")
            for delta, seen, cname, play_pct, wr_seen, stuck in rows[:10]:
                lines.append(
                    f"  - {cname}: seen={seen}, play%={play_pct * 100:.0f}%, win%|seen={wr_seen * 100:.1f}% "
                    f"({delta * 100:+.1f}%), stuck_at_end={stuck}"
                )
            lines.append("Highest win-delta cards:")
            for delta, seen, cname, play_pct, wr_seen, stuck in reversed(rows[-8:]):
                lines.append(
                    f"  - {cname}: seen={seen}, play%={play_pct * 100:.0f}%, win%|seen={wr_seen * 100:.1f}% "
                    f"({delta * 100:+.1f}%), stuck_at_end={stuck}"
                )
    return "\n".join(lines)


_COMPILER_SYSTEM = """\
You are a cEDH / high-power Commander strategy compiler.
Your job is to compile a Commander deck's strategic gameplan ONCE into a clean, compact, strictly validated
`brain.json` specification executed inside an MTG Forge search engine at zero runtime token cost.

Rules you MUST obey:
1. EVERY card name you emit in any field MUST appear verbatim in the decklist provided below. Never invent,
   abbreviate, or reference a card not in the deck.
2. Focus on high-leverage rules that close the realism gap between a horizon-0 rollout bot and an expert pilot:
   - `mulligan`: realistic land bounds (typically 2-5), required colors, `keep_score` (on the rubric scale where
     3-4 lands=+1.0, each ramp card=+1.5, each early_play=+1.0, each engine=+1.0, other <=3mv=+0.5, each
     avoid_in_opener=-0.75; typical threshold is 1.5 to 2.5), fast mana/ramp (`ramp_cards`), cheap early plays
     (`early_plays`), core engines (`engine_cards`), clunky finishers to avoid in openers (`avoid_in_opener`),
     and ordered `bottom_priority` / `keep_priority`.
   - `tutors`: ordered conditional rules from most specific (combo completion / Gifts Ungiven 4-card piles!) to
     general fallback (ramp if mana-screwed, engine if commander out, board answer if behind). Remember Forge
     resolves `Gifts Ungiven` by picking 4 cards with distinct names — put the exact 4-card deterministic combo
     pile in `gifts_pile`!
   - `synergy_weights`: modest additive utility bonuses (`base` in 0.05..0.25) and `target_bonus` (50..300) for
     key combo pieces, doublers, enablers, and graveyard payoffs (e.g. `zone: "graveyard"` for cards we want to
     exile/recast from graveyard so `targetValue()` picks them first!). Keep weights calibrated so they guide
     rollouts without overriding lethal or huge board swings.
   - `timing_guards`:
     - `hold_for_opponent_turn`: instant-speed wipes/bounces (`Cyclonic Rift`), counterspells (`Swan Song`,
       `Delay`), redirect/copy tricks (`Narset's Reversal` with `allow_on_own_stack: true`), and combat/protection
       instants (`Akroma's Will` with `allow_in_combat: true`, `allow_if_lethal: true`, `allow_if_stack_threat: true`)
       that a horizon-0 rollout bot would otherwise jam in empty-stack own Main 1.
     - `sweeper_restraint`: wraths we should not cast when opponents have too few creatures or we are ahead on board
       (use `nonlegendary_only: true` for cards like `Urza's Ruinous Blast`).
   - `priority_whitelist`: high-impact combo/engine/tutor spells that Forge's heuristic AI undervalues or tags
     `AI:RemoveDeck` (e.g. `Gifts Ungiven`, `Mizzix's Mastery`, `Surge to Victory`, `Savage Beating`).
   - `combo_loops`: ONLY include true deterministic repeatable activated-ability loops actually present in the
     deck (e.g. Basalt Monolith + cost reducer). Leave `combo_loops: []` if the deck has no repeatable activated
     infinite loop!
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
            "### Recent Game Telemetry (diagnose weaknesses and refine rules accordingly)",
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
    existing_brain: dict[str, Any] | None = None,
    online: bool = True,
    max_cost_usd: float | None = 2.0,
) -> tuple[dict[str, Any], Path | None, Reply]:
    """Compile (or refine) a deck's `brain.json` via a single structured LLM call and validate every card."""
    list_path, project = deck_argument(deck_path)
    deck = resolve(read_decklist(list_path), database, online=online)
    if deck.unknown or not deck.commanders:
        raise ValueError(f"{list_path} has unrecognized cards or no commander; run `fcsim deck check` first.")

    primer = project.primer() if project is not None else ""
    dest: Path | None = Path(out_path) if out_path is not None else (project.path / "brain.json" if project is not None else None)

    prior = existing_brain
    if prior is None and refine_from is not None and dest is not None and dest.is_file():
        prior = json.loads(dest.read_text(encoding="utf-8"))

    deck_short = deck.commanders[0].name.split(",")[0].split(" the ")[0]
    telemetry = summarize_telemetry(refine_from, deck_name=deck_short) if refine_from is not None else ""

    prompt = build_compile_prompt(deck, primer=primer, telemetry=telemetry, existing_brain=prior)
    active_runner = runner or ClaudeCodeRunner(
        model=model,
        effort=effort,
        budget=Budget(max_calls=3, max_cost_usd=max_cost_usd),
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
        if not isinstance(reply.data, dict):
            raise ValueError("Model did not return a JSON object for brain.json.")
        try:
            validated = validate_brain(reply.data, deck=deck, strict_cards=True)
            break
        except ValueError as exc:
            last_error = exc
            if attempt == 1:
                raise

    assert validated is not None and reply is not None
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
) -> dict[int, dict[str, Any]]:
    """Load and validate per-seat `brain.json` dictionaries for `play_forge_batch`."""
    result: dict[int, dict[str, Any]] = {}
    if auto_brains:
        for idx, (deck, proj) in enumerate(zip(decks, projects, strict=True)):
            if proj is not None and (proj.path / "brain.json").is_file():
                result[idx] = load_brain(proj.path / "brain.json", deck=deck)

    if isinstance(brain_overrides, list):
        by_idx = parse_brain_overrides(brain_overrides, seat_names)
        for idx, path in by_idx.items():
            result[idx] = load_brain(path, deck=decks[idx])
    elif isinstance(brain_overrides, dict):
        for idx, val in brain_overrides.items():
            if not 0 <= idx < len(decks):
                raise ValueError(f"Brain seat index {idx} out of range (0..{len(decks) - 1}).")
            if isinstance(val, dict):
                result[idx] = validate_brain(val, deck=decks[idx])
            else:
                result[idx] = load_brain(val, deck=decks[idx])
    return result
