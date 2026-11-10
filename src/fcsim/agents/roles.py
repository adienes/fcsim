"""Who is asked what: one table of the roles a game has, and the runner that plays each.

A game asks models in six roles. Four of them stand in for another unless they are given a runner of their own, which is
how a game runs when nothing is said: the questions asked without tools go to the seat's own runner, the judge is the
auditor with the judge's brief. The table is what config.json records, so that a game's record says the model and the
effort behind every kind of answer in it.

    seat         a seat's own wakes: its turns, its responses, its blocks, its corrections
    bookkeeping  a seat's wakes that carry something out and decide little (see BOOKKEEPING); stands in: seat
    triage       a seat's questions without tools: respond or pass, a window, a trigger, table talk; stands in: seat
    auditor      the audit of each stretch of play, and the hooks it writes
    judge        the ruling on a contested finding; stands in: auditor
    refresh      power and toughness worked out again before blocks; stands in: auditor
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .factory import make_runner
from .runner import Budget, Reply, Runner, RunnerError

STANDS_IN = {"bookkeeping": "seat", "triage": "seat", "judge": "auditor", "refresh": "auditor"}  # role -> the role that plays it when it has no runner
PER_SEAT = ("seat", "bookkeeping", "triage")
# The kinds of wake in which a seat carries out what is already decided: its triggers go on the stack, its spell resolves,
# the table's combat damage is dealt, a step the table handed it is performed.
BOOKKEEPING = frozenset({"triggers", "resolution", "combat_damage", "held_step"})


class Nobody:
    """Stands where a runner would, in a role nothing is asked of: a seat nobody plays, the auditor where nothing is
    audited. Being asked is a bug in the driver, and is said as one."""
    backend, model, effort = "none", None, None

    def __init__(self) -> None:
        self.budget = Budget(max_calls=0, max_cost_usd=None)

    def ask(self, *_, **__) -> Reply:
        raise RunnerError("A role nobody plays was asked something: the driver should never have asked.")


@dataclass(frozen=True)
class Role:
    """What plays a role: a backend, a model and a reasoning effort. None leaves a choice to the backend's default."""
    backend: str = "claude"
    model: str | None = None
    effort: str | None = None

    def runner(self, budget: Budget, **options) -> Runner:
        return make_runner(self.backend, model=self.model, effort=self.effort, budget=budget, **options)


@dataclass
class Roles:
    """The runners of one game, by role. A role in PER_SEAT has one runner for each seat; the others have one."""
    seats: list[Runner]
    auditor: Runner
    bookkeeping: list[Runner] | None = None
    triage: list[Runner] | None = None
    judge: Runner | None = None
    refresh: Runner | None = None
    notes: dict[str, str] = field(default_factory=dict)  # by role, what a runner cannot say of itself: why it is the one

    @classmethod
    def build(cls, table: dict[str, Role | list[Role]], seats: int, budget: Budget, *, notes: dict[str, str] | None = None, **options) -> Roles:
        """Runners made from a table of role -> Role (or, for a role in PER_SEAT, a Role for each seat), all on one budget.
        `seat` and `auditor` must be there; a role left out is played by the one it stands in for. `options` go to the
        runners that play a seat's wakes (a timeout long enough for a turn)."""
        def made(name: str):
            given = table.get(name)
            if given is None:
                return None
            more = options if name in ("seat", "bookkeeping") else {}
            if name in PER_SEAT:
                return [role.runner(budget, **more) for role in (given if isinstance(given, list) else [given] * seats)]
            return given.runner(budget)
        return cls(seats=made("seat"), auditor=made("auditor"), bookkeeping=made("bookkeeping"), triage=made("triage"), judge=made("judge"),
                   refresh=made("refresh"), notes=dict(notes or {}))

    def of(self, role: str, seat: int | None = None) -> Runner:
        """The runner that plays this role (for this seat, if the role is a seat's), standing in where it must."""
        given = getattr(self, "seats" if role == "seat" else role)
        if given is None:
            return self.of(STANDS_IN[role], seat)
        return given[seat] if role in PER_SEAT else given

    def wake(self, seat: int, kind: str) -> Runner:
        """The runner for a wake of this kind."""
        return self.of("bookkeeping" if kind in BOOKKEEPING else "seat", seat)

    def seated(self, order: list[int]) -> Roles:
        """The same roles with the seats in another order: seat i is played by what played `order[i]`."""
        def moved(runners):
            return None if runners is None else [runners[i] for i in order]
        return Roles(moved(self.seats), self.auditor, moved(self.bookkeeping), moved(self.triage), self.judge, self.refresh, dict(self.notes))

    def record(self) -> dict:
        """The table as config.json keeps it: backend, model and effort for every role, and a note where one stands in."""
        def told(runner) -> dict:
            return {"backend": getattr(runner, "backend", "custom"), "model": getattr(runner, "model", None), "effort": getattr(runner, "effort", None)}
        count = range(len(self.seats))
        found = {"seats": [told(r) for r in self.seats], "bookkeeping": [told(self.of("bookkeeping", s)) for s in count],
                 "triage": [told(self.of("triage", s)) for s in count], "auditor": told(self.auditor), "judge": told(self.of("judge")),
                 "refresh": told(self.of("refresh"))}
        standing = {role: f"the {other}'s runner" for role, other in STANDS_IN.items() if getattr(self, role) is None}
        return {**found, "notes": {**standing, **{role: note for role, note in self.notes.items() if note}}}
