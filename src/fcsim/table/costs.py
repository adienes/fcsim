"""What a spell costs beside its mana, checked against the board.

The table is told an additional cost as data (`additional_cost` in what the lookup says of a card: the ways of paying
it, each something a board can be checked for) and reads no sentence. It can then say of a card in hand what counting
mana alone cannot: that its player has no creature to sacrifice for it. One pilot record said a seat "could still have
cast Diabolic Intent" on every turn it controlled no creature.

Nothing here refuses a cast. A cost the table cannot check is its player's to pay and the auditor's to read, as ever;
this only keeps the table from calling a card castable when it can see that it is not.
"""

from __future__ import annotations

from .mana import of_a_kind
from .model import Game, Obj

MET, UNMET, UNCHECKED = "met", "unmet", "unchecked"


def _way_met(game: Game, seat: int, card: Obj, way: dict) -> bool | None:
    """Whether the seat could pay an additional cost this way now; None where the table cannot tell."""
    if "sacrifice" in way:
        mine = [obj for obj in (game.objects[i] for i in game.battlefield) if obj.controller == seat and not obj.phased_out]
        return sum(1 for obj in mine if of_a_kind("Creature" if obj.face_down else obj.type_line, way.get("types"))) >= way["sacrifice"]
    if "discard" in way:
        others = [game.objects[i] for i in game.seats[seat].hand if i != card.id]
        return sum(1 for obj in others if of_a_kind(obj.type_line, way.get("types"))) >= way["discard"]
    if "life" in way:
        return game.seats[seat].life >= way["life"]
    return None


def additional(game: Game, seat: int, card: Obj, told: dict | None) -> tuple[str, str] | None:
    """How the additional cost of casting `card` stands for `seat`, with the cost in the card's words: MET (some way
    of paying it is there on the board), UNMET (every way can be checked, and none is there) or UNCHECKED (no way that
    can be checked is there, and one cannot be checked). None for a card with no additional cost."""
    cost = (told or {}).get("additional_cost")
    if not cost:
        return None
    met = [_way_met(game, seat, card, way) for way in cost["ways"]]
    return (MET if any(met) else UNCHECKED if None in met else UNMET), str(cost.get("text", ""))
