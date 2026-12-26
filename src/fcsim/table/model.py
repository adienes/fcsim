"""Game state for the table: a virtual tabletop that knows zones and turns, and no card text."""

from __future__ import annotations

import pickle
import random
from collections.abc import Callable
from dataclasses import InitVar, asdict, dataclass, field
from typing import TypedDict

STEPS = ("untap", "upkeep", "draw", "main1", "begin_combat", "declare_attackers", "declare_blockers",
         "combat_damage", "end_combat", "main2", "end", "cleanup")
PUBLIC_ZONES = ("battlefield", "stack", "graveyard", "exile", "command")
HIDDEN_ZONES = ("library", "hand")
SEAT_ZONES = ("library", "hand", "graveyard", "exile", "command")


# 1: the rad counter trigger (rule 728.1) is the table's. 2: a permanent's hooks are one set, replaced when it is described
# again, and identical triggers queued together are one item with a count. 3: a trusted scripted trigger goes on the stack
# and resolves by itself. 4: a creature with lethal damage, or no toughness left, dies before anyone gets priority. 5: where a
# hook lists alternatives, they alone decide: the `event` beside them is not one more pattern that matches everything.
# 6: a script a player gave for one trigger that does nothing when it resolves is no resolution; they resolve it by hand.
# And a card is not moved to the stack by hand: it is cast, which the table now allows during a resolution. An additional
# combat phase comes after the phase it was made in, not after the step. A pool is left alone while its owner's effect keeps mana.
# In a game with an auditor, a player who has lost by a state-based action is removed by the driver, not by another player.
# 7: mana "kept" stays only while a permanent of its owner's speaks of unspent mana, and goes with the first step that ends after none does.
# 8: a commander goes to the command zone however it left play (rule 903.9), unless its owner says it stays.
# 9: the table resolves rad counters itself when it knows every card in that library, lands from the rest.
# 10: a permanent that leaves has its triggers matched before its hooks are dropped ("when this dies", sacrificed mid-resolution).
# A combat remembers who struck first, so the regular damage step follows even when no first striker is left.
# The auditor's stamp on a creature moves with the +1/+1 and -1/-1 counters put on or taken off after it was made.
# A spell cast face down enters face down, and a face-down object is nameless to the facts triggers are matched against. A card
# moved between hidden zones is known afterwards to those who knew it before, not to whoever moved it.
# A permanent's hooks follow it to a new controller.
# A player who concedes before keeping a hand is not waited for, and the game then begins with the first player still in it.
# A question asked as combat damage is dealt ends that step when it is answered; the pen does not go back to deal damage again.
# 11 and later: see `rules`, where each of these is a named rule with its version, and every later one is described.
MECHANICS = 29
Lookup = Callable[[str], dict | None]


NAMELESS = "a triggered ability"  # what an ability with no permanent or card to its name goes by on the stack, and wherever the journal names it


class TableError(ValueError):
    """A rejected call. The message tells an agent what was wrong and what to do instead."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

    def to_dict(self) -> dict:
        return {"error": {"code": self.code, "message": str(self)}}


def refuse(replaying: bool, code: str, message: str) -> None:
    """Refuse a call for something the table has learned to ask about since its first journals were written. A live
    call is stopped; a journal holds calls that were accepted once, so in a replay the same call is let by. This is
    the one place that difference is made: a check that must not stop an old journal raises through here."""
    if not replaying:
        raise TableError(code, message)


class Dice:
    """All randomness at the table. Live, it draws from a seeded generator and records each
    outcome; replaying, it returns the recorded outcomes, so a replay never depends on the
    generator being called in the same order."""

    def __init__(self, seed: int | None):
        self._rng = random.Random(seed)
        self.recorded: list = []
        self._replaying: list | None = None

    def begin(self, recorded: list | None = None) -> None:
        self.recorded = []
        self._replaying = list(recorded) if recorded is not None else None
        self._at_begin = self._rng.getstate()

    def rollback(self) -> None:
        """The call was rejected: it used no randomness, as it changed nothing else."""
        self._rng.setstate(self._at_begin)

    def _outcome(self, make):
        value = make()  # always drawn, so a replayed table's generator is where the original's was
        if self._replaying is not None:
            value = self._replaying.pop(0)
        self.recorded.append(value)
        return value

    def order(self, count: int) -> list[int]:
        """A random permutation of range(count)."""
        return self._outcome(lambda: self._rng.sample(range(count), count))

    def pick(self, count: int) -> int:
        return self._outcome(lambda: self._rng.randrange(count))


@dataclass
class Obj:
    """A card or token in some zone. `id` changes whenever the object could no longer be tracked
    at a real table (rule 400.7 zone changes, and shuffles); `uid` is the physical card and is
    only ever written to the full-information log."""
    id: int
    uid: int
    owner: int
    controller: int
    zone: str
    name: str
    token: dict | None = None
    type_line: str = ""        # carried for matching triggers and for display; the table never interprets it
    is_commander: bool = False
    tapped: bool = False
    face_down: bool = False
    transformed: bool = False
    phased_out: bool = False
    counters: dict[str, int] = field(default_factory=dict)
    damage: int = 0
    attached_to: int | None = None
    annotations: list[dict] = field(default_factory=list)
    entered_turn: int | None = None
    computed: dict | None = None                      # current power and toughness as the auditor last worked them out
    stays: bool = False                               # a commander its owner chose to leave in this zone (rule 903.9a is a "may")
    level: int | None = None                          # a Class's level, a designation and no counter (rule 716.2b); None is level 1 (716.2d)
    public: bool = False                              # everyone knows its face
    copying: dict | None = None                       # what it entered as a copy of (rule 707.2): {"name", "type_line"}, and a token's "token"
    known_by: set[int] = field(default_factory=set)   # seats that know its face while it is not public

    def face_known_to(self, viewer: int | None) -> bool:
        return self.public or viewer in self.known_by

    def addressable_by(self, viewer: int | None) -> bool:
        """Whether the viewer can point at this object: anything in a public zone, even face
        down, but in a hand or library only what the viewer can tell apart from the rest."""
        return self.zone in PUBLIC_ZONES or self.public or viewer in self.known_by


@dataclass
class StackItem:
    id: int
    kind: str                  # spell, activated or triggered
    controller: int
    source_name: str
    text: str
    source: int | None = None  # the permanent it came from, if it is still the same object
    obj: int | None = None     # the card on the stack, for a spell
    targets: list[dict] = field(default_factory=list)
    x: int | None = None
    modes: list[str] = field(default_factory=list)
    payment: str = ""
    auto_permanent: bool = False  # declared at cast: enters with nothing to decide, so no wake
    script: list | None = None    # a triggered ability the table resolves itself (see `scripts`)
    bound: dict = field(default_factory=dict)  # what "self" and "it" meant when it triggered, by uid
    given: bool = False           # the script is its controller's own, written for this one trigger, not a card's trusted one
    level: int | None = None      # a Class's level ability (rule 716.2a): the level its Class becomes as this resolves, with nothing for anyone to do


@dataclass
class Seat:
    index: int
    name: str
    life: int = 40
    counters: dict[str, int] = field(default_factory=dict)
    commander_damage: dict[str, int] = field(default_factory=dict)  # by commander name and owner
    commander_casts: dict[str, int] = field(default_factory=dict)
    status: str = "alive"      # alive, eliminated or conceded
    library: list[int] = field(default_factory=list)  # index 0 is the top
    hand: list[int] = field(default_factory=list)
    graveyard: list[int] = field(default_factory=list)  # index 0 is the top
    exile: list[int] = field(default_factory=list)
    command: list[int] = field(default_factory=list)
    mulligans: int = 0
    turns_taken: int = 0       # this seat's own turn count: the "round" a player means by "turn five"
    turn_began: int | None = None  # the table turn that was this seat's most recent own turn: rule 302.6 counts from when it began
    response_policy: str = "ask"   # ask, pass_unless_targeted or pass_always; private, and reset on the seat's own turn
    kept: bool = False
    drew_from_empty: bool = False
    pool: list = field(default_factory=list)  # floating mana: [color, until] each; until is step, end_of_combat, end_of_turn or kept
    holds_for_end_step: bool = False  # private: wants priority in the end step of the turn before its own
    failed_disputes: int = 0       # contests and disputes that went against this seat; at three it may raise no more
    yield_to: dict | None = None   # {"turn", "step"}: pass by itself until that step, while the stack stays empty


class Attack(TypedDict):
    """A declared attacker and what it attacks."""
    attacker: int
    target: dict               # {"seat": n} for a player, {"obj": id} for a planeswalker or a battle


class Block(TypedDict):
    """A declared blocker and the attacker it blocks."""
    blocker: int
    attacker: int


@dataclass
class Turn:
    number: int = 0
    active: int = 0
    step: str = "setup"
    remaining: list[str] = field(default_factory=list)
    passed: list[int] = field(default_factory=list)
    land_plays: int = 0
    extra_turns: list[int] = field(default_factory=list)
    attackers: list[Attack] = field(default_factory=list)
    blockers: list[Block] = field(default_factory=list)
    damage_steps: int = 0      # combat damage steps dealt this combat: a first-strike step makes two
    struck_first: list[int] = field(default_factory=list)  # who dealt damage in this combat's first-strike step, if it had one
    casts: dict = field(default_factory=dict)  # spells cast this turn, by seat: "your second spell each turn"
    draws: dict = field(default_factory=dict)  # cards drawn in this step, by seat: "except the first one they draw in each of their draw steps"


class Resume(TypedDict, total=False):
    """What the table does when an audit checkpoint is released."""
    do: str                    # one of RESUMES
    seat: int                  # give, grant: who was about to get priority
    kind: str                  # restore: the pen as it was held when the checkpoint was called
    seats: list[int]
    detail: dict


RESUMES = ("next_turn", "advance", "give", "grant", "restore")


def resume(do: str, seat: int | None = None, held: Control | None = None) -> Resume:
    """`give` hands `seat` priority; `grant` first puts waiting triggers on the stack; `advance` runs the turn on;
    `next_turn` begins the next one; `restore` gives the pen back as `held` had it."""
    if do not in RESUMES or (seat is None) != (do not in ("give", "grant")) or (held is None) != (do != "restore"):
        raise ValueError(f"not a way to resume: {do!r}, {seat!r}, {held!r}")
    return {"do": do, **({"seat": seat} if seat is not None else {}),
            **({"kind": held.kind, "seats": list(held.seats), "detail": dict(held.detail)} if held is not None else {})}


class Waiting(TypedDict, total=False):
    """A trigger waiting for its controller to put it on the stack or decline it."""
    id: int
    seat: int
    source: int | None         # the permanent whose ability it is, if one
    text: str
    count: int                 # how many times it triggered together
    causes: list[str]
    about: dict                # what a script's "it", "that_player" and "that_many" would stand for
    excepted: bool             # its pattern carried an exception, which the table therefore checked


Request = TypedDict("Request", {
    "id": int, "from": int, "prompt": str, "options": list | None,
    "waiting": list[int],      # the seats still to answer, in turn order
    "answers": dict,           # by seat number, as a string
    "status": str,             # pending or answered
    "return_to": dict,         # the pen as it was held when the question was asked: Control's fields
    "commander": int,          # the table's own question to a commander's owner (rule 903.9b): the card, which the answer "command zone" moves there
    "mana_cost": str,          # choosing "pay" spends this mana within the answer
    "then": str,               # continuation for a scripted resolution, a payment, or its optional draw
}, total=False)
Request.__doc__ = "A question an effect has some players answer, and the pen to give back when they have."


class Resolution(TypedDict):
    """The spell or ability its controller is carrying out by hand."""
    item: StackItem
    batches: int               # how many calls of `resolve` it has taken so far
    status: str                # open, or suspended while a question it asked is being answered


@dataclass
class Control:
    """Who holds the pen, and why. Exactly the seats listed may change the table.

    `detail` says what the pen is held for, and what it holds depends on the kind. It is built only by the
    constructors below, one for each kind, so that a kind's detail is spelled in one place; on disk and in views
    it is the plain dict it always was."""
    kind: str                  # setup, priority, resolution, triggers, request, turn_action, held_step, audit, correction, dispute, over
    seats: list[int] = field(default_factory=list)
    detail: dict = field(default_factory=dict)

    @property
    def action(self) -> str | None:
        """The turn-based action the pen is held for: declare_attackers, declare_blockers, combat_damage or discard."""
        return self.detail.get("action")

    @property
    def waits_for(self) -> str:
        """What the holder is to do, in the word a wake is opened with: the action for a turn action, else the kind."""
        return self.detail.get("action", self.kind)

    @classmethod
    def priority(cls, seat: int) -> Control:
        return cls("priority", [seat])

    @classmethod
    def resolution(cls, seat: int) -> Control:
        return cls("resolution", [seat])

    @classmethod
    def triggers(cls, seat: int, then: int, again: int | None = None) -> Control:
        """`seat` has triggers to put on the stack; `then` is who gets priority once everyone has. `again` is the player at
        whose pass they were found, who has priority again in place of `then` if any of them goes on the stack."""
        return cls("triggers", [seat], {"then": then, **({"again": again} if again is not None else {})})

    @classmethod
    def turn_action(cls, seats: list[int], action: str, waiting: list[int] | None = None) -> Control:
        """`waiting` is the defenders still to declare blockers after this one."""
        return cls("turn_action", list(seats), {"action": action, **({"waiting": waiting} if waiting is not None else {})})

    @classmethod
    def held_step(cls, seat: int, step: str, because: str) -> Control:
        return cls("held_step", [seat], {"step": step, "because": because})

    @classmethod
    def request(cls, seat: int, request_id: int) -> Control:
        return cls("request", [seat], {"request": request_id})

    @classmethod
    def audit(cls, how: Resume) -> Control:
        return cls("audit", [], {"resume": how})

    @classmethod
    def correction(cls, seat: int, finding: str, how: Resume, *, final: bool = False, of: dict | None = None) -> Control:
        """`of` names the findings the correction is for, where whoever opened it said (`Host.open_correction`)."""
        return cls("correction", [seat], {"finding": finding, "resume": how, **({"final": True} if final else {}), **({"of": of} if of else {})})

    @classmethod
    def dispute(cls, seat: int, finding: str, objection: str, how: Resume, *, of: dict | None = None) -> Control:
        return cls("dispute", [], {"seat": seat, "finding": finding, "objection": objection, "resume": how, **({"of": of} if of else {})})


@dataclass
class Game:
    seats: list[Seat]
    objects: dict[int, Obj] = field(default_factory=dict)
    battlefield: list[int] = field(default_factory=list)
    stack: list[StackItem] = field(default_factory=list)  # the last item is the top
    turn: Turn = field(default_factory=Turn)
    control: Control = field(default_factory=lambda: Control("setup"))
    resolution: Resolution | None = None  # the item resolving, its progress, and whether it is suspended
    requests: list[Request] = field(default_factory=list)
    pending_triggers: list[Waiting] = field(default_factory=list)
    ledger: list[dict] = field(default_factory=list)
    rulings: list[dict] = field(default_factory=list)
    designations: dict[str, int | str | None] = field(default_factory=dict)
    winner: int | None = None
    next_id: int = 1
    facts: list[dict] = field(default_factory=list)  # what has happened since triggers were last collected
    renamed: dict = field(default_factory=dict)  # an object's old id -> its next, so a stale handle can be told where its card went
    announcements: list[str] = field(default_factory=list)  # what the table did by itself, to tell everyone with the next event
    whispers: list[list] = field(default_factory=list)  # [seat, sentence] to tell one seat privately with the next event
    audit_pending: bool = False   # something auditable has happened since the last checkpoint was released
    gated: bool | str = False     # True: stop at every audit checkpoint and between turns; "turn": only between turns
    mechanics: int = 0            # which of the table's own rules apply: a journal replays under the rules it was played with
    lookup: InitVar[Lookup | None] = None  # what the table was told about cards, by name (`Card.table_facts`): no part of the state, but wherever the state goes

    def __post_init__(self, lookup: Lookup | None) -> None:
        self.lookup = lookup

    def card(self, name: str) -> dict:
        """What the table was told of the card of this name; empty where it was told nothing."""
        return (self.lookup(name) if self.lookup else None) or {}

    def new_id(self) -> int:
        self.next_id += 1
        return self.next_id - 1

    def copy(self) -> Game:
        """The whole game again, sharing nothing with this one: what a call is applied to, so that one refused halfway
        leaves the table as it was. Every live call makes one, and over a test suite that was most of the time spent:
        a round trip through pickle makes the same copy in a third of what `copy.deepcopy` takes. `lookup`, a function,
        is handed on as it is."""
        again = pickle.loads(pickle.dumps(self, protocol=pickle.HIGHEST_PROTOCOL))
        again.lookup = self.lookup
        return again

    def __getstate__(self) -> dict:
        """The game, and nothing that only goes with it for a while: the lookup, and what one call notes for its journal event (`triggers.doing`)."""
        return {key: value for key, value in self.__dict__.items() if key != "lookup" and not key.startswith("_")}

    def wait_for_trigger(self, seat: int, text: str, source: int | None = None, **more) -> Waiting:
        """Queue a trigger for its controller, who puts it on the stack or declines it before anyone gets priority."""
        waiting: Waiting = {"id": self.new_id(), "seat": seat, "source": source, "text": text, **more}
        self.pending_triggers.append(waiting)
        return waiting

    def ask(self, requester: int, seats: list[int], prompt: str, options: list | None) -> Request:
        """Record a question for `seats` to answer in that order, remembering whose pen it interrupts."""
        request: Request = {"id": self.new_id(), "from": requester, "prompt": prompt, "options": options, "waiting": list(seats), "answers": {},
                            "status": "pending", "return_to": {"kind": self.control.kind, "seats": list(self.control.seats),
                                                               "detail": dict(self.control.detail)}}
        self.requests.append(request)
        return request

    def alive(self) -> list[int]:
        return [seat.index for seat in self.seats if seat.status == "alive"]

    def turn_order_from(self, start: int) -> list[int]:
        """Living seats in turn order beginning with `start` (APNAP order when it is the active seat)."""
        count = len(self.seats)
        return [i % count for i in range(start, start + count) if self.seats[i % count].status == "alive"]

    def to_dict(self) -> dict:
        data = asdict(self)
        for obj in data["objects"].values():
            obj["known_by"] = sorted(obj["known_by"])
        return data
