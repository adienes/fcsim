"""A finding's fix written as table mutations: tried on a copy of the table before anybody is asked to accept it.

Most corrections are one or two changes the auditor can state exactly ("Zuko goes back to 25 life; the Orc Army back to
one counter"), and each cost a full session of the player at fault to type in. A finding may carry such a fix as
`fix_mutations`, in the vocabulary players use with `act`. Nothing here trusts it: the mutations are made on a copy of
the table, by the seat that would make them, and only a fix the table accepts whole is ever offered.
"""

from __future__ import annotations

import copy
import re

from ..table import Table
from ..table.model import Control

_HANDLE = re.compile(r"[cs]\d+")


def for_seat(table: Table, seat: int, value):
    """Mutations written with the auditor's handles (the public view's), as `seat` would write them with its own."""
    if isinstance(value, dict):
        return {key: for_seat(table, seat, item) for key, item in value.items()}
    if isinstance(value, list):
        return [for_seat(table, seat, item) for item in value]
    if isinstance(value, str) and _HANDLE.fullmatch(value):
        internal = table.handles[None].resolve(value[0], value)
        return table.handles[seat].of(value[0], internal) if internal is not None else value
    return value


def copy_of(table: Table) -> Table:
    """A table to try something on: the same game, journalled nowhere."""
    journal, table.on_event = table.on_event, None
    try:
        return copy.deepcopy(table)
    finally:
        table.on_event = journal


def dry_run(table: Table, seat: int, fixes: list[list[dict]]) -> tuple[Table, list[str | None]]:
    """Make each fix in turn, as `seat` correcting the table, on a copy. Returns the copy as it then stands and, for each
    fix, why the table refused it or None if it took it; a refused fix changes nothing, and the next is tried on what stands."""
    tried = copy_of(table)
    if tried.game.control.kind == "audit":
        tried.open_correction(seat, "a fix being tried")
    else:  # outside a game's audit (the scenario suite): the seat is simply handed the pen for a correction
        tried.game.control = Control("correction", [seat], {"finding": "a fix being tried", "resume": {}})
    problems = []
    for fix in fixes:
        result = tried.act(seat, "act", {"mutations": for_seat(table, seat, fix), "because": "a fix being tried"}) \
            if isinstance(fix, list) and fix else {"error": {"message": "it is not a list of mutations"}}
        problems.append(result["error"].get("message", "refused") if "error" in result else None)
    return tried, problems


def unmet(table: Table, after: dict) -> list[str]:
    """Which of a scenario's expectations of the corrected table do not hold. `after` may give `life` {player: n}, `zone`
    {card: zone}, `count` {player: {permanent: n}}, `counters` {card: {kind: n}} and `tapped` {card: bool}."""
    game, wrong = table.game, []
    seats = {seat.name: seat for seat in game.seats}
    named = lambda name: [o for o in game.objects.values() if o.name == name]  # noqa: E731
    for name, life in after.get("life", {}).items():
        if seats[name].life != life:
            wrong.append(f"{name} is at {seats[name].life} life, not {life}")
    for name, zone in after.get("zone", {}).items():
        if not any(o.zone == zone for o in named(name)):
            wrong.append(f"{name} is not in {zone}")
    for player, counts in after.get("count", {}).items():
        for name, count in counts.items():
            have = sum(1 for o in named(name) if o.zone == "battlefield" and o.controller == seats[player].index)
            if have != count:
                wrong.append(f"{player} controls {have} {name}, not {count}")
    for name, counters in after.get("counters", {}).items():
        if not any(all(o.counters.get(kind, 0) == n for kind, n in counters.items()) for o in named(name)):
            wrong.append(f"{name} does not have {counters}")
    for name, tapped in after.get("tapped", {}).items():
        if not any(o.tapped == tapped for o in named(name) if o.zone == "battlefield"):
            wrong.append(f"{name} is {'not ' if tapped else ''}tapped")
    return wrong
