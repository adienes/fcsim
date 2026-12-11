"""Tests for the MTG Forge + LLM hybrid simulator modules (no live LLM calls)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.agents import Budget, BudgetExceeded, Reply
from fcsim.cli import parser
from fcsim.forge.agent import SeatAgent, build_system_prompt, format_decision_prompt
from fcsim.forge.pod import resolve_llm_seats
from fcsim.forge.report import aggregate_forge, render_against, render_report, wilson_ci


class ScriptedRunner:
    backend = "test"
    model = "scripted"

    def __init__(self, answers: list[dict | Exception]):
        self.budget = Budget(max_calls=100, max_cost_usd=None)
        self._answers = list(answers)
        self.prompts: list[str] = []

    def ask(self, system: str, prompt: str, *, schema=None, tools=None) -> Reply:
        self.prompts.append(prompt)
        nxt = self._answers.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return Reply(data=nxt, text=json.dumps(nxt), cost_usd=0.01, seconds=0.25, model="scripted")


def test_resolve_llm_seats():
    names = ["Gandalf", "Anhelo", "Rakdos", "Zurzoth"]
    assert resolve_llm_seats("none", names) == set()
    assert resolve_llm_seats("ai", names) == set()
    assert resolve_llm_seats("all", names) == {0, 1, 2, 3}
    assert resolve_llm_seats("0", names) == {0}
    assert resolve_llm_seats("0,2", names) == {0, 2}
    assert resolve_llm_seats("gandalf,zurz", names) == {0, 3}
    with pytest.raises(ValueError):
        resolve_llm_seats("9", names)
    with pytest.raises(ValueError):
        resolve_llm_seats("nonexistent", names)


def test_seat_agent_decisions_and_budget_fallback(tmp_path: Path):
    runner = ScriptedRunner([
        {"keep": True, "why": "Three lands and Sol Ring."},
        {"action": "play", "index": 0, "why": "Play Island for turn."},
        BudgetExceeded("limit hit"),
    ])
    log_path = tmp_path / "decisions.jsonl"
    agent = SeatAgent(
        seat_index=0,
        name="Gandalf",
        runner=runner,
        system_prompt=build_system_prompt("Gandalf", ["Gandalf, Party Guest"]),
        decisions_log=log_path,
    )
    sample_state = {
        "round": 1,
        "turn": 1,
        "phase": "MAIN1",
        "active_player": "Gandalf",
        "viewer": "Gandalf",
        "is_your_turn": True,
        "players": [
            {"name": "Gandalf", "life": 40, "alive": True, "hand_count": 7, "lands_untapped": 0, "lands_total": 0, "battlefield": [], "command_zone": []},
            {"name": "Rakdos", "life": 40, "alive": True, "hand_count": 7, "lands_untapped": 0, "lands_total": 0, "battlefield": [], "command_zone": []},
        ],
        "hand": [{"id": 1, "name": "Island", "mana_cost": "", "types": "Basic Land — Island", "oracle_text": ""}],
        "stack": [],
        "recent_log": [],
    }
    r1 = agent.decide({"decision": "mulligan", "state": sample_state, "cards_to_bottom_if_keep": 0, "first_player": "Gandalf"})
    assert r1["keep"] is True

    r2 = agent.decide({
        "decision": "choose_action",
        "state": sample_state,
        "is_my_main": True,
        "options": [{"index": 0, "kind": "play_land", "card": "Island", "mana_cost": "no cost", "zone": "Hand", "description": "Play Island"}],
    })
    assert r2["action"] == "play" and r2["index"] == 0

    # Budget exceeded falls back cleanly to Forge AI and stays in fallback mode
    r3 = agent.decide({"decision": "declare_attackers", "state": sample_state, "attackers": [], "defenders": []})
    assert r3 == {"fallback_ai": True}
    assert agent.budget_exhausted is True
    assert agent.calls == 2
    assert agent.fallbacks == 1
    assert len(log_path.read_text(encoding="utf-8").splitlines()) == 2


def test_format_decision_prompt_includes_options():
    frame = {
        "decision": "choose_modes",
        "source": "Akroma's Will",
        "min": 1,
        "max": 2,
        "modes": [{"index": 0, "description": "Flying, vigilance, double strike"}, {"index": 1, "description": "Lifelink, indestructible, protection"}],
        "state": {
            "round": 6, "turn": 22, "phase": "COMBAT_BEGIN", "active_player": "Gandalf", "viewer": "Gandalf",
            "is_your_turn": True,
            "players": [{
                "name": "Gandalf", "life": 35, "alive": True, "hand_count": 3, "lands_untapped": 2, "lands_total": 6,
                "command_zone": [],
                "battlefield": [
                    {"id": 10, "name": "Gogo, Master of Mimicry", "types": "Legendary Creature — Wizard", "power": 2, "toughness": 4, "equipped_by": ["Wizard's Staff"]},
                    {"id": 11, "name": "Wizard's Staff", "types": "Artifact — Equipment", "attached_to": "Gogo, Master of Mimicry", "attached_to_id": 10},
                ],
            }],
            "hand": [], "stack": [], "recent_log": [],
        },
    }
    prompt = format_decision_prompt(frame)
    assert "Akroma's Will" in prompt
    assert "[0] Flying, vigilance, double strike" in prompt
    assert "[1] Lifelink, indestructible, protection" in prompt
    assert "equipped: Wizard's Staff" in prompt
    assert "attached to Gogo, Master of Mimicry" in prompt


def test_aggregate_and_render_report(tmp_path: Path):
    batch_a = tmp_path / "batch_a"
    (batch_a / "games" / "game-001").mkdir(parents=True)
    (batch_a / "games" / "game-002").mkdir(parents=True)
    g1 = {
        "kind": "game_result",
        "winner": "Gandalf",
        "is_draw": False,
        "win_condition": "AllOpponentsLost",
        "elapsed_ms": 5000,
        "llm": {"calls": 18, "estimated_cost_usd": 0.42},
        "stats": {
            "rounds": 8,
            "seats": [
                {
                    "name": "Gandalf", "mode": "llm", "turns": 8, "spells_cast": 12, "commander_casts": 2,
                    "lands_played": 7, "eliminated_round": 0, "cards_seen": ["Sol Ring", "Will of the Jeskai"],
                    "cards_played": ["Sol Ring", "Will of the Jeskai"], "nonlands_in_hand_at_end": [],
                    "llm_calls": 18, "auto_passes": 140, "ai_fallbacks": 0,
                },
                {
                    "name": "Rakdos", "mode": "ai", "turns": 7, "spells_cast": 8, "commander_casts": 1,
                    "lands_played": 6, "eliminated_round": 8, "cards_seen": ["Signet"],
                    "cards_played": ["Signet"], "nonlands_in_hand_at_end": [],
                },
            ],
        },
    }
    g2 = {
        "kind": "game_result",
        "winner": "Rakdos",
        "is_draw": False,
        "win_condition": "AllOpponentsLost",
        "elapsed_ms": 4000,
        "llm": {"calls": 12, "estimated_cost_usd": 0.28},
        "stats": {
            "rounds": 7,
            "seats": [
                {
                    "name": "Gandalf", "mode": "llm", "turns": 7, "spells_cast": 6, "commander_casts": 1,
                    "lands_played": 5, "eliminated_round": 7, "cards_seen": ["Sol Ring", "Great Train Heist"],
                    "cards_played": ["Sol Ring"], "nonlands_in_hand_at_end": ["Great Train Heist"],
                    "llm_calls": 12, "auto_passes": 110, "ai_fallbacks": 0,
                },
                {
                    "name": "Rakdos", "mode": "ai", "turns": 7, "spells_cast": 11, "commander_casts": 1,
                    "lands_played": 7, "eliminated_round": 0, "cards_seen": ["Signet"],
                    "cards_played": ["Signet"], "nonlands_in_hand_at_end": [],
                },
            ],
        },
    }
    (batch_a / "games" / "game-001" / "result.json").write_text(json.dumps(g1), encoding="utf-8")
    (batch_a / "games" / "game-002" / "result.json").write_text(json.dumps(g2), encoding="utf-8")

    summary = aggregate_forge([batch_a])
    assert summary["games"] == 2
    assert summary["decks"]["Gandalf"]["wins"] == 1
    assert summary["decks"]["Gandalf"]["win_rate"] == 0.5
    assert summary["llm_calls"] == 30
    lo, hi = wilson_ci(1, 2)
    assert 0.0 < lo < 0.5 < hi < 1.0

    rendered = render_report(summary, deck="gandalf")
    assert "FORGE SIM REPORT" in rendered
    assert "Sol Ring" in rendered
    assert "FORGE A/B COMPARISON" in render_against(summary, summary)


def test_cli_parses_forge_subcommands():
    p = parser()
    a1 = p.parse_args(["forge", "setup", "--rebuild"])
    assert a1.command == "forge" and a1.forge_action == "setup" and a1.rebuild is True

    a2 = p.parse_args(["forge", "pod", "d1.txt", "d2.txt", "--games", "10", "--workers", "4", "--llm", "0"])
    assert a2.games == 10 and a2.workers == 4 and a2.llm == "0"

    a3 = p.parse_args(["forge", "report", "games/batch1", "--deck", "gandalf"])
    assert a3.deck == "gandalf"


def test_format_choose_number_and_type_entity():
    base_state = {
        "round": 5, "turn": 17, "phase": "UPKEEP", "active_player": "Vohar", "viewer": "Vohar",
        "is_your_turn": True, "players": [], "hand": [], "stack": [], "recent_log": [],
    }
    num_prompt = format_decision_prompt({
        "decision": "choose_number",
        "source": "Blue Sun's Zenith",
        "title": "Choose X",
        "min": 0,
        "max": 95,
        "description": "Target player draws X cards. Shuffle Blue Sun's Zenith into its owner's library.",
        "oracle_text": "Target player draws X cards.",
        "state": base_state,
    })
    assert "Blue Sun's Zenith" in num_prompt
    assert "integer from 0 to 95" in num_prompt

    type_prompt = format_decision_prompt({
        "decision": "choose_entity",
        "source": "Raise the Palisade",
        "title": "Choose a creature type",
        "optional": False,
        "options": [{"index": 0, "kind": "type", "name": "Wizard"}, {"index": 1, "kind": "type", "name": "Spirit"}],
        "state": base_state,
    })
    assert "[0] Wizard" in type_prompt
    assert "[1] Spirit" in type_prompt
    assert "None's None" not in type_prompt
