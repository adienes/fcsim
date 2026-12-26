"""The primitive vocabulary agents use to change the table, and the zone rules behind it.

Every function takes ids the caller has already been shown to be allowed to name. Whether an
effect really says to do this is for the agents, the auditor and the judge; what is enforced
here is that cards are conserved and hidden information only flows where a call says it does.
"""

from __future__ import annotations

from . import ledger, rules, told, triggers
from .model import HIDDEN_ZONES, PUBLIC_ZONES, SEAT_ZONES, STEPS, Dice, Game, Obj, TableError

ZONES = (*SEAT_ZONES, "battlefield", "stack")
_COMBAT_PHASE = ["begin_combat", "declare_attackers", "declare_blockers", "combat_damage", "end_combat"]


def _zone_list(game: Game, obj: Obj) -> list[int]:
    return game.battlefield if obj.zone == "battlefield" else \
        [] if obj.zone == "stack" else getattr(game.seats[obj.owner], obj.zone)


def get(game: Game, obj_id: int) -> Obj:
    try:
        return game.objects[obj_id]
    except KeyError:
        raise TableError("gone", "That object is no longer there; it changed zones. Look at the table again.") from None


def controlled(game: Game, seat: int, obj_id: int, what: str) -> Obj:
    """A permanent the seat controls, to `what` with (attack, block, pay); anything else is refused."""
    obj = get(game, obj_id)
    if obj.zone != "battlefield" or obj.controller != seat:
        raise TableError("not_yours", f"You can only {what} with a permanent you control.")
    return obj


def successor(game: Game, obj_id: int | None) -> Obj | None:
    """The object a dead id's card is now, if the table still remembers where it went."""
    seen = set()
    while obj_id in game.renamed and obj_id not in seen:
        seen.add(obj_id)
        obj_id = game.renamed[obj_id]
    return game.objects.get(obj_id) if seen else None


def renew(game: Game, obj: Obj) -> Obj:
    """Give the object a new identity, in place in its zone. Old handles and references die."""
    old = obj.id
    del game.objects[old]
    obj.id = game.new_id()
    game.renamed[old] = obj.id
    if len(game.renamed) > 600:  # only recent moves are worth a hint
        for stale in list(game.renamed)[:200]:
            del game.renamed[stale]
    game.objects[obj.id] = obj
    zone = _zone_list(game, obj)
    if old in zone:
        zone[zone.index(old)] = obj.id
    for item in game.stack:
        if item.obj == old:
            item.obj = obj.id
    return obj


def _enters_tapped(game: Game, obj: Obj, enters: dict) -> bool:
    if "tapped" in enters:
        return bool(enters["tapped"])
    if rules.tapped_entry(game) and told.known(obj, getattr(game, "_lookup", None)).get("enters_tapped"):
        game.announcements.append(f"{obj.name} enters tapped.")
        return True
    return False


def move(game: Game, obj: Obj, to: str, *, position: str | int = "top", controller: int | None = None,
         enters: dict | None = None, face_down: bool = False, known_by: list[int] | None = None, as_land: bool = False, adventuring: bool = False,
         spell_half: dict | None = None) -> Obj | None:
    """Move an object to a zone. Cards go to their owner's zones, and a token that leaves the
    battlefield ceases to exist. Returns the new object, or None for a token that vanished."""
    if to not in ZONES:
        raise TableError("bad_zone", f"Unknown zone {to!r}. Zones are: {', '.join(ZONES)}.")
    if obj.zone == "stack" and to != "stack" and rules.split_spells(game):
        item = next((i for i in game.stack if i.obj == obj.id), None)
        if item is None and game.resolution and game.resolution["item"].obj == obj.id:
            item = game.resolution["item"]
        if item and item.bound.get("aftermath"):
            to = "exile"
    source = _zone_list(game, obj)
    if obj.id in source:
        source.remove(obj.id)
    knew = set(range(len(game.seats))) if obj.public else set(obj.known_by)
    came_from, was_controller, old_id = obj.zone, obj.controller, obj.id
    attachments = [other.id for other in game.objects.values() if other.attached_to == obj.id]  # "whenever equipped creature dies"
    for other in game.objects.values():
        if other.attached_to == obj.id:
            other.attached_to = None
    game.stack[:] = [item for item in game.stack if item.obj != obj.id or to == "stack"]
    if obj.token is not None and to != "battlefield" and came_from == "battlefield":
        triggers.saw(game, "moved", name=obj.name, controller=was_controller, obj=obj, id=None, old_id=old_id, to=to, attachments=attachments, **{"from": came_from})
        del game.objects[obj.id]
        return None

    obj.zone = to
    if obj.copying is not None:  # a copy effect ends as its permanent leaves: Spark Double is a 0/0 Illusion again
        obj.type_line = ((getattr(game, "_lookup", None) or (lambda name: None))(obj.name) or {}).get("type_line", obj.type_line)
        obj.copying = None
    if obj.token is None and (lookup := getattr(game, "_lookup", None)) and (rules.modal_lands(game) or rules.adventures(game)):
        card = lookup(obj.name) or {}
        if card.get("halves") and rules.split_spells(game):
            obj.type_line = (spell_half or card)["type_line"]
        elif land := card.get("land_back"):
            obj.type_line = land["type_line"] if as_land else card["type_line"]
        elif adventure := card.get("adventure"):
            obj.type_line = adventure["type_line"] if adventuring else card["type_line"]
    obj.tapped = obj.transformed = obj.phased_out = False
    obj.counters, obj.annotations, obj.damage, obj.attached_to, obj.computed = {}, [], 0, None, None
    obj.stays, obj.level = False, None
    obj.controller = obj.owner if to != "battlefield" and to != "stack" else \
        (controller if controller is not None else obj.controller)
    obj.entered_turn = game.turn.number if to == "battlefield" else None
    obj.face_down = face_down and to in ("battlefield", "exile", "stack")
    if to in PUBLIC_ZONES:
        obj.public = not obj.face_down
        obj.known_by = set(known_by if known_by is not None else [obj.controller]) if obj.face_down else set()
    elif to == "hand":
        # Everyone who saw the card go there still knows it is there, as with a library: a bounced commander is no
        # secret. To put one back during a correction, a player had to look through its owner's whole hand to find it.
        remembered = rules.hand_remembers(game)  # before that, a hand forgot: a journal of then replays as it was played
        obj.public, obj.known_by = remembered and obj.public and came_from in PUBLIC_ZONES, (knew if remembered else set()) | {obj.owner}
    else:  # library: whoever knew the card still knows where it is, until a shuffle
        placed = position in ("top", "bottom") or isinstance(position, int)
        obj.public, obj.known_by = False, (set(known_by) if known_by is not None else knew) if placed else set()
    if to == "battlefield":
        enters = enters or {}
        obj.tapped = _enters_tapped(game, obj, enters)
        obj.counters = {kind: int(n) for kind, n in (enters.get("counters") or {}).items()}
        obj.attached_to = enters.get("attached_to")
        if enters.get("copy_of") is not None and rules.copies_enter_as_copies(game):
            # Glasspool Mimic entered as a copy of Harmonic Prodigy, its player said so, and the table buried it as a 0/0.
            copied = get(game, enters["copy_of"])
            obj.copying = copied.copying or {"name": copied.name, "type_line": copied.type_line, **({"token": copied.token} if copied.token else {})}
            obj.type_line = obj.copying["type_line"]
            obj.annotations.append({"text": f"A copy of {obj.copying['name']} (rule 707.2).", "expires": None})
        game.battlefield.append(obj.id)
    elif to != "stack":
        target = getattr(game.seats[obj.owner], to)
        if to in ("library", "graveyard"):
            # Any other position means "about to be shuffled": where it sits for now is irrelevant.
            index = 0 if position == "top" else int(position) if isinstance(position, int) else len(target)
            target.insert(max(0, min(index, len(target))), obj.id)
        else:
            target.append(obj.id)
    renew(game, obj)
    if to == "battlefield" and "loyalty" not in obj.counters and rules.loyalty_at_entry(game):
        _printed_loyalty(game, obj)
    triggers.saw(game, "moved", name=obj.name, controller=obj.controller, obj=obj, old_id=old_id, to=to, was_controller=was_controller, attachments=attachments,
                 **({"draw": False} if rules.trigger_payments(game) and came_from == "library" and to == "hand" else {}), **{"from": came_from})
    return obj


def _printed_loyalty(game: Game, obj: Obj) -> None:
    """Rule 306.5b: a planeswalker enters with as many loyalty counters as its printed loyalty, which the card data
    gives as a number. Whoever moves it there may say otherwise (`enters`: {"counters": {"loyalty": n}}), and where an
    effect the table cannot apply speaks of counters, the counters are its controller's to put on. Four of the nine
    planeswalkers in 25 recorded games had no loyalty counter until their first ability had been activated."""
    printed = str(told.known(obj, getattr(game, "_lookup", None)).get("loyalty") or "")
    if not printed.isdigit() or obj.face_down:
        return
    changed = ledger.adjusted(game, ledger.would(game, "counters", seat=obj.controller, obj=obj, amount=int(printed), kind="loyalty", delta=int(printed)))
    if changed.unsure:
        game.announcements.append(f"{obj.name} enters with {printed} loyalty counters by its printed loyalty (rule 306.5b), which the table has not put on it "
                                  f"({changed.unsure}): its controller does.")
        return
    if changed.amount > 0:
        obj.counters["loyalty"] = changed.amount
    game.announcements.append(f"{obj.name} enters with {changed.amount} loyalty counter(s) (rule 306.5b" + (f": {changed.why}" if changed.why else "") + ").")


def cease(game: Game, obj: Obj) -> None:
    """An object that is no card stops existing where it is: a token or a copy that would go anywhere else."""
    zone = _zone_list(game, obj)
    if obj.id in zone:
        zone.remove(obj.id)
    game.stack[:] = [item for item in game.stack if item.obj != obj.id]
    del game.objects[obj.id]


def shuffle(game: Game, seat: int, dice: Dice, *, only_unknown: bool = False) -> None:
    """Shuffle a library. With `only_unknown`, cards whose position someone knows stay where
    they are and the rest are shuffled among the other positions (used after a rewind)."""
    library = game.seats[seat].library
    movable = [i for i, obj_id in enumerate(library)
               if not only_unknown or not (game.objects[obj_id].known_by or game.objects[obj_id].public)]
    order = dice.order(len(movable))
    cards = [library[movable[i]] for i in order]
    for slot, obj_id in zip(movable, cards, strict=True):
        library[slot] = obj_id
    for slot in movable:
        obj = game.objects[library[slot]]
        obj.public, obj.known_by = False, set()
        renew(game, obj)


def draw(game: Game, seat: int, count: int = 1) -> list[Obj]:
    drawn = []
    for _ in range(count):
        library = game.seats[seat].library
        if not library:
            game.seats[seat].drew_from_empty = True
            break
        drawn.append(move(game, game.objects[library[0]], "hand"))
        if rules.trigger_payments(game):
            game.facts[-1]["draw"] = True
        if rules.patterns_know_when(game):  # which card of this step it is for its drawer, as a cast says which spell of the turn
            game.turn.draws[seat] = game.turn.draws.get(seat, 0) + 1
            game.facts[-1]["nth"] = game.turn.draws[seat]
    if drawn:  # every draw, the turn's own included, is told to its seat and so reaches the full-information journal
        game.whispers.append([seat, "Drew " + ", ".join(obj.name for obj in drawn) + "."])
    return drawn


def from_position(game: Game, where: dict, dice: Dice, actor: int) -> list[Obj]:
    """Objects named by place rather than by handle: the top or bottom of a library, or cards at random from a hand,
    which is how an effect reaches a zone the caller cannot see into; the cards of a given name in the caller's own
    library, which is a search of it; and a graveyard, whole. The place is `actor`'s own where it names no seat."""
    seat, zone, count = where.get("seat", actor), where.get("zone", "library"), int(where.get("count", 1))
    if zone not in (*HIDDEN_ZONES, "graveyard") or not isinstance(seat, int) or not 0 <= seat < len(game.seats) or count < 1:
        raise TableError("bad_position", "Use {seat, zone: 'library', position: 'top'|'bottom', count}, {seat, zone: 'hand', position: 'random', count}, "
                                         "{zone: 'library', name, count} for cards you search your own library for, or {seat, zone: 'graveyard'} for all of a graveyard.")
    cards = getattr(game.seats[seat], zone)
    if zone == "graveyard":
        if "position" in where or "count" in where or "name" in where:
            raise TableError("bad_position", "A graveyard named by place is all of it: {seat, zone: 'graveyard'}. One card in it you name by its name or its handle.")
        return [game.objects[obj_id] for obj_id in cards]
    if "name" in where and rules.names_search(game):
        # A search: the caller says what it is looking for, and the table finds it without showing the rest of the library.
        named = [obj_id for obj_id in cards if game.objects[obj_id].name.casefold() == str(where["name"]).casefold()]
        if zone != "library" or seat != actor or "position" in where:
            raise TableError("bad_position", "A card is found by `name` only in your own library: {zone: 'library', name, count}. In another player's library or "
                                             "hand, `look` at the cards and move the one you want by its handle. Nothing was applied.")
        if len(named) < count:
            raise TableError("not_in_library", f"Your library has {len(named) or 'no'} card{'' if len(named) == 1 else 's'} called {where['name']!r}"
                                               + (f", and {count} were asked for" if named else "") + ". Nothing was applied.")
        return [game.objects[obj_id] for obj_id in named[:count]]
    position = where.get("position", "top" if zone == "library" else "random")
    if zone == "library" and position in ("top", "bottom"):
        chosen = cards[:count] if position == "top" else cards[-count:]
    elif zone == "hand" and position == "random":
        pool = sorted(cards)  # a fixed order, so the recorded picks mean the same cards on replay
        chosen = [pool.pop(dice.pick(len(pool))) for _ in range(min(count, len(pool)))]
    else:
        raise TableError("bad_position", f"A {zone} cannot be addressed by position {position!r}.")
    return [game.objects[obj_id] for obj_id in chosen]


def create_token(game: Game, controller: int, definition: dict, *, enters: dict | None = None) -> Obj:
    obj = Obj(id=game.new_id(), uid=game.new_id(), owner=controller, controller=controller, zone="battlefield",
              name=definition.get("name", "Token"), token=dict(definition), public=True,
              type_line=" ".join(str(definition.get(k, "")) for k in ("types", "type_line", "subtypes")).strip(),
              entered_turn=game.turn.number,
              counters={k: int(n) for k, n in ((enters or {}).get("counters") or {}).items()},
              attached_to=(enters or {}).get("attached_to"))
    obj.tapped = _enters_tapped(game, obj, enters or {})
    game.objects[obj.id] = obj
    game.battlefield.append(obj.id)
    triggers.saw(game, "moved", name=obj.name, controller=controller, obj=obj, to="battlefield", **{"from": None})
    return obj


def control(game: Game, obj: Obj, seat: int) -> None:
    """A permanent changes controller where it stands, and what the ledger says of it goes with it: whose trigger it
    is, who its "you" and "opponent" are, whose step it holds. A stolen permanent's hooks used to stay with the player
    it was stolen from."""
    was, obj.controller = obj.controller, seat
    for entry in game.ledger if rules.hooks_follow_controller(game) else ():
        if entry.get("source") == obj.id:
            entry.update({key: seat for key in ("controller", "seat", "whose") if type(entry.get(key)) is int and entry[key] == was})


def eliminate(game: Game, seat: int, status: str = "eliminated", *, reason: str | None = None) -> None:
    """A player leaves: everything they own leaves with them, and their spells leave the stack. `reason` is why, for the journal."""
    player = game.seats[seat]
    if player.status != "alive":
        return
    player.status = status
    triggers.left(game, seat, status, reason)
    for obj in [o for o in game.objects.values() if o.owner == seat]:
        zone = _zone_list(game, obj)
        if obj.id in zone:
            zone.remove(obj.id)
        del game.objects[obj.id]
    for obj in game.objects.values():
        if obj.controller == seat:
            control(game, obj, obj.owner)
        if obj.attached_to is not None and obj.attached_to not in game.objects:
            obj.attached_to = None
    if rules.cards_conserved(game):
        # Rule 800.4a: what the leaving player controlled on the stack ceases to exist if no card stands for it, and is
        # exiled if the card is another player's. Such a card used to stay "on the stack" with no spell: in no zone at all.
        resolving = [game.resolution["item"]] if game.resolution and game.resolution["item"].controller == seat else []
        for item in [*game.stack, *resolving]:
            card = game.objects.get(item.obj) if item.controller == seat and item.obj is not None else None
            if card is not None and card.zone == "stack":
                move(game, card, "exile")
    game.stack[:] = [item for item in game.stack if item.controller != seat]
    game.pending_triggers[:] = [t for t in game.pending_triggers if t["seat"] != seat]
    if rules.timed_effects(game):
        ledger.clear_player_effects(game, seat)
    else:
        game.turn.extra_turns[:] = [s for s in game.turn.extra_turns if s != seat]
    for key, holder in list(game.designations.items()):
        if holder == seat:
            game.designations[key] = None
    living = game.alive()
    if len(living) <= 1:
        game.winner = living[0] if living else None
        game.control.kind, game.control.seats, game.control.detail = "over", [], {}


def misplaced(game: Game) -> list[str]:
    """Every object is in exactly one zone: this names each that is not. A card on the stack is there as some spell's
    card, the resolving spell's included. Nothing the table accepts may leave a card in no zone, where nobody can see
    or reach it: a countered Delayed Blast Fireball was once only "removed from the stack", and was nowhere."""
    held: dict[int, list[str]] = {}
    for zone, ids in [("battlefield", game.battlefield), *((zone, getattr(seat, zone)) for seat in game.seats for zone in SEAT_ZONES)]:
        for obj_id in ids:
            held.setdefault(obj_id, []).append(zone)
    spells = {item.obj for item in game.stack} | ({game.resolution["item"].obj} if game.resolution else set())
    wrong = [f"{obj.name} is in no zone" + (" (on the stack with no spell)" if obj.zone == "stack" else "")
             for obj in game.objects.values() if not held.get(obj.id) and not (obj.zone == "stack" and obj.id in spells)]
    wrong += [f"{game.objects[i].name} is in {' and '.join(zones)}" for i, zones in held.items()
              if i in game.objects and (len(zones) > 1 or zones[0] != game.objects[i].zone)]
    return wrong + [f"a card that no longer exists is listed in a {zones[0]}" for i, zones in held.items() if i not in game.objects]


_EXTRA_STEPS = ("upkeep", "draw", "main1", "main2", "end")
_PHASES = (("untap", "upkeep", "draw"), ("main1",), tuple(_COMBAT_PHASE), ("main2",), ("end", "cleanup"))


def insert_combat(game: Game) -> None:
    """An additional combat phase after the current phase, followed by an additional main phase.

    After the phase, not after the step. Put at the front of what remained of the turn, a combat made during combat (Great
    Train Heist cast with attackers declared, Hellkite Charger's attack trigger) cut the first combat off where it stood, and
    its blocks and damage were played after the second one, with the same attackers: a player died of damage dealt twice."""
    at = _after_this_phase(game) if rules.combat_after_phase(game) else 0
    game.turn.remaining[at:at] = [*_COMBAT_PHASE, "main2"]


def _after_this_phase(game: Game) -> int:
    """Where in what remains of the turn the current phase ends."""
    at, phase = 0, next((p for p in _PHASES if game.turn.step in p), ())
    while at < len(game.turn.remaining) and game.turn.remaining[at] in phase and (at == 0 or game.turn.remaining[at] != phase[0]):
        at += 1  # the rest of this phase comes first; a second combat already waiting is another phase, and begins with its first step
    return at


def nobody_attacks(game: Game) -> None:
    """No creature attacks in this combat: its blocks and its damage are skipped (rule 508.8), and no later combat's. With an
    additional combat waiting, attacking with nothing in the first took the damage out of the second, and its attackers dealt none."""
    end = _after_this_phase(game) if rules.each_combat_its_own(game) else len(game.turn.remaining)
    game.turn.remaining[:end] = [step for step in game.turn.remaining[:end] if step not in ("declare_blockers", "combat_damage")]


def insert_step(game: Game, step: str) -> None:
    """An additional step: straight after this one if it belongs to the phase the turn is in ("an additional upkeep
    step after this step", a second end step before cleanup), and otherwise after this phase ("after this phase, you
    get an additional upkeep step"). The turn does in it what it does in any step of that name."""
    if step not in _EXTRA_STEPS:
        raise TableError("bad_step", f"An additional step is one of: {', '.join(_EXTRA_STEPS)}. For another combat, use extra_combat.")
    at = 0 if any(step in phase and game.turn.step in phase for phase in _PHASES) else _after_this_phase(game)
    game.turn.remaining.insert(at, step)


def end_turn(game: Game) -> None:
    game.turn.remaining[:] = ["cleanup"]


def skip_step(game: Game, step: str) -> None:
    if step not in STEPS:
        raise TableError("bad_step", f"Unknown step {step!r}. Steps are: {', '.join(STEPS)}.")
    if step in game.turn.remaining:
        game.turn.remaining.remove(step)
