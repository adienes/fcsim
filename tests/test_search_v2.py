"""Tests for SearchPilot 2.0: tactical gating, deterministic rollouts, realism blind spots, and threat model."""

from __future__ import annotations

import pytest

from fcsim.cli import parser
from fcsim.forge.pod import search_payload
from fcsim.forge.runtime import ForgeError, ForgeWorker, find_java_bin, forge_dir


@pytest.fixture(scope="module")
def forge_worker():
    try:
        forge_dir()
        find_java_bin("javac")
    except ForgeError as exc:
        pytest.skip(f"no Forge checkout to probe: {exc}")
    worker = ForgeWorker()
    with worker:
        yield worker


def _probe(worker, cmd: dict) -> dict:
    return worker.probe(cmd, lambda frame: {"choices": [0], "why": "probe"})["result"]


_BASE = {
    "probe": "search_play",
    "seed": 17,
    "library": ["Island"] * 8,
    "their_library": ["Forest"] * 8,
}


def test_search_v2_defaults_and_cli_mulligan_toggle(forge_worker):
    cfg = _probe(forge_worker, dict(_BASE, decision="config"))["config"]
    assert cfg["copy_ai_timeout_seconds"] == 2
    assert cfg["rollout_cap_ms"] == 5000
    assert cfg["decision_cap_ms"] == 25000
    assert cfg["decisions"] == "choices,offers,triggers,blocks"
    assert cfg["tactical_gating"] is True
    assert cfg["skip_deterministic_rollouts"] is True
    assert cfg["rollout_play_offers"] is True
    assert cfg["copy_targets"] is True
    assert cfg["search_x_spells"] is True
    assert cfg["survival_tie_breaker"] == pytest.approx(0.005)

    # CLI defaults omit slow 3-turn mulligan rollouts; --search-decisions all opts back in.
    p = parser()
    default_args = p.parse_args(["forge", "pod", "a.txt", "b.txt", "--pilot", "search"])
    assert default_args.search_decisions == "choices,offers,triggers,blocks"
    all_args = p.parse_args(["forge", "pod", "a.txt", "b.txt", "--pilot", "search", "--search-decisions", "all"])
    assert all_args.search_decisions == "all"
    cfg_all = _probe(forge_worker, dict(_BASE, decision="config", search={"decisions": "all"}))["config"]
    assert "mulligans" in cfg_all["decisions"]


def test_tactical_priority_gating_latches_phases_and_keeps_upkeep(forge_worker):
    # 1. Repeated priority pass in the exact same state hits passedStateKeys latch on the 2nd call.
    # Giant Growth in UPKEEP with no combat threat: heuristic passes; search compares pass vs Giant Growth.
    r = _probe(
        forge_worker,
        dict(
            _BASE,
            decision="repeat_priority",
            times=3,
            phase="UPKEEP",
            battlefield=["Forest", "Grizzly Bears"],
            hand=["Giant Growth"],
            search={"candidates": 4, "rollouts": 2, "margin": 0.5, "z": 0.0},
        ),
    )
    assert r["plays"] == ["pass", "pass", "pass"]
    # UPKEEP was NOT gated on the first call (searched once), then latched on calls 2 and 3!
    assert r["stats"]["priority_searched"] == 1
    assert r["stats"]["gated_passes"] == 2

    # 2. Low-yield empty-stack phases (DRAW, own COMBAT_DECLARE_ATTACKERS, COMBAT_END) are gated when heuristic passes.
    for phase in ("DRAW", "COMBAT_DECLARE_ATTACKERS", "COMBAT_END"):
        r = _probe(
            forge_worker,
            dict(
                _BASE,
                decision="priority",
                phase=phase,
                battlefield=["Forest", "Grizzly Bears"],
                hand=["Giant Growth"],
                search={"candidates": 4, "rollouts": 2},
            ),
        )
        assert r["play"] == "pass", phase
        assert r["stats"]["priority_searched"] == 0, phase
        assert r["stats"]["gated_passes"] >= 1, phase

    # 2b. Opponent's COMBAT_DECLARE_ATTACKERS when attacking us is NOT gated (critical defensive instant window!).
    r_def = _probe(
        forge_worker,
        dict(
            _BASE,
            decision="priority",
            phase="COMBAT_DECLARE_ATTACKERS",
            their_turn=True,
            incoming_attackers=["Hill Giant"],
            battlefield=["Forest", "Grizzly Bears"],
            hand=["Giant Growth"],
            search={"candidates": 4, "rollouts": 2},
        ),
    )
    assert r_def["stats"]["priority_searched"] == 1
    assert r_def["stats"]["gated_passes"] == 0

    # 3. Disabling tactical_gating restores searching even in DRAW.
    r_off = _probe(
        forge_worker,
        dict(
            _BASE,
            decision="priority",
            phase="DRAW",
            battlefield=["Forest", "Grizzly Bears"],
            hand=["Giant Growth"],
            search={"candidates": 4, "rollouts": 2, "tactical_gating": False},
        ),
    )
    assert r_off["stats"]["priority_searched"] == 1
    assert r_off["stats"]["gated_passes"] == 0

    # 4. Empty-hand + no non-mana activated abilities takes the sound fast-path without searching.
    r_fast = _probe(
        forge_worker,
        dict(
            _BASE,
            decision="priority",
            phase="MAIN1",
            battlefield=["Forest", "Island", "Grizzly Bears"],
            hand=[],
            search={"candidates": 4, "rollouts": 2},
        ),
    )
    assert r_fast["play"] == "pass"
    assert r_fast["stats"]["fast_passes"] == 1
    assert r_fast["stats"]["priority_searched"] == 0


def test_deterministic_rollout_skip_is_exact_and_sound(forge_worker):
    # Deterministic board: MAIN2, land drop + creature, no hidden opponent cards -> r=0 reused for r=1..3.
    setup = dict(
        _BASE,
        phase="MAIN2",
        battlefield=["Forest", "Forest", "Forest"],
        hand=["Centaur Courser", "Forest"],
        their_battlefield=["Forest"],
        their_hand=[],
    )
    gbm_base = search_payload({"candidates": 6, "rollouts": 4, "margin": 0.0, "z": 0.0, "evaluator": "gbm"})
    r_skip = _probe(forge_worker, dict(setup, search=dict(gbm_base, skip_deterministic_rollouts=True)))
    r_full = _probe(forge_worker, dict(setup, search=dict(gbm_base, skip_deterministic_rollouts=False)))
    assert r_skip["stats"]["deterministic_skips"] > 0
    assert r_skip["stats"]["rollouts"] < r_full["stats"]["rollouts"]
    assert r_skip["values"] == r_full["values"]
    assert r_skip["gains"] == r_full["gains"]
    assert r_skip["rollouts"] == r_full["rollouts"]
    assert r_skip["chosen"] == r_full["chosen"]

    # Soundness check: opponent holds hidden cards in hand + untapped mana -> MUST NOT skip!
    r_resp = _probe(
        forge_worker,
        dict(
            setup,
            their_battlefield=["Island", "Island"],
            their_hand=["Counterspell", "Island"],
            their_tapped=False,
            search=dict(gbm_base, skip_deterministic_rollouts=True),
        ),
    )
    assert r_resp["stats"]["deterministic_skips"] == 0

    # When opponent has hidden cards in hand BUT is completely tapped out (and GBM doesn't inspect hand contents),
    # deterministic skip is safe and engages!
    r_tapped = _probe(
        forge_worker,
        dict(
            setup,
            their_battlefield=["Island", "Island"],
            their_hand=["Counterspell", "Island"],
            their_tapped=True,
            search=dict(gbm_base, skip_deterministic_rollouts=True),
        ),
    )
    assert r_tapped["stats"]["deterministic_skips"] > 0

    # Drawing from library touches hidden info -> Concentrate is NOT skipped, while pass IS skipped.
    r_draw = _probe(
        forge_worker,
        dict(
            _BASE,
            phase="MAIN2",
            battlefield=["Island"] * 4,
            hand=["Concentrate"],
            their_hand=[],
            search=dict(gbm_base, skip_deterministic_rollouts=True),
        ),
    )
    # 2 candidates x 4 seeds = 8 seed-evals: Concentrate runs 4 rollouts, pass runs 1 rollout (3 skips)
    assert r_draw["stats"]["deterministic_skips"] == 3
    assert r_draw["stats"]["rollouts"] == 5


def test_rollout_play_effect_controller_values_gandalf_in_main1(forge_worker):
    # In MAIN1 with 4 mana and a big free-castable spell in hand (Concentrate, MV 4), casting Talrand (2nd legendary
    # Wizard so Gandalf's X becomes 4!) unlocks casting Concentrate for free at COMBAT_BEGIN.
    # With rollout_play_offers=True, MAIN1 rollouts greedily cast Concentrate for free instead of Forge's PlayAi
    # declining it, so SearchPilot strongly prefers deploying Talrand over passing!
    gbm = search_payload({"candidates": 6, "rollouts": 2, "margin": 0.0, "z": 0.0, "evaluator": "gbm"})
    r = _probe(
        forge_worker,
        dict(
            _BASE,
            opponents=3,
            my_life=40,
            their_life=40,
            phase="MAIN1",
            battlefield=["Gandalf, Party Guest", "Island", "Island", "Island", "Island"],
            hand=["Talrand, Sky Summoner", "Concentrate"],
            their_battlefield=["Hill Giant", "Forest", "Forest", "Forest"],
            search=dict(gbm, rollout_play_offers=True),
        ),
    )
    vals = dict(zip(r["labels"], r["values"]))
    assert "cast Talrand, Sky Summoner" in vals and "pass" in vals
    assert vals["cast Talrand, Sky Summoner"] > vals["pass"]
    assert r["play"] == "Talrand, Sky Summoner"
    assert r["stats"]["rollout_failures"] == 0

    # Also verify deploying Gandalf itself in MAIN1 when Time Warp + 2 legendary Wizards are ready!
    r_gandalf = _probe(
        forge_worker,
        dict(
            _BASE,
            opponents=3,
            my_life=40,
            their_life=40,
            phase="MAIN1",
            battlefield=["Alania, Divergent Storm", "Talrand, Sky Summoner", "Island", "Mountain", "Plains", "Island"],
            hand=["Gandalf, Party Guest", "Time Warp"],
            their_battlefield=["Hill Giant", "Forest", "Forest", "Forest"],
            search=dict(gbm, rollout_play_offers=True),
        ),
    )
    gvals = dict(zip(r_gandalf["labels"], r_gandalf["values"]))
    assert "cast Gandalf, Party Guest" in gvals and "pass" in gvals
    assert gvals["cast Gandalf, Party Guest"] > gvals["pass"]
    assert r_gandalf["play"] == "Gandalf, Party Guest"
    assert r_gandalf["stats"]["rollout_failures"] == 0


def test_search_pilot_aims_spell_copy_of_narsets_reversal_at_original(forge_worker):
    # Under SearchPlayerController (no LLM!), Twincast copies Narset's Reversal on Temporal Manipulation.
    # SearchPilot overrides chooseNewTargetsForCopy, compares aiming at original Narset's Reversal vs Temporal
    # Manipulation, and discovers the loop that returns BOTH spells to hand with an extra turn!
    # Board has 12 lands + extra cards so +1 card in hand crosses GBM's cards splits cleanly.
    for ev in ("gbm", "forge"):
        cfg = search_payload({"candidates": 6, "rollouts": 2, "margin": 0.0, "z": 0.0, "evaluator": ev})
        r = _probe(
            forge_worker,
            dict(
                _BASE,
                decision="cast_and_resolve",
                battlefield=["Island"] * 12,
                their_battlefield=["Forest"] * 8,
                hand=["Temporal Manipulation", "Narset's Reversal", "Twincast"],
                cast=["Temporal Manipulation", "Narset's Reversal", "Twincast"],
                search=cfg,
            ),
        )
        assert r["stats"]["by_kind"]["copy_target"]["searched"] >= 1, (ev, r["stats"])
        assert r["stats"]["rollout_failures"] == 0, (ev, r["stats"])
        assert sorted(r["hand"]) == ["Narset's Reversal", "Temporal Manipulation"], (ev, r)
        assert r["extra_turns"] >= 1 and r["stack_left"] == 0, (ev, r)

    # With copy_targets=False (heuristic only), the loop does NOT return Narset's Reversal to hand.
    cfg_off = search_payload({"candidates": 6, "rollouts": 2, "margin": 0.0, "z": 0.0, "evaluator": "gbm",
                              "copy_targets": False})
    r_off = _probe(
        forge_worker,
        dict(
            _BASE,
            decision="cast_and_resolve",
            battlefield=["Island"] * 12,
            their_battlefield=["Forest"] * 8,
            hand=["Temporal Manipulation", "Narset's Reversal", "Twincast"],
            cast=["Temporal Manipulation", "Narset's Reversal", "Twincast"],
            search=cfg_off,
        ),
    )
    assert "copy_target" not in r_off["stats"]["by_kind"]
    assert "Narset's Reversal" not in r_off["hand"]

    # decisions="copy" works standalone without requiring "choices".
    cfg_copy_only = search_payload({"candidates": 6, "rollouts": 2, "margin": 0.0, "z": 0.0, "evaluator": "gbm",
                                    "decisions": "copy"})
    r_copy_only = _probe(
        forge_worker,
        dict(
            _BASE,
            decision="cast_and_resolve",
            battlefield=["Island"] * 12,
            their_battlefield=["Forest"] * 8,
            hand=["Temporal Manipulation", "Narset's Reversal", "Twincast"],
            cast=["Temporal Manipulation", "Narset's Reversal", "Twincast"],
            search=cfg_copy_only,
        ),
    )
    assert r_copy_only["stats"]["by_kind"]["copy_target"]["searched"] >= 1
    assert sorted(r_copy_only["hand"]) == ["Narset's Reversal", "Temporal Manipulation"]


def test_x_cost_spell_candidates_proposed_and_cast_cleanly(forge_worker):
    # Finale of Revelation in MAIN2: Forge AI does not approve it (heuristic passes!).
    # SearchPilot proposes bounded X candidates (X=8 max affordable, X=4 half-max), simulates them with 0 failures,
    # and casts Finale of Revelation for X=8!
    gbm = search_payload({"candidates": 8, "rollouts": 2, "margin": 0.0, "z": 0.0, "evaluator": "gbm"})
    r = _probe(
        forge_worker,
        dict(
            _BASE,
            phase="MAIN2",
            battlefield=["Island"] * 10,
            their_battlefield=["Forest"] * 5,
            hand=["Finale of Revelation"],
            search=dict(gbm, search_x_spells=True),
        ),
    )
    x_labels = [lb for lb in r["labels"] if "Finale of Revelation" in lb and "(X=" in lb]
    assert x_labels == ["cast Finale of Revelation (X=8)", "cast Finale of Revelation (X=4)"], r["labels"]
    vals = dict(zip(r["labels"], r["values"]))
    # Proves XManaCostPaid actually carried into the simulation copies with distinct game outcomes.
    assert vals["cast Finale of Revelation (X=8)"] > vals["cast Finale of Revelation (X=4)"] > vals["pass"]
    assert r["stats"]["rollout_failures"] == 0
    assert r["play"] == "Finale of Revelation"
    assert r["play_x"] == 8

    # When search_x_spells=False, the unapproved X-spell is skipped as before.
    r_off = _probe(
        forge_worker,
        dict(
            _BASE,
            phase="MAIN2",
            battlefield=["Island"] * 10,
            their_battlefield=["Forest"] * 5,
            hand=["Finale of Revelation"],
            search=dict(gbm, search_x_spells=False),
        ),
    )
    assert r_off["play"] == "pass"
    assert r_off["stats"]["priority_searched"] == 0


def test_position_features_tempo_and_interaction_and_gbm_compat(forge_worker):
    gbm_weights = search_payload({"evaluator": "gbm"})["eval_weights"]
    r = _probe(
        forge_worker,
        {
            "probe": "position",
            "my_life": 35,
            "their_life": 25,
            "battlefield": ["Island", "Island", "Mountain", "Grizzly Bears", "Wall of Omens"],
            "hand": ["Island", "Counterspell", "Opt", "Time Warp"],
            "their_battlefield": ["Forest", "Forest", "Serra Angel"],
            "their_hand": ["Giant Growth"],
            "eval_weights": gbm_weights,
        },
    )
    names = r["features"]
    me, them = (dict(zip(names, row)) for row in r["table"])
    # TEMPO features:
    # mana = 3 + 1 land in hand -> mana_next = 4
    assert me["mana_next"] == 4.0
    # Grizzly Bears (2 power) can attack; Wall of Omens (0 power, defender) cannot -> attack_power_next = 2
    assert me["attack_power_next"] == 2.0
    assert them["attack_power_next"] == 4.0  # Serra Angel
    # Hand nonlands: Counterspell (MV 2 <= 4), Opt (MV 1 <= 4), Time Warp (MV 5 > 4) -> castable_next = 2
    assert me["castable_next"] == 2.0
    # turns_soon: active player turns_to_next=2 -> 0.5; opponent turns_to_next=1 -> 1.0
    assert me["turns_soon"] == pytest.approx(0.5)
    assert them["turns_soon"] == pytest.approx(1.0)
    # INTERACTION features:
    assert me["untapped_mana"] == 3.0
    assert me["instants_in_hand"] == 2.0  # Counterspell + Opt
    assert them["untapped_mana"] == 2.0
    assert them["instants_in_hand"] == 1.0  # Giant Growth
    # Backward compatibility with existing position-gbm.json: probabilities valid and sum to 1!
    p = r["probabilities"]
    assert len(p) == 2 and sum(p) == pytest.approx(1.0) and all(0.0 < v < 1.0 for v in p)


def test_leader_uses_learned_eval_and_survival_tie_breaker(forge_worker):
    # Opponent 2 has 60 life + 2 Serra Angels + 6 lands; Opponent 1 has 5 life + 1 Forest.
    # With a LearnedEval loaded (even a custom weight emphasizing life), leader() picks Opponent 2!
    custom_weights = {"features": ["life"], "mean": [20], "scale": [10], "weights": [1.0]}
    r = _probe(
        forge_worker,
        dict(
            _BASE,
            decision="leader",
            opponents=2,
            their_lives=[5, 60],
            their_battlefields=[["Forest"], ["Serra Angel", "Serra Angel", "Plains", "Plains", "Plains", "Plains"]],
            search={"eval_weights": custom_weights, "evaluator": "linear"},
        ),
    )
    assert r["leader"] == "Opponent 2"

    # Flip the LearnedEval weight negative on life -> proves leader() actually uses LearnedEval, not GameStateEvaluator!
    flipped_weights = {"features": ["life"], "mean": [20], "scale": [10], "weights": [-1.0]}
    r_flip = _probe(
        forge_worker,
        dict(
            _BASE,
            decision="leader",
            opponents=2,
            their_lives=[5, 60],
            their_battlefields=[["Forest"], ["Serra Angel", "Serra Angel", "Plains", "Plains", "Plains", "Plains"]],
            search={"eval_weights": flipped_weights, "evaluator": "linear"},
        ),
    )
    assert r_flip["leader"] == "Opponent"

    # Anti-kingmaking survivability tie-breaker:
    # 1. Competitive win_prob (>= 0.10): untouched!
    u_comp = _probe(forge_worker, dict(_BASE, decision="survival_tie_breaker", my_life=30, win_prob=0.25))["utility"]
    assert u_comp == pytest.approx(0.25)
    # 2. Near-zero win_prob (0.001): healthy board beats near-dead empty board, and both stay > 0.001 and < 0.02!
    u_healthy = _probe(
        forge_worker,
        dict(_BASE, decision="survival_tie_breaker", my_life=35, battlefield=["Island"] * 8, hand=["Opt"] * 4, win_prob=0.001),
    )["utility"]
    u_desperate = _probe(
        forge_worker,
        dict(_BASE, decision="survival_tie_breaker", my_life=2, battlefield=[], hand=[], win_prob=0.001),
    )["utility"]
    assert 0.001 < u_desperate < u_healthy < 0.01
    # 3. Strictly monotone in win_prob even near zero:
    u_slightly_better = _probe(
        forge_worker,
        dict(_BASE, decision="survival_tie_breaker", my_life=2, battlefield=[], hand=[], win_prob=0.01),
    )["utility"]
    assert u_slightly_better > u_healthy
