"""Triggers: what a player is told about a waiting one before it answers, and what the driver does so that none is missed."""

from __future__ import annotations

import json

import pytest
from test_briefing import _place
from test_hooks import OK, database, pod_by_hand, wherever_bound  # noqa: F401 - `database` is the fixture
from test_plan import Scripted
from test_tools import seat_tools

from fcsim.agents import FakeRunner
from fcsim.audit import Auditor, build
from fcsim.play.hooklib import HookLibrary, describe_cards
from fcsim.tools import scripting

COUNTER = [{"op": "counters", "on": "self", "kind": "+1/+1", "delta": 1}]
MOTHMAN = "Whenever one or more nonland cards are milled, put a +1/+1 counter on each of up to X target creatures."


@pytest.mark.parametrize("text, script, targets", [
    (MOTHMAN, COUNTER, None),                                                        # the text speaks of a target
    ("Whenever enchanted creature attacks, put a +1/+1 counter on it.", COUNTER, None),
    ("At the beginning of your upkeep, put a +1/+1 counter on this creature.", COUNTER, None),       # nothing against it
    ("At the beginning of your upkeep, put a +1/+1 counter on this creature.", COUNTER, [{"seat": 1}]),
    ("At the beginning of your upkeep, put a +1/+1 counter on this creature.", [{"op": "win_the_game"}], None),
    ("At the beginning of your upkeep, you gain 1 life.", [{"life": {"who": "you", "delta": 1}}], None),   # written the short way: taken
])
def test_the_driver_says_no_to_exactly_the_scripts_the_table_refuses(text, script, targets):
    table, tools, _ = seat_tools()
    arguments = {"text": text, "script": script, **({"targets": targets} if targets else {})}
    refused = table.act(0, "add_trigger", dict(arguments)).get("error", {}).get("code") == "bad_script"
    assert (scripting.refusal(text, script, targets) is not None) == refused
    # Through its tools the player is never refused for it: the script is left out before the call, and the result says so.
    table, tools, _ = seat_tools()
    result = tools.call("r1", "add_trigger", dict(arguments))
    assert result["ok"] and ("script_ignored" in result) == refused and bool(table.events[-2]["args"].get("script")) == (not refused)
    assert not any(call["error"] for call in tools.calls)


def test_a_waiting_trigger_is_marked_with_whether_a_script_may_resolve_it_and_what_the_table_did_not_check(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    bowmasters = ("When this creature enters and whenever an opponent draws a card except the first one they draw in each of their draw steps, "
                  "this creature deals 1 damage to any target. Then amass Orcs 1. (because a card was drawn)")
    table.queue_trigger(me, MOTHMAN)
    table.queue_trigger(me, "At the beginning of your upkeep, you gain 1 life.")
    table.queue_trigger(me, bowmasters, of={"turn": 1, "events": [1, 2], "findings": [0]})   # as the driver queues one for an auditor's finding, naming it
    told = pod.sitting.briefing(me).split("YOUR TRIGGERS WAITING TO GO ON THE STACK")[1].split("\n\n")[0].splitlines()
    assert 'targets", which a script cannot name: resolve it by hand)' in told[1] or 'target", which a script cannot name' in told[1]
    assert told[1].count("script: no") == 1 and told[2].endswith("| script: yes") and "script: no" in told[3]
    assert 'the table did not check "except the first one they draw in each of their draw steps"' in told[3] and "did not check" not in told[2]
    assert told[4] == "What set them off: the auditor found that a trigger had been missed, and the table has put it in front of you."
    assert table.events[-1]["args"]["of"] == {"turn": 1, "events": [1, 2], "findings": [0]}       # the journal holds which finding it was queued for
    assert scripting.unchecked("When The One Ring enters, if you cast it, you gain protection from everything until your next turn.") == "if you cast it"
    assert scripting.unchecked("Whenever you cast an instant or sorcery spell, create a 2/2 Drake. If you do, draw a card.") is None
    # The question asked without tools carries the same marks, and a script offered for a "no" is never sent to the table:
    # the seat is woken to resolve that trigger by hand instead.
    handles = [t["handle"] for t in table.view(me)["waiting_triggers"]]
    answers = {"triggers": [{"pending": handles[0], "action": "script", "script": COUNTER, "because": "scripted"}]}
    pod.sitting.roles.seats[me] = Scripted(answers={"triggers": answers})
    before = len(table.events)
    assert pod.questions.waiting_triggers(me) is False and len(table.events) == before
    assert "script: no" in pod.sitting.roles.seats[me].prompts[0] and 'only for a trigger marked "script: yes"' in pod.sitting.roles.seats[me].prompts[0]


def test_a_draw_the_table_made_for_the_turn_is_said_to_be_the_tables_own(database, tmp_path):  # noqa: F811
    from fcsim.play import moments
    pod = pod_by_hand(database, tmp_path)
    table = pod.sitting.table
    events = [{"n": 0, "seat": 1, "tool": "pass_priority", "step": "upkeep", "public": ["Pir passes priority."]}]
    table.events, kept = events, table.events
    table.game.turn.step = "draw"
    assert "what the table did by itself as the draw step began" in moments.set_off(table)
    table.events = [{"n": 0, "seat": 1, "tool": "act", "step": "draw", "public": ["Pir acts: draws two."]}]
    assert moments.set_off(table).startswith("What set them off: event 0 (Pir, act, draw step): Pir acts")
    table.events = kept
    table.queue_trigger(table.game.turn.active, "When this creature enters, draw a card. (because Elvish Visionary entered)")   # as the driver queues one for a permanent hooked late
    assert moments.set_off(table) == "What set them off: the table learned what this permanent triggers on after it had entered, and puts its trigger in front of you now."


def test_a_permanent_that_arrives_on_anothers_turn_is_seen_to_by_its_controller_whoevers_wake_was_ending(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, active = pod.sitting.table, pod.sitting.table.game.turn.active
    owner = table.game.turn_order_from(active)[1]
    study, = _place(table, owner, "battlefield", {"card": "Rhystic Study", "new": True})     # as if flashed in: nothing written for it yet
    table.act(active, "pass_priority")
    assert table.expected() == [(owner, "priority")]
    # The active player's wake is being wound up: the table is not theirs, so the wake ends, and nothing is counted as seen to.
    assert pod.scheduler.settle(active) == "wake" and study.id not in pod.scheduler.greeted
    assert pod.scheduler.settle() == "wake" and table.expected() == [(owner, "priority")] and pod.scheduler.arrived == {owner: ["Rhystic Study"]}
    seen = []
    pod.sitting.roles.seats[owner] = Scripted(lambda tool, prompt: seen.append(prompt) or tool("pass_priority"))
    with pod.sessions.serving():
        pod.sessions.wake(owner, "priority")
    assert "You have priority because Rhystic Study came under your control this turn" in seen[0] and "add_trigger" in seen[0]
    assert pod.scheduler.arrived == {} and study.id in pod.scheduler.greeted


def test_an_audit_that_begins_inside_a_turn_is_given_the_part_of_the_turn_audited_before(database):  # noqa: F811
    scenario = {"id": "two-stretches", "about": "", "battlefield": {"Ann": [{"card": "Island", "count": 4}]}, "hand": {"Ann": ["Sol Ring", "Arcane Signet"]},
                "script": [], "expect": {}}
    table, runner = build(scenario, database)
    auditor = Auditor(FakeRunner([OK]), database)
    whole = auditor.snapshot(table)
    runner.step(0, "cast", {"card": "@Sol Ring", "payment": {"tap": ["@Island"]}, "resolves": "auto_permanent"})
    later = auditor.snapshot(table)
    runner.step(0, "pass_priority")
    runner.step(1, "pass_priority")
    assert "EARLIER THIS TURN" not in auditor.prompt(table, whole)
    told = auditor.prompt(table, later)
    earlier = told.split("EARLIER THIS TURN (audited already; not yours to judge)\n")[1].split("\n\nTHE TABLE BEFORE")[0]
    assert "Ann casts Sol Ring" in earlier and "Ann casts Sol Ring" not in told.split("WHAT WAS DONE")[1].split("THE TABLE NOW")[0]
    from fcsim.audit import SYSTEM_PROMPT
    assert "EARLIER THIS TURN, when it is given" in SYSTEM_PROMPT and "Report nothing in it." in SYSTEM_PROMPT


def test_cards_are_described_before_a_game_several_to_a_call_and_only_those_the_library_lacks(database, tmp_path):  # noqa: F811
    library = HookLibrary(tmp_path / "hooks.json", database)
    names = ["Rhystic Study", "Halimar Depths", "Tymna the Weaver", "Sol Ring", "Opt", "Island", "No Such Card"]
    assert library.undescribed(database.find(n) for n in names[:-1]) == ["Halimar Depths", "Rhystic Study", "Tymna the Weaver"]
    study = {"kind": "event_trigger", "text": "Whenever an opponent casts a spell, you may draw a card unless that player pays {1}.",
             "on": {"event": "cast", "who": "opponent"}}
    depths = {"kind": "event_trigger", "text": "When this land enters, look at the top three cards of your library, then put them back in any order.",
              "on": {"event": "enters"}}
    tymna = [{"kind": "step_trigger", "step": "main2", "whose": "you", "text": "At the beginning of each of your postcombat main phases, you may pay X life.",
              "script": [{"op": "win_the_game"}]}, {"kind": "made_up", "text": "Not a kind of hook."}]
    runner = FakeRunner([{"cards": [{"name": "Rhystic Study", "hooks": [study]}, {"name": "Halimar Depths", "hooks": [depths]}, {"name": "Black Lotus", "hooks": []}]},
                         {"cards": [{"name": "Tymna the Weaver", "hooks": tymna}]}])
    said = []
    done = describe_cards(names, Auditor(runner, database), library, batch=2, echo=said.append)
    assert done == {"asked": ["Rhystic Study", "Halimar Depths", "Tymna the Weaver"], "written": ["Halimar Depths", "Rhystic Study", "Tymna the Weaver"],
                    "incomplete": [], "already": 3, "unknown": ["No Such Card"]}
    assert len(runner.asked) == 2 and "Rhystic Study {2}{U}" in runner.asked[0]["prompt"] and "Tymna" not in runner.asked[0]["prompt"]
    assert "- event_trigger: an ability that triggers on something happening" in runner.asked[0]["system"] and len(said) == 2
    kept = json.loads((tmp_path / "hooks.json").read_text())
    assert set(kept) == {"Rhystic Study", "Halimar Depths", "Tymna the Weaver"}                     # nothing for a card it was not asked about
    assert kept["Halimar Depths"][0]["on"] == {"event": "enters", "who": "you", "self": True} and kept["Rhystic Study"][0]["controller"] == "its controller"
    assert kept["Tymna the Weaver"] == [{"controller": "its controller", "kind": "step_trigger", "step": "main2", "whose": "its controller",
                                         "text": tymna[0]["text"]}]                                 # the script the table cannot run is not kept
    # Described once: a second run asks nothing, and a game that begins with this library has them from the moment they arrive.
    again = HookLibrary(tmp_path / "hooks.json", database)
    assert describe_cards(names, Auditor(FakeRunner([]), database), again)["asked"] == [] and again.undescribed(database.find(n) for n in names[:-1]) == []


def test_the_deck_describe_command_has_the_auditor_write_a_lists_hooks_into_the_library(database, tmp_path, capsys, monkeypatch):  # noqa: F811
    from fcsim import cli
    (tmp_path / "scryfall").mkdir()
    (tmp_path / "scryfall" / "cards.sqlite").write_bytes(database.path.read_bytes())
    monkeypatch.setenv("FCSIM_DATA", str(tmp_path))
    (tmp_path / "deck.txt").write_text("98 Island\n1 Rhystic Study\n\n1 Talrand, Sky Summoner\n", encoding="utf-8")
    study = {"kind": "event_trigger", "text": "Whenever an opponent casts a spell, you may draw a card unless that player pays {1}.", "on": {"event": "cast", "who": "opponent"}}
    made = []

    def auditor(backend, **options):
        made.append({"backend": backend, **options})
        return FakeRunner([{"cards": [{"name": "Rhystic Study", "hooks": [study]}]}], options["budget"])    # it leaves Talrand out
    wherever_bound(monkeypatch, "make_runner", auditor)
    assert cli.main(["deck", "describe", str(tmp_path / "deck.txt")]) == 0
    said = capsys.readouterr().out
    assert "describing Talrand, Sky Summoner, Rhystic Study ..." in said and "1 of the 2 cards asked about are now in" in said and "1 needed nothing written" in said
    assert "Left out by the auditor, to be written by the first audit that meets them: Talrand, Sky Summoner." in said
    assert made[0]["effort"] == "medium" and made[0]["budget"].max_calls == 20                              # the auditor's effort, unless another is asked for
    kept = json.loads((tmp_path / "hooks.json").read_text())                                                # where a game looks for them
    assert set(kept) == {"Rhystic Study"} and kept["Rhystic Study"][0]["on"] == {"event": "cast", "who": "opponent"}
    assert cli.main(["deck", "describe", str(tmp_path / "missing.txt")]) == 2


def test_a_game_says_at_its_start_how_many_of_its_cards_the_hook_library_does_not_describe(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    assert "Talrand, Sky Summoner" in pod.sitting.report["undescribed_cards"] and "Island" not in pod.sitting.report["undescribed_cards"]


def test_a_wake_that_only_carries_something_out_goes_to_the_bookkeeping_runner_if_there_is_one(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    keeper, pilot = Scripted(lambda tool, _: tool("skip_trigger", pending=table.view(me)["waiting_triggers"][0]["handle"], because="scripted")), Scripted()
    pod.sitting.roles.seats[me], pod.sitting.roles.bookkeeping = pilot, [keeper] * 3
    table.queue_trigger(me, "At the beginning of your upkeep, you gain 1 life.")
    with pod.sessions.serving():
        pod.sessions.wake(me, "triggers")
        pod.sessions.wake(me, "priority")
    assert len(keeper.prompts) == 1 and "triggered abilities are waiting" in keeper.prompts[0] and len(pilot.prompts) == 1


def test_the_script_vocabulary_a_player_is_given_is_stated_once_and_names_every_operation_the_table_runs():
    from fcsim.play import questions
    from fcsim.table import scripts
    from fcsim.tools import PLAYER_TOOLS
    assert scripting.VOCABULARY.startswith(scripts.signatures())   # the operations and their fields are the table's own to list, from what checks a script
    assert all("is not one of" not in scripts.problem([{"op": signature.split(" {")[0]}]) for signature in scripts.signatures().split("; "))
    assert all(f'"{word}"' in scripting.VOCABULARY for word in ("self", "token", "you", "each_opponent", "each_player", "that_player", "that_many", "minus_that_many"))
    assert scripting.VOCABULARY in next(t for t in PLAYER_TOOLS if t["name"] == "add_trigger")["description"]
    assert "scripting.VOCABULARY" in __import__("inspect").getsource(questions.Questions.waiting_triggers)
