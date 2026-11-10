"""The audit checkpoint: where a gated table stops, what the auditor and the judge do there, and a game brought up to newer rules."""

from __future__ import annotations

import pytest

from fcsim.table import ScriptedRunner, Table
from fcsim.table.model import MECHANICS
from test_table import pass_until, seats, spell_in_hand, started


def test_a_gated_table_stops_for_an_audit_before_the_pen_moves_or_a_step_runs():
    journal = []
    table = Table(seats(), seed=5, first=0, gated=True, on_event=journal.append)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    for _ in range(12):                                     # passing is not auditable: no checkpoint on the way to main 1
        if table.game.turn.step == "main1":
            break
        runner.step(table.expected()[0][0], "pass_priority")
    assert not table.awaiting_audit and journal == table.events
    runner.step(0, "play_land", {"card": "@Island"})
    assert table.expected() == [(0, "priority")]            # the actor keeps the pen: nothing to stop yet
    runner.step(0, "pass_priority")
    assert table.awaiting_audit and table.expected() == [] and table.view(1)["pen"]["kind"] == "audit"
    assert table.act(1, "pass_priority")["error"]["code"] == "not_your_pen"
    table.apply_hooks([{"kind": "hold", "source": "Island", "step": "untap", "text": "a test hook"}])
    table.release()
    assert table.expected() == [(1, "priority")] and not table.game.audit_pending
    with pytest.raises(Exception, match="not waiting"):
        table.release()
    runner.step(1, "pass_priority"), runner.step(2, "pass_priority")
    assert table.game.turn.step == "begin_combat" and not table.awaiting_audit
    for _ in range(40):                                     # however little happens, the turn still ends at a checkpoint
        if table.awaiting_audit and table.game.control.detail["resume"]["do"] == "next_turn":
            break
        if table.awaiting_audit:                            # declaring no attackers is an action too
            table.release()
            continue
        seat, kind = table.expected()[0]
        runner.step(seat, {"priority": "pass_priority", "declare_attackers": "declare_attackers", "discard": "finish_step"}[kind])
    assert table.game.control.detail == {"resume": {"do": "next_turn"}} and table.game.turn.number == 1
    table.release()
    assert table.game.turn.number == 2 and table.expected() == [(1, "held_step")] or table.expected() == [(1, "priority")]
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_the_auditors_computed_characteristics_and_static_effects_are_written_on_the_board():
    from fcsim.audit import describe
    table, runner = started()
    pass_until(table, runner, "main1")
    for name in ("Lord of the Undead", "Zombie"):
        table.patch([{"op": "create_token", "controller": 0, "token": {"name": name}}], "set up")
    lord, zombie = [c["handle"] for c in table.view(None)["battlefield"]]
    table.apply_hooks([{"kind": "static", "handle": lord, "source": "Lord of the Undead", "text": "Other Zombie creatures get +1/+1."}])
    table.apply_computed([{"handle": zombie, "power": "3", "toughness": "3", "because": "Lord of the Undead"},
                          {"handle": "c999", "power": "9", "toughness": "9", "because": "no such permanent"}])
    seen = table.view(2)["battlefield"][1]["computed"]
    assert seen == {"power": "3", "toughness": "3", "because": "Lord of the Undead", "as_of": "turn 1, main1"}
    text = describe(table.view(2))
    assert text.startswith("CONTINUOUS EFFECTS IN PLAY") and "Ann (seat 0): Other Zombie creatures get +1/+1." in text
    assert "NOW 3/3 (Lord of the Undead; worked out turn 1, main1)" in text
    table.apply_computed([])                                   # each list replaces the last
    assert "computed" not in table.view(2)["battlefield"][1]
    table.apply_computed([{"handle": zombie, "power": "3", "toughness": "3", "because": "Lord of the Undead"}])
    runner.step(0, "act", {"because": "bounced", "mutations": [{"op": "move", "obj": "@Lord of the Undead", "to": "graveyard"}]})
    assert "CONTINUOUS EFFECTS" not in describe(table.view(2))  # the effect leaves with its source
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_a_contested_finding_waits_for_the_judge_and_the_ruling_is_kept():
    table = Table(seats(), seed=5, first=0, gated=True)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    for _ in range(12):
        if table.game.turn.step == "main1":
            break
        runner.step(table.expected()[0][0], "pass_priority")

    def wrong_finding(text: str) -> None:
        for _ in range(12):  # round to Ann again
            if table.awaiting_audit:
                table.release()
            elif table.expected()[0] == (0, "priority"):
                break
            else:
                seat, kind = table.expected()[0]
                runner.step(seat, {"priority": "pass_priority", "discard": "finish_step"}.get(kind, kind))
        runner.step(0, "act", {"because": "a spell's effect", "mutations": [{"op": "life", "seat": 1, "delta": -1}]})
        if not table.awaiting_audit:
            runner.step(0, "pass_priority")
        table.open_correction(0, text)

    wrong_finding("Bob should have lost 3 life.")
    runner.step(1, "contest", {"reason": "not mine"}, error="not_your_pen")     # only the seat the finding is about
    runner.step(0, "contest", {"reason": ""}, error="empty")
    runner.step(0, "contest", {"reason": "The card says 1 damage."})
    assert table.game.control.kind == "dispute" and table.expected() == [] and not table.awaiting_audit
    runner.step(0, "act", {"because": "x", "mutations": []}, error="not_your_pen")   # nobody holds the pen until the judge rules
    assert "contests the auditor's finding: The card says 1 damage. The judge will rule." in table.events[-1]["public"][0]
    table.rule("overrule", "The card deals 1 damage.", ruling="Shock-alike deals 1 damage.")
    assert table.awaiting_audit and table.view(2)["rulings"] == [{"turn": 1, "text": "Shock-alike deals 1 damage."}]
    assert table.game.seats[0].failed_disputes == 0 and "overrules the auditor" in table.events[-1]["public"][0]
    table.release()

    wrong_finding("Bob should have lost 2 life.")
    runner.step(0, "contest", {"reason": "It says 1."})
    table.rule("uphold", "The card says 2.")
    assert table.expected() == [(0, "correction")] and table.game.control.detail["final"] and table.game.seats[0].failed_disputes == 1
    runner.step(0, "contest", {"reason": "Still 1."}, error="ruling_final")     # the ruling is final
    runner.step(0, "act", {"because": "the judge's ruling", "mutations": [{"op": "life", "seat": 1, "delta": -1}]})
    runner.step(0, "finish_step")
    table.release()

    wrong_finding("Bob should have gained life.")
    runner.step(0, "contest", {"reason": "No lifelink here."})
    table.rule("amend", "There is a problem, but not that one.", fix="Bob loses 1 more life.")
    assert table.game.control.detail["finding"] == "Bob loses 1 more life." and table.game.seats[0].failed_disputes == 1
    assert "What Ann must do: Bob loses 1 more life." in table.events[-1]["public"][0]
    runner.step(0, "finish_step")
    table.release()

    runner.step(2, "dispute", {"claim": "Ann never paid for that.", "event": 9999}, error="bad_event")
    runner.step(2, "dispute", {"claim": "Ann never paid for that.", "event": 5})
    assert "Cat disputes event 5: Ann never paid for that." in table.events[-1]["public"][0] and table.game.audit_pending
    table.answer_dispute(2, False, "Nothing had a cost.")
    assert table.game.seats[2].failed_disputes == 1 and "The auditor rejects Cat's dispute" in table.events[-1]["public"][0]
    table.answer_dispute(2, False, "No.")
    table.answer_dispute(2, False, "No.")
    runner.step(2, "dispute", {"claim": "And another thing."}, error="no_more_disputes")
    with pytest.raises(ValueError, match="No contested finding"):
        table.rule("uphold", "nothing to rule on")
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_a_game_recorded_under_older_table_rules_is_upgraded_at_a_point_the_journal_records():
    old = Table(seats(), seed=5, first=0, mechanics=1)
    runner = ScriptedRunner(old)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(old, runner, "main1")
    creature = spell_in_hand(old, 0)
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "move", "obj": f"@{creature}", "to": "battlefield"}]})
    handle = next(o["handle"] for o in old.view(None)["battlefield"] if o["name"] == creature)
    for _ in range(2):   # under the old rules a second description of the same permanent piled up beside the first
        old.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": f"A description written at audit {_}.", "on": {"event": "cast", "who": "any", "once": bool(_)}}])
    assert len(old.game.ledger) == 2
    old.upgrade()
    old.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "The one description.", "on": {"event": "cast", "who": "any"}}])
    assert [e["text"] for e in old.game.ledger] == ["The one description."] and old.game.mechanics >= 2
    rebuilt = Table.replay(old.config, old.events)
    assert rebuilt.game.to_dict() == old.game.to_dict() and old.config["mechanics"] == 1      # the journal, not the config, carries the change


def test_in_an_audited_game_a_player_who_has_lost_is_removed_by_the_driver_not_by_another_player():
    table = Table(seats(), seed=5, first=0, gated="turn")
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "a big spell", "mutations": [{"op": "life", "seat": 1, "delta": -40}]})
    refused = table.act(0, "act", {"because": "704.5a", "mutations": [{"op": "eliminate", "seat": 1, "reason": "0 life"}]})
    assert refused["error"]["code"] == "table_does_it" and table.game.seats[1].status == "alive"
    runner.step(0, "act", {"because": "Door to Nothingness", "mutations": [{"op": "eliminate", "seat": 2, "reason": "a card says so"}]})   # not a state-based loss: theirs to do
    table.patch([{"op": "eliminate", "seat": 1, "reason": "0 life, rule 704.5a"}], "state-based action")                                  # the driver, once the turn is checked
    assert table.game.control.kind == "over" and table.game.winner == 0
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()
    # A journal holds what was accepted once. Game 4 of the second batch was played under this rules version before the refusal
    # existed, its players removed by hand, and the report could no longer read it.
    earlier = Table(seats(), seed=5, first=0, gated="turn", mechanics=5)
    before = ScriptedRunner(earlier)
    for seat in range(3):
        before.step(seat, "keep")
    pass_until(earlier, before, "main1")
    first = spell_in_hand(earlier, 0)
    before.step(0, "act", {"because": "as players did", "mutations": [{"op": "life", "seat": 1, "delta": -40}, {"op": "eliminate", "seat": 1, "reason": "0 life"},
                                                                       {"op": "move", "obj": f"@{first}", "to": "stack"}]})
    rebuilt = Table.replay({**earlier.config, "mechanics": MECHANICS}, earlier.events)
    state = rebuilt.game.to_dict()
    for fact in state["facts"]:   # under the rules of today a fact also says when it happened; nothing else differs
        del fact["step"], fact["turn_of"]
    assert rebuilt.game.seats[1].status == "eliminated" and state == {**earlier.game.to_dict(), "mechanics": MECHANICS}
    free, other = started()                                             # with no auditor there is no driver to do it
    pass_until(free, other, "main1")
    other.step(0, "act", {"because": "x", "mutations": [{"op": "life", "seat": 1, "delta": -40}, {"op": "eliminate", "seat": 1, "reason": "0 life"}]})
