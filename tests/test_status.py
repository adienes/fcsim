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
    (tmp_path / "config.json").write_text(json.dumps({"table": {"seats": [{"name": name} for name in ("Ann", "Bob")]}}), encoding="utf-8")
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


def test_the_questions_asked_without_tools_are_counted_by_what_they_were_about_and_by_what_came_of_a_yes(game):
    """Ann is asked about a spell and passes; says she will act in a window, and in the wake only looks and passes; asks to
    be woken for her triggers and puts one on the stack; and does not accept the auditor's fix, after which no wake of hers
    follows in that turn. Bob has a record from before a question said what it was about, and one of another player's question."""
    def asked(turn: int, about: str | None, **more) -> dict:
        return {"kind": "triage", "turn": turn, "seat": more.pop("seat", ANN), "respond": more.pop("respond", False), "why": "", **({"about": about} if about else {}),
                "seconds": 2.0, **more}
    wake = {"turn": 1, "kind": "priority", "summary": "", "tool_errors": [], "forced": None, "seconds": 10.0, "seat": ANN, "tool_calls": 2}
    ann = [asked(1, "Sol Ring"), asked(1, "declare_attackers window", respond=True), {**wake, "calls": [_call("get_view"), _call("pass_priority")]},
           asked(2, "its waiting triggers", answers=[{"pending": "t1", "action": "wake", "because": "a target"}, {"pending": "t2", "action": "decline", "because": "no"}]),
           {**wake, "turn": 2, "kind": "triggers", "calls": [_call("add_trigger")]}, asked(3, "the auditor's fix", respond=True, fixes=[[]]),
           {**wake, "turn": 4, "calls": [_call("cast")]}]
    bob = [{"kind": "triage", "turn": 1, "seat": BOB, "respond": False}, asked(2, "a question from Ann", seat=BOB, wake=True),
           {**wake, "seat": BOB, "turn": 2, "calls": [_call("answer")]}, asked(2, "Sol Ring", seat=BOB), asked(2, "Opt", seat=BOB)]
    for seat, rows in ((ANN, ann), (BOB, bob)):
        (game / f"transcript-seat-{seat}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    seen = status(game)
    found = seen["questions"]
    assert {key: found[key] for key in ("asked", "yes", "asked_for_a_wake", "seconds", "then_did_nothing", "no_wake_followed")} == \
        {"asked": 8, "yes": 2, "asked_for_a_wake": 2, "seconds": 14, "then_did_nothing": 1, "no_wake_followed": 1}
    assert [(row["subject"], row["asked"], row["yes"], row["asked_for_a_wake"]) for row in found["by_subject"]] == [
        ("its waiting triggers", 1, 0, 1), ("a window with the stack empty", 1, 1, 0), ("the auditor's fix", 1, 1, 0), ("another player's question", 1, 0, 1),
        ("something on the stack, by name", 4, 0, 0)]
    assert found["by_subject"][-1]["commonest"] == [{"about": "Sol Ring", "asked": 2, "yes": 0}, {"about": "not recorded", "asked": 1, "yes": 0}, {"about": "Opt", "asked": 1, "yes": 0}]
    assert [(row["seat"], row["asked"], row["yes"], row["then_did_nothing"]) for row in found["by_seat"]] == [("Ann", 4, 2, 1), ("Bob", 4, 0, 0)]
    assert seen["time"]["triage_questions"] == 8 and seen["time"]["triage_said_respond"] == 2                # the TIME line counts the same rows
    text = render(seen)
    assert "QUESTIONS  8 asked without tools in 2 table turn(s) (4.0 a turn), 14s of model time (1.8s each); 2 answered respond or act, and 2 more asked to be woken " \
           "for a trigger or a choice" in text
    assert "    something on the stack, by name    4   0   0     6s   Sol Ring 2, not recorded 1, Opt 1" in text
    assert "    a window with the stack empty      1   1   0     2s   declare_attackers window 1 (1 yes)" in text and "    Ann    4   2   1     8s" in text
    assert "of the 4 that led to a wake, 1 went to a seat that then did nothing in it but look, pass or write notes; after 1 no wake of that seat followed in the turn" in text
    # A game in which nothing was asked says so, and a turn that was audited and had no wake of its own does not stop the command.
    for seat in (ANN, BOB):
        (game / f"transcript-seat-{seat}.jsonl").unlink()
    (game / "audits.jsonl").write_text(json.dumps({"turn": 7, "events": [1, 5], "seconds": 4.0, "findings": []}) + "\n", encoding="utf-8")
    quiet = status(game)
    assert "QUESTIONS  none asked without tools" in render(quiet) and quiet["by_turn"][7] == {"wakes": 0, "seconds": 0.0, "tool_calls": 0, "calls_made": 0, "audit_seconds": 4.0}


def test_a_question_is_read_by_the_kind_and_the_event_its_record_gives_and_what_was_not_asked_and_a_second_ruling_are_told(game):
    """A question's record says what kind of question it was and at which event it was asked, a run's report counts the
    questions that were not asked, and the judge's second look at a finding is a ruling of its own kind: read where
    they are there, with nothing taken from the wording of `about` or from the order of the rows."""
    def asked(event: int, question: str, about: str, **more) -> dict:
        return {"kind": "triage", "turn": 1, "seat": ANN, "respond": more.pop("respond", False), "why": "", "about": about, "seconds": 2.0, "question": question, "event": event, **more}
    wake = {"turn": 1, "kind": "priority", "summary": "", "tool_errors": [], "forced": None, "seconds": 10.0, "seat": ANN, "tool_calls": 1}
    # A permanent called "its waiting triggers" is on the stack; and a wake that began before a question was asked is not the wake the question led to.
    rows = [asked(3, "stack", "its waiting triggers"), asked(6, "window", "an odd phrase", respond=True), {**wake, "events": [4, 5], "calls": [_call("pass_priority")]},
            {**wake, "events": [6, 8], "calls": [_call("cast")]}]
    (game / f"transcript-seat-{ANN}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    (game / "audits.jsonl").write_text("".join(json.dumps(row) + "\n" for row in (
        {"kind": "ruling", "turn": 1, "seat": ANN, "finding": "x", "decision": "uphold", "explanation": "It was missed.", "seconds": 3.0},
        {"kind": "second_ruling", "turn": 2, "seat": BOB, "finding": "y", "decision": "overrule", "explanation": "It had resolved.", "losing": "Ann (0 life, rule 704.5a)",
         "seconds": 5.0, "of": {"turn": 2, "events": [3, 6], "findings": [0]}})), encoding="utf-8")
    (game / "report.json").write_text(json.dumps({"spared": {"nothing it could do": 3, "an ability it let resolve, activated again": 2}}), encoding="utf-8")
    seen = status(game)
    found = seen["questions"]
    assert [(row["subject"], row["asked"], row["yes"]) for row in found["by_subject"]] == [("a window with the stack empty", 1, 1), ("something on the stack, by name", 1, 0)]
    assert (found["then_did_nothing"], found["no_wake_followed"]) == (0, 0) and found["spared"] == {"nothing it could do": 3, "an ability it let resolve, activated again": 2}
    assert (seen["time"]["rulings"], seen["time"]["ruling_seconds"]) == (2, 8)
    text = render(seen)
    assert "  not asked, and passed for: 5 (3 for nothing it could do, 2 for an ability it let resolve, activated again)" in text
    assert "  turn 1 uphold (Ann contested): It was missed." in text
    assert "  turn 2 overrule (a finding about Bob that nobody had contested, before Ann (0 life, rule 704.5a) was removed): It had resolved." in text
    (game / "report.json").unlink()
    assert "not asked, and passed for" not in render(status(game))            # a game still being played has no report yet, and nothing is said of what nobody has counted


def test_a_modal_card_with_a_land_on_its_back_is_a_land_in_hand():
    """Game 7618: Gandalf held Sea Gate Restoration // Sea Gate, Reborn and no other land, and was reported as having none to play."""
    from fcsim.cards.model import Card
    from fcsim.play.status import lands_in_hand
    from fcsim.table.model import Game, Obj, Seat

    face = {"power": None, "toughness": None, "loyalty": None}
    sea_gate = Card.from_dict({
        "oracle_id": "x", "name": "Sea Gate Restoration // Sea Gate, Reborn", "layout": "modal_dfc", "mana_cost": "{4}{U}{U}{U}",
        "mana_value": 7.0, "type_line": "Sorcery // Land", "color_identity": ["U"], "keywords": [], "produced_mana": ["U"],
        "legality": "legal", "game_changer": False, "edhrec_rank": None, "price_usd": None, "scryfall_uri": "",
        "faces": [{**face, "name": "Sea Gate Restoration", "mana_cost": "{4}{U}{U}{U}", "type_line": "Sorcery",
                   "oracle_text": "Draw cards equal to the number of cards in your hand plus one."},
                  {**face, "name": "Sea Gate, Reborn", "mana_cost": "", "type_line": "Land",
                   "oracle_text": "As this land enters, you may pay 3 life. If you don't, it enters tapped.\n{T}: Add {U}."}]})
    cards = {sea_gate.name: sea_gate.table_facts()}
    hand = [Obj(id=n, uid=n, owner=0, controller=0, zone="hand", name=name, type_line=kind) for n, (name, kind) in
            enumerate(((sea_gate.name, "Sorcery"), ("Swords to Plowshares", "Instant")), start=1)]
    game = Game(seats=[Seat(0, "Gandalf", hand=[1, 2])], objects={obj.id: obj for obj in hand}, lookup=cards.get)
    assert lands_in_hand(game, 0) == [sea_gate.name]
