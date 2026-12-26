"""A game's directory: everything needed to read, replay or resume it, written as the game goes."""

from __future__ import annotations

import itertools
import re
from datetime import datetime
from pathlib import Path

from .. import files
from ..cards import CardDatabase
from ..cards.model import Card
from ..files import add_line, read_json, read_lines, write_json, write_whole
from ..rules import RulesError, RulesReference
from ..table import Table


def slug(label: str) -> str:
    """What was played, as a directory of games is named by it: no more of a long label than tells it from the others."""
    return files.slug(label)[:40]


def _plain_pass(event: dict) -> bool:
    """A pass with nothing else in it. One that also carries what the table did by itself (a scripted trigger
    going on the stack or resolving) is told in full."""
    return event["tool"] == "pass_priority" and not event["lints"] and len(event["public"]) <= 1


def _passer(event: dict) -> str:
    """Who passed, and until when if they said: "Wilhelt (until end)"."""
    text = " ".join(event["public"])
    until = re.search(r"keep passing until the (\w+) step", text)
    return text.split(" passes priority")[0] + (f" (until {until[1]})" if until else "")


def table_lookup(database: CardDatabase):
    """The lookup a live table is given: what the card data says of each card today, as `Card.table_facts` puts it."""
    def lookup(name: str) -> dict | None:
        card = database.find(name)
        return card and card.table_facts()
    return lookup


class GameDirectory:
    """The event journal is appended at every commit, so an interrupted game loses nothing the
    table accepted. Snapshots and reports are replaced whole (`files`)."""

    def __init__(self, root: str | Path, label: str, seed: int):
        """A new directory, named by the second it is made in, what is played and the seed. A second game of the same
        name in the same second (a scripted one takes less) is numbered after the time; the seed stays last."""
        when, rest = f"{datetime.now():%Y-%m-%d_%H%M%S}", f"{slug(label)}_{seed % 10000:04d}"
        for number in itertools.count(1):
            self.path = Path(root) / (f"{when}_{rest}" if number == 1 else f"{when}-{number}_{rest}")
            try:
                (self.path / "decks").mkdir(parents=True)
                break
            except FileExistsError:
                continue

    @classmethod
    def open(cls, path: str | Path) -> GameDirectory:
        """An existing game, to read it or to play on from where it stopped."""
        directory = cls.__new__(cls)
        directory.path = Path(path)
        if not (directory.path / "events.jsonl").is_file() or not (directory.path / "config.json").is_file():
            raise ValueError(f"{path} is not a game directory: it has no events.jsonl and config.json.")
        return directory

    @property
    def names(self) -> list[str]:
        """The players' names, by seat."""
        return [seat["name"] for seat in self.read("config.json")["table"]["seats"]]

    def read(self, name: str):
        return read_json(self.path / name)

    def lines(self, name: str) -> list[dict]:
        """The records of one of the game's .jsonl files, in order; none if the game has no such file yet."""
        return read_lines(self.path / name)

    def events(self) -> list[dict]:
        """The journal, with every event in its place, or an error. An event is numbered by its place, so the numbers show
        whether one is missing. One that a kill cut short is not: it was the last thing written, the game is taken up from
        the event before it, and the next event has its number. Any other that is missing was part of the game, and what
        is replayed without it is another game, which may well go on for a while before anything stops fitting."""
        events = self.lines("events.jsonl")
        for place, event in enumerate(events):
            if event["n"] != place:
                raise ValueError(f"{self.path / 'events.jsonl'} is damaged: event {event['n']} stands where event {place} should. "
                                 "A game cannot be read, replayed or resumed past an event its journal has lost.")
        return events

    def write(self, name: str, content: str | dict | list) -> None:
        (write_whole if isinstance(content, str) else write_json)(self.path / name, content)

    def append(self, name: str, record: dict) -> None:
        add_line(self.path / name, record)

    def journal(self, event: dict) -> None:
        """One committed event: the authoritative record, and the readable log beside it. The record
        keeps every pass of priority, because a replay needs them; the log, which is for reading, tells
        a run of passes in one line. Three quarters of the third pod's log was "passes priority"."""
        self.append("events.jsonl", event)
        passes = getattr(self, "_passes", [])
        if _plain_pass(event) and (not passes or passes[-1]["turn"] == event["turn"]):
            self._passes = [*passes, event]
            return
        if not event["public"] and not event["lints"]:
            return  # the table's own silent bookkeeping (a checkpoint, a release) does not break a run of passes
        self.flush_log()
        if _plain_pass(event):
            self._passes = [event]
        elif event["public"] or event["lints"]:
            with (self.path / "log.md").open("a", encoding="utf-8") as out:
                out.write(f"- `{event['n']}` turn {event['turn']} {event['step']}: " + " ".join(event["public"]) + "\n")
                out.writelines(f"  - table warning: {lint}\n" for lint in event["lints"])

    def flush_log(self) -> None:
        """Write the run of passes held back so far. Call it when a game stops."""
        passes, self._passes = getattr(self, "_passes", []), []
        if not passes:
            return
        who = list(dict.fromkeys(_passer(e) for e in passes))
        steps = list(dict.fromkeys(e["step"] for e in passes))
        numbers = f"{passes[0]['n']}" + (f"-{passes[-1]['n']}" if len(passes) > 1 else "")
        with (self.path / "log.md").open("a", encoding="utf-8") as out:
            out.write(f"- `{numbers}` turn {passes[0]['turn']} {steps[0]}" + (f" to {steps[-1]}" if len(steps) > 1 else "")
                      + f": {', '.join(who)} passed priority" + (f" ({len(passes)} passes)" if len(passes) > len(who) else "") + ".\n")

    def pin_cards(self, names: set[str], database: CardDatabase) -> None:
        """Oracle text and rulings as they were on the day, so the game stays readable after errata."""
        cards = {}
        for name in sorted(names):
            card = database.find(name)
            if card is not None:
                cards[name] = {**card.to_dict(), "rulings": database.rulings(card)}
        self.write("cards.json", cards)

    def card_lookup(self, fallback=None):
        """What the table was told about each card when this game was played, from the pinned copy.
        A replay must hand the table the same: triggers are queued by card type, so without it the
        rebuilt game takes another path and the journal stops fitting. `fallback` is a lookup asked
        about a name the game never pinned (a card made up by an effect, a game older than the pins)."""
        if not (self.path / "cards.json").is_file():
            return fallback
        cards = {name: Card.from_dict({k: v for k, v in data.items() if k != "rulings"}) for name, data in self.read("cards.json").items()}
        return lambda name: cards[name].table_facts() if name in cards else fallback(name) if fallback else None

    def replay(self, see=None) -> Table:
        """The game's table as its journal leaves it, rebuilt with the cards as the game pinned them. On the way
        `see(table, event)` is given each event that stands with the table as it stood when the event happened: the
        one way anything that counts or retells a game walks its journal (`Table.moments`). A line of play a rewind
        took back is never shown, and the rewind is shown from the table it went back to: the life totals, hands and
        battlefield of plays that were taken back happened to nobody."""
        return Table.replay(self.read("config.json")["table"], self.events(), card_lookup=self.card_lookup(), before=see)

    def pin_rules(self, rules: RulesReference | None) -> None:
        if rules is not None:
            try:
                rules.export_snapshot(self.path / "rules")
            except (RulesError, OSError):
                pass  # the game does not depend on it
