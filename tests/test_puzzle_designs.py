"""Puzzles somebody thought up: how they are read, checked for made-up cards, and handed on to be sharpened."""

import json

import pytest

from fcsim.cards import CardDatabase
from fcsim.forge.puzzles.compose import as_draft, changed
from fcsim.forge.puzzles.position import hinted, read_designs, unknown_cards
from fcsim.forge.puzzles.runs import verdicts
from fcsim.forge.puzzles.script import Script
from fcsim.forge.puzzles.themes import Theme

DESIGN = {"name": "small", "idea": "Shock does nothing. The winning line: cast Fling, and Shock stays in hand.",
          "me": {"life": 5, "battlefield": ["Mountain", "Mountain", "Grizzly Bears|Tapped"], "hand": ["Fling", "Duress"], "library": []},
          "them": {"life": 2, "battlefield": ["Island"], "hand": ["Dispel"], "poison": 3}}


@pytest.fixture
def design(tmp_path):
    path = tmp_path / "somebody.json"
    path.write_text(json.dumps([DESIGN]), encoding="utf-8")
    return read_designs(path)[0]


def test_a_design_becomes_a_position(design):
    board = design["position"]["board"]
    assert "p1life=2" in board and "p1counters=POISON=3" in board and "p0battlefield=Mountain;Mountain;Grizzly Bears|Tapped" in board
    assert any(line.startswith("p0library=Plains") for line in board)  # an empty library would lose to a draw


def test_the_commanders_added_to_a_puzzle_do_nothing_from_the_command_zone():
    """Derevi could be put into play from there for four mana, in puzzles that had no Derevi (2026-12-25)."""
    from fcsim.forge.puzzles.position import COMMANDERS, OPPONENTS

    db = CardDatabase()
    for name in (*COMMANDERS.values(), *OPPONENTS):
        text = " ".join(face.oracle_text for face in db.get(name).faces).lower()
        assert "command zone" not in text and "eminence" not in text and "commander ninjutsu" not in text, name


def test_a_design_may_say_how_many_turns_there_are(design, tmp_path):
    (tmp_path / "it.json").write_text(json.dumps([DESIGN | {"turns": 2}]), encoding="utf-8")
    assert read_designs(tmp_path / "it.json")[0]["position"] == design["position"] | {"turns": 2} and "turns" not in design["position"]


def test_cards_that_do_not_exist_are_named():
    known = frozenset({"Fling", "Duress", "Mountain", "Island", "Dispel"})
    assert unknown_cards(DESIGN, CardDatabase(), known) == ["Grizzly Bears"]  # Forge has no script for it, here
    wrong = {**DESIGN, "me": {**DESIGN["me"], "hand": ["Flinging Things"]}}
    assert "Flinging Things" in unknown_cards(wrong, CardDatabase(), known | {"Grizzly Bears"})


def test_the_hint_is_the_line_or_what_is_named_after_it(design):
    assert hinted(design) == {"Fling"}
    assert hinted({**design, "line": ["Duress"]}) == {"Duress"}


def test_sharpening_keeps_what_was_designed(design):
    import random
    colors = {"Fling": frozenset("R"), "Duress": frozenset("B"), "Shock": frozenset("R"), "Opt": frozenset("U"), "Hill Giant": frozenset("R")}
    kind = Theme("designed", "WUBRG", (("hand", 1, 1, ("Shock",)),), (("hand", 1, 1, ("Opt",)), ("battlefield", 1, 1, ("Hill Giant",))))
    draft = as_draft(design, kind, colors)
    assert draft.position()["board"].count("p1life=2") == 1 and draft.lands == 2 and draft.poison == 3
    rng = random.Random(1)
    for _ in range(200):
        draft = changed(draft, rng, colors)
        board = "\n".join(draft.position()["board"])
        assert all(name in board for name in ("Fling", "Duress", "Grizzly Bears|Tapped", "Dispel"))


def test_a_creature_reads_the_same_however_it_came_by_its_keywords():
    from fcsim.forge.engine.worker import keywords_in_order
    one, other = ({"options": [{"label": f"Nivix Cyclops 7/4 [{words}]: Attack Prosper, 10 life"}, {"label": "Pass"}]} for words in ("Haste, Defender, Trample", "Trample, Defender, Haste"))
    assert keywords_in_order(one) == keywords_in_order(other)
    assert one["options"][0]["label"] == "Nivix Cyclops 7/4 [Defender, Haste, Trample]: Attack Prosper, 10 life"


def test_a_design_once_settled_stays_settled(tmp_path):
    rows = [{"key": "a/x, y 1", "name": "x", "result": "x: not settled"}, {"key": "a/x, y 1, 240s", "name": "x", "result": "x: 47, won"},
            {"key": "a/x, y 1, 80s", "name": "x", "result": "x: not settled"}, {"key": "a/y 1", "result": "ForgeError"}]
    (tmp_path / "j.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    found = verdicts(tmp_path / "j.jsonl")
    assert found["a/x, y 1"]["result"] == "x: 47, won" and found["a/y 1"]["result"] == "ForgeError"


def test_the_players_keep_their_names_where_the_table_asks_for_it(tmp_path):
    """They go by the cards and are said in every other option, so one card more made a stored strategy useless (2026-12-24)."""
    def named(**more) -> list[str]:
        path = tmp_path / "table.json"
        path.write_text(json.dumps([{**DESIGN, "them": {**DESIGN["them"], "life": 7}, **more}]), encoding="utf-8")
        return read_designs(path)[0]["position"]["names"]

    assert named(commanders=["Edgar Markov", "Talrand, Sky Summoner"]) == ["Edgar Markov", "Talrand"] != named()


def test_a_line_names_the_only_creatures_that_attack():
    """Which ones can attack changes with what the opponent does, and an attack is one answer for all of them."""
    script = Script(["only Memnite + Bear Cub attack"], ["Edgar Markov", "Talrand"])
    both = "Memnite 1/1: Attack Talrand, 9 life, 0 untapped creature(s) / Bear Cub 2/2: Attack Talrand, 9 life, 0 untapped creature(s)"
    assert script.fits(both + " / Hill Giant 3/3: Don't attack") and script.fits("Memnite 1/1: Attack Talrand, 9 life, 0 untapped creature(s)")
    assert not script.fits(both.replace("Bear Cub 2/2: Attack Talrand, 9 life, 0 untapped creature(s)", "Bear Cub 2/2: Don't attack")) and not script.fits("Pass priority")
    assert not script.fits(both + " / Hill Giant 3/3: Attack Talrand, 9 life, 0 untapped creature(s)")


def test_a_line_names_all_that_is_chosen():
    script = Script(["only Blood Artist + Barbtooth Wurm"], ["Edgar Markov"])
    two = "Barbtooth Wurm {5}{G} — Creature - Wurm / Blood Artist {1}{B} — Creature - Vampire"
    assert script.fits(two) and not script.fits(two + " / Hill Giant {3}{R} — Creature - Giant") and not script.fits("Blood Artist {1}{B} — Creature - Vampire")


def test_what_a_line_does_not_speak_of_is_aimed_at_the_opponent():
    script = Script([], ["Edgar Markov"])
    ask = {"decision": "choose_entity", "options": []}
    both = ["Edgar Markov (you), 3 life", "Edgar Markov (you), 3 life / Talrand, 9 life", "Talrand, 9 life", "Hill Giant 3/3 (yours, Battlefield)"]
    assert script.says(ask, both, False) == 2 and script.says(ask, both[3:], False) == 0 and script.says(ask, ["Pay 2 life", "Don't pay"], False) == 1
