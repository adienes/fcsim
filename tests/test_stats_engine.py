"""Tests for the Phase 1 Statistical Engine: Plackett-Luce, mSPRT, Plackett-Burman, CRN, Branch-at-Draw, and Watchdog."""

from __future__ import annotations

import json
import math
import random
import subprocess
import sys
import time
from pathlib import Path

import pytest

from fcsim.cli import parser
from fcsim.forge.counterfact import (
    parse_swap_spec,
    render_counterfactual_report,
    summarize_counterfactuals,
)
from fcsim.forge.report import aggregate_forge, load_games, render_against, render_report
from fcsim.forge.runtime import ForgeTimeoutError, ForgeWorker, forge_dir
from fcsim.forge.stats import (
    align_deck_slots,
    analyze_plackett_burman,
    borda_scores,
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
# 1. Unconfounded Draw-Turn Stratified Card Attribution
# ---------------------------------------------------------------------------


def test_stratified_attribution_eliminates_game_length_bias():
    """On synthetic confounded data where a blank card gets > +5% naive win%|seen,
    draw-turn stratified attribution gives ~0% bias while recovering a real +12% card."""
    rng = random.Random(20261217)
    games: list[dict] = []

    # Game-length distribution for a control/midrange deck: longer games -> much higher win rate
    # Include card-draw velocity (2 draws/round in long games) matching real Commander control decks
    length_win_probs = [(2, 0.02), (5, 0.08), (10, 0.30), (16, 0.78)]

    for idx in range(12000):
        rounds, p_win = rng.choice(length_win_probs)
        # 99-card singleton deck: position 0..6 = opening hand (round 0), position 7+t-1 = drawn on round t (1..rounds)
        blank_pos = rng.randrange(99)
        strong_pos = rng.randrange(99)
        while strong_pos == blank_pos:
            strong_pos = rng.randrange(99)

        def draw_round_of(pos: int) -> int | None:
            if pos < 7:
                return 0
            r = pos - 6  # pos 7 -> round 1, pos 8 -> round 2, ...
            return r if r <= rounds else None

        blank_r = draw_round_of(blank_pos)
        strong_r = draw_round_of(strong_pos)

        # Blank card has EXACTLY 0.0 causal effect; Strong card gives +0.12 causal winrate boost when drawn!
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
        elim_round = 0 if won else rounds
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
                            "eliminated_round": elim_round,
                            "alive": won,
                            "opening_hand": opening,
                            "cards_seen": seen,
                            "cards_played": ["Strong Card"] if strong_r is not None else [],
                            "card_first_seen_round": first_seen,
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

    attr = stratified_card_attribution(games, "Hero")
    blank = attr["Blank Card"]
    strong = attr["Strong Card"]

    # Naive win% | seen suffers huge game-length confounding (> +6% fake boost for a literal blank card!)
    assert blank["naive_wr_delta"] > 0.06, f"Expected confounded naive delta > +6%, got {blank['naive_wr_delta']}"
    # Draw-turn stratified attribution removes the game-length bias (~0%!)
    assert abs(blank["stratified_wr_delta"]) < 0.02, f"Expected unbiased ~0%, got {blank['stratified_wr_delta']}"
    # Opening-hand delta is also unconfounded (~0%)
    assert blank["opening_hand_delta"] is not None and abs(blank["opening_hand_delta"]) < 0.04
    # Dead card turns tracks unplayed cards sitting in hand
    assert blank["avg_dead_turns"] > 1.0

    # Real +12% card is cleanly detected by stratified attribution
    assert strong["stratified_wr_delta"] > 0.08, f"Expected real +12% card > +8%, got {strong['stratified_wr_delta']}"
    assert strong["stratified_borda_delta"] > 0.04


# ---------------------------------------------------------------------------
# 2. Finish Order, Borda & Plackett-Luce
# ---------------------------------------------------------------------------


def test_finish_order_borda_and_plackett_luce_with_ties():
    # Simultaneous elimination tie: Winner 1st, P2 2nd, P3 & P4 tied 3rd/4th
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

    # Synthetic Plackett-Luce dataset with true worths A > B > C > D
    rng = random.Random(42)
    true_worths = {"A": 3.0, "B": 1.8, "C": 1.0, "D": 0.5}
    rankings = []
    for _ in range(300):
        rem = list(true_worths.keys())
        order = []
        while rem:
            weights = [true_worths[p] for p in rem]
            pick = rng.choices(rem, weights=weights, k=1)[0]
            order.append([pick])
            rem.remove(pick)
        rankings.append(order)

    pl = fit_plackett_luce(rankings)
    assert pl["A"]["log_worth"] > pl["B"]["log_worth"] > pl["C"]["log_worth"] > pl["D"]["log_worth"]
    assert pl["A"]["elo"] > pl["B"]["elo"] > pl["C"]["elo"] > pl["D"]["elo"]
    assert math.isclose(sum(v["log_worth"] for v in pl.values()), 0.0, abs_tol=1e-2)
    assert pl["A"]["implied_win_prob_4p"] > 0.40
    assert pl["D"]["implied_win_prob_4p"] < 0.15

    # Extreme 100%-win / 0%-win deck stays finite and well-conditioned due to prior
    extreme = fit_plackett_luce([[["Champ"], ["Mid"], ["Zero"]]] * 20)
    assert math.isfinite(extreme["Champ"]["elo"]) and math.isfinite(extreme["Zero"]["elo"])
    assert extreme["Champ"]["elo"] > extreme["Mid"]["elo"] > extreme["Zero"]["elo"]


# ---------------------------------------------------------------------------
# 3. mSPRT (Always-Valid) & Fishtest Trinomial SPRT
# ---------------------------------------------------------------------------


def test_msprt_type1_control_monotonicity_and_power():
    rng = random.Random(12345)

    # Type-I error check under H0: continuous peeking at every step n=10..120 across 200 trials
    false_rejections = 0
    n_trials = 200
    for _ in range(n_trials):
        stream = [rng.choice([-1.0, 0.0, 0.0, 1.0]) for _ in range(120)]
        res = msprt_paired(stream, alpha=0.05, tau=0.20, min_n=10)
        if res["decision"] == "reject_h0":
            false_rejections += 1
    assert false_rejections / n_trials <= 0.08, f"Type-I error too high: {false_rejections}/{n_trials}"

    # Always-valid p-value is monotonically non-increasing in prefix length
    stream_h1 = [1.0 if rng.random() < 0.65 else -1.0 for _ in range(80)]
    p_vals = [msprt_paired(stream_h1[:k], alpha=0.05, tau=0.20, min_n=10)["always_valid_p"] for k in range(10, 81, 5)]
    for prev, nxt in zip(p_vals, p_vals[1:]):
        assert nxt <= prev + 1e-9

    # Power under strong positive effect
    strong_res = msprt_paired([1.0] * 35 + [0.0] * 10 + [-1.0] * 5, alpha=0.05, tau=0.20, min_n=10)
    assert strong_res["decision"] == "reject_h0"
    assert strong_res["always_valid_p"] < 0.01
    assert strong_res["ci_low"] > 0.0

    # Futility stopping when upper bound drops below minimum worthwhile margin
    fut_res = msprt_paired([0.0] * 250, alpha=0.05, tau=0.15, min_n=10, futility_margin=0.20)
    assert fut_res["decision"] == "futility"

    # Fishtest trinomial SPRT
    assert sprt_trinomial(65, 20, 25, score0=0.50, score1=0.58)["decision"] == "accept_h1"
    assert sprt_trinomial(25, 20, 65, score0=0.50, score1=0.58)["decision"] == "accept_h0"
    assert sprt_trinomial(5, 5, 5, score0=0.50, score1=0.58)["decision"] == "continue"


# ---------------------------------------------------------------------------
# 4. Plackett-Burman Orthogonal Screening
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n_factors,expected_runs", [(7, 8), (11, 12), (15, 16), (19, 20)])
def test_plackett_burman_orthogonality_and_effect_recovery(n_factors: int, expected_runs: int):
    swaps = [(f"Out{i}", f"In{i}") for i in range(n_factors)]
    design = plackett_burman_design(swaps)
    assert design["n_runs"] == expected_runs
    mat = [r["all_levels"] for r in design["runs"]]
    n_cols = len(mat[0])
    # Every column has sum 0 and distinct columns are strictly orthogonal (dot == 0, self-dot == N)
    for j in range(n_cols):
        assert sum(mat[i][j] for i in range(expected_runs)) == 0
        for k in range(j, n_cols):
            dot = sum(mat[i][j] * mat[i][k] for i in range(expected_runs))
            assert dot == (expected_runs if j == k else 0)

    # Synthetic linear response: factor 0 = +0.16, factor 2 = -0.10, all others 0.0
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
    assert math.isclose(by_idx[1]["effect"], 0.0, abs_tol=1e-6)
    assert analysis["factors"][0]["index"] == 0
    assert analysis["factors"][-1]["index"] == 2

    # Foldover doubles runs and stays orthogonal
    fold = plackett_burman_design(swaps[:5], foldover=True)
    assert fold["n_runs"] == 16
    # Replicated outcomes path
    rng = random.Random(7)
    rep_outcomes = [
        [0.25 + 0.08 * r["levels"][0] + rng.gauss(0.0, 0.02) for _ in range(10)]
        for r in fold["runs"]
    ]
    rep_analysis = analyze_plackett_burman(fold, rep_outcomes)
    assert rep_analysis["se_method"] == "replicates"
    assert rep_analysis["factors"][0]["index"] == 0
    assert rep_analysis["factors"][0]["p_value"] < 0.001


# ---------------------------------------------------------------------------
# 5. 4-Seat Latin-Square & CRN Slot Alignment
# ---------------------------------------------------------------------------


def test_latin_square_and_align_deck_slots():
    sched = latin_square_schedule(4, [100, 101])
    assert len(sched) == 8
    block0 = [s["seat_order"] for s in sched[:4]]
    # Every deck plays every seat 0..3 exactly once
    for seat_pos in range(4):
        assert sorted(row[seat_pos] for row in block0) == [0, 1, 2, 3]
    # Williams balance: every deck follows every other deck in turn order exactly once
    follows = {(row[i], row[(i + 1) % 4]) for row in block0 for i in range(4)}
    expected_pairs = {(a, b) for a in range(4) for b in range(4) if a != b}
    assert follows == expected_pairs

    # CRN slot alignment on alphabetically sorted decks differing by 2 cards
    base_main = [{"name": n, "qty": 1} for n in ["Brainstorm", "Island", "Lightning Bolt", "Mountain", "Sol Ring"]]
    var_main = [{"name": n, "qty": 1} for n in ["Abrade", "Brainstorm", "Island", "Mountain", "Opt"]]
    a_base, a_var = align_deck_slots(base_main, var_main)
    assert len(a_base) == len(a_var) == 5
    # Shared cards sit in identical slot indices
    for i, (b, v) in enumerate(zip(a_base, a_var, strict=True)):
        if b["name"] in ("Brainstorm", "Island", "Mountain"):
            assert v["name"] == b["name"], f"Shared card shifted at slot {i}: {b} vs {v}"
    # Swapped cards occupy the exact slots of removed cards
    assert {a_var[2]["name"], a_var[4]["name"]} == {"Abrade", "Opt"}


# ---------------------------------------------------------------------------
# 6. Bulk Infra: Compact JSONL Loading, CLI Options, and Selectors Watchdog
# ---------------------------------------------------------------------------


def test_compact_jsonl_loading_and_cli_parsing(tmp_path: Path):
    batch = tmp_path / "compact_batch"
    batch.mkdir()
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
    (batch / "results-000.jsonl").write_text(json.dumps(g1) + "\n", encoding="utf-8")
    (batch / "results-001.jsonl").write_text(json.dumps(g2) + "\n", encoding="utf-8")

    loaded = load_games([batch])
    assert len(loaded) == 2
    summary = aggregate_forge([batch])
    assert summary["games"] == 2
    assert summary["decks"]["Gandalf"]["avg_borda"] == 0.5
    assert "PL-Elo" in render_report(summary)
    assert "A borda" in render_against(summary, summary)

    # Verify CLI flags
    p = parser()
    pod_args = p.parse_args(["forge", "pod", "a.txt", "b.txt", "--compact-jsonl", "--latin-square", "--watchdog", "180"])
    assert pod_args.compact_jsonl is True
    assert pod_args.latin_square is True
    assert pod_args.watchdog == 180.0

    cf_args = p.parse_args([
        "forge", "counterfact", "a.txt", "b.txt",
        "--swap", "Lightning Bolt -> Abrade",
        "--swap", "Opt -> Ponder",
        "--games", "10", "--latin-square", "--pilot", "ai",
    ])
    assert cf_args.forge_action == "counterfact"
    assert [parse_swap_spec(s) for s in cf_args.swap] == [("Lightning Bolt", "Abrade"), ("Opt", "Ponder")]


def test_watchdog_kills_and_respawns_wedged_worker(monkeypatch):
    """Verify ForgeWorker's selectors-based watchdog interrupts a wedged process cleanly without hanging."""
    # Construct a ForgeWorker bypassing JVM startup and attach a mock Python child that hangs forever on run_game
    w = object.__new__(ForgeWorker)
    w._read_buf = bytearray()
    w._stderr_lines = []
    w._stderr_thread = None
    w.boot_ms = 0
    w.proc = None

    script = (
        "import json, sys, time\n"
        "print(json.dumps({'kind': 'ready', 'boot_ms': 1}), flush=True)\n"
        "for line in sys.stdin:\n"
        "    cmd = json.loads(line)\n"
        "    if cmd.get('cmd') == 'run_game':\n"
        "        time.sleep(30)\n"
        "    elif cmd.get('cmd') == 'quit':\n"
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
        # 1. Direct _read_frame watchdog raises ForgeTimeoutError promptly
        w.start()
        t0 = time.monotonic()
        with pytest.raises(ForgeTimeoutError):
            w._read_frame(deadline=time.monotonic() + 0.25)
        assert time.monotonic() - t0 < 2.0

        # 2. run_game catches watchdog, kills the wedged child, respawns a fresh one, and returns WatchdogTimeout
        old_pid = w.proc.pid
        t1 = time.monotonic()
        res = w.run_game(
            game_id="wedged-1",
            seed=1,
            seats=[{"name": "A", "mode": "ai"}, {"name": "B", "mode": "ai"}],
            timeout_seconds=60,
            watchdog_seconds=0.3,
        )
        elapsed = time.monotonic() - t1
        assert elapsed < 3.0
        assert res["win_condition"] == "WatchdogTimeout"
        assert res["is_draw"] is True
        assert res["watchdog_killed"] is True
        assert respawn_count[0] == 2
        assert w.proc is not None and w.proc.pid != old_pid and w.proc.poll() is None
    finally:
        w.kill()


# ---------------------------------------------------------------------------
# 7. Live MTG Forge Integration Tests (CRN, GameTracker, Branch-at-Draw)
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


def _simple_red_deck(extra_card: str = "Lightning Bolt") -> list[dict]:
    """99-card mono-red Commander main deck with deterministic slot ordering (slot 0 = extra_card)."""
    return [
        {"name": extra_card, "qty": 1},
        {"name": "Shock", "qty": 1},
        {"name": "Goblin Guide", "qty": 1},
        {"name": "Monastery Swiftspear", "qty": 1},
        {"name": "Raging Goblin", "qty": 1},
        {"name": "Grizzly Bears", "qty": 0},  # ignored (0 qty)
        {"name": "Sol Ring", "qty": 1},
        {"name": "Arcane Signet", "qty": 1},
        {"name": "Fire Diamond", "qty": 1},
        {"name": "Mind Stone", "qty": 1},
        {"name": "Mountain", "qty": 90},
    ]


def _make_2p_seats(extra_card: str = "Lightning Bolt", mode: str = "ai") -> list[dict]:
    # Clean 99-card legal-structure mono-red vs mono-green decks (fast decisive games!)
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


def test_live_crn_slot_preserving_shuffle_identical_when_swapped_card_untouched(live_worker: ForgeWorker):
    """When swapping 1 card at slot 0 (even with completely different alphabetical rank, e.g.
    'Zulaport Cutthroat'-like / 'Abrade' vs 'Volcanic Hammer'), paired games where the swapped
    card is NEVER drawn play out 100% identically!"""
    untouched_checked = 0
    for seed in range(1001, 1015):
        seats_a = _make_2p_seats("Volcanic Hammer")
        seats_b = _make_2p_seats("Abrade")  # Alphabetically at the very front vs very end!
        res_a = live_worker.run_game(game_id=f"crn-a-{seed}", seed=seed, seats=seats_a, max_rounds=8, include_log=False)
        res_b = live_worker.run_game(game_id=f"crn-b-{seed}", seed=seed, seats=seats_b, max_rounds=8, include_log=False)

        seat0_a = res_a["stats"]["seats"][0]
        seat0_b = res_b["stats"]["seats"][0]
        # Verify opening hand & draw-turn fields exist
        assert len(seat0_a["opening_hand"]) > 0
        assert isinstance(seat0_a["card_first_seen_round"], dict)
        assert "finish_order" in res_a["stats"]

        if "Volcanic Hammer" not in seat0_a["cards_seen"]:
            untouched_checked += 1
            assert "Abrade" not in seat0_b["cards_seen"]
            assert res_a.get("winner") == res_b.get("winner")
            assert res_a["is_draw"] == res_b["is_draw"]
            assert res_a["stats"]["rounds"] == res_b["stats"]["rounds"]
            assert res_a["stats"]["total_turns"] == res_b["stats"]["total_turns"]
            assert res_a["stats"]["finish_order"] == res_b["stats"]["finish_order"]
            for sa, sb in zip(res_a["stats"]["seats"], res_b["stats"]["seats"], strict=True):
                assert sa["opening_hand"] == sb["opening_hand"]
                assert sa["cards_seen"] == sb["cards_seen"]
                assert sa["cards_played"] == sb["cards_played"]
                assert sa["life"] == sb["life"]
                assert sa["spells_cast"] == sb["spells_cast"]
            if untouched_checked >= 5:
                break

    assert untouched_checked >= 5, f"Expected >=5 untouched paired games, saw {untouched_checked}"


def test_live_game_tracker_finish_order_and_card_first_seen(live_worker: ForgeWorker):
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
        assert 1.0 <= seat["finish_rank"] <= 4.0


def test_live_search_score_samples_deduplicated(live_worker: ForgeWorker):
    """SearchPilot with default GBM evaluator emits NO score_samples; Forge evaluator emits only on seat 0."""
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
    # Seat 1 must NEVER duplicate score_samples
    assert "score_samples" not in res_forge["stats"]["seats"][1]["search"]


def test_live_branch_at_draw_noop_and_real_swaps(live_worker: ForgeWorker):
    """End-to-end verification of Multi-Slot Branch-at-Draw via GameCopier:
    1. No-op swap (A -> A) forked mid-game via GameCopier reproduces the base outcome identically!
    2. Real swaps fork via GameCopier on mid-game draw and via from_start on opening-hand touch!
    3. Invalid swap card logs a clean error without crashing the base game or sibling swaps!
    """
    # Use a deck with several distinct cards so we reliably hit BOTH mid-game GameCopier draws and opening-hand touches
    seats = _make_4p_seats("Lightning Bolt")
    swaps = [
        {"id": "noop-bolt", "out": "Lightning Bolt", "in": "Lightning Bolt"},
        {"id": "bolt-to-abrade", "out": "Lightning Bolt", "in": "Abrade"},
        {"id": "noop-shock", "out": "Shock", "in": "Shock"},
        {"id": "shock-to-sol", "out": "Shock", "in": "Goblin Piledriver"},
        {"id": "noop-guide", "out": "Goblin Guide", "in": "Goblin Guide"},
        {"id": "guide-to-hammer", "out": "Goblin Guide", "in": "Volcanic Hammer"},
        {"id": "noop-strike", "out": "Lightning Strike", "in": "Lightning Strike"},
        {"id": "bad-swap", "out": "Lightning Bolt", "in": "Totally Fake Nonexistent Card XYZ"},
    ]

    saw_game_copier_noop = False
    saw_game_copier_real = False
    saw_opening_hand = False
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

        by_id = {b["id"]: b for b in res["branches"]}
        # Invalid swap must fail gracefully without touching base or siblings
        assert by_id["bad-swap"]["touched"] is False
        assert "not found" in by_id["bad-swap"]["error"].lower()

        for b in res["branches"]:
            if not b.get("touched"):
                continue
            assert "error" not in b, f"Branch {b['id']} errored on seed {seed}: {b.get('error')}"
            if b["id"].startswith("noop-"):
                # No-op swap MUST match base outcome identically!
                assert b.get("winner") == res["base"].get("winner"), f"No-op diverged on {b['id']} seed {seed}: {b} vs {res['base']}"
                assert b["rounds"] == res["base"]["rounds"]
                assert b["finish_order"] == res["base"]["finish_order"]
                if b["fork_mode"] == "game_copier":
                    saw_game_copier_noop = True
            else:
                if b["fork_mode"] == "game_copier":
                    saw_game_copier_real = True
            if b["touch_reason"] in ("opening_hand", "mulligan_hand"):
                saw_opening_hand = True

        if saw_game_copier_noop and saw_game_copier_real and saw_opening_hand:
            break

    assert saw_game_copier_noop, "Expected at least one mid-game GameCopier no-op fork"
    assert saw_game_copier_real, "Expected at least one mid-game GameCopier real swap fork"
    assert saw_opening_hand, "Expected at least one opening-hand fork"

    summary = summarize_counterfactuals(records, min_n=2)
    assert summary["games"] == len(records)
    by_sid = {s["id"]: s for s in summary["swaps"]}
    # No-op swaps must have exact 0.0 delta across all games
    for sid in ("noop-bolt", "noop-shock", "noop-guide", "noop-strike"):
        assert by_sid[sid]["overall_wr_delta"] == 0.0
        assert by_sid[sid]["overall_borda_delta"] == 0.0
    rendered = render_counterfactual_report(summary)
    assert "BRANCH-AT-DRAW COUNTERFACTUAL REPORT" in rendered
    assert "Lightning Bolt -> Abrade" in rendered


def test_live_branch_at_draw_with_search_pilot(live_worker: ForgeWorker):
    """Verify Branch-at-Draw runs cleanly when seats use pilot='search'."""
    from fcsim.forge.pod import search_payload

    seats = _make_2p_seats("Lightning Bolt", mode="search")
    swaps = [
        {"id": "bolt-to-abrade", "out": "Lightning Bolt", "in": "Abrade"},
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
    assert len(res["branches"]) == 2
    for b in res["branches"]:
        assert "error" not in b

