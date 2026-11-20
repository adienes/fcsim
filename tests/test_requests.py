"""A seat carries out its own part of another player's effect, in the answer it gives: scripted seats on a small table.

In one game Torment of Hailfire had two opponents choose nine times between a sacrifice, a discard and 3 life. Each
answered in words, in a session of its own; the caster was woken to carry their choices out and could not name the
card one of them had chosen to discard, so the discard was never made, and the auditor found it a turn later.

The table takes an `act` from a seat it is asking, for what is that seat's own; the seat gives those changes with its
answer, and the table commits both together.
"""

from __future__ import annotations

import json
import re

from test_hooks import pod_by_hand
from test_plan import Scripted

from fcsim.table import Table, ops

TORMENT = "Each opponent loses 3 life unless that player sacrifices a nonland permanent of their choice or discards a card."
QUESTION = "A made-up Torment: sacrifice a nonland permanent, discard a card, or lose 3 life?"


def test_a_library_search_and_shuffle_commit_only_with_the_owners_accepted_answer(database, tmp_path):
    table = pod_by_hand(database, tmp_path).sitting.table
    caster = table.game.turn.active
    owner = (caster + 1) % 3
    assert table.act(caster, "add_trigger", {"text": "Another player searches their library for a basic land."})["ok"]
    while table.game.stack:
        assert table.act(table.expected()[0][0], "pass_priority")["ok"]
    chat = table.act(caster, "say", {"to": [owner], "text": "Please search your library for a basic land."})
    assert "request_choice" in chat["private"][0] and table.expected() == [(caster, "resolution")]
    ask = {"op": "request_choice", "seats": [owner], "prompt": "Find a basic land, put it onto the battlefield tapped, then shuffle.",
           "options": ["found", "failed to find"]}
    assert table.act(caster, "resolve", {"mutations": [ask]})["ok"]
    assert table.act(caster, "finish_resolution")["error"]["code"] == "not_your_pen"
    land = table.game.objects[table.game.seats[owner].library[0]].name
    q = table.view(owner)["questions"][0]["handle"]
    args = {"request": q, "answer": "found", "mutations": [{"op": "move", "from": {"zone": "library", "name": land},
                                                           "to": "battlefield", "enters": {"tapped": True}}, {"op": "shuffle"}]}
    before, count = table.game.to_dict(), len(table.events)
    assert table.act(owner, "answer", {**args, "answer": "invalid"})["error"]["code"] == "bad_answer"
    assert table.game.to_dict() == before and len(table.events) == count
    clean = Table.replay(table.config, table.events, card_lookup=table.card_lookup)
    assert clean.act(owner, "answer", {**args, "request": clean.view(owner)["questions"][0]["handle"]})["ok"]
    wake = table.open_wake(owner)
    accepted = table.call(wake, "search", "answer", args)
    assert accepted["ok"] and table.call(wake, "search", "answer", args) == accepted
    assert len(table.events) == count + 1 and table.events[-1]["random"] == clean.events[-1]["random"]
    assert table.game.to_dict() == clean.game.to_dict() and table.expected() == [(caster, "resolution")]
    permanent, = table.view(owner)["battlefield"]
    assert permanent["name"] == land and permanent["controller"] == owner and permanent["tapped"]
    assert Table.replay(table.config, table.events, card_lookup=table.card_lookup).game.to_dict() == table.game.to_dict()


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


def test_a_payment_request_from_a_resolving_effect_spends_the_quick_respondents_chosen_source(database, tmp_path):
    pod = pod_by_hand(database, tmp_path)
    table = pod.sitting.table
    caster = table.game.turn.active
    payer = (caster + 1) % 3
    table.patch([{"op": "create_token", "controller": payer, "token": {"name": "Treasure", "types": "Artifact — Treasure"}}], "a mana source for the payer")

    def resolve(tool, _):
        tool("add_trigger", text="An effect asks for a mana payment.")
        result = tool("resolve", mutations=[{"op": "request_choice", "seats": [payer], "prompt": "Pay one mana?", "mana_cost": "{1}"}])
        assert "Treasure is sacrificed" in result["carry_on"]
        tool("resolve", finish=True)

    pod.sitting.roles.seats[caster] = Scripted(resolve)
    respondent = pod.sitting.roles.seats[payer] = Scripted(answers={"answer": {"answer": "pay", "mana_sources": ["Treasure"], "why": "Prevent the effect."}})
    with pod.sessions.serving():
        pod.sessions.wake(caster, "priority")
    assert "Answer pay to spend {1} now" in respondent.prompts[0]
    assert [e["tool"] for e in table.events if e["tool"] in ("act", "answer")] == ["answer"]
    assert not any(o.zone == "battlefield" and o.name == "Treasure" for o in table.game.objects.values())
    assert table.game.resolution is None and Table.replay(table.config, table.events, card_lookup=table.card_lookup).game.to_dict() == table.game.to_dict()


def test_each_seat_asked_answers_with_one_question_and_makes_its_own_change_and_the_asker_is_told(database, tmp_path):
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
    asked = runners[0].prompts[0]
    assert "you carry out yourself, now: give those changes as `mutations`" in asked and f"is {pod.sitting.names[me]}'s to do" in asked
    # What the question says a seat may change is what the table lets it: the mutations the registry marks as its own, and nothing of another player's.
    own = asked.split("your mana), with ")[1].split(": the table refuses anything else")[0].split(", ")
    assert own == [name for name, known in ops.MUTATIONS.items() if known.own] and {"move", "life", "reveal", "mana", "counters"} <= set(own)
    assert discarded == 1 and len(game.seats[first].hand) == 6 and game.seats[second].life == 37
    assert re.search(r"answered \"I discard c\d+\.\", and made its own changes: \w+ moves (Forest|Island) from \w+'s hand to \w+'s graveyard", told["carry_on"])
    assert "answered \"I lose 3 life.\", and made its own changes:" in told["carry_on"] and "is at 37 life" in told["carry_on"]
    made = [(e["seat"], e["tool"]) for e in table.events if e["tool"] in ("act", "answer")]
    assert made == [(first, "answer"), (second, "answer")]
    assert asker.results[2]["ok"] and game.resolution is None and not pod.sitting.report["wakes"][0]["tool_errors"]
    assert pod.sitting.report["wakes"][0]["tool_calls"] == 3
    # The journal replays: the seats' own changes are calls the table accepted.
    again = Table.replay(table.config, table.events, card_lookup=table.card_lookup)
    assert again.game.to_dict() == game.to_dict()


def test_a_seat_that_wants_its_tools_answers_in_a_session_with_its_own_change_in_the_same_call(database, tmp_path):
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
    assert len(table.game.seats[first].graveyard) == 1 and "give those changes as `mutations`" in asked.prompts[1]
    with pod.sessions.serving():
        pod.sitting.roles.seats[me] = Scripted(lambda tool, _: tool("resolve", finish=True))
        pod.sessions.wake(me, "resolution")
    heard = pod.sitting.roles.seats[me].prompts[0]
    assert "Your spell or ability is resolving: carry out its effect. The players you asked have answered." in heard
    assert "and made its own changes" in heard and json.dumps(discards(asked.prompts[1])["answer"]) in heard


def test_a_seat_that_answers_may_change_only_what_is_its_own_and_one_that_says_only_words_leaves_the_rest_to_the_asker(database, tmp_path):
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    first, second = (me + 1) % 3, (me + 2) % 3
    greedy = {"answer": "I lose 3 life.", "mutations": [{"op": "life", "seat": me, "delta": -3}], "why": "let the asker pay"}
    runners = [Scripted(lambda tool, prompt: tool("answer", request=re.search(r"^- \[(q\d+)\] from", prompt, re.M)[1], answer="I lose 3 life."), answers={"answer": greedy}),
               Scripted(answers={"answer": {"answer": "I lose 3 life.", "why": "words alone"}})]
    asker = Scripted(asks([first, second]))
    pod.sitting.roles.seats[:] = [asker if seat == me else runners[seat == second] for seat in range(3)]
    with pod.sessions.serving():
        pod.sessions.wake(me, "priority")
        # Another player's life is not the asked seat's to change: the table refuses it, nothing is answered, and the seat is woken with its tools.
        assert pod.sitting.report["triage"][0]["refused"] == "not_yours" and table.game.seats[me].life == 40 and table.expected() == [(first, "request")]
        assert pod.scheduler.settle() == "wake"
        pod.sessions.wake(first, "request")
        assert pod.scheduler.settle() == "wake" and table.expected() == [(me, "resolution")]
        pod.sitting.roles.seats[me] = Scripted(lambda tool, _: tool("resolve", finish=True))
        pod.sessions.wake(me, "resolution")
    heard = pod.sitting.roles.seats[me].prompts[0]
    assert heard.count("changed nothing at the table: whatever that has it do is still to be done") == 2
    assert [seat.life for seat in table.game.seats] == [40, 40, 40]
