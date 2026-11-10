"""A game, or its ending, that did not happen: the mark a person puts on it, and the journal as far as it is believed.

A journal records what the table accepted, and the table accepts what an auditor rules. Two recorded games were decided
by a ruling that was wrong: a drain applied at 3 charge counters that needs 8, a trigger queued a second time after it
had resolved. Nothing in such a journal says so: it replays, its report names a winner, and every count made from it
(a win for the deck, a round a seat "left in", a lesson about the card) is of something that did not happen.

The mark is `void.json` in the game's directory, written by a person (`fcsim game void`), never by a model:

    from      the number of the first event that is not to be believed, or null for the whole game
    because   why, in the person's words
    by, at    who marked it, and when
    turn, round, step    where that event stands, as the journal stamps it: kept for whoever reads the mark

What it means, for everything that reads a played game:

- **Void from an event.** The game is read as a game that stopped just before that event (`Believed.events`). What was
  played before it counts as it would in any stopped game: land drops, what was castable, open attacks, the cards seen,
  the swings. The turn the event falls in is cut short, as the last turn of a stopped game is. Nobody has won. Who had
  left before the event has left; a living player the table says has lost as the event comes (`Table.pending_losses`)
  is out too, since only the removal was still to come; whoever went out after it did not. A finding the journal put to
  its player at or after the event is no finding (`findings`). What the run cost, on the clock and in model time, was
  spent whatever the game is worth, and is told of the whole run and said to be.
- **Void as a whole.** Nothing of it is believed. A command that reads one game still shows it, under the mark; whatever
  adds games up, or studies them, leaves it out and says that it did.

The event a game is void from must stand: a line of play a rewind took back happened to nobody already. For such an
event every rewind that comes after it goes back no further than it, so the journal cut there replays as the game did.

A mark is for a game nobody will play on. The other remedy is the journal's own: `fcsim pod --resume GAME --rewind-to
EVENT` takes the game back to before the wrong ruling and plays on. A rewind that takes back the event a game is void
from has undone what the mark was for, and the mark is then no longer in force (`read`): the game is read whole again,
the line that was taken back counted by nobody, as after any rewind.
"""

from __future__ import annotations

import getpass
import json
from datetime import datetime
from pathlib import Path

from ..table import Table
from .gamedir import GameDirectory

FILE = "void.json"


def written(game_dir: str | Path) -> dict | None:
    """The mark as it lies in a game's directory, in force or not; None for a game that has none."""
    path = Path(game_dir) / FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def read(game_dir: str | Path) -> dict | None:
    """The mark in force on a game: None for a game that has none, and for one void from an event that a rewind has
    since taken back (see the module)."""
    mark = written(game_dir)
    if mark is None or mark["from"] is None:
        return mark
    return None if mark["from"] in Table.undone(GameDirectory.open(game_dir).events()) else mark


class Believed(GameDirectory):
    """A game's directory as whatever reads a played game sees it: its journal no further than it is believed (see the
    module). `void` is the mark, or None; `whole()` is the journal as it was written, which only the mark itself and the
    cost of the run are read from."""

    void: dict | None = None

    @classmethod
    def open(cls, path: str | Path) -> Believed:
        directory = super().open(path)
        directory.void = read(directory.path)
        return directory

    def whole(self) -> list[dict]:
        return super().events()

    @property
    def cut(self) -> int | None:
        """The event the game is void from, or None: for a game with no mark, and for one that is void as a whole."""
        return (self.void or {}).get("from")

    def events(self) -> list[dict]:
        events = super().events()
        return events if self.cut is None else events[:self.cut]

    def before_the_cut(self, record: dict) -> bool:
        """Whether something the driver wrote down beside the journal (a wake, an audit) is of the part that is believed:
        by the events it says it covers where it says, and else by its table turn."""
        if self.cut is None:
            return True
        if record.get("events"):
            return record["events"][-1] <= self.cut
        return record.get("table_turn", record.get("turn", 0)) < self.void["turn"]


def mark(game_dir: str | Path, *, because: str, from_event: int | None = None, by: str | None = None) -> dict:
    """Mark a game void, as a whole or from `from_event`, and return the mark. Refused without a reason, for an event
    the journal does not have, for the setup (which is the whole game), and for an event a rewind took back."""
    directory = GameDirectory.open(game_dir)
    events = directory.events()
    if not because.strip():
        raise ValueError("A game is marked void for a reason: say it with --because.")
    where = {}
    if from_event is not None:
        if not 1 <= from_event < len(events):
            raise ValueError(f"The journal of {directory.path.name} has events 0 to {len(events) - 1}, and event 0 is the setup: to void all of it, leave --from out.")
        if from_event in Table.undone(events):
            raise ValueError(f"Event {from_event} was taken back by a rewind: it happened to nobody already. Name an event that stands.")
        event = events[from_event]
        where = {"turn": event["turn"], "round": event.get("round"), "step": event["step"]}
    void = {"from": from_event, **where, "because": " ".join(because.split()), "by": by or getpass.getuser(), "at": f"{datetime.now():%Y-%m-%d %H:%M}"}
    directory.write(FILE, void)
    return void


def lift(game_dir: str | Path) -> dict | None:
    """Take the mark off a game: the mark that was there, or None if there was none."""
    void, path = written(game_dir), Path(game_dir) / FILE
    if void is not None:
        path.unlink()
    return void


def where(void: dict) -> str:
    """The event a game is void from, as a reader finds it: "event 1885 (round 9, table turn 33)"."""
    at = ", ".join([*([f"round {void['round']}"] if void.get("round") else []), f"table turn {void['turn']}"])
    return f"event {void['from']} ({at})"


def said(void: dict | None) -> list[str]:
    """What a command that shows one game says first of a game that is marked, a line: none for a game with no mark."""
    if void is None:
        return []
    marked = f"marked by {void['by']}, {void['at']}"
    if void["from"] is None:
        return [f"VOID  Nothing of this game is to be believed: {void['because']} ({marked}). It is shown as its journal has it, and is in no total."]
    return [f"VOID from {where(void)}: {void['because']} ({marked}). What is told here is the game up to that event, read as a game that stopped "
            "there; what the journal holds after it is not believed."]


def in_a_row(void: dict | None) -> str:
    """The mark in a few words, for a game's row in a list of games; nothing for a game with no mark."""
    if void is None:
        return ""
    return "VOID" if void["from"] is None else f"VOID from {where(void)}"
