"""The driver's pieces, each built and tried by itself around one sitting."""

from __future__ import annotations

from test_briefing import _place
from test_hooks import database, pod_by_hand  # noqa: F401 - `database` is the fixture
from test_plan import Scripted

from fcsim.play.auditflow import AuditFlow
from fcsim.play.questions import Questions
from fcsim.play.scheduler import Scheduler, default_action
from fcsim.play.sessions import Sessions
from fcsim.play.sitting import Sitting


def test_each_piece_of_the_driver_works_on_a_sitting_with_only_the_pieces_it_names(database, tmp_path):  # noqa: F811
    sitting: Sitting = pod_by_hand(database, tmp_path).sitting
    table, me = sitting.table, sitting.table.game.turn.active
    others = [seat for seat in range(3) if seat != me]
    # A sitting is the game as every piece sees it, and decides nothing: who holds the pen, what a seat is told.
    assert sitting.holds_pen(me) and not sitting.holds_pen(others[0]) and sitting.count == 3 and sitting.report["wakes"] == []
    assert "YOUR HAND" in sitting.briefing(me) and sitting.when().startswith("Round 1, ") and sitting.systems[me].startswith("You are a player in a game")

    # Questions: one prompt and one structured answer for each seat asked, with nothing else of the driver.
    questions = Questions(sitting)
    sitting.roles.seats[:] = [Scripted(answers={"act": {"act": seat == others[0], "why": "scripted"}}) for seat in range(3)]
    assert questions.window(others, "Attackers have been declared.") == {others[0]}
    assert [r["about"] for r in sitting.report["triage"]] == ["main1 window"] * 2 and questions.waived == [set(), set(), set()]

    # Audits: the hook library and what is owed, with the questions it may have to ask.
    audits = AuditFlow(sitting, questions)
    study, = _place(table, me, "battlefield", {"card": "Rhystic Study", "new": True})
    assert audits.undescribed() == ["Rhystic Study"] and not audits.owes_no_hooks(study) and not audits.can_defer() and audits.numbers_stale()

    # The scheduler: what can be done without a session, and where it stops.
    scheduler = Scheduler(sitting, questions, audits, cycles=1)
    assert scheduler.settle() == "wake" and table.expected() == [(me, "priority")] and table.pending_losses() == []
    assert scheduler.last_round == 1 and not scheduler.played_out()
    # A player who has lost is the table's to remove, when a checkpoint is released: the scheduler calls one and stops for the audit.
    table.game.seats[others[1]].life = 0
    assert scheduler.settle(me) == "yours" and not table.awaiting_audit and not scheduler.decided()   # a wake that is open plays on meanwhile
    table.game.seats[others[0]].life = 0
    assert scheduler.decided() and scheduler.settle(me) == "wake" and not table.awaiting_audit       # unless the loss decides the game
    table.game.seats[others[0]].life = 40
    assert scheduler.settle() == "audit" and table.awaiting_audit and audits.keeps_checkpoint()
    table.game.seats[others[1]].life = 40                                        # the audit had it put right: nobody goes
    assert not audits.keeps_checkpoint() and scheduler.settle() == "wake" and table.expected() == [(me, "priority")]
    assert table.game.seats[others[1]].status == "alive"

    # Sessions: a wake of one seat, its calls made through the scheduler it was given.
    sessions = Sessions(sitting, scheduler, questions)
    sitting.roles.seats[me] = Scripted(lambda tool, prompt: tool("pass_priority", until="cleanup"))
    with sessions.serving():
        sessions.wake(me, "priority")
    assert sessions.server is None and sessions.current["tools"] is None and sitting.report["wakes"][-1]["tool_calls"] == 1
    assert table.awaiting_audit and default_action(table, me) is None            # the turn is over: nothing is left for anybody to default
