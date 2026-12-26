"""A whole turn in one call: the plan tool, played by scripted seats through the real MCP server."""

from __future__ import annotations

import json
import urllib.request

from test_briefing import _place
from test_hooks import anyone_could_act, pod_by_hand  # noqa: F401 - `anyone_could_act` is a fixture

from fcsim.agents import Budget, Reply
from fcsim.table import Table


class Scripted:
    """A seat played by a script. A session with tools runs the next of `turns`, each a function given `tool(name, **arguments)`
    and the prompt; a question without tools is answered from `answers` by the schema's first required key, or declined."""

    model, backend = "scripted", "scripted"

    def __init__(self, *turns, answers: dict | None = None):
        self.turns, self.answers, self.budget, self.prompts, self.results = list(turns), answers or {}, Budget(max_calls=500), [], []

    def ask(self, system: str, prompt: str, *, tools=None, schema: dict | None = None, **_) -> Reply:
        self.budget.begin()
        self.prompts.append(prompt)
        if tools is None:
            key = (schema or {}).get("required", [""])[0]
            quiet = {"respond": {"respond": False, "ask_again": False, "why": "scripted"}, "act": {"act": False, "why": "scripted"},
                     "keep": {"keep": True, "bottom": [], "why": "scripted"}, "triggers": {"triggers": []}, "reply": {"reply": ""},
                     "accept": {"accept": True, "why": "scripted"}}
            answer = self.answers.get(key, quiet.get(key, {}))
            return Reply(data=answer(prompt) if callable(answer) else answer, text="", cost_usd=0.0, seconds=0.1, model=self.model)
        count = [0]

        def tool(name: str, **arguments) -> dict:
            count[0] += 1
            request = urllib.request.Request(tools.url, data=json.dumps(
                {"jsonrpc": "2.0", "id": count[0], "method": "tools/call", "params": {"name": name, "arguments": arguments}}).encode(),
                headers={**tools.headers, "Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=10) as response:
                self.results.append(json.loads(json.loads(response.read())["result"]["content"][0]["text"]))
            return self.results[-1]
        if self.turns:
            self.turns.pop(0)(tool, prompt)
        return Reply(data=None, text="scripted", cost_usd=0.0, seconds=0.1, model=self.model)


def main_phase(database, tmp_path):
    """A driver in the first player's main phase: three untapped lands and a creature that can attack on its side, two
    artifacts in its hand beside its land for the turn. Returns the pod, the seat and its handles by card name."""
    pod = pod_by_hand(database, tmp_path)
    table: Table = pod.sitting.table
    me = table.game.turn.active
    _place(table, me, "battlefield", {"card": "Island", "count": 3})
    _place(table, me, "battlefield", "Llanowar Elves")
    _place(table, me, "hand", "Sol Ring")
    _place(table, me, "hand", "Arcane Signet")
    view = table.view(me)
    at = {c["name"] + ("" if c["name"] not in seen else "#2"): c["handle"] for seen in [set()]
          for c in [*view["battlefield"], *view["seats"][me]["hand"]["cards"]] if c["name"] not in seen or not seen.add(c["name"])}
    lands = [c["handle"] for c in view["battlefield"] if c["name"] == "Island"]
    at["land"] = next(c["handle"] for c in view["seats"][me]["hand"]["cards"] if c["name"] in ("Island", "Forest"))
    return pod, me, at, lands


def the_turn(at: dict, lands: list[str], victim: int) -> list[dict]:
    """A land, two spells and an attack, then the pass that ends the turn: the calls a pilot makes in a main phase."""
    return [{"tool": "play_land", "args": {"card": at["land"]}},
            # The land just played is tapped by the handle it had in hand: the table follows it, and so does the plan.
            {"tool": "cast", "args": {"card": at["Sol Ring"], "payment": {"tap": [at["land"]]}, "resolves": "auto_permanent"}},
            {"tool": "cast", "args": {"card": at["Arcane Signet"], "payment": {"tap": [lands[0], lands[1]]}, "resolves": "auto_permanent"}},
            {"tool": "declare_attackers", "args": {"attacks": [{"attacker": at["Llanowar Elves"], "target": {"seat": victim}}], "until": "main2"}},
            {"tool": "pass_priority", "args": {"until": "cleanup", "notes": "Turn 1: Sol Ring, Signet, Elves in for 1."}}]


def play(pod, seat: int, runner: Scripted, others: Scripted | None = None) -> dict:
    """One wake of `seat`, played by `runner` through the MCP server, the other seats answering as `others` does."""
    pod.sitting.roles.seats[:] = [runner if index == seat else (others or Scripted()) for index in range(pod.sitting.count)]
    with pod.sessions.serving():
        pod.sessions.wake(seat, "priority")
    return pod.sitting.report["wakes"][-1]


def test_a_main_phase_of_a_land_two_spells_and_an_attack_is_one_plan_where_it_was_five_calls(database, tmp_path):
    counts, journals = {}, {}
    for how in ("plan", "by hand"):
        pod, me, at, lands = main_phase(database, tmp_path / how.replace(" ", "-"))
        victim = (me + 1) % 3
        steps = the_turn(at, lands, victim)
        script = (lambda tool, _, steps=steps: tool("plan", steps=steps)) if how == "plan" else (lambda tool, _, steps=steps: [tool(s["tool"], **s["args"]) for s in steps])
        runner = Scripted(script)
        wake = play(pod, me, runner)
        game = pod.sitting.table.game
        assert not wake["tool_errors"] and game.seats[victim].life == 39 and game.turn.land_plays == 1
        assert {"Sol Ring", "Arcane Signet"} <= {game.objects[i].name for i in game.battlefield} and "Elves in for 1" in pod.sitting.table.notes[me]
        assert pod.sitting.table.awaiting_audit and game.control.detail["resume"]["do"] == "next_turn"      # the turn is over, and waits for its audit
        counts[how] = wake["tool_calls"]
        made = [(e["tool"], e["args"]) for e in pod.sitting.table.events if e["seat"] == me and e["step"] not in ("setup", "upkeep", "draw")]
        # The journal holds the explicit calls, however they were asked for: the pass that reaches the attack, the pass after each cast.
        assert [tool for tool, _ in made][:8] == ["play_land", "cast", "pass_priority", "cast", "pass_priority", "pass_priority", "declare_attackers",
                                                  "pass_priority"] and [tool for tool, _ in made][-2:] == ["write_notes", "pass_priority"]
        assert made[5][1] == {"until": "declare_attackers"} and "plan" not in {e["tool"] for e in pod.sitting.table.events}
        journals[how] = [(e["seat"], e["tool"], e["args"]) for e in pod.sitting.table.events]
        if how == "plan":
            result = runner.results[-1]
            assert result["plan"] == {"steps": 5, "made": 5} and [r["tool"] for r in result["results"]] == [s["tool"] for s in steps]
            assert result["results"][1]["renamed"] == {at["land"]: result["results"][1]["renamed"][at["land"]]} and "wake" in result
            record = json.loads((pod.sitting.directory.path / f"transcript-seat-{me}.jsonl").read_text().splitlines()[-1])["calls"]
            assert record[0]["tool"] == "plan" and record[0]["plan"]["made"] == 5 and all(c["within"] for c in record[1:])
    assert counts == {"plan": 1, "by hand": 5} and journals["plan"] == journals["by hand"]      # one round trip for five, and the same game


def test_a_pass_until_the_step_a_seat_is_already_in_leaves_it_there(database, tmp_path):
    """Game 6833, turns 31 and 38: a plan began "pass until main1" after the table had already brought its seat to its main phase.
    Taken as a pass it left the phase, and the plan went on in the beginning of combat, where it cast a creature and then a
    sorcery (FINDINGS.md, F55)."""
    pod, me, at, lands = main_phase(database, tmp_path)
    steps = [{"tool": "pass_priority", "args": {"until": "main1"}},
             {"tool": "cast", "args": {"card": at["Sol Ring"], "payment": {"tap": [lands[0]]}, "resolves": "auto_permanent"}}]
    runner = Scripted(lambda tool, _: tool("plan", steps=steps))
    play(pod, me, runner)
    game, events = pod.sitting.table.game, pod.sitting.table.events
    assert next(e for e in events if e["tool"] == "cast")["step"] == "main1" and "Sol Ring" in {game.objects[i].name for i in game.battlefield}
    assert not [e for e in events if e["seat"] == me and e["tool"] == "pass_priority" and e["args"].get("until") == "main1"]
    told = runner.results[-1]
    assert told["plan"]["made"] == 2 and "already your main1 step" in told["results"][0]["lints"][0]


def test_a_plan_stops_after_a_step_that_showed_a_card_and_says_what_was_not_made(database, tmp_path):
    pod, me, at, _ = main_phase(database, tmp_path)
    steps = [{"tool": "act", "args": {"because": "A made-up effect: draw a card.", "mutations": [{"op": "draw", "count": 1}]}},
             {"tool": "play_land", "args": {"card": at["land"]}}, {"tool": "cast", "args": {"card": at["Sol Ring"]}}]
    runner = Scripted(lambda tool, _: tool("plan", steps=steps))
    play(pod, me, runner)
    result = runner.results[0]
    assert result["plan"]["made"] == 1 and result["plan"]["not_made"] == ["play_land", "cast"] and pod.sitting.table.game.turn.land_plays == 0
    assert "step 1 (`act`) showed you " in result["plan"]["stopped"] and "decide the rest knowing that" in result["plan"]["stopped"]
    assert result["results"][0]["private"] and "wake" not in result
    # It goes on from there: the table as it now stands comes with the result, the card it drew in its hand.
    assert "The table is waiting for you: You have priority." in result["carry_on"] and "YOUR HAND" in result["table"]
    assert result["pen"] == {"kind": "priority", "seats": [me]}


def test_a_plan_stops_at_a_refused_step_and_at_a_random_outcome(database, tmp_path):
    pod, me, at, lands = main_phase(database, tmp_path)
    steps = [{"tool": "play_land", "args": {"card": at["land"]}}, {"tool": "cast", "args": {"card": "c9999"}}, {"tool": "cast", "args": {"card": at["Sol Ring"]}}]
    die = [{"tool": "act", "args": {"because": "A made-up effect: roll a die.", "mutations": [{"op": "roll", "sides": 6}]}}, {"tool": "cast", "args": {"card": at["Sol Ring"]}}]
    # A shuffle is chance too, and shows nobody anything: a library searched and shuffled stopped five plans of one game.
    shuffle = [{"tool": "act", "args": {"because": "A made-up effect: shuffle.", "mutations": [{"op": "shuffle"}]}},
               {"tool": "cast", "args": {"card": at["Sol Ring"], "payment": "auto", "resolves": "auto_permanent"}}]
    runner = Scripted(lambda tool, _: [tool("plan", steps=steps), tool("plan", steps=die), tool("plan", steps=[{"tool": "get_view"}]), tool("plan", steps=[]),
                                        tool("plan", steps=shuffle)])
    wake = play(pod, me, runner)
    refused, random, unknown, empty, shuffled = runner.results
    assert refused["plan"] == {"steps": 3, "made": 1, "stopped": "step 2 (`cast`) was refused, and nothing after it was tried", "not_made": ["cast"]}
    assert refused["results"][1]["error"]["code"] == "unknown_handle" and pod.sitting.table.game.turn.land_plays == 1
    assert random["plan"]["stopped"] == "step 1 (`act`) had a random outcome: decide the rest knowing that"
    assert unknown["error"]["code"] == "bad_plan" and "`get_view`, which is not a tool a step can be" in unknown["error"]["message"]
    assert empty["error"]["code"] == "bad_plan" and wake["tool_calls"] == 5 and [c["error"] for c in wake["tool_errors"]] == ["unknown_handle", "bad_plan", "bad_plan"]
    assert shuffled["plan"] == {"steps": 2, "made": 2} and "Sol Ring" in {pod.sitting.table.game.objects[i].name for i in pod.sitting.table.game.battlefield}


def test_a_plan_is_interrupted_when_another_seat_responds(database, tmp_path, anyone_could_act):  # noqa: F811
    pod, me, at, lands = main_phase(database, tmp_path)
    steps = [{"tool": "cast", "args": {"card": at["Sol Ring"], "payment": {"tap": [lands[0]]}, "resolves": "auto_permanent"}},
             {"tool": "cast", "args": {"card": at["Arcane Signet"], "payment": {"tap": [lands[1], lands[2]]}, "resolves": "auto_permanent"}}]
    runner = Scripted(lambda tool, _: tool("plan", steps=steps))
    responder = Scripted(answers={"respond": {"respond": True, "ask_again": True, "why": "I will counter it."}})
    play(pod, me, runner, responder)
    result = runner.results[0]
    assert result["plan"] == {"steps": 2, "made": 1, "stopped": "after step 1 (`cast`) the table stopped waiting for you", "not_made": ["cast"]}
    assert "Stop calling tools" in result["wake"] and "table" not in result
    # The spell is on the stack and its caster has passed; the table waits for the player who said it would respond.
    game = pod.sitting.table.game
    assert [item.source_name for item in game.stack] == ["Sol Ring"] and pod.sitting.table.expected()[0][0] != me and pod.scheduler.settle() == "wake"
    assert "Arcane Signet" in {game.objects[i].name for i in game.seats[me].hand}


def test_a_plan_repeated_over_the_wire_acts_once(database, tmp_path):
    pod, me, at, _ = main_phase(database, tmp_path)
    pod.sitting.roles.seats[:] = [Scripted() for _ in range(3)]
    pod.sessions.current.update(tools=None)
    from fcsim.tools import SeatTools
    wake = pod.sitting.table.open_wake(me, "priority")
    pod.sessions.current.update(tools=SeatTools(pod.sitting.table, me, wake, database=database), token="t", wake=wake, seat=me, ended=False, replies=0, shown=set(), plans={})
    _, call = pod.sessions.tools_for("t")
    steps = [{"tool": "play_land", "args": {"card": at["land"]}}]
    first, events = call("7", "plan", {"steps": steps}), len(pod.sitting.table.events)
    assert first["plan"]["made"] == 1 and call("7", "plan", {"steps": steps}) == first and len(pod.sitting.table.events) == events


def test_status_counts_a_plan_as_one_round_trip_and_its_steps_as_the_calls_made_and_still_reads_a_wake_from_before(tmp_path):
    from fcsim.play.status import render, status
    game = tmp_path / "game"
    game.mkdir()
    (game / "config.json").write_text(json.dumps({"table": {"seats": [{"name": name} for name in ("Ann", "Bob")]}}), encoding="utf-8")
    (game / "events.jsonl").write_text(json.dumps({"n": 0, "tool": "setup", "turn": 3, "step": "main1"}) + "\n", encoding="utf-8")
    wake = {"turn": 3, "kind": "priority", "summary": "", "tool_errors": [], "forced": None, "seconds": 10.0}
    planned = {**wake, "seat": 0, "tool_calls": 2, "calls_made": 4, "calls": [
        {"tool": "get_view", "arguments": {}, "error": None},
        {"tool": "plan", "arguments": {"steps": []}, "error": None, "plan": {"steps": 4, "made": 3, "stopped": "step 3 (`cast`) was refused"}},
        {"tool": "play_land", "arguments": {}, "error": None, "within": "plan"}, {"tool": "cast", "arguments": {}, "error": None, "within": "plan"},
        {"tool": "cast", "arguments": {}, "error": "cannot_pay", "within": "plan"}]}
    passed = {**wake, "seat": 0, "turn": 4, "tool_calls": 1, "calls_made": 1, "calls": [
        {"tool": "plan", "arguments": {}, "error": None, "plan": {"steps": 1, "made": 1}}, {"tool": "pass_priority", "arguments": {}, "error": None, "within": "plan"}]}
    before = {**wake, "seat": 1, "tool_calls": 3, "calls": [{"tool": "get_view", "arguments": {}, "error": None}, {"tool": "cast", "arguments": {}, "error": None},
                                                             {"tool": "pass_priority", "arguments": {}, "error": None}]}   # every call a round trip, and no `calls_made`
    (game / "transcript-seat-0.jsonl").write_text(json.dumps(planned) + "\n" + json.dumps(passed) + "\n", encoding="utf-8")
    (game / "transcript-seat-1.jsonl").write_text(json.dumps(before) + "\n", encoding="utf-8")
    time = status(game)["time"]
    assert (time["wakes"], time["tool_calls"], time["calls_made"], time["plans"], time["calls_made_in_plans"], time["plans_stopped_short"]) == (3, 6, 8, 2, 4, 1)
    assert time["calls_by_tool"] == {"cast": 3, "get_view": 2, "pass_priority": 2, "play_land": 1} and "plan" not in time["calls_by_tool"]
    assert time["wakes_that_only_looked_and_passed"] == 1                         # the plan that only passed; a plan is no call of its own
    assert status(game)["by_turn"][3] == {"wakes": 2, "seconds": 20.0, "tool_calls": 5, "calls_made": 7}
    text = render(status(game))
    assert "6 round trips for 8 calls (2 plans made 4 of them, 1 stopped short)" in text and "BY TABLE TURN  wakes, model seconds, round trips, calls made" in text
    (game / "transcript-seat-0.jsonl").unlink()
    assert "3 tool calls;" in render(status(game))                                # a game from before plans reads as it did
