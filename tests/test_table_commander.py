"""Rule 903.9b is its owner's "may": a commander another player's effect puts into its owner's hand or library goes
there, and its owner is asked whether it goes to the command zone instead (rules version 15).

Game 0061, event 1237: Cyclonic Rift returned Hearthhull, the Worldseed to its owner's hand, the table put it into the
command zone "instead of hand (rule 903.9b)", and its owner, who had no way to say so, wanted it in hand."""

from __future__ import annotations

import pytest

from fcsim.table import ScriptedRunner, Table
from test_table import pass_until, seats, spell_in_hand
from test_table_fixes import handle_of, replays


def in_play(mechanics: int | None = None) -> tuple[Table, ScriptedRunner]:
    """Ann's first main phase, with Bob's commander on the battlefield and Ann holding priority."""
    table = Table(seats(), seed=5, first=0, mechanics=mechanics)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    table.patch([{"op": "move", "obj": table.game.seats[1].command[0], "to": "battlefield"}], "the position")
    return table, runner


def where(table: Table, seat: int = 1) -> str:
    return next(obj.zone for obj in table.game.objects.values() if obj.is_commander and obj.owner == seat)


@pytest.mark.parametrize(("to", "answer", "ends"), [("hand", "hand", "hand"), ("hand", "command zone", "command"), ("library", "command zone", "command"), ("library", "library", "library")])
def test_a_commander_another_player_moves_to_its_owners_hand_or_library_goes_there_and_its_owner_is_asked(to, answer, ends):
    table, runner = in_play()
    moved = runner.step(0, "act", {"because": "Cyclonic Rift", "mutations": [{"op": "move", "obj": "@Bob's Commander", "to": to}]})
    assert moved["log"][-1] == "Bob's Commander is Bob's commander: Bob may put it into the command zone instead (rule 903.9b), and is asked."
    assert where(table) == to and table.expected() == [(1, "request")] and moved["pen"] == {"kind": "request", "seats": [1]}
    question = table.view(1)["questions"][-1]
    assert question["options"] == ["command zone", to] and f"Ann puts your commander Bob's Commander into your {to}. You may put it into the command zone instead" in question["prompt"]
    runner.step(1, "answer", {"request": question["handle"], "answer": "nowhere"}, error="bad_answer")
    said = runner.step(1, "answer", {"request": question["handle"], "answer": answer})
    assert where(table) == ends and table.expected() == [(0, "priority")]                           # and the pen is back where it was
    assert (f"Bob's Commander is a commander: Bob puts it into the command zone instead of their {to} (rule 903.9b)." in said["log"]) is (ends == "command")
    if ends == "command":
        assert table.events[-1]["facts"][-1]["cause"] == {"kind": "replacement", "rule": "903.9b"}
    assert replays(table)


def test_an_owner_who_moves_its_own_commander_says_so_itself_and_a_game_of_before_plays_as_it_did():
    table, runner = in_play()
    runner.step(0, "pass_priority")
    own = runner.step(1, "act", {"because": "my own bounce", "mutations": [{"op": "move", "obj": "@Bob's Commander", "to": "hand"}]})
    assert where(table) == "command" and "its owner puts it into the command zone instead of hand (rule 903.9b)" in own["log"][-1] and table.expected() == [(1, "priority")]
    old, runner = in_play(mechanics=14)                                                             # another player's move chose for the owner
    runner.step(0, "act", {"because": "Cyclonic Rift", "mutations": [{"op": "move", "obj": "@Bob's Commander", "to": "hand"}]})
    assert where(old) == "command" and old.expected() == [(0, "priority")] and replays(old)


def test_the_question_is_asked_from_inside_a_resolution_a_counter_and_a_script():
    # A spell its player is resolving: the resolution waits for the answer, and is its player's again after it.
    table, runner = in_play()
    runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}", "targets": [{"object": "@Bob's Commander"}]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "resolve", {"mutations": [{"op": "move", "obj": "@Bob's Commander", "to": "hand"}]})
    assert table.expected() == [(1, "request")] and table.game.resolution["status"] == "suspended"
    runner.step(0, "finish_resolution", error="not_your_pen")
    runner.step(1, "answer", {"request": table.view(1)["questions"][-1]["handle"], "answer": "hand"})
    assert table.expected() == [(0, "resolution")] and table.game.resolution["status"] == "open" and where(table) == "hand"
    # A commander spell returned to its owner's hand by another player's counter.
    table, runner = in_play()
    table.patch([{"op": "move", "obj": next(o.id for o in table.game.objects.values() if o.is_commander and o.owner == 1), "to": "command"}], "back")
    runner.step(0, "pass_priority")
    runner.step(1, "cast", {"card": "@Bob's Commander", "because": "flash, for the test"})
    runner.step(1, "pass_priority")
    countered = runner.step(2, "act", {"because": "Remand", "mutations": [{"op": "counter", "item": "$Bob's Commander", "to": "hand"}]})
    assert "Bob may put it into the command zone instead (rule 903.9b), and is asked." in countered["log"][-1] and where(table) == "hand" and table.expected() == [(1, "request")]
    runner.step(1, "answer", {"request": table.view(1)["questions"][-1]["handle"], "answer": "command zone"})
    assert where(table) == "command" and table.expected() == [(2, "priority")] and replays(table)
    # A trusted script of another player's that returns it: the table resolves the script, asks, and goes on once it is answered.
    table, runner = in_play()
    table.patch([{"op": "create_token", "controller": 0, "token": {"name": "Bouncer", "types": "Creature"}}], "a permanent")
    table.apply_hooks([{"kind": "event_trigger", "handle": handle_of(table, "Bouncer"), "text": "Whenever a creature becomes tapped, return it to its owner's hand.",
                        "on": {"event": "tapped"}, "script": [{"op": "move", "what": "it", "to": "hand"}], "scripted": True}])
    runner.step(0, "act", {"because": "to set it off", "mutations": [{"op": "tap", "objs": ["@Bob's Commander"]}]})
    for seat in (0, 1, 2, 0):
        if table.expected() == [(seat, "priority")]:
            runner.step(seat, "pass_priority")
    assert where(table) == "hand" and table.expected() == [(1, "request")]
    runner.step(1, "answer", {"request": table.view(1)["questions"][-1]["handle"], "answer": "command zone"})
    assert where(table) == "command" and table.expected() == [(0, "priority")] and not table.game.stack and replays(table)
