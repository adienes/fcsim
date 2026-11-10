"""A sitting: one game being played at one table, as every piece of the driver sees it.

The driver is four pieces that work on the same game: the scheduler that decides who is asked what, the questions asked
without tools, the audits and what follows from them, and the sessions in which a seat plays. What they share is here and
nothing else is: the table, who sits where and who plays each role, what each seat has been told so far, and the report
the game leaves. None of it is a decision; each piece keeps its own state.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..agents import Roles
from ..cards import CardDatabase
from ..rules import RulesReference
from ..table import Table
from . import briefing as brief
from . import manual, moments
from .gamedir import GameDirectory


@dataclass
class Sitting:
    directory: GameDirectory
    table: Table
    names: list[str]
    decks: list                              # a resolved deck for each seat; None for a seat nobody plays
    roles: Roles
    database: CardDatabase
    rules: RulesReference | None = None
    echo: object = print                     # where the driver says what it is doing
    earlier: dict | None = None              # a resumed game's report so far
    audit_every: str = "turn"                # "turn", or "checkpoint" for an audit every time the pen moves after an action
    primers: list[str] = field(default_factory=list)
    generic: str = ""                        # the guide every pilot reads
    passive: frozenset[int] = frozenset()    # seats nobody plays: the driver passes for them, and no model is asked for them
    context: str = ""                        # what kind of game this is, for the auditor and the judge
    told: str = ""                           # said to every seat that is played, about this game

    def __post_init__(self) -> None:
        self.count, self.seed = len(self.names), self.table.config["seed"]
        self.primers = self.primers or [""] * self.count
        self.context = self.context or f"A {self.count}-player Commander game. Seats, in turn order: " \
            + ", ".join(f"{name} (seat {i})" for i, name in enumerate(self.names)) + "."
        self.systems = [None if seat in self.passive else
                        manual.system_prompt(seat, self.names, self.decks, self.primers, self.generic, self.database, told=self.told)
                        for seat in range(self.count)]
        # Each seat's place in the log, so a wake can say what happened since its last one. After a
        # resume the players start from their notes and the board, not from the whole history again.
        self.seen = [len(self.table.events) if self.earlier is not None else 0] * self.count
        before = self.earlier or {}
        self.report: dict = {"directory": str(self.directory.path), "seed": self.seed, "seats": self.names, "stopped": None,
                             **{key: list(before.get(key, [])) for key in ("rulings", "talk", "triage", "refreshes", "wakes", "audits")},
                             "spared": dict(before.get("spared", {})),  # questions not asked, by the reason (`Questions.spared`)
                             "earlier_usage": [*before.get("earlier_usage", []), *([before["usage"]] if before.get("usage") else [])]}

    def holds_pen(self, seat: int) -> bool:
        return not self.table.awaiting_audit and seat in self.table.game.control.seats

    def when(self) -> str:
        return moments.when(self.table, self.names)

    def hand_facts(self, seat: int) -> str:
        return brief.hand_facts(self.table, self.database, self.decks[seat], seat)

    def reference(self, seat: int, view: dict | None = None) -> list[str]:
        return brief.reference(self.table, self.database, seat, view)

    def shown(self, seat: int) -> set[str]:
        return brief.shown(self.table, self.database, seat)

    def briefing(self, seat: int, *, known: set[str] | None = None) -> str:
        return brief.briefing(self.table, self.database, self.names, seat, known=known)

    def news(self, seat: int) -> str:
        return brief.news(self.table, seat, self.seen[seat])
