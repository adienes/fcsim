"""Event triggers as patterns over what the table sees happen.

Magic has thousands of trigger conditions, and the table must not grow a case for each. It does
not need to: the table can only ever see a handful of things happen, because it only has a handful
of mutations. An object moves between zones; damage is dealt; life changes; counters change; a
permanent taps or untaps; a creature attacks or blocks; a spell is cast; a spell or ability is put
on the stack with a target. Every mutation records one such fact. A hook's `on` is a pattern over
those facts, all of it data:

    {"event": "moved", "from": "library", "to": "graveyard", "not_type": "Land", "once": true}

"enters", "dies", "milled", "discarded" and the rest are names for common patterns (ALIASES), not
code. A pattern can also say when (`step`, and `active` for whether the one who did it is the player
whose turn it is), which of several (`nth`: a caster's spell of the turn, a drawer's card of the step),
and what it does not mean: `except` is a narrower pattern, and a fact that fits it does not trigger.

    {"event": "drawn", "who": "opponent", "except": {"step": "draw", "active": true, "nth": 1}}

is "whenever an opponent draws a card except the first one they draw in each of their draw steps".

`targeted` is one fact for each target a spell or ability is put on the stack with (`targeted_by`). Its
object is what was targeted, so `self`, `other`, `attached`, `type` and `nontoken` say which permanent;
`to` is "permanent", "player", "spell" (one on the stack) or "card" (one in a graveyard or in exile);
`whom` is the player targeted or the controller of what was; `who` is whoever cast the spell or put the
ability on the stack; `by` is "spell" or "ability".

    {"event": "targeted", "self": true, "by": "spell"}
    {"event": "targeted", "to": "permanent", "type": "Creature", "whom": "you", "who": "opponent"}

are "whenever this creature becomes the target of a spell" and "whenever a creature you control becomes
the target of a spell or ability an opponent controls". In game 0211 Arcane Denial targeted Goldspan
Dragon and its trigger was never offered: `cast` recorded the target, and no pattern could wait on it.

`level` is a Class becoming a level as its level ability resolves (rule 716.2a), with the level as `nth`:
{"event": "level", "self": true, "nth": 2} is "when this Class becomes level 2".

A condition no pattern can state stays what it always was: text on the ledger, which the auditor checks
after the fact. A loose match is safe, since the controller declines a trigger that does not apply; a
missing one is what the auditor is for.
"""

from __future__ import annotations

import contextlib
from typing import TypedDict

from . import rules
from .model import Game

# One thing the table saw happen, built only by `fact` below. Every fact has the first eight keys; the rest depend on the event.
Fact = TypedDict("Fact", {
    "event": str,              # moved, cast, attacks, blocks, damage, life, counters, tapped, untapped, targeted, level
    "id": int | None, "old_id": int | None, "name": str, "type_line": str, "controller": int | None, "was_controller": int | None, "token": bool,
    "from": str | None, "to": str | None,          # moved: zones; damage: "to" is "player" or "permanent"; targeted: those, "spell" or "card"
    "by": str, "source": str,                      # targeted: "spell" or "ability", and the name of what it is a spell or an ability of
    "amount": int, "combat": bool, "to_player": int | None, "target_id": int | None,   # damage
    "delta": int, "kind": str,                     # life and counters; the kind of counter
    "nth": int,                                    # cast: which spell of its caster's turn; a draw: which card of its drawer's step; level: the level a Class became
    "step": str, "turn_of": int,                   # when: the step it happened in, and whose turn it was
    "attachments": list[int],                      # what was attached to the object
}, total=False)

ALIASES: dict[str, dict] = {
    "cast": {"event": "cast"},
    "attacks": {"event": "attacks"},
    "blocks": {"event": "blocks"},
    "enters": {"event": "moved", "to": "battlefield", "not_from": "battlefield"},
    "leaves": {"event": "moved", "from": "battlefield", "not_to": "battlefield"},
    "dies": {"event": "moved", "from": "battlefield", "to": "graveyard", "type": "Creature"},
    "milled": {"event": "moved", "from": "library", "to": "graveyard"},
    "discarded": {"event": "moved", "from": "hand", "to": "graveyard"},
    "drawn": {"event": "moved", "from": "library", "to": "hand"},
    "exiled": {"event": "moved", "to": "exile", "not_from": "exile"},
    "returned_to_hand": {"event": "moved", "from": "battlefield", "to": "hand"},
    "deals_combat_damage": {"event": "damage", "combat": True, "to": "player"},
    "deals_damage": {"event": "damage"},
    "gains_life": {"event": "life", "sign": "gain"},
    "loses_life": {"event": "life", "sign": "loss"},
    "counters_added": {"event": "counters", "sign": "gain"},
    "counters_removed": {"event": "counters", "sign": "loss"},
    "tapped": {"event": "tapped"},
    "untapped": {"event": "untapped"},
    "targeted": {"event": "targeted"},
    "level": {"event": "level"},
}
_PUBLIC_ZONES = {"battlefield", "graveyard", "exile", "stack", "command"}


def as_list(value) -> list[str]:
    return [] if value in (None, "", False) else [str(v) for v in value] if isinstance(value, (list, tuple)) else [str(value)]


def pattern(on: dict) -> dict:
    """A hook's `on` with its alias written out. What the hook adds narrows the alias; types add up."""
    named = ALIASES.get(str(on.get("event", "")), {"event": on.get("event")})
    merged = {**named, **{k: v for k, v in on.items() if k != "event"}}
    merged["type"] = as_list(named.get("type")) + [t for t in as_list(on.get("type")) if t not in as_list(named.get("type"))]
    merged["not_type"] = as_list(on.get("not_type")) + (["Land"] if on.get("nonland") else [])
    return merged


def matches(on: dict, fact: dict, hook: dict, *, alternatives_alone: bool = True, exceptions: bool = True, nowhere: bool = True) -> bool:
    """Whether the fact fits the hook's pattern, or any of the alternatives it lists under `any_of`
    ("whenever a player casts a spell or a creature attacks" is one ability, so one hook). Where there
    are alternatives they alone decide, each narrowed by the filters written beside them. An `event`
    beside them is ignored: the schema asks for one, and read as a pattern of its own it has no filters
    and matches everything, which made Fire Lord Zuko's "cast from exile" fire on every spell anyone
    cast. `alternatives_alone` is False only to replay a game recorded while it was read that way, `exceptions`
    only to replay one from before a pattern could carry an exception (`rules.patterns_know_when`), and `nowhere` only
    to replay one in which a created token fitted a pattern that asks where a permanent came from (`rules.created_from_nowhere`)."""
    alternatives = [a for a in on.get("any_of") or [] if isinstance(a, dict)]
    if alternatives:
        shared = {k: v for k, v in on.items() if k not in ("any_of", "event")}
        loose = not alternatives_alone and bool(on.get("event")) and _fits({**shared, "event": on["event"]}, fact, hook, exceptions, nowhere)
        return loose or any(_fits({**shared, **a}, fact, hook, exceptions, nowhere) for a in alternatives)
    return _fits(on, fact, hook, exceptions, nowhere)


def _fits(on: dict, fact: dict, hook: dict, exceptions: bool = True, nowhere: bool = True) -> bool:
    if on.get("event") == "drawn" and fact.get("draw") is False:
        return False
    want = pattern(on)
    if not want.get("event") or want["event"] != fact.get("event"):
        return False
    if nowhere and fact["event"] == "moved" and fact.get("from") is None and want.get("from") is not None:
        return False  # a move always says where from, and None is a token created: two Treasures once "entered from exile" and set off Fire Lord Zuko twice
    for key in ("from", "to", "kind", "by"):
        if want.get(key) is not None and fact.get(key) is not None and str(want[key]).lower() != str(fact[key]).lower():
            return False
        if want.get(f"not_{key}") is not None and str(want[f"not_{key}"]).lower() == str(fact.get(key)).lower():
            return False
    type_line = str(fact.get("type_line") or "").lower()
    if type_line and any(t.lower() not in type_line for t in want["type"]):  # a type the table was not told is given the benefit of the doubt
        return False
    if any(t.lower() in type_line for t in want["not_type"]):
        return False
    actor = fact.get("was_controller") if fact["event"] == "moved" and fact.get("to") != "battlefield" else fact.get("controller")
    for key, other in (("who", actor), ("whom", fact.get("to_player"))):
        if want.get(key) in ("you", "opponent") and other is not None and (want[key] == "you") != (other == hook.get("controller")):
            return False
    ids = (fact.get("id"), fact.get("old_id"))
    if (want.get("other") and hook.get("source") in ids) or (want.get("self") and hook.get("source") not in ids):
        return False
    if want.get("attached") and hook.get("source") not in (fact.get("attachments") or []):
        return False  # "whenever equipped creature attacks": the hook's permanent is attached to what did it
    if want.get("nontoken") and fact.get("token"):
        return False
    if "combat" in want and bool(want["combat"]) != bool(fact.get("combat")):
        return False
    if want.get("nth") and fact.get("nth") is not None and int(want["nth"]) != int(fact["nth"]):
        return False  # "whenever a player casts their second spell each turn": the table counts, so nobody has to
    if want.get("sign") and (want["sign"] == "gain") != (int(fact.get("delta") or 0) > 0):
        return False
    if want.get("step") and fact.get("step") is not None and str(want["step"]) != fact["step"]:
        return False
    if "active" in want and actor is not None and fact.get("turn_of") is not None and bool(want["active"]) != (actor == fact["turn_of"]):
        return False  # "in each of their draw steps": the one who did it is, or is not, the player whose turn it is
    if want.get("min") and abs(int(fact.get("amount") or fact.get("delta") or 0)) < int(want["min"]):
        return False
    # An exception is the same pattern made narrower: what fits it is what the ability's text leaves out.
    excepted = want.get("except") if exceptions else None
    return not (isinstance(excepted, dict) and excepted and _fits({**{k: v for k, v in on.items() if k != "except"}, **excepted}, fact, hook, nowhere=nowhere))


def because(game: Game, fact: dict) -> str:
    """What happened, in words, for the trigger's controller. A card that moved between hidden zones is not named."""
    name = fact.get("name") or "something"
    if fact["event"] == "moved":
        origin, to = fact.get("from"), fact.get("to")
        if origin not in _PUBLIC_ZONES and to not in _PUBLIC_ZONES:
            name = "a card"
        told = {("library", "graveyard"): "was milled", ("hand", "graveyard"): "was discarded", ("library", "hand"): "was drawn"}.get((origin, to))
        if fact.get("draw") is False:
            told = "went from library to hand"
        if told is None:
            told = "entered" if to == "battlefield" else "died" if (origin, to) == ("battlefield", "graveyard") else \
                "was exiled" if to == "exile" else "left the battlefield" if origin == "battlefield" else f"went from {origin} to {to}"
        return f"{name} {told}"
    if fact["event"] == "damage":
        target = game.seats[fact["to_player"]].name if fact.get("to_player") is not None else "a permanent"
        return f"{name} dealt {fact.get('amount')} {'combat ' if fact.get('combat') else ''}damage to {target}"
    if fact["event"] == "life":
        return f"{name} {'gained' if int(fact.get('delta') or 0) > 0 else 'lost'} {abs(int(fact.get('delta') or 0))} life"
    if fact["event"] == "level":
        return f"{name} became level {fact.get('nth')}"
    if fact["event"] == "targeted":
        whose = f" ({game.seats[fact['controller']].name})" if fact.get("controller") is not None else ""
        return f"{name} became the target of {fact.get('source') or 'something'}{whose}" + (", an ability" if fact.get("by") == "ability" else "")
    if fact["event"] == "counters":
        return f"{name} {'got' if int(fact.get('delta') or 0) > 0 else 'lost'} {abs(int(fact.get('delta') or 0))} {fact.get('kind')} counter(s)"
    return f"{name} " + {"cast": "was cast", "attacks": "attacked", "blocks": "blocked", "tapped": "became tapped", "untapped": "untapped"}.get(fact["event"], fact["event"])


def fact(game: Game, event: str, *, name: str, controller: int | None, obj=None, **more) -> Fact:
    """One thing the table saw happen. Every fact has the same core, so a pattern never meets a missing key; `more` adds
    to it or replaces part of it (a move knows the id the object had, and who controlled it).

    A face-down object is a nameless 2/2 creature to everyone, and so to the facts: its name went into the text of an
    opponent's waiting trigger ("because Big Secret entered"), and its types set off triggers nobody could have seen fire."""
    secret = obj is not None and obj.face_down and rules.face_down_is_secret(game)
    when = {"step": game.turn.step, "turn_of": game.turn.active} if rules.patterns_know_when(game) else {}
    return {"event": event, "id": obj.id if obj is not None else None, "old_id": None, "name": "a face-down card" if secret else name,
            "type_line": ("Creature" if secret and obj.zone in ("battlefield", "stack") else "" if secret else obj.type_line) if obj is not None else "",
            "controller": controller, "was_controller": controller,
            "token": bool(obj is not None and obj.token is not None), **when, **more}


def saw(game: Game, event: str, **about) -> Fact:
    """Record one thing the table saw happen, as every mutation that makes a fact does: the fact itself (`fact`), kept
    for the triggers that wait on it, and for the journal the same fact with what it was the doing of (`doing`)."""
    found = fact(game, event, **about)
    game.facts.append(found)
    _note(game, found, about.get("obj"))
    return found


def _note(game: Game, found: dict, obj=None) -> None:
    """For the journal event of the call this happens in (`happened`): what happened, the card it happened to, and what it was the doing of."""
    record = game.__dict__.get("_happened")
    if record is not None:
        doings = game.__dict__.get("_doing") or [None]
        record.append((found, obj.uid if obj is not None else None, doings[-1]))


@contextlib.contextmanager
def doing(game: Game, cause: dict | None):
    """While this runs, whatever the table sees happen is the doing of `cause`, one of:

        {"kind": "spell" | "activated" | "triggered", "source", "controller", "item", "text", and "x", "script": true}
                                                the spell or ability that is resolving (`of_item`), by hand or by its script
        {"kind": "combat", "attackers": [names], and for one creature's damage "source", "controller", "commander"}
        {"kind": "cost", "for": "spell" | "ability", "source", "controller", "item", and for an ability "text"}
                                                given up or done to pay for that spell or ability (`cost_of`): `item` is the
                                                one its own doings will name; a mana ability, which uses no stack, has none
        {"kind": "state_based", "rule": "704.5g"}   a state-based action, with its rule
        {"kind": "replacement", "rule": "903.9b"}   a replacement effect of the rules that its player chose to apply
        {"kind": "turn", "step": "draw"}            what the turn does by itself in a step
        {"kind": "setup"}                           opening hands and mulligans
        {"kind": "correction", "controller", "finding", and "of"}   a player putting the table right after an audit: the finding
                                                in words, and where the driver named it, which findings of which audit (`Host.queue_trigger`)

    None is the call itself: the journal event's own `tool`, `seat` and `args` say what it was. A cause is not part
    of the game: it lives for one call, and is written into that call's journal event with each fact (`happened`).
    Before this the recap inferred it: from `game.resolution`, from differences in the stack (several scripted
    abilities resolving in one event could not be told apart), and a loss's reason by asking again before the event."""
    stack = game.__dict__.setdefault("_doing", [])
    stack.append(cause)
    try:
        yield
    finally:
        stack.pop()


def of_item(item, *, script: bool = False) -> dict:
    """A spell or ability, as what something was the doing of."""
    return {"kind": item.kind, "source": item.source_name, "controller": item.controller, "item": item.id, "text": item.text,
            **({"x": item.x} if item.x is not None else {}), **({"script": True} if script else {})}


def cost_of(what: str, source: str, controller: int, *, item: int | None = None, text: str | None = None) -> dict:
    """Paying for a spell or an ability ("spell" or "ability"), as what something was the doing of: `source` is the
    spell's name, or the permanent or card whose ability it is; `item` the stack item it becomes, by the same number its
    resolution's doings carry, so that what a player gave up to cast a spell is laid to that spell with nothing inferred."""
    return {"kind": "cost", "for": what, "source": source, "controller": controller, **({"item": item} if item is not None else {}), **({"text": text} if text is not None else {})}


def left(game: Game, seat: int, status: str, reason: str | None) -> None:
    """A player leaving the game, for the journal alone: {"event": "left", "name", "controller": the seat, "status":
    "eliminated" or "conceded", "reason"}, with what it was the doing of. No trigger waits on it."""
    _note(game, {"event": "left", "name": game.seats[seat].name, "controller": seat, "status": status, "reason": reason})


def begin(game: Game, cause: dict | None) -> None:
    """A call begins: from here on what happens is noted for its journal event, as the doing of `cause` unless a narrower one is named."""
    game.__dict__["_happened"], game.__dict__["_doing"] = [], [cause]


def happened(game: Game) -> list[dict]:
    """What the table saw happen in the call just made, for its journal event: each fact as it now stands (a draw knows
    which card of the step it was by now), with `uid`, the card it happened to, and `cause` (`doing`)."""
    noted = game.__dict__.pop("_happened", None) or []
    game.__dict__.pop("_doing", None)
    return [{**found, "uid": uid, "cause": cause} for found, uid, cause in noted]


def aimed(game: Game, item) -> None:
    """A spell or an ability has just been put on the stack, cast, activated, triggered or copied: what it targets, as
    facts a trigger can wait on ("whenever this creature becomes the target of a spell")."""
    if rules.targets_seen(game):
        targeted_by(game, item.targets, controller=item.controller, by="spell" if item.kind == "spell" else "ability", source=item.source_name)


def targeted_by(game: Game, targets: list[dict], *, controller: int, by: str, source: str) -> None:
    """A spell or an ability was put on the stack with these targets: one fact for each of them (rule 115: a permanent,
    a player, a spell on the stack, a card in a graveyard or in exile). `controller` is who cast the spell or put the
    ability on the stack, `by` "spell" or "ability", `source` the name it goes by on the stack. A target that is no
    longer there is no fact."""
    for target in targets:
        if "seat" in target and 0 <= target["seat"] < len(game.seats):
            saw(game, "targeted", name=game.seats[target["seat"]].name, controller=controller, to="player", to_player=target["seat"], by=by, source=source)
        elif "item" in target:
            item = next((i for i in game.stack if i.id == target["item"]), None)
            if item is not None:
                saw(game, "targeted", name=item.source_name, controller=controller, obj=game.objects.get(item.obj), to="spell", to_player=item.controller, by=by, source=source)
        elif target.get("obj") in game.objects:
            obj = game.objects[target["obj"]]
            saw(game, "targeted", name=obj.name, controller=controller, obj=obj, to="permanent" if obj.zone == "battlefield" else "card", to_player=obj.controller,
                by=by, source=source)
