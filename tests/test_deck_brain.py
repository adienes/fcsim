"""Unit, BridgeProbe, and live 4-player Commander tests for Compiled DeckBrain."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.agents import FakeRunner
from fcsim.cards import Card, CardDatabase, Deck, Face
from fcsim.cli import parser
from fcsim.forge import ForgeError, ForgeWorker
from fcsim.forge.brain import (
    BRAIN_SCHEMA_VERSION,
    compile_brain,
    deck_card_catalog,
    load_brain,
    parse_brain_overrides,
    summarize_telemetry,
    validate_brain,
)


def _make_card(name: str, mana_cost: str = "{1}{U}", mv: float = 2.0, type_line: str = "Instant", text: str = "") -> Card:
    return Card(
        oracle_id=f"oid-{name}",
        name=name,
        layout="normal",
        mana_cost=mana_cost,
        mana_value=mv,
        type_line=type_line,
        color_identity=("U", "R", "W"),
        keywords=(),
        produced_mana=(),
        legality="legal",
        game_changer=False,
        faces=(Face(name=name, mana_cost=mana_cost, type_line=type_line, oracle_text=text),),
    )


def _mini_deck() -> Deck:
    cmd = _make_card("Gandalf, Party Guest", "{1}{U}{R}{W}", 4.0, "Legendary Creature — Avatar Wizard", "Free spell.")
    cards = [
        (_make_card("Sol Ring", "{1}", 1.0, "Artifact", "{T}: Add {C}{C}."), 1),
        (_make_card("Gifts Ungiven", "{3}{U}", 4.0, "Instant", "Search for four cards."), 1),
        (_make_card("Surge to Victory", "{4}{R}{R}", 6.0, "Sorcery", "Exile target instant or sorcery."), 1),
        (_make_card("Savage Beating", "{3}{R}{R}", 5.0, "Instant", "Extra combat."), 1),
        (_make_card("Mizzix's Mastery", "{3}{R}", 4.0, "Sorcery", "Copy from graveyard."), 1),
        (_make_card("Time Warp", "{3}{U}{U}", 5.0, "Sorcery", "Take an extra turn."), 1),
        (_make_card("Cyclonic Rift", "{1}{U}", 2.0, "Instant", "Overload {6}{U}."), 1),
        (_make_card("Urza's Ruinous Blast", "{4}{W}", 5.0, "Legendary Sorcery", "Exile nonlegendary."), 1),
        (_make_card("Lórien Revealed", "{3}{U}{U}", 5.0, "Sorcery", "Draw three cards."), 1),
        (_make_card("Island", "", 0.0, "Basic Land — Island", ""), 10),
    ]
    return Deck(commanders=[cmd], cards=cards, unknown=[])


def _mini_brain() -> dict:
    return {
        "schema_version": BRAIN_SCHEMA_VERSION,
        "deck_name": "Gandalf, Party Guest",
        "commanders": ["Gandalf, Party Guest"],
        "notes": "Test brain",
        "mulligan": {
            "min_lands": 2,
            "max_lands": 5,
            "min_colors": 1,
            "required_colors": ["u"],
            "keep_score": 1.5,
            "ramp_cards": ["Sol Ring"],
            "early_plays": ["Lorien Revealed"],
            "engine_cards": ["Gifts Ungiven"],
            "avoid_in_opener": ["Surge to Victory", "Savage Beating"],
            "bottom_priority": ["Surge to Victory", "Savage Beating"],
            "keep_priority": ["Sol Ring", "Gifts Ungiven"],
        },
        "tutors": [
            {
                "name": "gifts_surge",
                "source": "Gifts Ungiven",
                "when": [{"op": "not_in_hand", "card": "Surge to Victory"}],
                "gifts_pile": ["Surge to Victory", "Savage Beating", "Mizzix's Mastery", "Time Warp"],
                "targets": ["Time Warp", "Cyclonic Rift"],
            }
        ],
        "synergy_weights": [
            {"card": "Gandalf, Party Guest", "zone": "battlefield", "base": 0.2, "target_bonus": 200},
            {
                "card": "Savage Beating",
                "zone": "graveyard",
                "base": 0.15,
                "target_bonus": 250,
                "when": [{"op": "commander_out", "value": True}],
            },
        ],
        "timing_guards": {
            "hold_for_opponent_turn": [
                {"card": "Cyclonic Rift", "allow_if_lethal": True, "allow_if_stack_threat": True}
            ],
            "sweeper_restraint": [
                {"card": "Urza's Ruinous Blast", "min_opp_creatures": 2, "max_own_advantage": 1, "nonlegendary_only": True}
            ],
        },
        "priority_whitelist": ["Gifts Ungiven", "Mizzix's Mastery", "Surge to Victory", "Savage Beating"],
        "combo_loops": [],
    }


# ---- Python Unit Tests (no Forge JVM required) ---------------------------------------------------


def test_validate_brain_accepts_valid_and_canonicalizes_accents():
    deck = _mini_deck()
    cleaned = validate_brain(_mini_brain(), deck=deck)
    assert cleaned["mulligan"]["required_colors"] == ["U"]
    assert cleaned["mulligan"]["early_plays"] == ["Lórien Revealed"]
    assert cleaned["tutors"][0]["gifts_pile"] == [
        "Surge to Victory", "Savage Beating", "Mizzix's Mastery", "Time Warp",
    ]


def test_validate_brain_rejects_unknown_cards_and_bad_schema():
    deck = _mini_deck()

    bad_card = _mini_brain()
    bad_card["priority_whitelist"].append("Black Lotus")
    with pytest.raises(ValueError, match="Black Lotus"):
        validate_brain(bad_card, deck=deck)

    bad_op = _mini_brain()
    bad_op["tutors"][0]["when"] = [{"op": "eval_arbitrary_code", "value": 1}]
    with pytest.raises(ValueError, match="unknown condition op"):
        validate_brain(bad_op, deck=deck)

    bad_pile = _mini_brain()
    bad_pile["tutors"][0]["gifts_pile"] = ["Time Warp", "Time Warp"]
    with pytest.raises(ValueError, match="distinct names"):
        validate_brain(bad_pile, deck=deck)

    bad_ver = _mini_brain()
    bad_ver["schema_version"] = 99
    with pytest.raises(ValueError, match="schema_version"):
        validate_brain(bad_ver, deck=deck)


def test_deck_card_catalog_summarizes_basics_and_lists_nonbasics():
    cat = deck_card_catalog(_mini_deck())
    assert "Gandalf, Party Guest" in cat
    assert "Gifts Ungiven" in cat
    assert "10x Island" in cat
    assert "### Basic Lands" in cat


def test_parse_brain_overrides_and_cli_flags(tmp_path: Path):
    brain_file = tmp_path / "b.json"
    brain_file.write_text(json.dumps(_mini_brain()), encoding="utf-8")
    parsed = parse_brain_overrides([f"0={brain_file}", f"anhelo={brain_file}"], ["Gandalf", "Anhelo"])
    assert parsed == {0: brain_file, 1: brain_file}
    with pytest.raises(ValueError):
        parse_brain_overrides(["badformat"], ["Gandalf"])
    with pytest.raises(ValueError):
        parse_brain_overrides(["9=foo.json"], ["Gandalf"])

    args_pod = parser().parse_args([
        "forge", "pod", "a.txt", "b.txt", "--pilot", "search", "--brains", "--brain", f"0={brain_file}",
    ])
    assert args_pod.brains is True and args_pod.brain == [f"0={brain_file}"]

    args_cb = parser().parse_args([
        "forge", "compile-brain", "decks/gandalf", "--out", str(brain_file), "--model", "claude-opus-5-5", "--effort", "high",
    ])
    assert args_cb.forge_action == "compile-brain" and args_cb.out == str(brain_file)


def test_summarize_telemetry_includes_brain_stats_and_cards(tmp_path: Path):
    for i, winner in enumerate(("Gandalf", "Rakdos", "Rakdos"), start=1):
        d = tmp_path / "batch" / "games" / f"game-{i:03d}"
        d.mkdir(parents=True)
        res = {
            "kind": "game_result",
            "winner": winner,
            "is_draw": False,
            "win_condition": "AllOpponentsLost",
            "elapsed_ms": 1200,
            "stats": {
                "rounds": 7,
                "seats": [
                    {
                        "name": "Gandalf", "mode": "search", "turns": 7, "spells_cast": 9,
                        "commander_casts": 1, "lands_played": 6, "eliminated_round": 0 if winner == "Gandalf" else 7,
                        "cards_seen": ["Sol Ring", "Apex of Power"], "cards_played": ["Sol Ring"],
                        "nonlands_in_hand_at_end": ["Apex of Power"],
                        "brain": {"mulligan_decisions": 1, "tutor_rules_fired": 2, "timing_guards_fired": 3},
                    },
                    {
                        "name": "Rakdos", "mode": "ai", "turns": 7, "spells_cast": 10,
                        "commander_casts": 1, "lands_played": 6, "eliminated_round": 7 if winner == "Gandalf" else 0,
                        "cards_seen": ["Swamp"], "cards_played": ["Swamp"], "nonlands_in_hand_at_end": [],
                    },
                ],
            },
        }
        (d / "result.json").write_text(json.dumps(res), encoding="utf-8")

    summary = summarize_telemetry(tmp_path / "batch", deck_name="Gandalf")
    assert "33.3%" in summary
    assert "tutor_rules_fired=6" in summary
    assert "timing_guards_fired=9" in summary
    assert "Apex of Power" in summary


def test_compile_brain_self_repairs_invalid_card_on_retry(tmp_path: Path, monkeypatch):
    # Create a tiny deck project
    proj = tmp_path / "gandalf"
    proj.mkdir()
    (proj / "deck.toml").write_text('schema = 1\nid = "gandalf"\nname = "Gandalf"\ncommanders = ["Gandalf, Party Guest"]\n', encoding="utf-8")
    (proj / "current.txt").write_text("1 Sol Ring\n\n1 Gandalf, Party Guest\n", encoding="utf-8")
    (proj / "primer.md").write_text("Cast free spells off Gandalf.", encoding="utf-8")

    deck = _mini_deck()
    monkeypatch.setattr("fcsim.forge.brain.resolve", lambda dl, db, online=True: deck)

    bad = _mini_brain()
    bad["priority_whitelist"].append("Hallucinated Mox")
    good = _mini_brain()
    runner = FakeRunner([bad, good])

    out_path = tmp_path / "out_brain.json"
    compiled, saved, reply = compile_brain(proj, CardDatabase(), runner=runner, out_path=out_path, online=False)
    assert saved == out_path and out_path.is_file()
    assert len(runner.asked) == 2
    assert "Hallucinated Mox" in runner.asked[1]["prompt"]
    assert compiled["mulligan"]["early_plays"] == ["Lórien Revealed"]
    assert load_brain(out_path, deck=deck)["deck_name"] == "Gandalf, Party Guest"


# ---- BridgeProbe & Live ForgeWorker Tests --------------------------------------------------------


@pytest.fixture(scope="module")
def forge_worker():
    try:
        worker = ForgeWorker()
        worker.start()
    except ForgeError as exc:
        pytest.skip(f"Forge runtime unavailable: {exc}")
    yield worker
    worker.close()


_SEARCH = {"probe": "search_play", "search": {"candidates": 6, "rollouts": 2, "evaluator": "forge", "margin": 0.0}}


def _probe(worker: ForgeWorker, cmd: dict) -> dict:
    return worker.probe(cmd, lambda frame: {"fallback_ai": True})["result"]


def test_bridge_deck_brain_mulligan_rubric_keeps_mulls_and_bottoms(forge_worker):
    brain = {
        "schema_version": 1,
        "deck_name": "Gandalf",
        "mulligan": {
            "min_lands": 2,
            "max_lands": 5,
            "min_colors": 2,
            "required_colors": ["U"],
            "keep_score": 2.0,
            "ramp_cards": ["Sol Ring", "Arcane Signet"],
            "early_plays": ["Ponder", "Brainstorm", "Balmor, Battlemage Captain"],
            "engine_cards": ["Harmonic Prodigy", "Gifts Ungiven"],
            "avoid_in_opener": ["Apex of Power", "Surge to Victory", "Savage Beating"],
            "bottom_priority": ["Apex of Power", "Surge to Victory", "Savage Beating"],
            "keep_priority": ["Sol Ring", "Gifts Ungiven"],
        },
    }
    lib = ["Island"] * 12

    # 1-land hand -> deterministic mulligan without 3-turn rollouts
    r_mull = _probe(forge_worker, {
        **_SEARCH, "decision": "mulligan", "brain": brain, "library": lib,
        "hand": ["Island", "Sol Ring", "Ponder", "Apex of Power", "Surge to Victory", "Time Warp", "Savage Beating"],
    })
    assert r_mull["keep"] is False
    assert r_mull["source"] == "brain"
    assert r_mull["stats"]["mulligan_turns_played"] == 0
    assert r_mull["brain"]["mulligan_decisions"] == 1 and r_mull["brain"]["mulligan_mulls"] == 1

    # 3-land 2-color hand with Sol Ring + Ponder -> keep
    r_keep = _probe(forge_worker, {
        **_SEARCH, "decision": "mulligan", "brain": brain, "library": lib,
        "hand": ["Island", "Mountain", "Plains", "Sol Ring", "Ponder", "Harmonic Prodigy", "Time Warp"],
    })
    assert r_keep["keep"] is True
    assert r_keep["source"] == "brain"
    assert r_keep["brain"]["mulligan_keeps"] == 1

    # Bottoming 2 cards -> bottoms Apex of Power & Surge to Victory, never lands or Sol Ring
    r_bot = _probe(forge_worker, {
        **_SEARCH, "decision": "bottom", "bottom": 2, "brain": brain, "library": lib,
        "hand": ["Island", "Mountain", "Plains", "Sol Ring", "Ponder", "Apex of Power", "Surge to Victory"],
    })
    assert set(r_bot["bottomed"]) == {"Apex of Power", "Surge to Victory"}
    assert r_bot["brain"]["mulligan_bottoms"] == 1


def test_bridge_deck_brain_gifts_ungiven_fetches_exact_combo_pile(forge_worker):
    brain = {
        "schema_version": 1,
        "deck_name": "Gandalf",
        "tutors": [
            {
                "name": "gifts_surge_pile",
                "source": "Gifts Ungiven",
                "when": [{"op": "not_in_hand", "card": "Surge to Victory"}],
                "gifts_pile": ["Surge to Victory", "Savage Beating", "Mizzix's Mastery", "Time Warp"],
                "targets": ["Temporal Manipulation"],
            }
        ],
    }
    library = [
        "Island", "Plains", "Mountain", "Ponder", "Preordain", "Brainstorm", "Sol Ring",
        "Arcane Signet", "Cyclonic Rift", "Swan Song",
        "Surge to Victory", "Savage Beating", "Mizzix's Mastery", "Time Warp",
        "Temporal Manipulation", "Apex of Power",
    ]
    r = _probe(forge_worker, {
        **_SEARCH, "decision": "tutor", "cast": "Gifts Ungiven", "brain": brain,
        "hand": ["Gifts Ungiven"], "library": library, "their_library": ["Forest"] * 8,
    })
    # Gifts Ungiven reveals 4 distinct cards; opponent puts 2 in graveyard and 2 in hand.
    fetched = (set(r["hand"]) | set(r["graveyard"])) - {"Gifts Ungiven"}
    assert fetched == {"Surge to Victory", "Savage Beating", "Mizzix's Mastery", "Time Warp"}
    assert len(r["hand"]) == 2
    assert r["brain"]["tutor_rules_fired"] == 4

    # Verify the real Opus-compiled gandalf.example.json also fetches the exact 4-card combo pile!
    example_brain_path = Path(__file__).resolve().parents[1] / "forge-bridge" / "brains" / "gandalf.example.json"
    if example_brain_path.is_file():
        real_brain = json.loads(example_brain_path.read_text(encoding="utf-8"))
        r2 = _probe(forge_worker, {
            **_SEARCH, "decision": "tutor", "cast": "Gifts Ungiven", "brain": real_brain,
            "hand": ["Gifts Ungiven"], "library": library, "their_library": ["Forest"] * 8,
        })
        fetched2 = (set(r2["hand"]) | set(r2["graveyard"])) - {"Gifts Ungiven"}
        assert fetched2 == {"Surge to Victory", "Savage Beating", "Mizzix's Mastery", "Time Warp"}
        assert r2["brain"]["tutor_rules_fired"] == 4


def test_bridge_deck_brain_timing_guards_hold_cyclonic_rift_and_sweepers(forge_worker):
    brain = {
        "schema_version": 1,
        "deck_name": "Control",
        "timing_guards": {
            "hold_for_opponent_turn": [
                {"card": "Cyclonic Rift", "allow_if_lethal": True, "allow_if_stack_threat": True},
                {"card": "Swan Song", "allow_if_stack_threat": True},
            ],
            "sweeper_restraint": [
                {"card": "Wrath of God", "min_opp_creatures": 2, "max_own_advantage": 1, "ignore_if_life_le": 15},
            ],
        },
    }
    # Own Main 1, empty stack, 7 Islands, opponent has 2 Bears at 40 life -> HOLD Cyclonic Rift!
    r_hold = _probe(forge_worker, {
        **_SEARCH, "decision": "priority", "phase": "MAIN1", "brain": brain,
        "battlefield": ["Island"] * 7, "hand": ["Cyclonic Rift"], "library": ["Island"] * 8,
        "their_battlefield": ["Grizzly Bears", "Grizzly Bears"], "their_life": 40, "their_library": ["Forest"] * 8,
    })
    assert r_hold["play"] == "pass"
    assert r_hold["brain"]["timing_guards_fired"] >= 1

    # Opponent's End Step -> guard does NOT fire; Cyclonic Rift is allowed!
    r_opp = _probe(forge_worker, {
        **_SEARCH, "decision": "priority", "phase": "END_OF_TURN", "their_turn": True, "brain": brain,
        "battlefield": ["Island"] * 7, "hand": ["Cyclonic Rift"], "library": ["Island"] * 8,
        "their_battlefield": ["Grizzly Bears", "Grizzly Bears"], "their_life": 40, "their_library": ["Forest"] * 8,
    })
    assert r_opp["brain"]["timing_guards_fired"] == 0
    assert any("Cyclonic Rift" in lb for lb in r_opp.get("labels", [])) or r_opp["play"] == "Cyclonic Rift"

    # Own Main 1 with opponent spell on stack -> Swan Song is allowed!
    r_stack = _probe(forge_worker, {
        **_SEARCH, "decision": "priority", "phase": "MAIN1", "stack_spell": "Lightning Bolt", "brain": brain,
        "battlefield": ["Island"] * 2, "hand": ["Swan Song"], "library": ["Island"] * 8,
        "their_library": ["Mountain"] * 8,
    })
    assert r_stack["brain"]["timing_guards_fired"] == 0

    # Sweeper restraint: we have 3 Bears, opponent has 1 Elf at 40 life -> hold Wrath of God!
    r_sweep = _probe(forge_worker, {
        **_SEARCH, "decision": "priority", "phase": "MAIN1", "brain": brain,
        "battlefield": ["Plains"] * 4 + ["Grizzly Bears"] * 3, "hand": ["Wrath of God"], "library": ["Plains"] * 8,
        "their_battlefield": ["Llanowar Elves"], "my_life": 40, "their_life": 40, "their_library": ["Forest"] * 8,
    })
    assert r_sweep["play"] == "pass"
    assert r_sweep["brain"]["sweeper_guards_fired"] >= 1


def test_bridge_deck_brain_priority_whitelist_and_synergy_weights(forge_worker):
    brain = {
        "schema_version": 1,
        "deck_name": "Gandalf",
        "priority_whitelist": ["Mizzix's Mastery"],
        "synergy_weights": [
            {"card": "Savage Beating", "zone": "graveyard", "base": 0.25, "target_bonus": 400},
        ],
    }
    # Mizzix's Mastery is AI:RemoveDeck:All so Forge AI never approves it; priority_whitelist promotes it
    # ahead of cantrips/lands under a tight candidate cap (4). With targets=1, Apex of Power (10mv, score 350)
    # would normally beat Savage Beating (5mv, score 200), but synergy_weights (+400 -> 600) ranks Savage Beating #1!
    r = _probe(forge_worker, {
        "probe": "search_play",
        "search": {"candidates": 4, "rollouts": 2, "targets": 1, "evaluator": "forge", "margin": 0.0},
        "decision": "priority",
        "phase": "MAIN1",
        "brain": brain,
        "battlefield": ["Mountain"] * 4 + ["Island"] * 4 + ["Grizzly Bears"],
        "hand": ["Mizzix's Mastery", "Ponder", "Preordain", "Brainstorm", "Island"],
        "graveyard": ["Savage Beating", "Apex of Power", "Opt"],
        "library": ["Island"] * 8,
        "their_library": ["Forest"] * 8,
    })
    assert r["brain"]["whitelist_promotions"] >= 1
    assert r["brain"]["synergy_evals"] >= 1
    assert any("Mizzix's Mastery" in lb and "Savage Beating" in lb for lb in r.get("labels", [])), r.get("labels")


def test_bridge_deck_brain_combo_loop_basalt_gadgeteer_generates_mana(forge_worker):
    brain = {
        "schema_version": 1,
        "deck_name": "Artifact Combo",
        "combo_loops": [
            {
                "name": "basalt_gadgeteer_mana",
                "requires_in_play": ["Basalt Monolith", "Forensic Gadgeteer"],
                "steps": [
                    {"card": "Basalt Monolith", "ability_contains": "add {c}{c}{c}", "is_spell": False},
                    {"card": "Basalt Monolith", "ability_contains": "untap", "is_spell": False},
                ],
                "repeat": 8,
                "float_mana": False,
                "only_my_main": True,
                "stop_at_pool_mana": 20,
            }
        ],
    }
    r = _probe(forge_worker, {
        **_SEARCH, "decision": "loop", "phase": "MAIN1", "brain": brain,
        "battlefield": ["Basalt Monolith", "Forensic Gadgeteer"],
        "library": ["Island"] * 8, "their_library": ["Forest"] * 8,
    })
    assert r["brain"]["combo_loops_started"] == 1
    assert r["brain"]["combo_loop_actions"] >= 16
    assert r["pool_mana"] >= 8


def test_bridge_deck_brain_java_rejects_card_not_in_deck(forge_worker):
    bad_brain = {"schema_version": 1, "deck_name": "Bad", "priority_whitelist": ["Black Lotus"]}
    seats = [
        {"name": "A", "mode": "search", "commanders": ["Talrand, Sky Summoner"],
         "main": [{"name": "Island", "qty": 99}], "brain": bad_brain},
        {"name": "B", "mode": "ai", "commanders": ["Baral, Chief of Compliance"],
         "main": [{"name": "Island", "qty": 99}]},
    ]
    with pytest.raises(ForgeError, match="Black Lotus"):
        forge_worker.run_game(game_id="bad-brain", seed=1, seats=seats, max_rounds=2, include_log=False)


def test_bridge_live_4p_commander_game_with_deck_brain(forge_worker):
    example_brain_path = Path(__file__).resolve().parents[1] / "forge-bridge" / "brains" / "gandalf.example.json"
    gandalf_list = Path("/Users/andy/Documents/code/fcsim/decks/gandalf/current.txt")
    if example_brain_path.is_file() and gandalf_list.is_file():
        from fcsim.cards import read_decklist

        dl = read_decklist(gandalf_list)
        gandalf_seat = {
            "name": "Gandalf",
            "mode": "search",
            "scope": "tactical",
            "commanders": [e.name for e in dl.commanders],
            "main": [{"name": e.name, "qty": e.count} for e in dl.main],
            "brain": json.loads(example_brain_path.read_text(encoding="utf-8")),
        }
    else:
        gandalf_seat = {
            "name": "Gandalf",
            "mode": "search",
            "scope": "tactical",
            "commanders": ["Gandalf, Party Guest"],
            "main": [
                {"name": "Island", "qty": 30},
                {"name": "Mountain", "qty": 25},
                {"name": "Plains", "qty": 25},
                {"name": "Sol Ring", "qty": 1},
                {"name": "Gifts Ungiven", "qty": 1},
                {"name": "Surge to Victory", "qty": 1},
                {"name": "Savage Beating", "qty": 1},
                {"name": "Mizzix's Mastery", "qty": 1},
                {"name": "Time Warp", "qty": 1},
                {"name": "Cyclonic Rift", "qty": 1},
                {"name": "Urza's Ruinous Blast", "qty": 1},
                {"name": "Lórien Revealed", "qty": 1},
                {"name": "Ponder", "qty": 1},
                {"name": "Preordain", "qty": 1},
                {"name": "Brainstorm", "qty": 1},
                {"name": "Arcane Signet", "qty": 1},
                {"name": "Balmor, Battlemage Captain", "qty": 1},
                {"name": "Harmonic Prodigy", "qty": 1},
                {"name": "Swan Song", "qty": 1},
                {"name": "Delay", "qty": 1},
                {"name": "Narset's Reversal", "qty": 1},
                {"name": "Akroma's Will", "qty": 1},
            ],
            "brain": _mini_brain(),
        }

    def simple_opp(name: str, cmd: str, land: str, creature: str) -> dict:
        return {
            "name": name,
            "mode": "ai",
            "scope": "tactical",
            "commanders": [cmd],
            "main": [{"name": land, "qty": 60}, {"name": creature, "qty": 39}],
        }

    seats = [
        gandalf_seat,
        simple_opp("Talrand", "Talrand, Sky Summoner", "Island", "Wind Drake"),
        simple_opp("Baral", "Baral, Chief of Compliance", "Island", "Air Elemental"),
        simple_opp("Krenko", "Krenko, Mob Boss", "Mountain", "Hill Giant"),
    ]
    res = forge_worker.run_game(
        game_id="live-4p-brain",
        seed=42,
        seats=seats,
        max_rounds=5,
        timeout_seconds=120,
        include_log=False,
        search={"candidates": 4, "rollouts": 2, "evaluator": "forge", "margin": 0.001, "z": 0.0, "max_searches_per_turn": 8},
    )
    assert "error" not in res, res.get("error")
    g_stats = next(s for s in res["stats"]["seats"] if s["name"] == "Gandalf")
    assert g_stats["mode"] == "search"
    assert "brain" in g_stats
    brain_stats = g_stats["brain"]
    assert brain_stats["mulligan_decisions"] >= 1
    assert g_stats["search"]["mulligan_turns_played"] == 0
    for key in ("mulligan_decisions", "tutor_rules_fired", "timing_guards_fired", "synergy_evals"):
        assert key in brain_stats and brain_stats[key] >= 0
