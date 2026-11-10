"""A plan: the calls a player has decided on, made one after another in a single round trip.

A turn was eight to twelve calls, each a round trip to the model of some three seconds in which it decided nothing new:
the land, the two spells and the attack were settled before the first of them was made. A plan is that list. Each step
is one ordinary call, made through the same path a call made by hand takes, so that the journal holds exactly the calls
a player who made them one by one would have left, and other players are asked for their responses where they would
have been. The plan stops where its author would have stopped to think again:

- at a step the table refuses (nothing after it is tried);
- when the table is no longer waiting for the caller (another player responds, a question is asked, the turn is over);
- after a step that showed something no later step could have been written knowing: a card the caller could not see
  before and did not itself name (a draw, a look, a reveal, a mill), a random outcome (a coin, a die, a card taken at
  random; not a shuffle, which shows nobody anything), or another player acting.

All three are read from the table, with no knowledge of what any card does.
"""

from __future__ import annotations

from collections.abc import Callable

from ..table import Table

# Calls another player makes in answer to a step that change nothing a plan could depend on.
_QUIET = frozenset({"pass_priority", "write_notes", "set_response_policy", "say"})


def _acted(event: dict, seat: int) -> bool:
    """Whether this event is another player doing something a plan could not have foreseen. Declaring no blockers is not."""
    return event["seat"] not in (None, seat) and event["tool"] not in _QUIET and not (event["tool"] == "declare_blockers" and not event["args"].get("blocks"))


def problem(steps, allowed: frozenset[str] | set[str]) -> str | None:
    """Why this is not a plan, or None if it is one."""
    if not isinstance(steps, list) or not steps:
        return "`steps` is a list of one or more steps"
    for number, step in enumerate(steps, 1):
        if not isinstance(step, dict) or not isinstance(step.get("tool"), str) or not isinstance(step.get("args", {}), dict):
            return f"step {number} must be an object like {{\"tool\": \"cast\", \"args\": {{...}}}}"
        if step["tool"] not in allowed:
            return f"step {number} names `{step['tool']}`, which is not a tool a step can be: one of {', '.join(sorted(allowed))}"
    return None


def renamed(value, names: dict[str, str]):
    """The arguments of a later step, with every handle an earlier step saw die written as what it became."""
    if isinstance(value, dict):
        return {key: renamed(item, names) for key, item in value.items()}
    if isinstance(value, list):
        return [renamed(item, names) for item in value]
    seen = set()
    while isinstance(value, str) and value in names and value not in seen:
        seen.add(value)
        value = names[value]
    return value


def known(table: Table, seat: int) -> set[int]:
    """The cards whose faces this seat can see, as the physical cards they are: a card keeps its `uid` from zone to zone."""
    return {obj.uid for obj in table.game.objects.values() if obj.face_known_to(seat)}


def chance(events: list[dict]) -> bool:
    """Whether anything in these events was decided by chance where a player can see it: a die, a coin, a card taken at
    random. A shuffle is recorded as chance as well, the order it left a library in, and tells nobody anything: five of
    one game's 26 plans that stopped short stopped at a library searched and shuffled, with nothing new to decide on."""
    return any(not isinstance(outcome, list) for event in events for outcome in event["random"])


def _named(value) -> set[str]:
    """Every word or phrase a step's arguments give, in lower case: a card its author named is no news to its author."""
    if isinstance(value, dict):
        return set().union(*map(_named, value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*map(_named, value)) if value else set()
    return {value.casefold()} if isinstance(value, str) else set()


def revealed(table: Table, seat: int, before: set[int], since: int, named: set[str] | frozenset[str] = frozenset()) -> str | None:
    """What the events since `since` showed this seat that it could not have planned on, in words, or None. `named` are
    the cards the step itself asked for by name (a land searched for), which it did not need showing."""
    events = table.events[since:]
    cards = [obj.name for obj in table.game.objects.values() if obj.token is None and obj.uid not in before and obj.face_known_to(seat) and obj.name.casefold() not in named]
    if cards:
        return "showed you " + ", ".join(cards[:6]) + (f" and {len(cards) - 6} more" if len(cards) > 6 else "")
    if chance(events):
        return "had a random outcome"
    others = [event for event in events if _acted(event, seat)]
    if others:
        return f"was followed by {table.game.seats[others[0]['seat']].name} acting ({others[0]['tool']})"
    return None


# What a step's result keeps when it is one of several: the rest is the table's echo of the call, told once at the end.
_KEPT = ("error", "refused", "renamed", "moved", "private", "values", "lints", "shown", "waiting_triggers", "resolving", "replies", "script_ignored", "searched", "kept")


def run(table: Table, seat: int, steps: list[dict], call: Callable[[int, str, dict], dict], waited_for: Callable[[], bool]) -> dict:
    """Make the steps in order. `call(index, tool, args)` makes one call as the driver makes any call, settling the
    table after it; `waited_for()` says whether the table is still waiting for this seat. Returns how far the plan got,
    why it stopped if it did, and what each step made told."""
    names: dict[str, str] = {}
    results, stopped, made = [], None, 0
    for index, step in enumerate(steps):
        before, since = known(table, seat), len(table.events)
        result = call(index, step["tool"], renamed(step.get("args") or {}, names))
        names |= result.get("renamed") or {}
        results.append({"step": index + 1, "tool": step["tool"], **{key: result[key] for key in _KEPT if key in result}})
        where = f"step {index + 1} (`{step['tool']}`)"
        if "error" in result:
            stopped = f"{where} was refused, and nothing after it was tried"
            break
        made += 1
        if index == len(steps) - 1:
            break
        if result.get("refused"):
            stopped = f"{where} was made only in part"
        elif not waited_for():
            stopped = f"after {where} the table stopped waiting for you"
        elif result.get("script_ignored"):
            stopped = f"{where} went on the stack without its script, to be resolved by hand"
        elif (why := revealed(table, seat, before, since, _named(step.get("args")))) is not None:
            stopped = f"{where} {why}: decide the rest knowing that"
        if stopped:
            break
    return {"ok": True, "plan": {"steps": len(steps), "made": made, **({"stopped": stopped, "not_made": [s["tool"] for s in steps[len(results):]]} if stopped else {})},
            "results": results}
