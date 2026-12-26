"""The randomized-slot screen: its design, its effects on simulated games with a known truth, and its run."""

from __future__ import annotations

import json
import math
import random
import threading
from pathlib import Path

import pytest

from fcsim.forge.tuning.config import TuningConfig
from fcsim.forge.tuning.games import dealt_opponents
from fcsim.forge.tuning.rules import DeckRules
from fcsim.forge.tuning.screen import Slot, assignment, check_slots, deck_with, first_seen, parse_slots, read_screen, render_screen, run_screen, slot_effects

BASE = [f"Card {i}" for i in range(99)]
SLOTS = [Slot(("Card 1",), ("New 1",)), Slot(("Card 2",), ("New 2",)), Slot(("Card 3", "Card 4"), ("New 3", "New 4"))]


def test_slots_are_read_one_a_line_and_a_package_is_one_slot():
    slots = parse_slots("# contested\nOpt -> Ponder\n\nWear // Tear -> Negate  # cheaper\nA + B -> C + D\n")
    assert slots == [Slot(("Opt",), ("Ponder",)), Slot(("Wear // Tear",), ("Negate",)), Slot(("A", "B"), ("C", "D"))]
    assert slots[2].label == "A + B -> C + D"
    for bad in ("Opt", "Opt ->", "A + B -> C", ""):
        with pytest.raises(ValueError):
            parse_slots(bad)


@pytest.mark.parametrize("slots, fault", [
    ([Slot(("Card 1",), ("New",)), Slot(("Card 2",), ("New",))], "New is in two slots"),
    ([Slot(("Missing",), ("New",))], "Missing is not in the base deck once"),
    ([Slot(("Card 1",), ("Card 2",))], "Card 2 is already in the base deck"),
    ([Slot(("Card 9",), ("New",))], "Card 9 is locked"),
    ([Slot(("Card 1",), ("Island",))], "a basic land has several copies"),
])
def test_slots_that_cannot_be_flipped_independently_are_refused(slots, fault):
    with pytest.raises(ValueError, match=fault):
        check_slots(slots, BASE, DeckRules(commanders=(), locked={"Card 9"}))


def test_a_pair_flips_every_slot_and_a_new_card_takes_the_old_ones_line_and_place():
    flips = [assignment(5, pair, 20) for pair in range(300)]
    assert flips == [assignment(5, pair, 20) for pair in range(300)] and flips[0] != assignment(6, 0, 20)
    shares = [sum(f[j] for f in flips) / 300 for j in range(20)]
    assert all(0.38 < share < 0.62 for share in shares)
    main, takes = deck_with(BASE, SLOTS, [1, 0, 1])
    assert main[1:5] == ["New 1", "Card 2", "New 3", "New 4"] and main[5:] == BASE[5:]
    assert takes == {"New 1": "Card 1", "New 3": "Card 3", "New 4": "Card 4"}


def test_the_gauntlet_is_dealt_out_evenly():
    decks = [Path(f"d{i}") for i in range(10)]
    pods = [dealt_opponents(decks, 1, pair) for pair in range(30)]
    assert all(len(set(pod)) == 3 for pod in pods)
    faced = [sum(d in pod for pod in pods) for d in decks]
    assert sum(faced) == 90 and min(faced) >= 5
    assert all(len({d for pod in pods[3 * c:3 * c + 3] for d in pod}) == 9 for c in range(10))


def test_a_slot_is_seen_when_its_card_was_or_its_library_was_searched():
    seat = {"card_touched": {"Wear": 4, "Opt": 2}}
    assert first_seen(seat, ["Wear // Tear"], land=False) == 4 and first_seen(seat, ["Negate"], land=False) is None
    assert first_seen(seat, ["Negate", "Opt"], land=False) == 2
    # Gifts sees both of a slot's cards, though it fetches only the better one; a fetchland sees only the lands
    assert first_seen({**seat, "library_searched": 3}, ["Negate"], land=False) == 3
    assert first_seen({**seat, "library_searched_land": 1}, ["Negate"], land=False) is None
    assert first_seen({**seat, "library_searched_land": 1}, ["Plateau"], land=True) == 1
    assert first_seen({**seat, "library_searched_land": 0}, ["Plateau"], land=True) == 0
    with pytest.raises(ValueError, match="rebuild"):
        first_seen({"cards_seen": []}, ["Opt"], land=False)


def _simulated(rng: random.Random, pairs: int, effects: list[float], *, draws_everything: bool = False) -> list[dict]:
    """Games whose placement hangs on the table, on how long the deck lasts, and on each new card once it is seen: a good
    card also keeps the deck alive, so it sees more of its other slots."""
    rows = []
    for pair in range(pairs):
        table = rng.gauss(0, 0.15)
        place = [rng.randrange(99) for _ in effects]  # the slot's place in the library, the same in both games
        flips = [rng.randrange(2) for _ in effects]
        for arm, new in (("a", flips), ("b", [1 - f for f in flips])):
            last = 99 if draws_everything else 8 + rng.expovariate(1 / 18)
            score = 0.5 + table + rng.gauss(0, 0.25) + (0 if draws_everything else 0.012 * (last - 26))
            seen: list[int | None] = [None] * len(effects)
            for j in sorted(range(len(effects)), key=lambda j: place[j]):
                if place[j] <= last:
                    seen[j] = 0 if place[j] < 7 else 1 + int((place[j] - 7) // 3)
                    score += effects[j] * new[j]
                    last += 0 if draws_everything else 60 * effects[j] * new[j]
            rows.append({"pair": pair, "arm": arm, "new": new, "seen": seen, "borda": score, "won": score > 0.9})
    return rows


@pytest.mark.parametrize("draws_everything", [False, True])
def test_effects_are_recovered_without_the_bias_of_seeing_more_of_the_deck(draws_everything):
    truth = [0.10, 0.0, -0.08, 0.0]
    rng = random.Random(11)
    got = [slot_effects(_simulated(rng, 120, truth, draws_everything=draws_everything), 4) for _ in range(250)]
    for j, effect in enumerate(truth):
        estimates = [run[j]["borda"] for run in got]
        mean = sum(estimates) / len(estimates)
        noise = math.sqrt(sum((e - mean) ** 2 for e in estimates) / (len(estimates) - 1))
        stated = sum(run[j]["borda_se"] for run in got) / len(got)
        assert 0.85 < stated / noise < 1.15, (j, stated, noise)
        if effect == 0.0:  # nothing there: nothing found, and the interval holds zero as often as it says
            assert abs(mean) < 4 * noise / math.sqrt(len(got)), (j, mean)
            assert 0.91 <= sum(abs(run[j]["borda"]) <= 1.98 * run[j]["borda_se"] for run in got) / len(got) <= 0.985
        else:
            assert mean * effect > 0 and abs(mean) > 0.8 * abs(effect)
        if draws_everything:
            assert got[0][j]["share_seen"] == 1.0 and got[0][j]["unseen"] is None
        else:
            unseen = [run[j]["unseen"] for run in got]
            assert abs(sum(unseen) / len(unseen)) < 0.012, j


def test_seen_against_not_seen_would_have_found_a_blank_card_good():
    rows = _simulated(random.Random(3), 2000, [0.0])
    seen = [r["borda"] for r in rows if r["seen"][0] is not None]
    unseen = [r["borda"] for r in rows if r["seen"][0] is None]
    naive = sum(seen) / len(seen) - sum(unseen) / len(unseen)
    (effect,) = slot_effects(rows, 1)
    assert naive > 0.1 and abs(effect["borda"]) < 3 * effect["borda_se"] < naive


def test_the_best_guess_is_drawn_toward_zero_and_too_few_games_say_nothing():
    effects = slot_effects(_simulated(random.Random(2), 100, [0.0] * 12), 12)
    assert all(abs(e["best_guess"]) <= abs(e["per_game"]) for e in effects)
    assert sum(abs(e["best_guess"]) for e in effects) < 0.6 * sum(abs(e["per_game"]) for e in effects)
    assert slot_effects(_simulated(random.Random(2), 1, [0.0]), 1)[0]["borda"] is None
    assert slot_effects([], 2)[1]["per_game"] is None
    # a slot that a few games left unseen, all placed alike, is no check on the method (it read as an infinite z)
    rows = [{**r, "seen": [None if i < 5 else 3], "borda": 0.0 if i < 5 else r["borda"]}
            for i, r in enumerate(_simulated(random.Random(4), 40, [0.0]))]
    assert slot_effects(rows, 1)[0]["unseen"] is None and slot_effects(rows, 1)[0]["borda"] is not None


def _config(tmp_path: Path, **kw) -> TuningConfig:
    deck = tmp_path / "base.txt"
    deck.write_text("Commander\n1 Boss\n\nDeck\n" + "".join(f"1 {c}\n" for c in BASE), encoding="utf-8")
    return TuningConfig(base_deck=deck, opponents=[tmp_path / f"o{i}.txt" for i in range(6)], out_dir=tmp_path / "out",
                           target_bracket=None, land_bounds=None, workers=3, **kw)


def _player(calls: list, *, cost: float = 1.0, stop_after: int | None = None, break_on: tuple = ()):
    lock = threading.Lock()

    def play(*, decks, own, takes, seed, out_dir: Path, echo) -> dict:
        with lock:
            calls.append((out_dir.name, seed, tuple(decks[1:]), dict(takes), decks[0].read_text(encoding="utf-8")))
            n = len(calls)
        halted = stop_after is not None and n > stop_after
        seat = {"name": "Boss", "ai_fallbacks": 0, "card_touched": {"New 1": 2, "Card 1": 2}}
        game = {"game_id": "game-001", "winner": "Boss" if "New 1" in takes else "Foe", "is_draw": False,
                "stats": {"rounds": 8, "finish_order": [["Boss"], ["Foe"]] if "New 1" in takes else [["Foe"], ["Boss"]],
                          "seats": [seat, {"name": "Foe", "ai_fallbacks": 0}]}}
        if out_dir.name in break_on:
            game["error"] = "engine broke"
        return {"games": [{"stopped": "limit"} if halted else game], "names": ["Boss", "Foe"], "batch_dir": str(out_dir),
                "halted": ["limit"] if halted else None, "cost_usd": cost, "llm_calls": 10}

    return play


def test_a_run_plays_pairs_on_one_seed_and_table_and_goes_on_where_it_stopped(tmp_path: Path):
    calls: list = []
    stopped = run_screen(_config(tmp_path), SLOTS, 11, player=_player(calls, stop_after=5), echo=lambda _: None)
    assert stopped["halted"] and stopped["games"] == 5 and stopped["planned"] == 12
    finished = {name for name, *_ in calls[:5]}
    more: list = []
    summary = run_screen(_config(tmp_path), SLOTS, 11, player=_player(more, break_on=(calls[-1][0],)), echo=lambda _: None)
    assert {name for name, *_ in more}.isdisjoint(finished) and len(more) == 7
    assert summary["games"] == 11 and summary["left_out_errors"] == 1  # the engine's broken game is left out, and said so
    assert summary["estimated_cost_usd"] == len(calls) + len(more)  # a stopped game cost too
    by_name = {name: rest for name, *rest in [c for c in calls if c[0] in finished] + more}
    for pair in range(6):
        a, b = by_name[f"{pair:03d}a"], by_name[f"{pair:03d}b"]
        assert a[:2] == b[:2] and set(a[2]) | set(b[2]) == {"New 1", "New 2", "New 3", "New 4"} and not set(a[2]) & set(b[2])
    row = next(s for s in summary["slots"] if s["label"] == "Card 1 -> New 1")
    assert row["borda"] == pytest.approx(1.0) and row["share_seen"] == 1.0
    assert read_screen(tmp_path / "out")["games"] == 11
    text = render_screen(summary)
    assert "Card 3 + Card 4 -> New 3 + New 4" in text and "1 broken off" in text
    # more games are added to the same design, and another design is refused
    extended: list = []
    assert run_screen(_config(tmp_path), SLOTS, 16, player=_player(extended), echo=lambda _: None)["games"] == 15
    assert len(extended) == 4
    with pytest.raises(ValueError, match="slots changed"):
        run_screen(_config(tmp_path), SLOTS[:2], 16, player=_player([]), echo=lambda _: None)
    with pytest.raises(ValueError, match="effort"):
        run_screen(_config(tmp_path, effort="high"), SLOTS, 16, player=_player([]), echo=lambda _: None)


def test_a_dry_run_checks_and_plays_nothing_and_a_fault_of_the_run_is_raised(tmp_path: Path):
    calls: list = []
    summary = run_screen(_config(tmp_path), SLOTS, 4, dry_run=True, player=_player(calls), echo=lambda _: None)
    assert not calls and summary["games"] == 0 and summary["planned"] == 4
    assert json.loads((tmp_path / "out" / "design.json").read_text())["slots"][2] == [["Card 3", "Card 4"], ["New 3", "New 4"]]

    def broken(**_):
        raise RuntimeError("no Java")

    with pytest.raises(RuntimeError, match="no Java"):
        run_screen(_config(tmp_path), SLOTS, 4, player=broken, echo=lambda _: None)
