"""scripts/puzzles/design.py: what a model is asked for, and what becomes of its answer. No model is asked."""
import json
import sys
from argparse import Namespace
from pathlib import Path

import pytest

from fcsim.agents import FakeRunner

SCRIPTS = Path(__file__).parent.parent / "scripts/puzzles"
SHOCK = {"name": "Shock", "idea": "", "me": {"life": 9, "battlefield": ["Mountain"], "hand": ["Shock"]}, "them": [{"life": 3, "battlefield": [], "hand": []}], "play": ["Cast Shock", "opponent"]}


@pytest.fixture
def design(tmp_path, monkeypatch):
    """The script, with an empty folder for its data."""
    from fcsim.forge.engine.install import ForgeError, forge_dir
    try:
        forge_dir()
    except ForgeError as exc:
        pytest.skip(str(exc))
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.chdir(SCRIPTS.parent.parent)  # common.py goes there
    import candidates
    import common
    import design
    import play
    for module in (common, candidates, design, play):
        monkeypatch.setattr(module, "DATA", tmp_path)
    (tmp_path / "designs").mkdir()
    return design


def test_no_card_is_dealt_twice_and_none_that_a_puzzle_plays(design, monkeypatch):
    from fcsim.forge.puzzles.library import played_cards
    requests = design.Requests()
    requests.pool = {"a": {"idea": "x", "design": SHOCK, "book": []}}
    first = requests.next(1, ("claude", "some-model", "low"))
    text = requests.text(first)
    assert all(f"- {name} " in text for name in first["cards"]) and "@" not in text
    (design.DATA / "designs/asked.jsonl").write_text(json.dumps(first | {"designs": [], "won": [], "cost_usd": 0}) + "\n")
    book = [{"ask": ["choose_action", "", "", "MAIN1"], "say": "Cast Shock {R}", "of": 2, "then": -1}]
    assert played_cards(book) == {"Shock"}
    monkeypatch.setattr(design, "rows", lambda: {"a": {"by": "claude", "name": "a", "book": book}})
    again = design.Requests()
    assert not {*first["cards"], "Shock"} & set(again.left) and len(again.left) >= len(requests.left) - len(first["cards"]) - 1


def test_a_design_that_fails_goes_back_with_the_provers_word(design, monkeypatch):
    good, healthy = SHOCK | {"name": "Fine", "them": [SHOCK["them"][0] | {"life": 1}]}, SHOCK | {"them": [SHOCK["them"][0] | {"life": 3}]}
    mended = SHOCK | {"them": [SHOCK["them"][0] | {"life": 2}]}
    fake = FakeRunner([{"designs": [good, healthy]}, {"designs": [mended]}])
    monkeypatch.setattr(design, "make_runner", lambda *_, budget, **__: setattr(fake, "budget", budget) or fake)
    monkeypatch.setattr(design, "LEAST", 0)  # these two are as easy as can be
    requests = design.Requests()
    requests.pool = {"a": {"idea": "x", "design": SHOCK, "book": []}}
    design.run(requests, {"claude": fake.budget}, requests.next(1, ("claude", "some-model", "low")), Namespace(fixes=2, seconds=20, workers=1))
    assert len(fake.asked) == 2, "what is proved is not sent back"
    assert "does nothing" in fake.asked[1]["prompt"] and "does nothing" not in fake.asked[0]["prompt"].split("THE FORM")[0]
    row = json.loads((design.DATA / "designs/asked.jsonl").read_text())
    assert row["won"] == ["Fine", "Shock"] and row["cost_usd"] == 0.02 and row["cards"]
    assert '"Fine"' not in fake.asked[1]["prompt"], "only what failed goes back"


def test_the_cards_of_a_request_nobody_answered_are_dealt_again(design, monkeypatch):
    from fcsim.agents import RunnerError
    fake = FakeRunner([RunnerError("no answer")])
    monkeypatch.setattr(design, "make_runner", lambda *_, budget, **__: setattr(fake, "budget", budget) or fake)
    requests = design.Requests()
    requests.pool = {"a": {"idea": "x", "design": SHOCK, "book": []}}
    left = list(requests.left)
    design.run(requests, {"claude": fake.budget}, requests.next(1, ("claude", "some-model", "low")), Namespace(fixes=1, seconds=20, workers=1))
    assert len(requests.left) < len(left) and design.Requests().left == left


def test_the_spread_takes_what_is_new_and_no_card_too_often(design):
    from candidates import spread

    def board(score: int, *cards: str) -> dict:
        return {"measure": {"score": score}, "book": [{"ask": ["choose_action", "", "", "MAIN1"], "say": f"Cast {card} {{R}}", "of": 2, "then": n + 1} for n, card in enumerate(cards)]}

    pool = {"mine": board(0, "Opt"), "same": board(30, "Shock", "Opt"), "wide": board(12, "Fling", "Negate", "Shock"), "more": board(20, "Shock", "Berserk"), "easy": board(3, "Dispel")}
    assert spread(pool, ["mine"], {"Shock"}) == ["mine", "wide", "more"], "Shock is played twice then"


def test_a_board_that_was_tested_again_is_still_its_designers(design, monkeypatch):
    """A second look at a board of Sonnet's was kept as mine, went into the suite as that, and took a card's place from another (2026-12-26)."""
    import candidates
    import play

    def row(by: str, *cards: str) -> dict:
        book = [{"ask": ["choose_action", "", "", "MAIN1"], "say": f"Cast {card} {{R}}", "of": 2, "then": n + 1} for n, card in enumerate(cards)]
        return {"by": by, "name": cards[0], "book": book, "measure": {"score": 20}, "position": {"board": [*cards]}}

    monkeypatch.setattr(play, "rows", lambda: {"sonnet/Shock": row("sonnet", "Shock", "Opt"), "claude/Shock": row("claude", "Shock", "Opt"), "opus/Fling": row("opus", "Fling", "Opt")})
    monkeypatch.setattr(candidates, "read", lambda _: [])
    (design.DATA / "ours.json").write_text("{}")
    assert {c["key"] for c in candidates.generated([])} == {"sonnet/Shock", "opus/Fling"}
