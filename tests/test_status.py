"""`fcsim status` on the order of the players' calls, over transcripts written here: a wake of several round trips, a
wake of one, a plan that stopped early, an opening hand kept without a tool, and a wake recorded before there were plans."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.cli import main
from fcsim.play.status import call_sequences, render, round_trips, status

ANN, BOB = 0, 1


def _call(tool: str, error: str | None = None, **more) -> dict:
    return {"tool": tool, "arguments": more.pop("arguments", {}), "error": error, **more}


def _event(n: int, seat: int | None, tool: str, step: str, turn: int = 1, **args) -> dict:
    return {"n": n, "seat": seat, "tool": tool, "args": args, "turn": turn, "step": step, "round": 1 if turn else 0}


@pytest.fixture
def game(tmp_path) -> Path:
    """Ann keeps without a tool. Her first wake is four round trips: a look, a land, a cast that passes by itself, and a
    pass of her own in the main phase; her second is one pass in the beginning of combat; her third is one plan of three
    steps, of which the cast and a pass until the end step are made. Bob's passes in between are the driver's. His own
    wake is from before plans: every call a round trip, and no `calls_made`."""
    events = [_event(0, None, "setup", "setup", 0),
              _event(1, ANN, "play_land", "main1"), _event(2, ANN, "cast", "main1"), _event(3, ANN, "pass_priority", "main1"), _event(4, BOB, "pass_priority", "main1"),
              _event(5, ANN, "pass_priority", "main1"), _event(6, ANN, "pass_priority", "begin_combat"), _event(7, BOB, "pass_priority", "begin_combat"),
              _event(8, ANN, "cast", "main2"), _event(9, ANN, "pass_priority", "main2", until="end"),
              _event(10, BOB, "cast", "main1", 2), _event(11, BOB, "pass_priority", "main1", 2)]
    wake = {"turn": 1, "kind": "priority", "summary": "", "tool_errors": [], "forced": None, "seconds": 10.0}
    ann = [{**wake, "seat": ANN, "turn": 0, "kind": "mulligan", "events": [0, 1], "tool_calls": 0, "calls_made": 0, "calls": []},
           {**wake, "seat": ANN, "events": [1, 6], "tool_calls": 4, "calls_made": 4, "calls": [_call("get_view"), _call("play_land"), _call("cast"), _call("pass_priority")]},
           {**wake, "seat": ANN, "events": [6, 8], "tool_calls": 1, "calls_made": 1, "calls": [_call("pass_priority")]},
           {**wake, "seat": ANN, "events": [8, 10], "tool_calls": 1, "calls_made": 2, "calls": [
               _call("plan", arguments={"steps": [{"tool": "cast"}, {"tool": "pass_priority"}, {"tool": "write_notes"}]},
                     plan={"steps": 3, "made": 2, "stopped": "after step 2 (`pass_priority`) the table stopped waiting for you", "not_made": ["write_notes"]}),
               _call("cast", within="plan"), _call("pass_priority", within="plan", arguments={"until": "end"})]}]
    bob = [{**wake, "seat": BOB, "turn": 2, "events": [10, 12], "tool_calls": 3, "calls": [_call("get_view"), _call("cast"), _call("pass_priority")]}]
    (tmp_path / "config.json").write_text(json.dumps({"seats": ["Ann", "Bob"]}), encoding="utf-8")
    (tmp_path / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    for seat, rows in ((ANN, ann), (BOB, bob)):
        (tmp_path / f"transcript-seat-{seat}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return tmp_path


def test_the_order_of_the_calls_says_where_round_trips_went(game):
    calls = status(game)["calls"]
    assert (calls["round_trips"], calls["wakes"], calls["wakes_of_no_round_trip"]) == (9, 5, 1)            # a plan is one round trip, whatever it carried
    assert calls["wakes_of_one_round_trip"] == {"count": 2, "by_tool": {"pass_priority": 1, "plan": 1}}
    assert calls["plans"] == {"count": 1, "steps": 3, "made": 2, "stopped_early": 1, "each": [
        {"turn": 1, "seat": "Ann", "steps": 3, "made": 2, "stopped": "after step 2 (`pass_priority`) the table stopped waiting for you"}]}
    # Pairs are of round trips: the steps of a plan follow nothing, since the model made no call between them.
    assert calls["pairs"]["count"] == 5 and calls["pairs"]["commonest"][0] == {"first": "cast", "then": "pass_priority", "count": 2}
    assert {(pair["first"], pair["then"]) for pair in calls["pairs"]["commonest"]} == {("cast", "pass_priority"), ("get_view", "play_land"), ("play_land", "cast"), ("get_view", "cast")}
    text = render(status(game))
    assert "CALLS  9 round trips in 5 wakes" in text and "plans: 1, carrying 3 steps (3 to 3 a plan), 2 of them made; 1 stopped early" in text
    assert "turn 1, Ann: made 2 of 3: after step 2 (`pass_priority`) the table stopped waiting for you" in text
    assert "wakes of one round trip: 2 of 5 (pass_priority 1, plan 1); of none: 1" in text
    assert "round trips that followed another in the same wake: 5; the commonest: cast then pass_priority 2; " in text


def test_a_pass_is_counted_as_called_and_as_the_journal_has_it(game):
    passes = status(game)["calls"]["passes"]
    assert (passes["called"], passes["called_with_until"]) == (4, 1)                    # Ann's two by hand, the one in her plan, Bob's
    # The journal has one more of Ann's, chained to her cast, and none of the two the driver made for Bob outside his wake.
    assert passes["journalled"] == {"passes": 5, "with_until": 1, "same_step": 1, "one_step_later": 1, "further_on": 1, "no_later_call": 1}
    text = render(status(game))
    assert "passes: 4 `pass_priority` calls, 1 of them with `until`" in text
    assert "in the journal the players' wakes made 5 passes, those chained to another call included, 1 with `until`; of the other 4, the same player's next call came " \
           "in the same step after 1, one step later after 1, further on after 1, and never after 1" in text


def test_a_record_from_before_plans_and_one_that_names_no_events_still_read(game, capsys):
    old = json.loads((game / "transcript-seat-1.jsonl").read_text(encoding="utf-8"))
    assert [call["tool"] for call in round_trips(old)] == ["get_view", "cast", "pass_priority"]
    del old["events"]
    alone = call_sequences([old], [], ["Ann", "Bob"])
    assert (alone["round_trips"], alone["plans"]["count"], alone["passes"]) == (3, 0, {"called": 1, "called_with_until": 0, "journalled": None})
    (game / "transcript-seat-0.jsonl").unlink()
    (game / "transcript-seat-1.jsonl").write_text(json.dumps(old) + "\n", encoding="utf-8")
    text = render(status(game))
    assert "CALLS  3 round trips in 1 wakes" in text and "  plans: 0\n" in text and "in the journal" not in text
    assert main(["status", str(game)]) == 0 and "CALLS  3 round trips" in capsys.readouterr().out
    assert main(["status", str(game), "--json"]) == 0 and json.loads(capsys.readouterr().out)["calls"]["pairs"]["count"] == 2


def _state(turn: int, active: int, turns_taken: list[int]) -> dict:
    seats = [{"index": index, "name": name, "status": "alive", "life": 40, "hand": [], "commander_casts": {}, "turns_taken": taken}
             for index, (name, taken) in enumerate(zip(("Ann", "Bob"), turns_taken))]
    return {"turn": {"number": turn, "active": active}, "seats": seats, "objects": {}, "winner": None}


def test_the_round_is_the_journals_own_and_standings_older_than_the_journal_say_so(game):
    """A game stopped at its cap has begun a turn the journal has no event in: its first player has taken a turn more
    than the round the last event was made in, and status called that the round."""
    (game / "state.json").write_text(json.dumps(_state(3, ANN, [2, 1])), encoding="utf-8")
    seen = status(game)
    assert seen["at"] == {"round": 1, "table_turn": 2, "step": "main1"} and seen["standings_at_table_turn"] == 3
    assert "round 1 (table turn 2), main1" in render(seen) and "the journal has gone on since" not in render(seen)
    # While a game is played its saved state is a turn's end old.
    (game / "state.json").write_text(json.dumps(_state(1, ANN, [1, 0])), encoding="utf-8")
    assert "  (as the table stood when table turn 1 began; the journal has gone on since)" in render(status(game))
    # A journal from before events carried their round: the active player's own turn number, from the saved state.
    events = [{key: value for key, value in json.loads(line).items() if key != "round"} for line in (game / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    (game / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    (game / "state.json").write_text(json.dumps(_state(2, BOB, [2, 1])), encoding="utf-8")
    assert status(game)["at"]["round"] == 1
