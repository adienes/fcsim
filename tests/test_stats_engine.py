"""Tests for the Phase 1 Statistical Engine: Plackett-Luce, mSPRT, e-BH, Plackett-Burman, CRN, Branch-at-Draw, and Watchdog."""

from __future__ import annotations

import json
import math
import random
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pytest

from fcsim.cli import parser
from fcsim.forge.counterfact import (
    load_counterfactuals,
    parse_swap_spec,
    render_counterfactual_report,
    summarize_counterfactuals,
)
from fcsim.forge.report import aggregate_forge, load_games, render_against, render_report
from fcsim.forge.runtime import ForgeError, ForgeTimeoutError, ForgeWorker, forge_dir
from fcsim.forge.stats import (
    align_deck_slots,
    analyze_plackett_burman,
    borda_scores,
    ebh_reject,
    extract_finish_order,
    finish_ranks,
    fit_plackett_luce,
    latin_square_schedule,
    msprt_paired,
    plackett_burman_design,
    sprt_trinomial,
    stratified_card_attribution,
)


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
    assert blank["stratified_wr_se"] is not None and blank["stratified_wr_se"] > 0.005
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
    assert all(0.01 < v["se"] < 0.5 for v in pl.values())

    # Separable 100%-win / 0%-win deck converges cleanly via Newton-Raphson with L2 prior
    extreme = fit_plackett_luce([[["Champ"], ["Mid"], ["Zero"]]] * 25)
    assert all(v["converged"] for v in extreme.values())
    assert math.isfinite(extreme["Champ"]["elo"]) and math.isfinite(extreme["Zero"]["elo"])
    assert extreme["Champ"]["elo"] > extreme["Mid"]["elo"] > extreme["Zero"]["elo"]


# ---------------------------------------------------------------------------
# 3. mSPRT (Always-Valid), e-BH FDR Control, & Trinomial SPRT
# ---------------------------------------------------------------------------


def test_msprt_type1_control_consistency_ebh_and_sprt():
    rng = random.Random(12345)

    # 2,000-trial Type-I error check under H0 with non-default variance (uniform {-1, +1}, var=1.0 != prior_var=0.25)
    false_rejections = 0
    n_trials = 2000
    for _ in range(n_trials):
        stream = [rng.choice([-1.0, 1.0]) for _ in range(100)]
        res = msprt_paired(stream, alpha=0.05, tau=0.20, min_n=10)
        # Running CS intersection guarantees reject_h0 iff 0 is outside [ci_low, ci_high]
        if res["decision"] == "reject_h0":
            false_rejections += 1
            assert res["ci_low"] > 0.0 or res["ci_high"] < 0.0
    assert false_rejections / n_trials <= 0.055, f"Type-I error too high: {false_rejections}/{n_trials}"

    # Monotone always-valid p-value
    stream_h1 = [1.0 if rng.random() < 0.68 else -1.0 for _ in range(80)]
    p_vals = [msprt_paired(stream_h1[:k], alpha=0.05, tau=0.20, min_n=10)["always_valid_p"] for k in range(10, 81, 5)]
    for prev, nxt in zip(p_vals, p_vals[1:]):
        assert nxt <= prev + 1e-9

    # Power under strong positive effect
    strong_res = msprt_paired([1.0] * 35 + [0.0] * 10 + [-1.0] * 5, alpha=0.05, tau=0.20, min_n=10)
    assert strong_res["decision"] == "reject_h0"
    assert strong_res["always_valid_p"] < 0.01
    assert strong_res["ci_low"] > 0.0

    # Futility stopping
    fut_res = msprt_paired([0.0] * 250, alpha=0.05, tau=0.15, min_n=10, futility_margin=0.20)
    assert fut_res["decision"] == "futility"

    # e-BH FDR control across 10 swaps: 2 strong signals (e=150, 80) + 8 noise (e <= 2)
    ebh = ebh_reject([150.0, 80.0, 1.5, 0.8, 2.0, 1.0, 0.5, 1.2, 0.9, 1.1], alpha=0.05)
    assert ebh[:2] == [False, False] or ebh[0] is True  # threshold for rank 1 is 10/0.05 = 200; for rank 2 is 100
    assert ebh_reject([250.0, 120.0, 1.0, 1.0, 1.0], alpha=0.05) == [True, True, False, False, False]

    # Fishtest trinomial SPRT
    assert sprt_trinomial(65, 20, 25, score0=0.50, score1=0.58)["decision"] == "accept_h1"
    assert sprt_trinomial(25, 20, 65, score0=0.50, score1=0.58)["decision"] == "accept_h0"
    assert sprt_trinomial(5, 5, 5, score0=0.50, score1=0.58)["decision"] == "continue"


def test_counterfactual_summary_order_invariance_and_matched_control():
    """summarize_counterfactuals must be invariant to record order and use matched control for game_copier."""
    recs = []
    for i in range(20):
        recs.append(
            {
                "kind": "counterfactual_result",
                "game_id": f"cf-{i:04d}",
                "seed": 100 + i,
                "base": {"winner": "Hero" if i % 2 == 0 else "Opp", "is_draw": False, "target_won": i % 2 == 0, "target_borda": 1.0 if i % 2 == 0 else 0.0},
                "branches": [
                    {
                        "id": "swap-0",
                        "out": "A",
                        "in": "B",
                        "touched": True,
                        "touch_round": 2,
                        "touch_reason": "draw",
                        "fork_mode": "game_copier",
                        "target_won": True,
                        "target_borda": 1.0,
                        # Matched control always lost -> variant - control = +1.0 even when base won!
                        "control_target_won": False,
                        "control_target_borda": 0.0,
                        "control_diverged_from_base": (i % 2 == 0),
                    }
                ],
            }
        )
    s1 = summarize_counterfactuals(recs, min_n=5)
    shuffled = list(recs)
    random.Random(99).shuffle(shuffled)
    s2 = summarize_counterfactuals(shuffled, min_n=5)
    assert s1 == s2
    assert s1["swaps"][0]["overall_wr_delta"] == 1.0
    assert s1["fork_fidelity"]["game_copier_controls"] == 20
    assert s1["fork_fidelity"]["divergence_rate"] == 0.5


# ---------------------------------------------------------------------------
# 4. Plackett-Burman Orthogonal Screening (Student-t & Zero-SE Guard)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n_factors,expected_runs", [(7, 8), (11, 12), (15, 16), (19, 20)])
def test_plackett_burman_orthogonality_and_effect_recovery(n_factors: int, expected_runs: int):
    swaps = [(f"Out{i}", f"In{i}") for i in range(n_factors)]
    design = plackett_burman_design(swaps)
    assert design["n_runs"] == expected_runs
    mat = [r["all_levels"] for r in design["runs"]]
    n_cols = len(mat[0])
    for j in range(n_cols):
        assert sum(mat[i][j] for i in range(expected_runs)) == 0
        for k in range(j, n_cols):
            dot = sum(mat[i][j] * mat[i][k] for i in range(expected_runs))
            assert dot == (expected_runs if j == k else 0)

    # Noiseless linear response -> Lenth PSE is 0 -> guarded cleanly as insufficient_df!
    true_effects = [0.0] * n_factors
    true_effects[0] = 0.16
    true_effects[2] = -0.10
    outcomes = [
        0.25 + sum(0.5 * true_effects[j] * r["levels"][j] for j in range(n_factors))
        for r in design["runs"]
    ]
    analysis = analyze_plackett_burman(design, outcomes)
    by_idx = {f["index"]: f for f in analysis["factors"]}
    assert math.isclose(by_idx[0]["effect"], 0.16, abs_tol=1e-6)
    assert math.isclose(by_idx[2]["effect"], -0.10, abs_tol=1e-6)
    assert analysis["insufficient_df"] is True
    assert by_idx[0]["p_value"] is None

    # Replicated noisy outcomes -> Student-t p-value with exact df
    rng = random.Random(7)
    fold = plackett_burman_design(swaps[:5], foldover=True)
    rep_outcomes = [
        [0.25 + 0.08 * r["levels"][0] + rng.gauss(0.0, 0.02) for _ in range(10)]
        for r in fold["runs"]
    ]
    rep_analysis = analyze_plackett_burman(fold, rep_outcomes)
    assert rep_analysis["se_method"] == "replicates"
    assert rep_analysis["df"] == 16 * 9
    assert rep_analysis["insufficient_df"] is False
    assert rep_analysis["factors"][0]["index"] == 0
    assert rep_analysis["factors"][0]["p_value"] < 0.001

    # Duplicate out card is rejected
    with pytest.raises(ValueError, match="distinct 'out' cards"):
        plackett_burman_design([("SameCard", "A"), ("SameCard", "B")])


# ---------------------------------------------------------------------------
# 5. 4-Seat Latin-Square (Multiset Counts) & CRN Slot Alignment
# ---------------------------------------------------------------------------


def test_latin_square_and_align_deck_slots():
    sched = latin_square_schedule(4, [100, 101])
    assert len(sched) == 8
    block0 = [s["seat_order"] for s in sched[:4]]
    # Every deck plays every seat 0..3 exactly once
    for seat_pos in range(4):
        assert sorted(row[seat_pos] for row in block0) == [0, 1, 2, 3]
    # Williams linear adjacency balance: every ordered pair (a, b) appears EXACTLY ONCE linearly
    linear_adj = Counter((row[i], row[i + 1]) for row in block0 for i in range(3))
    expected_pairs = {(a, b) for a in range(4) for b in range(4) if a != b}
    assert set(linear_adj.keys()) == expected_pairs
    assert all(count == 1 for count in linear_adj.values())

    # CRN slot alignment on alphabetically sorted decks differing by 2 cards
    base_main = [{"name": n, "qty": 1} for n in ["Brainstorm", "Island", "Lightning Bolt", "Mountain", "Sol Ring"]]
    var_main = [{"name": n, "qty": 1} for n in ["Abrade", "Brainstorm", "Island", "Mountain", "Opt"]]
    a_base, a_var = align_deck_slots(base_main, var_main)
    assert len(a_base) == len(a_var) == 5
    for i, (b, v) in enumerate(zip(a_base, a_var, strict=True)):
        if b["name"] in ("Brainstorm", "Island", "Mountain"):
            assert v["name"] == b["name"]
    assert {a_var[2]["name"], a_var[4]["name"]} == {"Abrade", "Opt"}

    # Unequal deck sizes raise ValueError instead of silently shifting slots
    with pytest.raises(ValueError, match="equal main-deck sizes"):
        align_deck_slots(base_main, var_main[:-1])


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

    # Counterfactual JSONL loader skips truncated trailing line
    cf_file = tmp_path / "counterfactuals.jsonl"
    cf_rec = {"kind": "counterfactual_result", "game_id": "cf-1", "seed": 1, "base": {"target_won": True, "target_borda": 1.0}, "branches": []}
    cf_file.write_text(json.dumps(cf_rec) + "\n{broken_tail", encoding="utf-8")
    assert len(load_counterfactuals([tmp_path])) == 1

    # CLI flags & counterfact --summarize
    p = parser()
    pod_args = p.parse_args(["forge", "pod", "a.txt", "b.txt", "--compact-jsonl", "--latin-square", "--watchdog", "180"])
    assert pod_args.compact_jsonl is True and pod_args.latin_square is True and pod_args.watchdog == 180.0

    cf_args = p.parse_args([
        "forge", "counterfact", "a.txt", "b.txt",
        "--swap", "Lightning Bolt -> Abrade", "--swap", "Opt -> Ponder",
        "--games", "10", "--latin-square", "--pilot", "ai",
    ])
    assert cf_args.forge_action == "counterfact"
    assert [parse_swap_spec(s) for s in cf_args.swap] == [("Lightning Bolt", "Abrade"), ("Opt", "Ponder")]


def test_fit_search_eval_gbm_loads_compact_jsonl_and_standard_without_duplicates(tmp_path: Path):
    """fit_search_eval_gbm.load() supports both standard games/<id>/ and --compact-jsonl layouts cleanly."""
    import importlib.util

    script_path = Path(__file__).resolve().parents[1] / "scripts" / "fit_search_eval_gbm.py"
    spec = importlib.util.spec_from_file_location("fit_search_eval_gbm", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    features = ["life", "hand", "lands", "creatures", "artifacts", "enchantments", "planeswalkers"]
    pos_table_1 = {
        "features": features,
        "seats": ["Gandalf", "Rakdos"],
        "rows": [
            {"round": 2, "f": [[40, 5, 2, 1, 1, 0, 0], [38, 4, 2, 2, 0, 1, 0]]},
            {"round": 6, "final": True, "f": [[25, 2, 6, 3, 1, 0, 0], None]},
        ],
    }
    pos_table_2 = {
        "features": features,
        "seats": ["Gandalf", "Rakdos"],
        "rows": [
            {"round": 3, "f": [[35, 3, 3, 0, 1, 0, 1], [39, 6, 3, 2, 0, 0, 0]]},
        ],
    }

    # Compact JSONL batch with two shards, a draw, a missing-positions game, and a truncated trailing line
    compact = tmp_path / "compact_batch"
    (compact / "positions").mkdir(parents=True)
    (compact / "positions" / "game-001.json").write_text(json.dumps(pos_table_1), encoding="utf-8")
    (compact / "positions" / "game-002.json").write_text(json.dumps(pos_table_2), encoding="utf-8")
    (compact / "positions" / "game-003.json").write_text(json.dumps(pos_table_2), encoding="utf-8")
    r1 = {"kind": "game_result", "game_id": "game-001", "seed": 101, "winner": "Gandalf"}
    r2 = {"kind": "game_result", "game_id": "game-002", "seed": 102, "winner": "Rakdos"}
    r_draw = {"kind": "game_result", "game_id": "game-003", "seed": 103, "winner": None}
    r_nopos = {"kind": "game_result", "game_id": "game-004", "seed": 104, "winner": "Gandalf"}
    (compact / "results-000.jsonl").write_text(json.dumps(r1) + "\n" + json.dumps(r_draw) + "\n{truncated", encoding="utf-8")
    (compact / "results-001.jsonl").write_text(json.dumps(r2) + "\n" + json.dumps(r_nopos) + "\n", encoding="utf-8")

    # Standard layout batch mirroring game-001 to verify ID & feature parity
    std = tmp_path / "std_batch"
    g1_dir = std / "games" / "game-001"
    g1_dir.mkdir(parents=True)
    (g1_dir / "result.json").write_text(json.dumps(r1), encoding="utf-8")
    (g1_dir / "positions.json").write_text(json.dumps(pos_table_1), encoding="utf-8")

    names_c, games_c, skipped_c = mod.load([compact])
    assert names_c == [*features, "cards"]
    assert skipped_c == {"draw": 1, "no positions": 0}
    assert [g["winner"] for g in games_c] == [0, 1]
    assert len(games_c[0]["rows"]) == 1 and games_c[0]["rows"][0]["round"] == 2
    # cards = hand + lands + creatures + artifacts + enchantments + planeswalkers = 5+2+1+1+0+0 = 9
    assert float(games_c[0]["rows"][0]["x"][0][-1]) == 9.0

    # Standard and compact layouts produce identical game IDs for the same game
    names_s, games_s, _ = mod.load([std])
    assert names_s == names_c
    assert games_s[0]["id"] == games_c[0]["id"] == "games/game-001101"

    # Mixed + duplicate inputs do not double-load
    _, games_both, _ = mod.load([std, compact, compact])
    assert len(games_both) == 3
    assert [g["src"] for g in games_both] == ["std_batch", "compact_batch", "compact_batch"]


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
    except Exception:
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


def test_live_crn_slot_preserving_shuffle_including_land_vs_creature(live_worker: ForgeWorker):
    """Paired games with swapped card untouched at slot 0 play out bit-for-bit identically —
    even across alphabetical extremes (Volcanic Hammer <-> Abrade) AND composition-changing
    swaps (Mountain <-> Gigantosaurus) checking full turns_log and cards_played!"""
    for card_a, card_b in [("Volcanic Hammer", "Abrade"), ("Wastes", "Gigantosaurus")]:
        untouched_checked = 0
        for seed in range(1001, 1015):
            seats_a = _make_2p_seats(card_a)
            seats_b = _make_2p_seats(card_b)
            res_a = live_worker.run_game(game_id=f"crn-a-{seed}", seed=seed, seats=seats_a, max_rounds=8, include_log=False)
            res_b = live_worker.run_game(game_id=f"crn-b-{seed}", seed=seed, seats=seats_b, max_rounds=8, include_log=False)

            seat0_a = res_a["stats"]["seats"][0]
            seat0_b = res_b["stats"]["seats"][0]
            assert "card_initial_pos" in seat0_a and card_a in seat0_a["card_initial_pos"]

            if card_a not in seat0_a["cards_seen"]:
                untouched_checked += 1
                assert card_b not in seat0_b["cards_seen"]
                assert res_a.get("winner") == res_b.get("winner")
                assert res_a["is_draw"] == res_b["is_draw"]
                assert res_a["stats"]["rounds"] == res_b["stats"]["rounds"]
                assert res_a["stats"]["total_turns"] == res_b["stats"]["total_turns"]
                assert res_a["stats"]["finish_order"] == res_b["stats"]["finish_order"]
                for sa, sb in zip(res_a["stats"]["seats"], res_b["stats"]["seats"], strict=True):
                    assert sa["opening_hand"] == sb["opening_hand"]
                    assert sa["cards_seen"] == sb["cards_seen"]
                    assert sa["cards_played"] == sb["cards_played"]
                    assert sa["turns_log"] == sb["turns_log"]
                    assert sa["life"] == sb["life"]
                if untouched_checked >= 3:
                    break
        assert untouched_checked >= 3, f"Expected >=3 untouched paired games for {card_a}<->{card_b}"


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


def test_live_search_score_samples_deduplicated_and_elected_seat(live_worker: ForgeWorker):
    """GBM omits score_samples; Forge evaluator emits on elected lowest-index search seat only (even when seat 0 is AI!)."""
    from fcsim.forge.pod import search_payload

    seats = _make_2p_seats("Lightning Bolt", mode="search")
    res_gbm = live_worker.run_game(
        game_id="search-gbm-dedup",
        seed=5,
        seats=seats,
        max_rounds=2,
        include_log=False,
        search=search_payload({"candidates": 2, "rollouts": 1, "evaluator": "gbm", "decisions": "none"}),
    )
    for st in res_gbm["stats"]["seats"]:
        assert "score_samples" not in st["search"]

    res_forge = live_worker.run_game(
        game_id="search-forge-dedup",
        seed=5,
        seats=seats,
        max_rounds=2,
        include_log=False,
        search=search_payload({"candidates": 2, "rollouts": 1, "evaluator": "forge", "decisions": "none"}),
    )
    assert "score_samples" in res_forge["stats"]["seats"][0]["search"]
    assert "score_samples" not in res_forge["stats"]["seats"][1]["search"]

    # Asymmetric search-seat (seat 0 AI, seat 1 search): seat 1 is elected to sample!
    asym = _make_2p_seats("Lightning Bolt", mode="ai")
    asym[1]["mode"] = "search"
    res_asym = live_worker.run_game(
        game_id="search-forge-asym",
        seed=5,
        seats=asym,
        max_rounds=2,
        include_log=False,
        search=search_payload({"candidates": 2, "rollouts": 1, "evaluator": "forge", "decisions": "none"}),
    )
    assert "score_samples" in res_asym["stats"]["seats"][1]["search"]


def test_live_branch_at_draw_matched_control_rng_neutrality_and_multicopy(live_worker: ForgeWorker):
    """End-to-end verification of Multi-Slot Branch-at-Draw via GameCopier:
    1. RNG neutrality: base game with K captures matches a plain run_game on the same seed identically!
    2. Matched control double-fork: GAME_COPIER branches emit control fields and no-op swaps match control 100%!
    3. Multi-copy card ID watching: swapping 1 Mountain out of 93 Mountains triggers ONLY when that specific
       slot's card ID is touched (NOT ~100% of games)!
    4. Invalid swap fails gracefully without crashing base or sibling swaps.
    """
    seats = _make_4p_seats("Lightning Bolt")
    swaps = [
        {"id": "noop-bolt", "out": "Lightning Bolt", "in": "Lightning Bolt"},
        {"id": "bolt-to-abrade", "out": "Lightning Bolt", "in": "Abrade"},
        {"id": "noop-shock", "out": "Shock", "in": "Shock"},
        {"id": "shock-to-piledriver", "out": "Shock", "in": "Goblin Piledriver"},
        {"id": "noop-guide", "out": "Goblin Guide", "in": "Goblin Guide"},
        {"id": "guide-to-hammer", "out": "Goblin Guide", "in": "Volcanic Hammer"},
        {"id": "noop-strike", "out": "Lightning Strike", "in": "Lightning Strike"},
        {"id": "one-mountain-to-ring", "out": "Mountain", "in": "Fire Diamond"},
        {"id": "bad-swap", "out": "Lightning Bolt", "in": "Totally Fake Nonexistent Card XYZ"},
    ]

    saw_game_copier_noop = False
    saw_game_copier_real = False
    saw_opening_hand = False
    mountain_touches = 0
    records = []

    for seed in range(200, 220):
        res = live_worker.run_counterfactual(
            game_id=f"cf-live-{seed}",
            seed=seed,
            seats=seats,
            swaps=swaps,
            target_seat=0,
            max_rounds=10,
            timeout_seconds=60,
            branch_timeout_seconds=60,
        )
        assert res["kind"] == "counterfactual_result"
        assert "error" not in res["base"]
        records.append(res)

        # Check RNG neutrality against plain run_game on the first seed that actually captures a GAME_COPIER fork
        by_id = {b["id"]: b for b in res["branches"]}
        assert by_id["bad-swap"]["touched"] is False
        assert "not found" in by_id["bad-swap"]["error"].lower()
        if by_id["one-mountain-to-ring"].get("touched"):
            mountain_touches += 1

        had_copy_this_seed = False
        for b in res["branches"]:
            if not b.get("touched"):
                continue
            assert "error" not in b, f"Branch {b['id']} errored on seed {seed}: {b.get('error')}"
            if b["fork_mode"] == "game_copier":
                had_copy_this_seed = True
                assert "control_target_won" in b and "control_diverged_from_base" in b
            if b["id"].startswith("noop-"):
                if b["fork_mode"] == "game_copier":
                    # Matched control invariant: no-op variant MUST equal matched control 100%!
                    assert b.get("winner") == b.get("control_winner")
                    assert b["rounds"] == b["control_rounds"]
                    assert b["finish_order"] == b["control_finish_order"]
                    saw_game_copier_noop = True
                else:
                    assert b.get("winner") == res["base"].get("winner")
                    assert b["rounds"] == res["base"]["rounds"]
                    assert b["finish_order"] == res["base"]["finish_order"]
            else:
                if b["fork_mode"] == "game_copier":
                    saw_game_copier_real = True
            if b["touch_reason"] in ("opening_hand", "mulligan_hand"):
                saw_opening_hand = True

        if had_copy_this_seed and len(records) <= 5:
            plain = live_worker.run_game(game_id=f"plain-{seed}", seed=seed, seats=seats, max_rounds=10, include_log=False)
            assert plain.get("winner") == res["base"].get("winner")
            assert plain["stats"]["rounds"] == res["base"]["rounds"]
            assert plain["stats"]["finish_order"] == res["base"]["finish_order"]

        if saw_game_copier_noop and saw_game_copier_real and saw_opening_hand and len(records) >= 8:
            break

    assert saw_game_copier_noop, "Expected at least one mid-game GameCopier no-op fork"
    assert saw_game_copier_real, "Expected at least one mid-game GameCopier real swap fork"
    assert saw_opening_hand, "Expected at least one opening-hand fork"
    # Multi-copy card ID check: 1 Mountain slot out of 99 cannot touch in every single game!
    assert mountain_touches < len(records), (
        f"Multi-copy Mountain swap touched in {mountain_touches}/{len(records)} games — expected slot-ID watching!"
    )

    summary = summarize_counterfactuals(records, min_n=2)
    assert summary["games"] == len(records)
    assert "fork_fidelity" in summary
    by_sid = {s["id"]: s for s in summary["swaps"]}
    for sid in ("noop-bolt", "noop-shock", "noop-guide", "noop-strike"):
        assert by_sid[sid]["overall_wr_delta"] == 0.0
        assert by_sid[sid]["overall_borda_delta"] == 0.0
    rendered = render_counterfactual_report(summary)
    assert "BRANCH-AT-DRAW COUNTERFACTUAL REPORT" in rendered
    assert "e-BH" in rendered


def test_live_branch_at_draw_with_search_pilot_matched_control(live_worker: ForgeWorker):
    """Verify Branch-at-Draw with pilot='search' gives exact 0.0 delta on a no-op swap via matched control."""
    from fcsim.forge.pod import search_payload

    seats = _make_2p_seats("Lightning Bolt", mode="search")
    swaps = [
        {"id": "noop-bolt", "out": "Lightning Bolt", "in": "Lightning Bolt"},
        {"id": "shock-to-strike", "out": "Shock", "in": "Volcanic Hammer"},
    ]
    res = live_worker.run_counterfactual(
        game_id="cf-search-smoke",
        seed=42,
        seats=seats,
        swaps=swaps,
        target_seat=0,
        max_rounds=3,
        timeout_seconds=60,
        branch_timeout_seconds=60,
        search=search_payload({"candidates": 2, "rollouts": 1, "evaluator": "gbm", "decisions": "none"}),
    )
    assert res["kind"] == "counterfactual_result"
    assert "error" not in res["base"]
    by_id = {b["id"]: b for b in res["branches"]}
    assert "error" not in by_id["noop-bolt"]
    if by_id["noop-bolt"].get("touched"):
        if by_id["noop-bolt"]["fork_mode"] == "game_copier":
            assert by_id["noop-bolt"]["target_won"] == by_id["noop-bolt"]["control_target_won"]
            assert by_id["noop-bolt"]["finish_order"] == by_id["noop-bolt"]["control_finish_order"]
        else:
            assert by_id["noop-bolt"]["target_won"] == res["base"]["target_won"]
