"""A lesson that states a rule is ruled on as a rule: what is taken for one, what the judge is shown, and what a study
and a primer do with the ruling. The card is made up for the purpose and shaped like the one that taught this: a
station card whose last ability is printed after its 8+ symbol, and a lesson that says it is always on."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.agents import FakeRunner, Reply
from fcsim.cards import CardDatabase
from fcsim.cards.model import Card
from fcsim.cli import main
from fcsim.rules import RulesReference
from fcsim.table import ScriptedRunner
from fcsim.workshop.learn import GENERIC_SYSTEM, LESSONS_SCHEMA, LESSONS_SYSTEM, PRIMER_SYSTEM, learn
from fcsim.workshop.lessons import mark_guide, merge_lessons, not_taught, rests_on_a_finding, ruled, standing_told, states_a_rule, taught
from fcsim.workshop.project import DeckProject, GenericGuide, every_guidance, guidance
from fcsim.workshop.review import game_material
from fcsim.workshop.rulings import SYSTEM, cards_of, listed, question, render_listed, rule_on, rule_recorded
from journals import dealt_in_order, main_phase, write_game

HULL = "Seedship Test Hull"
ROW = {"cmc": 2.0, "color_identity": ["G"], "keywords": ["Station", "Flying"], "layout": "normal", "legalities": {"commander": "legal"}, "mana_cost": "{1}{G}", "name": HULL,
       "oracle_id": "made-up-seedship", "type_line": "Legendary Artifact — Spacecraft", "power": "6", "toughness": "7", "prices": {"usd": None},
       "oracle_text": "Station (Tap another creature you control: Put charge counters equal to its power on this Spacecraft. Station only as a sorcery. It's an artifact creature at 8+.)\n"
                      "2+ | {1}, {T}, Sacrifice a land: Draw two cards.\n8+ | Flying\nWhenever you sacrifice a land, each opponent loses 2 life."}
ALWAYS_ON = {"claim": f"{HULL}'s 'Whenever you sacrifice a land, each opponent loses 2 life' is printed with no station-level prefix: it works at 0 or 3 counters just as at 8.",
             "kind": "how_a_card_works", "cards": [HULL], "general": False,
             "evidence": "Turn 3: the pilot declined the drain at 3 counters, 'claiming it belongs to the 8+ block'; the auditor corrected it."}
AT_EIGHT = {"claim": f"Station early. {HULL} drains only with 8 or more charge counters on it, so count to 8 before you sacrifice a land for damage.", "kind": "sequencing",
            "cards": [HULL], "rules": ["721.2"], "general": False, "evidence": "Turn 3: a land was sacrificed at 3 counters."}
ADVICE = {"claim": "Keep a creature untapped to station with on the turn the Hull comes down.", "kind": "sequencing", "cards": [HULL], "general": False, "evidence": "Turn 3."}
FOUND = "Hull sacrificed a land and declined to put the drain trigger on the stack. It functions at all times."


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("cards") / "cards.sqlite"
    fixture = Path(__file__).parent / "data" / "cards.jsonl"
    CardDatabase.build([*(json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()), ROW], path, source="fixture", updated_at="")
    return CardDatabase(path)


@pytest.fixture
def project(database, tmp_path) -> DeckProject:
    source = tmp_path / "hull.txt"
    source.write_text(f"99 Forest\n\n1 {HULL}\n", encoding="utf-8")
    return DeckProject.init(source, database, root=tmp_path / "decks", name="hull")


@pytest.fixture(scope="module")
def game(database, tmp_path_factory) -> Path:
    """Three turns of a game the Hull sat in, in which the auditor has a trigger queued for it; the audit's record says the
    trigger was disputed and that the auditor held to its finding."""
    cards = {name: database.find(name) for name in (HULL, "Forest")}
    table = dealt_in_order([{"name": "Hull", "commanders": [HULL], "library": ["Forest"] * 40}, {"name": "Bob", "commanders": [], "library": ["Forest"] * 40}], cards, gated="turn")
    runner = ScriptedRunner(table)
    for seat in (0, 1):
        runner.step(seat, "keep")
    main_phase(table, runner, 3)
    table.checkpoint()
    applied = len(table.events)
    table.queue_trigger(0, FOUND)
    table.release()
    audits = json.dumps({"turn": 3, "events": [1, applied], "verdict": "findings", "findings": [{"kind": "trigger", "seat": 0, "summary": FOUND}],
                         "disputes": [{"event": applied, "upheld": False, "answer": "It stands."}]}) + "\n"
    return write_game(tmp_path_factory.mktemp("games"), "2026-01-01_000000_pod-hull-bob_0061", table, cards, audits_jsonl=audits)


class Studies(FakeRunner):
    """Answers from a list where an answer is structured, and writes a primer where it is prose."""

    def ask(self, system, prompt, *, schema=None, **_):
        if schema is None:
            self.asked.append({"system": system, "prompt": prompt, "schema": None})
            return Reply(data=None, text="## Gameplan\nStation the Hull to 8, then sacrifice lands.", cost_usd=0.01, seconds=0.1, model="fake")
        return super().ask(system, prompt, schema=schema)


def test_a_lesson_states_a_rule_by_its_kind_by_a_rule_it_cites_or_by_a_sentence_about_one_of_its_cards():
    assert states_a_rule(ALWAYS_ON) == "its kind is how_a_card_works"
    assert states_a_rule({"claim": "Leave it in hand: rule 903.9b only offers the command zone.", "kind": "commander_timing", "cards": []}) == "it cites rule 903.9b"
    assert states_a_rule(AT_EIGHT) == "it cites rule 721.2"                                    # the numbers it was recorded with count as its own
    assert states_a_rule({**AT_EIGHT, "rules": []}) == f"a sentence of it says what {HULL} is or does"
    assert states_a_rule({"claim": "Cast Zuko first. Zuko's trigger counts a land played from exile.", "kind": "sequencing", "cards": ["Fire Lord Zuko"]}) == \
        "a sentence of it says what Fire Lord Zuko is or does"                                 # a card is named by a word of its name that is its own
    # Advice begins with what the pilot is to do, and a card named inside it states nothing by itself.
    assert states_a_rule(ADVICE) is None and states_a_rule({"claim": "Hold Counterspell for the commander.", "kind": "interaction", "cards": ["Counterspell"]}) is None
    assert rests_on_a_finding(ALWAYS_ON) and rests_on_a_finding({"evidence": ["Game 0042: the judge ruled it had to add the lore counter."]}) and not rests_on_a_finding(AT_EIGHT)
    assert "how_a_card_works" in LESSONS_SCHEMA["properties"]["lessons"]["items"]["properties"]["kind"]["enum"] and "rules" in LESSONS_SCHEMA["properties"]["lessons"]["items"]["properties"]


def test_a_lesson_that_states_a_rule_is_taught_only_once_a_ruling_upholds_it():
    on_record = {"id": "L011", "status": "tentative", "games": ["g"], **ALWAYS_ON, "evidence": [ALWAYS_ON["evidence"]]}
    assert (ruled(on_record), taught(on_record), standing_told(on_record)) == ("unruled", False, "unverified")
    assert not_taught(on_record) == "unverified: it states how a card or a rule works, and no ruling from the card's text and the rules has upheld it"
    overruled = {**on_record, "ruling": {"decision": "overruled", "explanation": "The line is inside the 8+ level."}}
    assert (ruled(overruled), taught(overruled), standing_told(overruled)) == ("overruled", False, "overruled")
    assert not_taught(overruled) == "overruled by a ruling: The line is inside the 8+ level."
    upheld = {**on_record, "ruling": {"decision": "upheld", "explanation": "So it reads."}}
    assert (ruled(upheld), taught(upheld), standing_told(upheld)) == ("upheld", True, "tentative")
    advice = {"id": "L012", "status": "validated", "games": ["g", "h"], **ADVICE, "evidence": ["Turn 3."]}
    assert (ruled(advice), taught(advice), standing_told(advice)) == (None, True, "validated")  # of advice no ruling is asked
    assert standing_told({**advice, "stale": True}) == "stale" and standing_told({**upheld, "status": "contested"}) == "contested"
    # A guide's bullet that rests only on what is not taught is taken out, as one resting on a contested lesson is.
    guide = "- The drain is always on. [L011]\n- Keep a creature back. [L012]\n- Both. [L011, L012]"
    assert mark_guide(guide, [on_record, advice]).splitlines() == ["- Keep a creature back. [L012]", "- Both. [L012]"]
    assert mark_guide(guide, [upheld, advice]).splitlines()[0] == "- *(Seen once.)* The drain is always on. [L011]"
    assert "no ruling from the card's text has" in " ".join(PRIMER_SYSTEM.split()) and "NOT TO BE TAUGHT" in PRIMER_SYSTEM and "unverified" in GENERIC_SYSTEM
    assert "no source for what a card does" in LESSONS_SYSTEM


def test_the_judge_is_shown_the_cards_text_and_the_rules_and_nothing_of_the_game(database):
    rules = RulesReference()
    asked = question([(1, ALWAYS_ON), (2, AT_EIGHT)], database, rules)
    level = database.find(HULL).reading()[-1]
    assert level == 'With 8 or more charge counters on it, it has: "Flying" and "Whenever you sacrifice a land, each opponent loses 2 life."'
    assert asked.count(level) == 2 and "LESSON 1\nCLAIM: " + ALWAYS_ON["claim"] in asked
    # The rules: what a keyword of its cards points to in the glossary, and what the lesson cites by number.
    assert "A keyword ability that lets you tap creatures to add charge counters to station cards." in asked
    assert "721.2. A station symbol represents a static ability." in asked and "721.4. Any ability a station card has that isn’t preceded by a station symbol is treated normally." in asked
    assert "the auditor corrected it" not in asked and "Turn 3" not in asked and "evidence" not in asked.lower()
    assert "You are shown no game, on" in SYSTEM and "Do not fill the gap from memory" in SYSTEM
    assert "the rules reference could not be read: rule on the card text alone" in question([(1, ALWAYS_ON)], database, None)
    # A card the claim names and the lesson does not list is shown too, with its cost, its type and its size.
    unlisted = {"claim": f"{HULL} is countered by Counterspell like any spell.", "kind": "how_a_card_works", "cards": [HULL]}
    assert cards_of(unlisted, database) == [HULL, "Counterspell"] and "Counterspell {U}{U} — Instant\n    Counter target spell." in question([(1, unlisted)], database, rules)
    assert f"{HULL} {{1}}{{G}} — Legendary Artifact — Spacecraft 6/7" in asked

    judge = FakeRunner([{"rulings": [{"lesson": 1, "decision": "overruled", "explanation": "It has the drain  only \"With 8 or more charge counters on it\".", "rules": ["721.2"]},
                                     {"lesson": 3, "decision": "upheld", "explanation": "So the 8+ line reads.", "rules": ["721.2", "721.4"]}]}])
    wrong, advice, right, unanswered = rule_on([ALWAYS_ON, ADVICE, AT_EIGHT, {**ALWAYS_ON, "claim": "Another claim of the same kind."}], judge, database, rules=rules)
    assert len(judge.asked) == 1 and "LESSON 2" not in judge.asked[0]["prompt"] and "LESSON 3" in judge.asked[0]["prompt"]     # advice is not asked about
    assert wrong["decision"] == "overruled" and wrong["explanation"] == 'It has the drain only "With 8 or more charge counters on it".' and wrong["rules"] == ["721.2"]
    assert wrong["cards"] == {HULL: database.find(HULL).read} and wrong["by"] == "fake" and wrong["on"][:2] == "20"
    assert advice is None and right["decision"] == "upheld" and unanswered is None             # no answer is no ruling, and upholds nothing
    assert rule_on([ADVICE], FakeRunner([]), database, rules=rules) == [None]                   # nothing to ask: nobody is asked


def test_a_study_records_a_rule_lesson_only_if_the_ruling_upholds_it_and_keeps_the_rest_out_of_the_primer(database, project, game):
    """The lesson shaped like L011 passes the fact check, as L011 did: its account of the game is accurate. The ruling is
    what stops it."""
    teacher = Studies([{"lessons": [ALWAYS_ON, ADVICE, AT_EIGHT]}, {"problems": []}, {"rulings": [
        {"lesson": 1, "decision": "overruled", "explanation": "The drain is inside the 8+ line.", "rules": ["721.2"]},
        {"lesson": 3, "decision": "upheld", "explanation": "So the 8+ line reads.", "rules": ["721.2"]}]}])
    said = []
    done = learn(project.path, [game], teacher, database, echo=said.append, rules=RulesReference())
    assert (done["added"], done["dropped"], done["not_upheld"], done["unverified"]) == (2, 0, 1, [])
    study, check, ruling, primer = teacher.asked
    # What the study was given of the auditor's finding says what became of it, and that a finding is no source for a card.
    assert f"- turn 3, trigger: {FOUND} [disputed at event " in study["prompt"] and "the auditor that made the finding answered that it stands, and no judge ruled on it]" in study["prompt"]
    assert "What a card does is settled by its text and the rules, never by what happened at this table." in study["system"]
    assert "LESSON 1" in ruling["prompt"] and "LESSON 2" not in ruling["prompt"] and "the auditor corrected it" not in ruling["prompt"] and ruling["system"] == SYSTEM
    kept = project.lessons()
    assert [k["claim"] for k in kept] == [ADVICE["claim"], AT_EIGHT["claim"]]
    assert kept[1]["ruling"]["decision"] == "upheld" and kept[1]["rules"] == ["721.2"] and kept[1]["ruling"]["cards"] == {HULL: database.find(HULL).read} and "ruling" not in kept[0]
    assert all(taught(k) for k in kept)
    recorded, held_back = primer["prompt"].split("NOT TO BE TAUGHT")
    assert ADVICE["claim"] in recorded and AT_EIGHT["claim"] in recorded and ALWAYS_ON["claim"] not in recorded
    assert f"- [overruled: The drain is inside the 8+ line.] {ALWAYS_ON['claim']}" in held_back
    note = Path(done["note"]).read_text(encoding="utf-8")
    assert "## Rulings on the lessons that state how a card or a rule works" in note and f"- (NOT RECORDED: overruled) {ALWAYS_ON['claim']} Ruling: The drain is inside the 8+ line." in note
    assert f"- (upheld, rules 721.2) {AT_EIGHT['claim']}" in note
    assert "1 not upheld by a ruling on the card's text" in (project.path / "CHANGELOG.md").read_text(encoding="utf-8")
    assert any("asking for a ruling on 2 lesson(s)" in line for line in said)
    # A lesson for which no ruling comes back is not recorded either: no ruling upholds nothing.
    silent = Studies([{"lessons": [ALWAYS_ON]}, {"problems": []}, {"rulings": []}])
    assert learn(project.path, [game], silent, database, echo=lambda *_: None, rules=RulesReference())["not_upheld"] == 1 and len(project.lessons()) == 2
    assert "- [no ruling could be had: ]" in silent.asked[-1]["prompt"]


def test_a_rule_lesson_on_record_with_no_ruling_is_unverified_and_out_of_the_primer_until_ruled(database, project, game, capsys, tmp_path, monkeypatch):
    (tmp_path / "scryfall").mkdir()
    (tmp_path / "scryfall" / "cards.sqlite").write_bytes(database.path.read_bytes())
    monkeypatch.setenv("FCSIM_DATA", str(tmp_path))                                             # the card data the command line reads
    on_record = {"id": "L011", "status": "tentative", "games": [game.name], "recorded": "2026-09-25", **ALWAYS_ON, "evidence": [ALWAYS_ON["evidence"]]}
    (project.path / "lessons.jsonl").write_text(json.dumps(on_record) + "\n", encoding="utf-8")
    (project.path / "primer.md").write_text("**The drain is always on.** Sacrifice lands at any counter count.\n", encoding="utf-8")
    teacher = Studies([{"lessons": [ADVICE]}, {"problems": []}])                                 # no rule lesson among the new: the judge is not asked
    done = learn(project.path, [game], teacher, database, echo=lambda *_: None, rules=RulesReference())
    assert done["unverified"] == ["L011"] and len(teacher.asked) == 3
    study, _, primer = teacher.asked
    assert "- L011 [unverified, from 1 game(s), how_a_card_works]" in study["prompt"]
    recorded, held_back = primer["prompt"].split("NOT TO BE TAUGHT")
    assert ALWAYS_ON["claim"] not in recorded.split("LESSONS RECORDED")[1] and "- [unverified: it states how a card or a rule works" in held_back and ALWAYS_ON["claim"] in held_back
    assert "L011 unverified and left out of the primer" in (project.path / "CHANGELOG.md").read_text(encoding="utf-8")

    # The list, with no model: how it stands, its games, that its evidence rests on a finding, and the card beside it.
    rows = listed(every_guidance(project.path.parent), database, rules_only=True)
    assert [(row["project"], row["id"], row["standing"], row["taught"], row["rests_on_a_finding"], row["ruling"]) for row in rows] == [("hull", "L011", "unverified", False, True, None)]
    assert main(["deck", "lessons", str(project.path), "--rules", "--text"]) == 0
    shown = capsys.readouterr().out
    assert "1 lesson(s) on record; 1 state how a card or a rule works, 0 of them upheld by a ruling and 1 with none; 1 of them have evidence that speaks of an auditor" in shown
    assert "hull L011  how_a_card_works  unverified, NOT TAUGHT  games: 0061  EVIDENCE RESTS ON AN AUDIT FINDING" in shown
    assert "states a rule (its kind is how_a_card_works); no ruling" in shown and f"    {HULL}: Station (Tap another creature" in shown and "With 8 or more charge counters on it, it has:" in shown
    assert main(["deck", "lessons", "--root", str(project.path.parent), "--kind", "sequencing", "--json"]) == 0
    assert [row["id"] for row in json.loads(capsys.readouterr().out)] == ["L012"]                # the advice the study added, and not L011
    assert render_listed(listed([project])).startswith("2 lesson(s) on record; 1 state how a card or a rule works")

    # Ruled on where it lies: the ruling is recorded whatever it decides, in one logged step, and nothing is deleted.
    judge = FakeRunner([{"rulings": [{"lesson": 1, "decision": "overruled", "explanation": "The drain is inside the 8+ line.", "rules": ["721.2"]}]}])
    done = rule_recorded(guidance(project.path), judge, database, rules=RulesReference(), echo=lambda *_: None)
    assert done == {"asked": ["L011"], "not_rules": [], "by_decision": {"overruled": ["L011"]}} and ALWAYS_ON["claim"] in judge.asked[0]["prompt"]
    again = project.lessons()[0]
    assert again["ruling"]["decision"] == "overruled" and standing_told(again) == "overruled" and not taught(again) and len(project.lessons()) == 2
    assert "ruled on, from the cards' text and the rules: overruled: L011." in (project.path / "CHANGELOG.md").read_text(encoding="utf-8")
    assert rule_recorded(project, FakeRunner([]), database, echo=lambda *_: None)["asked"] == []   # it has its ruling: not asked again unless told to
    assert rule_recorded(project, FakeRunner([]), database, ids=["L012"], echo=lambda *_: None) == {"asked": [], "by_decision": {}, "not_rules": ["L012"]}
    assert main(["deck", "lessons", str(project.path), "--rules"]) == 0
    assert "ruling of 20" in (shown := capsys.readouterr().out) and ": overruled, rules 721.2: The drain is inside the 8+ line." in shown


def test_a_ruling_is_kept_with_the_lesson_and_a_restatement_that_was_upheld_is_recorded_as_it_was_ruled_on():
    known: list[dict] = []
    upheld = {"decision": "upheld", "explanation": "So it reads.", "rules": ["721.2"]}
    assert merge_lessons(known, [{**AT_EIGHT, "ruling": upheld}, ALWAYS_ON], games=["g1"], prefix="L") == (2, 0)
    assert known[0]["ruling"] == upheld and known[0]["rules"] == ["721.2"] and "ruling" not in known[1] and (taught(known[0]), taught(known[1])) == (True, False)
    restated = {**ALWAYS_ON, "claim": f"{HULL} drains at 8 or more charge counters and not before.", "same_as": "L002", "evidence": "Game g2.", "ruling": upheld}
    assert merge_lessons(known, [restated], games=["g2"], prefix="L") == (0, 1)
    assert known[1]["claim"] == restated["claim"] and known[1]["ruling"] == upheld and known[1]["games"] == ["g1", "g2"] and taught(known[1])


def test_the_general_guide_is_a_book_of_lessons_like_a_project(tmp_path):
    root = tmp_path / "decks"
    assert every_guidance(root) == []
    guide = GenericGuide(root)
    guide.record([{"claim": "Rule 104.3a lets a player concede at any time.", "kind": "politics", "cards": [], "evidence": "Game g."}], games=["g"], deck_id="hull")
    book, = every_guidance(root)
    assert book.path == guide.path and guidance(guide.path).lessons()[0]["id"] == "G001" and standing_told(book.lessons()[0]) == "unverified"
    assert book.rule({"G001": {"decision": "upheld", "explanation": "So it says.", "rules": ["104.3a"]}}) == {"upheld": ["G001"]}
    assert taught(guide.lessons()[0]) and "upheld: G001" in (guide.path / "CHANGELOG.md").read_text(encoding="utf-8")


def test_what_a_review_is_given_of_a_finding_says_what_became_of_it(game):
    given = game_material(game, 0)
    assert "RULES FINDINGS ABOUT THIS SEAT (each is the auditor's reading on the day, not a rule; what became of it is in brackets)" in given
    assert f"- turn 3, trigger: {FOUND} [disputed at event " in given
    assert Card.from_scryfall(ROW).reading()[1] == 'With 2 or more charge counters on it, it has: "{1}, {T}, Sacrifice a land: Draw two cards."'
