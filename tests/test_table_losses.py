"""A player who has lost by a state-based action is removed by the table, after the audit where there is an auditor,
and is given no priority meanwhile. From the game in which a pilot watched a player at 0 life be handed the pen."""

from __future__ import annotations

import pytest

from fcsim.table import ScriptedRunner, Table
from test_table import pass_until, seats
from test_table_fixes import handle_of, replays


def at_main(**more) -> tuple[Table, ScriptedRunner]:
    table = Table(seats(), seed=5, first=0, **more)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    return table, runner


@pytest.mark.parametrize(("mutation", "reason"), [({"op": "life", "seat": 1, "set": 0}, "0 life, rule 704.5a"),
                                                  ({"op": "counters", "seat": 1, "kind": "poison", "delta": 10}, "10 poison counters, rule 704.5c"),
                                                  ({"op": "draw", "seat": 1, "count": 200}, "drew from an empty library, rule 704.5b")])
def test_with_no_auditor_a_player_who_has_lost_leaves_before_anyone_gets_priority(mutation, reason):
    table, runner = at_main()
    runner.step(0, "act", {"because": "an effect", "mutations": [{**mutation, "because": "an effect"}]})
    assert table.pending_losses() == [(1, reason)] and "Bob has lost the game" in table.view(0)["warnings"][0]
    passed = runner.step(0, "pass_priority")
    assert f"state-based action: Bob loses ({reason}). Bob is out of the game." in " ".join(passed["log"])
    assert table.expected() == [(2, "priority")] and table.game.seats[1].status == "eliminated" and table.pending_losses() == []
    assert replays(table)


def test_a_journal_from_before_replays_with_the_player_still_in_and_holding_priority():
    table, runner = at_main(mechanics=10)
    runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "life", "seat": 1, "set": 0}]})
    runner.step(0, "pass_priority")
    assert table.expected() == [(1, "priority")] and table.game.seats[1].status == "alive" and replays(table)
    table.patch([{"op": "eliminate", "seat": 1, "reason": "0 life, rule 704.5a"}], "state-based action")      # the driver's way, which still works
    assert table.expected() == [(2, "priority")]


def test_with_an_auditor_the_loss_waits_for_a_checkpoint_and_the_loser_gets_no_priority():
    table, runner = at_main(gated="turn")
    runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "life", "seat": 1, "set": 0}]})
    runner.step(0, "pass_priority")
    assert table.expected() == [(2, "priority")] and table.game.seats[1].status == "alive"       # passed over, not yet removed
    assert table.pending_losses() == [(1, "0 life, rule 704.5a")]
    table.checkpoint()                                                                           # the driver, which then audits the turn so far
    table.open_correction(0, "The effect dealt 39, not 40.")
    runner.step(0, "act", {"because": "correction", "mutations": [{"op": "life", "seat": 1, "set": 1}]})
    runner.step(0, "finish_step")
    table.release()
    assert table.game.seats[1].status == "alive" and table.pending_losses() == [] and table.expected() == [(2, "priority")]
    runner.step(2, "act", {"because": "a second effect", "mutations": [{"op": "life", "seat": 1, "set": -3}]})
    table.checkpoint()
    released = table.release()
    assert "state-based action: Bob loses (-3 life, rule 704.5a). Bob is out of the game." in " ".join(released["log"])
    assert table.game.seats[1].status == "eliminated" and table.expected() == [(2, "priority")] and replays(table)


def test_a_checkpoint_can_be_called_while_the_pen_is_held_for_something_other_than_priority():
    table, runner = at_main(gated="turn")
    runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "life", "seat": 2, "set": 0}]})
    pass_until(table, runner, "begin_combat")
    runner.step(0, "pass_priority"), runner.step(1, "pass_priority")
    assert table.expected() == [(0, "declare_attackers")] and table.pending_losses() == [(2, "0 life, rule 704.5a")]
    table.checkpoint()
    table.release()
    assert table.game.seats[2].status == "eliminated" and table.expected() == [(0, "declare_attackers")] and replays(table)


def test_a_held_loss_is_not_applied_and_text_about_losing_leaves_it_to_the_judge():
    for hook in ({"kind": "hold", "step": "loss", "text": "You can't lose the game."}, {"kind": "static", "text": "You can't lose the game."}):
        table, runner = at_main()
        table.patch([{"op": "create_token", "controller": 1, "token": {"name": "Angel", "types": "Artifact Creature"}}], "set up")
        table.apply_hooks([{**hook, "handle": handle_of(table, "Angel")}])
        runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "life", "seat": 1, "set": 0}]})
        runner.step(0, "pass_priority")
        assert table.pending_losses() == [] and table.expected() == [(1, "priority")]
        assert table.view(0)["warnings"] == ["Bob is at 0 life and still in the game."]
        table.patch([{"op": "eliminate", "seat": 1, "reason": "the Angel has left"}], "a judge's remedy")
        assert table.game.seats[1].status == "eliminated"
