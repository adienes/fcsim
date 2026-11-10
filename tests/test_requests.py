"""A seat carries out its own part of another player's effect, in the answer it gives: scripted seats on a small table.

In one game Torment of Hailfire had two opponents choose nine times between a sacrifice, a discard and 3 life. Each
answered in words, in a session of its own; the caster was woken to carry their choices out and could not name the
card one of them had chosen to discard, so the discard was never made, and the auditor found it a turn later.

The table as it stands takes no change from a seat while it waits for that seat's answer (`act` is not among what a
seat may call for a question). The tests give the table that one permission, or take it away, to say what the driver
does either way; see `fcsim.tools.player.acts_while_asked`.
"""

from __future__ import annotations

import json
import re

import pytest
from test_hooks import database, pod_by_hand  # noqa: F401 - `database` is the fixture
from test_plan import Scripted

import fcsim.table.table as the_table

TORMENT = "Each opponent loses 3 life unless that player sacrifices a nonland permanent of their choice or discards a card."
QUESTION = "A made-up Torment: sacrifice a nonland permanent, discard a card, or lose 3 life?"


@pytest.fixture(params=[True, False], ids=["the table takes a change from a seat it asks", "the table takes none"])
def allowed(request, monkeypatch) -> bool:
    kinds = tuple(kind for kind in the_table._ALLOWED["act"] if kind != "request")
    monkeypatch.setitem(the_table._ALLOWED, "act", (*kinds, "request") if request.param else kinds)
    return request.param


def asks(others: list[int]):
    """The seat whose turn it is puts a made-up trigger on the stack, and as it resolves asks the others to choose."""
    def turn(tool, _):
        tool("add_trigger", text=TORMENT)
        tool("resolve", mutations=[{"op": "request_choice", "seats": others, "prompt": QUESTION}])
        tool("resolve", finish=True)
    return turn


def discards(prompt: str) -> dict:
    card = re.search(r"^- \[(c\d+)\]", prompt.split("YOUR HAND")[1], re.M)[1]
    return {"answer": f"I discard {card}.", "mutations": [{"op": "move", "obj": card, "to": "graveyard"}], "why": "a land I do not need"}


def test_each_seat_asked_answers_with_one_question_and_makes_its_own_change_and_the_asker_is_told(database, tmp_path, allowed):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    first, second = (me + 1) % 3, (me + 2) % 3
    runners = [Scripted(answers={"answer": discards}), Scripted(answers={"answer": lambda _: {
        "answer": "I lose 3 life.", "mutations": [{"op": "life", "seat": second, "delta": -3}], "why": "my hand is worth more"}})]
    asker = Scripted(asks([first, second]))
    pod.sitting.roles.seats[:] = [asker if seat == me else runners[seat == second] for seat in range(3)]
    with pod.sessions.serving():
        pod.sessions.wake(me, "priority")
    # One session, the asker's, and one question without tools for each seat it asked.
    assert [w["seat"] for w in pod.sitting.report["wakes"]] == [me] and [r["about"] for r in pod.sitting.report["triage"]] == [f"a question from {pod.sitting.names[me]}"] * 2
    assert "Another player's effect asks you to choose." in runners[0].prompts[0] and "QUESTIONS FOR YOU" in runners[0].prompts[0]
    told = asker.results[1]          # the call that asked comes back with the answers, in the same session
    assert "the table is waiting for you again" in told["carry_on"].lower() and "The players you asked have answered." in told["carry_on"]
    discarded, game = len(table.game.seats[first].graveyard), table.game
    if allowed:
        assert "you carry out yourself, now: give those changes as `mutations`" in runners[0].prompts[0]
        assert discarded == 1 and len(game.seats[first].hand) == 6 and game.seats[second].life == 37
        assert re.search(r"answered \"I discard c\d+\.\", and made its own changes: \w+ moves (Forest|Island) from \w+'s hand to \w+'s graveyard", told["carry_on"])
        assert "answered \"I lose 3 life.\", and made its own changes:" in told["carry_on"] and "is at 37 life" in told["carry_on"]
        made = [(e["seat"], e["tool"]) for e in table.events if e["tool"] in ("act", "answer")]
        assert made == [(first, "act"), (first, "answer"), (second, "act"), (second, "answer")]      # each its own explicit calls, the change before the answer
    else:
        assert "the player who asked carries it out" in runners[0].prompts[0] and "`mutations`" not in runners[0].prompts[0].split("QUESTIONS FOR YOU")[0]
        assert discarded == 0 and game.seats[second].life == 40
        assert told["carry_on"].count("changed nothing at the table: whatever that has it do is still to be done") == 2
        assert [(e["seat"], e["tool"]) for e in table.events if e["tool"] in ("act", "answer")] == [(first, "answer"), (second, "answer")]
    assert asker.results[2]["ok"] and game.resolution is None and not pod.sitting.report["wakes"][0]["tool_errors"]
    assert pod.sitting.report["wakes"][0]["tool_calls"] == 3
    # The journal replays: the seats' own changes are calls the table accepted.
    again = the_table.Table.replay(table.config, table.events, card_lookup=table.card_lookup)
    assert again.game.to_dict() == game.to_dict()


def test_a_seat_that_wants_its_tools_answers_in_a_session_with_its_own_change_in_the_same_call(database, tmp_path, allowed):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    first = (me + 1) % 3

    def in_a_session(tool, prompt):
        question = re.search(r"^- \[(q\d+)\] from", prompt, re.M)[1]
        tool("answer", request=question, **{key: value for key, value in discards(prompt).items() if key != "why"})
    asked = Scripted(in_a_session, answers={"answer": {"answer": "", "wake": True, "why": "I want to look at my graveyard first"}})
    asker = Scripted(asks([first]))
    pod.sitting.roles.seats[:] = [asker if seat == me else asked for seat in range(3)]
    with pod.sessions.serving():
        pod.sessions.wake(me, "priority")
        assert "Stop calling tools" in asker.results[1]["wake"] and table.expected() == [(first, "request")]
        assert pod.scheduler.settle() == "wake" and len(asked.prompts) == 1          # asked without tools once, and not again
        pod.sessions.wake(first, "request")
    answer = asked.results[0]
    assert answer["ok"] and pod.sitting.report["wakes"][-1]["tool_calls"] == 1 and table.expected() == [(me, "resolution")]
    assert len(table.game.seats[first].graveyard) == (1 if allowed else 0)
    assert ("mutations_not_made" in answer) == (not allowed)
    assert ("give those changes as `mutations`" in asked.prompts[1]) == allowed
    with pod.sessions.serving():
        pod.sitting.roles.seats[me] = Scripted(lambda tool, _: tool("resolve", finish=True))
        pod.sessions.wake(me, "resolution")
    heard = pod.sitting.roles.seats[me].prompts[0]
    assert "Your spell or ability is resolving: carry out its effect. The players you asked have answered." in heard
    assert ("and made its own changes" in heard) == allowed and json.dumps(discards(asked.prompts[1])["answer"]) in heard
