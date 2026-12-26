"""The state-based actions the table applies by itself (rule 704), each only where it is sure.

A player who has lost leaves; a creature with lethal damage or no toughness left dies; a commander in a graveyard
or in exile goes to the command zone. Each is something the rules do with nobody choosing, which the table can see
from what it holds. Where an effect it cannot apply speaks of one (the ledger: `ledger.bearing`), or it lacks a
creature's numbers, the table does nothing, and the players carry the rule out as they always did.
"""

from __future__ import annotations

from . import ledger, mechanics, mutations, rules, told, triggers
from .model import Game, Obj, Seat
from .told import Lookup

_HOME = {"kind": "state_based", "rule": "903.9a"}  # what a commander's way to the command zone is the doing of
# The rules the table names as what something was the doing of (`triggers.doing`: "state_based" and "replacement"), each
# in a few words for whoever tells a game from its journal.
RULES = {"704.5a": "a player at 0 life or less", "704.5b": "a draw from an empty library", "704.5c": "ten or more poison counters",
         "704.5f": "toughness 0 or less", "704.5g": "lethal damage", "704.5i": "a planeswalker with no loyalty", "903.10a": "21 or more combat damage from one commander",
         "903.9a": "a commander's way from a graveyard or from exile to the command zone", "903.9b": "a commander put into the command zone in place of a hand or a library"}


def losing(seat: Seat) -> list[tuple[str, str]]:
    """Every condition by which the rules have a player lose that this one meets, each in words and by its rule: no life (704.5a),
    ten poison counters (704.5c), a draw from an empty library (704.5b), 21 combat damage from one commander (903.10a)."""
    poison = seat.counters.get("poison", 0)
    return [*([(f"{seat.life} life, rule 704.5a", "704.5a")] if seat.life <= 0 else []),
            *([(f"{poison} poison counters, rule 704.5c", "704.5c")] if poison >= 10 else []),
            *([("drew from an empty library, rule 704.5b", "704.5b")] if seat.drew_from_empty else []),
            *((f"21 or more commander damage from {source}", "903.10a") for source, n in seat.commander_damage.items() if n >= 21)]


def lost(game: Game) -> list[tuple[int, str]]:
    """The living players the rules say have lost, each with the reason, the first of `losing`. A player whose loss the
    ledger holds (a hook of kind hold with step "loss": Platinum Angel) has not lost, and nobody has while an effect the
    table cannot apply speaks of losing the game."""
    return [(seat, reason) for seat, reason, _ in _lost(game)]


def _lost(game: Game) -> list[tuple[int, str, str]]:
    """`lost`, each with the rule that says so."""
    if ledger.bearing(game, "loss"):
        return []
    return [(seat.index, *conditions[0]) for seat in game.seats
            if seat.status == "alive" and ledger.hold(game, "loss", seat.index) is None and (conditions := losing(seat))]


def has_lost(game: Game, seat: int) -> bool:
    return any(loser == seat for loser, _ in lost(game))


def remove_losers(game: Game) -> None:
    """Rules 704.5a-c and 903.10a: a player with no life, ten poison counters, 21 damage from one commander or a draw
    from an empty library has lost, and leaves before anyone gets priority.

    Nothing brings a player back, so in a game with an auditor a loss waits for the audit: the table applies it when
    a checkpoint is released, never between two, and the driver calls one (`Table.checkpoint`) when it sees a loss
    pending (`Table.pending_losses`). Until then the player who has lost is given no priority. The driver used to
    remove players itself, by a patch; and the table, knowing nothing of it, would hand a player at 0 life the pen."""
    for seat, reason, rule in _lost(game):
        name = game.seats[seat].name
        with triggers.doing(game, {"kind": "state_based", "rule": rule}):
            mutations.eliminate(game, seat, reason=reason)
        game.announcements.append(f"The table applies a state-based action: {name} loses ({reason}). {name} is out of the game.")


def doomed(game: Game, lookup: Lookup | None) -> list[tuple[Obj, str, str]]:
    """Creatures the state-based actions remove, each with why and by which rule, where the table is sure: toughness 0 or less (rule
    704.5f), or lethal damage marked and no indestructibility (704.5g). It is sure only of a creature
    whose numbers it knows and which carries no note, and only while nothing on the ledger speaks of
    prevention, regeneration or indestructibility; every other case stays with the players."""
    if ledger.bearing(game, "death", present=rules.modifiers_apply(game)):
        return []
    found = []
    for obj in (game.objects[i] for i in game.battlefield):
        if "creature" not in obj.type_line.lower() or obj.annotations or obj.phased_out or obj.face_down:
            continue
        known = mechanics.stats(game, obj, lookup)
        if known is None or known["toughness"] > max(0, obj.damage):
            continue
        if rules.static_toughness(game) and not obj.computed and (told.known(obj, lookup).get("combat") or {}).get("modifies_own_toughness"):
            continue
        if known["toughness"] <= 0:
            found.append((obj, "has toughness 0 or less and is put into its owner's graveyard (rule 704.5f)", "704.5f"))
        elif obj.damage and obj.damage >= known["toughness"] and "indestructible" not in known["keywords"]:
            found.append((obj, "has lethal damage marked on it and is destroyed (rule 704.5g)", "704.5g"))
    return found


def bury(game: Game) -> None:
    """Before anyone receives priority (rule 704.3): the deaths the table is sure of. What dies here is seen by
    the triggers collected straight after, as it should be."""
    lookup = getattr(game, "_lookup", None)
    if lookup is None:
        return
    for obj, why, rule in doomed(game, lookup):
        name = obj.name if obj.public else "A creature"
        with triggers.doing(game, {"kind": "state_based", "rule": rule}):
            gone = mutations.move(game, obj, "graveyard")
        game.announcements.append(f"{name} {why}.")
        if gone is not None and gone.is_commander:
            with triggers.doing(game, _HOME):
                mutations.move(game, gone, "command")
            game.announcements.append(f"{gone.name} is a commander, and goes from the graveyard to the command zone (rule 903.9a).")


def commanders_home(game: Game) -> None:
    """Rule 903.9a, as a state-based action: a commander in a graveyard or in exile goes to the command zone, unless
    its owner said, when it was put there, that it stays. The table sent a commander home only from the deaths it
    applied itself; one sacrificed to Fleshbag Marauder stayed in its owner's graveyard, and the pilot, sure it could
    not be recast, never cast its commander again in five rounds with six to nine mana."""
    for obj in [o for o in game.objects.values() if o.is_commander and o.zone in ("graveyard", "exile") and not o.stays and not o.face_down]:
        came_from = obj.zone
        with triggers.doing(game, _HOME):
            mutations.move(game, obj, "command")
        game.announcements.append(f"{obj.name} is a commander, and goes from {game.seats[obj.owner].name}'s {came_from} to the command zone "
                                  "(rule 903.9a).")
