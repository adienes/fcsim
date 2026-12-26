"""Unit and integration tests for the evolutionary Commander deck-optimization engine."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

from fcsim.cards import read_decklist
from fcsim.forge.analysis.records import game_records
from fcsim.forge.tuning.breeding import compute_cut_weights, crossover_decks, mutate_deck
from fcsim.forge.tuning.config import EvolutionConfig
from fcsim.forge.tuning.evolve import compute_fitness, paired_difference, render_evolution_report, run_evolution, select_pod_opponents
from fcsim.forge.tuning.rules import copy_limit, format_decklist_mtgo, grants_protection, load_pool_file, reactive_cards, validate_candidate


def _make_synthetic_deck(
    *,
    n_lands: int = 36,
    n_nonlands: int = 63,
    extra_cards: list[str] | None = None,
    commander: str = "Talrand, Sky Summoner",
) -> tuple[list[str], list[str]]:
    """Build a valid 100-card synthetic Commander deck (1 commander + 99 main)."""
    lands = ["Island"] * n_lands
    extras = list(extra_cards or [])
    filler_count = n_nonlands - len(extras)
    assert filler_count >= 0
    fillers = [f"Filler Spell {i:02d}" for i in range(filler_count)]
    return [commander], lands + extras + fillers


def _write_deck_file(path: Path, commanders: list[str], main_cards: list[str]) -> Path:
    path.write_text(format_decklist_mtgo(commanders, main_cards), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 1. validate_candidate
# ---------------------------------------------------------------------------


def test_validate_candidate_valid_100_card_bracket3():
    cmd, main = _make_synthetic_deck(
        n_lands=36,
        n_nonlands=63,
        extra_cards=["Rhystic Study", "Cyclonic Rift", "Fierce Guardianship"],
    )
    ok, issues = validate_candidate(
        cmd,
        main,
        target_bracket=3,
        locked_cards={"Rhystic Study"},
        land_bounds=(34, 40),
    )
    assert ok, issues
    assert issues == []


def test_validate_candidate_rejects_wrong_size():
    cmd, main = _make_synthetic_deck(n_lands=36, n_nonlands=62)  # 99 total
    ok, issues = validate_candidate(cmd, main, target_bracket=3)
    assert not ok
    assert any("99" in msg and "100" in msg for msg in issues)

    cmd2, main2 = _make_synthetic_deck(n_lands=36, n_nonlands=64)  # 101 total
    ok2, issues2 = validate_candidate(cmd2, main2, target_bracket=3)
    assert not ok2
    assert any("101" in msg for msg in issues2)


def test_validate_candidate_enforces_singleton_but_allows_basics():
    cmd, main = _make_synthetic_deck(n_lands=36, n_nonlands=63)
    # Basic lands (36 Islands) are allowed
    ok, issues = validate_candidate(cmd, main, target_bracket=3)
    assert ok, issues

    # Duplicate non-basic fails
    dup_main = list(main)
    dup_main[-1] = dup_main[-2]
    ok_dup, issues_dup = validate_candidate(cmd, dup_main, target_bracket=3)
    assert not ok_dup
    assert any("Singleton" in msg for msg in issues_dup)

    # Duplicate with commander fails
    cmd_dup_main = list(main)
    cmd_dup_main[-1] = cmd[0]
    ok_cdup, issues_cdup = validate_candidate(cmd, cmd_dup_main, target_bracket=3)
    assert not ok_cdup
    assert any("Singleton" in msg for msg in issues_cdup)


def test_validate_candidate_enforces_locked_cards_and_land_bounds():
    cmd, main = _make_synthetic_deck(n_lands=33, n_nonlands=66)
    ok, issues = validate_candidate(
        cmd,
        main,
        target_bracket=3,
        locked_cards={"Key Engine"},
        land_bounds=(34, 40),
    )
    assert not ok
    assert any("Locked card missing" in msg for msg in issues)
    assert any("Land count 33" in msg for msg in issues)


def test_validate_candidate_enforces_dec_2026_bracket_rules():
    # Bracket 3 allows <=3 GCs and 0 Permanent Fast Mana
    cmd, main_pfm = _make_synthetic_deck(extra_cards=["Ancient Tomb"])
    ok_b3, issues_b3 = validate_candidate(cmd, main_pfm, target_bracket=3)
    assert not ok_b3
    assert any("Permanent Fast Mana" in msg for msg in issues_b3)

    # Same 1 PFM fits Bracket 4 (<=6 GCs, <=3 PFM)
    ok_b4, issues_b4 = validate_candidate(cmd, main_pfm, target_bracket=4)
    assert ok_b4, issues_b4

    # 4 non-PFM Game Changers fails Bracket 3, passes Bracket 4
    cmd, main_4gc = _make_synthetic_deck(
        extra_cards=["Rhystic Study", "Cyclonic Rift", "Fierce Guardianship", "Force of Will"]
    )
    ok_4gc_b3, issues_4gc_b3 = validate_candidate(cmd, main_4gc, target_bracket=3)
    assert not ok_4gc_b3
    assert any("Game Changer" in msg for msg in issues_4gc_b3)

    ok_4gc_b4, issues_4gc_b4 = validate_candidate(cmd, main_4gc, target_bracket=4)
    assert ok_4gc_b4, issues_4gc_b4

    # Bracket 2 allows 0 Game Changers
    cmd, main_1gc = _make_synthetic_deck(extra_cards=["Rhystic Study"])
    ok_b2, issues_b2 = validate_candidate(cmd, main_1gc, target_bracket=2)
    assert not ok_b2
    assert any("Game Changer" in msg for msg in issues_b2)


def test_copy_limit_reads_any_number_and_up_to_a_number():
    assert copy_limit("A deck can have any number of cards named Relentless Rats.") is None
    # Nazgûl's own text, from `fcsim cards show "Nazgûl"`
    assert copy_limit("Deathtouch\nWhen this creature enters, the Ring tempts you.\nWhenever the Ring tempts you, put a "
                      "+1/+1 counter on each Wraith you control.\nA deck can have up to nine cards named Nazgûl.") == 9
    assert copy_limit("A deck can have up to seven cards named Seven Dwarves.") == 7
    assert copy_limit("Draw a card.") == 1


def test_validate_candidate_holds_copies_to_the_card_text(database):
    cmd = ["Talrand, Sky Summoner"]
    fillers = [f"Filler Spell {i:02d}" for i in range(63)]
    lands = ["Island"] * 36

    def copies_issues(main: list[str]) -> list[str]:
        _, issues = validate_candidate(cmd, main, target_bracket=None, card_db=database)
        return [issue for issue in issues if "Singleton" in issue]  # the off-colour cards are another matter

    assert copies_issues(lands + ["Relentless Rats"] * 12 + fillers[:51]) == []
    assert copies_issues(lands + ["Seven Dwarves"] * 7 + fillers[:56]) == []
    assert copies_issues(lands + ["Seven Dwarves"] * 8 + fillers[:55]) == ["Singleton violation: 8 copies of Seven Dwarves (its text allows 7)."]
    assert copies_issues(lands + ["Counterspell"] * 2 + fillers[:61]) == ["Singleton violation: 2 copies of Counterspell."]


def test_mutation_and_crossover_hold_a_short_deck_to_100_cards():
    """The deck's own size used to be the expected size, so a 99-card list passed every check."""
    cmd, short_main = _make_synthetic_deck(n_lands=36, n_nonlands=62)
    mutant, swaps = mutate_deck(short_main, ["Ponder", "Preordain"], rng=random.Random(3), n_swaps=1,
                                target_bracket=None, commanders=cmd)
    assert swaps == [] and mutant == short_main  # no swap can fix the size, so none is taken as valid
    child, meta = crossover_decks(short_main, short_main, short_main, rng=random.Random(3), target_bracket=None,
                                  commanders=cmd)
    assert meta["valid"] is False


def test_run_evolution_refuses_an_invalid_base_before_playing(tmp_path: Path):
    cmd, base_main, _, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    short = _write_deck_file(tmp_path / "short.txt", cmd, base_main[:-1])
    calls: list[dict] = []
    config = EvolutionConfig(base_deck=short, pool_cards=pool, opponents=opponents, out_dir=tmp_path / "out",
                             generations=1, population_size=3, stage_games=(2,), locked_cards=locked, pilot="random")
    with pytest.raises(ValueError, match=r"fails validation(.|\n)*99 cards"):
        run_evolution(config, evaluator=_make_deterministic_evaluator(card_scores, calls), role_map=role_map,
                      echo=lambda _: None)
    assert calls == [] and not (tmp_path / "out" / "evolve_state.json").exists()

    # Asked for, an invalid base is evolved; mutations can only repair, and a size cannot be repaired by swaps
    allowed = EvolutionConfig(base_deck=short, pool_cards=pool, opponents=opponents, out_dir=tmp_path / "out",
                              generations=1, population_size=3, stage_games=(2,), locked_cards=locked, pilot="random",
                              allow_invalid_base=True)
    state = run_evolution(allowed, evaluator=_make_deterministic_evaluator(card_scores, calls), role_map=role_map,
                          echo=lambda _: None)
    assert state["completed_generations"] == 1 and state["base_validation"]["valid"] is False


def test_validate_candidate_checks_declared_two_card_combos():
    cmd, main = _make_synthetic_deck(extra_cards=["Piece A", "Piece B"])
    combos = [["Piece A", "Piece B"], ["Piece A", "Piece C", "Piece D"]]
    ok, issues = validate_candidate(cmd, main, target_bracket=3, combos=combos)
    assert not ok and any("2-card combo" in issue for issue in issues)
    assert validate_candidate(cmd, main, target_bracket=4, combos=combos)[0]
    assert validate_candidate(cmd, main, target_bracket=3, combos=[["Piece A", "Piece C"]])[0]  # not all in the deck


def test_run_evolution_locks_combo_pieces_and_checks_combos_on_every_candidate(tmp_path: Path):
    cmd, base_main, _, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    project = tmp_path / "base"
    project.mkdir()
    base_path = _write_deck_file(project / "list.txt", cmd, base_main)
    # A three-card line among the weakest cards, and a two-card one whose second piece is the pool's most tempting card
    (project / "deck.toml").write_text(
        'combos = [["Weak Card 00", "Weak Card 01", "Weak Card 02"], ["Weak Card 03", "Super Upgrade 00"]]\n',
        encoding="utf-8")
    card_scores["Super Upgrade 00"] = 0.5
    config = EvolutionConfig(base_deck=base_path, pool_cards=pool, opponents=opponents, out_dir=tmp_path / "out",
                             generations=3, population_size=6, stage_games=(4, 8), target_bracket=3,
                             locked_cards=locked, land_bounds=(34, 40), seed=5, pilot="random")
    state = run_evolution(config, evaluator=_make_deterministic_evaluator(card_scores, []), role_map=role_map,
                          echo=lambda _: None)
    assert state["combos"][0] == ["Weak Card 00", "Weak Card 01", "Weak Card 02"]
    for g in range(3):
        for cand in json.loads((tmp_path / "out" / f"gen-{g:03d}" / "summary.json").read_text())["candidates"]:
            assert {"Weak Card 00", "Weak Card 01", "Weak Card 02", "Weak Card 03"} <= set(cand["main"]), cand["id"]
            assert "Super Upgrade 00" not in cand["main"], cand["id"]  # would complete a two-card combo in Bracket 3


# ---------------------------------------------------------------------------
# 2. compute_cut_weights
# ---------------------------------------------------------------------------


def test_compute_cut_weights_uniform_fallback_and_locked_protection():
    cards = ["Card A", "Card B", "Locked Core", "Island"]
    weights = compute_cut_weights(cards, None, locked_cards={"Locked Core"}, land_cards={"Island"})
    assert weights == [1.0, 1.0, 0.0, 1.0]

    weights_empty = compute_cut_weights(cards, {}, locked_cards={"Locked Core"}, land_cards={"Island"})
    assert weights_empty == [1.0, 1.0, 0.0, 1.0]


def test_compute_cut_weights_attribution_guided():
    cards = ["Weak Card", "Dead Card", "Neutral Card", "Strong Card", "Locked Bad"]
    se = {"stratified_wr_se": 0.05}
    attribution = {
        "Weak Card": {"seen": 6, "played": 4, "stratified_wr_delta": -0.25, "avg_dead_turns": 0.5, **se},
        "Dead Card": {"seen": 6, "played": 1, "stratified_wr_delta": -0.05, "avg_dead_turns": 4.5, **se},
        "Neutral Card": {"seen": 6, "played": 5, "stratified_wr_delta": 0.0, "avg_dead_turns": 0.5, **se},
        "Strong Card": {"seen": 6, "played": 6, "stratified_wr_delta": 0.25, "avg_dead_turns": 0.2, **se},
        "Locked Bad": {"seen": 6, "played": 0, "stratified_wr_delta": -0.40, "avg_dead_turns": 5.0, **se},
    }
    w_weak, w_dead, w_neutral, w_strong, w_locked = compute_cut_weights(
        cards,
        attribution,
        locked_cards={"Locked Bad"},
        land_cards=set(),
    )
    assert w_locked == 0.0
    assert w_weak > w_neutral > w_strong > 0.0
    assert w_dead > w_neutral


def test_cut_weights_shrink_each_delta_by_its_standard_error():
    """A card seen in three games, with a wide error, does not outweigh one measured over forty."""
    steady = [0.02, -0.01, 0.03, 0.0, 0.01, -0.02]
    attribution = {
        "Three Games": {"seen": 3, "played": 2, "stratified_wr_delta": -0.6, "stratified_wr_se": 0.45},
        "Forty Games": {"seen": 40, "played": 30, "stratified_wr_delta": -0.15, "stratified_wr_se": 0.04},
        **{f"Steady {i}": {"seen": 40, "played": 30, "stratified_wr_delta": d, "stratified_wr_se": 0.04} for i, d in enumerate(steady)},
    }
    w_three, w_forty, *w_steady = compute_cut_weights(list(attribution), attribution)
    assert w_forty > w_three > max(w_steady)

    # Deltas that spread no wider than their errors are noise: every card keeps an even chance
    noise = {f"Card {i}": {"seen": 4, "played": 2, "stratified_wr_delta": d, "stratified_wr_se": 0.4} for i, d in enumerate([-0.3, 0.2, 0.1, -0.1])}
    assert compute_cut_weights(list(noise), noise) == [1.0] * 4
    # A delta without its error is not evidence
    assert compute_cut_weights(["Bare"], {"Bare": {"seen": 9, "played": 5, "stratified_wr_delta": -0.5}}) == [1.0]


def test_reactive_cards_are_not_cut_for_waiting_in_hand(database):
    names = ["Counterspell", "Swords to Plowshares", "Opt", "Sol Ring"]
    reactive = reactive_cards(names, card_db=database)
    assert reactive == {"Counterspell", "Swords to Plowshares"}
    held = {"seen": 6, "played": 0, "stratified_wr_delta": 0.0, "stratified_wr_se": 0.05, "avg_dead_turns": 4.5}
    w_counter, w_swords, w_opt = compute_cut_weights(names[:3], dict.fromkeys(names[:3], held), reactive=reactive)
    assert w_counter == w_swords == 1.0 and w_opt > 3.0


def test_protection_text_is_recognised():
    # Oracle texts from `fcsim cards show`
    assert grants_protection("Until your next turn, your life total can't change and you gain protection from everything. "
                             "All permanents you control phase out.")  # Teferi's Protection
    assert grants_protection("Permanents you control gain hexproof and indestructible until end of turn.")  # Heroic Intervention
    assert grants_protection("If you control a commander, you may cast this spell without paying its mana cost.\n"
                             "Creatures you control gain indestructible until end of turn.")  # Flawless Maneuver
    assert not grants_protection("Counter target spell.")


# ---------------------------------------------------------------------------
# 3. mutate_deck
# ---------------------------------------------------------------------------


def test_mutate_deck_preserves_roles_and_respects_bracket_and_locks():
    cmd, base_main = _make_synthetic_deck(
        n_lands=36,
        n_nonlands=63,
        extra_cards=[
            "Rhystic Study",
            "Cyclonic Rift",
            "Fierce Guardianship",
            "Arcane Signet",
            "Counterspell",
        ],
    )
    role_map = {
        "Island": {"role": "land", "is_land": True, "mana_value": 0},
        "Arcane Signet": {"role": "ramp", "is_land": False, "mana_value": 2},
        "Counterspell": {"role": "interaction", "is_land": False, "mana_value": 2},
        "Fellwar Stone": {"role": "ramp", "is_land": False, "mana_value": 2},
        "Mind Stone": {"role": "ramp", "is_land": False, "mana_value": 2},
        "Negate": {"role": "interaction", "is_land": False, "mana_value": 2},
        "Swan Song": {"role": "interaction", "is_land": False, "mana_value": 1},
        "Reliquary Tower": {"role": "land", "is_land": True, "mana_value": 0},
        # Trap Bracket 3 violators in pool: 4th GC and Permanent Fast Mana
        "Force of Will": {"role": "interaction", "is_land": False, "mana_value": 5},
        "Ancient Tomb": {"role": "land", "is_land": True, "mana_value": 0},
        "Mana Vault": {"role": "ramp", "is_land": False, "mana_value": 1},
        "Chrome Mox": {"role": "ramp", "is_land": False, "mana_value": 0},
    }
    for card in base_main:
        role_map.setdefault(card, {"role": "synergy", "is_land": False, "mana_value": 3})

    pool = [
        "Fellwar Stone",
        "Mind Stone",
        "Negate",
        "Swan Song",
        "Reliquary Tower",
        "Force of Will",
        "Ancient Tomb",
        "Mana Vault",
        "Chrome Mox",
        "Pool Synergy A",
        "Pool Synergy B",
    ]
    role_map["Pool Synergy A"] = {"role": "synergy", "is_land": False, "mana_value": 3}
    role_map["Pool Synergy B"] = {"role": "synergy", "is_land": False, "mana_value": 3}

    locked = frozenset({"Rhystic Study", "Cyclonic Rift", "Fierce Guardianship"})
    rng = random.Random(123)

    # Lock everything except Arcane Signet and Counterspell to test role preservation directly
    strict_locked = frozenset(c for c in base_main if c not in {"Arcane Signet", "Counterspell"})
    same_role_hits = 0
    for _ in range(30):
        mutated, swaps = mutate_deck(
            base_main,
            pool,
            rng=rng,
            n_swaps=1,
            locked_cards=strict_locked,
            role_map=role_map,
            preserve_roles=True,
            target_bracket=3,
            land_bounds=(34, 40),
            commanders=cmd,
        )
        ok, issues = validate_candidate(
            cmd,
            mutated,
            target_bracket=3,
            locked_cards=locked,
            land_bounds=(34, 40),
            role_map=role_map,
        )
        assert ok, issues
        assert len(swaps) == 1
        cut_c, add_c = swaps[0]
        # Never picks illegal PFM or 4th GC
        assert add_c not in {"Force of Will", "Ancient Tomb", "Mana Vault", "Chrome Mox"}
        if role_map[cut_c]["role"] == role_map[add_c]["role"]:
            same_role_hits += 1

    # Role preservation should match ramp->ramp and interaction->interaction every time
    assert same_role_hits == 30


def test_mutate_deck_repairs_invalid_bracket3_parent():
    cmd, bad_main = _make_synthetic_deck(extra_cards=["Ancient Tomb"])
    pool = ["Reliquary Tower", "Mystic Sanctuary", "Negate"]
    role_map = {
        "Island": {"role": "land", "is_land": True, "mana_value": 0},
        "Ancient Tomb": {"role": "land", "is_land": True, "mana_value": 0},
        "Reliquary Tower": {"role": "land", "is_land": True, "mana_value": 0},
        "Mystic Sanctuary": {"role": "land", "is_land": True, "mana_value": 0},
        "Negate": {"role": "interaction", "is_land": False, "mana_value": 2},
    }
    rng = random.Random(7)
    repaired, swaps = mutate_deck(
        bad_main,
        pool,
        rng=rng,
        n_swaps=1,
        role_map=role_map,
        preserve_roles=True,
        target_bracket=3,
        land_bounds=(34, 40),
        commanders=cmd,
    )
    assert len(swaps) == 1
    assert swaps[0][0] == "Ancient Tomb"
    ok, issues = validate_candidate(cmd, repaired, target_bracket=3, land_bounds=(34, 40), role_map=role_map)
    assert ok, issues


# ---------------------------------------------------------------------------
# 4. crossover_decks
# ---------------------------------------------------------------------------


def test_crossover_decks_combines_non_overlapping_winning_packages():
    cmd, base_main = _make_synthetic_deck(n_lands=36, n_nonlands=63)
    parent_a = list(base_main)
    parent_b = list(base_main)

    # Parent A upgrades Filler Spell 00 -> Ponder
    idx_0 = parent_a.index("Filler Spell 00")
    parent_a[idx_0] = "Ponder"

    # Parent B upgrades Filler Spell 01 -> Preordain
    idx_1 = parent_b.index("Filler Spell 01")
    parent_b[idx_1] = "Preordain"

    child, meta = crossover_decks(
        parent_a,
        parent_b,
        base_main,
        rng=random.Random(1),
        target_bracket=3,
        land_bounds=(34, 40),
        commanders=cmd,
    )
    assert len(child) == len(base_main)
    assert "Ponder" in child
    assert "Preordain" in child
    assert "Filler Spell 00" not in child
    assert "Filler Spell 01" not in child
    assert meta["valid"] is True
    assert ("Filler Spell 00", "Ponder") in meta["from_a"]
    assert ("Filler Spell 01", "Preordain") in meta["from_b"]


def test_crossover_decks_enforces_bracket3_limit_when_combining_gcs():
    cmd, base_main = _make_synthetic_deck(n_lands=36, n_nonlands=63)
    parent_a = list(base_main)
    parent_b = list(base_main)

    # Parent A adds 2 GCs
    parent_a[parent_a.index("Filler Spell 00")] = "Rhystic Study"
    parent_a[parent_a.index("Filler Spell 01")] = "Cyclonic Rift"

    # Parent B adds 2 other GCs (combined would be 4 GCs -> illegal in Bracket 3!)
    parent_b[parent_b.index("Filler Spell 02")] = "Fierce Guardianship"
    parent_b[parent_b.index("Filler Spell 03")] = "Force of Will"

    child, meta = crossover_decks(
        parent_a,
        parent_b,
        base_main,
        rng=random.Random(9),
        target_bracket=3,
        land_bounds=(34, 40),
        commanders=cmd,
    )
    assert len(child) == len(base_main)
    ok, issues = validate_candidate(cmd, child, target_bracket=3, land_bounds=(34, 40))
    assert ok, issues
    assert meta["valid"] is True
    assert len(meta["dropped"]) == 1  # Exactly the 4th GC swap was dropped


# ---------------------------------------------------------------------------
# 5. Pool Loading & Gauntlet Pod Rotation
# ---------------------------------------------------------------------------


def test_load_pool_file_and_gauntlet_rotation(tmp_path: Path):
    pool_file = tmp_path / "pool.txt"
    pool_file.write_text(
        "# Candidate upgrades\n"
        "1 Ponder (M12) 73\n"
        "Preordain\n"
        "// Duplicate should be ignored\n"
        "1 Ponder\n"
        "1 Brainstorm [Draw]\n",
        encoding="utf-8",
    )
    cards = load_pool_file(pool_file)
    assert cards == ["Ponder", "Preordain", "Brainstorm"]

    opps = [tmp_path / f"opp{i}.txt" for i in range(5)]
    pod_a = select_pod_opponents(opps, generation=0, stage=0, seed=42)
    pod_a_repeat = select_pod_opponents(opps, generation=0, stage=0, seed=42)
    pod_b = select_pod_opponents(opps, generation=1, stage=0, seed=42)
    assert len(pod_a) == 3
    assert len(set(pod_a)) == 3
    assert pod_a == pod_a_repeat
    assert pod_a != pod_b


# ---------------------------------------------------------------------------
# 6. Multi-Generation Evolution + Successive Halving + CRN + Resume
# ---------------------------------------------------------------------------


def _setup_evolution_fixture(tmp_path: Path):
    """Create a 100-card base deck, 4 dummy opponents, and an upgrade pool with known card values."""
    # Start with 36 lands + 15 weak filler cards + 48 locked core cards
    weak_cards = [f"Weak Card {i:02d}" for i in range(15)]
    core_cards = [f"Core Card {i:02d}" for i in range(48)]
    cmd = ["Talrand, Sky Summoner"]
    base_main = ["Island"] * 36 + weak_cards + core_cards
    assert len(cmd) + len(base_main) == 100

    base_path = _write_deck_file(tmp_path / "base.txt", cmd, base_main)
    opponents = [
        _write_deck_file(tmp_path / f"opp-{i}.txt", [f"Opponent Commander {i}"], ["Forest"] * 36 + [f"Opp {i}-{j}" for j in range(63)])
        for i in range(4)
    ]

    # Pool has 8 strong legal upgrades, 4 mediocre cards, and 2 illegal Bracket 3 PFM traps
    strong_upgrades = [f"Super Upgrade {i:02d}" for i in range(8)]
    mediocre_pool = [f"Mediocre Card {i:02d}" for i in range(4)]
    pfm_traps = ["Ancient Tomb", "Chrome Mox"]
    pool = strong_upgrades + mediocre_pool + pfm_traps

    role_map = {"Island": {"role": "land", "is_land": True, "mana_value": 0}}
    for c in weak_cards + core_cards + strong_upgrades + mediocre_pool:
        role_map[c] = {"role": "synergy", "is_land": False, "mana_value": 2}
    role_map["Ancient Tomb"] = {"role": "land", "is_land": True, "mana_value": 0}
    role_map["Chrome Mox"] = {"role": "ramp", "is_land": False, "mana_value": 0}

    card_scores: dict[str, float] = {}
    for c in weak_cards:
        card_scores[c] = -0.05
    for c in strong_upgrades:
        card_scores[c] = 0.08
    for c in mediocre_pool:
        card_scores[c] = -0.01
    for c in pfm_traps:
        card_scores[c] = 0.50  # Tempting score, but MUST be blocked by Bracket 3 constraint!

    return cmd, base_main, base_path, opponents, pool, role_map, frozenset(core_cards), card_scores


def _make_deterministic_evaluator(card_scores: dict[str, float], call_log: list[dict]):
    def evaluator(*, candidate: dict, opponents: list[Path], games: int, seed: int, generation: int, stage: int) -> dict:
        call_log.append(
            {
                "id": candidate["id"],
                "generation": generation,
                "stage": stage,
                "games": games,
                "seed": seed,
                "opponents": [str(p) for p in opponents],
            }
        )
        # Base win rate 0.25, Borda 0.50, shifted cleanly by card quality
        raw_delta = sum(card_scores.get(c, 0.0) for c in candidate["main"])
        # Small deterministic per-seed offset (identical across candidates sharing CRN seed!)
        seed_noise = (random.Random(seed).random() - 0.5) * 0.02
        avg_borda = max(0.05, min(0.98, 0.55 + raw_delta * 0.5 + seed_noise))
        win_rate = max(0.0, min(1.0, 0.30 + raw_delta * 0.4 + seed_noise))
        wins = round(win_rate * games)

        # Synthetic stratified attribution matching true card values so attribution-guided cuts work
        attribution = {}
        for c in set(candidate["main"]):
            if c in card_scores:
                attribution[c] = {
                    "seen": max(4, games),
                    "played": max(2, games // 2),
                    "stratified_wr_delta": card_scores[c] * 3.0,
                    "stratified_wr_se": 0.05,
                    "avg_dead_turns": 3.5 if card_scores[c] < 0 else 0.4,
                }

        return {
            "games": games,
            "wins": wins,
            "win_rate": round(wins / games, 4) if games else 0.0,
            "avg_borda": round(avg_borda, 4),
            "attribution": attribution,
            "estimated_cost_usd": 0.01 * games,
            "llm_calls": 5 * games,
        }

    return evaluator


def test_run_evolution_improves_fitness_prunes_with_successive_halving_and_writes_artifacts(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    out_dir = tmp_path / "evolve_run"
    config = EvolutionConfig(
        base_deck=base_path,
        pool_cards=pool,
        opponents=opponents,
        out_dir=out_dir,
        generations=4,
        population_size=6,
        elites=2,
        swaps_per_mutation=(1, 2),
        crossover_rate=0.4,
        stage_games=(4, 8),
        target_bracket=3,
        locked_cards=locked,
        land_bounds=(34, 40),
        preserve_roles=True,
        borda_weight=0.6,
        seed=42,
        pilot="random",
    )

    call_log: list[dict] = []
    evaluator = _make_deterministic_evaluator(card_scores, call_log)
    state = run_evolution(config, evaluator=evaluator, role_map=role_map, echo=lambda _: None)

    assert state["completed_generations"] == 4
    history = state["generations_history"]
    assert len(history) == 4

    # 1. Fitness increases over generations relative to Generation 0 base deck
    gen0_summary = json.loads((out_dir / "gen-000" / "summary.json").read_text(encoding="utf-8"))
    base_cand = next(c for c in gen0_summary["candidates"] if c["origin"] == "base")
    best = state["best_candidate"]
    assert best["fitness"] > base_cand["fitness"]
    assert history[-1]["best_fitness"] >= history[0]["best_fitness"]

    # 2. Successive Halving pruned bottom half between Stage 1 (6 cands x 4g) and Stage 2 (3 finalists x 8g)
    for g in range(4):
        gsum = json.loads((out_dir / f"gen-{g:03d}" / "summary.json").read_text(encoding="utf-8"))
        assert len(gsum["stages"]) == 2
        s0, s1 = gsum["stages"]
        assert len(s0["evaluated"]) == 6
        assert len(s0["advanced"]) == 3
        assert len(s0["pruned"]) == 3
        assert len(s1["evaluated"]) == 3

        # Verify shared CRN seeds & identical opponents across all candidates within each (gen, stage)
        s0_calls = [c for c in call_log if c["generation"] == g and c["stage"] == 0]
        s1_calls = [c for c in call_log if c["generation"] == g and c["stage"] == 1]
        assert len(s0_calls) == 6
        assert len(s1_calls) == 3
        assert len({c["seed"] for c in s0_calls}) == 1
        assert len({tuple(c["opponents"]) for c in s0_calls}) == 1
        assert len({c["seed"] for c in s1_calls}) == 1
        assert s0_calls[0]["seed"] != s1_calls[0]["seed"]

        # Verify total games recorded per candidate matches stage reached
        for cand in gsum["candidates"]:
            if cand["stage_reached"] == 2:
                assert cand["games"] == 12
            else:
                assert cand["stage_reached"] == 1
                assert cand["games"] == 4
            # Every single candidate must satisfy Bracket 3 + 100 cards + locked + land bounds
            ok, issues = validate_candidate(
                cand["commanders"],
                cand["main"],
                target_bracket=3,
                locked_cards=locked,
                land_bounds=(34, 40),
                role_map=role_map,
            )
            assert ok, f"Invalid candidate {cand['id']}: {issues}"
            assert "Ancient Tomb" not in cand["main"]
            assert "Chrome Mox" not in cand["main"]

    # 3. Verify all output artifacts exist and parse cleanly
    assert (out_dir / "evolve_state.json").is_file()
    assert (out_dir / "best.txt").is_file()
    assert (out_dir / "best_diff.md").is_file()
    assert (out_dir / "gen-000" / "cand-00.txt").is_file()

    best_dl = read_decklist(out_dir / "best.txt")
    assert sum(e.count for e in best_dl.commanders) + sum(e.count for e in best_dl.main) == 100

    # The best is the last generation's best finalist, chosen among decks that played the same games
    last = json.loads((out_dir / "gen-003" / "summary.json").read_text(encoding="utf-8"))
    assert best["id"] == last["best_id"] and best["generation"] == 3 and best["stage_reached"] == 2

    # This evaluator gives no per-game records, so the confirmation cannot pair games and says so
    assert "no standard error" in state["confirmation"]["summary"]["verdict"]

    report = render_evolution_report(state)
    assert "FORGE EVOLUTION REPORT" in report
    assert "CONFIRMATION" in report
    assert "BEST DECK DIFF VS BASE" in report
    assert compute_fitness(0.5, 0.7, borda_weight=0.6) == pytest.approx(0.62)


def test_run_evolution_resume_across_generations_and_mid_generation(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    out_dir = tmp_path / "evolve_resume"

    # Phase 1: Interrupt mid-Generation 0 after 3 Stage-1 evaluations
    call_log_1: list[dict] = []
    base_eval = _make_deterministic_evaluator(card_scores, call_log_1)

    def flaky_eval(**kwargs):
        if len(call_log_1) >= 3:
            raise RuntimeError("Simulated interruption after 3 evaluations")
        return base_eval(**kwargs)

    cfg_2gen = EvolutionConfig(
        base_deck=base_path,
        pool_cards=pool,
        opponents=opponents,
        out_dir=out_dir,
        generations=2,
        population_size=4,
        elites=2,
        stage_games=(4, 6),
        target_bracket=3,
        locked_cards=locked,
        land_bounds=(34, 40),
        seed=99,
        pilot="random",
        confirm_games=0,
    )

    with pytest.raises(RuntimeError, match="Simulated interruption"):
        run_evolution(cfg_2gen, evaluator=flaky_eval, role_map=role_map, echo=lambda _: None)

    assert len(call_log_1) == 3
    assert (out_dir / "evolve_state.json").is_file()

    # Phase 2: Resume to finish Generation 0 and Generation 1 (should NOT re-run the 3 cached Gen 0 evals!)
    call_log_2: list[dict] = []
    eval_2 = _make_deterministic_evaluator(card_scores, call_log_2)
    state_2 = run_evolution(cfg_2gen, evaluator=eval_2, role_map=role_map, echo=lambda _: None)

    assert state_2["completed_generations"] == 2
    # Gen 0 needed 4 (Stage 1) + 2 (Stage 2) = 6 total; 3 were cached -> 3 remaining in Gen 0 + 6 in Gen 1 = 9 calls
    assert len(call_log_2) == 9

    # Phase 3: Resume further to 4 generations (should only evaluate Gen 2 and Gen 3: 6 + 6 = 12 calls)
    cfg_4gen = EvolutionConfig(
        base_deck=base_path,
        pool_cards=pool,
        opponents=opponents,
        out_dir=out_dir,
        generations=4,
        population_size=4,
        elites=2,
        stage_games=(4, 6),
        target_bracket=3,
        locked_cards=locked,
        land_bounds=(34, 40),
        seed=99,
        pilot="random",
        confirm_games=0,
    )
    call_log_3: list[dict] = []
    eval_3 = _make_deterministic_evaluator(card_scores, call_log_3)
    state_4 = run_evolution(cfg_4gen, evaluator=eval_3, role_map=role_map, echo=lambda _: None)

    assert state_4["completed_generations"] == 4
    assert len(call_log_3) == 12
    assert all(c["generation"] in (2, 3) for c in call_log_3)
    assert state_4["total_games"] == 4 * (4 * 4 + 2 * 6)


def test_mutate_deck_attribution_cuts_weak_cards_more_often_than_strong_cards():
    cmd, base_main = _make_synthetic_deck(
        n_lands=36,
        n_nonlands=63,
        extra_cards=["Weak Dud", "Star Engine"],
    )
    locked = frozenset(c for c in base_main if c not in {"Weak Dud", "Star Engine"})
    attribution = {
        "Weak Dud": {"seen": 10, "played": 2, "stratified_wr_delta": -0.35, "stratified_wr_se": 0.05, "avg_dead_turns": 4.0},
        "Star Engine": {"seen": 10, "played": 10, "stratified_wr_delta": 0.35, "stratified_wr_se": 0.05, "avg_dead_turns": 0.1},
    }
    pool = ["Replacement A", "Replacement B"]
    rng = random.Random(2026)
    weak_cuts = 0
    strong_cuts = 0
    for _ in range(100):
        _, swaps = mutate_deck(
            base_main,
            pool,
            rng=rng,
            n_swaps=1,
            attribution=attribution,
            locked_cards=locked,
            preserve_roles=False,
            target_bracket=3,
            land_bounds=(34, 40),
            commanders=cmd,
        )
        assert len(swaps) == 1
        if swaps[0][0] == "Weak Dud":
            weak_cuts += 1
        elif swaps[0][0] == "Star Engine":
            strong_cuts += 1
    assert weak_cuts > strong_cuts * 5


def test_run_evolution_single_stage_schedule_and_config_validation(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    out_dir = tmp_path / "single_stage"
    cfg = EvolutionConfig(
        base_deck=base_path,
        pool_cards=pool,
        opponents=opponents[:3],
        out_dir=out_dir,
        generations=2,
        population_size=4,
        elites=1,
        stage_games=(4,),
        target_bracket=3,
        locked_cards=locked,
        land_bounds=(34, 40),
        seed=7,
        pilot="random",
        confirm_games=0,
    )
    call_log: list[dict] = []
    state = run_evolution(cfg, evaluator=_make_deterministic_evaluator(card_scores, call_log), role_map=role_map, echo=lambda _: None)
    assert state["completed_generations"] == 2
    assert len(call_log) == 8  # 2 gens x 4 cands x 1 stage
    assert state["total_games"] == 32

    with pytest.raises(ValueError, match="elites"):
        EvolutionConfig(base_deck=base_path, pool_cards=pool, opponents=opponents, out_dir=out_dir, population_size=2, elites=3)
    with pytest.raises(ValueError, match="stage_games"):
        EvolutionConfig(base_deck=base_path, pool_cards=pool, opponents=opponents, out_dir=out_dir, stage_games=())



# ---------------------------------------------------------------------------
# 7. Command line
# ---------------------------------------------------------------------------


def test_evolve_command_runs_without_max_cost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    """--max-cost is SUPPRESSed when not given; the command takes the shared default instead of crashing on it."""
    from fcsim import cli
    from fcsim.cli import forge as forge_cli
    from fcsim.cli import shared

    cmd, base_main, base_path, opponents, pool, _, _, _ = _setup_evolution_fixture(tmp_path)
    pool_file = tmp_path / "pool.txt"
    pool_file.write_text("\n".join(pool) + "\n", encoding="utf-8")
    seen: list[EvolutionConfig] = []
    monkeypatch.setattr(forge_cli, "run_evolution", lambda config: seen.append(config) or {"config": config.to_snapshot()})
    monkeypatch.setattr(shared, "stay_awake", lambda: None)

    argv = ["forge", "evolve", str(base_path), "--pool", str(pool_file), "--opponents", *map(str, opponents[:3]),
            "--out", str(tmp_path / "out"), "--json"]
    assert cli.main(argv) == 0
    assert seen[0].max_cost_usd == 10.0 and seen[0].max_calls == 3000 and seen[0].confirm_games == 40

    assert cli.main([*argv, "--max-cost", "none", "--max-calls", "12"]) == 0
    assert seen[1].max_cost_usd is None and seen[1].max_calls == 12


# ---------------------------------------------------------------------------
# 8. Halts, budget and resume
# ---------------------------------------------------------------------------


def _small_config(tmp_path: Path, base_path: Path, opponents, pool, locked, **given) -> EvolutionConfig:
    settings = dict(base_deck=base_path, pool_cards=pool, opponents=opponents, out_dir=tmp_path / "run", generations=2,
                    population_size=4, elites=2, stage_games=(4, 6), target_bracket=3, locked_cards=locked,
                    land_bounds=(34, 40), seed=11, pilot="random", confirm_games=0)
    return EvolutionConfig(**{**settings, **given})


def test_a_halted_batch_is_not_kept_and_stops_the_run(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    calls: list[dict] = []
    honest = _make_deterministic_evaluator(card_scores, calls)

    def limited(**kwargs):
        if len(calls) == 2:  # the third batch: one game played, then the subscription limit
            calls.append({"id": kwargs["candidate"]["id"], "seed": kwargs["seed"], "halted": True})
            return {"games": 1, "wins": 1, "win_rate": 1.0, "avg_borda": 1.0, "estimated_cost_usd": 0.5, "llm_calls": 7,
                    "halted": ["game 2: subscription limit reached, resets in about 1h00m"]}
        return honest(**kwargs)

    config = _small_config(tmp_path, base_path, opponents, pool, locked)
    state = run_evolution(config, evaluator=limited, role_map=role_map, echo=lambda _: None)
    assert state["halted"] and state["completed_generations"] == 0 and len(calls) == 3
    assert sorted(state["partial_generation"]["stage_results"]) == ["0:gen-000-cand-00", "0:gen-000-cand-01"]
    assert state["total_cost_usd"] == pytest.approx(0.04 + 0.04 + 0.5)  # what the halted batch spent is spent
    assert state["total_llm_calls"] == 20 + 20 + 7 and state["total_games"] == 8

    resumed_calls: list[dict] = []
    state = run_evolution(config, evaluator=_make_deterministic_evaluator(card_scores, resumed_calls), role_map=role_map,
                          echo=lambda _: None)
    assert "halted" not in state and state["completed_generations"] == 2
    halted = calls[2]
    assert (resumed_calls[0]["id"], resumed_calls[0]["seed"], resumed_calls[0]["games"]) == (halted["id"], halted["seed"], 4)
    gen0 = json.loads((tmp_path / "run" / "gen-000" / "summary.json").read_text(encoding="utf-8"))
    assert all(c["games"] in (4, 10) for c in gen0["candidates"])  # the halted candidate kept none of its single game


def test_the_budget_counts_across_resumes(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    calls: list[dict] = []
    tight = _small_config(tmp_path, base_path, opponents, pool, locked, max_cost_usd=0.10)  # $0.04 a 4-game batch
    state = run_evolution(tight, evaluator=_make_deterministic_evaluator(card_scores, calls), role_map=role_map,
                          echo=lambda _: None)
    assert len(calls) == 3 and state["total_cost_usd"] == pytest.approx(0.12)
    assert "raise --max-cost" in state["halted"][0]

    again: list[dict] = []
    state = run_evolution(tight, evaluator=_make_deterministic_evaluator(card_scores, again), role_map=role_map,
                          echo=lambda _: None)
    assert again == [] and state["halted"]  # a resume does not start the budget afresh

    roomy = _small_config(tmp_path, base_path, opponents, pool, locked, max_cost_usd=5.0)
    state = run_evolution(roomy, evaluator=_make_deterministic_evaluator(card_scores, again), role_map=role_map,
                          echo=lambda _: None)
    assert "halted" not in state and state["completed_generations"] == 2


def test_resume_refuses_settings_that_break_shared_seeds_or_constraints(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    config = _small_config(tmp_path, base_path, opponents, pool, locked, generations=1)
    run_evolution(config, evaluator=_make_deterministic_evaluator(card_scores, []), role_map=role_map, echo=lambda _: None)

    changed = _small_config(tmp_path, base_path, opponents, pool, frozenset(list(locked)[:5]), generations=2, seed=12,
                            stage_games=(4, 8), target_bracket=4)
    calls: list[dict] = []
    with pytest.raises(ValueError, match="Cannot resume") as refused:
        run_evolution(changed, evaluator=_make_deterministic_evaluator(card_scores, calls), role_map=role_map,
                      echo=lambda _: None)
    message = str(refused.value)
    assert all(f"  - {key}:" in message for key in ("seed", "stage_games", "locked_cards", "target_bracket"))
    assert "generations" not in message and calls == []

    # More generations and another budget are a resume's to change
    extended = _small_config(tmp_path, base_path, opponents, pool, locked, generations=2, max_cost_usd=3.0, workers=2)
    state = run_evolution(extended, evaluator=_make_deterministic_evaluator(card_scores, calls), role_map=role_map,
                          echo=lambda _: None)
    assert state["completed_generations"] == 2


# ---------------------------------------------------------------------------
# 9. Games in which a seat fell back to Forge's AI
# ---------------------------------------------------------------------------


def _make_per_game_evaluator(card_scores: dict[str, float], call_log: list[dict], *, deck_noise: bool = False,
                             own_fallback=lambda candidate, game: False):
    """Game-by-game outcomes, as the Forge evaluator reports them. A game's luck comes from its seed alone, the same for
    every deck (common random numbers), unless `deck_noise` gives each deck its own luck in each game too."""

    def evaluator(*, candidate: dict, opponents: list[Path], games: int, seed: int, generation: int, stage: int) -> dict:
        call_log.append({"id": candidate["id"], "generation": generation, "stage": stage, "games": games, "seed": seed,
                         "opponents": [str(p) for p in opponents], "main": list(candidate["main"])})
        strength = sum(card_scores.get(c, 0.0) for c in candidate["main"])
        deck_key = "|".join(sorted(candidate["main"])) if deck_noise else ""
        per_game = []
        for i in range(games):
            luck = random.Random(f"{seed}-{i}-{deck_key}")
            won = luck.random() < min(0.95, max(0.02, 0.25 + strength))
            per_game.append({"game": f"game-{i + 1:03d}", "won": won, "borda": 1.0 if won else luck.choice([0.0, 1 / 3, 2 / 3]),
                             "own_fallbacks": int(own_fallback(candidate, i)), "other_fallbacks": int(i % 5 == 0)})
        return {"per_game": per_game, "attribution": {}, "estimated_cost_usd": 0.01 * games, "llm_calls": 5 * games}

    return evaluator


def test_game_records_read_wins_borda_and_fallbacks():
    seats = [{"name": "Talrand", "ai_fallbacks": 2}, {"name": "Opp A"}, {"name": "Opp B", "ai_fallbacks": 1}, {"name": "Opp C"}]
    games = [
        {"game_id": "game-002", "winner": "Opp A", "stats": {"seats": seats, "finish_order": [["Opp A"], ["Talrand"], ["Opp B"], ["Opp C"]]}},
        {"game_id": "game-001", "winner": "Talrand", "stats": {"seats": [{"name": "Talrand"}, {"name": "Opp A"}], "finish_order": [["Talrand"], ["Opp A"]]}},
        {"game_id": "game-003", "stopped": "subscription limit"},
    ]
    assert game_records(games, "Talrand") == [
        {"game": "game-001", "won": True, "borda": 1.0, "own_fallbacks": 0, "other_fallbacks": 0},
        {"game": "game-002", "won": False, "borda": pytest.approx(2 / 3), "own_fallbacks": 2, "other_fallbacks": 1},
    ]


def test_games_where_the_tested_deck_fell_back_are_left_out_of_fitness(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    falls_back = lambda candidate, game: "Weak Card 00" in candidate["main"] and game % 2 == 0  # noqa: E731
    calls: list[dict] = []
    config = _small_config(tmp_path, base_path, opponents, pool, locked, generations=1, stage_games=(4,))
    state = run_evolution(config, evaluator=_make_per_game_evaluator(card_scores, calls, own_fallback=falls_back),
                          role_map=role_map, echo=lambda _: None)
    summary = json.loads((tmp_path / "run" / "gen-000" / "summary.json").read_text(encoding="utf-8"))
    for cand in summary["candidates"]:
        fell_back = "Weak Card 00" in cand["main"]
        assert (cand["games"], cand["excluded_games"]) == ((2, 2) if fell_back else (4, 0)), cand["id"]
        assert cand["fallback_games"] == (2 if fell_back else 1)  # game 1 had an opponent fall back too
        assert cand["stages"][0]["excluded_games"] == cand["excluded_games"]
    base = next(c for c in summary["candidates"] if c["origin"] == "base")
    counted = [g for g in _make_per_game_evaluator(card_scores, [])(candidate=base, opponents=[], games=4, seed=calls[0]["seed"],
                                                                     generation=0, stage=0)["per_game"] if not falls_back(base, int(g["game"][-3:]) - 1)]
    assert base["win_rate"] == pytest.approx(sum(g["won"] for g in counted) / 2)
    assert base["avg_borda"] == pytest.approx(sum(g["borda"] for g in counted) / 2, abs=1e-6)
    excluded = sum(c["excluded_games"] for c in summary["candidates"])
    assert excluded > 0 and state["total_excluded_games"] == excluded and summary["excluded_games"] == excluded
    assert state["total_games"] == 4 * 4
    assert f"{excluded} game(s) left out of fitness" in render_evolution_report(state)


# ---------------------------------------------------------------------------
# 10. The final best and its confirmation against the base
# ---------------------------------------------------------------------------


def test_with_all_decks_equal_the_confirmation_finds_no_difference(tmp_path: Path):
    """Every deck wins a quarter of its games (fitness 0.40). The best of a generation's finalists scores above that on
    the games it was chosen on; against the base on fresh shared games it is not told apart from it."""
    cmd, base_main, base_path, opponents, pool, role_map, locked, _ = _setup_evolution_fixture(tmp_path)
    calls: list[dict] = []
    config = _small_config(tmp_path, base_path, opponents, pool, locked, generations=3, population_size=6,
                           stage_games=(4, 8), confirm_games=40)
    state = run_evolution(config, evaluator=_make_per_game_evaluator({}, calls, deck_noise=True), role_map=role_map,
                          echo=lambda _: None)
    best, summary = state["best_candidate"], state["confirmation"]["summary"]
    assert best["generation"] == 2 and best["origin"] != "base"
    assert best["fitness"] > 0.40 + 0.05  # the luckiest of several on the games it was chosen on
    assert summary["pairs"] == 40 and not summary["distinguishable"]
    assert summary["ci95"][0] <= 0.0 <= summary["ci95"][1] and summary["se"] > 0
    assert summary["verdict"].startswith("Not distinguishable from the base deck")
    assert "Not distinguishable from the base deck" in render_evolution_report(state)
    assert "Not distinguishable from the base deck" in (tmp_path / "run" / "best_diff.md").read_text(encoding="utf-8")

    # Base and best play the same seeds and pods, block by block, on seeds no generation used
    confirm = [c for c in calls if c["generation"] == -1]
    generation_seeds = {c["seed"] for c in calls if c["generation"] >= 0}
    assert len(confirm) == 8 and sum(c["games"] for c in confirm) == 80
    for block in range(4):
        pair = [c for c in confirm if c["stage"] == block]
        assert sorted(c["id"] for c in pair) == ["confirm-base", "confirm-best"]
        assert pair[0]["seed"] == pair[1]["seed"] not in generation_seeds and pair[0]["opponents"] == pair[1]["opponents"]

    # Done is done: a resume plays nothing more
    again: list[dict] = []
    run_evolution(config, evaluator=_make_per_game_evaluator({}, again, deck_noise=True), role_map=role_map, echo=lambda _: None)
    assert again == []


def test_a_real_improvement_is_confirmed(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, _ = _setup_evolution_fixture(tmp_path)
    scores = {f"Weak Card {i:02d}": -0.01 for i in range(15)} | {f"Super Upgrade {i:02d}": 0.06 for i in range(8)}
    config = _small_config(tmp_path, base_path, opponents[:3], pool, locked, generations=3, population_size=6,
                           stage_games=(4, 8), swaps_per_mutation=(2, 3), confirm_games=40)
    state = run_evolution(config, evaluator=_make_per_game_evaluator(scores, []), role_map=role_map, echo=lambda _: None)
    summary = state["confirmation"]["summary"]
    assert summary["distinguishable"] and summary["mean_diff"] > 0 and summary["ci95"][0] > 0
    assert summary["verdict"].startswith("The best deck beat the base")


def test_paired_difference_leaves_out_pairs_with_fallbacks():
    best = [{"game": f"g{i}", "won": i < 3, "borda": 1.0 if i < 3 else 0.0, "own_fallbacks": int(i == 9)} for i in range(10)]
    base = [{"game": f"g{i}", "won": i < 1, "borda": 1.0 if i < 1 else 0.0, "own_fallbacks": int(i == 8)} for i in range(10)]
    result = paired_difference(best, base, borda_weight=0.6)
    assert result["pairs"] == 8 and result["dropped_fallback_pairs"] == 2
    assert result["mean_diff"] == pytest.approx(2 / 8)
    sd = math.sqrt((2 * (1 - 0.25) ** 2 + 6 * 0.25**2) / 7)
    assert result["se"] == pytest.approx(sd / math.sqrt(8), abs=1e-6)
    assert result["ci95"][0] < 0 < result["ci95"][1] and "includes zero" in result["verdict"]


def test_a_stage_split_into_pods_plays_every_candidate_on_the_same_pods_and_seeds(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    calls: list[dict] = []
    config = _small_config(tmp_path, base_path, opponents, pool, locked, generations=1, stage_games=(4, 6), pod_games=2)
    state = run_evolution(config, evaluator=_make_deterministic_evaluator(card_scores, calls), role_map=role_map,
                          echo=lambda _: None)
    stage0 = [c for c in calls if c["stage"] == 0]
    blocks = {(c["seed"], tuple(c["opponents"])) for c in stage0}
    assert len(blocks) == 2 and all(c["games"] == 2 for c in stage0)  # two pods of two games, not one pod of four
    by_cand: dict[str, set] = {}
    for c in stage0:
        by_cand.setdefault(c["id"], set()).add((c["seed"], tuple(c["opponents"])))
    assert all(seen == blocks for seen in by_cand.values())  # every candidate on the same pods and seeds
    stage1 = [c for c in calls if c["stage"] == 1]
    assert {c["games"] for c in stage1} == {2} and len({c["seed"] for c in stage1}) == 3
    assert len({tuple(c["opponents"]) for c in stage0 + stage1}) > 1
    finalist = next(c for c in state["last_population"] if c["stage_reached"] == 2)
    assert finalist["games"] == 10 and [s["pod"] for s in finalist["stages"]] == ["0", "1", "0", "1", "2"]


def test_candidates_played_at_once_give_the_run_played_one_at_a_time(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)

    def run(workers: int, where: str) -> tuple[dict, list[dict]]:
        calls: list[dict] = []
        config = _small_config(tmp_path, base_path, opponents, pool, locked, out_dir=tmp_path / where, workers=workers,
                               pod_games=2, stage_games=(4, 6))
        return run_evolution(config, evaluator=_make_deterministic_evaluator(card_scores, calls), role_map=role_map,
                             echo=lambda _: None), calls

    alone, alone_calls = run(1, "alone")
    together, together_calls = run(8, "together")
    key = lambda c: (c["generation"], c["stage"], c["id"], c["seed"])
    assert sorted(map(key, alone_calls)) == sorted(map(key, together_calls))
    pick = lambda state: [(c["id"], c["games"], c["fitness"]) for c in state["last_population"]]
    assert pick(alone) == pick(together) and alone["total_games"] == together["total_games"]


def test_a_halt_while_batches_play_at_once_keeps_what_finished_and_resumes(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    calls: list[dict] = []
    honest = _make_deterministic_evaluator(card_scores, calls)

    def limited(**kwargs):
        if kwargs["candidate"]["id"].endswith("cand-02") and kwargs["stage"] == 0:
            return {"games": 1, "wins": 0, "win_rate": 0.0, "avg_borda": 0.0, "estimated_cost_usd": 0.1, "llm_calls": 3,
                    "halted": ["subscription limit reached, resets in about 1h00m"]}
        return honest(**kwargs)

    config = _small_config(tmp_path, base_path, opponents, pool, locked, workers=8, pod_games=2, generations=1)
    state = run_evolution(config, evaluator=limited, role_map=role_map, echo=lambda _: None)
    assert state["halted"] and state["completed_generations"] == 0
    kept = state["partial_generation"]["stage_results"]
    assert kept and not any(k.endswith("cand-02") for k in kept)
    resumed: list[dict] = []
    state = run_evolution(config, evaluator=_make_deterministic_evaluator(card_scores, resumed), role_map=role_map,
                          echo=lambda _: None)
    assert "halted" not in state and state["completed_generations"] == 1
    finished = {(c["stage"], c["seed"], c["id"]) for c in calls}
    assert len(finished) == len(kept)  # every batch that finished was kept, the halted one was not
    assert not finished & {(c["stage"], c["seed"], c["id"]) for c in resumed}  # and none is played again
    assert any(c["id"].endswith("cand-02") and c["stage"] == 0 for c in resumed)


def test_a_resume_must_keep_the_pod_split(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    run_evolution(_small_config(tmp_path, base_path, opponents, pool, locked, generations=1, pod_games=2),
                  evaluator=_make_deterministic_evaluator(card_scores, []), role_map=role_map, echo=lambda _: None)
    with pytest.raises(ValueError, match="Cannot resume") as refused:
        run_evolution(_small_config(tmp_path, base_path, opponents, pool, locked, generations=2, pod_games=3),
                      evaluator=_make_deterministic_evaluator(card_scores, []), role_map=role_map, echo=lambda _: None)
    assert "  - pod_games:" in str(refused.value)


def test_a_child_budget_counts_its_own_spend_and_the_runs_limit_stops_it():
    from fcsim.agents import Budget, BudgetExceeded, Reply

    run = Budget(max_calls=3, max_cost_usd=None)
    a, b = run.child(), run.child()
    reply = Reply(data={}, text="", cost_usd=0.25, seconds=1.0, tokens={})
    a.begin(); a.record(reply); b.begin(); b.record(reply); a.begin(); a.record(reply)
    assert (a.calls, b.calls, run.calls) == (2, 1, 3) and (a.cost_usd, b.cost_usd, run.cost_usd) == (0.5, 0.25, 0.75)
    with pytest.raises(BudgetExceeded):
        b.begin()  # the run's limit, though this batch made one call


def test_with_pods_split_the_confirmation_plays_pods_of_that_size_at_once(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    calls: list[dict] = []
    config = _small_config(tmp_path, base_path, opponents, pool, locked, generations=1, swaps_per_mutation=(2, 3),
                           confirm_games=12, pod_games=4, workers=8)
    state = run_evolution(config, evaluator=_make_deterministic_evaluator(card_scores, calls), role_map=role_map,
                          echo=lambda _: None)
    confirm = [c for c in calls if c["generation"] == -1]
    assert len(confirm) == 6 and {c["games"] for c in confirm} == {4}  # three pods of four, each deck on each
    assert {c["id"] for c in confirm} == {"confirm-base", "confirm-best"}
    assert state["confirmation"]["summary"]["games_each"] == 12


def test_the_confirmation_can_measure_the_best_against_an_earlier_list(tmp_path: Path):
    cmd, base_main, base_path, opponents, pool, role_map, locked, card_scores = _setup_evolution_fixture(tmp_path)
    earlier_main = list(base_main)
    swap_out = next(c for c in earlier_main if c not in locked and "Land" not in c and c != "Island")
    earlier_main[earlier_main.index(swap_out)] = pool[0]
    earlier = _write_deck_file(tmp_path / "earlier.txt", cmd, earlier_main)
    calls: list[dict] = []
    seen: list[list[str]] = []
    honest = _make_deterministic_evaluator(card_scores, calls)

    def evaluator(**kwargs):
        if kwargs["generation"] == -1:
            seen.append(sorted(kwargs["candidate"]["main"]))
        return honest(**kwargs)

    config = _small_config(tmp_path, base_path, opponents, pool, locked, generations=1, confirm_games=8,
                           swaps_per_mutation=(2, 3), confirm_against=earlier)
    state = run_evolution(config, evaluator=evaluator, role_map=role_map, echo=lambda _: None)
    summary = state["confirmation"]["summary"]
    assert sorted(earlier_main) in seen and sorted(base_main) not in seen  # the earlier list played, not the base
    assert summary["against"] == str(earlier) and "earlier.txt" in summary["verdict"]
    assert state["confirmation"]["against"] == str(earlier)
