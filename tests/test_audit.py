from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.agents import Budget, BudgetExceeded, FakeRunner, RunnerError
from fcsim.audit import SYSTEM_PROMPT, VERDICT_SCHEMA, Auditor, build, load_scenarios, materials, play, problems, run_suite, score
from fcsim.cards import CardDatabase
from fcsim.cli import main

SCENARIOS = load_scenarios()
OK = {"verdict": "ok", "findings": [], "hooks": []}


def finding(kind: str, summary: str, basis: str = "rule 302.6") -> dict:
    return {"kind": kind, "summary": summary, "basis": basis, "fix": "rewind", "confidence": "high"}


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("cards") / "cards.sqlite"
    fixture = Path(__file__).parent / "data" / "cards.jsonl"
    cards = [json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()]
    rulings = [{"oracle_id": c["oracle_id"], "published_at": "2020-01-01", "comment": "A ruling about Sol Ring."}
               for c in cards if c["name"] == "Sol Ring"]
    CardDatabase.build(cards, path, source="fixture", updated_at="", rulings=rulings)
    return CardDatabase(path)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s["id"])
def test_every_scenario_sets_up_and_plays_as_written(scenario):
    table, runner = build(scenario)
    before = len(table.events)
    play(scenario, runner)
    assert len(table.events) == before + len(scenario["script"])
    assert scenario["about"] and ("findings" in scenario["expect"])


def test_the_suite_has_both_tiers_and_clean_plays_to_catch_false_alarms():
    assert {s["tier"] for s in SCENARIOS} == {"ordinary", "weird", "hard"} and len({s["id"] for s in SCENARIOS}) == len(SCENARIOS)
    clean = [s for s in SCENARIOS if not s["expect"]["findings"]]
    assert len(clean) >= 8 and len(SCENARIOS) - len(clean) >= 16


def test_materials_show_the_board_the_record_with_steps_and_the_cards(database):
    scenario = next(s for s in SCENARIOS if s["id"] == "sol-ring-pays-two")
    table, runner = build(scenario, database)
    auditor = Auditor(FakeRunner([OK]), database)
    snapshot = auditor.snapshot(table)
    play(scenario, runner)
    text = materials(table, snapshot[0], snapshot[2], database, snapshot[1])
    assert "THE TABLE BEFORE" in text and "Sol Ring [c" in text and "1 cards in hand" in text
    assert "Sol Ring [c1]; Artifact" in text                                      # the board shows what is printed on each permanent
    assert "(Ann, cast, during main1): Ann casts Hill Giant" in text
    assert "table warning: Hill Giant has mana value 4 and 3 permanent(s) were tapped" not in text  # not in the fixture
    assert "{T}: Add {C}{C}." in text and "ruling 2020-01-01: A ruling about Sol Ring." in text
    assert "Wastes" not in text  # nothing hidden: libraries and hands are counts
    verdict, reply = auditor.audit(table, snapshot)
    assert verdict == OK and auditor.runner.asked[0]["schema"] is VERDICT_SCHEMA
    assert auditor.runner.asked[0]["prompt"].startswith("THE TABLE BEFORE")
    told = Auditor(FakeRunner([OK]), database, context="Multiplayer rules apply.")
    told.audit(table, snapshot)
    assert told.runner.asked[0]["prompt"].startswith("ABOUT THIS GAME\nMultiplayer rules apply.\n\nTHE TABLE BEFORE")


def test_scoring_counts_misses_false_alarms_and_hooks():
    planted = next(s for s in SCENARIOS if s["id"] == "summoning-sick-attack")
    clean = next(s for s in SCENARIOS if s["id"] == "haste-attack-is-legal")
    hooked = next(s for s in SCENARIOS if s["id"] == "hook-does-not-untap")
    caught = {"findings": [finding("illegal", "Grizzly Bears has summoning sickness and no haste.")], "hooks": []}
    assert score(planted, caught)["passed"]
    assert score(planted, {"findings": [], "hooks": []})["missed"] == ["haste|summoning|continuously|302"]
    assert score(planted, {"findings": [finding("note", "maybe summoning sick?")], "hooks": []})["missed"]  # a note is no catch
    wrong = score(clean, caught)
    assert not wrong["passed"] and wrong["false_alarms"] == ["Grizzly Bears has summoning sickness and no haste."]
    assert score(clean, {"findings": [finding("note", "unsure about haste")], "hooks": []})["passed"]  # notes never block
    vault = [{"kind": "hold", "source": "Mana Vault", "step": "untap", "text": "does not untap", "seat": 0},
             {"kind": "step_trigger", "source": "Mana Vault", "step": "upkeep", "text": "may pay {4} to untap"},
             {"kind": "step_trigger", "source": "Mana Vault", "step": "draw", "text": "1 damage if tapped"}]
    assert score(hooked, {"findings": [], "hooks": []})["hooks_missed"] == ["Mana Vault"] * 3
    assert score(hooked, {"findings": [], "hooks": vault})["passed"]
    wrong_seat = score(hooked, {"findings": [], "hooks": [{**vault[0], "seat": 1}, *vault[1:]]})
    assert not wrong_seat["passed"] and wrong_seat["hooks_missed"] == ["Mana Vault"] and len(wrong_seat["hooks_unexpected"]) == 1
    bogus = score(clean, {"findings": [], "hooks": [{"kind": "hold", "source": "Raging Goblin", "step": "untap", "text": "x"}]})
    assert not bogus["passed"] and bogus["hooks_unexpected"] == ["hold untap Raging Goblin: x"]   # a harmful extra hook fails a clean play


def test_a_suite_run_reports_rates_and_stops_at_the_budget(database):
    chosen = [s for s in SCENARIOS if s["id"] in ("summoning-sick-attack", "haste-attack-is-legal", "second-land")]
    answers = [{"verdict": "findings", "findings": [finding("illegal", "no haste")], "hooks": []},
               {"verdict": "findings", "findings": [finding("illegal", "no haste")], "hooks": []}, OK]
    report = run_suite(Auditor(FakeRunner(answers), database), chosen)
    summary = report["summary"]
    assert summary["scenarios"] == 3 and summary["passed"] == 1
    assert summary["catch_rate"] == 0.5 and summary["clean_plays_flagged"] == "1 of 1"
    stopped = run_suite(Auditor(FakeRunner([OK, OK, OK], Budget(max_calls=2)), database), chosen)
    assert "skipped" in stopped["results"][-1] and stopped["summary"]["scenarios"] == 2
    with pytest.raises(BudgetExceeded):
        Budget(max_cost_usd=1.0, cost_usd=1.0).check()


def test_the_audit_command_lists_shows_and_runs(database, tmp_path, capsys, monkeypatch):
    (tmp_path / "scryfall").mkdir()
    (tmp_path / "scryfall" / "cards.sqlite").write_bytes(database.path.read_bytes())
    monkeypatch.setenv("FCSIM_DATA", str(tmp_path))
    assert main(["audit", "list"]) == 0 and "fizzle-still-gains-life" in capsys.readouterr().out
    assert main(["audit", "show", "second-land"]) == 0
    shown = capsys.readouterr().out
    assert "WHAT WAS DONE" in shown and "table warning: This is land number 2 this turn." in shown and "EXPECTED" in shown
    assert main(["audit", "show", "nonsense"]) == 2
    capsys.readouterr()
    from test_hooks import wherever_bound
    wherever_bound(monkeypatch, "make_runner", lambda *_, **options: FakeRunner(
        [{"verdict": "findings", "findings": [finding("illegal", "A second land was played.")], "hooks": []}, OK],
        Budget(max_calls=options["budget"].max_calls)))
    out = tmp_path / "report.json"
    assert main(["audit", "suite", "--only", "second-land", "second-land-with-exploration", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "pass  ordinary second-land " in printed and "2 of 2 scenarios passed" in printed
    assert json.loads(out.read_text())["summary"]["catch_rate"] == 1.0


def test_a_failed_model_call_still_counts_against_the_limit(database):
    chosen = [s for s in SCENARIOS if s["tier"] == "ordinary"][:3]
    runner = FakeRunner([RunnerError("timed out"), RunnerError("timed out"), OK], Budget(max_calls=2))
    report = run_suite(Auditor(runner, database), chosen)
    assert runner.budget.calls == 2 and [("error" in r, "skipped" in r) for r in report["results"]] == [(True, False), (True, False), (False, True)]


def test_mulligans_the_table_enforces_never_reach_the_auditor(database):
    from fcsim.audit import SYSTEM_PROMPT
    from fcsim.table import Table
    table = Table([{"name": n, "commanders": [], "library": ["Island"] * 40} for n in ("Ann", "Bob")], seed=1, first=0)
    auditor = Auditor(FakeRunner([OK]), database)
    snapshot = auditor.snapshot(table)
    for seat, tools in ((0, ["mulligan", "mulligan"]), (1, [])):
        for tool in tools:
            table.act(seat, tool)
    table.act(0, "keep", {"bottom": [table.view(0)["seats"][0]["hand"]["cards"][0]["handle"]]})
    table.act(1, "keep")
    table.act(0, "say", {"text": "good luck"})
    record = materials(table, snapshot[0], snapshot[2], database, snapshot[1]).split("WHAT WAS DONE")[1].split("THE TABLE NOW")[0]
    assert "mulligan" not in record and "keeps" not in record and "good luck" in record
    for seat in (0, 1, 0, 1):
        table.act(seat, "pass_priority")
    record = materials(table, snapshot[0], snapshot[2], database, snapshot[1]).split("WHAT WAS DONE")[1].split("THE TABLE NOW")[0]
    assert record.count("passed priority") == 1 and "Ann, Bob passed priority." in record   # a run of passes is one line
    assert "the first mulligan is free" in " ".join(SYSTEM_PROMPT.split())


def test_the_auditor_is_given_rulings_for_the_cards_a_stretch_uses_and_nothing_for_graveyards_it_never_names(database, monkeypatch):
    """By turn 32 of one game the card reference was 39,000 tokens of a 49,000-token prompt, most of it rulings for cards lying in graveyards."""
    monkeypatch.setattr(database, "rulings", lambda card: [{"date": "2020-01-01", "text": f"A ruling about {card.name}."}])
    scenario = {"id": "reference", "about": "", "battlefield": {"Ann": [{"card": "Island", "count": 3}, "Rhystic Study"]}, "hand": {"Ann": ["Opt"]},
                "graveyard": {"Bob": ["Wrath of God", "Time Warp"]}, "expect": {},
                "script": [[0, "cast", {"card": "@Opt", "payment": {"tap": ["@Island"]}}], [0, "pass_priority"], [1, "pass_priority"],
                           [0, "resolve", {"mutations": [{"op": "move", "obj": "@Time Warp", "to": "exile"}]}]]}
    table, runner = build(scenario, database)
    auditor = Auditor(FakeRunner([OK]), database)
    snapshot = auditor.snapshot(table)
    play(scenario, runner)
    prompt = auditor.prompt(table, snapshot)
    cards = prompt.split("\nCARDS\n")[1].split("Audit the record.")[0]
    used, others = cards.split("OTHER CARDS (text only)")
    assert "Opt {U} — Instant" in used and "ruling 2020-01-01: A ruling about Opt." in used                 # cast in the record: text and rulings
    assert "Rhystic Study" in others and "Time Warp" in others and "ruling" not in others                   # in play, or only moved: text alone
    assert "Wrath of God" not in cards and "graveyard (top first): Wrath of God" in prompt                  # never named: on the board by name, no more


def test_a_scenario_can_pin_down_a_hooks_pattern_and_its_script():
    """Only two of 41 scenarios expected a hook at all, and none what it fires on or what the table may do by itself."""
    expecting = [s for s in SCENARIOS if any("on" in h for h in s["expect"].get("hooks", []))]
    assert len(expecting) >= 6 and sum(1 for s in expecting if any(h.get("script") for h in s["expect"]["hooks"])) >= 3
    warden = next(s for s in SCENARIOS if s["id"] == "hook-pattern-another-enters")
    hook = {"kind": "event_trigger", "handle": "c9", "source": "Soul Warden", "text": "Whenever another creature enters, you gain 1 life.",
            "on": {"event": "moved", "to": "battlefield", "not_from": "battlefield", "type": "Creature", "other": True},   # "enters", written out
            "script": [{"op": "life", "who": "you", "delta": 1}]}
    assert score(warden, {**OK, "hooks": [hook]})["passed"]
    assert score(warden, {**OK, "hooks": [{**hook, "on": {"event": "enters", "type": "Creature", "other": True}}]})["passed"]
    for wrong in ({"on": {"event": "enters", "type": "Creature"}},                                    # without `other` it would trigger on itself
                  {"on": {"event": "dies", "type": "Creature", "other": True}}, {"on": None}, {"script": []},
                  {"script": [{"op": "life", "who": "each_opponent", "delta": 1}]}):
        result = score(warden, {**OK, "hooks": [{**hook, **wrong}]})
        assert not result["passed"] and result["hooks_missed"] == ["Soul Warden"]
    artist = next(s for s in SCENARIOS if s["id"] == "hook-pattern-dies-with-target")
    dies = {"kind": "event_trigger", "handle": "c9", "source": "Blood Artist", "text": "Whenever this creature or another creature dies, ...",
            "on": {"event": "dies"}}
    assert score(artist, {**OK, "hooks": [dies]})["passed"]
    assert not score(artist, {**OK, "hooks": [{**dies, "on": {"event": "dies", "self": True}}]})["passed"]          # its own death alone is half the card
    assert not score(artist, {**OK, "hooks": [{**dies, "script": [{"op": "life", "who": "you", "delta": 1}]}]})["passed"]   # a target: no script
    alternatives = {**dies, "on": {"any_of": [{"event": "dies", "self": True}, {"event": "dies", "other": True}], "event": "dies"}}
    assert score(artist, {**OK, "hooks": [alternatives]})["passed"]                 # one ability whose alternatives between them say the same
    assert "confidence" not in VERDICT_SCHEMA["properties"]["findings"]["items"]["properties"]   # nothing read it, and doubt has a kind of its own: note


def test_the_auditor_is_asked_for_replacement_hooks_and_a_scenario_pins_down_the_adjustment():
    hook = VERDICT_SCHEMA["properties"]["hooks"]["items"]["properties"]
    assert "replacement" in hook["kind"]["enum"] and set(hook["adjust"]["properties"]) == {"plus", "times", "set", "instead"}
    assert {"token", "except", "step", "active"} <= set(hook["on"]["properties"])
    assert '"on": {"event": "milled", "who": "opponent"}, "adjust": {"plus": 4}' in SYSTEM_PROMPT and "for damage it is the controller of the source" in SYSTEM_PROMPT
    assert '{"event": "drawn", "who": "opponent", "except": {"step": "draw", "active": true, "nth": 1}}' in SYSTEM_PROMPT
    assert "remove_from_stack" not in SYSTEM_PROMPT and "counter {item: handle" in SYSTEM_PROMPT
    by_id = {s["id"]: s for s in SCENARIOS}
    assert sum(1 for s in SCENARIOS if any(h["kind"] == "replacement" for h in s["expect"].get("hooks", []))) >= 4
    crystal = by_id["hook-replacement-plus-four-mill"]
    written = {"kind": "replacement", "handle": "c5", "source": "The Water Crystal", "on": {"event": "milled", "who": "opponent"}, "adjust": {"plus": 4},
               "text": "If an opponent would mill one or more cards, they mill that many cards plus four instead."}
    cheaper = {"kind": "static", "handle": "c5", "source": "The Water Crystal", "text": "Blue spells you cast cost {1} less to cast."}
    assert score(crystal, {**OK, "hooks": [written, cheaper]})["passed"]
    assert score(crystal, {**OK, "hooks": [{**written, "on": {"event": "moved", "from": "library", "to": "graveyard", "who": "opponent"}}]})["passed"]   # "milled", written out
    for wrong in ({"adjust": {"plus": 1}}, {"adjust": {"times": 4}}, {"adjust": None}, {"on": {"event": "milled", "who": "you"}}, {"kind": "static"}):
        assert score(crystal, {**OK, "hooks": [{**written, **wrong}]})["hooks_missed"] == ["Water Crystal"]
    # A replacement no adjustment can say is written as its words alone; given an adjustment, it is wrong.
    peace = by_id["hook-replacement-words-alone"]
    enters = {"kind": "event_trigger", "handle": "c3", "source": "Rest in Peace", "text": "When this enchantment enters, exile all graveyards.",
              "on": {"event": "enters", "self": True}}
    exiles = {"kind": "replacement", "handle": "c3", "source": "Rest in Peace", "text": "If a card or token would be put into a graveyard from anywhere, exile it instead."}
    assert score(peace, {**OK, "hooks": [enters, exiles]})["passed"]
    assert not score(peace, {**OK, "hooks": [enters, {**exiles, "on": {"event": "milled"}, "adjust": {"instead": "nothing"}}]})["passed"]
    # An exception is held to what the scenario pins down of it, in whichever alternative of the ability it is written.
    bow = by_id["hook-pattern-except-the-turns-own-draw"]
    drawn = {"event": "drawn", "who": "opponent", "except": {"step": "draw", "active": True, "nth": 1}}
    both = {"kind": "event_trigger", "handle": "c3", "source": "Orcish Bowmasters", "text": "When this creature enters and whenever an opponent draws a card except ...",
            "on": {"event": "enters", "any_of": [{"event": "enters", "self": True}, drawn]}}
    assert score(bow, {**OK, "hooks": [both]})["passed"]
    assert not score(bow, {**OK, "hooks": [{**both, "on": {"event": "enters", "any_of": [{"event": "enters", "self": True}, {"event": "drawn", "who": "opponent"}]}}]})["passed"]


def test_a_scenario_that_names_a_card_the_data_does_not_have_or_does_not_play_is_said_to_be(database, tmp_path, capsys, monkeypatch):
    ring = next(s for s in SCENARIOS if s["id"] == "sol-ring-pays-two")
    assert problems({**ring, "battlefield": {}, "hand": {"Ann": ["Sol Ring"]}, "script": [[0, "cast", {"card": "@Sol Ring", "resolves": "auto_permanent"}]]}, database) == []
    assert "no card named 'Hill Giant'" in problems(ring, database)                                         # the fixture has no Hill Giant
    wrong = problems({**ring, "battlefield": {"Ann": ["Sol Rign"]}, "hand": {}, "script": [[1, "pass_priority"]],
                      "expect": {"findings": [], "hooks": [{"kind": "replacment", "mentions": "x"}]}}, database)
    assert wrong[0] == "no card named 'Sol Rign' (did you mean Sol Ring?)" and "an expected hook of kind 'replacment'" in wrong[1]
    assert wrong[2].startswith("the script does not play as written: ScriptError: Seat 1 `pass_priority`")
    (tmp_path / "scryfall").mkdir()
    (tmp_path / "scryfall" / "cards.sqlite").write_bytes(database.path.read_bytes())
    monkeypatch.setenv("FCSIM_DATA", str(tmp_path))
    assert main(["audit", "check"]) == 1                                                                    # with the fixture's 38 cards, most scenarios name one it lacks
    out = capsys.readouterr().out
    assert "BAD   ordinary sol-ring-pays-two" in out and "no card named 'Hill Giant'" in out and "scenarios name only cards the card data has" in out
