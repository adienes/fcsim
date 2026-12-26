"""The statistics and the records of games: Plackett-Luce, card attribution, seatings, reports, and the worker's watchdog."""

from __future__ import annotations

import json
import math
import random
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pytest

from fcsim.cli import parser
from fcsim.forge.analysis.against import render_against
from fcsim.forge.analysis.aggregate import aggregate_forge
from fcsim.forge.analysis.attribution import stratified_card_attribution
from fcsim.forge.analysis.directory import load_games
from fcsim.forge.analysis.records import borda_scores, extract_finish_order, finish_ranks
from fcsim.forge.analysis.report import render_report
from fcsim.forge.analysis.strength import fit_plackett_luce, pl_difference
from fcsim.forge.batch.seating import deal
from fcsim.forge.engine.install import ForgeError, forge_dir
from fcsim.forge.engine.worker import ForgeTimeoutError, ForgeWorker

# ---------------------------------------------------------------------------
# 1. Card Attribution: Game-Length, Draw-Velocity, Death-Before-Draw & Position ITT
# ---------------------------------------------------------------------------


def test_stratified_and_position_attribution_eliminate_confounding():
    """Verify:
    1. Under game-length confounding (constant draw rate), naive win%|seen gives > +6% fake bias
       for a blank card while BOTH draw-turn stratified and initial-position ITT give ~0%.
    2. Under endogenous draw-velocity confounding (winning games draw 2 cards/turn) + death before
       own draw step, initial-position ITT STILL gives ~0% bias and detects a real +12% card.
    3. Error/WatchdogTimeout games are excluded cleanly from attribution.
    """
    rng = random.Random(20261217)
    games: list[dict] = []
    length_win_probs = [(2, 0.02), (5, 0.08), (10, 0.30), (16, 0.78)]

    for idx in range(12000):
        rounds, p_win = rng.choice(length_win_probs)
        blank_pos = rng.randrange(99)
        strong_pos = rng.randrange(99)
        while strong_pos == blank_pos:
            strong_pos = rng.randrange(99)

        def draw_turn_of(pos: int) -> int | None:
            if pos < 7:
                return 0
            r = pos - 6
            return r if r <= rounds else None

        blank_r = draw_turn_of(blank_pos)
        strong_r = draw_turn_of(strong_pos)

        eff_p = min(0.98, p_win + (0.12 if strong_r is not None else 0.0))
        won = rng.random() < eff_p

        first_seen: dict[str, int] = {}
        opening: list[str] = []
        seen: list[str] = []
        if blank_r is not None:
            first_seen["Blank Card"] = blank_r
            seen.append("Blank Card")
            if blank_r == 0:
                opening.append("Blank Card")
        if strong_r is not None:
            first_seen["Strong Card"] = strong_r
            seen.append("Strong Card")
            if strong_r == 0:
                opening.append("Strong Card")

        winner = "Hero" if won else "Opp1"
        finish_order = [["Hero"], ["Opp1", "Opp2", "Opp3"]] if won else [["Opp1"], ["Hero"], ["Opp2", "Opp3"]]
        games.append(
            {
                "kind": "game_result",
                "game_id": f"syn-{idx}",
                "winner": winner,
                "is_draw": False,
                "stats": {
                    "rounds": rounds,
                    "finish_order": finish_order,
                    "seats": [
                        {
                            "name": "Hero",
                            "mode": "ai",
                            "turns": rounds,
                            "eliminated_round": 0 if won else rounds,
                            "alive": won,
                            "opening_hand": opening,
                            "cards_seen": seen,
                            "cards_played": ["Strong Card"] if strong_r is not None else [],
                            "card_first_seen_round": first_seen,
                            "card_initial_pos": {"Blank Card": blank_pos, "Strong Card": strong_pos},
                            "nonlands_in_hand_at_end": ["Blank Card"] if blank_r is not None else [],
                            "turns_log": [
                                {"turn": t, "round": t, "hand": ["Blank Card"] if (blank_r is not None and blank_r < t) else []}
                                for t in range(1, rounds + 1)
                            ],
                        },
                        {"name": "Opp1", "mode": "ai", "turns": rounds, "eliminated_round": 0 if not won else rounds},
                    ],
                },
            }
        )

    # Inject 500 WatchdogTimeout error games -> must be skipped completely without corrupting controls
    for eidx in range(500):
        games.append(
            {
                "kind": "game_result",
                "game_id": f"err-{eidx}",
                "is_draw": True,
                "error": "Watchdog timeout",
                "stats": {"rounds": 0, "seats": [{"name": "Hero", "turns": 0, "cards_seen": []}]},
            }
        )

    attr = stratified_card_attribution(games, "Hero")
    blank = attr["Blank Card"]
    strong = attr["Strong Card"]

    assert blank["naive_wr_delta"] > 0.06, f"Expected confounded naive delta > +6%, got {blank['naive_wr_delta']}"
    assert abs(blank["stratified_wr_delta"]) < 0.02, f"Expected unbiased ~0%, got {blank['stratified_wr_delta']}"
    assert blank["pos_itt_wr_delta"] is not None and abs(blank["pos_itt_wr_delta"]) < 0.025
    assert blank["opening_hand_delta"] is not None and abs(blank["opening_hand_delta"]) < 0.04
    assert blank["avg_dead_turns"] > 1.0

    assert strong["stratified_wr_delta"] > 0.08
    assert strong["stratified_borda_delta"] > 0.04
    assert strong["pos_itt_wr_delta"] is not None and strong["pos_itt_wr_delta"] > 0.06

    # Variable draw velocity confounding: winning games draw 3 cards/round vs losing games 1 card/round!
    vel_games = []
    for idx in range(6000):
        won = rng.random() < 0.30
        rounds = 8
        blank_pos = rng.randrange(99)
        draws_per_turn = 3 if won else 1
        total_drawn = 7 + rounds * draws_per_turn
        seen_blank = blank_pos < total_drawn
        vel_games.append(
            {
                "winner": "Hero" if won else "Opp",
                "is_draw": False,
                "stats": {
                    "rounds": rounds,
                    "seats": [
                        {
                            "name": "Hero",
                            "turns": rounds if won else rounds - 1,
                            "cards_seen": ["Blank"] if seen_blank else [],
                            "card_initial_pos": {"Blank": blank_pos},
                            "opening_hand": ["Blank"] if blank_pos < 7 else [],
                        }
                    ],
                },
            }
        )
    vel_blank = stratified_card_attribution(vel_games, "Hero")["Blank"]
    # Naive win%|seen is wildly confounded by draw velocity (> +10%!), while initial-position ITT stays ~0%!
    assert vel_blank["naive_wr_delta"] > 0.10
    assert vel_blank["pos_itt_wr_delta"] is not None and abs(vel_blank["pos_itt_wr_delta"]) < 0.03


def _null_card_games(rng: random.Random, n: int) -> list[dict]:
    """``n`` games in which card X does nothing; longer games are won more often, as in real batches."""
    games = []
    for _ in range(n):
        rounds = rng.choice([6, 8, 10, 12])
        pos = rng.randrange(99)
        first = 0 if pos < 7 else (pos - 6 if pos - 6 <= rounds else None)
        seen = {} if first is None else {"X": first}
        won = rng.random() < 0.25 + 0.04 * (rounds - 9)
        rest = ["O1", "O2", "O3"]
        rng.shuffle(rest)
        order = [["Hero"]] + [[o] for o in rest] if won else [[rest[0]]] + [[o] for o in rng.sample(["Hero", *rest[1:]], 3)]
        games.append({
            "winner": order[0][0],
            "is_draw": False,
            "stats": {"rounds": rounds, "finish_order": order, "seats": [{
                "name": "Hero", "turns": rounds, "cards_seen": list(seen),
                "card_first_seen_round": seen, "card_initial_pos": {"X": pos},
            }]},
        })
    return games


def test_card_attribution_se_covers_the_truth_95_percent_of_the_time_at_40_games():
    """At the owner's sample size most draw-turn strata hold one drawn game. A one-game arm has no residual of its own,
    and an SE built only from residuals came out at 0.115 against a true SD of 0.19 (67% coverage). Under the null, the
    true value of every delta is 0, so a 95% interval should hold it 95% of the time (a little more is fine)."""
    rng = random.Random(20261219)
    reps = 600
    covered = Counter()
    defined = Counter()
    for _ in range(reps):
        x = stratified_card_attribution(_null_card_games(rng, 40), "Hero")["X"]
        for kind in ("stratified_wr", "stratified_borda", "pos_itt_wr"):
            delta, se = x[f"{kind}_delta"], x[f"{kind}_se"]
            if delta is None:
                continue
            defined[kind] += 1
            covered[kind] += abs(delta) <= 1.96 * se
    for kind in ("stratified_wr", "stratified_borda", "pos_itt_wr"):
        assert defined[kind] > 0.95 * reps
        rate = covered[kind] / defined[kind]
        assert 0.93 <= rate <= 0.99, f"{kind}: 95% interval covered 0 in {rate:.3f} of null batches"


# ---------------------------------------------------------------------------
# 2. Finish Order, Borda & Plackett-Luce (Newton-Raphson + Marginal SE)
# ---------------------------------------------------------------------------


def test_finish_order_borda_and_plackett_luce_with_ties():
    g = {
        "winner": "A",
        "is_draw": False,
        "stats": {
            "rounds": 8,
            "seats": [
                {"name": "A", "alive": True, "eliminated_round": 0, "eliminated_order": 0},
                {"name": "B", "alive": False, "eliminated_round": 8, "eliminated_order": 2},
                {"name": "C", "alive": False, "eliminated_round": 5, "eliminated_order": 1},
                {"name": "D", "alive": False, "eliminated_round": 5, "eliminated_order": 1},
            ],
        },
    }
    fo = extract_finish_order(g)
    assert fo == [["A"], ["B"], ["C", "D"]]
    ranks = finish_ranks(fo)
    assert ranks == {"A": 1.0, "B": 2.0, "C": 3.5, "D": 3.5}
    borda = borda_scores(fo)
    assert math.isclose(borda["A"], 1.0)
    assert math.isclose(borda["B"], 2.0 / 3.0)
    assert math.isclose(borda["C"], 1.0 / 6.0)
    assert math.isclose(borda["D"], 1.0 / 6.0)
    assert math.isclose(sum(borda.values()) / 4.0, 0.5)

    # Synthetic Plackett-Luce dataset with true worths A > B > C > D + ties in non-last group
    rng = random.Random(42)
    true_worths = {"A": 3.0, "B": 1.8, "C": 1.0, "D": 0.5}
    rankings = []
    for i in range(400):
        rem = list(true_worths.keys())
        order = []
        while rem:
            weights = [true_worths[p] for p in rem]
            pick = rng.choices(rem, weights=weights, k=1)[0]
            order.append([pick])
            rem.remove(pick)
        if i % 10 == 0:
            # Create a non-last tie group (2nd & 3rd tied)
            order = [order[0], order[1] + order[2], order[3]]
        rankings.append(order)

    pl = fit_plackett_luce(rankings)
    assert all(v["converged"] for v in pl.values())
    assert pl["A"]["log_worth"] > pl["B"]["log_worth"] > pl["C"]["log_worth"] > pl["D"]["log_worth"]
    assert pl["A"]["elo"] > pl["B"]["elo"] > pl["C"]["elo"] > pl["D"]["elo"]
    assert math.isclose(sum(v["log_worth"] for v in pl.values()), 0.0, abs_tol=1e-2)
    assert pl["A"]["implied_win_prob_4p"] > 0.40
    assert pl["D"]["implied_win_prob_4p"] < 0.15

    # Separable 100%-win / 0%-win deck converges cleanly via Newton-Raphson with L2 prior
    extreme = fit_plackett_luce([[["Champ"], ["Mid"], ["Zero"]]] * 25)
    assert all(v["converged"] for v in extreme.values())
    assert math.isfinite(extreme["Champ"]["elo"]) and math.isfinite(extreme["Zero"]["elo"])
    assert extreme["Champ"]["elo"] > extreme["Mid"]["elo"] > extreme["Zero"]["elo"]


def test_plackett_luce_ses_are_calibrated_and_a_difference_uses_the_covariance():
    """Over repeated 60-game batches from known worths, each rating's 95% interval and the interval of a difference
    (from the covariance, since both ratings come from the same games) should hold the true value 95% of the time,
    and the SE should match the spread of the estimates."""
    rng = random.Random(20261219)
    worth = {"A": 3.0, "B": 1.8, "C": 1.0, "D": 0.5}
    log_mean = sum(math.log(w) for w in worth.values()) / 4
    truth = {k: math.log(w) - log_mean for k, w in worth.items()}
    elo = 400.0 / math.log(10.0)
    reps = 250
    est = {k: [] for k in worth}
    ses = {k: [] for k in worth}
    covered = Counter()
    for _ in range(reps):
        rankings = []
        for _ in range(60):
            left, order = list(worth), []
            while left:
                pick = rng.choices(left, weights=[worth[p] for p in left])[0]
                order.append([pick])
                left.remove(pick)
            rankings.append(order)
        pl = fit_plackett_luce(rankings)
        for k in worth:
            est[k].append(pl[k]["log_worth"])
            ses[k].append(pl[k]["se"])
            covered[k] += abs(pl[k]["log_worth"] - truth[k]) <= 1.96 * pl[k]["se"]
        for a, b in (("A", "B"), ("A", "D"), ("C", "D")):
            diff, se = pl_difference(pl, a, b)
            covered[a + b] += abs(diff - elo * (truth[a] - truth[b])) <= 1.96 * se
    for k in worth:
        mean = sum(est[k]) / reps
        sd = math.sqrt(sum((x - mean) ** 2 for x in est[k]) / (reps - 1))
        assert 0.85 <= (sum(ses[k]) / reps) / sd <= 1.15, f"{k}: mean SE vs spread of estimates"
    for key, hits in covered.items():
        assert 0.92 <= hits / reps <= 0.985, f"{key}: 95% interval covered the truth in {hits / reps:.3f}"
    # The difference's SE is not the two SEs added in quadrature: the shared games make the ratings correlated.
    pl = fit_plackett_luce(rankings)
    _, se_ab = pl_difference(pl, "A", "B")
    assert abs(se_ab - elo * math.hypot(pl["A"]["se"], pl["B"]["se"])) > 1.0


# ---------------------------------------------------------------------------
# 3. mSPRT (Always-Valid), e-BH FDR Control, & Trinomial SPRT
# ---------------------------------------------------------------------------


def test_a_latin_square_seats_every_deck_everywhere():
    dealt = deal(8, 100, 4, latin=True)
    assert [(game.number, game.seed) for game in dealt] == [(1, 100), (2, 100), (3, 100), (4, 100), (5, 101), (6, 101), (7, 101), (8, 101)]
    block0 = [game.order for game in dealt[:4]]
    # Every deck plays every seat 0..3 exactly once
    for seat_pos in range(4):
        assert sorted(row[seat_pos] for row in block0) == [0, 1, 2, 3]
    # Williams linear adjacency balance: every ordered pair (a, b) appears EXACTLY ONCE linearly
    linear_adj = Counter((row[i], row[i + 1]) for row in block0 for i in range(3))
    expected_pairs = {(a, b) for a in range(4) for b in range(4) if a != b}
    assert set(linear_adj.keys()) == expected_pairs
    assert all(count == 1 for count in linear_adj.values())


# ---------------------------------------------------------------------------
# 6. Bulk Infra: Compact JSONL (Truncation, Nested, Summarize), CLI & Watchdog
# ---------------------------------------------------------------------------


def test_compact_jsonl_truncation_nested_and_cli_parsing(tmp_path: Path):
    batch = tmp_path / "compact_batch"
    nested = batch / "2026-12-16_pod1"
    nested.mkdir(parents=True)
    g1 = {
        "kind": "game_result",
        "game_id": "game-001",
        "winner": "Gandalf",
        "is_draw": False,
        "elapsed_ms": 1200,
        "stats": {
            "rounds": 6,
            "finish_order": [["Gandalf"], ["Rakdos"]],
            "seats": [
                {"name": "Gandalf", "mode": "ai", "turns": 6, "spells_cast": 5, "lands_played": 5, "eliminated_round": 0},
                {"name": "Rakdos", "mode": "ai", "turns": 6, "spells_cast": 4, "lands_played": 5, "eliminated_round": 6},
            ],
        },
    }
    g2 = {**g1, "game_id": "game-002", "winner": "Rakdos", "stats": {**g1["stats"], "finish_order": [["Rakdos"], ["Gandalf"]]}}
    # Write shard 0 with a simulated crash-truncated trailing line
    (nested / "results-000.jsonl").write_text(json.dumps(g1) + "\n" + '{"kind": "game_res', encoding="utf-8")
    (nested / "results-001.jsonl").write_text(json.dumps(g2) + "\n", encoding="utf-8")

    # Recursive discovery finds nested shards and skips truncated final line cleanly
    loaded = load_games([batch])
    assert len(loaded) == 2
    summary = aggregate_forge([batch])
    assert summary["games"] == 2
    assert summary["decks"]["Gandalf"]["avg_borda"] == 0.5
    assert "PL-Elo" in render_report(summary)
    assert "A borda" in render_against(summary, summary)

    p = parser()
    pod_args = p.parse_args(["forge", "pod", "a.txt", "b.txt", "--compact-jsonl", "--latin-square", "--watchdog", "180"])
    assert pod_args.compact_jsonl is True and pod_args.latin_square is True and pod_args.watchdog == 180.0


def _write_batch(root: Path, seats: list[dict], games: list[dict], pilot: str = "llm") -> Path:
    """A batch directory as `fcsim forge pod` writes it: batch.json and games/*/result.json."""
    root.mkdir(parents=True)
    (root / "batch.json").write_text(json.dumps({"engine": "forge", "pilot": pilot, "seats": seats}), encoding="utf-8")
    for i, g in enumerate(games):
        (root / "games" / f"game-{i:03d}").mkdir(parents=True)
        (root / "games" / f"game-{i:03d}" / "result.json").write_text(json.dumps(g), encoding="utf-8")
    return root


def _pod_game(seed: int, order: list[str], modes: dict[str, str] | None = None, **extra) -> dict:
    modes = modes or {}
    return {"kind": "game_result", "seed": seed, "winner": order[0], "is_draw": False, "win_condition": "AllOpponentsLost",
            "stats": {"rounds": 8, "finish_order": [[n] for n in order],
                      "seats": [{"name": n, "mode": modes.get(n, "ai"), "turns": 8} for n in sorted(order)]}, **extra}


def test_report_keys_seats_by_list_and_pilot_and_leaves_out_broken_games(tmp_path: Path):
    """A parent directory holding a v17 batch, a v18 batch and an LLM-piloted v18 batch, all with a seat named
    Gandalf: three rows, never one. A watchdog-killed game is in none of the numbers, and is counted."""
    def seats(path: str, mode: str = "ai") -> list[dict]:
        return [{"name": "Gandalf", "path": path, "mode": mode}, {"name": "Rakdos", "path": "decks/rakdos.txt", "mode": "ai"}]

    killed = {"kind": "game_result", "seed": 99, "is_draw": True, "win_condition": "WatchdogTimeout", "watchdog_killed": True,
              "error": "Watchdog timeout after 180.0s", "stats": {"rounds": 0, "finish_order": [["Gandalf", "Rakdos"]],
              "seats": [{"name": "Gandalf", "mode": "ai"}, {"name": "Rakdos", "mode": "ai"}]}}
    _write_batch(tmp_path / "all" / "v17", seats("decks/gandalf/v17.txt"),
                 [_pod_game(s, ["Gandalf", "Rakdos"] if s < 3 else ["Rakdos", "Gandalf"]) for s in range(4)] + [killed])
    _write_batch(tmp_path / "all" / "v18", seats("decks/gandalf/v18.txt"),
                 [_pod_game(s, ["Gandalf", "Rakdos"] if s < 1 else ["Rakdos", "Gandalf"]) for s in range(4)])
    _write_batch(tmp_path / "all" / "v18-llm", seats("decks/gandalf/v18.txt", "llm"),
                 [_pod_game(s, ["Gandalf", "Rakdos"], {"Gandalf": "llm"}) for s in range(2)])
    summary = aggregate_forge([tmp_path / "all"])
    assert (summary["games"], summary["errors"]) == (10, 1)
    gandalf = {n: d for n, d in summary["decks"].items() if n.startswith("Gandalf")}
    assert {n: (d["games"], d["wins"], d["pilot"]) for n, d in gandalf.items()} == {
        "Gandalf (ai, gandalf/v17.txt)": (4, 3, "ai"),
        "Gandalf (ai, gandalf/v18.txt)": (4, 1, "ai"),
        "Gandalf (llm, gandalf/v18.txt)": (2, 2, "llm"),
    }
    assert summary["decks"]["Rakdos"]["games"] == 10
    assert summary["pilots"] == {"ai": 18, "llm": 2}
    text = render_report(summary, deck="gandalf (ai")
    assert "1 errored or watchdog-killed game(s) left out" in text
    assert "Forge's AI (ai) 18, an LLM (llm) 2" in text
    # the two AI-piloted lists come from one fit: their difference's SE uses the covariance
    diff, se = pl_difference(summary["pl"], "Gandalf (ai, gandalf/v17.txt)", "Gandalf (ai, gandalf/v18.txt)")
    assert f"Gandalf (ai, gandalf/v17.txt) - Gandalf (ai, gandalf/v18.txt): {diff:+.0f} ± {se:.0f}" in text
    assert diff > 0 and se > 0
    assert f"{summary['decks']['Rakdos']['pl_elo_se']:3.0f}" in next(line for line in text.splitlines() if line.startswith("  Rakdos"))

    # one path, two lists (the file was edited between batches): the bridge's record of the library tells them apart
    def listed(seed: int, card: str) -> dict:
        g = _pod_game(seed, ["Gandalf", "Rakdos"])
        g["stats"]["seats"][0]["card_initial_pos"] = {card: 3, "Island": 0}
        return g
    _write_batch(tmp_path / "edited" / "a", seats("decks/gandalf/current.txt"), [listed(1, "Opt")])
    _write_batch(tmp_path / "edited" / "b", seats("decks/gandalf/current.txt"), [listed(1, "Ponder")])
    edited = aggregate_forge([tmp_path / "edited"])
    assert len([n for n in edited["decks"] if n.startswith("Gandalf")]) == 2
    # pooled, as for a tuning run's variants: one row for the name and pilot, each card measured where it was run
    pooled = aggregate_forge([tmp_path / "edited"], pool_lists=True)
    assert [n for n in pooled["decks"] if n.startswith("Gandalf")] == ["Gandalf"]
    assert pooled["decks"]["Gandalf"]["games"] == 2 and {"Opt", "Ponder"} <= set(pooled["cards"]["Gandalf"])
    split = aggregate_forge([tmp_path / "all"], pool_lists=True)
    assert {n for n in split["decks"] if n.startswith("Gandalf")} == {"Gandalf (ai)", "Gandalf (llm)"}  # pilots stay apart


def test_against_pairs_games_by_seed_and_seats(tmp_path: Path):
    """Two batches on the same seeds and seats: the paired difference and its SE have a known answer, and the
    unpaired SE on the same games is printed beside it. Different pilots are never matched."""
    order = lambda won: ["Hero", "Opp"] if won else ["Opp", "Hero"]
    a = aggregate_forge([_write_batch(tmp_path / "a", [], [_pod_game(s, order(s < 6)) for s in range(10)])])
    b = aggregate_forge([_write_batch(tmp_path / "b", [], [_pod_game(s, order(s < 4)) for s in range(10)])])
    text = render_against(a, b)
    lines = text.splitlines()
    hero = next(line for line in lines[lines.index(next(x for x in lines if x.startswith("PAIRED"))):] if line.startswith("  Hero"))
    # differences: +1 in seeds 4 and 5, 0 elsewhere: mean 0.2, SE sqrt(0.1778/10) = 13.3 points
    # unpaired: each side has variance 0.2667, so sqrt(0.5333/10) = 23.1 points
    assert "+20.0% 13.3" in hero and "(+20.0% 23.1)" in hero
    assert "PAIRED  10 game(s)" in text

    llm = aggregate_forge([_write_batch(tmp_path / "c", [], [_pod_game(s, order(s < 4), {"Hero": "llm"}) for s in range(10)])])
    text = render_against(a, llm)
    assert "no game shares a seed and the same seats" in text
    assert sum(1 for line in text.splitlines() if line.startswith("  Hero")) == 2


def test_card_table_shows_ses_sorts_by_signal_and_states_the_noise_floor(tmp_path: Path):
    rng = random.Random(7)
    games = _null_card_games(rng, 40)
    for i, g in enumerate(games):
        seat = g["stats"]["seats"][0]
        seat["card_initial_pos"]["Y"] = (seat["card_initial_pos"]["X"] + 50) % 99
        seat["cards_seen"] = seat["cards_seen"] + ["Y"]
        g.update(kind="game_result", seed=i)
    batch = tmp_path / "b"
    batch.mkdir()
    (batch / "results-000.jsonl").write_text("\n".join(json.dumps(g) for g in games) + "\n", encoding="utf-8")
    summary = aggregate_forge([batch])
    lines = render_report(summary, deck="hero").splitlines()
    head = next(i for i, line in enumerate(lines) if line.startswith("CARDS FOR Hero"))
    assert "below the noise floor" in lines[head + 1] and "at 40 games" in lines[head + 1]
    assert "measures survival, not the card" in lines[head + 2]  # whether a card was seen is no measure of it
    header = next(i for i in range(head, len(lines)) if lines[i].startswith("  card "))
    rows = [line for line in lines[header + 1:] if line.startswith("  ")]
    zs = [float(line.split()[-6]) for line in rows]
    assert zs == sorted(zs, reverse=True)
    assert any(line.count("±") == 3 for line in rows)  # stratΔ, posΔ for win and for Borda
    for line in rows:  # every delta shown has its SE beside it
        assert len(re.findall(r"[+-]\d+\.\d%? ±", line)) == line.count("±")


def test_frame_reader_edge_cases_and_watchdog_kills_wedged_worker(monkeypatch):
    """Test byte-level frame reader (multi-frame read, split multi-byte UTF-8, truncated EOF -> ForgeError,
    decision-time exclusion) AND watchdog killing/respawning a wedged process."""
    w = object.__new__(ForgeWorker)
    w._read_buf = bytearray()
    w._selector = None
    w._stderr_lines = []
    w._stderr_thread = None
    w.boot_ms = 0
    w.proc = None

    script = (
        "import json, sys, time\n"
        "sys.stdout.buffer.write(json.dumps({'kind': 'ready', 'boot_ms': 1}).encode() + b'\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "for raw in sys.stdin.buffer:\n"
        "    cmd = json.loads(raw.decode())\n"
        "    op = cmd.get('cmd')\n"
        "    if op == 'two_and_utf8':\n"
        "        msg1 = json.dumps({'kind': 'decision', 'name': 'Lórien Revealed'}, ensure_ascii=False).encode('utf-8') + b'\\n'\n"
        "        msg2 = json.dumps({'kind': 'game_result', 'winner': 'A'}).encode('utf-8') + b'\\n'\n"
        "        # Split inside the 2-byte UTF-8 'ó' character across two writes!\n"
        "        idx = msg1.index(b'\\xc3\\xb3') + 1\n"
        "        sys.stdout.buffer.write(msg1[:idx]); sys.stdout.buffer.flush(); time.sleep(0.05)\n"
        "        sys.stdout.buffer.write(msg1[idx:] + msg2); sys.stdout.buffer.flush()\n"
        "    elif op == 'run_game':\n"
        "        time.sleep(30)\n"
        "    elif op == 'trunc_eof':\n"
        "        sys.stdout.buffer.write(b'{\"kind\": \"partial'); sys.stdout.buffer.flush()\n"
        "        break\n"
        "    elif op == 'quit':\n"
        "        break\n"
    )
    respawn_count = [0]

    def fake_start():
        if w.proc is not None and w.proc.poll() is None:
            return
        respawn_count[0] += 1
        w._read_buf = bytearray()
        w.proc = subprocess.Popen(
            [sys.executable, "-c", script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        ready = w._read_frame(deadline=time.monotonic() + 5.0)
        assert ready == {"kind": "ready", "boot_ms": 1}

    monkeypatch.setattr(w, "start", fake_start)

    try:
        # 1. Split multi-byte UTF-8 + two frames coalesced in one read + decision-time deadline exclusion
        w.start()
        w._send({"cmd": "two_and_utf8"})
        saw_names = []

        def slow_decision(frame):
            saw_names.append(frame["name"])
            time.sleep(0.35)  # Longer than watchdog_seconds=0.25 -> must NOT timeout because decision time is excluded!
            return {"choices": [0]}

        res_utf8 = w._converse("game_result", "utf8-test", slow_decision, watchdog_seconds=0.25)
        assert saw_names == ["Lórien Revealed"]
        assert res_utf8 == {"kind": "game_result", "winner": "A"}

        # 2. Direct _read_frame watchdog raises ForgeTimeoutError promptly
        t0 = time.monotonic()
        with pytest.raises(ForgeTimeoutError):
            w._read_frame(deadline=time.monotonic() + 0.2)
        assert time.monotonic() - t0 < 2.0

        # 3. run_game catches watchdog, kills the wedged child, respawns a fresh one, and returns WatchdogTimeout
        old_pid = w.proc.pid
        t1 = time.monotonic()
        res = w.run_game(
            game_id="wedged-1",
            seed=1,
            seats=[{"name": "A", "mode": "ai"}, {"name": "B", "mode": "ai"}],
            timeout_seconds=60,
            watchdog_seconds=0.25,
        )
        assert time.monotonic() - t1 < 3.0
        assert res["win_condition"] == "WatchdogTimeout" and res["is_draw"] is True and res["watchdog_killed"] is True
        assert respawn_count[0] == 2
        assert w.proc is not None and w.proc.pid != old_pid and w.proc.poll() is None

        # 4. Truncated JSON on EOF converts to ForgeError (not raw JSONDecodeError)
        w._send({"cmd": "trunc_eof"})
        with pytest.raises(ForgeError, match="Truncated JSON"):
            w._read_frame(deadline=time.monotonic() + 5.0)
    finally:
        w.kill()


# ---------------------------------------------------------------------------
# 7. Live MTG Forge Integration Tests (CRN, Multi-Copy ID, RNG Neutrality, Branch-at-Draw)
# ---------------------------------------------------------------------------


def _forge_available() -> bool:
    try:
        forge_dir()
        return True
    except ForgeError:
        return False


@pytest.fixture(scope="module")
def live_worker():
    if not _forge_available():
        pytest.skip("Local MTG Forge fork jar not found")
    with ForgeWorker() as w:
        yield w


def _make_2p_seats(extra_card: str = "Lightning Bolt", mode: str = "ai") -> list[dict]:
    red_main = [
        {"name": extra_card, "qty": 1},
        {"name": "Shock", "qty": 1},
        {"name": "Goblin Guide", "qty": 1},
        {"name": "Monastery Swiftspear", "qty": 1},
        {"name": "Raging Goblin", "qty": 1},
        {"name": "Sol Ring", "qty": 1},
        {"name": "Arcane Signet", "qty": 1},
        {"name": "Lightning Strike", "qty": 1},
        {"name": "Lava Spike", "qty": 1},
        {"name": "Mountain", "qty": 90},
    ]
    green_main = [
        {"name": "Llanowar Elves", "qty": 1},
        {"name": "Elvish Mystic", "qty": 1},
        {"name": "Grizzly Bears", "qty": 1},
        {"name": "Giant Growth", "qty": 1},
        {"name": "Sol Ring", "qty": 1},
        {"name": "Forest", "qty": 94},
    ]
    return [
        {"name": "Krenko", "mode": mode, "commanders": ["Krenko, Mob Boss"], "main": red_main},
        {"name": "Omnath", "mode": mode, "commanders": ["Omnath, Locus of Mana"], "main": green_main},
    ]


def _make_4p_seats(slot0_card: str = "Lightning Bolt", mode: str = "ai") -> list[dict]:
    red_main = [
        {"name": slot0_card, "qty": 1},
        {"name": "Shock", "qty": 1},
        {"name": "Goblin Guide", "qty": 1},
        {"name": "Monastery Swiftspear", "qty": 1},
        {"name": "Sol Ring", "qty": 1},
        {"name": "Lightning Strike", "qty": 1},
        {"name": "Mountain", "qty": 93},
    ]
    green_main = [
        {"name": "Llanowar Elves", "qty": 1},
        {"name": "Grizzly Bears", "qty": 1},
        {"name": "Sol Ring", "qty": 1},
        {"name": "Forest", "qty": 96},
    ]
    white_main = [
        {"name": "Savannah Lions", "qty": 1},
        {"name": "Swords to Plowshares", "qty": 1},
        {"name": "Sol Ring", "qty": 1},
        {"name": "Plains", "qty": 96},
    ]
    blue_main = [
        {"name": "Opt", "qty": 1},
        {"name": "Ponder", "qty": 1},
        {"name": "Sol Ring", "qty": 1},
        {"name": "Island", "qty": 96},
    ]
    return [
        {"name": "Krenko", "mode": mode, "commanders": ["Krenko, Mob Boss"], "main": red_main},
        {"name": "Omnath", "mode": mode, "commanders": ["Omnath, Locus of Mana"], "main": green_main},
        {"name": "Giada", "mode": mode, "commanders": ["Giada, Font of Hope"], "main": white_main},
        {"name": "Talrand", "mode": mode, "commanders": ["Talrand, Sky Summoner"], "main": blue_main},
    ]


def test_live_crn_library_order_survives_swaps_and_land_count_changes(live_worker: ForgeWorker):
    """Two lists that differ by a swap or a land count, on one seed: every card they share keeps its order among the
    shared cards and moves at most one place, wherever the changed line sits in the list, and the other seat's library
    does not change at all. (A shuffle by slot index sent every card after the changed line somewhere else, so paired
    games differed from the opening hand on.)"""
    spells = ["Lightning Bolt", "Shock", "Goblin Guide", "Monastery Swiftspear", "Raging Goblin", "Sol Ring",
              "Arcane Signet", "Lightning Strike", "Lava Spike"]
    lands_first = [{"name": "Mountain", "qty": 90}] + [{"name": c, "qty": 1} for c in spells]
    pairs = [
        (lands_first, [{"name": "Mountain", "qty": 89}] + [{"name": c, "qty": 1} for c in spells] + [{"name": "Fire Diamond", "qty": 1}]),
        (_make_2p_seats("Volcanic Hammer")[0]["main"], _make_2p_seats("Abrade")[0]["main"]),
        (_make_2p_seats("Wastes")[0]["main"], _make_2p_seats("Gigantosaurus")[0]["main"]),
    ]
    for base, changed in pairs:
        shared = [c for c in spells if any(e["name"] == c for e in base)]
        for seed in (5, 6, 7):
            mine, theirs = [], []
            for main in (base, changed):
                seats = _make_2p_seats()
                seats[0]["main"] = main
                res = live_worker.run_game(game_id=f"crn-{seed}", seed=seed, seats=seats, max_rounds=1, include_log=False)
                mine.append(res["stats"]["seats"][0]["card_initial_pos"])
                theirs.append(res["stats"]["seats"][1]["card_initial_pos"])
            moved = {c: (mine[0][c], mine[1][c]) for c in shared}
            assert all(abs(a - b) <= 1 for a, b in moved.values()), (seed, moved)
            assert sorted(shared, key=mine[0].get) == sorted(shared, key=mine[1].get)
            assert theirs[0] == theirs[1]


def test_live_game_tracker_finish_order_and_initial_pos(live_worker: ForgeWorker):
    seats = _make_4p_seats("Lightning Bolt")
    res = live_worker.run_game(game_id="tracker-4p", seed=77, seats=seats, max_rounds=10, include_log=False)
    stats = res["stats"]
    fo = stats["finish_order"]
    flat = [name for grp in fo for name in grp]
    assert sorted(flat) == sorted(s["name"] for s in seats)
    for seat in stats["seats"]:
        assert isinstance(seat["opening_hand"], list) and len(seat["opening_hand"]) >= 1
        fs = seat["card_first_seen_round"]
        for c in seat["opening_hand"]:
            assert fs.get(c) == 0
        assert isinstance(seat.get("card_initial_pos"), dict) and len(seat["card_initial_pos"]) > 0
        assert 1.0 <= seat["finish_rank"] <= 4.0


def test_the_shuffle_position_effect_compares_games_at_the_same_table():
    """A card that does nothing, early in the library more often at an easy table than at a hard one: pooled over both
    tables it looks good; compared within each table it does not."""
    games = []
    for t, (opponents, win_p) in enumerate(((("Easy1", "Easy2", "Easy3"), 0.8), (("Hard1", "Hard2", "Hard3"), 0.1))):
        rng = random.Random(t)
        for i in range(200):
            early = rng.random() < (0.6 if t == 0 else 0.1)
            won = rng.random() < win_p
            seats = [{"name": "Hero", "turns": 8, "cards_seen": ["X"], "card_initial_pos": {"X": 3 if early else 60}}]
            seats += [{"name": o, "turns": 8} for o in opponents]
            games.append({"winner": "Hero" if won else opponents[0], "is_draw": False, "stats": {"seats": seats}})
    effect = stratified_card_attribution(games, "Hero")["X"]
    assert abs(effect["pos_itt_wr_delta"]) < 2.5 * effect["pos_itt_wr_se"]
    assert effect["pos_itt_borda_delta"] is not None and effect["pos_itt_borda_se"] is not None
    pooled_early = [g for g in games if g["stats"]["seats"][0]["card_initial_pos"]["X"] < 20]
    pooled_late = [g for g in games if g["stats"]["seats"][0]["card_initial_pos"]["X"] >= 20]
    pooled = (sum(g["winner"] == "Hero" for g in pooled_early) / len(pooled_early)
              - sum(g["winner"] == "Hero" for g in pooled_late) / len(pooled_late))
    assert pooled > 0.3  # what pooling over the tables would have said
