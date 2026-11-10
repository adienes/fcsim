"""Where a wake ends, and who ends it: scripted seats through the real MCP server, on a small table."""

from __future__ import annotations

from test_hooks import database, pod_by_hand  # noqa: F401 - `database` is the fixture
from test_plan import Scripted, play

DRAIN = {"text": "Whenever you sneeze, each opponent loses 1 life.", "script": [{"op": "life", "who": "each_opponent", "delta": -1}]}


def at_one_life(pod, *seats: int) -> None:
    pod.sitting.table.patch([{"op": "life", "seat": seat, "set": 1} for seat in seats], "set up")


def test_a_seat_whose_play_kills_a_player_plays_on_and_is_not_passed_for(database, tmp_path):  # noqa: F811
    """The two wakes of one game that "the driver had to finish" were the two in which a seat had just killed a player: the
    driver ended the wake for the audit, told the seat the table no longer waited for it, and then passed priority for it
    as for a player who had walked away."""
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    victim = (me + 1) % 3
    at_one_life(pod, victim)
    land = table.view(me)["seats"][me]["hand"]["cards"][0]["handle"]
    runner = Scripted(lambda tool, _: [tool("add_trigger", **DRAIN), tool("play_land", card=land), tool("pass_priority", until="cleanup")])
    wake = play(pod, me, runner)
    drained, played, passed = runner.results
    assert table.game.seats[victim].life == 0 and table.pending_losses() == [(victim, "0 life, rule 704.5a")]
    # The trigger resolved while the others passed, the pen came back, and the wake went on with the table as it stood.
    assert "Nobody else acted and the table is waiting for you again" in drained["carry_on"] and "wake" not in drained
    assert f"{pod.sitting.names[victim]} has lost the game" in drained["table"] and "play as if they had gone" in drained["table"]
    assert played["ok"] and table.game.turn.land_plays == 1 and "Stop calling tools" in passed["wake"]
    assert wake["forced"] is None and not wake["tool_errors"]
    # Nobody has gone yet: the turn is over, and the checkpoint between turns is where the loss is audited and applied.
    assert table.game.seats[victim].status == "alive" and pod.scheduler.settle() == "audit"
    pod.audits.release()
    assert table.game.seats[victim].status == "eliminated"


def test_a_loss_that_decides_the_game_ends_the_wake_and_the_driver_makes_no_move_for_the_winner(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    at_one_life(pod, (me + 1) % 3, (me + 2) % 3)
    runner = Scripted(lambda tool, _: tool("add_trigger", **DRAIN))
    wake = play(pod, me, runner)
    told = runner.results[0]
    assert "The game stops here to be checked" in told["wake"] and "Stop calling tools" in told["wake"] and "table" not in told
    assert wake["forced"] is None and pod.sitting.holds_pen(me)                 # the pen is where it was, and nothing was done with it
    assert [e["tool"] for e in table.events if e["seat"] == me][-2:] == ["add_trigger", "pass_priority"]   # its own pass after the trigger, and no other
    assert pod.scheduler.settle() == "audit" and table.awaiting_audit           # the main loop calls the checkpoint and stops for the audit
    pod.audits.release()
    assert table.game.control.kind == "over" and table.game.winner == me


def test_a_seat_that_stops_while_the_table_waits_for_it_still_has_the_default_made(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    me = pod.sitting.table.game.turn.active
    wake = play(pod, me, Scripted(lambda tool, _: None))
    assert wake["forced"] == "the driver chose `priority` by default"
