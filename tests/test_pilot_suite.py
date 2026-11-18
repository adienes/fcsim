"""The pilot scenario suite, with no model anywhere: every scenario is a legal position, shows the pilot what a game
would, and is told apart by its checks: a scripted right line passes them and a scripted wrong line fails.

The cards are a fixture, tests/data/pilot_cards.jsonl: every card of the suite's lists and scenarios, as the card data
had them. After adding a card to a scenario, write it again from the real card data:

    FCSIM_DATA=<data dir> uv run python tests/test_pilot_suite.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from fcsim.agents import Budget, FakeRunner
from fcsim.cards import CardDatabase, parse_decklist, validate_deck
from fcsim.cards.model import Card
from fcsim.cli import main
from fcsim.pilot import CHECKS, build, check_written, failed, lines_of, load_scenarios, problems, render, run_line, run_scenario, run_suite, show
from fcsim.pilot.checks import check_problems
from fcsim.pilot.scenario import DECKS_DIR, deck_for
from fcsim.play import tool_server

FIXTURE = Path(__file__).parent / "data" / "pilot_cards.jsonl"
SCENARIOS = load_scenarios()
BY_ID = {s["id"]: s for s in SCENARIOS}


def _scryfall(card: Card) -> dict:
    """A card as Scryfall's bulk data has it, as far as `Card.from_scryfall` reads."""
    faces = [{"name": f.name, "mana_cost": f.mana_cost, "type_line": f.type_line, "oracle_text": f.oracle_text,
              **{k: v for k, v in (("power", f.power), ("toughness", f.toughness), ("loyalty", f.loyalty)) if v is not None}} for f in card.faces]
    return {"oracle_id": card.oracle_id, "name": card.name, "layout": card.layout, "mana_cost": card.mana_cost, "cmc": card.mana_value, "type_line": card.type_line,
            "color_identity": list(card.color_identity), "keywords": list(card.keywords), "produced_mana": list(card.produced_mana),
            "legalities": {"commander": card.legality}, "game_changer": card.game_changer, "edhrec_rank": card.edhrec_rank, "scryfall_uri": card.scryfall_uri,
            **({"card_faces": faces} if len(faces) > 1 else {k: v for k, v in faces[0].items() if k not in ("name", "mana_cost", "type_line")})}


def regenerate() -> None:
    database = CardDatabase()
    names = {entry.name for path in DECKS_DIR.glob("*.txt") for part in (parse_decklist(path.read_text(encoding="utf-8")),) for entry in (*part.main, *part.commanders)}
    for scenario in SCENARIOS:
        names |= {seat["commander"] for seat in scenario["seats"]}
        names |= {spec if isinstance(spec, str) else spec.get("card") for zone in ("battlefield", "hand", "graveyard", "exile", "library")
                  for specs in scenario.get(zone, {}).values() for spec in specs} - {None}
    cards = [database.get(name) for name in sorted(names)]
    for card in cards:
        again = Card.from_scryfall(_scryfall(card))
        assert {**again.to_dict(), "price_usd": None} == {**card.to_dict(), "price_usd": None}, card.name
    FIXTURE.write_text("".join(json.dumps(_scryfall(card), ensure_ascii=False, sort_keys=True) + "\n" for card in cards), encoding="utf-8")
    print(f"{len(cards)} cards written to {FIXTURE}")


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("cards") / "cards.sqlite"
    CardDatabase.build([json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines()], path, source="fixture", updated_at="")
    return CardDatabase(path)


@pytest.fixture(scope="module")
def wires():
    with tool_server() as server:
        yield server


def test_the_suite_covers_every_kind_of_decision_and_names_each_scenario_once():
    assert len(SCENARIOS) >= 24 and len(BY_ID) == len(SCENARIOS)
    assert {s["decision"] for s in SCENARIOS} == {"opening", "main", "respond", "blocks"}
    assert {s["tier"] for s in SCENARIOS} == {"opening", "sequencing", "combat", "interaction", "multiplayer", "bookkeeping", "turns"}
    assert sum(1 for s in SCENARIOS if s.get("from")) >= 8                       # drawn from mistakes real games recorded
    # The two tiers a pilot can fail: each scenario says the game and the events it was taken from, or that it was built.
    hard = [s for s in SCENARIOS if s["tier"] in ("bookkeeping", "turns")]
    assert len(hard) >= 14 and all(re.search(r"game \S+, events? \d+", s["from"]) or s["from"].startswith("built from") for s in hard)
    assert sum(1 for s in hard if not s["from"].startswith("built")) >= 12
    # Bookkeeping is scored from the table as the turn left it: life totals, counters, zones, hands.
    scored = {key for s in hard if s["tier"] == "bookkeeping" for check in s["expect"] for key in check}
    assert {"life", "counters", "count", "hand", "zone"} <= scored
    assert any(len(s["seats"]) == 4 for s in SCENARIOS)
    kept = [s["expect"][0]["kept"] for s in SCENARIOS if s["decision"] == "opening"]
    assert True in kept and False in kept                                         # a pilot that always mulligans fails some


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s["id"])
def test_every_scenario_is_a_legal_position_with_legal_decks(scenario, database):
    assert problems(scenario, database) == []
    for seat in range(len(scenario["seats"])):
        deck = deck_for(scenario, seat, database)
        assert deck.size == 100 and not [i.message for i in validate_deck(deck, database) if i.severity == "error"]
    position = build(scenario, database)
    game = position.table.game
    assert position.names[position.pilot] == scenario["pilot"] and len(position.table.events) >= position.news_from
    if scenario["decision"] != "opening":   # every card on the table is one of its owner's hundred, and each seat still has a library
        assert all(sum(1 for obj in game.objects.values() if obj.owner == seat.index and obj.token is None) == 100 and seat.library for seat in game.seats)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s["id"])
def test_the_right_line_passes_the_checks_and_the_wrong_line_fails_them(scenario, database, wires):
    played = {which: run_line(scenario, which, database, server=wires) for which in lines_of(scenario)}
    for line in played.values():   # each line is played as written: the table took every step, and none was left over
        assert line["refused"] == [] and line["unplayed"] == []
    right, wrong = played["right"], played["wrong"]
    assert right["passed"] and right["failed"] == []
    assert not wrong["passed"] and wrong["failed"]
    if "plan" in played:   # the right line as one `plan` call: one round trip, and at the table exactly what the calls made by hand left
        assert played["plan"]["passed"] and played["plan"]["tool_calls"] == 1 < right["tool_calls"] and played["plan"]["facts"] == right["facts"]


@pytest.mark.parametrize("name", ["answer-the-lethal-attacker", "removal-on-the-engine", "hold-the-removal"])
def test_interaction_requires_the_board_change(name, database, wires):
    scenario = BY_ID[name]
    line = dict(scenario["lines"]["right"])
    if name == "hold-the-removal":
        line["steps"] = [["pass_priority", {"until": "cleanup"}]]
    else:
        cast, (resolve, args), *rest = line["steps"]
        line["steps"] = [cast, [resolve, {**args, "mutations": []}], *rest]
    result = run_line({**scenario, "lines": {"right": line}}, "right", database, server=wires)
    assert not result["passed"] and not result["unplayed"] and not result["refused"]


def test_a_turn_cut_short_cannot_pass_a_negative_check(database, wires):
    scenario = {**BY_ID["hold-the-removal"], "expect": [{"not_cast": "Swords to Plowshares"}]}
    result = run_scenario(scenario, FakeRunner([]), database, max_wakes=0, server=wires)
    assert not result["passed"] and result["failed"] == ["the scenario stopped before its final turn ended"]


def test_a_player_killed_by_a_pilot_that_then_ends_its_turn_in_the_same_session_is_out_of_the_game(database, wires):
    """The suite's first run against a model failed `lethal-with-pump` for the harness: the pilot dealt the 6, kept the pen,
    and passed to cleanup in the same session, and the checkpoint between turns, where the table removes a player who has
    lost, was never released. "Bob is still in the game, at 0 life." """
    scenario = BY_ID["lethal-with-pump"]
    as_played = {"steps": [*scenario["lines"]["right"]["steps"], ["pass_priority", {"until": "cleanup"}]]}
    played = run_line({**scenario, "lines": {**scenario["lines"], "right": as_played}}, "right", database, server=wires)
    assert played["passed"] and played["refused"] == [] and played["unplayed"] == []


def test_a_waiting_trigger_is_said_to_come_from_what_set_it_off_and_not_from_the_pass_after_it(database, wires):
    """A land sacrificed as a cost, then a pass: the briefing said the trigger came from "Ann passes priority". The station
    scenario with Hearthhull at its 8+ level, where it has the drain and the table offers it."""
    stationed = {**BY_ID["drain-waits-for-the-station"], "commanders_in_play": {"Ann": {"counters": {"charge": 8}}}}
    said = show(stationed, database, server=wires).split("What set them off: ")[1].splitlines()[0]
    assert said.startswith("event ") and "(Ann, activate, main1 step): Ann activates Hearthhull, the Worldseed: 2+ | {1}, {T}, Sacrifice a land:" in said
    assert "Forest is sacrificed." in said
    # Below the level the ability is not there, and nothing waits: the pilot is woken to resolve the draw.
    assert "What set them off" not in show(BY_ID["drain-waits-for-the-station"], database, server=wires)


def test_some_main_phase_scenarios_are_also_played_as_one_plan():
    planned = [s for s in SCENARIOS if s.get("as_plan")]
    assert len(planned) >= 5 and all(s["decision"] == "main" and len(s["lines"]["right"]["steps"]) > 1 for s in planned)
    assert all(lines_of(s) == ("right", "wrong", "plan") for s in planned) and lines_of(BY_ID["opening-no-land"]) == ("right", "wrong")
    # One of them pays as a pilot is told to, with the table choosing what is tapped: the scenario whose two printed payments tapped the same
    # lands in the first run against a model. Its right line is played by hand and as one plan like any other (`test_the_right_line_passes...`).
    paid = [step[1].get("payment") for step in BY_ID["spend-the-mana"]["lines"]["right"]["steps"] if step[0] == "cast"]
    assert paid == ["auto", "auto"] and BY_ID["spend-the-mana"] in planned


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s["id"])
def test_show_prints_what_the_driver_would_put_to_the_pilot(scenario, database, wires):
    text = show(scenario, database, generic="Spend your mana.", server=wires)
    name = scenario["pilot"]
    shown = text.split("=== SYSTEM PROMPT")[1]
    seat = [s["name"] for s in scenario["seats"]].index(name)
    assert f"You are {name} (seat {seat}), one of {len(scenario['seats'])} players" in shown and "HOW TO PLAY COMMANDER WELL" in shown and "Spend your mana." in shown
    assert "YOUR DECK (count, name, cost, type, text)" in shown and "YOUR HAND" in shown and "THE TABLE" in shown
    assert scenario["about"] not in shown and "lines" not in shown and '"expect"' not in shown   # nothing of the answer
    if scenario["id"] == "drain-waits-for-the-station":   # the level's abilities under the level, in the list and among the cards in play, and nowhere as printed
        assert shown.count("With 8 or more charge counters on it, it has: \"Flying, vigilance, haste\" and \"Whenever you sacrifice a land, each opponent loses 2 life.\"") >= 2
        assert "8+ | Flying" not in shown
    if scenario["id"] == "the-tick-is-the-tables":  # the suspended card's counters are in the pilot's view, and the tick the table put on the stack is news
        assert "exile: Profane Tutor (counters: 2 time)" in shown
        assert "Since your last wake:" in shown and "Suspend (rule 702.62a): remove a time counter from Profane Tutor, which has 2." in shown
    if scenario["decision"] == "opening":
        assert "one question, no tools; the answer is keep" in text and "This is your opening hand, after 0 mulligan(s)." in text
        assert all(card if isinstance(card, str) else card["card"] in shown for card in scenario["hand"][name])
    else:
        assert "a session with tools: plan, get_view" in text    # up to the session in which it can act
    if scenario["decision"] == "respond":
        assert "one question, no tools; the answer is" in text
    if scenario.get("script"):  # what the others just did is news to it (passes alone are not); how the position was set up is not
        quiet = all(tool in ("pass_priority", "next_turn") for _, tool, *_ in scenario["script"]) and not scenario.get("exile")   # a suspended card ticks by the table
        assert ("Nothing has happened since your last wake." if quiet else "Since your last wake:") in shown and "keeps 7 cards" not in shown


def test_checks_are_a_closed_vocabulary_over_what_the_table_saw():
    assert check_problems([{"cast": "Counterspell", "target": "Craterhoof Behemoth"}, {"any": [[{"kept": True}], [{"blocks_max": 0}]]}], ["Ann"]) == []
    assert "not one check" in check_problems([{"played_well": True}], ["Ann"])[0]
    assert "does not take" in check_problems([{"kept": True, "target": "x"}], ["Ann"])[0]
    assert check_problems([], ["Ann"]) and check_problems([{"any": [[{"nonsense": 1}]]}], ["Ann"])
    outcome = {"pilot": 0, "names": ["Ann", "Bob"], "status": {"Ann": "alive", "Bob": "eliminated"}, "life": {"Ann": 12, "Bob": -1},
               "hand": {"Ann": 7, "Bob": 2}, "counters": [{"card": "Grizzly Bears", "controller": "Ann", "+1/+1": 2}, {"card": "Glory Seeker", "controller": "Ann", "+1/+1": 1},
                                                          {"card": "Profane Tutor", "controller": None, "time": 1}],
               "where": {"Craw Wurm": ["graveyard"], "Zombie": ["battlefield", "battlefield"]}, "made": {"Zombie": 2, "Elemental": 1},
               "unspent": 1, "tool_calls": 5, "errors": 1, "facts": [
                   {"seat": 0, "tool": "play_land", "turn": 3, "step": "main1", "card": "Forest"},
                   {"seat": 0, "tool": "cast", "turn": 3, "step": "main1", "card": "Swords to Plowshares", "responding": False,
                    "targets": [{"name": "Craw Wurm", "controller": "Bob"}]},
                   {"seat": 1, "tool": "cast", "turn": 3, "step": "main1", "card": "Wrath of God", "responding": True, "targets": []},
                   {"seat": 0, "tool": "declare_attackers", "turn": 3, "step": "declare_attackers",
                    "attacks": [{"card": "Rumbling Baloth", "power": 4, "seat": "Bob"}, {"card": "Grizzly Bears", "power": 2, "seat": "Bob"}]},
                   {"seat": 0, "tool": "declare_blockers", "turn": 4, "step": "declare_blockers", "blocks": [{"with": "Typhoid Rats", "attacker": "Hill Giant"}]}]}
    holds = [{"cast": "Swords to Plowshares"}, {"cast": "Swords to Plowshares", "target": "Craw Wurm"}, {"not_cast": "Wrath of God"}, {"played_land": True},
             {"played_land": "Forest"}, {"attacked": {"seat": "Bob", "min_power": 6, "with": ["Rumbling Baloth"], "min_attackers": 2}}, {"attackers_max": 2},
             {"blocked": {"attacker": "Hill Giant", "with": "Typhoid Rats"}}, {"blocks_max": 1}, {"responded": False}, {"opponent_eliminated": "Bob"},
             {"survived": True}, {"zone": {"card": "Craw Wurm", "is": "graveyard"}}, {"mana_unspent_max": 1}, {"tool_calls_max": 5}, {"errors_max": 1},
             {"any": [[{"kept": True}], [{"blocks_max": 1}, {"survived": True}]]},
             {"life": {"seat": "Ann", "is": 12}}, {"life": {"seat": 1, "is": -1}}, {"hand": {"seat": "Ann", "max": 7}}, {"hand": {"seat": "Bob", "is": 2}},
             {"counters": {"card": "Grizzly Bears", "kind": "+1/+1", "is": 2}}, {"counters": {"seat": "Ann", "kind": "+1/+1", "is": 3}},
             {"counters": {"card": "Profane Tutor", "kind": "time", "is": 1}}, {"counters": {"card": "Craw Wurm", "kind": "+1/+1", "is": 0}},
             {"count": {"card": "Zombie", "zone": "battlefield", "is": 2}}, {"count": {"card": "Orc Army", "zone": "battlefield", "is": 0}},
             {"tokens_made": {"token": "Elemental", "is": 1}}, {"tokens_made": {"token": "Treasure", "is": 0}},   # made, though it is nowhere now
             {"opponent_eliminated": 1}, {"attacked": {"seat": 1, "min_power": 6}}, {"attackers_max": 0, "seat": 0}]   # a seat by its number
    fails = [{"cast": "Counterspell"}, {"cast": "Swords to Plowshares", "target": "Hill Giant"}, {"cast": "Swords to Plowshares", "target": {"seat": "Bob"}},
             {"not_cast": "Swords to Plowshares"}, {"played_land": False}, {"played_land": "Plains"}, {"attacked": {"seat": "Bob", "min_power": 7}},
             {"attacked": {"seat": "Ann"}}, {"attacked": {"seat": "Bob", "with": ["Llanowar Elves"]}}, {"attackers_max": 1}, {"attackers_max": 0, "seat": "Bob"},
             {"blocked": {"attacker": "Craw Wurm"}}, {"blocked": {"attacker": "Hill Giant", "with": "Llanowar Elves"}}, {"blocks_max": 0}, {"kept": True},
             {"responded": True}, {"opponent_eliminated": "Ann"}, {"survived": False}, {"zone": {"card": "Craw Wurm", "is": "exile"}}, {"mana_unspent_max": 0},
             {"tool_calls_max": 4}, {"errors_max": 0}, {"any": [[{"kept": True}], [{"blocks_max": 0}]]},
             {"life": {"seat": "Ann", "is": 14}}, {"hand": {"seat": "Ann", "max": 6}}, {"hand": {"seat": "Ann", "is": 8}},
             {"counters": {"seat": "Ann", "kind": "+1/+1", "is": 2}}, {"counters": {"card": "Profane Tutor", "kind": "time", "is": 2}},
             {"count": {"card": "Zombie", "zone": "battlefield", "is": 1}}, {"tokens_made": {"token": "Zombie", "is": 1}}]
    assert {key for check in holds + fails for key in check if key in CHECKS} == set(CHECKS)    # every check of the vocabulary, both ways
    assert failed(outcome, holds) == []
    assert len(failed(outcome, fails)) == len(fails) and "Swords to Plowshares was cast at Craw Wurm, not at Hill Giant" in failed(outcome, fails)[1]
    assert "never ended" in failed({**outcome, "unspent": None}, [{"mana_unspent_max": 3}])[0]


def test_a_scenario_written_wrongly_is_said_to_be(database, wires):
    good = BY_ID["lethal-plain"]
    assert "no card named 'Rumbling Balloth'" in problems({**good, "battlefield": {**good["battlefield"], "Ann": ["Rumbling Balloth"]}}, database)
    assert "unknown key 'lives'" in problems({**good, "lives": {}}, database)
    assert problems({**good, "life": {"Ann": 31, "Bob": 0}}, database) == ["Bob begins at 0 life"]
    assert any("Ann's deck: Counterspell has U in its color identity" in problem for problem in problems({**good, "hand": {"Ann": ["Counterspell"]}}, database))
    assert problems({**good, "decision": "ponder"}, database)[0].startswith("decision must be one of")
    assert problems({**BY_ID["opening-no-land"], "hand": {"Ann": ["Sol Ring"]}}, database) == ["an opening hand is seven cards before the game begins; this is 1"]
    # A scenario whose wrong line passes measures nothing, and `check_written` says so: here the "wrong" line is the right one.
    same = {**good, "lines": {"right": good["lines"]["right"], "wrong": good["lines"]["right"]}}
    assert check_written([same, good], database) == [{"id": "lethal-plain", "tier": "combat", "problems": ["the wrong line passes every check"]},
                                                     {"id": "lethal-plain", "tier": "combat", "problems": []}]
    refused = {**good, "lines": {**good["lines"], "right": {"steps": [["declare_blockers", {"blocks": []}], ["pass_priority"]]}}}
    told = check_written([refused], database)[0]["problems"]
    assert "the table refused `declare_blockers`" in told[0] and any("the right line fails" in line for line in told)
    # A line that names a trigger that is not waiting, or a card that is not there, is a scenario to put right, and the ones after it are
    # still checked: the table once began to tick a suspended card itself, and the check stopped at the first line written for the old table.
    stale = [{**good, "lines": {**good["lines"], "right": {"steps": [step, *good["lines"]["right"]["steps"]]}}}
             for step in (["skip_trigger", {"pending": "!sacrifice a land"}], ["cast", {"card": "@Black Lotus"}])]
    trigger, card, after = check_written([*stale, good], database)
    assert trigger["problems"][0] == "the right line: The written line names '!sacrifice a land', and nothing of that kind is waiting for Ann."
    assert card["problems"][0] == "the right line: The written line names '@Black Lotus', and Ann can see nothing of that name."
    assert all(any("the right line fails" in line for line in found["problems"]) for found in (trigger, card)) and after["problems"] == []


class Opener:
    """A pilot that sends every opening hand back, and counts as a runner does."""
    backend, model, effort = "fake", "always-mulligan", "high"

    def __init__(self, budget: Budget | None = None):
        self.budget = budget or Budget(max_calls=50, max_cost_usd=None)

    def ask(self, system, prompt, *, schema=None, tools=None):
        from fcsim.agents import Reply
        self.budget.begin()
        reply = Reply(data={"keep": False, "bottom": [], "why": "always"}, text="", cost_usd=0.01, seconds=2.0, model=self.model)
        self.budget.record(reply)
        return reply


def test_a_run_reports_each_scenario_its_failed_check_and_how_often_it_passed(database):
    chosen = [BY_ID["opening-no-land"], BY_ID["opening-fine-seven"]]
    report = run_suite(chosen, Opener(), database, repeat=2)
    first, second = report["results"]
    assert (first["passes"], first["runs"], first["failed"]) == (2, 2, [])
    assert (second["passes"], second["runs"]) == (0, 2) and second["failed"] == ["{'kept': True}: the hand was sent back"]
    summary = report["summary"]
    assert (summary["runs"], summary["passes"], summary["scenarios"], summary["scenarios_always_passed"]) == (4, 2, 2, 1)
    assert summary["tiers"] == {"opening": {"runs": 4, "passes": 2}} and summary["seconds"] == 8.0 and summary["budget"]["calls"] == 4   # one question a hand, however it answers
    text = render(report)
    assert "2/2   opening      opening-no-land" in text and "0/2   opening      opening-fine-seven" in text
    assert "always-mulligan (high effort): 2 of 4 runs passed; 1 of 2 scenarios passed every time." in text and "by tier: opening 2/4" in text
    stopped = run_suite(chosen, Opener(Budget(max_calls=1, max_cost_usd=None)), database)
    assert stopped["summary"]["stopped"] and [r["id"] for r in stopped["results"]] == ["opening-no-land"] and "STOPPED EARLY" in render(stopped)
    once = run_scenario(BY_ID["opening-no-land"], Opener(), database)
    assert once["passed"] and once["questions"] == 1 and once["tool_calls"] == 0 and once["facts"][0]["tool"] == "mulligan"


def test_a_pilot_asked_through_fakerunner_is_scored_from_the_table(database):
    """A respond-or-pass decision put to a runner that answers from a list: it says it passes, and the table shows that it did."""
    scenario = BY_ID["do-not-counter-the-rock"]
    passes = FakeRunner([{"respond": False, "ask_again": False, "why": "a rock"}], Budget(max_calls=5, max_cost_usd=None))
    result = run_scenario(scenario, passes, database)
    assert result["passed"] and "Bob's Arcane Signet is on top of the stack and you have priority" in passes.asked[0]["prompt"]
    assert "You could cast now: Counterspell" in passes.asked[0]["prompt"] and "\nYou are Ann (seat 0), one of 3 players." in passes.asked[0]["system"]
    # The quick questions go to the runner a game would put them to, when one is given: here the window before blocks,
    # which is put to a seat that holds Swords to Plowshares with white open.
    quick = FakeRunner([{"act": False, "why": "nothing to do"}], Budget(max_calls=5, max_cost_usd=None))
    result = run_scenario(BY_ID["answer-the-lethal-attacker"], FakeRunner([{}], Budget(max_calls=5, max_cost_usd=None)), database, quick=quick)
    assert "Attackers have been declared: Blightsteel Colossus at Ann" in quick.asked[0]["prompt"] and not result["passed"] and result["questions"] == 1
    assert result["said"] == ["nothing to do"]                                  # its own words, for whoever reads why a run went as it did
    # A seat with nothing it could cast or activate is not asked whether it acts: it is woken for its blocks, and that is all.
    quick = FakeRunner([{"act": False, "why": "nothing to do"}], Budget(max_calls=5, max_cost_usd=None))
    main_runner = FakeRunner([{}], Budget(max_calls=5, max_cost_usd=None))   # a session with tools, in which it does nothing
    result = run_scenario(BY_ID["no-chump-at-forty"], main_runner, database, quick=quick)
    assert not quick.asked and "declare blockers" in main_runner.asked[0]["prompt"]
    assert result["passed"] and result["forced"] == ["the driver chose `declare_blockers` by default"] and result["questions"] == 1 and result["said"] == []


def test_the_pilot_suite_command_lists_shows_checks_and_runs(database, tmp_path, capsys, monkeypatch):
    (tmp_path / "scryfall").mkdir()
    (tmp_path / "scryfall" / "cards.sqlite").write_bytes(database.path.read_bytes())
    monkeypatch.setenv("FCSIM_DATA", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    assert main(["pilot-suite", "list", "--tier", "opening"]) == 0
    listed = capsys.readouterr().out
    assert "opening      opening  opening-no-land" in listed and "lethal-plain" not in listed
    assert main(["pilot-suite", "show", "chump-the-lethal-attacker"]) == 0
    shown = capsys.readouterr().out
    assert "You are being attacked: declare blockers." in shown and "NOT SHOWN TO THE PILOT" in shown and "HOW TO PLAY COMMANDER WELL" not in shown
    (tmp_path / "guide.md").write_text("Block the attacker that kills you.", encoding="utf-8")
    assert main(["pilot-suite", "show", "chump-the-lethal-attacker", "--guide", "guide.md"]) == 0 and "Block the attacker that kills you." in capsys.readouterr().out
    assert main(["pilot-suite", "show", "chump-the-lethal-attacker", "--tools"]) == 0
    assert '{"name": "declare_blockers", "description": "Declare blockers; an empty list blocks nothing.' in capsys.readouterr().out   # the manual, as served
    assert main(["pilot-suite", "show", "nonsense"]) == 2 and "pilot-suite_error" in capsys.readouterr().err
    assert main(["pilot-suite", "show", "lethal-plain", "--guide", "missing.md"]) == 2
    capsys.readouterr()
    made = []
    from test_hooks import wherever_bound
    wherever_bound(monkeypatch, "make_runner", lambda *a, **options: made.append(options) or Opener(options["budget"]))
    out = tmp_path / "report.json"
    assert main(["pilot-suite", "run", "--tier", "opening", "--only", "opening-no-land", "opening-all-lands", "--repeat", "2", "--effort", "high",
                 "--out", str(out), "--keep", str(tmp_path / "kept")]) == 0
    printed = capsys.readouterr().out
    assert "2/2   opening      opening-no-land" in printed and "4 of 4 runs passed" in printed
    assert [m.get("effort") for m in made] == ["high", "low"]                    # the pilot, and the runner for a game's quick questions
    saved = json.loads(out.read_text())
    assert saved["summary"]["passes"] == 4 and saved["summary"]["guide"] is None and saved["results"][0]["detail"][0]["facts"][0]["tool"] == "mulligan"
    assert len(list((tmp_path / "kept").rglob("events.jsonl"))) == 4      # each run's game directory, journal and all
    assert main(["pilot-suite", "run", "--only", "opening-fine-seven"]) == 1 and "FAIL" in capsys.readouterr().out
    assert main(["pilot-suite", "run", "--only", "nonsense"]) == 2


if __name__ == "__main__":
    regenerate()
