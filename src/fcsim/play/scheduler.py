"""The scheduler: who the table is waiting for, and what can be done about it without opening a session.

`settle` does everything that needs no player's full attention: it passes for a seat with nothing to respond to, acts
for a seat nobody plays, asks the seats concerned whether they respond or act, has waiting triggers answered with one
question, deals combat damage the table worked out, and stops where a session, an audit or a ruling is needed, saying
which. It is simple on purpose, and knows no card.
"""

from __future__ import annotations

import re

from ..table import Table
from ..table.ops import _named as ops_named
from .auditflow import AuditFlow
from .questions import Questions
from .sitting import Sitting

# What the driver does for a seat that is waited for and will not, or cannot, decide: the call that moves the game on.
_DEFAULTS = {"priority": "pass_priority", "mulligan": "keep", "declare_attackers": "declare_attackers",
             "declare_blockers": "declare_blockers", "combat_damage": "combat_damage", "discard": "finish_step",
             "held_step": "finish_step", "resolution": "finish_resolution", "correction": "finish_step"}


class Scheduler:
    def __init__(self, sitting: Sitting, questions: Questions, audits: AuditFlow, cycles: int, *, refresh_before_blocks: bool = True,
                 ask_about_triggers: bool = True) -> None:
        self.sitting, self.questions, self.audits = sitting, questions, audits
        self.refresh_before_blocks, self.ask_about_triggers = refresh_before_blocks, ask_about_triggers
        # A game's length is counted in rounds, each living player's own turns, so that eliminations do
        # not shorten it. On a resume the turn in progress (or just begun) is the first of the new rounds.
        game = sitting.table.game
        self.last_round = (game.seats[game.turn.active].turns_taken - 1 if sitting.earlier is not None else 0) + cycles
        self.decisions: dict = {}  # who said they will respond to the stack as it currently stands
        self.windows: dict = {}    # (table turn, step) -> the seats that said they would act in that empty-stack window
        self.nudged: dict[tuple[int, int], int] = {}  # (table turn, seat): times it was asked despite its policy, in someone's big turn
        self.greeted: set[int] = set()  # permanents whose controller has had its chance to see to them on someone else's turn
        self.arrived: dict[int, list[str]] = {}  # per seat, the permanents it is about to be woken to see to
        self.cleared = -1  # how long the journal was when the turn so far was last audited because a player stood to lose

    def losing(self) -> list[tuple[int, str]]:
        """The living seats the rules say have lost, each with why."""
        return must_lose(self.sitting.table)


    def big_turn(self, seat: int) -> bool:
        """Whether to ask a seat whose standing policy says not to: another player has cast three or more spells this turn,
        and this seat holds an answer it could cast. At most twice in a turn. A policy set at the end of one's own turn
        cannot foresee a combo turn, and the answer held for "a real threat" goes unused through it."""
        game = self.sitting.table.game
        if game.turn.active == seat or game.turn.casts.get(game.turn.active, 0) < 3 or self.nudged.get((game.turn.number, seat), 0) >= 2:
            return False
        if not self.questions.instants(seat):
            return False
        self.nudged[(game.turn.number, seat)] = self.nudged.get((game.turn.number, seat), 0) + 1
        self.questions.overridden.add(seat)
        return True

    def played_out(self) -> bool:
        """Whether only seats nobody plays have turns left to take: a goldfish's last turn is nobody's to wait for."""
        game = self.sitting.table.game
        return game.turn.active in self.sitting.passive and all(s.turns_taken >= self.last_round for s in game.seats
                                                         if s.index not in self.sitting.passive and s.status == "alive")

    def settle(self, me: int | None = None) -> str:
        """Do everything that needs no full wake: release mid-turn checkpoints, pass for seats with
        nothing to respond to, ask the rest whether they respond. Returns why it stopped: "over",
        "stuck", "audit" (the table waits for one), "wake" (some seat must decide), or "yours" when
        called from inside seat `me`'s wake and the pen has come back to it."""
        while True:
            self.audits.rehook()
            game = self.sitting.table.game
            if game.control.kind == "over" or game.seats[game.turn.active].turns_taken > self.last_round or self.played_out():
                return "over"
            lost = must_lose(self.sitting.table)
            if lost and me is not None:
                return "wake"  # end this wake first: correcting the table kills open wakes
            if lost and self.sitting.audit_every == "turn" and game.control.kind == "priority" and self.cleared != len(self.sitting.table.events):
                return "loss"  # nothing brings a player back: what led here is audited, and corrected if need be, first
            if lost:
                # Losing the game is a state-based action the table can see for itself, and nobody
                # should receive priority first (rule 704.3). In the first real game two players sat
                # at -1 life while priority went round.
                self.sitting.table.patch([{"op": "eliminate", "seat": seat, "reason": reason} for seat, reason in lost],
                            "state-based action: " + "; ".join(f"{self.sitting.names[seat]} loses ({reason})" for seat, reason in lost))
                continue
            if self.sitting.table.awaiting_audit:
                # By default a turn is audited whole, before the next one begins: that is when its
                # hooks must exist. Checkpoints inside the turn are released at once.
                if self.sitting.audit_every == "checkpoint" or game.control.detail["resume"]["do"] == "next_turn":
                    return "audit"
                self.sitting.table.release()
                continue
            if game.control.kind == "dispute":
                return "dispute"  # only after a resume: a ruling normally follows the contest at once
            expected = self.sitting.table.expected()
            if not expected:
                return "stuck"
            seat, kind = expected[0]
            if seat in self.sitting.passive:
                if default_action(self.sitting.table, seat) is None:
                    return "stuck"
                continue
            quiet_step = seat == game.turn.active and game.turn.step in ("upkeep", "draw")
            if kind == "priority" and not game.stack and seat != game.turn.active:
                # An empty stack on someone else's turn. Usually there is nothing to do and the driver
                # passes; at the moments that matter the seats that could act are asked first, together.
                key = (game.turn.number, game.turn.step)
                if key not in self.windows:
                    waiting = [s for s in game.turn_order_from(seat) if s not in game.turn.passed]
                    situation = {s: _window(self.sitting.table, s) for s in waiting}
                    asked = [s for s in waiting if situation[s] and s != me and s not in self.sitting.passive]
                    self.windows.clear()
                    self.windows[key] = (self.questions.window(asked, next(situation[s] for s in asked)) if asked else set()) | ({me} if situation.get(me) else set())
                if seat in self.windows[key]:
                    if seat != me:
                        return "wake"  # its wake takes it off the list: if it passes after all, the window is over for it
                    self.windows[key].discard(seat)
                    return "yours"
            if kind == "priority" and not game.stack and seat != game.turn.active:
                # A permanent of theirs has arrived on somebody else's turn (a flash creature, a token maker): the driver
                # is about to pass for them, and its "when this enters" would wait for the audit. In the fifth pod
                # Aang, Swift Savior came in during an attack and its controller never got to stack the trigger.
                arrived = [o for o in (game.objects[i] for i in game.battlefield) if o.controller == seat and o.id not in self.greeted
                           and o.entered_turn == game.turn.number and o.token is None
                           and not any(e.get("source") == o.id for e in game.ledger) and not self.audits.owes_no_hooks(o)]
                if arrived and me is not None and seat != me:
                    # Another seat's wake ends here, and the main loop meets this again. Counting the permanent as seen to now
                    # is how Orcish Bowmasters, flashed in during an attack, lost its enters trigger: the loop then passed for
                    # its controller, who had been "greeted" while somebody else's wake was being wound up.
                    return "wake"
                self.greeted.update(o.id for o in game.objects.values() if o.controller == seat and o.zone == "battlefield")
                if arrived:
                    self.arrived[seat] = [o.name for o in arrived]
                    return "wake" if seat != me else "yours"
            if kind == "priority" and not game.stack and (quiet_step or seat != game.turn.active):
                # Nothing to respond to on someone else's turn; and nothing waiting in one's own
                # upkeep or draw step, or the table would be asking for a trigger, not priority. That
                # holds for the seat whose wake this is too: in the second real game the last player
                # to keep was told it had priority, in its upkeep, and played a land there.
                self.sitting.table.act(seat, "pass_priority")
                continue
            if kind == "combat_damage" and _plain_combat(self.sitting.table):
                # Nothing has happened since the attack that could change how damage is dealt, and the sums
                # are the table's: no session is opened for the attacker to say yes to them, and one that is
                # open is not asked to.
                if "error" not in self.sitting.table.act(seat, "combat_damage", {"as_proposed": True}):
                    continue
            if seat == me:
                return "yours"
            if kind in ("priority", "declare_blockers") and _cannot_act(self.sitting.table, seat, kind):
                self.sitting.table.act(seat, _DEFAULTS[kind])  # an empty hand and nothing untapped; or nothing that could block
                continue
            if kind == "triggers" and seat != me and self.ask_about_triggers and self.questions.waiting_triggers(seat):
                continue
            if kind == "declare_blockers" and self.refresh_before_blocks and self.audits.numbers_stale():
                if me is not None:
                    return "wake"  # the attacker's wake is over either way: somebody has to choose blocks
                self.audits.refresh()
                continue
            if kind == "priority" and game.stack:
                # A chance to respond. Ask everyone still to act at once, except those who have
                # already said they will let the top item resolve, or have a standing "pass for me".
                signature, top = tuple(item.id for item in game.stack), game.stack[-1].id
                if self.decisions.get("stack") != signature:
                    self.decisions.clear()
                    self.decisions.update(stack=signature, respond=set())
                waiting = [s for s in game.turn_order_from(seat) if s not in game.turn.passed and s != me]
                asked = [s for s in waiting if s not in self.decisions["respond"] and top not in self.questions.waived[s] and s not in self.sitting.passive
                         and (_wants_asking(self.sitting.table, s) or self.big_turn(s))]
                if asked:
                    self.decisions["respond"] |= {s for s, responds in self.questions.triage(asked).items() if responds}
                if seat not in self.decisions["respond"]:
                    self.sitting.table.act(seat, "pass_priority")
                    self.sitting.seen[seat] = len(self.sitting.table.events)
                    continue
            return "wake"


def must_lose(table: Table) -> list[tuple[int, str]]:
    """Living seats that the rules say have lost, unless the ledger holds their loss (a "can't lose" effect)."""
    game, lost = table.game, []
    held = {e.get("seat") for e in game.ledger if e.get("kind") == "hold" and e.get("step") == "loss"}
    for seat in game.seats:
        if seat.status != "alive" or seat.index in held:
            continue
        lethal = next((f"21 or more commander damage from {source}" for source, n in seat.commander_damage.items() if n >= 21), None)
        reason = f"{seat.life} life, rule 704.5a" if seat.life <= 0 else \
            f"{seat.counters['poison']} poison counters, rule 704.5c" if seat.counters.get("poison", 0) >= 10 else \
            "drew from an empty library, rule 704.5b" if seat.drew_from_empty else lethal
        if reason:
            lost.append((seat.index, reason))
    return lost


def _plain_combat(table: Table) -> bool:
    """True when the table's arithmetic can simply be applied: it has the numbers, no attacker's damage
    needs dividing, nothing was cast, activated or resolved since attackers were declared, no creature
    in combat carries a note, and nothing on the ledger speaks of damage, prevention or protection."""
    game = table.game
    proposal = table.proposed_damage(None)
    if proposal is None or proposal["needs_your_choice"]:
        return False
    declared = next((e["n"] for e in reversed(table.events) if e["tool"] == "declare_attackers" and e["turn"] == game.turn.number), None)
    if declared is None or any(e["tool"] in ("cast", "activate", "add_trigger", "resolve", "act", "finish_resolution") for e in table.events[declared + 1:]):
        return False
    fighting = {a["attacker"] for a in game.turn.attackers} | {b["blocker"] for b in game.turn.blockers}
    if any(game.objects[i].annotations for i in fighting if i in game.objects):
        return False
    return not any(re.search(r"damage|prevent|protection|can't be blocked|assign", str(e.get("text", "")), re.I)
                   for e in game.ledger if e.get("kind") == "static")


def _window(table: Table, seat: int) -> str | None:
    """Whether this is a moment at which `seat` should be asked if it acts though the stack is empty,
    on another player's turn: an attack, blocks, or the end step it said it is holding something for.
    Returns what to tell it about the moment."""
    game = table.game
    turn, me = game.turn, game.seats[seat]
    mine = [game.objects[i] for i in game.battlefield if game.objects[i].controller == seat]
    if me.response_policy == "pass_always" or not (me.hand or any(not obj.tapped for obj in mine)):
        return None

    def named(target: dict) -> str:
        return game.seats[target["seat"]].name if "seat" in target else ops_named(game.objects[target["obj"]]) if target.get("obj") in game.objects else "?"
    attacks = [a for a in turn.attackers if a["attacker"] in game.objects]
    if turn.step == "declare_attackers" and attacks:
        at_me = any(a["target"].get("seat") == seat or (a["target"].get("obj") in game.objects and game.objects[a["target"]["obj"]].controller == seat)
                    for a in attacks)
        if me.response_policy == "pass_unless_targeted" and not at_me:
            return None
        return "Attackers have been declared: " + "; ".join(f"{ops_named(game.objects[a['attacker']])} at {named(a['target'])}" for a in attacks) \
            + ". Blockers have not been chosen yet."
    blocks = [b for b in turn.blockers if b["blocker"] in game.objects and b["attacker"] in game.objects]
    if turn.step == "declare_blockers" and blocks and me.response_policy == "ask":
        return "Blockers have been declared: " + "; ".join(f"{ops_named(game.objects[b['blocker']])} blocks {ops_named(game.objects[b['attacker']])}"
                                                           for b in blocks) + ". Combat damage comes next."
    order = game.turn_order_from(turn.active)
    if turn.step == "end" and me.holds_for_end_step and len(order) > 1 and order[1] == seat:
        return "This is the end step of the turn before yours, which you said you were holding something for."
    return None


def _wants_asking(table: Table, seat: int) -> bool:
    """Whether to ask this seat if it responds to the top of the stack, given its standing policy."""
    game = table.game
    policy, top = game.seats[seat].response_policy, game.stack[-1]
    at_me = any(t.get("seat") == seat or (t.get("obj") in game.objects and game.objects[t["obj"]].controller == seat) for t in top.targets)
    if policy == "pass_unless_targeted" or (policy == "ask" and top.kind == "triggered"):
        # A triggered ability that points at nothing of theirs: in the fifth pod that was most of 107 questions,
        # and nobody answered one. A player who holds a Stifle says so with the policy "ask_everything".
        return at_me
    return policy != "pass_always"


def _cannot_act(table: Table, seat: int, kind: str) -> bool:
    """True only when it is certain: for a response, no cards in hand and nothing untapped; for
    blocks, no untapped permanent that is, or might be, a creature."""
    game = table.game
    mine = [game.objects[i] for i in game.battlefield if game.objects[i].controller == seat and not game.objects[i].tapped]
    if kind == "priority":
        return bool(game.stack) and not game.seats[seat].hand and not mine

    def maybe_creature(obj) -> bool:
        info = table.card_lookup(obj.name) if table.card_lookup and obj.token is None and not obj.face_down else None
        return info is None or "Creature" in info.get("types", []) or bool(obj.annotations)
    return not any(maybe_creature(obj) for obj in mine)


def default_action(table: Table, seat: int) -> str | None:
    """What the driver does for a seat that stopped while the table still waited for it."""
    control = table.game.control
    kind = control.detail.get("action", control.kind)
    kind = "mulligan" if kind == "setup" else kind
    view = table.view(seat)
    if kind == "triggers":
        mine = [t for t in view["waiting_triggers"] if t["seat"] == seat]
        result = table.act(seat, "skip_trigger", {"pending": mine[0]["handle"], "because": "the player did not act"}) if mine else {}
    elif kind == "request":
        question = next((q for q in view["questions"] if q["waiting"] and q["waiting"][0] == seat), None)
        result = table.act(seat, "answer", {"request": question["handle"], "answer": (question["options"] or ["no"])[0]}) if question else {}
    else:
        result = table.act(seat, _DEFAULTS.get(kind, "finish_step"))
    return None if "error" in result else f"the driver chose `{kind}` by default"
