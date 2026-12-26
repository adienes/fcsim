"""One seat a game played by another pilot: the draw of the seat, the comparison on games with a known truth, and the run."""

from __future__ import annotations

import random
import threading
from collections import Counter
from pathlib import Path

import pytest

from fcsim.agents import Budget
from fcsim.forge.analysis.significance import binomial_p
from fcsim.forge.batch.seating import seat_order
from fcsim.forge.tuning.calibrate import SEATS, drawn_decks, pilots_summary, read_pilots, render_pilots, run_pilots
from fcsim.forge.tuning.config import EvolutionConfig, pilot_runners

NAMES = ["Boss", "Foe 1", "Foe 2", "Foe 3"]


def _config(tmp_path: Path, **kw) -> EvolutionConfig:
    settings = dict(model="strong", effort="high", opponent_model="weak", workers=3, seed=5000)
    return EvolutionConfig(base_deck=tmp_path / "boss.txt", pool_cards=[], opponents=[tmp_path / f"o{i}.txt" for i in range(7)],
                           out_dir=tmp_path / "out", **{**settings, **kw})


def _game(seed: int, own: int, winner: str | None) -> dict:
    """A finished game of the four decks, seated as the pod seats them."""
    table = [NAMES[i] for i in seat_order(seed, SEATS)]
    losers = [n for n in table if n != winner]
    return {"game_id": "game-001", "winner": winner, "is_draw": winner is None,
            "stats": {"rounds": 8, "finish_order": [[winner], *([n] for n in losers)] if winner else [table],
                      "seats": [{"name": n, "ai_fallbacks": 0} for n in table]},
            "llm": {"by_seat": {n: {"model": "strong" if n == NAMES[own] else "weak", "calls": 10, "estimated_cost_usd": 0.25} for n in table}}}


def _player(calls: list, *, strength: float = 1.0, stop_after: int | None = None, break_on: tuple = ()):
    lock = threading.Lock()

    def play(*, decks, own, seed, out_dir: Path, echo) -> dict:
        with lock:
            calls.append((out_dir.name, seed, own, tuple(decks)))
            halted = stop_after is not None and len(calls) > stop_after
        winner = random.Random(f"w{seed}").choices(NAMES, [strength if i == own else 1.0 for i in range(SEATS)])[0]
        game = _game(seed, own, winner)
        if out_dir.name in break_on:
            game["error"] = "engine broke"
        return {"games": [{"stopped": "limit"} if halted else game], "names": NAMES, "batch_dir": str(out_dir),
                "halted": ["limit"] if halted else None, "cost_usd": 1.0, "llm_calls": 40}

    return play


def test_the_pilot_sits_at_every_place_as_often_and_gets_the_common_deck_one_game_in_four():
    places, decks = Counter(), Counter()
    for block in range(100):
        own = drawn_decks(5000, block)
        assert own == drawn_decks(5000, block)
        seated = [seat_order(5000 + SEATS * block + game, SEATS).index(deck) for game, deck in enumerate(own)]
        assert sorted(seated) == [0, 1, 2, 3]
        decks.update(own)
        places.update(zip(own, seated, strict=True))
    assert abs(decks[0] - 100) <= 5 and all(70 <= decks[i] <= 130 for i in (1, 2, 3))
    assert len(places) == 16  # no deck is tied to a place


def test_the_model_under_test_plays_the_drawn_deck_and_the_other_model_the_rest(tmp_path: Path):
    make = pilot_runners(_config(tmp_path, backend="claude", model="claude-sonnet-5-6", opponent_model="claude-haiku-5-5"), Budget(), own=2)
    assert [make(i, "x").model for i in range(4)] == ["claude-haiku-5-5"] * 2 + ["claude-sonnet-5-6", "claude-haiku-5-5"]


@pytest.mark.parametrize(("strength", "low", "high"), [(1.0, 0.8, 1.25), (3.0, 2.4, 3.8)])
def test_the_comparison_finds_the_strength_that_is_there(tmp_path: Path, strength, low, high):
    summary = run_pilots(_config(tmp_path), 1200, player=_player([], strength=strength), echo=lambda _: None)
    assert low < summary["strength"][0] < high and summary["strength"][1] < strength < summary["strength"][2]
    assert (summary["win_p"] < 0.001) == (strength > 1) and (summary["borda_p"] < 0.001) == (strength > 1)


def test_a_drawn_game_counts_for_nobody_and_chance_is_exact():
    rows = [{"kind": "played", "llm_calls": 1, "cost_usd": 0.0, "seats": [
        {"deck": n, "place": i, "tested": i == game % 4, "in_every_pod": i == 0, "won": game > 0 and i == 0, "borda": 0.5,
         "fallbacks": 0, "calls": 1, "cost_usd": None} for i, n in enumerate(NAMES)]} for game in range(4)]
    config = {"model": "strong", "effort": "high", "opponent_model": "weak", "opponent_effort": None}
    summary = pilots_summary(config, rows)
    assert (summary["games"], summary["decided"], summary["expected_wins"], summary["wins"]) == (4, 3, 0.75, 0)
    assert binomial_p(4, 4, 0.25) == pytest.approx(1 / 256) and binomial_p(1, 4, 0.25) == pytest.approx(1.0)
    assert "strong (high) in one seat" in render_pilots(summary) and "weak (high) in the others" in render_pilots(summary)


def test_a_run_goes_on_where_it_stopped_and_refuses_other_settings(tmp_path: Path):
    calls: list = []
    stopped = run_pilots(_config(tmp_path), 10, player=_player(calls, stop_after=5), echo=lambda _: None)
    assert stopped["halted"] and stopped["games"] == 5 and stopped["planned"] == 12  # whole blocks of four
    more: list = []
    summary = run_pilots(_config(tmp_path), 10, player=_player(more, break_on=("011",)), echo=lambda _: None)
    assert len(more) == 7 and summary["games"] == 11 and summary["left_out_errors"] == 1
    assert summary["estimated_cost_usd"] == len(calls) + len(more)  # a stopped game cost too
    assert summary["by_pilot"]["others"]["games"] == 33 and summary["by_pilot"]["tested"]["calls"] == 110
    assert all(len(set(decks)) == 4 and decks[0] == tmp_path / "boss.txt" for *_, decks in calls + more)
    assert read_pilots(tmp_path / "out")["wins"] == summary["wins"]
    with pytest.raises(ValueError, match="opponent_model"):
        run_pilots(_config(tmp_path, opponent_model="other"), 10, player=_player([]), echo=lambda _: None)
