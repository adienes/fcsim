"""Tests for the MTG Forge + LLM hybrid simulator modules (no live LLM calls)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.agents import Budget, BudgetExceeded, LimitReached, Reply, RunnerError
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

    # Budget exceeded falls back cleanly to Forge AI and stays in fallback mode, and says why in the decisions log
    r3 = agent.decide({"decision": "declare_attackers", "state": sample_state, "attackers": [], "defenders": []})
    assert r3["fallback_ai"] is True and r3["reason"] == "budget: limit hit"
    assert agent.budget_exhausted is True
    assert agent.calls == 2
    assert agent.fallbacks == 1
    logged = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert len(logged) == 3 and logged[2]["fallback"] == "budget: limit hit" and logged[2]["decision"] == "declare_attackers"
    assert dict(agent.fallback_reasons) == {"budget: limit hit": 1}


_QUOTA = ("agy failed (ERROR): Individual quota reached. Please upgrade your subscription to increase your limits. "
          "Resets in 1h2m3s.: RESOURCE_EXHAUSTED (code 429)")
_MULLIGAN = {"decision": "mulligan", "state": {"round": 0, "turn": 0, "phase": "NONE", "players": [], "hand": [], "stack": []},
             "cards_to_bottom_if_keep": 0, "first_player": "Gandalf"}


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
    runner = ScriptedRunner([RunnerError(_QUOTA), {"keep": True, "why": "Lands and a Signet."}])
    agent = SeatAgent(seat_index=0, name="Gandalf", runner=runner, system_prompt="", wait_for_limit=True, sleep=slept.append)
    assert agent.decide(_MULLIGAN)["keep"] is True
    assert slept == [3723 + 120] and len(runner.prompts) == 2 and agent.fallbacks == 0 and agent.calls == 1


def test_every_fallback_keeps_its_reason(tmp_path: Path):
    runner = ScriptedRunner([RunnerError("agy did not return JSON (exit 1): boom")])
    log_path = tmp_path / "decisions.jsonl"
    agent = SeatAgent(seat_index=2, name="Gandalf", runner=runner, system_prompt="", decisions_log=log_path)
    assert agent.decide(_MULLIGAN)["reason"].startswith("model error: agy did not return JSON")
    assert agent.decide({"decision": "no_such_decision", "state": {}})["reason"] == "no schema for the decision 'no_such_decision'"
    assert agent.fallbacks == 2 and len(agent.fallback_reasons) == 2
    assert [json.loads(line)["seat"] for line in log_path.read_text(encoding="utf-8").splitlines()] == [2, 2]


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


def test_stream_json_helpers_and_mock_session(tmp_path: Path):
    import stat
    from fcsim.agents.stream import PersistentStreamRunner, extract_json_object, validate_against_schema
    from fcsim.forge.agent import _SCHEMAS

    assert extract_json_object('```json\n{"action": "pass", "why": "hold"}\n```') == {"action": "pass", "why": "hold"}
    assert extract_json_object('Sure: {"number": 5, "why": "kill board"}') == {"number": 5, "why": "kill board"}
    assert validate_against_schema({"action": "pass", "why": "ok"}, _SCHEMAS["choose_action"]) is None
    assert validate_against_schema({"action": "bogus", "why": "ok"}, _SCHEMAS["choose_action"]) is not None
    assert validate_against_schema({"action": "pass"}, _SCHEMAS["choose_action"]) is not None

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
        "        resp = json.dumps({'action': 'pass', 'why': f'turn {turn}'})\n"
        "    out = {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': resp, 'total_cost_usd': 0.01 * turn, 'usage': {'input_tokens': 100, 'output_tokens': 20}}\n"
        "    print(json.dumps(out), flush=True)\n",
        encoding="utf-8",
    )
    fake_claude.chmod(fake_claude.stat().st_mode | stat.S_IEXEC)

    budget = Budget(max_calls=20, max_cost_usd=5.0)
    with PersistentStreamRunner("claude", budget=budget, max_turns=2, executable=str(fake_claude)) as r:
        r1 = r.ask("sys", "p1", schema=_SCHEMAS["choose_action"])
        assert r1.data == {"action": "pass", "why": "turn 1"}
        assert r1.cost_usd == pytest.approx(0.01)
        assert r.sessions_started == 1

        # Turn 2 triggers 1 repair turn -> total turns_in_session becomes 3 >= max_turns(2)
        r2 = r.ask("sys", "p2", schema=_SCHEMAS["choose_action"])
        assert r2.data == {"action": "pass", "why": "turn 3"}
        assert r2.cost_usd == pytest.approx(0.02)
        assert r.sessions_started == 1

        # Next call recycles into a fresh process!
        r3 = r.ask("sys", "p3", schema=_SCHEMAS["choose_action"])
        assert r3.data == {"action": "pass", "why": "turn 1"}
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
        "    out = {'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({'keep': True, 'why': f'agy {turn}'}), 'usage': {'input_tokens': 500 * turn, 'output_tokens': 25 * turn, 'cache_read_tokens': 400 * (turn - 1)}}}\n"
        "    print(json.dumps(out), flush=True)\n",
        encoding="utf-8",
    )
    fake_agy.chmod(fake_agy.stat().st_mode | stat.S_IEXEC)

    with PersistentStreamRunner("agy", budget=Budget(max_calls=20, max_cost_usd=None), max_turns=5, executable=str(fake_agy)) as a:
        a1 = a.ask("sys", "mull1", schema=_SCHEMAS["mulligan"])
        a2 = a.ask("sys", "mull2", schema=_SCHEMAS["mulligan"])
        assert a1.data == {"keep": True, "why": "agy 1"}
        assert a2.data == {"keep": True, "why": "agy 2"}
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


def test_a_free_cast_offer_says_forge_has_checked_it_is_legal():
    note = "Forge has already checked the conditions: every card offered here meets them now."
    confirm = format_decision_prompt({"decision": "confirm", "source": "Gandalf, Party Guest",
                                      "message": "Do you want to play Jeskai Revelation?", "note": note, "state": {}})
    entity = format_decision_prompt({"decision": "choose_entity", "source": "Gandalf, Party Guest", "title": "Select a card to play",
                                     "optional": True, "note": note, "state": {},
                                     "options": [{"index": 0, "name": "Time Warp", "controller": "Gandalf", "zone": "Hand"}]})
    assert note in confirm and note in entity
    assert note not in format_decision_prompt({"decision": "confirm", "source": "X", "message": "Pay {2}?", "state": {}})
