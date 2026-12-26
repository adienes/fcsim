"""The scheduler: who the table is waiting for, and what can be done about it without opening a session.

`settle` does everything that needs no player's full attention: it passes for a seat with nothing to respond to, acts
for a seat nobody plays, asks the seats concerned whether they respond or act, has waiting triggers answered with one
question, deals combat damage the table worked out, and stops where a session, an audit or a ruling is needed, saying
which. It is simple on purpose, and knows no card.
"""

from __future__ import annotations

from ..table import Table
from ..table.ops import public_name
from .auditflow import AuditFlow
from .questions import Questions, aimed_at
from .sitting import Sitting

# What the driver does for a seat that is waited for and will not, or cannot, decide: the call that moves the game on.
_DEFAULTS = {"priority": "pass_priority", "mulligan": "keep", "declare_attackers": "declare_attackers",
             "declare_blockers": "declare_blockers", "combat_damage": "combat_damage", "discard": "finish_step",
             "held_step": "finish_step", "resolution": "finish_resolution", "correction": "finish_step"}
AGAIN = "again"  # something was done, and the table is looked at anew


class Scheduler:
    def __init__(self, sitting: Sitting, questions: Questions, audits: AuditFlow, cycles: int, *, refresh_before_blocks: bool = True) -> None:
        self.sitting, self.questions, self.audits = sitting, questions, audits
        self.refresh_before_blocks = refresh_before_blocks
        # A game's length is counted in rounds, each living player's own turns, so that eliminations do
        # not shorten it. On a resume the turn in progress (or just begun) is the first of the new rounds.
        game = sitting.table.game
        self.last_round = (game.seats[game.turn.active].turns_taken - 1 if sitting.earlier is not None else 0) + cycles
        self.decisions: dict = {}  # who said they will respond to the stack as it currently stands
        self.windows: dict = {}    # (table turn, step) -> the seats that said they would act in that empty-stack window
        self.nudged: dict[tuple[int, int], int] = {}  # (table turn, seat): times it was asked despite its policy, in someone's big turn
        self.greeted: set[int] = set()  # permanents whose controller has had its chance to see to them on someone else's turn
        self.arrived: dict[int, list[str]] = {}  # per seat, the permanents it is about to be woken to see to
        self.at_attack: set[tuple[int, int]] = set()  # (table turn, seat): asked about that turn's attack with something on the stack

    def big_turn(self, seat: int) -> bool:
        """Whether to ask a seat whose standing policy says not to: another player has cast three or more spells this turn,
        and this seat holds an answer it could cast. At most twice in a turn. A policy set at the end of one's own turn
        cannot foresee a combo turn, and the answer held for "a real threat" goes unused through it."""
        game = self.sitting.table.game
        if game.turn.active == seat or game.turn.casts.get(game.turn.active, 0) < 3 or self.nudged.get((game.turn.number, seat), 0) >= 2:
            return False
        if not self.questions.could(seat).cast:
            return False
        self.nudged[(game.turn.number, seat)] = self.nudged.get((game.turn.number, seat), 0) + 1
        self.questions.overridden.add(seat)
        return True

    def worth_asking(self, seats: list[int]) -> list[int]:
        """Of the seats about to be asked whether they respond or act, those the question is put to: the others are
        passed for unasked, each counted with the reason (`Questions.spared`) and not looked at again for this stack."""
        asked, stack = [], self.sitting.table.game.stack
        for seat in seats:
            why = self.questions.spared(seat)
            if why is None:
                asked.append(seat)
                continue
            self.questions.spare(why)
            self.questions.overridden.discard(seat)
            if stack:
                self.questions.waived[seat].add(stack[-1].id)
        return asked

    def forget(self) -> None:
        """The game was taken back to an earlier event (`Corrections.undo`): what was asked and answered in the line of
        play that is gone is forgotten, so that the same moments are asked about again as they come."""
        self.decisions.clear()
        self.windows.clear()
        self.at_attack.clear()
        self.nudged.clear()
        self.questions.forget()
        self.audits.corrections.rewound = False

    def played_out(self) -> bool:
        """Whether only seats nobody plays have turns left to take: a goldfish's last turn is nobody's to wait for."""
        game = self.sitting.table.game
        return game.turn.active in self.sitting.passive and all(s.turns_taken >= self.last_round for s in game.seats
                                                         if s.index not in self.sitting.passive and s.status == "alive")

    def decided(self) -> bool:
        """Whether the losses the table has still to apply end the game: at most one player would be left in it."""
        game = self.sitting.table.game
        return len(game.alive()) - len(self.sitting.table.pending_losses()) < 2

    def settle(self, me: int | None = None, *, stays: bool = False) -> str:
        """Do everything that needs no full wake: release mid-turn checkpoints, pass for seats with
        nothing to respond to, ask the rest whether they respond. Returns why it stopped: "over",
        "stuck", "audit" (the table waits at a checkpoint the audits have something to do at), "wake" (some seat
        must decide), or "yours" when called from inside seat `me`'s wake and the pen has come back to it.
        With `stays`, `me` is in the middle of a plan whose next step may be meant for its upkeep or draw step, and is
        not passed for there: one plan put its upkeep trigger on the stack, was passed through to its main phase as the
        trigger resolved, and made the step it had written for the upkeep there."""
        while True:
            stop = self._stands(me) or self._asked(me, stays)
            if stop != AGAIN:
                return stop

    def _stands(self, me: int | None) -> str | None:
        """What the game itself is at, before any player is asked: over, a player lost, a checkpoint, a dispute."""
        table = self.sitting.table
        if self.audits.corrections.rewound:
            self.forget()
        self.audits.rehook()
        game = table.game
        if game.control.kind == "over" or game.seats[game.turn.active].turns_taken > self.last_round or self.played_out():
            return "over"
        if table.pending_losses() and game.control.kind not in ("audit", "correction", "dispute") and (me is None or self.decided()):
            # A player has lost (rule 704.5). The table removes them itself, when a checkpoint is released, and gives
            # them no priority meanwhile. Nothing brings a player back, so the checkpoint is called here and the turn so
            # far is audited at it, and put right where it must be, before anybody goes. In the second batch Zaxara
            # went from 9 life to 0 by combat damage the table's own bug dealt twice; the audit a turn later had the
            # damage undone, and no tool could bring the player back.
            # A wake that is open plays on meanwhile, as the table tells its players to ("play as if they had gone"),
            # and the checkpoint is called when it ends; unless the loss decides the game, which then stops here.
            if me is not None:
                return "wake"  # this wake ends first: the audit may have other seats woken
            table.checkpoint()
            return AGAIN
        if table.awaiting_audit:
            # By default a turn is audited whole, before the next one begins: that is when its hooks must exist. A
            # checkpoint inside the turn is released at once, unless the audits have something to do at it.
            if self.audits.keeps_checkpoint():
                return "audit"
            self.audits.release()
            return AGAIN
        return "dispute" if game.control.kind == "dispute" else None  # only after a resume: a ruling normally follows the contest at once

    def _asked(self, me: int | None, stays: bool) -> str:
        """What the table waits for, of the first seat it waits for: done here where it needs no wake."""
        table, game = self.sitting.table, self.sitting.table.game
        expected = table.expected()
        if not expected:
            return "stuck"
        seat, kind = expected[0]
        if seat in self.sitting.passive:
            return self._nobody_plays(seat, kind)
        if kind == "priority" and not game.stack:
            theirs = seat != game.turn.active
            if theirs and (stop := self._moment(seat, me) or self._arrivals(seat, me)):
                return stop
            if theirs or (game.turn.step in ("upkeep", "draw") and not (stays and seat == me)):
                # Nothing to respond to on someone else's turn; and nothing waiting in one's own
                # upkeep or draw step, or the table would be asking for a trigger, not priority. That
                # holds for the seat whose wake this is too: in the second real game the last player
                # to keep was told it had priority, in its upkeep, and played a land there.
                table.act(seat, "pass_priority")
                return AGAIN
        # Where nothing has happened since the attack that could change how damage is dealt, the sums are the table's: no
        # session is opened for the attacker to say yes to them, and one that is open is not asked to.
        if kind == "combat_damage" and _plain_combat(table) and "error" not in table.act(seat, "combat_damage", {"as_proposed": True}):
            return AGAIN
        if seat == me:
            return "yours"
        if kind == "declare_blockers":
            if _cannot_block(table, seat):
                table.act(seat, _DEFAULTS[kind])
                return AGAIN
            if self.refresh_before_blocks and self.audits.numbers_stale():
                if me is not None:
                    return "wake"  # the attacker's wake is over either way: somebody has to choose blocks
                self.audits.refresh()
                return AGAIN
        if kind == "triggers" and self.questions.waiting_triggers(seat):
            return AGAIN
        if kind == "request" and self.questions.request(seat):
            return AGAIN  # answered, and its own part of the effect carried out, with one question: the next seat asked, or the asker, is next
        if kind == "priority" and game.stack:
            return self._response(seat, me)
        return "wake"

    def _nobody_plays(self, seat: int, kind: str) -> str:
        """A goldfish does what the rules make it do."""
        table = self.sitting.table
        over = len(table.game.seats[seat].hand) - 7
        if kind == "discard" and over > 0:  # CR 514.1: a goldfish discards to its maximum hand size like anyone
            table.act(seat, "act", {"because": "CR 514.1: the cleanup discard to seven cards, made by the driver for a seat nobody plays",
                                    "mutations": [{"op": "discard_random", "seat": seat, "count": over}]})
        return "stuck" if default_action(table, seat) is None else AGAIN

    def _moment(self, seat: int, me: int | None) -> str | None:
        """An empty stack on someone else's turn. Usually there is nothing to do and the driver passes; at the moments that
        matter the seats that could act are asked first, together."""
        table, game = self.sitting.table, self.sitting.table.game
        key = (game.turn.number, game.turn.step)
        if key not in self.windows:
            waiting = [s for s in game.turn_order_from(seat) if s not in game.turn.passed]
            situation = {s: _window(table, s) for s in waiting}
            asked = self.worth_asking([s for s in waiting if situation[s] and s != me and s not in self.sitting.passive])
            self.windows.clear()
            self.windows[key] = (self.questions.window(asked, next(situation[s] for s in asked)) if asked else set()) | ({me} if situation.get(me) else set())
        if seat not in self.windows[key]:
            return None
        if seat != me:
            return "wake"  # its wake takes it off the list: if it passes after all, the window is over for it
        self.windows[key].discard(seat)
        return "yours"

    def _arrivals(self, seat: int, me: int | None) -> str | None:
        """A permanent of theirs has arrived on somebody else's turn (a flash creature, a token maker): the driver
        is about to pass for them, and its "when this enters" would wait for the audit. In the fifth pod
        Aang, Swift Savior came in during an attack and its controller never got to stack the trigger."""
        game = self.sitting.table.game
        arrived = [o for o in (game.objects[i] for i in game.battlefield) if o.controller == seat and o.id not in self.greeted
                   and o.entered_turn == game.turn.number and o.token is None
                   and not any(e.get("source") == o.id for e in game.ledger) and not self.audits.owes_no_hooks(o)]
        if arrived and me is not None and seat != me:
            # Another seat's wake ends here, and the main loop meets this again. Counting the permanent as seen to now
            # is how Orcish Bowmasters, flashed in during an attack, lost its enters trigger: the loop then passed for
            # its controller, who had been "greeted" while somebody else's wake was being wound up.
            return "wake"
        self.greeted.update(o.id for o in game.objects.values() if o.controller == seat and o.zone == "battlefield")
        if not arrived:
            return None
        self.arrived[seat] = [o.name for o in arrived]
        return "wake" if seat != me else "yours"

    def _response(self, seat: int, me: int | None) -> str:
        """A chance to respond. Asks everyone still to act at once, except those who have already said they will let the top
        item resolve, or have a standing "pass for me"."""
        table, game = self.sitting.table, self.sitting.table.game
        signature, top = tuple(item.id for item in game.stack), game.stack[-1].id
        if self.decisions.get("stack") != signature:
            self.decisions.clear()
            self.decisions.update(stack=signature, respond=set())
        waiting = [s for s in game.turn_order_from(seat) if s not in game.turn.passed and s != me]
        # An attack is a moment a seat is asked at, and a trigger that goes on the stack as attackers are declared must
        # not take the moment away: a seat is asked about the attack with the first thing on the stack in that step,
        # whatever its policy says of triggers. One pilot planned to kill a creature "in response to the attack trigger",
        # was passed for while it was on the stack, and was asked when it had resolved and brought another creature.
        attack = {s: told for s in waiting if (game.turn.number, s) not in self.at_attack and (told := _window(table, s))} \
            if game.turn.step == "declare_attackers" else {}
        asked = self.worth_asking([s for s in waiting if s not in self.decisions["respond"] and top not in self.questions.waived[s] and s not in self.sitting.passive
                                   and (wants_asking(table, s) or s in attack or self.big_turn(s))])
        self.at_attack |= {(game.turn.number, s) for s in asked if s in attack}
        if asked:
            self.decisions["respond"] |= {s for s, responds in self.questions.triage(asked, attack).items() if responds}
        if seat in self.decisions["respond"]:
            return "wake"
        table.act(seat, "pass_priority")
        self.sitting.seen[seat] = len(table.events)
        return AGAIN


def _plain_combat(table: Table) -> bool:
    """True when the table's arithmetic can simply be applied: it has the numbers, no attacker's damage
    needs dividing, nothing was cast, activated or resolved since attackers were declared, no creature
    in combat carries a note, and nothing in play that the table cannot apply itself speaks of combat or of
    the damage and life it would deal and give (`Table.bearing`, and what the proposal says it is unsure of)."""
    game = table.game
    proposal = table.proposed_damage(None)
    if proposal is None or proposal["needs_your_choice"] or proposal["unsure"] or table.bearing("combat"):
        return False
    declared = next((e["n"] for e in reversed(table.events) if e["tool"] == "declare_attackers" and e["turn"] == game.turn.number), None)
    if declared is None or any(e["tool"] in ("cast", "activate", "add_trigger", "resolve", "act", "finish_resolution") for e in table.events[declared + 1:]):
        return False
    fighting = {a["attacker"] for a in game.turn.attackers} | {b["blocker"] for b in game.turn.blockers}
    return not any(game.objects[i].annotations for i in fighting if i in game.objects)


def _window(table: Table, seat: int) -> str | None:
    """Whether this is a moment at which `seat` should be asked if it acts though the stack is empty,
    on another player's turn: an attack, blocks, or the end step it said it is holding something for.
    Returns what to tell it about the moment."""
    game = table.game
    turn, me = game.turn, game.seats[seat]
    if me.response_policy == "pass_always":
        return None

    def named(target: dict) -> str:
        return game.seats[target["seat"]].name if "seat" in target else public_name(game.objects[target["obj"]]) if target.get("obj") in game.objects else "?"
    attacks = [a for a in turn.attackers if a["attacker"] in game.objects]
    if turn.step == "declare_attackers" and attacks:
        at_me = any(a["target"].get("seat") == seat or (a["target"].get("obj") in game.objects and game.objects[a["target"]["obj"]].controller == seat)
                    for a in attacks)
        if me.response_policy == "pass_unless_targeted" and not at_me:
            return None
        return "Attackers have been declared: " + "; ".join(f"{public_name(game.objects[a['attacker']])} at {named(a['target'])}" for a in attacks) \
            + ". Blockers have not been chosen yet."
    blocks = [b for b in turn.blockers if b["blocker"] in game.objects and b["attacker"] in game.objects]
    if turn.step == "declare_blockers" and blocks and me.response_policy == "ask":
        return "Blockers have been declared: " + "; ".join(f"{public_name(game.objects[b['blocker']])} blocks {public_name(game.objects[b['attacker']])}"
                                                           for b in blocks) + ". Combat damage comes next."
    order = game.turn_order_from(turn.active)
    if turn.step == "end" and me.holds_for_end_step and len(order) > 1 and order[1] == seat:
        return "This is the end step of the turn before yours, which you said you were holding something for."
    return None


def wants_asking(table: Table, seat: int) -> bool:
    """Whether to ask this seat if it responds to the top of the stack, given its standing policy."""
    game = table.game
    policy, top = game.seats[seat].response_policy, game.stack[-1]
    if policy == "pass_unless_targeted" or (policy == "ask" and top.kind == "triggered"):
        # A triggered ability that points at nothing of theirs: in the fifth pod that was most of 107 questions,
        # and nobody answered one. A player who holds a Stifle says so with the policy "ask_everything".
        return aimed_at(game, top, seat)
    return policy != "pass_always"


def _cannot_block(table: Table, seat: int) -> bool:
    """True only when it is certain: no untapped permanent that is, or might be, a creature."""
    game = table.game

    def maybe_creature(obj) -> bool:
        info = table.card_lookup(obj.name) if table.card_lookup and obj.token is None and not obj.face_down else None
        return info is None or "Creature" in info.get("types", []) or bool(obj.annotations)
    return not any(maybe_creature(game.objects[i]) for i in game.battlefield if game.objects[i].controller == seat and not game.objects[i].tapped)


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
    elif kind == "combat_damage":
        # Combat damage is no choice to leave unmade: the default deals what the table worked out. Called with nothing, the
        # step ended with no damage dealt at all, and an attacker whose player had stopped there hit nobody. Where the table
        # has no sums (it lacks a creature's numbers) there is no default: that no damage is dealt is not the driver's to
        # say, the table refuses a damage step that says nothing, and the seat is woken for it again.
        result = table.act(seat, "combat_damage", {"as_proposed": True}) if table.proposed_damage(seat) is not None else {"error": {"code": "no_proposal"}}
    else:
        result = table.act(seat, _DEFAULTS.get(kind, "finish_step"), {})
    return None if "error" in result else f"the driver chose `{kind}` by default"
