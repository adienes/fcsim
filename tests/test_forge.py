"""Tests for the MTG Forge + LLM hybrid simulator modules (no live LLM calls)."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import pytest

from fcsim.agents import Budget, BudgetExceeded, LimitReached, Reply, RunnerError
from fcsim.cli import parser
from fcsim.forge.agent import (
    DECISIONS,
    RandomPilot,
    SeatAgent,
    answer_schema,
    build_system_prompt,
    check_answer,
    format_decision_prompt,
)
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


_STATE = {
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


def _frame(decision: str, labels: list[str], lo: int = 1, hi: int = 1, **extra) -> dict:
    return {"decision": decision, "source": extra.pop("source", ""), "title": extra.pop("title", decision), "state": _STATE,
            "options": [{"index": i, "label": label} for i, label in enumerate(labels)], "min": lo, "max": hi, **extra}


_MULLIGAN = _frame("mulligan", ["Keep this hand", "Mulligan: shuffle this hand into your library and draw a new one"])
_ATTACK = {
    "decision": "declare_attackers", "source": "", "title": "Declare attackers", "state": _STATE, "min": 2, "max": 2,
    "groups": [{"group": 0, "label": "Grizzly Bears 2/2", "id": 7}, {"group": 1, "label": "Serra Angel 4/4 [Flying]", "id": 8}],
    "options": [
        {"index": 0, "label": "Don't attack", "group": 0},
        {"index": 1, "label": "Attack Rakdos, 40 life, 0 untapped creature(s)", "group": 0, "defender_id": 2},
        {"index": 2, "label": "Don't attack", "group": 1},
        {"index": 3, "label": "Attack Rakdos, 40 life, 0 untapped creature(s)", "group": 1, "defender_id": 2},
    ],
}
_X = {"decision": "choose_number", "source": "Blue Sun's Zenith", "title": "Choose X", "state": _STATE,
      "description": "Target player draws X cards.", "number_min": 0, "number_max": 95}


def test_seat_agent_decisions_and_budget_fallback(tmp_path: Path):
    runner = ScriptedRunner([
        {"choices": [0], "why": "Three lands and Sol Ring."},
        {"choices": [0], "why": "Play Island for turn."},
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
    assert agent.decide(_MULLIGAN)["choices"] == [0]
    assert agent.decide(_frame("choose_action", ["Play Island", "Pass priority (go on to the next step)"]))["choices"] == [0]

    # Budget exceeded falls back cleanly to Forge AI and stays in fallback mode, and says why in the decisions log
    r3 = agent.decide(_ATTACK)
    assert r3["fallback_ai"] is True and r3["reason"] == "budget: limit hit"
    assert agent.budget_exhausted is True
    assert agent.calls == 2
    assert agent.fallbacks == 1
    logged = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert len(logged) == 3 and logged[2]["fallback"] == "budget: limit hit" and logged[2]["decision"] == "declare_attackers"
    assert dict(agent.fallback_reasons) == {"budget: limit hit": 1}


def test_the_decisions_log_keeps_indices_labels_and_why(tmp_path: Path):
    log_path = tmp_path / "decisions.jsonl"
    agent = SeatAgent(seat_index=1, name="Gandalf", runner=ScriptedRunner([
        {"choices": [1, 2], "why": "Both attack."},
        {"number": 7, "why": "Draw seven."},
    ]), system_prompt="", decisions_log=log_path)
    agent.decide(_ATTACK)
    agent.decide(_X)
    attack, number = (json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines())
    assert attack["decision"] == "declare_attackers" and attack["choices"] == [1, 2] and attack["why"] == "Both attack."
    assert attack["labels"] == ["Attack Rakdos, 40 life, 0 untapped creature(s)", "Don't attack"]
    assert number["number"] == 7 and number["labels"] == ["7"] and number["source"] == "Blue Sun's Zenith"
    # What was offered is kept, facts and all, so a declined option can be read back.
    assert attack["options"] == _ATTACK["options"] and attack["groups"] == _ATTACK["groups"] and number["range"] == [0, 95]


def test_a_broken_answer_is_asked_again_once_then_handed_to_forge(tmp_path: Path):
    runner = ScriptedRunner([
        {"choices": [5], "why": "No such option."},
        {"choices": [1], "why": "Mulligan."},
        {"choices": [0, 1], "why": "Two for one."},
        {"choices": [], "why": "None."},
    ])
    agent = SeatAgent(seat_index=0, name="Gandalf", runner=runner, system_prompt="", decisions_log=tmp_path / "d.jsonl")
    assert agent.decide(_MULLIGAN)["choices"] == [1]
    assert "broke a rule: choice 5 is not one of the 2 options" in runner.prompts[1]
    fell = agent.decide(_MULLIGAN)
    assert fell["fallback_ai"] is True and fell["reason"].startswith("answer broke the frame's rules twice")
    assert agent.calls == 4 and agent.fallbacks == 1


_QUOTA = ("agy failed (ERROR): Individual quota reached. Please upgrade your subscription to increase your limits. "
          "Resets in 1h2m3s.: RESOURCE_EXHAUSTED (code 429)")


def test_a_subscription_limit_stops_the_game_instead_of_handing_it_to_forge(tmp_path: Path):
    # 2026-12-12: Antigravity's quota ran out in game 11 of 20, and every decision after it went to Forge's AI unremarked.
    agent = SeatAgent(seat_index=0, name="Gandalf", runner=ScriptedRunner([RunnerError(_QUOTA)]), system_prompt="",
                      decisions_log=tmp_path / "decisions.jsonl")
    with pytest.raises(LimitReached) as raised:
        agent.decide(_MULLIGAN)
    assert raised.value.seconds == 3723 + 120
    assert agent.fallbacks == 0 and not (tmp_path / "decisions.jsonl").exists()


def test_with_wait_for_limit_the_seat_waits_for_the_reset_and_asks_again():
    slept: list[float] = []
    runner = ScriptedRunner([RunnerError(_QUOTA), {"choices": [0], "why": "Lands and a Signet."}])
    agent = SeatAgent(seat_index=0, name="Gandalf", runner=runner, system_prompt="", wait_for_limit=True, sleep=slept.append)
    assert agent.decide(_MULLIGAN)["choices"] == [0]
    assert slept == [3723 + 120] and len(runner.prompts) == 2 and agent.fallbacks == 0 and agent.calls == 1


def test_every_fallback_keeps_its_reason(tmp_path: Path):
    runner = ScriptedRunner([RunnerError("agy did not return JSON (exit 1): boom")])
    log_path = tmp_path / "decisions.jsonl"
    agent = SeatAgent(seat_index=2, name="Gandalf", runner=runner, system_prompt="", decisions_log=log_path)
    assert agent.decide(_MULLIGAN)["reason"].startswith("model error: agy did not return JSON")
    assert agent.decide({"decision": "no_such_decision", "state": {}})["reason"] == "no such decision 'no_such_decision'"
    assert agent.fallbacks == 2 and len(agent.fallback_reasons) == 2
    assert [json.loads(line)["seat"] for line in log_path.read_text(encoding="utf-8").splitlines()] == [2, 2]


def test_format_decision_prompt_includes_options():
    frame = {
        "decision": "choose_modes",
        "source": "Akroma's Will",
        "title": "Choose modes",
        "min": 1,
        "max": 2,
        "options": [{"index": 0, "label": "Flying, vigilance, double strike"}, {"index": 1, "label": "Lifelink, indestructible, protection"}],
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
    assert "DECISION: Choose modes (source: Akroma's Will)" in prompt
    assert "[0] Flying, vigilance, double strike" in prompt
    assert "[1] Lifelink, indestructible, protection" in prompt
    assert "ANSWER: `choices`, 1 to 2 option indices (each at most once)." in prompt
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


def test_the_card_table_says_how_many_turns_a_card_began_in_hand(tmp_path: Path):
    """Games that logged hands give each card its turns in hand per game seen; games before that are left out of it."""
    def game(n: int, turns_log: list[dict] | None) -> None:
        d = tmp_path / "batch" / "games" / f"game-00{n}"
        d.mkdir(parents=True)
        seat = {"name": "Gandalf", "mode": "llm", "turns": 3, "cards_seen": ["Apex of Power", "Sol Ring"],
                "cards_played": ["Sol Ring"], "nonlands_in_hand_at_end": ["Apex of Power"]}
        if turns_log is not None:
            seat["turns_log"] = turns_log
        (d / "result.json").write_text(json.dumps(
            {"kind": "game_result", "winner": "Rakdos", "stats": {"rounds": 3, "seats": [seat]}}), encoding="utf-8")

    game(1, [{"turn": 1, "hand": ["Apex of Power", "Sol Ring"]}, {"turn": 2, "hand": ["Apex of Power"]},
             {"turn": 3, "hand": ["Apex of Power"]}])
    game(2, [{"turn": 1, "hand": ["Apex of Power"]}, {"turn": 2, "hand": ["Apex of Power", "Island"]}, {"turn": 3, "hand": []}])
    game(3, None)  # from before hands were logged: seen, but no turns to count

    summary = aggregate_forge([tmp_path / "batch"])
    apex = summary["cards"]["Gandalf"]["Apex of Power"]
    assert (apex["seen"], apex["seen_logged"], apex["turns_held"]) == (3, 2, 5)
    rows = {line.split()[0]: line for line in render_report(summary, deck="gandalf").splitlines() if line.startswith("  ")}
    assert rows["Apex"].split()[-1] == "2.5"
    assert rows["Sol"].split()[-1] == "0.5"


def test_dropped_casts_are_counted_apart_from_fallbacks(tmp_path: Path):
    """A cast the bridge did not make (Gale's paid cast with no mana) is no fallback: no AI played anything."""
    d = tmp_path / "batch" / "games" / "game-001"
    d.mkdir(parents=True)
    seat = {"name": "Gandalf", "mode": "llm", "turns": 5, "cards_seen": [], "cards_played": [], "nonlands_in_hand_at_end": [],
            "ai_fallbacks": 0, "fallback_reasons": {}, "dropped_casts": {"cost unpayable: Frantic Search": 3}}
    (d / "result.json").write_text(json.dumps(
        {"kind": "game_result", "winner": "Gandalf", "stats": {"rounds": 5, "seats": [seat]}}), encoding="utf-8")
    summary = aggregate_forge([tmp_path / "batch"])
    assert summary["dropped_casts"] == {"Gandalf: cost unpayable: Frantic Search": 3}
    assert summary["fallback_reasons"] == {} and summary["ai_fallbacks"] == 0
    assert "Casts from effects the bridge did not make (3" in render_report(summary)


def test_a_game_a_limit_stopped_is_left_out_and_fallback_reasons_are_summed(tmp_path: Path):
    batch = tmp_path / "batch"
    seat = {"name": "Gandalf", "mode": "llm", "turns": 8, "llm_calls": 20, "ai_fallbacks": 3,
            "fallback_reasons": {"bridge: declareBlockers: java.lang.IllegalStateException": 1}}
    played = {"kind": "game_result", "winner": "Gandalf", "is_draw": False, "stats": {"rounds": 8, "seats": [seat]},
              "llm": {"by_seat": {"Gandalf": {"fallback_reasons": {"model error: agy did not return JSON": 2}}}}}
    stopped = {"kind": "game_result", "game_id": "game-002", "stopped": "subscription limit: " + _QUOTA, "resets_in_seconds": 3843}
    for name, result in (("game-001", played), ("game-002", stopped)):
        (batch / "games" / name).mkdir(parents=True)
        (batch / "games" / name / "result.json").write_text(json.dumps(result), encoding="utf-8")
    summary = aggregate_forge([batch])
    assert (summary["games"], summary["stopped"], summary["draws"], summary["decks"]["Gandalf"]["games"]) == (1, 1, 0, 1)
    assert summary["fallback_reasons"] == {"model error: agy did not return JSON": 2, "bridge: declareBlockers: java.lang.IllegalStateException": 1}
    rendered = render_report(summary)
    assert "1 more stopped by a subscription limit, left out" in rendered and "model error: agy did not return JSON" in rendered


def test_cli_parses_forge_subcommands():
    p = parser()
    a1 = p.parse_args(["forge", "setup", "--rebuild"])
    assert a1.command == "forge" and a1.forge_action == "setup" and a1.rebuild is True

    a2 = p.parse_args(["forge", "pod", "d1.txt", "d2.txt", "--games", "10", "--workers", "4", "--llm", "0"])
    assert a2.games == 10 and a2.workers == 4 and a2.llm == "0"

    assert a2.pilot == "llm" and p.parse_args(["forge", "pod", "d1.txt", "d2.txt", "--pilot", "random"]).pilot == "random"

    a3 = p.parse_args(["forge", "report", "games/batch1", "--deck", "gandalf"])
    assert a3.deck == "gandalf"


def test_format_choose_number_and_type_entity():
    # A range too wide to list is asked as a bounded number; a short one comes as options like any other choice.
    num_prompt = format_decision_prompt(_X)
    assert "DECISION: Choose X (source: Blue Sun's Zenith)" in num_prompt
    assert "ANSWER: `number`, an integer from 0 to 95." in num_prompt
    assert answer_schema(_X)["properties"]["number"] == {"type": "integer", "minimum": 0, "maximum": 95}
    assert check_answer(_X, {"number": 96, "why": ""}) == "96 is outside 0 to 95"
    assert check_answer(_X, {"number": 95, "why": ""}) is None

    listed = {**_frame("choose_number", ["0", "1", "2", "3"], title="Choose X"), "source": "Pull from Tomorrow"}
    for o in listed["options"]:
        o["value"] = o["index"]
    listed_prompt = format_decision_prompt(listed)
    assert "  [3] 3\n" in listed_prompt and "value" not in listed_prompt
    assert "ANSWER: `choices`, exactly one option index." in listed_prompt

    type_prompt = format_decision_prompt(_frame("choose_entity", ["Wizard", "Spirit"], title="Choose a creature type",
                                                source="Raise the Palisade"))
    assert "[0] Wizard" in type_prompt
    assert "[1] Spirit" in type_prompt
    assert "None's None" not in type_prompt


def test_stream_json_helpers_and_mock_session(tmp_path: Path):
    import stat
    from fcsim.agents.stream import PersistentStreamRunner, extract_json_object, validate_against_schema

    assert extract_json_object('```json\n{"action": "pass", "why": "hold"}\n```') == {"action": "pass", "why": "hold"}
    assert extract_json_object('Sure: {"number": 5, "why": "kill board"}') == {"number": 5, "why": "kill board"}
    action = answer_schema(_frame("choose_action", ["Cast Ponder {U}", "Pass priority"]))
    assert validate_against_schema({"choices": [1], "why": "ok"}, action) is None
    assert validate_against_schema({"choices": [2], "why": "ok"}, action) is not None
    assert validate_against_schema({"choices": [1]}, action) is not None

    # Fake stream-json CLI supporting both claude and agy envelopes + incremental cumulative cost/tokens
    fake_claude = tmp_path / "fake-claude"
    fake_claude.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "turn = 0\n"
        "for line in sys.stdin:\n"
        "    if not line.strip(): continue\n"
        "    turn += 1\n"
        "    # Deliberately return fenced JSON on turn 1, bad JSON then repaired JSON on turn 2\n"
        "    if turn == 2:\n"
        "        resp = 'not json'\n"
        "    else:\n"
        "        resp = json.dumps({'choices': [1], 'why': f'turn {turn}'})\n"
        "    out = {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': resp, 'total_cost_usd': 0.01 * turn, 'usage': {'input_tokens': 100, 'output_tokens': 20}}\n"
        "    print(json.dumps(out), flush=True)\n",
        encoding="utf-8",
    )
    fake_claude.chmod(fake_claude.stat().st_mode | stat.S_IEXEC)

    budget = Budget(max_calls=20, max_cost_usd=5.0)
    with PersistentStreamRunner("claude", budget=budget, max_turns=2, executable=str(fake_claude)) as r:
        r1 = r.ask("sys", "p1", schema=action)
        assert r1.data == {"choices": [1], "why": "turn 1"}
        assert r1.cost_usd == pytest.approx(0.01)
        assert r.sessions_started == 1

        # Turn 2 triggers 1 repair turn -> total turns_in_session becomes 3 >= max_turns(2)
        r2 = r.ask("sys", "p2", schema=action)
        assert r2.data == {"choices": [1], "why": "turn 3"}
        assert r2.cost_usd == pytest.approx(0.02)
        assert r.sessions_started == 1

        # Next call recycles into a fresh process!
        r3 = r.ask("sys", "p3", schema=action)
        assert r3.data == {"choices": [1], "why": "turn 1"}
        assert r.sessions_started == 2

    # Fake agy stream-json CLI (init handshake + event='result' + cumulative tokens)
    fake_agy = tmp_path / "fake-agy"
    fake_agy.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "print(json.dumps({'event': 'init', 'conversation_id': 'c1'}), flush=True)\n"
        "turn = 0\n"
        "for line in sys.stdin:\n"
        "    if not line.strip(): continue\n"
        "    turn += 1\n"
        "    out = {'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({'choices': [0], 'why': f'agy {turn}'}), 'usage': {'input_tokens': 500 * turn, 'output_tokens': 25 * turn, 'cache_read_tokens': 400 * (turn - 1)}}}\n"
        "    print(json.dumps(out), flush=True)\n",
        encoding="utf-8",
    )
    fake_agy.chmod(fake_agy.stat().st_mode | stat.S_IEXEC)

    with PersistentStreamRunner("agy", budget=Budget(max_calls=20, max_cost_usd=None), max_turns=5, executable=str(fake_agy)) as a:
        a1 = a.ask("sys", "mull1", schema=answer_schema(_MULLIGAN))
        a2 = a.ask("sys", "mull2", schema=answer_schema(_MULLIGAN))
        assert a1.data == {"choices": [0], "why": "agy 1"}
        assert a2.data == {"choices": [0], "why": "agy 2"}
        assert a2.tokens["input_tokens"] == 500  # incremental delta, not cumulative 1000!
        assert a2.tokens["cache_read_tokens"] == 400
        assert a.sessions_started == 1

    # CLI parses --stream-json and --session-turns
    p = parser()
    parsed = p.parse_args(["forge", "pod", "d1.txt", "d2.txt", "--stream-json", "--session-turns", "15"])
    assert parsed.stream_json is True and parsed.session_turns == 15


def test_forge_dir_strict_fork_no_fallbacks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fcsim.forge.runtime import ForgeError, forge_dir, forge_jar, forge_workdir

    monkeypatch.delenv("FCSIM_FORGE_DIR", raising=False)

    # Nonexistent path fails loudly (never falls back to data/forge/)
    with pytest.raises(ForgeError, match="not found"):
        forge_dir(tmp_path / "missing")

    # Release-style flat directory without forge-gui/res fails loudly
    flat = tmp_path / "flat-release"
    flat.mkdir()
    (flat / "forge-gui-desktop-2.0.17-jar-with-dependencies.jar").write_bytes(b"")
    with pytest.raises(ForgeError, match="forge-gui/res"):
        forge_dir(flat)

    # Source checkout without built shaded jar fails loudly with mvn build hint
    unbuilt = tmp_path / "unbuilt-fork"
    (unbuilt / "forge-gui" / "res").mkdir(parents=True)
    with pytest.raises(ForgeError, match="mvn package"):
        forge_dir(unbuilt)

    # Built fork checkout resolves cleanly
    built = tmp_path / "built-fork"
    (built / "forge-gui" / "res").mkdir(parents=True)
    target = built / "forge-gui-desktop" / "target"
    target.mkdir(parents=True)
    jar = target / "forge-gui-desktop-2.0.17-SNAPSHOT-jar-with-dependencies.jar"
    jar.write_bytes(b"")
    monkeypatch.setenv("FCSIM_FORGE_DIR", str(built))
    root = forge_dir()
    assert root == built.resolve()
    assert forge_workdir(root) == (built / "forge-gui").resolve()
    assert forge_jar(root) == jar.resolve()


def test_a_free_cast_offer_shows_the_limit_forge_computed():
    """2026-12-13: at X=10 a pilot said X was 2 and declined a free Jeskai Revelation three times. The limit is a fact on the
    option now, computed by Forge, not something to work out from the card's text."""
    confirm = {
        "decision": "confirm", "source": "Gandalf, Party Guest", "title": "Cast the card this effect offers, or decline",
        "state": _STATE, "min": 1, "max": 1,
        "options": [
            {"index": 0, "label": "Cast Time Warp without paying its mana cost", "id": 4, "mana_value": 5,
             "max_mana_value": 6, "free": True, "legal_now": True, "text": "Target player takes an extra turn after this one."},
            {"index": 1, "label": "Decline: cast nothing", "decline": True},
        ],
    }
    prompt = format_decision_prompt(confirm)
    assert ("[0] Cast Time Warp without paying its mana cost (mana value 5; max mana value 6; free yes; legal now yes)"
            " — Target player takes an extra turn after this one.") in prompt
    assert "[1] Decline: cast nothing\n" in prompt
    assert "Forge has already checked" not in prompt


def _every_kind() -> list[dict]:
    frames = [
        _MULLIGAN,
        _frame("mulligan_bottom", ["Island — Basic Land", "Sol Ring {1} — Artifact", "Ponder {U} — Sorcery"], 2, 2),
        _frame("choose_action", ["Cast Ponder {U}", "Pass priority", "Pass until the stack has resolved", "Repeat a sequence"]),
        {**_frame("choose_loop", ["Activate Basalt Monolith: {3}: Untap", "Cast Ponder {U}"], 1, 10), "ordered": True, "repeats": True},
        _ATTACK,
        {**_ATTACK, "decision": "declare_blockers", "title": "Declare blockers",
         "options": [{**o, "label": o["label"].replace("Attack", "Block")} for o in _ATTACK["options"]]},
        _frame("choose_targets", ["Rakdos (you), 40 life", "Sol Ring (Rakdos's, Battlefield)"], 1, 1),
        {**_frame("choose_modes", ["Draw a card", "Scry 2", "Counter target spell"], 1, 2), "repeats": False},
        _frame("choose_cards", ["Ponder {U} — Sorcery", "Time Warp {3}{U}{U} — Sorcery"], 0, 1),
        _frame("choose_entity", ["White", "Blue", "Choose none"]),
        _frame("confirm", ["Yes", "No"], description="Shuffle your library?"),
        _X,
    ]
    assert {f["decision"] for f in frames} == set(DECISIONS)
    return frames


@pytest.mark.parametrize("frame", _every_kind(), ids=lambda f: f["decision"])
def test_every_decision_kind_renders_options_and_takes_indices(frame: dict):
    prompt = format_decision_prompt(frame)
    assert f"DECISION: {frame['title']}" in prompt and "ANSWER: `" in prompt
    for o in frame.get("options") or []:
        assert f"[{o['index']}] {o['label']}" in prompt
    schema = answer_schema(frame)
    assert schema["required"] == (["number", "why"] if "number_min" in frame else ["choices", "why"])

    # A seeded random pilot always answers within the frame's rules, and its answer passes the same schema.
    from fcsim.agents.stream import validate_against_schema
    pilot = RandomPilot(seat_index=0, name="Gandalf", seed=7)
    for _ in range(50):
        answer = pilot.answer(frame)
        assert check_answer(frame, answer) is None
        assert validate_against_schema(answer, schema) is None
    if "number_min" not in frame:
        n = len(frame["options"])
        assert check_answer(frame, {"choices": [n], "why": ""}) == f"choice {n} is not one of the {n} options"
        assert check_answer(frame, {"choices": "0", "why": ""}) is not None


def test_combat_takes_exactly_one_choice_per_creature():
    assert check_answer(_ATTACK, {"choices": [1, 3], "why": ""}) is None
    assert check_answer(_ATTACK, {"choices": [0, 1], "why": ""}) == "group 0 (Grizzly Bears 2/2) needs exactly one choice, got 2"
    assert check_answer(_ATTACK, {"choices": [1], "why": ""}).startswith("group 1")
    prompt = format_decision_prompt(_ATTACK)
    assert "Serra Angel 4/4 [Flying]:\n  [2] Don't attack\n  [3] Attack Rakdos" in prompt
    assert "ANSWER: `choices`, exactly one option index from each group." in prompt


def test_the_random_pilot_is_seeded_and_calls_no_model(tmp_path: Path):
    def play(seed: int) -> list:
        pilot = RandomPilot(seat_index=0, name="Gandalf", seed=seed, decisions_log=tmp_path / f"{seed}.jsonl")
        return [pilot.decide(f) for f in _every_kind()]

    assert play(3) == play(3) != play(4)
    logged = [json.loads(line) for line in (tmp_path / "3.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(logged) == 2 * len(_every_kind()) and all(r["why"] == "random" and r["cost_usd"] == 0.0 for r in logged)


def test_the_answer_schema_bounds_are_validated():
    from fcsim.agents.stream import validate_against_schema
    frame = _frame("choose_cards", ["a", "b", "c"], 1, 2)
    schema = answer_schema(frame)
    assert validate_against_schema({"choices": [0, 2], "why": ""}, schema) is None
    assert "at most 2" in validate_against_schema({"choices": [0, 1, 2], "why": ""}, schema)
    assert "at least 1" in validate_against_schema({"choices": [], "why": ""}, schema)
    assert "at most 2" in validate_against_schema({"choices": [3], "why": ""}, schema)
    assert "repeated" in validate_against_schema({"choices": [1, 1], "why": ""}, schema)
    assert validate_against_schema({"choices": [1, 1], "why": ""}, answer_schema({**frame, "repeats": True})) is None


def _forge_worker():
    from fcsim.forge.runtime import ForgeError, ForgeWorker, find_java_bin, forge_dir
    try:
        forge_dir()
        find_java_bin("javac")
    except ForgeError as exc:
        pytest.skip(f"no Forge checkout to probe: {exc}")
    return ForgeWorker()


@pytest.fixture(scope="module")
def forge_worker():
    worker = _forge_worker()
    with worker:
        yield worker


def _probe(worker, cmd: dict, pick=lambda frame: {"choices": [0], "why": "probe"}) -> tuple[list[dict], dict]:
    frames: list[dict] = []

    def answer(frame: dict) -> dict:
        frames.append(frame)
        return pick(frame)

    return frames, worker.probe(cmd, answer)


def test_bridge_a_lone_free_cast_is_two_options_with_the_limit_forge_computed(forge_worker):
    # Three legendary Wizards: Gandalf's X is twice that, 6, as Forge counts it from the card's own script.
    frames, res = _probe(forge_worker, {"probe": "play_offer", "offer": ["Time Warp"],
                                        "battlefield": ["Gandalf, Party Guest", "Alania, Divergent Storm", "Talrand, Sky Summoner"]},
                         pick=lambda f: {"choices": [1], "why": "keep it"})
    (frame,) = frames
    assert frame["decision"] == "confirm" and frame["source"] == "Gandalf, Party Guest" and (frame["min"], frame["max"]) == (1, 1)
    cast, decline = frame["options"]
    assert cast["label"] == "Cast Time Warp without paying its mana cost"
    assert (cast["mana_value"], cast["max_mana_value"], cast["free"], cast["legal_now"]) == (5, 6, True, True)
    assert decline == {"index": 1, "label": "Decline: cast nothing", "decline": True}
    assert res["result"] == ""  # declined: nothing cast

    frames, res = _probe(forge_worker, {"probe": "play_offer", "battlefield": ["Gandalf, Party Guest"],
                                        "offer": ["Brainstorm", "Opt"]}, pick=lambda f: {"choices": [1], "why": "Opt"})
    (frame,) = frames
    assert frame["decision"] == "choose_entity"
    assert [o["label"] for o in frame["options"]] == ["Cast Brainstorm without paying its mana cost",
                                                      "Cast Opt without paying its mana cost", "Decline: cast nothing"]
    assert {o.get("max_mana_value") for o in frame["options"][:2]} == {2}
    assert res["result"] == "Opt"


def test_bridge_the_pilot_aims_alanias_copy_of_narsets_reversal_at_the_original(forge_worker):
    # Gandalf's loop: Temporal Manipulation, then Narset's Reversal on it; Alania copies the Reversal, the pilot aims the
    # copy at the original Reversal, and both Reversal and Temporal Manipulation come back to hand with an extra turn.
    # Until 2026-12-16 Forge's AI aimed every copy, and the loop never ran in 711 games.
    def pick(frame: dict) -> dict:
        labels = [o["label"] for o in frame["options"]]
        if frame["title"].startswith("Choose the targets (you may keep"):
            want = "Narset's Reversal" if not seen_copy_frames else "Temporal Manipulation"
            seen_copy_frames.append([(o["label"], o.get("current_target", False)) for o in frame["options"]])
            return {"choices": [next(i for i, lab in enumerate(labels) if want in lab)], "why": "probe"}
        return {"choices": [0], "why": "probe"}  # yes to Alania's triggers, the first opponent

    seen_copy_frames: list = []
    frames, res = _probe(forge_worker, {"probe": "cast_and_resolve", "battlefield": ["Alania, Divergent Storm"],
                                        "hand": ["Temporal Manipulation", "Narset's Reversal"],
                                        "cast": ["Temporal Manipulation", "Narset's Reversal"],
                                        "their_library": ["Island"] * 5}, pick=pick)
    assert seen_copy_frames, [f["title"] for f in frames]
    first = dict(seen_copy_frames[0])
    assert any("Narset's Reversal" in lab for lab in first) and any("Temporal Manipulation" in lab for lab in first)
    assert [lab for lab, cur in first.items() if cur] == [next(lab for lab in first if "Temporal Manipulation" in lab)]
    assert sorted(res["hand"]) == ["Narset's Reversal", "Temporal Manipulation"], res
    assert res["extra_turns"] >= 1 and res["stack_left"] == 0, res


def _script(*steps):
    """A pilot that answers in turn: a string picks the first option whose label has it, a list gives the indices."""
    queue = list(steps)

    def pick(frame: dict) -> dict:
        want = queue.pop(0) if queue else None
        if isinstance(want, list):
            return {"choices": want, "why": "probe"}
        options = frame.get("options") or []
        for o in options:
            if isinstance(want, str) and want in o["label"]:
                return {"choices": [o["index"]], "why": "probe"}
        raise AssertionError(f"no option with {want!r} in {[o['label'] for o in options]}")

    return pick


def _play(worker, cmd: dict, *steps) -> tuple[list[dict], dict]:
    return _probe(worker, {"probe": "play", **cmd}, pick=_script(*steps))


def test_bridge_a_hand_cast_modal_spell_keeps_the_target_the_pilot_chose_for_its_mode(forge_worker):
    """2026-12-16: a modal spell cast from hand had its modes rebuilt after its targets were chosen, so Flame of Anor's
    5 damage went where Forge's AI aimed it. The pilot chooses the mode, then that mode's target."""
    frames, res = _play(forge_worker, {"battlefield": ["Island", "Mountain", "Island"], "hand": ["Flame of Anor"],
                                       "their_battlefield": ["Grizzly Bears", "Serra Angel"]},
                        "Cast Flame of Anor", "5 damage", "Serra Angel")
    assert [f["decision"] for f in frames] == ["choose_action", "choose_modes", "choose_targets"]
    assert [o["label"] for o in frames[2]["options"]] == ["Grizzly Bears 2/2 (Opponent's, Battlefield)",
                                                          "Serra Angel 4/4 (Opponent's, Battlefield)"]
    assert res["their_zones"]["graveyard"] == ["Serra Angel"] and res["their_zones"]["battlefield"] == ["Grizzly Bears"]


def test_bridge_a_repeated_mode_gets_a_target_for_each_time_it_is_chosen(forge_worker):
    frames, res = _play(forge_worker, {"battlefield": ["Mountain"] * 4, "hand": ["Fiery Confluence"],
                                       "their_battlefield": ["Sol Ring", "Mana Vault", "Grizzly Bears"]},
                        "Cast Fiery Confluence", [2, 2, 1], "Mana Vault", "Sol Ring")
    assert [f["decision"] for f in frames] == ["choose_action", "choose_modes", "choose_targets", "choose_targets"]
    assert sorted(res["their_zones"]["graveyard"]) == ["Mana Vault", "Sol Ring"] and res["their_zones"]["life"] == 18


def test_bridge_the_pilot_aims_its_own_enter_trigger_and_alike_permanents_are_one_option(forge_worker):
    frames, res = _play(forge_worker, {"battlefield": ["Island"] * 4, "hand": ["Venser, Shaper Savant"],
                                       "their_battlefield": ["Grizzly Bears", "Serra Angel", "Plains", "Plains"]},
                        "Cast Venser", "Serra Angel")
    target = frames[-1]
    assert target["decision"] == "choose_targets" and target["source"] == "Venser, Shaper Savant"
    by_label = {o["label"]: o for o in target["options"]}
    assert by_label["Plains (Opponent's, Battlefield) (2 copies)"]["copies"] == 2 and target["repeats"]
    assert res["their_zones"]["hand"] == ["Serra Angel"]


def test_bridge_the_pilot_divides_an_amount_among_its_targets(forge_worker):
    frames, res = _play(forge_worker, {"battlefield": ["Mountain"] * 3, "hand": ["Arc Lightning"],
                                       "their_battlefield": ["Grizzly Bears", "Serra Angel"]},
                        "Cast Arc Lightning", [1, 2], "1")
    divide = frames[-1]
    assert divide["decision"] == "choose_number" and divide["title"].startswith("Divide 3: how much goes to Opponent")
    assert res["their_zones"]["life"] == 19 and res["their_zones"]["graveyard"] == ["Grizzly Bears"]


def test_bridge_a_fetchland_fetches_the_land_the_pilot_chose(forge_worker):
    """2026-12-16: a search whose cards all had a basic land type went to Forge's AI, shocks included."""
    frames, res = _play(forge_worker, {"battlefield": ["Polluted Delta"],
                                       "library": ["Island", "Swamp", "Island", "Watery Grave", "Island", "Sol Ring"]},
                        "Activate Polluted Delta", "Watery Grave", "Pay 2 life")
    search = frames[1]
    assert search["decision"] == "choose_cards"
    assert [(o["label"], o["copies"]) for o in search["options"]] == [
        ("Island — Basic Land - Island (3 copies)", 3), ("Swamp — Basic Land - Swamp", 1),
        ("Watery Grave — Land - Island Swamp", 1)]
    assert res["zones"]["battlefield"] == ["Watery Grave"] and res["zones"]["life"] == 17


def test_bridge_gales_graveyard_card_is_the_pilots_when_gandalf_casts_the_spell(forge_worker):
    """2026-12-16: the targets of the seat's own triggers were Forge's AI's (Gale's card 236 times in the LLM batches)."""
    def pick(f):
        labels = [o["label"] for o in f["options"]]
        want = {"confirm": "Cast", "choose_targets": "Ponder" if f["source"] == "Gale, Waterdeep Prodigy" else "Grizzly Bears"}
        return {"choices": [next((i for i, l in enumerate(labels) if want.get(f["decision"], "No") in l), 0)], "why": "probe"}

    frames, res = _probe(forge_worker, {"probe": "combat_begin", "battlefield": ["Gandalf, Party Guest", "Gale, Waterdeep Prodigy"]
                                        + ["Island"] * 4, "hand": ["Swords to Plowshares"], "graveyard": ["Time Warp", "Ponder"],
                                        "their_battlefield": ["Grizzly Bears"], "library": ["Island"] * 6,
                                        "their_library": ["Island"] * 5}, pick)
    gale = next(f for f in frames if f["decision"] == "choose_targets" and f["source"] == "Gale, Waterdeep Prodigy")
    assert sorted(o["label"] for o in gale["options"]) == ["Ponder (yours, Graveyard)", "Time Warp (yours, Graveyard)"]
    assert "Ponder" in res["zones"]["exile"] and res["zones"]["graveyard"] == ["Time Warp", "Swords to Plowshares"]
    assert res["stack_left"] == 0


@pytest.mark.parametrize("entwine", [True, False])
def test_bridge_an_optional_cost_is_the_pilots_to_pay(forge_worker, entwine: bool):
    cmd = {"phase": "COMBAT_DECLARE_BLOCKERS", "battlefield": ["Mountain"] * 7 + ["Grizzly Bears"], "hand": ["Savage Beating"]}
    steps = ["with Entwine"] if entwine else ["Cast Savage Beating {3}{R}{R}", "double strike"]
    frames, res = _play(forge_worker, cmd, *steps)
    labels = [o["label"] for o in frames[0]["options"]]
    assert "Cast Savage Beating {3}{R}{R}" in labels and "Cast Savage Beating with Entwine {4}{R}{R}{R}" in labels
    assert [f["decision"] for f in frames] == (["choose_action"] if entwine else ["choose_action", "choose_modes"])
    assert sum("(tapped)" in c for c in res["zones"]["battlefield"]) == (7 if entwine else 5)
    assert res["zones"]["graveyard"] == ["Savage Beating"]


def test_bridge_the_pilot_scries(forge_worker):
    frames, res = _play(forge_worker, {"battlefield": ["Island"], "hand": ["Opt"], "library": ["Sol Ring", "Mana Crypt", "Island"]},
                        "Cast Opt", "on the bottom")
    assert frames[1]["title"] == "Scry 1: Sol Ring"
    assert res["zones"]["hand"] == ["Mana Crypt"] and res["zones"]["library"] == ["Island", "Sol Ring"]


def test_bridge_the_pilot_orders_the_top_of_its_library(forge_worker):
    frames, res = _play(forge_worker, {"battlefield": ["Island"], "hand": ["Ponder"],
                                       "library": ["Sol Ring", "Mana Crypt", "Island", "Swamp"]},
                        "Cast Ponder", [2, 0, 1], "No")
    assert frames[1]["decision"] == "choose_cards" and frames[1]["ordered"] and (frames[1]["min"], frames[1]["max"]) == (3, 3)
    assert res["zones"]["hand"] == ["Island"] and res["zones"]["library"] == ["Sol Ring", "Mana Crypt", "Swamp"]

    # Brainstorm's two go back one at a time, the first chosen ending on top
    frames, res = _play(forge_worker, {"battlefield": ["Island"], "hand": ["Brainstorm", "Forest"],
                                       "library": ["Sol Ring", "Mana Crypt", "Island", "Swamp"]},
                        "Cast Brainstorm", "Forest", "Island")
    assert [f["decision"] for f in frames] == ["choose_action", "choose_cards", "choose_cards"]
    assert res["zones"]["library"][:2] == ["Forest", "Island"]


def test_bridge_the_pilot_chooses_the_card_an_opponent_discards(forge_worker):
    frames, res = _play(forge_worker, {"battlefield": ["Swamp"], "hand": ["Thoughtseize"],
                                       "their_hand": ["Island", "Counterspell", "Sol Ring", "Island"]},
                        "Cast Thoughtseize", "Opponent", "Sol Ring")
    assert frames[-1]["title"] == "Choose 1 card(s) to discard from Opponent's hand"
    assert res["their_zones"]["graveyard"] == ["Sol Ring"]


def test_bridge_the_pilot_chooses_what_pays_a_cost(forge_worker):
    frames, res = _play(forge_worker, {"battlefield": ["Viscera Seer", "Grizzly Bears", "Llanowar Elves"],
                                       "library": ["Sol Ring", "Island"]},
                        "Activate Viscera Seer", "Llanowar Elves", "Keep")
    assert frames[1]["title"] == "Sacrifice 1 to pay: Sacrifice a creature"
    assert res["zones"]["graveyard"] == ["Llanowar Elves"] and res["zones"]["library"][0] == "Sol Ring"


def test_bridge_the_pilot_names_a_card_it_has_seen(forge_worker):
    frames, res = _play(forge_worker, {"battlefield": ["Plains"], "hand": ["Pithing Needle"],
                                       "their_battlefield": ["Sol Ring", "Grim Monolith", "Island"]},
                        "Cast Pithing Needle", "Grim Monolith")
    names = [o["label"] for o in frames[1]["options"]]
    assert {"Grim Monolith", "Sol Ring"} <= set(names) and names[-1] == "Another name (Forge's AI names one)"
    assert "Pithing Needle (naming Grim Monolith)" in res["zones"]["battlefield"]


@pytest.mark.parametrize("order", [[0, 1], [1, 0]])
def test_bridge_the_pilot_orders_its_simultaneous_triggers(forge_worker, order: list[int]):
    """2026-12-16: a list of card names (Sands of Time, Tangle Wire, Pacts) ordered them."""
    frames, res = _play(forge_worker, {"battlefield": ["Forest", "Forest", "Soul Warden", "Impact Tremors"],
                                       "hand": ["Grizzly Bears"]}, "Cast Grizzly Bears", order)
    triggers = [o["label"].removesuffix(" (trigger)") for o in frames[1]["options"]]
    assert frames[1]["ordered"] and sorted(triggers) == ["Impact Tremors", "Soul Warden"]
    assert res["resolved"] == ["Grizzly Bears", *(triggers[i] for i in order)]


def test_an_option_with_copies_takes_at_most_that_many_choices():
    frame = {"decision": "choose_cards", "min": 1, "max": 3, "repeats": True,
             "options": [{"index": 0, "label": "Island (2 copies)", "copies": 2}, {"index": 1, "label": "Swamp", "copies": 1}]}
    assert check_answer(frame, {"choices": [0, 0, 1]}) is None
    assert check_answer(frame, {"choices": [1, 1]}) == "option 1 was chosen 2 times and has 1 copies"
    assert "may appear up to n times" in format_decision_prompt({**frame, "state": _STATE})
    picks = [RandomPilot(seat_index=0, name="r", seed=s).answer(frame)["choices"] for s in range(30)]
    assert all(check_answer(frame, {"choices": p}) is None for p in picks)


def _pass(frame: dict) -> dict:
    return {"choices": [next(o["index"] for o in frame["options"] if o.get("action") == "pass")], "why": "probe"}


_FACTS_POD = {"probe": "priority", "seed": 5, "battlefield": ["Mountain", "Forest"],
              "hand": ["Grizzly Bears", "Lightning Bolt", "Forest"]}


def test_bridge_llm_facts_put_the_searchs_win_chance_on_the_options_it_can_play_out(forge_worker):
    frames, res = _probe(forge_worker, {**_FACTS_POD, "llm_facts": {"candidates": 6, "rollouts": 2}}, pick=_pass)
    (frame,) = frames
    options = frame["options"]
    assert [o["index"] for o in options] == list(range(len(options)))  # the facts leave the indices as they were
    by_label = {o["label"]: o for o in options}
    bears = next(o for o in options if "Grizzly Bears" in o["label"])
    passing = next(o for o in options if o.get("action") == "pass")
    for o in (bears, passing):
        sim = o["sim"]
        assert 0 <= sim["win"] <= 1 and sim["samples"] >= 2
        assert o["simulated_win_chance"].startswith(f"{100 * sim['win']:.0f}%")
    simulated = [o for o in options if "sim" in o]
    assert sum(o["sim"].get("best", False) for o in simulated) == 1
    for o in simulated:
        assert o["sim"].get("best") or ("behind" in o["sim"] and "points below the highest" in o["simulated_win_chance"])
    # what the search cannot play out carries nothing: a loop of plays, passing until the stack has resolved
    assert all("sim" not in o for o in options if o.get("action") in ("loop", "pass_stack", "pass_until_my_turn", "float_mana"))
    assert res["result"] == "pass" and res["facts"]["fact_decisions"] == 1 and len(by_label) == len(options)


def test_bridge_llm_options_carry_no_facts_unless_asked(forge_worker):
    frames, res = _probe(forge_worker, _FACTS_POD, pick=_pass)
    (frame,) = frames
    assert not any("sim" in o or "simulated_win_chance" in o for o in frame["options"])
    assert res["result"] == "pass" and "facts" not in res


def test_the_facts_are_explained_once_and_shown_on_their_option():
    with_facts = build_system_prompt("Gandalf", ["Gandalf, Party Guest"], facts=True)
    assert "simulated win chance" in with_facts and "basic computer AI" in with_facts and "end of the current turn" in with_facts
    assert "simulated win chance" not in build_system_prompt("Gandalf", ["Gandalf, Party Guest"])
    frame = {"decision": "choose_action", "title": "Choose", "min": 1, "max": 1, "options": [
        {"index": 0, "label": "Cast Opt", "simulated_win_chance": "31% over 2 samples, the highest",
         "sim": {"win": 0.31, "samples": 2, "best": True}},
        {"index": 1, "label": "Pass priority", "action": "pass"}]}
    prompt = format_decision_prompt(frame)
    assert "[0] Cast Opt (simulated win chance 31% over 2 samples, the highest)" in prompt
    assert "'win'" not in prompt and "[1] Pass priority\n" in prompt + "\n"


def test_bridge_a_short_number_range_is_options_and_a_wide_one_is_a_bounded_number(forge_worker):
    frames, res = _probe(forge_worker, {"probe": "number", "min": 2, "max": 6}, pick=lambda f: {"choices": [3], "why": ""})
    assert [o["label"] for o in frames[0]["options"]] == ["2", "3", "4", "5", "6"] and res["result"] == 5
    frames, res = _probe(forge_worker, {"probe": "number", "min": 0, "max": 95}, pick=lambda f: {"number": 40, "why": ""})
    assert (frames[0]["number_min"], frames[0]["number_max"], "options" in frames[0]) == (0, 95, False) and res["result"] == 40


def test_bridge_attackers_choose_one_option_each(forge_worker):
    def attack_with_the_angel(frame: dict) -> dict:
        return {"choices": [next(o["index"] for o in frame["options"] if o["group"] == g["group"]
                                 and (o["label"] != "Don't attack") == ("Serra" in g["label"])) for g in frame["groups"]], "why": ""}

    frames, res = _probe(forge_worker, {"probe": "attack", "battlefield": ["Grizzly Bears", "Serra Angel"]}, attack_with_the_angel)
    (frame,) = frames
    assert [g["label"] for g in frame["groups"]] == ["Grizzly Bears 2/2", "Serra Angel 4/4 [Flying, Vigilance]"]
    assert [o["label"] for o in frame["options"] if o["group"] == 0] == ["Don't attack", "Attack Opponent, 20 life, 0 untapped creature(s)"]
    assert res["result"] == ["Serra Angel -> Opponent"]


def test_the_search_pilot_plays_every_seat_with_one_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """--pilot search gives every seat the same search program, whatever --llm names: no seat is played differently."""
    import fcsim.forge.pod as pod

    args = parser().parse_args(["forge", "pod", "a", "b", "--pilot", "search", "--llm", "0", "--search-candidates", "6",
                                "--search-rollouts", "3"])
    assert (args.pilot, args.search_candidates, args.search_rollouts) == ("search", 6, 3)

    specs = [{"name": n, "path": n, "commanders": [n], "main": [], "original_index": i, "primer": "", "decklist_text": ""}
             for i, n in enumerate(["Gandalf", "Frodo", "Zhulodok"])]
    monkeypatch.setattr(pod, "_load_seat_specs", lambda *a, **k: specs)
    sent: list[dict] = []

    class FakeWorker:
        def run_game(self, **kw):
            sent.append(kw)
            seats = [{"name": s["name"], "mode": s["mode"]} for s in kw["seats"]]
            return {"kind": "game_result", "game_id": kw["game_id"], "seed": kw["seed"], "winner": "Frodo",
                    "is_draw": False, "elapsed_ms": 10, "stats": {"rounds": 4, "seats": seats}}

        def close(self):
            pass

    monkeypatch.setattr(pod, "_boot_worker", lambda *a, **k: FakeWorker())
    pod.play_forge_batch(["a", "b", "c"], None, games=1, seed=5, llm_seats="0", pilot="search",
                         search={"candidates": 6, "rollouts": 3}, out_root=tmp_path, echo=lambda line: None)
    (call,) = sent
    assert [s["mode"] for s in call["seats"]] == ["search", "search", "search"]
    assert (call["search"]["candidates"], call["search"]["rollouts"], call["on_decision"]) == (6, 3, None)
    # the learned evaluator's weights go with the budget, the same for every seat
    assert call["search"]["evaluator"] == "gbm" and {"kind", "features", "trees"} <= set(call["search"]["eval_weights"])


def test_search_payload_carries_the_learned_model_unless_forge_is_asked_for():
    from fcsim.forge.pod import search_payload

    gbm = search_payload({"candidates": 6})
    assert gbm["evaluator"] == "gbm" and gbm["eval_weights"]["kind"] == "gbm" and gbm["eval_weights"]["trees"]
    assert "fit" not in gbm["eval_weights"]
    linear = search_payload({"candidates": 6, "evaluator": "linear"})
    w = linear["eval_weights"]
    assert len(w["features"]) == len(w["mean"]) == len(w["scale"]) == len(w["weights"]) > 0
    assert "eval_weights" not in search_payload({"candidates": 6, "evaluator": "forge"})


def test_a_game_recorded_with_positions_saves_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import fcsim.forge.pod as pod

    specs = [{"name": n, "path": n, "commanders": [n], "main": [], "original_index": i, "primer": "", "decklist_text": ""}
             for i, n in enumerate(["Gandalf", "Frodo"])]
    monkeypatch.setattr(pod, "_load_seat_specs", lambda *a, **k: specs)
    table = {"features": ["life"], "seats": ["Gandalf", "Frodo"], "rows": [{"turn": 1, "round": 1, "active": 0, "f": [[40], [40]]}]}
    sent: list[dict] = []

    class FakeWorker:
        def run_game(self, **kw):
            sent.append(kw)
            return {"kind": "game_result", "game_id": kw["game_id"], "seed": kw["seed"], "winner": "Frodo", "is_draw": False,
                    "elapsed_ms": 10, "stats": {"rounds": 1, "seats": [{"name": "Gandalf", "mode": "ai"}, {"name": "Frodo", "mode": "ai"}]},
                    "positions": table}

        def close(self):
            pass

    monkeypatch.setattr(pod, "_boot_worker", lambda *a, **k: FakeWorker())
    summary = pod.play_forge_batch(["a", "b"], None, games=1, seed=5, llm_seats="none", positions=True, out_root=tmp_path,
                                   echo=lambda line: None)
    assert sent[0]["positions"] is True
    (saved,) = list(Path(summary["directory"]).rglob("positions.json"))
    assert json.loads(saved.read_text()) == table
    assert "positions" not in json.loads((saved.parent / "result.json").read_text())


def test_bridge_position_features_of_a_hand_built_board(forge_worker):
    _, res = _probe(forge_worker, {"probe": "position", "my_life": 30, "hand": ["Shock"],
                                   "battlefield": ["Mountain", "Mountain", "Mountain", "Grizzly Bears", "Serra Angel"],
                                   "their_life": 10, "their_battlefield": ["Forest"]})
    names = res["result"]["features"]
    me, them = (dict(zip(names, row)) for row in res["result"]["table"])
    assert (me["life"], me["hand"], me["lands"], me["mana"], me["creatures"]) == (30, 1, 3, 3, 2)
    assert (me["power"], me["evasive_power"], me["toughness"]) == (6, 4, 6)  # Serra Angel flies
    assert (them["life"], them["lands"], them["creatures"], them["power"]) == (10, 1, 0, 0)
    assert me["life_share"] == pytest.approx(0.75) and them["life_share"] == pytest.approx(0.25)
    assert (me["is_active"], me["turns_to_next"], them["is_active"], them["turns_to_next"]) == (1, 2, 0, 1)
    assert me["my_lethality"] == pytest.approx(0.6) and them["threat_to_me"] == pytest.approx(0.6)


def test_bridge_learned_evaluator_probabilities_sum_to_one_over_the_living(forge_worker):
    weights = {"features": ["life"], "mean": [20], "scale": [10], "weights": [1.0]}
    _, res = _probe(forge_worker, {"probe": "position", "my_life": 30, "their_life": 10, "eval_weights": weights})
    p = res["result"]["probabilities"]
    assert sum(p) == pytest.approx(1) and p[0] == pytest.approx(math.exp(1) / (math.exp(1) + math.exp(-1)))


def test_bridge_search_probabilities_sum_to_one_over_the_living(forge_worker):
    _, res = _probe(forge_worker, {"probe": "search_eval", "scores": [100, 500, 300, 0], "alive": [True, True, False, True],
                                   "temperature": 400})
    p = res["result"]
    assert abs(sum(p) - 1) < 1e-9 and p[2] == 0 and p[1] > p[0] > p[3] > 0
    _, res = _probe(forge_worker, {"probe": "search_eval", "scores": [0, 0, 0, 0], "alive": [True, True, True, True],
                                   "winner": 2})
    assert res["result"] == [0, 0, 1, 0]


def test_bridge_a_search_decision_is_the_same_for_the_same_seed(forge_worker):
    cmd = {"probe": "search_play", "seed": 11, "search": {"candidates": 4, "rollouts": 2},
           "battlefield": ["Mountain", "Mountain", "Mountain"], "hand": ["Lightning Bolt", "Goblin Guide", "Shock"],
           "their_life": 3, "their_battlefield": ["Grizzly Bears"], "library": ["Mountain"] * 5,
           "their_library": ["Forest"] * 5}
    _, first = _probe(forge_worker, cmd)
    _, second = _probe(forge_worker, cmd)
    for key in ("labels", "values", "chosen", "play"):
        assert first["result"][key] == second["result"][key]
    decision = first["result"]
    assert len(decision["labels"]) >= 2 and decision["labels"][0] != "pass"
    # Burn to the face wins this turn, and the heuristic finishes it after any first play: every line is a sure win for
    # the seat, and a tie keeps the heuristic's own choice (index 0).
    assert decision["values"] == [1.0] * len(decision["labels"]) and decision["chosen"] == 0


def _race(worker, values, z=1.0, floor=0.001, contenders=2):
    _, res = _probe(worker, {"probe": "search_race", "values": values, "z": z, "floor": floor, "need": 1,
                             "contenders": contenders})
    return res["result"]


def test_bridge_the_search_takes_a_small_gain_that_is_the_same_on_every_seed(forge_worker):
    # A rollout to the end of the turn often comes out the same on every seed: a land drop worth 0.003 on both seeds is
    # exact, not noise, so it replaces the heuristic's pass. The old fixed margin (0.01 on the mean) turned it down.
    values = [[0.300, 0.310], [0.303, 0.313]]
    r = _race(forge_worker, values)
    assert (r["choice"], r["contenders"]) == (1, [])
    assert abs(r["gains"][0]["lower"] - r["gains"][0]["upper"]) < 1e-9
    assert _race(forge_worker, values, z=0.0, floor=0.01)["choice"] == 0


def test_bridge_the_search_plays_more_seeds_where_a_gain_is_noise(forge_worker):
    # +0.03 on one seed and -0.03 on the other: unresolved, so the challenger gets the next seed, and the heuristic's
    # choice stands meanwhile. A line no better on any seed is resolved at once.
    r = _race(forge_worker, [[0.30, 0.35], [0.33, 0.32], [0.30, 0.35]])
    assert (r["choice"], r["contenders"]) == (0, [1])
    # More seeds, all for the challenger: now it is shown better.
    r = _race(forge_worker, [[0.30, 0.35, 0.20, 0.40, 0.10, 0.25], [0.33, 0.32, 0.24, 0.43, 0.15, 0.29]])
    assert (r["choice"], r["contenders"]) == (1, [])


def test_bridge_the_search_races_a_noisy_challenger_against_one_already_shown_better(forge_worker):
    # Candidate 1 is exactly 0.02 better; candidate 2 averages 0.01 better but could be 0.05: it gets the next seed, and
    # candidate 1 is taken meanwhile. A challenger that cannot beat candidate 1 is left alone.
    r = _race(forge_worker, [[0.30, 0.40], [0.32, 0.42], [0.35, 0.37], [0.301, 0.402]])
    assert r["choice"] == 1 and r["contenders"] == [2]


_SEARCH = {"probe": "search_play", "seed": 11, "search": {"candidates": 6, "rollouts": 2},
           "library": ["Island"] * 6, "their_library": ["Forest"] * 6}


def test_bridge_the_search_compares_each_card_a_free_cast_offers_and_declining(forge_worker):
    # Gandalf's combat trigger: "you may" (yes or no), then the offer of Lightning Bolt or Opt from the hand. A copy
    # resolves the trigger again with the candidate's answer forced: Bolt finishes the opponent at 3 life.
    _, res = _probe(forge_worker, dict(_SEARCH, decision="combat_trigger", battlefield=["Gandalf, Party Guest", "Island"],
                                       hand=["Lightning Bolt", "Opt"], their_life=3, their_battlefield=["Grizzly Bears"]))
    r = res["result"]
    trigger, offer = r["decisions"]
    assert trigger["kind"] == "trigger" and trigger["labels"] == ["trigger: yes", "trigger: no"]
    assert offer["kind"] == "offer" and sorted(offer["labels"]) == sorted(
        ["cast Opt from the offer", "cast Lightning Bolt from the offer", "decline the offer"])
    assert None not in trigger["values"] + offer["values"]
    assert offer["labels"][offer["chosen"]] == "cast Lightning Bolt from the offer" and max(offer["values"]) == 1.0
    assert r["stack"] == ["Lightning Bolt"]
    assert r["stats"]["rollout_failures"] == 0
    # In the copies of "trigger: yes", Forge's AI makes the offer's pick itself, and the card it picks is cast: "yes" is
    # worth what casting one of the cards is worth, not what declining is (Forge's AI casts a card it picked, on the fork)
    yes = trigger["values"][trigger["labels"].index("trigger: yes")]
    offered = dict(zip(offer["labels"], offer["values"]))
    assert yes != offered.pop("decline the offer") and yes in offered.values()

    # One card: Forge asks yes or no, and the search compares casting it with declining
    _, res = _probe(forge_worker, dict(_SEARCH, decision="combat_trigger", battlefield=["Gandalf, Party Guest"], hand=["Opt"]))
    offer = res["result"]["decisions"][-1]
    assert offer["labels"] == ["cast Opt from the offer", "decline the offer"] and None not in offer["values"]

    # Forge's AI declines all of these, and would not cast River's Rebuke even once picked (an optional free cast it
    # does not rate). Picked by the search, a card is cast, in the copy and in the game; one that cannot be cast (Narset's
    # Reversal, with no spell to target) is no candidate at all, never one worth as much as declining.
    _, res = _probe(forge_worker, dict(_SEARCH, decision="combat_trigger",
                                       battlefield=["Gandalf, Party Guest", "Alania, Divergent Storm", "Talrand, Sky Summoner"],
                                       hand=["River's Rebuke", "Will of the Jeskai", "Narset's Reversal", "Mystic Confluence"],
                                       their_battlefield=["Grizzly Bears", "Llanowar Elves"]))
    r = res["result"]
    d = r["decisions"][-1]
    offer = dict(zip(d["labels"], d["values"]))
    decline = offer.pop("decline the offer")
    assert offer.pop("cast Narset's Reversal from the offer") is None
    assert all(v is not None and v != decline for v in offer.values())
    assert r["stack"] == ["River's Rebuke"] and offer["cast River's Rebuke from the offer"] == max(offer.values())
    # A failure no other seed would change (the card cannot be cast) is played once, not on every seed
    played = dict(zip(d["labels"], d["rollouts"]))
    assert played.pop("cast Narset's Reversal from the offer") == 1 and set(played.values()) == {2}
    assert r["stats"]["rollout_failures"] == 1 and r["stats"]["pruned_candidates"] == 1


_GREEN = ["Forest"] * 16 + ["Llanowar Elves", "Grizzly Bears", "Centaur Courser", "Craw Wurm", "Giant Growth",
                            "Elvish Mystic", "Trained Armodon", "Grizzly Bears"] * 3
_HANDS = dict(_SEARCH, library=_GREEN, their_library=_GREEN,
              their_hand=["Forest", "Forest", "Forest", "Grizzly Bears", "Centaur Courser", "Llanowar Elves", "Craw Wurm"])


def _mulligan(worker, hand, **kw):
    _, res = _probe(worker, dict(_HANDS, decision="mulligan", hand=hand, **kw))
    r = res["result"]
    return r, dict(zip(r["labels"], r["values"]))


def test_bridge_the_search_mulligans_a_hand_without_spells_or_without_lands(forge_worker):
    # Keeping and taking a mulligan are each played out through three of the seat's turns, the same seeds for both,
    # and judged by the evaluator: no rule about lands. A hand of only lands, and one with none, lose to a new hand
    for hand in (["Grizzly Bears", "Centaur Courser", "Craw Wurm", "Trained Armodon", "Giant Growth", "Craw Wurm",
                  "Centaur Courser"], ["Forest"] * 7):
        r, v = _mulligan(forge_worker, hand)
        assert r["keep"] is False and v["mulligan"] > v["keep the hand"]
        assert r["stats"]["rollout_failures"] == 0 and r["stats"]["mulligan_turns_played"] > 0


def test_bridge_the_search_keeps_a_hand_with_lands_and_plays(forge_worker):
    r, v = _mulligan(forge_worker, ["Forest", "Forest", "Forest", "Llanowar Elves", "Grizzly Bears", "Centaur Courser",
                                    "Giant Growth"])
    assert r["keep"] is True and v["keep the hand"] > v["mulligan"]


def test_bridge_the_search_bottoms_spells_from_a_hand_short_of_lands(forge_worker):
    # After a mulligan, two cards go to the bottom: the heuristic's two and every set one swap away from them, each
    # played out as the hand kept. Two lands in seven cards: both stay
    hand = ["Forest", "Forest", "Craw Wurm", "Craw Wurm", "Trained Armodon", "Centaur Courser", "Grizzly Bears"]
    _, res = _probe(forge_worker, dict(_HANDS, decision="bottom", bottom=2, hand=hand))
    r = res["result"]
    assert len(r["bottomed"]) == 2 and "Forest" not in r["bottomed"]
    v = dict(zip(r["labels"], r["values"]))
    chosen = r["labels"][r["chosen"]]
    assert any("Forest" in k for k in v) and all(v[k] < v[chosen] for k in v if "Forest" in k)


def test_bridge_a_search_over_its_time_cap_decides_on_the_seeds_played(forge_worker):
    # The cap leaves the seeds played so far: decided on them (the heuristic's choice where they show nothing better),
    # not handed back to the heuristic as a fallback
    r, v = _mulligan(forge_worker, ["Forest"] * 7, search=dict(_HANDS["search"], decision_cap_ms=1, mulligan_rollouts=2))
    assert r["stats"]["capped_decisions"] == 1 and r["stats"]["fallbacks"] == 0
    assert r["labels"][0] == "mulligan" and r["rollouts"] == [1, 0] and r["keep"] is False


def test_bridge_the_search_tries_a_plays_other_modes_and_targets(forge_worker):
    # A modal spell: the heuristic's modes, and the other mode it may choose, played in the copy as chosen here
    _, res = _probe(forge_worker, dict(_SEARCH, battlefield=["Island", "Mountain", "Island"], hand=["Izzet Charm"],
                                       their_battlefield=["Grizzly Bears"]))
    r = res["result"]
    assert "cast Izzet Charm: Draw two cards, then discard two cards." in r["labels"]
    assert None not in r["values"] and r["stats"]["rollout_failures"] == 0

    # A pump spell the heuristic does not cast in its main phase: one candidate per target, the opponents' creature and
    # its own, each played in the copy at that target; the play made is aimed as the chosen candidate was
    _, res = _probe(forge_worker, dict(_SEARCH, battlefield=["Forest", "Grizzly Bears"], hand=["Giant Growth"],
                                       their_battlefield=["Llanowar Elves"]))
    r = res["result"]
    assert {"cast Giant Growth at Llanowar Elves (Opponent)", "cast Giant Growth at Grizzly Bears (Searcher)"} <= set(r["labels"])
    assert None not in r["values"] and r["stats"]["rollout_failures"] == 0
    chosen = r["labels"][r["chosen"]]
    if chosen.startswith("cast Giant Growth at "):
        assert r["play_targets"] == [chosen.removeprefix("cast Giant Growth at ")]


def test_bridge_the_search_compares_blocks_with_none(forge_worker):
    # Seven damage at a seat on 5 life: the heuristic chump-blocks, no blocks is a sure loss, and the blocks stand
    _, res = _probe(forge_worker, dict(_SEARCH, decision="block", my_life=5, battlefield=["Llanowar Elves", "Elvish Mystic"],
                                       attackers=["Grizzly Bears", "Grizzly Bears", "Hill Giant"]))
    r = res["result"]
    (block,) = r["decisions"]
    assert block["kind"] == "block" and block["labels"][:2] == ["the heuristic's blocks", "no blocks"]
    assert block["values"][1] == 0.0 and block["values"][0] > 0 and block["chosen"] == 0
    assert len(r["blocks"]) == 2 and r["stats"]["rollout_failures"] == 0


# Decision probes: hand-built positions where one choice is clearly right, searched with no margin, so the choice is the
# evaluator's. They test the evaluator the search uses (FCSIM_PROBE_EVAL: gbm by default, linear or forge to compare;
# FCSIM_PROBE_HORIZON sets the rollouts' horizon in rounds for every probe, which otherwise use their own, 0 by default).
# Each probe gives its decision's search, the label of the right candidate and the labels it must beat. A four-seat
# table at 40 life; each opponent has a 4/4 flier, a 3/3 and five lands, so attacks are not free.
_TABLE = dict(opponents=3, my_life=40, their_life=40,
              their_battlefield=["Serra Angel", "Hill Giant", "Forest", "Forest", "Forest", "Plains", "Plains"])
_WIZARDS = ["Gandalf, Party Guest", "Alania, Divergent Storm", "Talrand, Sky Summoner"]  # X = 6
_DECISION_PROBES = {
    # Gandalf's trigger at X = 6: Time Warp from the hand, free (three lands: no paying for it later in the turn); the
    # extra turn is a draw, a land and a main phase
    "free Time Warp at X=6": (dict(_TABLE, decision="combat_trigger", hand=["Time Warp"], library=["Island"] * 8,
                                   battlefield=_WIZARDS + ["Island", "Island", "Mountain"]),
                              "cast Time Warp from the offer", ["decline the offer"]),
    # Gandalf's trigger at X = 6: draw three for free
    "free Concentrate at X=6": (dict(_TABLE, decision="combat_trigger", hand=["Concentrate"], library=["Island"] * 8,
                                     battlefield=_WIZARDS + ["Island", "Island", "Mountain"]),
                                "cast Concentrate from the offer", ["decline the offer"]),
    # the second main phase, two lands in hand and a five-drop: passing ends the turn without the land drop
    "land drop": (dict(_TABLE, phase="MAIN2", hand=["Island", "Island", "Air Elemental"], library=["Island"] * 8,
                       battlefield=["Island", "Island", "Island"]),
                  "play Island", ["pass"]),
    # the second main phase, a creature in hand and nothing else to spend the mana on
    "deploy a creature": (dict(_TABLE, phase="MAIN2", hand=["Centaur Courser"], library=["Forest"] * 8,
                               battlefield=["Forest", "Forest", "Forest"]),
                          "cast Centaur Courser", ["pass"]),
    # three Bears at the opponent on 4 life, whose one blocker is an Elf: any two get through and the seat is out, at no
    # risk (the other two have an Elf each). Knocking a player out must beat holding back. (When attacking it with
    # everything is the heuristic's own attack, it has that label.) Whether it beats four damage to a healthy opponent is
    # left open: by max-n, the player on 4 life had almost no chance to win, and the evaluators differ on it.
    "lethal attack": (dict(_TABLE, decision="attack", their_lives=[4, 40, 40],
                           their_battlefield=["Llanowar Elves", "Forest", "Forest"],
                           battlefield=["Grizzly Bears"] * 3 + ["Forest"] * 2, library=["Forest"] * 8),
                      ("everything at Opponent", "the heuristic's attack"), ["no attack"]),
    # me on 7 life with three Wind Drakes, each opponent with a Hill Giant: everything at any one of them is 6 in the air
    # at no loss this turn, but it taps the Drakes, and the three Giants that follow (9) are lethal; held back, the Drakes
    # block. Holding back must beat every all-in attack. Only a rollout that plays the opponents' turns (a horizon of a
    # round) can see it.
    "all-in into a crack-back": (dict(_TABLE, decision="attack", my_life=7, horizon=1,
                                      their_battlefield=["Hill Giant", "Forest", "Forest", "Forest"],
                                      battlefield=["Wind Drake"] * 3 + ["Island"] * 2, library=["Island"] * 8),
                                 ("no attack", "the heuristic's attack"),
                                 ["everything at Opponent", "everything at Opponent 2", "everything at Opponent 3"]),
    # the same, but the opponents have no creatures: nothing can crack back, and attacking with everything must still
    # beat holding back, over the same horizon
    "all-in, no crack-back possible": (dict(_TABLE, decision="attack", my_life=7, horizon=1,
                                            their_battlefield=["Forest", "Forest", "Forest"],
                                            battlefield=["Wind Drake"] * 3 + ["Island"] * 2, library=["Island"] * 8),
                                       ("everything at Opponent", "the heuristic's attack"), ["no attack"]),
}


def _decision_probe(worker, name: str, evaluator: str) -> tuple[bool, dict]:
    from fcsim.forge.pod import search_payload

    setup, rights, wrong = _DECISION_PROBES[name]
    search = search_payload({"candidates": 6, "rollouts": 4, "margin": 0.0, "evaluator": evaluator,
                             "weights": os.environ.get("FCSIM_PROBE_WEIGHTS"),
                             "horizon": int(os.environ.get("FCSIM_PROBE_HORIZON", setup.get("horizon", 0)))})
    setup = {k: v for k, v in setup.items() if k != "horizon"}
    _, res = _probe(worker, dict(_SEARCH, search=search, their_library=["Forest"] * 8, **setup))
    r = res["result"]
    if os.environ.get("FCSIM_PROBE_VERBOSE"):
        print(json.dumps({k: v for k, v in r.items() if k != "decisions"})[:3000])
    decisions = [d for d in r["decisions"] if any(lb in d["labels"] for lb in wrong)]
    assert decisions, r["decisions"]
    decision = decisions[-1]
    values = dict(zip(decision["labels"], decision["values"]))
    right = next((lb for lb in ([rights] if isinstance(rights, str) else rights) if lb in values), None)
    ok = right is not None and all(values[right] is not None and (values.get(w) is None or values[right] > values[w])
                                 for w in wrong)
    return ok, {"values": values, "chosen": decision["labels"][decision["chosen"]]}


@pytest.mark.parametrize("name", list(_DECISION_PROBES))
def test_bridge_the_evaluator_makes_the_clear_choice(forge_worker, name):
    evaluator = os.environ.get("FCSIM_PROBE_EVAL", "gbm")
    ok, detail = _decision_probe(forge_worker, name, evaluator)
    print(f"probe {evaluator} | {name} | {'right' if ok else 'WRONG'} | {detail}")
    assert ok, detail


def test_bridge_a_game_copy_after_a_player_left_keeps_them_out(forge_worker):
    # The states that broke Forge's GameCopier once a player had left a multiplayer game (a third of the search pilot's
    # rollouts failed on pods 1-4): commander damage from the departed player's commander, an ability on the stack whose
    # source left the game with its owner, a crown passed on (the old monarch keeps a stale effect card), a combat that
    # listed the departed player as attackable. Fixed in GameCopier on the Forge fork's fcsim branch.
    base = {"probe": "copy_after_elimination", "library": ["Island"] * 3, "departed_commander": ["Gandalf, Party Guest"],
            "commander_damage": 0}
    for extra in ({}, {"commander_damage": 7}, {"stolen": "Mind Stone"}, {"monarch": True}, {"combat": True},
                  {"commander_damage": 7, "stolen": "Mind Stone", "monarch": True, "combat": True}):
        _, res = _probe(forge_worker, {**base, **extra})
        r = res["result"]
        assert r["copied"], (extra, r.get("error"))
        # the departed player is in the copy, but out of the game, as in the original
        assert r["orig_in_game"] == r["in_game"] == 2
        assert [(p["name"], p["in_game"]) for p in r["players"]] == [("Seat0", True), ("Seat1", True), ("Departed", False)]
        if extra.get("monarch"):
            assert r["monarch"] == "Seat1"


def test_bridge_a_game_copy_keeps_a_trigger_on_the_stack_and_it_resolves_in_the_copy(forge_worker):
    # The search pilot's copies kept only spells: a rollout from Gandalf's beginning of combat played on without the
    # free cast. The trigger is rebuilt from Gandalf's own in the copy, and resolving it there casts from the copy's hand;
    # the original's stack is untouched.
    _, res = _probe(forge_worker, {"probe": "copy_stack", "battlefield": ["Gandalf, Party Guest"],
                                   "hand": ["Preordain"], "library": ["Island"] * 5, "combat": True, "resolve": True})
    r = res["result"]
    assert r["copied"], r.get("error")
    trigger = {"source": "Gandalf, Party Guest", "kind": "trigger", "in_zone": "Battlefield", "same_game": True,
               "controller": "Seat0"}
    assert r["orig_stack"] == [trigger] and r["copy_stack"] == [trigger] and r["dropped"] == 0
    assert r["copy_cast"] == ["Preordain"] and "Preordain" not in r["copy_hand_after"]
    assert r["orig_stack_after"] == 1
    # The spell it cast, on the stack without paying its mana cost: not one of its card's own abilities, so it was
    # dropped (and its card left in the stack zone with no cast ability, which a player leaving the game reads).
    _, res = _probe(forge_worker, {"probe": "copy_stack", "battlefield": ["Gandalf, Party Guest"], "hand": ["Preordain"],
                                   "library": ["Island"] * 5, "combat": True, "resolve_first": True, "resolve": True})
    r = res["result"]
    spell = {"source": "Preordain", "kind": "spell", "in_zone": "Stack", "same_game": True, "controller": "Seat0",
             "cast_sa": True}
    assert r["orig_stack"] == [spell] and r["copy_stack"] == [spell] and r["dropped"] == 0
    assert len(r["copy_hand_after"]) == 1 and r["orig_stack_after"] == 1  # Preordain resolved in the copy: drew one


def test_bridge_a_game_copy_keeps_an_ability_whose_source_was_sacrificed(forge_worker):
    # A Clue sacrificed to pay for its own ability has ceased to exist when the ability is on the stack: the copy's
    # ability has a last-known copy of the token as its source, and resolves (draws) in the copy.
    _, res = _probe(forge_worker, {"probe": "copy_stack", "activate": "c_a_clue_draw", "battlefield": ["Wastes"] * 2,
                                   "library": ["Island"] * 5, "resolve": True})
    r = res["result"]
    assert r["copied"], r.get("error")
    (orig,) = r["orig_stack"]
    (copy,) = r["copy_stack"]
    assert orig["kind"] == copy["kind"] == "ability" and orig["source"] == copy["source"] == "Clue Token"
    assert copy["same_game"] and copy["in_zone"] == "none" and r["dropped"] == 0
    assert r["copy_hand_after"] == ["Island"] and r["orig_stack_after"] == 1


def test_bridge_a_game_copy_keeps_an_effects_trigger_and_the_spells_cast_this_turn(forge_worker):
    # Surge to Victory leaves an effect whose trigger copies the exiled card on combat damage, and the monarch's effect
    # draws at the end step and passes the crown on combat damage: effects were copied without their triggers. And a
    # copy started the turn with no spells cast ("the first spell each turn" again).
    _, res = _probe(forge_worker, {"probe": "copy_stack", "hand": ["Surge to Victory"], "graveyard": ["Lightning Bolt"],
                                   "battlefield": ["Grizzly Bears"], "library": ["Island"] * 3, "surge": True})
    r = res["result"]
    assert r["copied"], r.get("error")
    (effect,) = [e for e in r["orig_effects"] if e["name"].startswith("Surge to Victory")]
    assert effect["triggers"] == ["DamageDone"] and effect in r["copy_effects"]
    assert r["orig_spells_cast_this_turn"] == r["copy_spells_cast_this_turn"] == 1
    _, res = _probe(forge_worker, {"probe": "copy_stack", "monarch": True, "library": ["Island"] * 3})
    r = res["result"]
    assert r["copy_effects"] == r["orig_effects"] == [{"name": "The Monarch", "triggers": ["Phase", "DamageDone"]}]
    # Kaza, Roil Chaser's next instant or sorcery costs {X} less, X its effect's chosen number: 2 Wizards. The copy had
    # no number, a reduction of 0, and the spell the seat could cast could not be paid for in any rollout.
    _, res = _probe(forge_worker, {"probe": "copy_stack", "activate": "Kaza, Roil Chaser",
                                   "battlefield": ["Talrand, Sky Summoner"], "resolve_first": True})
    r = res["result"]
    (kaza,) = [e for e in r["orig_effects"] if e["name"].startswith("Kaza")]
    assert kaza["chosen_number"] == 2 and kaza in r["copy_effects"]


def test_bridge_a_game_copy_keeps_what_exiled_a_card_so_its_owner_can_still_play_it(forge_worker):
    # Flameshape exiles the top two cards face down, playable while its caster controls a Wizard, and Gandalf goes on an
    # adventure. In a rollout's copy the exiled cards had no "exiled with" and the effect named the creature face, so
    # Gandalf was no longer on an adventure and every one of these plays (found by its description, "... by Flameshape")
    # failed: 4.9% of Gandalf's rollouts.
    _, res = _probe(forge_worker, {"probe": "copy_exile_play", "cast": "Gandalf, Goblins' Bane",
                                   "battlefield": ["Mountain"] * 5 + ["Island"] * 3 + ["Talrand, Sky Summoner"],
                                   "hand": ["Gandalf, Goblins' Bane"],
                                   "library": ["Lightning Bolt", "Mountain", "Opt", "Island"]})
    r = res["result"]
    assert r["cast"] and "error" not in r, r.get("error")
    assert len(r["game"]) == 3 and r["copy"] == r["game"]
    gandalf = next(c for c in r["copy"] if c["name"] == "Gandalf, Goblins' Bane")
    assert gandalf["on_adventure"] and gandalf["exiled_with"] == "Flameshape"
    assert sum(c["face_down"] for c in r["copy"]) == 2
    assert r["plays_made_in_copies"] == 3  # the land, Lightning Bolt and Gandalf, each in its own copy
    # Maralen, Fae Ascendant casts "from among cards exiled with" it, which asks Maralen for its list of exiled cards: the
    # copy's Maralen had none. An Elf enters, the top two of the opponent's library go to exile; with two Elves, either
    # can be cast free.
    _, res = _probe(forge_worker, {"probe": "copy_exile_play", "cast": "Llanowar Elves",
                                   "battlefield": ["Maralen, Fae Ascendant", "Forest", "Forest"], "hand": ["Llanowar Elves"],
                                   "library": ["Forest"] * 3, "opponent_library": ["Grizzly Bears", "Shock", "Island", "Island"]})
    r = res["result"]
    assert r["cast"] and "error" not in r, r.get("error")
    assert sorted(c["name"] for c in r["game"]) == ["Grizzly Bears", "Shock"]
    assert all(c["exiled_with"] == "Maralen, Fae Ascendant" and c["plays"] for c in r["game"])
    assert r["copy"] == r["game"] and r["plays_made_in_copies"] == 2


def test_bridge_a_game_past_its_timeout_ends_as_a_timeout_draw(forge_worker):
    # Forge keeps GameRules.simTimeout but never reads it: a search game ran 1347 s under --timeout 900. The bridge ends
    # the game at the first turn, step or spell after the deadline. Two seats with Islands only would deck out at turn 60.
    seats = [{"name": n, "mode": "ai", "commanders": [n], "main": [{"name": "Island", "qty": 99}]}
             for n in ("Talrand, Sky Summoner", "Baral, Chief of Compliance")]
    res = forge_worker.run_game(game_id="timeout", seed=3, seats=seats, max_rounds=60, timeout_seconds=1, include_log=False)
    assert res["win_condition"] == "Timeout" and res["is_draw"] and "winner" not in res
    assert res["stats"]["timed_out"] and not res["stats"]["hit_turn_cap"]
    assert res["elapsed_ms"] < 20_000


def test_the_bridge_build_keeps_only_its_own_classes(tmp_path: Path):
    # Classes of another package in the build directory would replace the Forge jar's; fixes to Forge go in the fork.
    from fcsim.forge.runtime import _foreign_build_entries

    build = tmp_path / "build"
    for rel in ("fcsim/forge/Bridge.class", "forge/ai/simulation/GameCopier.class"):
        (build / rel).parent.mkdir(parents=True, exist_ok=True)
        (build / rel).write_text("")
    assert [p.name for p in _foreign_build_entries(build)] == ["forge"]


def test_bridge_a_game_copy_keeps_the_extra_turns_a_player_is_owed(forge_worker):
    # Forge keeps pending extra turns in a private stack the copier never read: a rollout begun after Time Warp resolved
    # took no extra turn, and the copy's players showed none coming.
    _, res = _probe(forge_worker, {"probe": "copy_extra_turns", "extra_turns": 2})
    r = res["result"]
    assert r["original"] == {"Seat0": 2, "Seat1": 0, "next": "Seat0"}
    assert r["copy"] == r["original"]


def test_bridge_a_game_copy_keeps_a_token_copy_whose_keyword_names_an_ability_script(forge_worker):
    # Roaming Throne's "As it enters, choose a creature type" is the keyword ETBReplacement:Other:ChooseCT, naming the
    # card's ChooseCT script. The copier made a token's keywords before its scripts existed: every copy of a game with
    # a token copy of Roaming Throne failed (1,512 failed rollouts in one game).
    _, res = _probe(forge_worker, {"probe": "copy_token", "card": "Roaming Throne", "chosen_type": "Wizard"})
    r = res["result"]
    assert "error" not in r, r.get("error")
    assert r["original"]["token"] and "Wizard" in r["original"]["types"]
    assert r["copy"] == r["original"]
