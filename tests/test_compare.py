"""Two lists on the same pods: the difference within pods on games with a known truth, the cards that lie where others did, and the run."""

from __future__ import annotations

import random
import threading
from pathlib import Path

import pytest

from fcsim.forge.batch.seating import seat_order
from fcsim.forge.tuning import compare
from fcsim.forge.tuning.compare import read_compare, render_compare, run_compare
from fcsim.forge.tuning.config import TuningConfig

NAMES = ["Boss", "Foe 1", "Foe 2", "Foe 3"]


@pytest.fixture(autouse=True)
def _lists(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """The lists by their paths, without a card database."""
    lists = {tmp_path / "new.txt": ["Island", "Island", "Fog", "Ponder"], tmp_path / "old.txt": ["Island", "Opt", "Ponder", "Shock"], tmp_path / "other.txt": ["Island"]}
    monkeypatch.setattr(compare, "CardDatabase", lambda: None)
    monkeypatch.setattr(compare, "load_base_deck", lambda path, _: (["Other" if path.name == "other.txt" else "Boss"], lists[path], None))


def _config(tmp_path: Path, **kw) -> TuningConfig:
    return TuningConfig(base_deck=tmp_path / "new.txt", opponents=[tmp_path / f"o{i}.txt" for i in range(6)], out_dir=tmp_path / "out", workers=3, seed=5000, **kw)


def _player(calls: list, *, better: float = 0.0, stop_after: int | None = None):
    """The first deck wins one pod in four, by the luck of its seed, and with the new list in `better` more."""
    lock = threading.Lock()

    def play(*, decks, own, takes, seed, out_dir: Path, echo) -> dict:
        with lock:
            calls.append((out_dir.name, seed, tuple(decks[1:]), dict(takes)))
            halted = stop_after is not None and len(calls) > stop_after
        won = random.Random(f"w{seed}").random() < 0.25 + (better if decks[0].name == "new.txt" else 0)
        table = [NAMES[i] for i in seat_order(seed, 4)]
        winner = "Boss" if won else next(name for name in table if name != "Boss")
        game = {"game_id": "game-001", "winner": winner, "is_draw": False,
                "stats": {"rounds": 8, "finish_order": [[winner], *([n] for n in table if n != winner)], "seats": [{"name": n, "ai_fallbacks": 0} for n in table]}}
        return {"games": [{"stopped": "limit"} if halted else game], "names": NAMES, "batch_dir": str(out_dir), "halted": ["limit"] if halted else None,
                "cost_usd": 1.0, "llm_calls": 40}

    return play


def test_a_pod_is_played_with_both_lists_on_one_seed_and_a_new_card_lies_where_an_old_one_did(tmp_path: Path):
    calls: list = []
    summary = run_compare(_config(tmp_path), tmp_path / "old.txt", 4, player=_player(calls), echo=lambda _: None)
    games = {name: rest for name, *rest in calls}
    assert sorted(games) == [f"{pod:03d}-{which}" for pod in range(4) for which in ("new", "old")]
    for pod in range(4):
        (seed, foes, takes), (other_seed, other_foes, none) = games[f"{pod:03d}-new"], games[f"{pod:03d}-old"]
        assert (seed, foes) == (other_seed, other_foes) == (5000 + pod, foes)
        assert takes == {"Fog": "Opt"} and none == {}, "a second Island is no new card: every Island would lie where Shock did"
    assert (summary["added"], summary["removed"]) == (["Fog", "Island"], ["Opt", "Shock"])
    with pytest.raises(ValueError, match="different commanders"):
        run_compare(_config(tmp_path), tmp_path / "other.txt", 4, player=_player([]), echo=lambda _: None)


def test_the_difference_is_measured_within_the_pods(tmp_path: Path):
    summary = run_compare(_config(tmp_path), tmp_path / "old.txt", 400, player=_player([], better=0.15), echo=lambda _: None)
    assert summary["pods"] == 400 and summary["won"]["old only"] == 0
    assert summary["wins"]["ci95"][0] < 0.15 < summary["wins"]["ci95"][1]
    assert summary["wins"]["se"] < 0.02, "the luck both games share is out of it: two samples side by side have an error of 0.03"
    assert "New minus old, win rate: +1" in render_compare(summary)


def test_a_comparison_goes_on_where_it_stopped_and_holds_to_its_lists(tmp_path: Path):
    stopped = run_compare(_config(tmp_path), tmp_path / "old.txt", 5, player=_player([], stop_after=4), echo=lambda _: None)
    assert stopped["halted"] and stopped["pods"] < 5
    more: list = []
    summary = run_compare(_config(tmp_path), tmp_path / "old.txt", 6, player=_player(more), echo=lambda _: None)
    assert summary["pods"] == 6 and summary == read_compare(tmp_path / "out")
    assert len(more) == 12 - sum(row["games"] for row in stopped["lists"].values())
    with pytest.raises(ValueError, match="old changed"):
        run_compare(_config(tmp_path), tmp_path / "new.txt", 6, player=_player([]), echo=lambda _: None)
