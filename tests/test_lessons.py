"""How lessons are credited, validated, contradicted and taught, and what code checks of a primer and a guide."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.agents import Budget, FakeRunner, Reply
from fcsim.cards import CardDatabase
from fcsim.workshop.learn import GENERIC_SYSTEM, LESSON_CHECK, LESSONS_SCHEMA, PRIMER_SYSTEM, computed_notes, rewrite_generic
from fcsim.workshop.project import (SEEN_ONCE, DeckProject, GenericGuide, cards_meant, cards_named, cited_games, mark_guide, merge_lessons, read_lessons,
                                    reversal, standing)

G31, G32, G33 = "2026-09-21_123655_pod-a_0031", "2026-09-21_123657_pod-b_0032", "2026-09-21_124814_pod-c_0033"
ZUKO_FIRST = {"claim": "Cast Zuko before Isshin: every exile payoff needs him in play.", "kind": "sequencing",
              "cards": ["Fire Lord Zuko", "Isshin, Two Heavens as One"], "evidence": "Game 0031 round 4: Zuko came down first and the counters followed."}


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("cards") / "cards.sqlite"
    fixture = Path(__file__).parent / "data" / "cards.jsonl"
    CardDatabase.build([json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()], path, source="fixture", updated_at="")
    return CardDatabase(path)


def test_a_lesson_is_credited_only_with_the_games_its_evidence_is_from():
    known: list[dict] = []
    haste = {"claim": "Cast haste creatures before combat.", "kind": "sequencing", "cards": [], "evidence": "Game 0032 round 5: Laelia came down after combat."}
    keeps = {"claim": "Mulligan a two-land seven.", "kind": "opening_hand", "cards": [], "evidence": "Stuck on two lands.", "games": [G31, "0033"]}
    vague = {"claim": "Attack the leader.", "kind": "combat", "cards": [], "evidence": "It attacked whoever hit it last."}
    assert merge_lessons(known, [ZUKO_FIRST, haste, keeps, vague], games=[G31, G32, G33], prefix="L") == (4, 1)
    assert [k["games"] for k in known] == [[G31], [G32], [G31, G33], []]      # not all three games of the batch for each
    assert [k["status"] for k in known] == ["tentative", "tentative", "validated", "tentative"]   # two games bear it out, not two batches
    assert cited_games(vague, [G31]) == [G31] and cited_games(vague, [G31, G32]) == []   # one game studied can only mean that game

    # The same lesson from a second game is borne out; the same games studied again are no second witness.
    again = {**ZUKO_FIRST, "claim": "Get Zuko onto the battlefield ahead of Isshin.", "same_as": "L001", "evidence": "Game 0033: Zuko first again."}
    assert merge_lessons(known, [again], games=[G31, G33], prefix="L") == (0, 1) and known[0]["games"] == [G31, G33] and known[0]["status"] == "validated"
    assert merge_lessons(known, [again], games=[G31, G33], prefix="L") == (0, 0) and len(known[0]["evidence"]) == 2


def test_opposite_advice_is_never_merged_on_its_wording_and_a_doubted_restatement_is_kept_apart():
    known: list[dict] = []
    merge_lessons(known, [ZUKO_FIRST], games=[G31], prefix="L")
    opposite = {**ZUKO_FIRST, "claim": "Cast Isshin before Zuko: every exile payoff needs him in play.", "evidence": "Game 0032."}
    # As like the recorded claim as two sentences can be, and the opposite. Without `same_as` it is simply another lesson.
    assert merge_lessons(known, [opposite], games=[G32], prefix="L") == (1, 0) and [k["status"] for k in known] == ["tentative", "tentative"]
    # Even when its writer says it restates L001, code sees the two cards change places and does not take its word.
    known = known[:1]
    assert merge_lessons(known, [{**opposite, "same_as": "L001"}], games=[G32], prefix="L") == (1, 0)
    assert known[0]["games"] == [G31] and known[0]["status"] == "tentative" and known[1]["restates_doubted"].startswith("L001: it names ")
    assert reversal(ZUKO_FIRST, "Cast Fire Lord Zuko ahead of Isshin, Two Heavens as One.", []) is None
    assert reversal(ZUKO_FIRST, "Do not cast Zuko before Isshin.", []) == "one is put in the negative and the other is not"
    # Word for word the same claim is the same lesson, with no nomination needed.
    assert merge_lessons(known, [{**ZUKO_FIRST, "evidence": "Game 0033."}], games=[G33], prefix="L") == (0, 1) and known[0]["games"] == [G31, G33]


def test_a_lesson_contradicted_as_often_as_borne_out_stops_being_taught():
    known: list[dict] = []
    merge_lessons(known, [ZUKO_FIRST], games=[G31], prefix="L")
    against = {"claim": "Cast Isshin first when Zuko would die to the removal you can see.", "kind": "sequencing", "cards": ZUKO_FIRST["cards"],
               "evidence": "Game 0032 round 4: Zuko was cast first into open mana and exiled; Isshin would have lived.", "contradicts": "L001"}
    assert merge_lessons(known, [against], games=[G32], prefix="L") == (1, 0)
    first, second = known
    assert first["status"] == "contested" and first["against_games"] == [G32] and "exiled" in first["against"][0] and first["games"] == [G31]
    assert second["status"] == "tentative" and second["contradicts"] == "L001"
    merge_lessons(known, [against], games=[G32], prefix="L")
    assert first["against_games"] == [G32] and len(known) == 2                       # the same game again is no second witness against it either
    merge_lessons(known, [{**ZUKO_FIRST, "evidence": "Game 0033."}], games=[G33], prefix="L")
    assert first["status"] == "validated" and standing({**first, "against_games": [G32, "x"]}) == "contested"   # two for, one against: taught again
    assert "contradicts" in LESSONS_SCHEMA["properties"]["lessons"]["items"]["properties"] and "contested" in PRIMER_SYSTEM and "contested" in GENERIC_SYSTEM


def test_lessons_recorded_before_evidence_was_matched_to_games_still_load_and_are_read_by_their_evidence(tmp_path):
    batch = [G31, G32, G33, "2026-09-21_132410_pod-d_0034"]
    old = [{"id": "L001", "claim": "Hold X spells for combat.", "kind": "mana", "status": "validated", "cards": [], "recorded": "2026-09-21", "stale": False,
            "evidence": ["Game 0032 round 4: Embercleave. Game 0034 round 6: Electrodominance.", "Game 0061: four red wasted."], "games": [*batch, "2026-09-25_101656_pod-e_0061"]},
           {"id": "L002", "claim": "Foretell the Comet.", "kind": "sequencing", "status": "tentative", "cards": [], "recorded": "2026-09-21", "stale": False,
            "evidence": ["Game 0034: foretold on round 5."], "games": batch},
           {"id": "L003", "claim": "Keep three lands.", "kind": "opening_hand", "status": "validated", "cards": [], "recorded": "2026-09-21",
            "evidence": ["Round 2: stuck.", "another game"], "games": ["one-game", "another-game", "a-third"]}]
    path = tmp_path / "lessons.jsonl"
    path.write_text("".join(json.dumps(k) + "\n" for k in old), encoding="utf-8")
    read = read_lessons(path)
    assert [len(k["games"]) for k in read] == [3, 1, 2] and [k["status"] for k in read] == ["validated", "tentative", "validated"]
    assert read[0]["games"] == [G32, batch[3], "2026-09-25_101656_pod-e_0061"]       # five games credited, three with evidence


def test_a_primer_is_checked_for_cards_its_list_does_not_run(database, tmp_path):
    source = tmp_path / "talrand.txt"
    source.write_text("1 Sol Ring\n1 Opt\n1 Sea Gate Restoration\n96 Island\n\n1 Talrand, Sky Summoner\n", encoding="utf-8")
    project = DeckProject.init(source, database, root=tmp_path / "decks", name="talrand")
    text = ("## Gameplan\nCast Talrand, Sky Summoner and hold Opt. Sol Ring first; Sea Gate, Reborn is a land.\n"
            "- Wrath of God effects aside, keep Rhystic Study out. Lightning Bolts are not ours. Ramp into Time Warp.\n")
    assert cards_named(text, database) == ["Talrand, Sky Summoner", "Opt", "Sol Ring", "Sea Gate, Reborn", "Wrath of God", "Rhystic Study", "Time Warp"]
    assert project.primer_problems(database, text) == ["Wrath of God", "Rhystic Study", "Time Warp"]
    (project.path / "primer.md").write_text("Cast Talrand, Sky Summoner. Demonic Tutor effects aside, draw with Opt.\n", encoding="utf-8")
    assert project.primer_problems(database) == ["Demonic Tutor"]


def test_a_one_word_card_name_is_checked_where_it_can_only_be_the_card(database, tmp_path):
    text = ("## Counterspell\n- Cultivate early. Hold Counterspell for the wrath, and never Armageddon. Opt, Rhystic Study or Island are fine.\n"
            "- Make a Treasure. The Forest plan is slow: *Forest* first.\n")
    assert cards_named(text, database) == ["Counterspell", "Cultivate", "Armageddon", "Opt", "Rhystic Study", "Island", "Forest"]
    # A heading and a bullet's first word prove nothing; a capital mid-sentence does; a list is carried by the card in it.
    assert cards_meant(text, database) == ["Counterspell", "Armageddon", "Opt", "Rhystic Study", "Island", "Forest"]
    assert cards_meant(text, database, common=frozenset({"forest", "island"})) == ["Counterspell", "Armageddon", "Opt", "Rhystic Study", "Island"]
    assert cards_meant("Cultivate, Opt and Sol Ring come first. Cultivate again. Opt.", database) == ["Cultivate", "Opt", "Sol Ring"]
    assert cards_meant("Cultivate your board. Opt for the slow line.", database) == []                 # words, at the head of their sentences
    # The card data has one-word "cards" no Commander deck can hold (theme cards called Dragons and Zuko, a playtest card called X).
    odd = [{"oracle_id": name, "name": name, "type_line": "Card", "legalities": {"commander": legality}} for name, legality in (("Dragons", "not_legal"), ("Farewell", "legal"))]
    CardDatabase.build(odd, tmp_path / "odd.sqlite", source="test", updated_at="")
    assert cards_meant("Hold removal for the Dragons, and for Farewell.", CardDatabase(tmp_path / "odd.sqlite")) == ["Farewell"]
    source = tmp_path / "talrand.txt"
    source.write_text("1 Sol Ring\n1 Opt\n97 Island\n\n1 Talrand, Sky Summoner\n", encoding="utf-8")
    project = DeckProject.init(source, database, root=tmp_path / "decks", name="talrand")
    assert project.primer_problems(database, text) == ["Counterspell", "Armageddon", "Rhystic Study", "Forest"]
    # The general guide beside the project says which words are words: it writes "forest" without a capital, and "Armageddon" never.
    guide = GenericGuide(tmp_path / "decks")
    guide.path.mkdir()
    (guide.path / "primer.md").write_text("- Keep a forest and an answer. Game 0031: Armageddon ended it.\n", encoding="utf-8")
    assert {"forest", "answer", "ended"} <= guide.vocabulary() and not {"armageddon", "game", "keep"} & guide.vocabulary()
    assert project.primer_problems(database, text) == ["Counterspell", "Armageddon", "Rhystic Study"]


def test_the_guides_bullets_are_marked_from_the_record_and_not_by_their_writer(tmp_path):
    lessons = [{"id": "G001", "claim": "Pay taxes in cards.", "kind": "politics", "status": "tentative", "cards": [], "evidence": ["Game 0031."], "games": [G31]},
               {"id": "G002", "claim": "Count the crack-back.", "kind": "combat", "status": "validated", "cards": [], "evidence": ["0031", "0032"], "games": [G31, G32]},
               {"id": "G003", "claim": "Never attack.", "kind": "combat", "status": "contested", "cards": [], "evidence": ["0031"], "games": [G31], "against_games": [G32]}]
    written = "\n".join(["# Playing well", "## Attacking", "- Count the crack-back before an all-in. [G002]", "- *(Seen once.)* Attack whoever is winning.",
                         "- Pay a repeating tax in cards, not life (seen once). [G001]", "- Stay home. [G003]", "- Pay in cards and count the swing back. [G001, G002]",
                         "- Spend all your mana. [seed]", "Prose is left alone."])
    marked = mark_guide(written, lessons).splitlines()
    assert marked == ["# Playing well", "## Attacking", "- Count the crack-back before an all-in. [G002]", "- Attack whoever is winning. [seed]",
                      f"- {SEEN_ONCE}Pay a repeating tax in cards, not life. [G001]", "- Pay in cards and count the swing back. [G001, G002]",
                      "- Spend all your mana. [seed]", "Prose is left alone."]
    assert mark_guide("\n".join(marked), lessons).splitlines() == marked                      # marking what is marked changes nothing

    guide = GenericGuide(tmp_path / "decks")
    guide.path.mkdir(parents=True)
    (guide.path / "lessons.jsonl").write_text("".join(json.dumps(k) + "\n" for k in lessons), encoding="utf-8")
    (guide.path / "primer.md").write_text("- Spend all your mana.\n", encoding="utf-8")

    class Writer(FakeRunner):
        def ask(self, system, prompt, *, schema=None, **_):
            self.asked.append({"system": system, "prompt": prompt})
            return Reply(data=None, text=written, cost_usd=0.0, seconds=0.1, model="fake")
    writer = Writer([], Budget(max_calls=5))
    assert rewrite_generic(guide, writer, echo=lambda *_: None).splitlines() == marked and guide.primer().splitlines() == marked
    asked = writer.asked[0]
    assert "- G001 [tentative, 1 game(s)" in asked["prompt"] and "- G003 [contested" in asked["prompt"]
    assert "Keep what THE GUIDE AS IT STANDS says" not in asked["system"] and "[seed]" in asked["system"] and "added from the record" in asked["system"]


def test_code_checks_a_lesson_against_the_computed_record_where_it_can():
    def row(turns, missed, none):
        return {"totals": {"turns": turns, "land_drops_missed_with_a_land_in_hand": missed, "turns_with_no_land_to_play": none}}
    piloted = {G31: row(8, 0, 3), G32: row(5, 1, 0)}
    screwed = {"claim": "Play a land every turn.", "evidence": "Game 0031: it missed land drops on rounds 4, 5 and 6, and in round 9 it died."}
    notes = computed_notes(screwed, piloted)
    assert len(notes) == 2 and "round 9" in notes[0] and "8 turn(s)" in notes[0] and "no land drop was missed with a land in hand (3 early turn(s) had no land to play)" in notes[1]
    assert computed_notes({"claim": "Play a land every turn.", "evidence": "Game 0032 round 3: it missed its land drop holding two."}, piloted) == []
    assert computed_notes({"claim": "Attack.", "evidence": "It never attacked."}, piloted) == []          # no game named among several: nothing code can check
    assert "computed record is the authority" in LESSON_CHECK and "WHAT CODE FOUND" in LESSON_CHECK
