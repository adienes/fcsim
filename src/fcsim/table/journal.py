"""Reading a journal back: a table rebuilt from its configuration and its events, whole or one event at a time.

Every accepted call is an event with its handles resolved and its random outcomes, so the events replay to the same
game under the rules version it was played with. `replay` rebuilds the table; `moments` walks the journal one event
that stands at a time, with the table as it stood, which is how anything that counts or retells a game reads it;
`standing` and `undone` say which events a later rewind took back.

`Journal` is part of `Table` (`table.Table`), whose constructor and calls it replays.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from .model import TableError

if TYPE_CHECKING:
    from .table import Table


class Journal:
    @staticmethod
    def undone(events: list[dict]) -> set[int]:
        """The numbers of the events a later rewind took back. The abandoned line stays in the journal,
        which must replay as it was played, and nobody counts it: not the auditor, not the scores."""
        gone: set[int] = set()
        for index, event in enumerate(events):
            if event["tool"] == "rewind":
                gone.update(range(event["args"]["to"] + 1, index))
        return gone

    @classmethod
    def standing(cls, events: list[dict]) -> list[dict]:
        """The events of a journal that stand: all but the lines a later rewind took back. A rewind itself stands."""
        gone = cls.undone(events)
        return [event for event in events if event["n"] not in gone]

    @classmethod
    def moments(cls, config: dict, events: list[dict], *, card_lookup=None) -> Iterator[Moment]:
        """Replay a journal one event that stands at a time: the one way to read what happened in a game together
        with the state it happened in.

            for moment in Table.moments(config, events, card_lookup=lookup):
                before = moment.table.game.seats[0].life      # the table as it stood when the event happened
                after = moment.after().game.seats[0].life     # the same game, with the event applied

        Events a later rewind took back are replayed, since the journal must be, and never shown. A rewind is shown
        with the table it went back to as its `table`, not the abandoned line it left: before a rewind the replayed
        table still holds the life totals, hands and battlefield of plays that were taken back, and a reader that
        looked there counted them. The setup event is not shown: there is no table before it."""
        for stands, moment in cls._history(cls._begun(config, events, card_lookup), events):
            if stands:
                yield moment
            moment.after()

    @classmethod
    def _begun(cls, config: dict, events: list[dict], card_lookup) -> Table:
        if not events or events[0]["tool"] != "setup":
            raise TableError("bad_log", "An event log starts with the setup event.")
        table = cls(config["seats"], seed=config["seed"], first=config["first"], gated=config.get("gated", False),
                    card_lookup=card_lookup, mechanics=config.get("mechanics", 0), _setup_random=events[0]["random"])
        table._replaying = True
        return table

    @classmethod
    def _history(cls, table: Table, events: list[dict]) -> Iterator[tuple[bool, Moment]]:
        """Every event after the setup with whether it stands, the caller applying each (`Moment.after`) before asking for the next.
        A table is kept as the replay passes each event a later rewind goes back to. Playing the journal again from its start for
        every rewind, and for every rewind within that, took a hundred thousand calls over a journal of 269 events."""
        gone, returned_to = cls.undone(events), {event["args"]["to"] for event in events if event["tool"] == "rewind"}
        kept: dict[int, Table] = {}   # the table as it stood after each event a rewind goes back to
        for event in events:
            if event["tool"] != "setup":
                past = kept[event["args"]["to"]] if event["tool"] == "rewind" else None
                yield event["n"] not in gone, Moment(event, past or table, table, past)
            if event["n"] in returned_to:
                kept[event["n"]] = table.duplicate()
        table._replaying = False

    def _replay_one(self, event: dict, past: Table | None) -> None:
        if event["tool"] == "patch":
            self.patch(event["args"]["mutations"], event["args"]["because"], _recorded=event["random"])
        elif event["tool"] == "rewind":
            self.rewind(event["args"]["to"], event["args"]["because"], _recorded=event["random"], _past=past)
        else:
            self._execute(event["seat"], event["tool"], event["args"], event["random"])

    @classmethod
    def replay(cls, config: dict, events: list[dict], *, card_lookup=None, before=None) -> Table:
        """Rebuild a table from its configuration and event log. `before(table, event)` is called ahead of each
        event that stands, with the table as `moments` gives it; a reader is better served by `moments` itself."""
        table = cls._begun(config, events, card_lookup)
        for stands, moment in cls._history(table, events):
            if stands and before is not None:
                before(moment.table, moment.event)
            moment.after()
        return table


class Moment:
    """One event of a journal and the table around it (see `Table.moments`). `table` is the table as it stood when
    the event happened; `after()` applies the event and returns the table as it stood then. Both are the replay's own
    table, not copies: read what you need from `table` before you call `after`."""

    def __init__(self, event: dict, table: Table, replayed: Table, past: Table | None):
        self.event, self.table, self._replayed, self._past, self._applied = event, table, replayed, past, False

    def after(self) -> Table:
        if not self._applied:
            self._applied = True
            self._replayed._replay_one(self.event, self._past)
            self.table = self._replayed
        return self._replayed
