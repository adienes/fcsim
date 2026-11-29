"""What the table was told of an object: the one place that answers it, for a card, a token and a face-down permanent.

A card is what the lookup says of its name (`Card.table_facts`). A token has no card: it is what its definition
says, read by the reader the card data is made with; a predefined token (rule 111.10) is what the rules define it
to be when its definition gives no text; a token that is a copy is the card it copies. A face-down permanent is a
2/2 creature with no name, text or types (rule 708.2), whatever card it is.
"""

from __future__ import annotations

import functools
import re
from dataclasses import replace
from collections.abc import Callable

from ..cards.model import activated_abilities, always_enters_tapped, combat_facts, mana_abilities
from .model import Obj

Lookup = Callable[[str], dict | None]

# Rule 111.10, for the predefined tokens whose definition bears on something the table does by itself (their mana and
# their keywords): the text the rules give each, by the subtype that names it. An effect may add to it; a definition that
# has text of its own is read as written.
PREDEFINED = {
    "Treasure": "{T}, Sacrifice this token: Add one mana of any color.",                             # 111.10a
    "Gold": "Sacrifice this token: Add one mana of any color.",                                      # 111.10c
    "Powerstone": "{T}: Add {C}. This mana can't be spent to cast a nonartifact spell.",             # 111.10h
    "Vibranium": "Indestructible\n{T}: Add {C}. This mana can't be spent to cast a nonartifact spell.",   # 111.10w
}
_FACE_DOWN = {"types": ["Creature"], "type_line": "Creature", "power": "2", "toughness": "2", "keywords": [], "mana": [], "abilities": [], "combat": None, "text": ""}
CARD_TYPES = ("Artifact", "Battle", "Creature", "Enchantment", "Land", "Planeswalker")


@functools.lru_cache(maxsize=512)
def _mana(text: str, type_line: str, name: str) -> tuple[dict, ...]:
    """A token's mana abilities, read once for each text: a board of forty Treasures is asked about on every briefing."""
    return tuple(mana_abilities(text, type_line, name=name))


@functools.lru_cache(maxsize=512)
def _abilities(text: str, type_line: str, name: str) -> tuple[dict, ...]:
    """A token's activated abilities that add no mana, as the card data reads a card's."""
    mana = {way["text"] for way in _mana(text, type_line, name)}
    return tuple(ability for ability in activated_abilities(text, name) if ability["text"] not in mana)


@functools.lru_cache(maxsize=512)
def _combat(text: str, name: str) -> dict:
    return combat_facts(text, name)


def text_of(obj: Obj) -> str:
    """A token's rules text: what its definition says, or what rule 111.10 says of a predefined token defined without any."""
    token = obj.token or {}
    said = str(token.get("text") or "")
    named = {str(token.get("name", "")).casefold(), *(word.casefold() for word in obj.type_line.replace("—", " ").split())}
    return said or next((text for subtype, text in PREDEFINED.items() if subtype.casefold() in named), "")


def known(obj: Obj, lookup: Lookup | None) -> dict:
    """What the table knows of this object, in the shape the lookup gives a card (`Card.table_facts`): its types, type
    line, power, toughness, keywords, mana abilities, other activated abilities and what it says of combat, as far as
    they are known. A token's also has `text`, its rules text, since nothing else says what a token's keywords are.
    Empty for a card the table was told nothing about."""
    if obj.face_down:
        return _FACE_DOWN
    if obj.copying is not None:  # a permanent that entered as a copy is what it copies, as a token copy is
        return known(replace(obj, name=obj.copying["name"], token=obj.copying.get("token"), copying=None), lookup)
    card = _at_its_level((lookup(obj.name) if lookup else None) or {}, obj)
    if (back := card.get("land_back")) and obj.type_line == back["type_line"] and obj.zone == "battlefield":
        card = back
    if obj.token is None:
        return card
    token, text = obj.token, text_of(obj)
    mine = {"type_line": obj.type_line, "types": [word for word in obj.type_line.split("—")[0].split() if word in CARD_TYPES],
            **({"enters_tapped": True} if always_enters_tapped(text, obj.name) else {}),
            "keywords": [str(k) for k in token.get("keywords", [])], "text": text, "mana": list(_mana(text, obj.type_line, obj.name)),
            "abilities": list(_abilities(text, obj.type_line, obj.name)), "combat": _combat(text, obj.name),
            **{key: token[key] for key in ("power", "toughness") if token.get(key) is not None}}
    if not token.get("copy"):
        return {"power": None, "toughness": None, **mine}
    # A copy is the card it copies, and whatever its definition adds or changes.
    if "enters_tapped" in token:
        card = {**card, "enters_tapped": token["enters_tapped"]}
    return {**card, **{key: value for key, value in mine.items() if value and key not in ("mana", "abilities", "combat")}, "keywords": [*card.get("keywords", []), *mine["keywords"]],
            **({"mana": [*card.get("mana", []), *mine["mana"]]} if "mana" in card or mine["mana"] else {}), "abilities": [*card.get("abilities", []), *mine["abilities"]]}


def _at_its_level(card: dict, obj: Obj) -> dict:
    """A card with levels (`Card.table_facts`: a leveler, a Class, a station card) as it is at the level of this
    permanent: what it always has, and with it the keywords, mana abilities, other abilities and combat facts of each
    level it has reached, and a leveler's power and toughness there. A leveler's and a station card's level is the
    counters on it; a Class's is the level its own level abilities have given it as they resolved (`Obj.level`, rule
    716.2), and 1 for a Class that has gained none."""
    def at(level: dict) -> int:
        return obj.counters.get(level["counter"], 0) if level["counter"] is not None else obj.level or 1
    reached = [level for level in card.get("levels") or () if obj.zone == "battlefield" and level["min"] <= at(level) and (level["max"] is None or at(level) <= level["max"])]
    for level in reached:
        combat, more = card.get("combat") or {}, level["combat"]
        card = {**card, "keywords": [*card.get("keywords", []), *level["keywords"]], "mana": [*(card.get("mana") or []), *level["mana"]],
                "abilities": [*(card.get("abilities") or []), *level.get("abilities", [])],
                "combat": {**more, **{key: combat[key] or more[key] for key in ("cant_block", "unblockable", "as_counters", "modifies_own_toughness") if key in combat},
                           "toxic": combat.get("toxic", 0) + more["toxic"], "says": [*combat.get("says", []), *more["says"]], "others": [*combat.get("others", []), *more["others"]],
                           "host": combat.get("host") or more["host"]},
                **{key: level[key] for key in ("power", "toughness") if key in level}}
    return card


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9+/-]{3,}", text.casefold()))


def unreached(obj: Obj, lookup: Lookup | None, text: str) -> dict | None:
    """Where `text` is an ability this permanent's card has only at a level (rules 711.2, 716.2a, 721.2a) and the
    permanent is not at that level: {"line": the ability as printed, "wanted": "8 or more charge counters", "has": "2",
    "rule", "sure"}. The text is the level's ability if it holds the printed line, or four fifths of its words: a hook
    is written in the auditor's words and a player's trigger in the player's. `sure` is False for a Class the table
    has seen gain no level: it is level 1 by rule 716.2d, unless it was given levels by hand before the table could
    know. None where the text is no level's ability, a level that has it is reached, or the object is no card in play.

    In four recorded games (0021, 0033, 0061, 0071) Hearthhull's "Whenever you sacrifice a land, each opponent loses 2
    life", part of its 8+ level, was put on the stack 29 times below 8 charge counters, each time with a script the
    table then resolved, and in five the table itself offered it there, 8 times."""
    if obj.zone != "battlefield" or obj.token is not None or obj.face_down or lookup is None:
        return None
    said, squeezed = _words(text.split(" (because ")[0]), re.sub(r"[\s.]+", "", text).casefold()
    found = None
    for level in (lookup(obj.name) or {}).get("levels") or ():
        line = next((line for line in level.get("lines", []) if len(_words(line)) >= 4 and (re.sub(r"[\s.]+", "", line).casefold() in squeezed
                                                                                            or 5 * len(_words(line) & said) >= 4 * len(_words(line)))), None)
        if line is None:
            continue
        at = obj.counters.get(level["counter"], 0) if level["counter"] is not None else obj.level or 1
        if level["min"] <= at and (level["max"] is None or at <= level["max"]):
            return None
        span = f"{level['min']} or more" if level["max"] is None else f"{level['min']} to {level['max']}"
        found = found or ({"line": line, "wanted": f"with {span} {level['counter']} counters on it", "has": f"has {at}", "rule": "721.2a" if level["counter"] == "charge" else "711.2",
                           "sure": True} if level["counter"] is not None else
                          {"line": line, "wanted": f"at level {level['min']} or greater", "has": f"is level {at}" if obj.level else "has gained no level that the table has seen",
                           "rule": "716.2a", "sure": obj.level is not None})
    return found


def unreached_said(obj: Obj, gap: dict) -> str:
    """`unreached`, as a sentence for whoever put the trigger on the stack and for the auditor."""
    return (f"{obj.name} has \"{gap['line']}\" only {gap['wanted']} (rule {gap['rule']}), and it {gap['has']}: the ability did not trigger unless something else "
            f"gives it to {obj.name}. Take it off the stack if it should not be there.")


def keywords(known: dict, among) -> set[str]:
    """Which of these keywords, given in lower case, the object has: those the lookup lists for a card, and for a token
    those its definition lists or its text names."""
    listed, text = {str(keyword).casefold() for keyword in known.get("keywords", [])}, str(known.get("text", "")).casefold()
    return {keyword for keyword in among if keyword in listed or (text and keyword in text)}
