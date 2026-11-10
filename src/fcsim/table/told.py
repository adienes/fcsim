"""What the table was told of an object: the one place that answers it, for a card, a token and a face-down permanent.

A card is what the lookup says of its name (`Card.table_facts`). A token has no card: it is what its definition
says, read by the reader the card data is made with; a predefined token (rule 111.10) is what the rules define it
to be when its definition gives no text; a token that is a copy is the card it copies. A face-down permanent is a
2/2 creature with no name, text or types (rule 708.2), whatever card it is.
"""

from __future__ import annotations

import functools
from collections.abc import Callable

from ..cards.model import activated_abilities, combat_facts, mana_abilities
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
_CARD_TYPES = ("Artifact", "Battle", "Creature", "Enchantment", "Land", "Planeswalker")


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
    card = _at_its_level((lookup(obj.name) if lookup else None) or {}, obj)
    if obj.token is None:
        return card
    token, text = obj.token, text_of(obj)
    mine = {"type_line": obj.type_line, "types": [word for word in obj.type_line.split("—")[0].split() if word in _CARD_TYPES],
            "keywords": [str(k) for k in token.get("keywords", [])], "text": text, "mana": list(_mana(text, obj.type_line, obj.name)),
            "abilities": list(_abilities(text, obj.type_line, obj.name)), "combat": _combat(text, obj.name),
            **{key: token[key] for key in ("power", "toughness") if token.get(key) is not None}}
    if not token.get("copy"):
        return {"power": None, "toughness": None, **mine}
    # A copy is the card it copies, and whatever its definition adds or changes.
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
                "combat": {**more, **{key: combat[key] or more[key] for key in ("cant_block", "unblockable", "as_counters") if key in combat},
                           "toxic": combat.get("toxic", 0) + more["toxic"], "says": [*combat.get("says", []), *more["says"]], "others": [*combat.get("others", []), *more["others"]],
                           "host": combat.get("host") or more["host"]},
                **{key: level[key] for key in ("power", "toughness") if key in level}}
    return card


def keywords(known: dict, among) -> set[str]:
    """Which of these keywords, given in lower case, the object has: those the lookup lists for a card, and for a token
    those its definition lists or its text names."""
    listed, text = {str(keyword).casefold() for keyword in known.get("keywords", [])}, str(known.get("text", "")).casefold()
    return {keyword for keyword in among if keyword in listed or (text and keyword in text)}
