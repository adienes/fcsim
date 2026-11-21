"""Scripted effects: a triggered ability whose whole effect the table can carry out itself.

Most triggers in a game have no decision in them: "each player gets a rad counter", "put a +1/+1
counter on each creature you control", Norin the Wary's exile and return. Each still cost a wake
to put on the stack and another to resolve. A hook may instead carry its effect as a short script
over a few operations the table already models, with symbolic subjects in place of handles. The
table then puts the trigger on the stack and resolves it with no model in the loop.

Only what is certain is scripted. The vocabulary below is all a script may use; anything outside
it is refused here, and whether a card's ability may be scripted at all is decided elsewhere, from
its printed text and the auditor's repeated agreement (see `fcsim.play.hooklib`). A script that finds
its subject gone does nothing, which is what the rules say of most such effects.
"""

from __future__ import annotations

import re

from . import ledger, mana, rules
from .model import Game, TableError

ONE = ("self", "it", "token")  # one permanent or card: the one the ability is on, the one that set it off, and what this script itself has made (one token or several)
OBJECTS = (*ONE, "each_creature_you_control", "each_other_creature_you_control")
PLAYERS = ("you", "each_opponent", "each_player", "its_controller", "that_player")
AMOUNTS = ("that_many", "minus_that_many")  # what the trigger was about: the life lost or gained, the damage dealt, the counters put on
STEPS = ("upkeep", "draw", "main1", "begin_combat", "end_combat", "main2", "end")
ZONES = ("battlefield", "graveyard", "exile", "hand", "command")
_SHAPES = {  # operation -> the fields it must have, each with what it may hold
    "counters": {"on": OBJECTS + PLAYERS, "kind": str, "delta": int},
    "life": {"who": PLAYERS, "delta": int},
    "draw": {"who": PLAYERS, "count": int},
    "mill": {"who": PLAYERS, "count": int},
    "create_token": {"token": dict, "count": int},
    "mana": {"add": str},
    "move": {"what": ONE, "to": ZONES},
    "tap": {"what": ONE}, "untap": {"what": ONE},
    "delay": {"step": STEPS, "text": str, "script": list},
}
_MAY_HAVE = {"create_token": {"enters": dict}, "mana": {"until": mana.LIFETIMES}}  # operation -> the fields it may have besides
# What a script could not say before `rules.scripts_say_more`, and a journal of then holds refused: these operations, fields and words.
_SINCE_16 = {"ops": ("mana",), "fields": ("enters",), "words": ("token",)}


def signatures() -> str:
    """Every operation with its fields, as whoever writes a script is given them: "counters {on, kind, delta}; ...; mana
    {add, until?}". Written from the table that checks a script, so that it names every operation there is."""
    return "; ".join(f"{op} {{{', '.join([*('count?' if field == 'count' else field for field in shape), *(f'{field}?' for field in _MAY_HAVE.get(op, {}))])}}}"
                     for op, shape in _SHAPES.items())


# What an ability's text may not speak of if a script is to resolve it: the vocabulary has no word for a target, for the
# enchanted or equipped permanent, or for a choice, and a script for such an ability can only guess. Three of one game's
# five findings were such guesses resolved by the table.
_NO_WORD_FOR = re.compile(r"\b(target|targets|enchanted|equipped|chosen|choose|chooses)\b", re.I)


def payer_choice(text: str):
    """A script has no operation for another player's decision to spend mana."""
    return re.search(r"\b(?:that player may pay|unless that player pays)\b", text, re.I)


def unscriptable(text: str) -> str | None:
    """The word in a triggered ability's text that no script can stand for, or None if a script may resolve it. Only
    the ability's own text is read: what set it off, which the table adds as "(because ...)", is no part of it."""
    named = _NO_WORD_FOR.search(str(text).split(" (because ")[0])
    return named[0] if named else None


def shaped(script):
    """A script with each operation's name under `op`. Players and auditors write {"life": {"who": ..., "delta": -2}}
    as readily as {"op": "life", ...}: 38 of the first batch's 42 refused scripts were only that."""
    if not isinstance(script, list):
        return script
    out = []
    for step in script:
        named = [k for k in step if k in _SHAPES] if isinstance(step, dict) and "op" not in step else []
        if len(named) == 1:
            inner = step[named[0]] if isinstance(step[named[0]], dict) and named[0] != "create_token" or \
                (named[0] == "create_token" and isinstance(step[named[0]], dict) and "token" in step[named[0]]) else {}
            rest = {k: v for k, v in step.items() if k != named[0]}
            if named[0] == "create_token" and not inner and isinstance(step[named[0]], dict) and step[named[0]] and "token" not in rest:
                rest["token"] = step[named[0]]  # {"create_token": {name, types, ...}}: the definition itself
            step = {"op": named[0], **inner, **rest}
        if isinstance(step, dict) and step.get("op") == "delay" and isinstance(step.get("script"), list):
            step = {**step, "script": shaped(step["script"])}
        out.append(step)
    return out


def problem(script, *, says_more: bool = True) -> str | None:
    """Why this is not a script the table will run, or None if it is one. `says_more` is False only to read a hook of a
    journal from before `rules.scripts_say_more`, where a script that used what has been added since was not kept."""
    if not isinstance(script, list) or not 1 <= len(script) <= 6:
        return "a script is a list of one to six operations"
    ops = [op for op in _SHAPES if says_more or op not in _SINCE_16["ops"]]
    for step in script:
        if not isinstance(step, dict) or step.get("op") not in ops:
            return f"{step!r} is not one of: {', '.join(ops)}"
        shape = _SHAPES[step["op"]]
        optional = {field: allowed for field, allowed in _MAY_HAVE.get(step["op"], {}).items() if says_more or field not in _SINCE_16["fields"]}
        if set(step) - {"op", *shape, *optional, "whose"}:
            return f"`{step['op']}` takes only {', '.join([*shape, *optional])}"
        for field, allowed in [*shape.items(), *((field, allowed) for field, allowed in optional.items() if field in step)]:
            value = step.get(field, 1 if field == "count" else None)
            if isinstance(allowed, tuple):
                allowed = tuple(word for word in allowed if says_more or word not in _SINCE_16["words"])
                if value not in allowed:
                    return f"`{step['op']}.{field}` is one of: {', '.join(allowed)}"
            elif allowed is int and value in AMOUNTS and (field == "delta" or value == "that_many"):
                continue  # "that player mills that many cards": the table saw how many, so nobody has to say
            elif not isinstance(value, allowed) or isinstance(value, bool):
                return f"`{step['op']}.{field}` must be {allowed.__name__}" + (f", or one of: {', '.join(AMOUNTS)}" if allowed is int else "")
        if step["op"] == "mana" and not mana.parse_mana(step["add"]):
            return "`mana.add` is mana, such as \"RR\" or \"{R}{R}\""
        if step["op"] == "delay" and (nested := problem(step["script"], says_more=says_more)):
            return f"in the delayed script: {nested}"
        if step["op"] == "delay" and any(s["op"] == "delay" for s in step["script"]):
            return "a delayed script cannot delay again"
    return None


def _objects(game: Game, who: str, controller: int, bound: dict) -> list:
    if who == "token":  # what this script has made so far, or the script that delayed this one: "Sacrifice it at the beginning of the next end step"
        return [o for o in game.objects.values() if o.uid in (bound.get("tokens") or [])]
    if who in ("self", "it"):
        uid = bound.get(who)
        return [o for o in game.objects.values() if o.uid == uid and uid is not None]
    mine = [game.objects[i] for i in game.battlefield if game.objects[i].controller == controller
            and "creature" in game.objects[i].type_line.lower()]
    return [o for o in mine if who == "each_creature_you_control" or o.uid != bound.get("self")]


def _players(game: Game, who: str, controller: int, bound: dict) -> list[int]:
    alive = [s.index for s in game.seats if s.status == "alive"]
    if who == "that_player":  # whoever the trigger was about: who lost the life, who was dealt the damage, who cast the spell
        return [s for s in alive if s == bound.get("player")]
    if who == "its_controller":
        found = _objects(game, "it", controller, bound)
        return [found[0].controller] if found else []
    return [s for s in alive if who == "each_player" or (who == "you") == (s == controller)]


def _amounts(step: dict, bound: dict) -> dict:
    return {k: (int(bound.get("amount") or 0) * (-1 if v == "minus_that_many" else 1) if k in ("count", "delta") and v in AMOUNTS else v)
            for k, v in step.items()}


def _mutations(game: Game, step: dict, controller: int, bound: dict) -> list[dict]:
    """One scripted operation as the table mutations it comes to now. A subject that is no longer where the effect
    expects it is left alone."""
    op, found = step["op"], []
    if op == "counters":
        found += [{"op": "counters", "obj": obj.id, "kind": step["kind"], "delta": step["delta"]}
                  for obj in (_objects(game, step["on"], controller, bound) if step["on"] in OBJECTS else []) if obj.zone == "battlefield"]
        found += [{"op": "counters", "seat": seat, "kind": step["kind"], "delta": step["delta"]}
                  for seat in (_players(game, step["on"], controller, bound) if step["on"] in PLAYERS else [])]
    elif op in ("life", "draw", "mill"):
        found += [{"op": op, "seat": seat, **({"delta": step["delta"]} if op == "life" else {"count": step.get("count", 1)})}
                  for seat in _players(game, step["who"], controller, bound)]
    elif op == "create_token":
        found.append({"op": "create_token", "token": step["token"], "count": step.get("count", 1), "controller": controller, **({"enters": step["enters"]} if step.get("enters") else {})})
    elif op == "mana":
        found.append({"op": "mana", "seat": controller, "add": step["add"], **({"until": step["until"]} if step.get("until") else {})})
    elif op in ("tap", "untap"):
        found += [{"op": op, "objs": [obj.id]} for obj in _objects(game, step["what"], controller, bound) if obj.zone == "battlefield"]
    elif op == "move":
        # "Exile it" finds it on the battlefield; "return it" finds it where it was sent, which is exile for Norin the Wary and, since
        # rules version 13, a graveyard for Nine-Lives Familiar.
        expected = ("battlefield",) if step["to"] != "battlefield" else ("exile", "graveyard") if rules.scripts_return_the_dead(game) else ("exile",)
        found += [{"op": "move", "obj": obj.id, "to": step["to"], **({"controller": obj.owner} if step["to"] == "battlefield" else {})}
                  for obj in _objects(game, step["what"], controller, bound) if obj.zone in expected]
    return found


def _rad_kinds(game: Game, controller: int) -> list[str]:
    player = game.seats[controller]
    return [k for k, n in player.counters.items() if k.lower().startswith("rad") and n > 0] if player.status == "alive" else []


def concrete(game: Game, script: list[dict], controller: int, bound: dict) -> list[dict]:
    """The table mutations this script would come to if it ran now, as far as can be said before any of it has
    happened: an amount that depends on what an earlier one does (the life lost to rad counters) is None. For asking
    the ledger, before the script runs, whether the table can carry all of it out by itself."""
    found = []
    for step in script:
        if step["op"] == "rad" and (kinds := _rad_kinds(game, controller)):
            found += [{"op": "mill", "seat": controller, "count": sum(game.seats[controller].counters[k] for k in kinds)},
                      {"op": "life", "seat": controller, "delta": None},
                      *({"op": "counters", "seat": controller, "kind": kind, "delta": None} for kind in kinds)]
        elif step["op"] == "tick":
            found += _tick(game, controller, bound)
        else:
            found += _mutations(game, _amounts(step, bound), controller, bound)
    return found


def _tick(game: Game, controller: int, bound: dict) -> list[dict]:
    """Rule 702.62a, which only the table puts on the stack: a time counter comes off the card, if it is still
    suspended as the trigger resolves (in exile, with a time counter: 702.62b)."""
    return [{"op": "counters", "obj": obj.id, "kind": kind, "delta": -1} for obj in _objects(game, "self", controller, bound) if obj.zone == "exile"
            for kind in [k for k, n in obj.counters.items() if k.lower().startswith("time") and n > 0][:1]]


def run(game: Game, script: list[dict], controller: int, bound: dict, apply) -> None:
    """Carry the script out as `controller`. `bound` maps "self" and "it" to the uid a card keeps
    across zones; `apply(op)` applies one concrete table mutation."""
    for step in script:
        op, step = step["op"], _amounts(step, bound)
        if op == "delay":
            game.ledger.append(ledger.delayed(step=step["step"], whose=controller if step.get("whose") == "mine" else "any", controller=controller,
                                              text=step["text"], script=step["script"], bound=bound))
        elif op == "create_token":  # what it makes is this script's "token" from here on, and that of a script it delays
            before = set(game.objects)
            for mutation in _mutations(game, step, controller, bound):
                apply(mutation)
            made = [obj.uid for obj_id, obj in game.objects.items() if obj_id not in before and obj.token is not None]
            if made and rules.scripts_say_more(game):
                bound["tokens"] = [*(bound.get("tokens") or []), *made]
        elif op == "rad":  # rule 728.1, which only the table puts on the stack (`problem` refuses it from anyone else)
            player, kinds = game.seats[controller], _rad_kinds(game, controller)
            if not kinds:
                continue
            seen = len(game.facts)
            apply({"op": "mill", "seat": controller, "count": sum(player.counters[k] for k in kinds)})
            nonland = sum(1 for f in game.facts[seen:] if f.get("event") == "moved" and f.get("from") == "library"
                          and not re.search(r"\bland\b", f.get("type_line") or "", re.I))
            if nonland:
                apply({"op": "life", "seat": controller, "delta": -nonland})
            for kind in kinds:
                taken = min(nonland, player.counters.get(kind, 0))
                if taken:
                    apply({"op": "counters", "seat": controller, "kind": kind, "delta": -taken})
                nonland -= taken
        elif op == "tick":
            for mutation in _tick(game, controller, bound):
                apply(mutation)
        elif op in _SHAPES:
            for mutation in _mutations(game, step, controller, bound):
                apply(mutation)
        else:  # pragma: no cover - `problem` refuses anything else before a script is ever stored
            raise TableError("bad_script", f"Unknown scripted operation {op!r}.")
