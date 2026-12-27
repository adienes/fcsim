"""Tests for the MTG Forge + LLM hybrid simulator modules (no live LLM calls)."""

from __future__ import annotations

import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from fcsim.agents import Budget, BudgetExceeded, FakeRunner, LimitReached, Reply, RunnerError
from fcsim.cli import parser
from fcsim.forge.analysis.against import render_against
from fcsim.forge.analysis.aggregate import aggregate_forge
from fcsim.forge.analysis.directory import load_games
from fcsim.forge.analysis.report import render_report
from fcsim.forge.analysis.significance import wilson_ci
from fcsim.forge.batch.decks import PodDeck, piloted_seats
from fcsim.forge.batch.pod import play_batch
from fcsim.forge.batch.settings import PlaySettings
from fcsim.forge.seat.frames import DECISIONS, answer_schema, check_answer
from fcsim.forge.seat.pilots import RandomPilot, RecordMismatch, SeatAgent, recorded_answers
from fcsim.forge.seat.prompt import build_system_prompt, clean_text, format_decision_prompt, format_state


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


def test_piloted_seats():
    names = ["Gandalf", "Anhelo", "Rakdos", "Zurzoth"]
    assert piloted_seats("none", names) == set()
    assert piloted_seats("ai", names) == set()
    assert piloted_seats("all", names) == {0, 1, 2, 3}
    assert piloted_seats("0", names) == {0}
    assert piloted_seats("0,2", names) == {0, 2}
    assert piloted_seats("gandalf,zurz", names) == {0, 3}
    with pytest.raises(ValueError):
        piloted_seats("9", names)
    with pytest.raises(ValueError):
        piloted_seats("nonexistent", names)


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


def test_a_spent_budget_stops_the_game_instead_of_handing_it_to_forge(tmp_path: Path):
    # A spent budget once fell back to Forge's AI for the rest of the game, and with a shared budget for the rest of the run:
    # Forge against Forge, recorded as the pilots' games. A budget of two calls: the third decision halts.
    budget = Budget(max_calls=2, max_cost_usd=None)
    runner = FakeRunner([{"choices": [0], "why": "Three lands and Sol Ring."}, {"choices": [0], "why": "Play Island for turn."}],
                        budget=budget)
    log_path = tmp_path / "decisions.jsonl"
    agent = SeatAgent(seat_index=0, name="Gandalf", runner=runner,
                      system_prompt=build_system_prompt("Gandalf", ["Gandalf, Party Guest"]), decisions_log=log_path)
    assert agent.decide(_MULLIGAN)["choices"] == [0]
    assert agent.decide(_frame("choose_action", ["Play Island", "Pass priority (go on to the next step)"]))["choices"] == [0]
    with pytest.raises(BudgetExceeded, match="limit of 2 model calls"):
        agent.decide(_ATTACK)
    assert (agent.calls, agent.fallbacks) == (2, 0)
    assert len(log_path.read_text(encoding="utf-8").splitlines()) == 2  # no fallback written for the halted decision


def test_a_game_broken_off_goes_on_from_its_recorded_answers(tmp_path: Path):
    def agent(answers: list[dict], log: str, **kw) -> SeatAgent:
        return SeatAgent(seat_index=0, name="Gandalf", runner=FakeRunner(answers), system_prompt="sys", decisions_log=tmp_path / log, **kw)

    play = _frame("choose_action", ["Play Island", "Pass priority (go on to the next step)"])
    first = agent([{"choices": [0], "why": "Keep.", "plan": "Ramp, then Gandalf."}, {"choices": [0], "why": "Land."}], "a.jsonl")
    first.decide(_MULLIGAN), first.decide(play), first.decide({"decision": "no_such"})  # the last one goes to Forge's AI
    with (tmp_path / "a.jsonl").open("a", encoding="utf-8") as fh:
        fh.write('{"seat": 0, "seat_na')  # the kill came as a line was written
    past = recorded_answers(tmp_path / "a.jsonl")["Gandalf"]
    assert len(past) == 3
    again = agent([{"number": 7, "why": "All in."}], "b.jsonl", recorded=past)
    assert again.decide(_MULLIGAN)["choices"] == [0] and again.decide(play)["choices"] == [0]
    assert again.decide({"decision": "no_such"})["fallback_ai"] and not again.runner.asked  # nothing asked so far
    assert again.decide(_X)["number"] == 7
    assert "Ramp, then Gandalf." in again.runner.asked[0]["prompt"]  # the plan outlives the break
    assert (again.calls, again.fallbacks, again.cost_usd) == (3, 1, pytest.approx(0.03))  # the whole game's
    a, b = ((tmp_path / name).read_text(encoding="utf-8").splitlines() for name in ("a.jsonl", "b.jsonl"))
    assert b[:3] == a[:3] and len(b) == 4  # so a second break goes on from the second log
    turned = _frame("choose_action", ["Pass priority (go on to the next step)", "Play Island"])  # the same options, reordered
    other = agent([], "d.jsonl", recorded=recorded_answers(tmp_path / "b.jsonl")["Gandalf"])
    assert other.decide(_MULLIGAN)["choices"] == [0] and other.decide(turned)["choices"] == [1]
    with pytest.raises(RecordMismatch, match="now asked choose_number"):
        agent([], "c.jsonl", recorded=recorded_answers(tmp_path / "b.jsonl")["Gandalf"]).decide(_X)


def test_engine_text_reads_as_a_player_would_read_it():
    # Forge's texts carry a literal backslash-n, "CARDNAME", card ids and a trailing note of what set a trigger off; until
    # 2026-12-19 the prompt showed them raw ("[Card: Flameshape (523), Activator: Gandalf, SpellAbility: Look at ...]").
    assert clean_text("Flying\\nWhen CARDNAME enters, draw a card.", "Wall of Omens") == "Flying When Wall of Omens enters, draw a card."
    assert clean_text("It gains skulk until end of turn. [Attacker: MacCready, Lamplight Mayor (748)]") == (
        "It gains skulk until end of turn. (attacker: MacCready, Lamplight Mayor)")
    assert clean_text("It deals 1 damage to each opponent. [Card: Flameshape (523), Activator: Gandalf, SpellAbility: Look at "
                      "the top two cards of your library.]") == "It deals 1 damage to each opponent. (set off by: Flameshape)"
    assert clean_text("Return target spell to its owner's hand. (Targeting: [[Wrenn and Seven (700)]]) [Zone Changer: Venser, "
                      "Shaper Savant (589)]") == "Return target spell to its owner's hand. (Targeting: Wrenn and Seven)"
    assert clean_text("You may cast an instant or sorcery spell. [Phase: Gandalf]") == "You may cast an instant or sorcery spell."


def test_the_state_shows_extra_turns_effects_exile_goad_and_a_blocked_attacker_without_blockers():
    # Sent or knowable all along and not shown until 2026-12-19: the extra turns a player is owed, the effects cards made
    # (Surge to Victory's), exile (a suspended card's time counters), goad, and an attacker whose blockers left combat,
    # which read "(unblocked)".
    state = {**_STATE, "extra_turn": True, "players": [
        {"name": "Gandalf", "life": 30, "alive": True, "hand_count": 2, "extra_turns": 2,
         "effects": ["Surge to Victory's Effect: Whenever a creature you control deals combat damage to a player this turn, "
                     "copy the exiled card."],
         "exile": ["Time Warp", "Rampaging Baloths (time 3)"],
         "battlefield": [{"name": "Gandalf, Party Guest", "types": "Legendary Creature - Avatar Wizard", "power": 3,
                          "toughness": 4, "goaded_by": "Alela"}]}],
        "combat": [{"controller": "Gandalf", "attacker": "Gandalf, Party Guest", "power": 3, "toughness": 4,
                    "defender": "Omnath", "blockers": [], "blocked": True}]}
    text = format_state(state)
    assert "(an extra turn)" in text and "| 2 extra turns to come" in text
    assert "  Effects: Surge to Victory's Effect: Whenever a creature you control deals combat damage" in text
    assert "  Exile (2): Time Warp, Rampaging Baloths (time 3)" in text
    assert "goaded by Alela" in text
    assert "-> Omnath (blocked; its blockers have left combat)" in text


def test_a_conversation_is_shown_each_card_s_text_once():
    # Permanents were names only: a card newer than the model's training was a name it could not read. Each card's text is
    # shown the first time it is on the table in a conversation, again after the runner starts a new one; basic lands and
    # the cards in hand (shown in full anyway) are not.
    def state(*names: str) -> dict:
        texts = {"Bastion of Remembrance": "When CARDNAME enters, create a 1/1 Human Soldier token.",
                 "Horn of Gondor": "{3}, {T}: Create X 1/1 Human Soldier tokens.", "Forest": "({T}: Add {G}.)",
                 "Counterspell": "Counter target spell."}
        board = [{"name": n, "types": "Basic Land - Forest" if n == "Forest" else "Artifact", "text": texts[n]} for n in names]
        return {**_STATE, "players": [{"name": "Caesar", "life": 40, "alive": True, "hand_count": 0, "battlefield": board}],
                "hand": [{"name": "Counterspell", "mana_cost": "{U}{U}", "types": "Instant", "oracle_text": "Counter target spell."}]}

    class Conversations(FakeRunner):
        def __init__(self, answers, new):
            super().__init__(answers)
            self.new = list(new)

        def starts_session(self, system: str) -> bool:
            return self.new.pop(0)

    runner = Conversations([{"choices": [0], "why": ""}] * 3, new=[True, False, True])
    agent = SeatAgent(seat_index=0, name="Gandalf", runner=runner, system_prompt="")
    for names in (("Bastion of Remembrance", "Forest", "Counterspell"), ("Bastion of Remembrance", "Horn of Gondor"),
                  ("Bastion of Remembrance",)):
        agent.decide({**_frame("choose_action", ["Pass priority"]), "state": state(*names)})
    first, second, third = (a["prompt"] for a in runner.asked)
    assert "  Bastion of Remembrance: When Bastion of Remembrance enters, create a 1/1 Human Soldier token." in first
    assert "Forest: (" not in first and "  Counterspell: " not in first
    assert "Bastion of Remembrance: When" not in second and "  Horn of Gondor: {3}, {T}: Create X" in second
    assert "  Bastion of Remembrance: When" in third  # a new conversation has none of it


def test_a_seat_s_plan_is_shown_with_its_later_decisions_whatever_its_conversation_keeps(tmp_path: Path):
    # A seat's only memory was its conversation: restarted every --session-turns decisions by the CLI runners, never kept by
    # the others, so what a pilot remembered depended on its model. The latest plan it gave is shown with each decision.
    runner = FakeRunner([{"choices": [0], "why": "", "plan": "Hold Time Warp until Alania is down, then chain it."},
                         {"choices": [0], "why": ""},
                         {"choices": [0], "why": "", "plan": "Race: cast Surge on Savage Beating next combat."},
                         {"choices": [0], "why": ""}])
    log = tmp_path / "decisions.jsonl"
    agent = SeatAgent(seat_index=0, name="Gandalf", runner=runner, system_prompt="", decisions_log=log)
    for rnd in (3, 3, 4, 5):
        agent.decide({**_frame("choose_action", ["Pass priority"]), "state": {**_STATE, "round": rnd}})
    prompts = [a["prompt"] for a in runner.asked]
    assert "YOUR PLAN" not in prompts[0]
    assert "YOUR PLAN (as you wrote it in round 3): Hold Time Warp until Alania is down, then chain it." in prompts[1]
    assert "YOUR PLAN (as you wrote it in round 3): Hold Time Warp" in prompts[2]
    assert "YOUR PLAN (as you wrote it in round 4): Race: cast Surge on Savage Beating next combat." in prompts[3]
    records = [json.loads(line) for line in log.read_text().splitlines()]
    assert [r.get("plan") for r in records] == ["Hold Time Warp until Alania is down, then chain it.", None,
                                                "Race: cast Surge on Savage Beating next combat.", None]
    assert "plan" in answer_schema(_frame("choose_action", ["Pass priority"]))["properties"]


def test_the_state_says_which_hidden_cards_the_seat_knows():
    state = {**_STATE, "players": [
        {"name": "Gandalf", "life": 40, "alive": True, "hand_count": 2,
         "known_library": [{"name": "Wastes", "from_bottom": 1}, {"name": "Time Warp", "from_top": 1},
                           {"name": "Island", "from_top": 2}, {"name": "Opt", "from_top": 11}]},
        {"name": "Isshin", "life": 40, "alive": True, "hand_count": 5, "known_hand": ["Aurelia, the Law Above"],
         "known_library": [{"name": "Grizzly Bears", "from_top": 1}]}]}
    text = format_state(state)
    assert "  Your library, cards you know: top: Time Warp; 2nd from the top: Island; 11th from the top: Opt; bottom: Wastes" in text
    assert "  Their library, cards you know: top: Grizzly Bears" in text
    assert "  In their hand, cards you know: Aurelia, the Law Above" in text


class _OnePool:
    """A pool whose one worker asks the pilot of the first seat `asks` times and then ends the game."""

    size = 1

    def __init__(self, asks: int) -> None:
        self.asks = asks

    @contextmanager
    def worker(self):
        yield self

    def run_game(self, *, game_id, seed, seats, on_decision, **_):
        for _ in range(self.asks):
            on_decision({**_MULLIGAN, "seat": 0})
        return {"kind": "game_result", "game_id": game_id, "seed": seed, "winner": seats[0]["name"], "is_draw": False,
                "stats": {"rounds": 1, "seats": []}}


def _play_batch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, asks: int, games: int, budget: Budget, runner, echo=lambda line: None, compact: bool = False, **given) -> dict:
    monkeypatch.setattr("fcsim.forge.batch.pod.load_pod_decks", lambda paths, *_, **__: [PodDeck(f"Deck{p}", p, [], []) for p in paths])
    return play_batch(["0", "1"], None, PlaySettings(workers=1, shuffle_seats=False, compact_jsonl=compact), games=games, seed=1, budget=budget, out_root=tmp_path,
                      pool=_OnePool(asks), runners=lambda i: runner, echo=echo, **given)


def test_a_halted_pilot_stops_the_batch_and_its_game_is_not_a_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Once the budget is spent, the game is recorded as stopped, the games not begun are not played, and nothing is
    counted as won."""
    budget = Budget(max_calls=4, max_cost_usd=None)
    summary = _play_batch(tmp_path, monkeypatch, asks=3, games=3, budget=budget, echo=lambda line: None,
                    runner=FakeRunner([{"choices": [0], "why": "Keep."}] * 9, budget=budget))
    assert summary["games"] == 1 and summary["stopped"] == 1  # game 1 played (3 calls); game 2 halted at its 2nd call
    assert summary["halted"] and "limit of 4 model calls" in summary["halted"][0]
    stopped = [json.loads(p.read_text()) for p in tmp_path.rglob("result.json") if "stopped" in p.read_text()]
    assert len(stopped) == 1 and stopped[0]["stopped"].startswith("BudgetExceeded:")
    assert len(list(tmp_path.rglob("result.json"))) == 2  # the third game was never begun


@pytest.mark.parametrize("compact", [False, True])
def test_a_batch_broken_off_goes_on_in_its_own_directory_and_pays_for_nothing_twice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, compact: bool):
    """An evolution's batch was played from its beginning after a limit, the games that had ended too (found in a review, 2026-12-25)."""
    keep = {"choices": [0], "why": "Keep."}

    def play(calls: int) -> tuple[dict, Budget, list[str]]:
        budget, lines = Budget(max_calls=calls, max_cost_usd=None), []
        return _play_batch(tmp_path, monkeypatch, asks=3, games=3, budget=budget, runner=FakeRunner([keep] * 9, budget=budget), echo=lines.append,
                           compact=compact, go_on=True), budget, lines

    first, budget, _ = play(4)
    assert first["games"] == 1 and first["stopped"] == 1 and budget.calls == 4  # the first game, and one answer of the second
    summary, budget, lines = play(99)
    assert summary["directory"] == first["directory"] and summary["games"] == 3 and not summary["stopped"]
    assert budget.calls == 5 and lines[0].startswith("2 game(s) of 3, the others being played")  # two more of the second, and the third
    games = load_games([tmp_path])
    assert sorted((g["game_id"], g["llm"]["calls"]) for g in games) == [("game-001", 3), ("game-002", 3), ("game-003", 3)]
    logs = [log for log in tmp_path.rglob("*.jsonl") if "results" not in log.name]
    assert len(logs) == 3 and all(len(log.read_text().splitlines()) == 3 for log in logs)
    assert play(99)[1].calls == 0  # all done
    assert _play_batch(tmp_path, monkeypatch, asks=1, games=2, budget=Budget(max_cost_usd=None), runner=FakeRunner([keep] * 9), go_on=True)["directory"] != first["directory"]


def test_a_game_that_cannot_go_on_from_its_record_is_played_again_from_its_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    keep, budget = {"choices": [0], "why": "Keep."}, Budget(max_calls=2, max_cost_usd=None)
    first = _play_batch(tmp_path, monkeypatch, asks=3, games=1, budget=budget, runner=FakeRunner([keep] * 9, budget=budget))
    (log,) = tmp_path.rglob("decisions.jsonl")
    log.write_text(log.read_text().replace('"mulligan"', '"confirm"'))
    budget, lines = Budget(max_cost_usd=None), []
    again = _play_batch(tmp_path, monkeypatch, asks=3, games=1, budget=budget, runner=FakeRunner([keep] * 9, budget=budget), go_on=True, echo=lines.append)
    assert first["stopped"] == 1 and again["games"] == 1 and budget.calls == 3 and any("played again from the start" in line for line in lines)
    assert log.with_suffix(".unusable").is_file() and len(log.read_text().splitlines()) == 3


def test_a_game_with_unpriced_calls_records_its_cost_as_unknown_not_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    class Unpriced(FakeRunner):
        def ask(self, *args, **kwargs):
            reply = super().ask(*args, **kwargs)
            reply.cost_usd = None
            return reply

    lines: list[str] = []
    _play_batch(tmp_path, monkeypatch, asks=1, games=1, budget=Budget(max_calls=10, max_cost_usd=None), echo=lines.append,
          runner=Unpriced([{"choices": [0], "why": "Keep."}]))
    (result,) = [json.loads(p.read_text()) for p in tmp_path.rglob("result.json")]
    assert result["llm"]["estimated_cost_usd"] is None and result["llm"]["by_seat"]["Deck0"]["unpriced_calls"] == 1
    assert any("LLM 1 calls (cost unknown)" in line for line in lines)
    assert "not counting 1 game(s) with unpriced calls" in render_report(aggregate_forge([tmp_path]))
    (log,) = tmp_path.rglob("decisions.jsonl")
    again = SeatAgent(seat_index=0, name="Deck0", runner=FakeRunner([]), system_prompt="", recorded=recorded_answers(log)["Deck0"])
    again.decide({**_MULLIGAN, "seat": 0})
    assert again.unpriced_calls == 1  # a game that went on from its record said it had cost nothing (found in a review, 2026-12-25)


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
            "ai_fallbacks": 0, "fallback_reasons": {}, "dropped_casts": {"cost unpayable: Frantic Search": 3},
            "unasked": {"passed: nothing to play": 41}}
    (d / "result.json").write_text(json.dumps(
        {"kind": "game_result", "winner": "Gandalf", "stats": {"rounds": 5, "seats": [seat]}}), encoding="utf-8")
    summary = aggregate_forge([tmp_path / "batch"])
    assert summary["dropped_casts"] == {"Gandalf: cost unpayable: Frantic Search": 3} and summary["unasked"] == {"passed: nothing to play": 41}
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
    assert "1 more stopped part way, left out" in rendered and "model error: agy did not return JSON" in rendered


def test_cli_parses_forge_subcommands():
    p = parser()
    a1 = p.parse_args(["forge", "setup"])
    assert a1.command == "forge" and a1.forge_action == "setup"

    a2 = p.parse_args(["forge", "pod", "d1.txt", "d2.txt", "--games", "10", "--workers", "4", "--llm", "0"])
    assert a2.games == 10 and a2.workers == 4 and a2.llm == "0"

    assert a2.pilot == "llm" and p.parse_args(["forge", "pod", "d1.txt", "d2.txt", "--pilot", "random"]).pilot == "random"

    a3 = p.parse_args(["forge", "report", "games/batch1", "--deck", "gandalf"])
    assert a3.deck == "gandalf"


def test_an_option_to_write_a_name_needs_the_name():
    frame = {"decision": "choose_entity", "options": [{"index": 0, "label": "Shock"}, {"index": 1, "label": "Another card", "write": True}], "min": 1, "max": 1}
    assert "name" in answer_schema(frame)["properties"] and "name" not in answer_schema({**frame, "options": frame["options"][:1]})["properties"]
    assert check_answer(frame, {"choices": [1], "why": ""}) == "option 1 needs the card's name in `name`"
    assert check_answer(frame, {"choices": [1], "name": "Opt", "why": ""}) is None and check_answer(frame, {"choices": [0], "why": ""}) is None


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

    from fcsim.agents.schemas import extract_json_object, validate_against_schema
    from fcsim.agents.stream import PersistentStreamRunner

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


@pytest.mark.parametrize("times", [2, 99])
def test_a_session_that_cannot_reach_its_server_waits_and_then_stops_the_game(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, times: int) -> None:
    # The machine woke, `agy` said it was not logged in, and Forge's AI made four of a pilot's decisions (2026-12-24)
    from fcsim.agents import stream
    from fcsim.agents.runner import Halt

    count = tmp_path / "count"
    count.write_text("0")
    agy = tmp_path / "agy"
    agy.write_text(f"""#!{sys.executable}
import json, pathlib, sys
count = pathlib.Path({str(count)!r}); n = int(count.read_text()); count.write_text(str(n + 1))
if n < {times}:
    sys.exit("Error: authentication required. Run 'agy' to log in, then retry." if n % 2 else 'error: invalid model selection (--model "gemini-helium-medium")')
print(json.dumps({{"event": "init"}}), flush=True)
for _ in sys.stdin:
    print(json.dumps({{"event": "result", "result": {{"status": "SUCCESS", "response": json.dumps({{"choice": 1}})}}}}), flush=True)
""")
    agy.chmod(0o755)
    waited: list[float] = []
    monkeypatch.setattr(stream.time, "sleep", lambda s: waited.append(s) if s >= 1 else None)  # subprocess waits in milliseconds too
    schema = {"type": "object", "properties": {"choice": {"type": "integer"}}, "required": ["choice"]}
    with stream.PersistentStreamRunner("agy", budget=Budget(max_calls=20, max_cost_usd=None), executable=str(agy)) as runner:
        if times == 2:
            assert runner.ask("system", "prompt", schema=schema).data == {"choice": 1} and waited == [30, 90]
        else:
            with pytest.raises(Halt, match="authentication required"):
                runner.ask("system", "prompt", schema=schema)
            assert waited == [30, 90, 180]


def test_forge_dir_strict_fork_no_fallbacks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fcsim.forge.engine.install import ForgeError, forge_dir, forge_jar, forge_workdir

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
        {**_ATTACK, "decision": "choose_mana", "title": "What to tap for mana now"},
        _frame("choose_payment", ["Tap Island: you could still cast Shock", "Tap Mountain: you could still cast Opt"]),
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
    from fcsim.agents.schemas import validate_against_schema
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
    from fcsim.agents.schemas import validate_against_schema
    frame = _frame("choose_cards", ["a", "b", "c"], 1, 2)
    schema = answer_schema(frame)
    assert validate_against_schema({"choices": [0, 2], "why": ""}, schema) is None
    assert "at most 2" in validate_against_schema({"choices": [0, 1, 2], "why": ""}, schema)
    assert "at least 1" in validate_against_schema({"choices": [], "why": ""}, schema)
    assert "at most 2" in validate_against_schema({"choices": [3], "why": ""}, schema)
    assert "repeated" in validate_against_schema({"choices": [1, 1], "why": ""}, schema)
    assert validate_against_schema({"choices": [1, 1], "why": ""}, answer_schema({**frame, "repeats": True})) is None


def _forge_worker():
    from fcsim.forge.engine.install import ForgeError, find_java_bin, forge_dir
    from fcsim.forge.engine.worker import ForgeWorker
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


@pytest.mark.parametrize("lands, payable", [([], False), (["Island"], True)])
def test_bridge_a_paid_cast_an_effect_offers_says_whether_it_can_be_paid_now(forge_worker, lands, payable):
    # Gale's cast is paid. Offered as "legal now" while tapped out, a pilot cast Gale's Brainstorm and it was dropped as
    # unpayable (2026-12-19 Sonnet suite).
    frames, _ = _probe(forge_worker, {"probe": "play_offer", "offer": ["Brainstorm"], "battlefield": ["Gale, Waterdeep Prodigy", *lands]},
                       pick=lambda f: {"choices": [1], "why": "keep it"})
    cast = frames[0]["options"][0]
    assert cast["label"] == "Cast Brainstorm, paying its mana cost {U}" and cast["payable_now"] is payable and cast["costs_now"] == "{U}"

@pytest.mark.parametrize("statue, lands, extra_turns", [(False, 6, 2), (True, 8, 0), (True, 12, 2)])
def test_bridge_surge_to_victory_casts_a_copy_for_each_creature_that_connects_and_a_tax_applies_to_each(
        forge_worker, statue, lands, extra_turns):
    # The deck's kill: Surge exiles Time Warp, and each creature that deals combat damage casts a copy without paying its
    # mana cost; tapped out, both are cast. Under God-Pharaoh's Statue every spell Gandalf casts costs {2} more, the free
    # copies too (CR 601.2f): Surge costs 8, and each copy 2 that a tapped-out Gandalf can't pay. That was pod 1209 of the
    # 2026-12-19 Sonnet suite, where both copies were refused, found by replaying the game from its decisions.
    def pilot(frame: dict) -> dict:
        options = frame["options"]
        if frame["decision"] == "choose_cards" and frame["title"].startswith("Order"):
            return {"choices": list(range(len(options))), "why": ""}
        want = "Cast Surge to Victory" if frame["decision"] == "choose_action" else "Time Warp" if frame["source"] == "Surge to Victory" else "(you)"
        return {"choices": [next(o["index"] for o in options if want in o["label"])], "why": ""}

    frames, res = _probe(forge_worker, {"probe": "play", "battlefield": ["Mountain"] * lands + ["Grizzly Bears", "Hill Giant"],
                                        "hand": ["Surge to Victory"], "graveyard": ["Time Warp"],
                                        "their_battlefield": ["God-Pharaoh's Statue"] if statue else [],
                                        "combat_damage": ["Grizzly Bears", "Hill Giant"]}, pilot)
    assert res["extra_turns"] == extra_turns and res["ai_fallbacks"] == 0, res
    assert res["their_life"] == 20 - (2 + 5) - (3 + 5)  # each creature +5/+0, Time Warp's mana value
    assert res["zones"]["exile"] == ["Time Warp"] and all("(tapped)" in c for c in res["zones"]["battlefield"][:lands])


@pytest.mark.parametrize("statue, lands, costs, payable", [(False, 0, "{0}", True), (True, 0, "{2}", False), (True, 2, "{2}", True)])
def test_bridge_a_free_cast_an_effect_offers_says_what_it_costs_under_a_tax(forge_worker, statue, lands, costs, payable):
    frames, _ = _probe(forge_worker, {"probe": "play_offer", "offer": ["Brainstorm"], "battlefield": ["Gandalf, Party Guest", *lands * ["Island"]],
                                      "their_battlefield": ["God-Pharaoh's Statue"] if statue else []},
                       pick=lambda f: {"choices": [1], "why": "keep it"})
    cast = frames[0]["options"][0]
    assert cast["label"] == "Cast Brainstorm without paying its mana cost" and cast["free"] is True
    assert (cast["costs_now"], cast["payable_now"]) == (costs, payable)


def test_bridge_an_effect_offers_no_cast_that_something_forbids(forge_worker):
    # Lavinia, Azorius Renegade: no noncreature spell of a greater mana value than one's lands. One Island is enough for Brainstorm.
    board = {"battlefield": ["Gandalf, Party Guest", "Alania, Divergent Storm", "Talrand, Sky Summoner", "Island"],
             "their_battlefield": ["Lavinia, Azorius Renegade"]}
    frames, res = _probe(forge_worker, {"probe": "play_offer", "offer": ["Time Warp", "Brainstorm"], **board})
    assert [o["label"] for o in frames[0]["options"]] == ["Cast Brainstorm without paying its mana cost", "Decline: cast nothing"]
    assert res["result"] == "Brainstorm"
    frames, res = _probe(forge_worker, {"probe": "play_offer", "offer": ["Time Warp"], **board})
    assert (frames, res["result"]) == ([], "")


@pytest.mark.parametrize("theirs, offered", [([], True), (["Teferi, Time Raveler"], False)])
def test_bridge_a_spell_that_resolves_offers_no_cast_under_teferi(forge_worker, theirs, offered):
    # Nothing can be cast at a sorcery's time while Finale of Promise resolves. Opus was told that it could cast Thud, spent
    # its turn on it, and it came to nothing (possibility-storm-war-of-the-spark-1c704, 2026-12-26).
    def pilot(frame: dict) -> dict:
        want = {"choose_action": "Cast Finale of Promise", "choose_number": "1", "choose_targets": "Opt"}.get(frame["decision"], "Cast Opt")
        return {"choices": [next((o["index"] for o in frame["options"] if want in o["label"]), 0)], "why": ""}

    frames, res = _probe(forge_worker, {"probe": "play", "battlefield": ["Mountain"] * 3, "hand": ["Finale of Promise"], "graveyard": ["Opt"],
                                        "library": ["Island"] * 5, "their_battlefield": theirs}, pilot)
    assert any("Cast Opt without" in o["label"] for f in frames for o in f["options"]) is offered, [f["title"] for f in frames]
    assert ("Opt" in res["zones"]["exile"]) is offered and res["ai_fallbacks"] == 0, res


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
    """A pilot that answers in turn: a string picks the first option whose label has it, a list gives the indices, a dict is
    the answer."""
    queue = list(steps)

    def pick(frame: dict) -> dict:
        want = queue.pop(0) if queue else None
        if isinstance(want, list):
            return {"choices": want, "why": "probe"}
        if isinstance(want, dict):
            return {**want, "why": "probe"}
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
        return {"choices": [next((i for i, label in enumerate(labels) if want.get(f["decision"], "No") in label), 0)], "why": "probe"}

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


def test_bridge_the_pilot_delves_from_its_whole_graveyard(forge_worker):
    """2026-12-23: Forge's AI took the cards it would delve out of the list, and the pilot was offered what was left: one card
    of six, too few to cast Become Immense at all."""
    grave = ["Llanowar Elves", "Elvish Mystic", "Mind Stone", "Pacifism", "Divination", "Opt"]
    frames, res = _play(forge_worker, {"battlefield": ["Forest", "Grizzly Bears"], "hand": ["Become Immense"], "graveyard": grave},
                        "Cast Become Immense", [0, 1, 2, 3, 4])
    assert [o["label"].split(" {")[0] for o in frames[1]["options"]] == grave
    assert res["zones"]["graveyard"] == ["Opt", "Become Immense"]


def test_bridge_the_pilot_names_a_card_it_has_seen(forge_worker):
    frames, res = _play(forge_worker, {"battlefield": ["Plains"], "hand": ["Pithing Needle"],
                                       "their_battlefield": ["Sol Ring", "Grim Monolith", "Island"]},
                        "Cast Pithing Needle", "Grim Monolith")
    names = [o["label"] for o in frames[1]["options"]]
    assert {"Grim Monolith", "Sol Ring"} <= set(names) and names[-1] == "Another card, its name written in `name`"
    assert "Pithing Needle (naming Grim Monolith)" in res["zones"]["battlefield"]


def test_bridge_the_pilot_names_a_card_it_was_shown_or_any_other(forge_worker):
    """2026-12-23: Cabal Therapy could not name the Counterspell in a hand the pilot had looked at, and any name of a card
    not in view was Forge's AI's to choose."""
    frames, res = _play(forge_worker, {"battlefield": ["Swamp"] * 2, "hand": ["Duress", "Cabal Therapy"], "their_hand": ["Counterspell", "Negate"], "steps": 2},
                        "Cast Duress", "Negate", "Cast Cabal Therapy", "Opponent", "Counterspell")
    assert sorted(res["their_zones"]["graveyard"]) == ["Counterspell", "Negate"]
    unseen, res = _play(forge_worker, {"battlefield": ["Plains"], "hand": ["Pithing Needle"]}, "Cast Pithing Needle", {"choices": [2], "name": "sensei's divining top"})
    assert unseen[1]["options"][2]["write"] and "Pithing Needle (naming Sensei's Divining Top)" in res["zones"]["battlefield"]


@pytest.mark.parametrize("order", [[0, 1], [1, 0]])
def test_bridge_the_pilot_orders_its_simultaneous_triggers(forge_worker, order: list[int]):
    """2026-12-16: a list of card names (Sands of Time, Tangle Wire, Pacts) ordered them."""
    frames, res = _play(forge_worker, {"battlefield": ["Forest", "Forest", "Soul Warden", "Impact Tremors"],
                                       "hand": ["Grizzly Bears"]}, "Cast Grizzly Bears", order)
    triggers = [o["label"].removesuffix(" (trigger)") for o in frames[1]["options"]]
    assert frames[1]["ordered"] and sorted(triggers) == ["Impact Tremors", "Soul Warden"]
    assert res["resolved"] == ["Grizzly Bears", *(triggers[i] for i in order)]


@pytest.mark.parametrize("spell", ["Opt", "Complete the Circuit"])
def test_bridge_copies_of_one_spell_are_not_put_in_order(forge_worker, spell: str):
    """Each copy is a card of its own, "Opt (43)" and "Opt (44)", and its number made it look like another kind: in a game of
    2026-12-26 Surge to Victory cast Complete the Circuit over and over, and the pilot was asked 568 times for the order of two
    copies of it."""
    frames, res = _play(forge_worker, {"battlefield": ["Island"] * 12, "hand": ["Complete the Circuit", spell], "library": ["Island"] * 9, "steps": 2},
                        "Cast Complete the Circuit", f"Cast {spell}")
    assert not [f["title"] for f in frames if f.get("ordered")]
    assert res["resolved"] == ["Complete the Circuit"] * 2 + [spell] * 3


def test_bridge_copies_aimed_at_different_creatures_are_put_in_order(forge_worker):
    frames, res = _play(forge_worker, {"battlefield": ["Forest", "Zada, Hedron Grinder", "Grizzly Bears", "Hill Giant"], "hand": ["Giant Growth"]},
                        "Cast Giant Growth", "Zada", [1, 0])
    (order,) = [f for f in frames if f.get("ordered")]
    assert len(order["options"]) == 2 and res["resolved"].count("Giant Growth") == 3


def test_an_option_with_copies_takes_at_most_that_many_choices():
    frame = {"decision": "choose_cards", "min": 1, "max": 3, "repeats": True,
             "options": [{"index": 0, "label": "Island (2 copies)", "copies": 2}, {"index": 1, "label": "Swamp", "copies": 1}]}
    assert check_answer(frame, {"choices": [0, 0, 1]}) is None
    assert check_answer(frame, {"choices": [1, 1]}) == "option 1 was chosen 2 times and has 1 copies"
    assert "may appear up to n times" in format_decision_prompt({**frame, "state": _STATE})
    picks = [RandomPilot(seat_index=0, name="r", seed=s).answer(frame)["choices"] for s in range(30)]
    assert all(check_answer(frame, {"choices": p}) is None for p in picks)


def test_the_random_pilot_crews_with_enough():
    """Half of its answers to what a Vehicle is crewed with were too weak, and Forge's AI chose (found in a review, 2026-12-25)."""
    frame = {"decision": "choose_cards", "min": 1, "max": 3, "least": 3,
             "options": [{"index": i, "label": f"Creature {i}", "worth": worth} for i, worth in enumerate((1, 2, 3))]}
    picks = [RandomPilot(seat_index=0, name="r", seed=s).answer(frame) for s in range(40)]
    assert all(check_answer(frame, pick) is None for pick in picks) and len({tuple(sorted(p["choices"])) for p in picks}) > 3


def test_bridge_a_short_number_range_is_options_and_a_wide_one_is_a_bounded_number(forge_worker):
    frames, res = _probe(forge_worker, {"probe": "number", "min": 2, "max": 6}, pick=lambda f: {"choices": [3], "why": ""})
    assert [o["label"] for o in frames[0]["options"]] == ["2", "3", "4", "5", "6"] and res["result"] == 5
    frames, res = _probe(forge_worker, {"probe": "number", "min": 0, "max": 95}, pick=lambda f: {"number": 40, "why": ""})
    assert (frames[0]["number_min"], frames[0]["number_max"], "options" in frames[0]) == (0, 95, False) and res["result"] == 40
    # The widest range there is: max - min + 1 wrapped to a negative count in int, and the bridge listed numbers until the
    # JVM ran out of memory (pod 1302 of the 2026-12-19 Sonnet suite).
    frames, res = _probe(forge_worker, {"probe": "number", "min": 0, "max": 2**31 - 1}, pick=lambda f: {"number": 3, "why": ""})
    assert (frames[0]["number_min"], frames[0]["number_max"], "options" in frames[0]) == (0, 2**31 - 1, False) and res["result"] == 3


def test_bridge_multikicker_is_offered_as_often_as_the_mana_allows(forge_worker):
    # Forge asks how often to pay multikicker with no limit (Integer.MAX_VALUE). Four lands: Everflowing Chalice, {0}, kicked
    # at most twice at {2} each.
    frames, res = _play(forge_worker, {"battlefield": ["Island"] * 4, "hand": ["Everflowing Chalice"]},
                        "Cast Everflowing Chalice", "2")
    assert [o["label"] for o in frames[1]["options"]] == ["0", "1", "2"], frames[1]
    assert res["zones"]["battlefield"].count("Island (tapped)") == 4 and "Everflowing Chalice" in res["zones"]["battlefield"]


def test_bridge_attackers_choose_one_option_each(forge_worker):
    def attack_with_the_angel(frame: dict) -> dict:
        return {"choices": [next(o["index"] for o in frame["options"] if o["group"] == g["group"]
                                 and (o["label"] != "Don't attack") == ("Serra" in g["label"])) for g in frame["groups"]], "why": ""}

    frames, res = _probe(forge_worker, {"probe": "attack", "battlefield": ["Grizzly Bears", "Serra Angel"]}, attack_with_the_angel)
    (frame,) = frames
    assert [g["label"] for g in frame["groups"]] == ["Grizzly Bears 2/2", "Serra Angel 4/4 [Flying, Vigilance]"]
    assert [o["label"] for o in frame["options"] if o["group"] == 0] == ["Don't attack", "Attack Opponent, 20 life, 0 untapped creature(s)"]
    assert res["result"] == ["Serra Angel -> Opponent"]


def test_bridge_a_combat_forge_refuses_as_a_whole_is_asked_again_with_its_reason(forge_worker):
    # Silent Arbiter: no more than one creature can attack, or block, each combat. Each creature is a choice of its own, so
    # the limit is said in the question, and an answer that breaks it goes back to the pilot with Forge's reason. It was
    # handed to Forge's AI instead, which declared 6 combats of one game in the 2026-12-19 Sonnet suite.
    asked: list[dict] = []

    def everyone_then_the_angel(frame: dict) -> dict:
        asked.append(frame)
        everyone = len(asked) == 1
        return {"choices": [next(o["index"] for o in frame["options"] if o["group"] == g["group"]
                                 and (o["label"] not in ("Don't attack", "Don't block")) == (everyone or "Serra" in g["label"]))
                            for g in frame["groups"]], "why": ""}

    frames, res = _probe(forge_worker, {"probe": "attack", "battlefield": ["Silent Arbiter", "Grizzly Bears", "Serra Angel"]},
                         everyone_then_the_angel)
    first, again = frames
    assert "No more than 1 creature can attack this combat." in first["description"]
    assert "Silent Arbiter attacks Opponent" in again["description"]
    assert "was not allowed: no more than 1 creature can attack this combat. Choose again." in again["description"]
    assert res["result"] == ["Serra Angel -> Opponent"] and res["ai_fallbacks"] == 0

    asked.clear()
    frames, res = _probe(forge_worker, {"probe": "block", "battlefield": ["Silent Arbiter", "Serra Angel"],
                                        "attackers": ["Grizzly Bears", "Hill Giant"]}, everyone_then_the_angel)
    first, again = frames
    assert "No more than 1 creature can block this combat." in first["description"]
    assert "was not allowed: No more than 1 creatures can block each combat. Choose again." in again["description"]
    assert len(res["result"]) == 1 and res["result"][0].startswith("Serra Angel -> ") and res["ai_fallbacks"] == 0

def test_bridge_mana_in_any_combination_of_colors_is_one_question(forge_worker):
    # Forge asks the colors of "X mana in any combination of colors" one at a time: Klauth, Unrivaled Ancient attacking
    # with 8 power was 8 questions (111 in the 2026-12-19 Sonnet suite). Manamorphose: two mana, one question.
    def pick(frame: dict) -> dict:
        labels = [o["label"] for o in frame["options"]]
        if frame["decision"] == "choose_action":
            cast = [i for i, label in enumerate(labels) if label.startswith("Cast Manamorphose")]
            return {"choices": cast or [labels.index("Pass priority (go on to the next step)")], "why": ""}
        return {"choices": [labels.index("blue"), labels.index("blue")], "why": ""}

    frames, res = _probe(forge_worker, {"probe": "play", "battlefield": ["Mountain", "Forest"], "hand": ["Manamorphose"],
                                        "library": ["Island"]}, pick)
    (colors,) = [f for f in frames if f["decision"] == "choose_entity"]
    assert colors["title"] == "Choose the colors of 2 mana" and colors["repeats"] and (colors["min"], colors["max"]) == (2, 2)
    assert [o["label"] for o in colors["options"]] == ["white", "blue", "black", "red", "green"]
    assert res["played"] == ["Manamorphose"] and res["ai_fallbacks"] == 0


def test_bridge_an_extra_turn_is_not_a_round(forge_worker):
    # Rounds counted each seat's own turns, extra turns too: game 1210 of the 2026-12-19 Haiku suite ended at the round
    # cap on Gandalf's 16th turn when the others had had 11. Seat 0 takes two extra turns in round 1; a cap of 2 rounds
    # ends the game as round 3 begins, not on seat 0's third turn.
    _, res = _probe(forge_worker, {"probe": "rounds", "max_rounds": 2, "turns": [
        [0, False], [1, False], [0, True], [0, True], [0, False], [1, False], [0, False]]})
    assert res["result"] == [1, 1, 1, 1, 2, 2, 3] and res["capped"]
    _, res = _probe(forge_worker, {"probe": "rounds", "max_rounds": 2, "turns": [[0, False], [1, False], [0, True], [0, True]]})
    assert not res["capped"]


def _cast_or_pass(name: str):
    """Casts the named card when it is offered, passes otherwise; takes the first options of anything else asked."""
    def pick(frame: dict) -> dict:
        labels = [o["label"] for o in frame.get("options") or []]
        if frame["decision"] == "choose_action":
            cast = [i for i, label in enumerate(labels) if label.startswith("Cast " + name)]
            return {"choices": cast[:1] or [labels.index("Pass priority (go on to the next step)")], "why": ""}
        return {"choices": list(range(max(frame.get("min", 1), 1))), "why": ""}
    return pick


def test_bridge_a_cast_on_offer_says_what_it_costs_now(forge_worker):
    # A commander's recast was offered at its printed cost with its tax unsaid (game 1210: six mana paid for a four-mana
    # Gandalf). The mana a cast takes now is shown when it differs: Thalia's tax, Sapphire Medallion's reduction.
    for theirs, mine, now in ((["Thalia, Guardian of Thraben"], [], "{3}{U}"), ([], ["Sapphire Medallion"], "{1}{U}")):
        frames, _ = _probe(forge_worker, {"probe": "play", "battlefield": ["Island"] * 4 + mine, "hand": ["Divination"],
                                          "their_battlefield": theirs, "steps": 1}, _cast_or_pass("Nothing"))
        (cast,) = [o for o in frames[0]["options"] if o.get("kind") == "cast"]
        assert (cast["label"], cast["costs_now"]) == ("Cast Divination {2}{U}", now)
    frames, _ = _probe(forge_worker, {"probe": "play", "battlefield": ["Island"] * 4, "hand": ["Divination"], "steps": 1},
                       _cast_or_pass("Nothing"))
    assert "costs_now" not in next(o for o in frames[0]["options"] if o.get("kind") == "cast")


def test_bridge_a_card_with_two_faces_shows_each_in_hand(forge_worker):
    # Dusk // Dawn showed its halves' costs added up; Gandalf, Goblins' Bane showed no Flameshape.
    _, res = _probe(forge_worker, {"probe": "state", "hand": ["Dusk // Dawn", "Gandalf, Goblins' Bane"]})
    dusk, gandalf = res["result"]["hand"]
    assert [(f["name"], f["mana_cost"]) for f in dusk["faces"]] == [("Dusk", "{2}{W}{W}"), ("Dawn", "{3}{W}{W}")]
    assert dusk["mana_cost"] == "{2}{W}{W} // {3}{W}{W}"
    assert [(f["name"], f["mana_cost"]) for f in gandalf["faces"]] == [("Gandalf, Goblins' Bane", "{2}{R}"), ("Flameshape", "{1}{R}")]
    text = format_state(res["result"])
    assert "[0] Dusk {2}{W}{W} [Sorcery] — Destroy all creatures with power 3 or greater. // Dawn {3}{W}{W}" in text


def test_bridge_a_triggered_ability_s_targets_come_with_its_text(forge_worker):
    # Venser, Shaper Savant's targets were 34 options and no word of what happens to the one chosen (game 1210).
    frames, _ = _probe(forge_worker, {"probe": "play", "battlefield": ["Island"] * 4, "hand": ["Venser, Shaper Savant"],
                                      "their_battlefield": ["Grizzly Bears"], "steps": 1}, _cast_or_pass("Venser"))
    (targets,) = [f for f in frames if f["decision"] == "choose_targets"]
    assert targets["description"] == "When Venser, Shaper Savant enters, return target spell or permanent to its owner's hand."


def test_bridge_a_pick_of_several_says_what_is_already_chosen(forge_worker):
    # Brainstorm's second card to put back was asked with the first still listed in hand and not said to be chosen; and
    # Cultivate's search was shown a note about the order of cards put into the library instead of its text.
    frames, _ = _probe(forge_worker, {"probe": "play", "battlefield": ["Island"], "hand": ["Brainstorm", "Opt"],
                                      "library": ["Plains", "Mountain", "Forest", "Swamp"], "steps": 1}, _cast_or_pass("Brainstorm"))
    first, second = [f for f in frames if f["decision"] == "choose_cards"]
    assert first["title"] == "Select a card from your hand (1 / 2)" and "Already chosen" not in first["description"]
    assert "the first one ends on top" in first["description"]
    chosen = first["options"][0]["label"].split(" — ")[0]
    assert second["description"].endswith(f"Already chosen: {chosen}.")
    frames, _ = _probe(forge_worker, {"probe": "play", "battlefield": ["Forest"] * 3, "hand": ["Cultivate"],
                                      "library": ["Forest", "Plains", "Island"], "steps": 1}, _cast_or_pass("Cultivate"))
    search = [f for f in frames if f["decision"] == "choose_cards"]
    assert search[0]["description"].startswith("Search your library for up to two basic land cards")
    assert not any("ends on top" in f["description"] for f in search)


def test_bridge_a_seat_knows_the_hidden_cards_it_has_seen_until_they_are_shuffled(forge_worker):
    # The seat's memory is the bridge's, not its conversation's. Brainstorm's put-backs are known on top of the library,
    # in the order Forge put them there; a shuffle forgets them; a creature bounced to its owner's hand is known there.
    def plays(*names):
        todo = list(names)
        def pick(frame: dict) -> dict:
            labels = [o["label"] for o in frame.get("options") or []]
            if frame["decision"] == "choose_action":
                for name in list(todo):
                    hit = [i for i, label in enumerate(labels) if label.startswith(name)]
                    if hit:
                        todo.remove(name)
                        return {"choices": hit[:1], "why": ""}
                return {"choices": [labels.index("Pass priority (go on to the next step)")], "why": ""}
            if frame["decision"] == "choose_targets":
                return {"choices": [i for i, label in enumerate(labels) if "Grizzly Bears" in label][:1], "why": ""}
            return {"choices": list(range(max(frame.get("min", 1), 1))), "why": ""}
        return pick

    def known(frame: dict, who: str) -> dict:
        return next({k: p[k] for k in ("known_library", "known_hand") if k in p} for p in frame["state"]["players"] if p["name"] == who)

    frames, res = _probe(forge_worker, {"probe": "play", "battlefield": ["Island", "Evolving Wilds"], "hand": ["Brainstorm", "Opt"],
                                        "library": ["Plains", "Mountain", "Forest", "Swamp", "Island", "Wastes"], "steps": 3},
                         plays("Cast Brainstorm", "Activate Evolving Wilds"))
    menus = [f for f in frames if f["decision"] == "choose_action"]
    put_back = [f["options"][0]["label"].split(" — ")[0] for f in frames if f.get("title", "").startswith("Select a card from your hand")]
    assert known(menus[1], "Probe")["known_library"] == [{"name": put_back[0], "from_top": 1}, {"name": put_back[1], "from_top": 2}]
    assert known(menus[-1], "Probe") == {}  # Evolving Wilds shuffled the library
    frames, res = _probe(forge_worker, {"probe": "play", "battlefield": ["Island"], "hand": ["Brainstorm", "Opt"],
                                        "library": ["Plains", "Mountain", "Forest", "Swamp", "Island", "Wastes"], "steps": 2},
                         plays("Cast Brainstorm"))
    after = [f for f in frames if f["decision"] == "choose_action"][-1]
    assert [k["name"] for k in known(after, "Probe")["known_library"]] == res["zones"]["library"][:2]  # the library's own order
    frames, res = _probe(forge_worker, {"probe": "play", "battlefield": ["Island"] * 5, "hand": ["Venser, Shaper Savant", "Opt"],
                                        "their_battlefield": ["Grizzly Bears"], "steps": 2}, plays("Cast Venser"))
    assert res["their_zones"]["hand"] == ["Grizzly Bears"]
    assert known(frames[-1], "Opponent") == {"known_hand": ["Grizzly Bears"]}


def _numbers(*answers):
    """Answers number questions in turn: the listed option with that number, or the number itself."""
    queue = list(answers)

    def pick(frame: dict) -> dict:
        n = queue.pop(0)
        if frame.get("options"):
            return {"choices": [next(o["index"] for o in frame["options"] if o["label"] == str(n))], "why": ""}
        return {"number": n, "why": ""}
    return pick


def test_bridge_trample_damage_goes_past_the_blockers_only_once_each_has_lethal(forge_worker):
    # Colossal Dreadmaw (6/6 trample) blocked by Grizzly Bears (2/2) and Hill Giant (3/3): at most 1 can go past them, and
    # then each gets its lethal (CR 702.19c). Until 2026-12-19 the pilot was asked blocker by blocker with the rest to the
    # player, and an answer that left a blocker short went to Forge's AI (twice in the 2026-12-19 Haiku suite).
    cmd = {"probe": "damage", "battlefield": ["Colossal Dreadmaw"], "their_battlefield": ["Grizzly Bears", "Hill Giant"]}
    frames, res = _probe(forge_worker, cmd, _numbers(1))
    (frame,) = frames
    assert "How much tramples over to Opponent" in frame["title"] and [o["label"] for o in frame["options"]] == ["0", "1"]
    assert res["result"] == {"Grizzly Bears": 2, "Hill Giant": 3, "player": 1} and res["ai_fallbacks"] == 0
    # none past them: the 6 is divided among the blockers as the pilot likes
    frames, res = _probe(forge_worker, cmd, _numbers(0, 6))
    assert [o["label"] for o in frames[1]["options"]] == [str(n) for n in range(7)]
    assert res["result"] == {"Grizzly Bears": 6, "Hill Giant": 0, "player": 0} and res["ai_fallbacks"] == 0
    # one blocker: it takes what does not go past
    frames, res = _probe(forge_worker, {**cmd, "their_battlefield": ["Grizzly Bears"]}, _numbers(4))
    assert [o["label"] for o in frames[0]["options"]] == ["0", "1", "2", "3", "4"]
    assert res["result"] == {"Grizzly Bears": 2, "player": 4} and res["ai_fallbacks"] == 0


def test_bridge_the_state_says_what_mana_each_player_can_make_and_from_what(forge_worker):
    # Pilots counted untapped lands: Haiku passed at 4% of its stops where it could pay for a spell it was offered, saying
    # it had no mana (Sonnet 2%; 2026-12-19 suites), as with two Talismans' {U}{U} for Narset's Reversal in pod 1302.
    # A summoning-sick Llanowar Elves makes no mana yet.
    _, res = _probe(forge_worker, {"probe": "state", "battlefield": ["Island", "Talisman of Progress", "Sol Ring", "Llanowar Elves"],
                                   "their_battlefield": ["Forest", "Forest"]})
    state = res["result"]
    me, them = state["players"]
    assert (me["lands_untapped"], me["mana_available"], them["mana_available"]) == (1, 4, 2)
    assert me["mana_sources"] == ["Island: {T}: Add {U}.",
                                  "Talisman of Progress: {T}: Add {C}. / {T}: Add {W} or {U}. Talisman of Progress deals 1 damage to you.",
                                  "Sol Ring: {T}: Add {C}{C}."]
    assert "mana_sources" not in them  # each player's total is public; the details are the pilot's own
    text = format_state(state)
    assert "lands 1/1 untapped | can make 4 mana now" in text and "Mana sources you can use now: Island: {T}: Add {U}.;" in text
    assert "lvl" not in text  # Forge gives every card class level 1; only a Class shows it
    talisman = next(c for c in me["battlefield"] if c["name"] == "Talisman of Progress")
    assert talisman["text"].startswith("{T}: Add {C}.")  # what a permanent does, for the prompt's card text


def test_bridge_a_seat_sees_the_table_from_its_own_place_on(forge_worker):
    # Every pilot saw the same player listed first, and its creatures first among the targets; in the 64 pods of 2026-12-22
    # Haiku sent 41-54% of its attacks at that player with three opponents to choose from.
    table = {"opponents": 3, "seat": 3, "battlefield": ["Mountain", "Grizzly Bears"], "their_battlefield": ["Hill Giant"]}
    _, res = _probe(forge_worker, {"probe": "state", **table})
    assert [p["name"] for p in res["result"]["players"]] == ["Probe", "Opponent", "Opponent 2", "Opponent 3"]
    assert "PLAYERS (from you on, in turn order):\n- Probe (YOU)" in format_state(res["result"])

    def bolt(frame: dict) -> dict:
        labels = [o["label"] for o in frame["options"]]
        return {"choices": [next((i for i, label in enumerate(labels) if label.startswith(("Cast", "Opponent 2"))), 0)], "why": ""}

    frames, res = _probe(forge_worker, {"probe": "play", **table, "hand": ["Lightning Bolt"], "steps": 1}, bolt)
    targets = [o["label"] for f in frames if f["decision"] == "choose_targets" for o in f["options"]]
    players, creatures = [t for t in targets if t.endswith(" life")], [t for t in targets if not t.endswith(" life")]
    assert [p.split(",")[0] for p in players] == ["Probe (you)", "Opponent", "Opponent 2", "Opponent 3"]
    assert [c.split(" (")[0] for c in creatures] == ["Grizzly Bears 2/2", "Hill Giant 3/3"]
    assert res["ai_fallbacks"] == 0


def test_bridge_a_face_down_card_the_pilot_may_play_is_offered_once_as_the_card_it_is(forge_worker):
    # Flameshape, Gandalf, Goblins' Bane's adventure, exiles two cards face down that its caster may play while they control
    # a Wizard. Until 2026-12-19 the adventure was offered as "Cast Gandalf, Goblins' Bane {1}{R}", each exiled card twice
    # (Forge grants the permission twice), and the state listed them as nameless 2/2 creatures with no cost.
    def pick(frame: dict) -> dict:
        labels = [o["label"] for o in frame["options"]]
        flameshape = [i for i, label in enumerate(labels) if label.startswith("Cast Flameshape")]
        return {"choices": flameshape or [labels.index("Pass priority (go on to the next step)")], "why": ""}

    frames, res = _probe(forge_worker, {"probe": "play", "battlefield": ["Gandalf, Party Guest", "Mountain", "Mountain", "Island", "Island"],
                                        "hand": ["Gandalf, Goblins' Bane"], "library": ["Brainstorm", "Opt", "Island"], "steps": 2}, pick)
    first, then = frames
    assert [o["label"] for o in first["options"] if o.get("kind") == "cast"] == [
        "Cast Gandalf, Goblins' Bane {2}{R}", "Cast Flameshape (Gandalf, Goblins' Bane) {1}{R}"]
    assert sorted(o["label"] for o in then["options"] if o.get("kind") == "cast") == [
        "Cast Brainstorm (face down) {U} from exile", "Cast Opt (face down) {U} from exile"]
    exiled = {c["name"]: c for c in then["state"]["playable_exile"]}
    assert exiled["Brainstorm (face down)"]["types"] == "Instant" and exiled["Brainstorm (face down)"]["mana_cost"] == "{U}"
    assert exiled["Opt (face down)"]["oracle_text"].startswith("Scry 1.")
    assert res["resolved"] == ["Flameshape"] and res["ai_fallbacks"] == 0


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


def test_bridge_games_apply_commanders_rules_so_21_commander_damage_ends_a_game(forge_worker):
    # GameRules(GameType.Commander) alone leaves Forge's Commander variant off: until 2026-12-19 a dead or exiled commander
    # never returned to the command zone (CR 903.9a) and 21 commander damage never ended a game. Surrak (4/3) is the only
    # creature; six hits deal 24 commander damage while the defender, at 40, still has 16 life.
    seats = [{"name": "Surrak", "mode": "ai", "commanders": ["Surrak, Elusive Hunter"], "main": [{"name": "Forest", "qty": 99}]},
             {"name": "Krenko", "mode": "ai", "commanders": ["Krenko, Mob Boss"], "main": [{"name": "Island", "qty": 99}]}]
    res = forge_worker.run_game(game_id="commander-damage", seed=5, seats=seats, max_rounds=15, timeout_seconds=120, include_log=False)
    assert res["winner"] == "Surrak"
    loser = next(s for s in res["stats"]["seats"] if s["name"] == "Krenko")
    assert not loser["alive"] and loser["life"] > 0 and loser["damage_taken"] >= 21


def test_bridge_a_face_down_exiled_card_is_named_only_to_a_player_who_may_look_at_it(forge_worker):
    # Forge names a face-down card's state "": until 2026-12-19 a face-down card the pilot could play was offered as
    # "Play  from exile" and listed in its exile with no name. Everyone sees that the cards are there; the pilot sees the
    # name of the one it may look at.
    _, res = _probe(forge_worker, {"probe": "face_down_exile", "exile": ["Island", "Shock"], "may_look": ["Shock"]})
    assert sorted(res["pilot_sees"]) == ["Shock (face down)", "a face-down card"]
    assert res["opponent_sees"] == ["a face-down card", "a face-down card"]


def test_a_build_of_the_bridge_is_never_changed(tmp_path: Path, monkeypatch):
    """An edit to the bridge was compiled into the one build there was, under a screen of 80 games that played on it
    (2026-12-24). A build is named after what is in it, and a command keeps the one it started with."""
    from fcsim.forge.engine import install
    from fcsim.forge.engine.install import FORGE_JAR, ensure_bridge_compiled, pinned_build

    source, jar = tmp_path / "src" / "fcsim" / "forge" / "It.java", tmp_path / "forge-1.jar"
    source.parent.mkdir(parents=True)
    source.write_text("package fcsim.forge; class It { }")
    jar.write_bytes(b"PK\x05\x06" + b"\0" * 18)  # an empty jar
    for name, value in (("bridge_root", tmp_path), ("forge_dir", tmp_path), ("forge_jar", jar)):
        monkeypatch.setattr(install, name, lambda *_, value=value: value)
    monkeypatch.setenv("FCSIM_BRIDGE", "")
    first = pinned_build()
    assert (first / "fcsim" / "forge" / "It.class").is_file() and (first / FORGE_JAR).read_bytes() == jar.read_bytes()
    source.write_text("package fcsim.forge; class It { int x; }")
    second = ensure_bridge_compiled()
    jar.write_bytes(jar.read_bytes()[:-2] + b"\1\0" + b" ")  # a comment in it
    third = ensure_bridge_compiled()
    assert len({first, second, third}) == 3 and pinned_build() == first and ensure_bridge_compiled() == third
    os.utime(second, (0, 0))
    source.write_text("package fcsim.forge; class It { int y; }")
    ensure_bridge_compiled()
    assert first.is_dir() and not second.exists() and len(list((tmp_path / "builds").iterdir())) == 3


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


def test_primer_not_truncated_under_12k_and_warns_above(capsys):
    # Gandalf's primer is ~6.3KB; previously truncated silently at 3500 chars, hiding the entire protection section.
    long_primer = "Intro.\n" + ("Strategic detail about Gandalf. " * 220) + "\nEND_MARKER"
    assert 6000 < len(long_primer) < 12000
    sys_prompt = build_system_prompt("Gandalf", ["Gandalf, Party Guest"], primer=long_primer)
    assert "END_MARKER" in sys_prompt
    assert capsys.readouterr().err == ""

    huge_primer = "x" * 12500
    sys_prompt2 = build_system_prompt("Gandalf", ["Gandalf, Party Guest"], primer=huge_primer)
    assert len(sys_prompt2) < len(huge_primer) + 2000
    assert "truncated" in capsys.readouterr().err


def test_format_state_rich_metadata_exile_graveyard_and_stack_targets():
    from fcsim.forge.seat.prompt import format_state

    st = {
        "round": 5,
        "turn": 17,
        "phase": "MAIN1",
        "active_player": "Gandalf",
        "viewer": "Gandalf",
        "is_your_turn": True,
        "players": [
            {
                "name": "Gandalf",
                "life": 35,
                "alive": True,
                "hand_count": 1,
                "lands_untapped": 3,
                "lands_total": 5,
                "command_zone": [],
                "battlefield": [
                    {
                        "name": "Roaming Throne",
                        "types": "Artifact Creature — Golem",
                        "power": 4,
                        "toughness": 4,
                        "chosen_type": "Wizard",
                    },
                    {
                        "name": "Isochron Scepter",
                        "types": "Artifact",
                        "imprinted": ["Narset's Reversal"],
                    },
                    {
                        "name": "Wizard Class",
                        "types": "Enchantment — Class",
                        "class_level": 3,
                    },
                ],
                "graveyard": ["Island", "Temporal Manipulation", "Swan Song"],
                "graveyard_details": [
                    {"name": "Island", "types": "Basic Land — Island", "mana_value": 0},
                    {"name": "Temporal Manipulation", "types": "Sorcery", "mana_value": 5},
                    {"name": "Swan Song", "types": "Instant", "mana_value": 1},
                ],
                "graveyard_count": 3,
            }
        ],
        "hand": [],
        "playable_exile": [
            {
                "name": "Time Warp",
                "mana_cost": "{3}{U}{U}",
                "types": "Sorcery",
                "oracle_text": "Target player takes an extra turn after this one.",
            }
        ],
        "stack": [
            {
                "controller": "Breya",
                "source": "Path to Exile",
                "description": "Exile target creature.",
                "targets": ["Gandalf's Gandalf, Party Guest"],
            }
        ],
        "recent_log": [],
    }
    txt = format_state(st)
    assert "type=Wizard" in txt
    assert "imprinted: Narset's Reversal" in txt
    assert "lvl 3" in txt
    assert "Temporal Manipulation (Sorcery, mv 5)" in txt
    assert "Swan Song (Instant, mv 1)" in txt
    assert "Island (Land" not in txt
    assert "PLAYABLE FROM EXILE (1):" in txt and "Time Warp {3}{U}{U}" in txt
    assert "-> targets: Gandalf's Gandalf, Party Guest" in txt


def test_session_turns_default_keeps_a_haiku_session_under_its_price_tier():
    """20 decisions of about 3K tokens on a 6K system prompt stay under Haiku 5.5's 100,000-token tier; 60 did not."""
    p = parser()
    parsed = p.parse_args(["forge", "pod", "d1.txt", "d2.txt", "--stream-json"])
    assert parsed.session_turns == 20
    assert p.parse_args(["forge", "evolve", "d1.txt", "--pool", "p", "--opponents", "o", "--out", "x"]).session_turns == 20


def test_bridge_filters_noop_voltaic_key_and_offers_own_turn_pass_to_main2(forge_worker):
    # With Voltaic Key and only untapped artifacts, Voltaic Key is a no-op and must not be offered;
    # meanwhile, MAIN1 priority offers pass_to_main2 and passes cleanly.
    frames, _ = _probe(
        forge_worker,
        {
            "probe": "play",
            "battlefield": ["Voltaic Key", "Sol Ring", "Island", "Island"],
            "hand": ["Opt"],
            "library": ["Island"] * 5,
            "steps": 1,
        },
        pick=lambda f: {
            "choices": [next(i for i, o in enumerate(f["options"]) if o.get("action") == "pass_to_main2")],
            "why": "probe",
        },
    )
    assert len(frames) == 1
    labels = [o["label"] for o in frames[0]["options"]]
    assert not any("Voltaic Key" in lab for lab in labels), labels
    actions = {o.get("action") for o in frames[0]["options"] if o.get("action")}
    assert "pass_to_main2" in actions


def test_bridge_filters_noop_kaza_without_instant_or_sorcery(forge_worker):
    # Kaza's tap discount is useless when the pilot has no instant or sorcery available to cast.
    frames, _ = _probe(
        forge_worker,
        {
            "probe": "play",
            "battlefield": ["Kaza, Roil Chaser", "Forest", "Mountain"],
            "hand": ["Grizzly Bears"],
            "library": ["Island"] * 5,
            "steps": 1,
        },
        pick=lambda f: {
            "choices": [next(i for i, o in enumerate(f["options"]) if o.get("action") == "pass")],
            "why": "probe",
        },
    )
    assert len(frames) == 1
    labels = [o["label"] for o in frames[0]["options"]]
    assert not any("Kaza, Roil Chaser" in lab for lab in labels), labels
    assert any("Grizzly Bears" in lab for lab in labels), labels

    # With an instant in hand, Kaza IS offered as normal.
    frames2, _ = _probe(
        forge_worker,
        {
            "probe": "play",
            "battlefield": ["Kaza, Roil Chaser", "Island", "Mountain"],
            "hand": ["Opt"],
            "library": ["Island"] * 5,
            "steps": 1,
        },
        pick=lambda f: {
            "choices": [next(i for i, o in enumerate(f["options"]) if o.get("action") == "pass")],
            "why": "probe",
        },
    )
    assert len(frames2) == 1
    labels2 = [o["label"] for o in frames2[0]["options"]]
    assert any("Kaza, Roil Chaser" in lab for lab in labels2), labels2


def test_bridge_auto_passes_empty_upkeep_and_combat_begin_unless_relevant(forge_worker):
    # Own-turn empty-stack UPKEEP with only generic removal auto-passes, but wakes up for top-of-library tutors (Mystical Tutor).
    frames_skip, _ = _probe(
        forge_worker,
        {
            "probe": "play",
            "phase": "UPKEEP",
            "battlefield": ["Plains", "Grizzly Bears"],
            "hand": ["Path to Exile"],
            "library": ["Island"] * 5,
            "steps": 1,
        },
        pick=lambda f: {"choices": [0], "why": "probe"},
    )
    assert len(frames_skip) == 0

    frames_tutor, _ = _probe(
        forge_worker,
        {
            "probe": "play",
            "phase": "UPKEEP",
            "battlefield": ["Island"],
            "hand": ["Mystical Tutor"],
            "library": ["Time Warp", "Island", "Island"],
            "steps": 1,
        },
        pick=lambda f: {
            "choices": [next(i for i, o in enumerate(f["options"]) if o.get("action") == "pass")],
            "why": "probe",
        },
    )
    assert len(frames_tutor) == 1
    assert any("Mystical Tutor" in o["label"] for o in frames_tutor[0]["options"])

    # Own-turn empty-stack COMBAT_BEGIN with only generic removal auto-passes, but wakes up for combat-only spells (Savage Beating).
    frames_cb_skip, _ = _probe(
        forge_worker,
        {
            "probe": "play",
            "phase": "COMBAT_BEGIN",
            "battlefield": ["Plains", "Grizzly Bears"],
            "hand": ["Path to Exile"],
            "library": ["Island"] * 5,
            "steps": 1,
        },
        pick=lambda f: {"choices": [0], "why": "probe"},
    )
    assert len(frames_cb_skip) == 0

    frames_cb_savage, _ = _probe(
        forge_worker,
        {
            "probe": "play",
            "phase": "COMBAT_BEGIN",
            "battlefield": ["Mountain"] * 5 + ["Grizzly Bears"],
            "hand": ["Savage Beating"],
            "library": ["Island"] * 5,
            "steps": 1,
        },
        pick=lambda f: {
            "choices": [next(i for i, o in enumerate(f["options"]) if o.get("action") == "pass")],
            "why": "probe",
        },
    )
    assert len(frames_cb_savage) == 1
    assert any("Savage Beating" in o["label"] for o in frames_cb_savage[0]["options"])


def test_an_errored_game_keeps_the_workers_stack_trace_and_an_out_of_memory_worker_is_retired():
    # The bridge prints a crash's stack trace to stderr, which the worker held only in memory: an OutOfMemoryError in a
    # Sonnet game (2026-12-19) left a result with no trace of where it happened.
    from fcsim.forge.engine.worker import ForgeWorker

    worker = ForgeWorker.__new__(ForgeWorker)
    worker._stderr_lines = ["java.lang.OutOfMemoryError: Java heap space", "\tat forge.game.Game.copy(Game.java:1)"]
    worker._read_frame = lambda deadline=None: {"kind": "game_result", "game_id": "g", "error": "OutOfMemoryError: Java heap space"}
    closed = []
    worker.close = lambda: closed.append(True)
    res = worker._converse("game_result", "g", None)
    assert res["stderr_tail"][1] == "\tat forge.game.Game.copy(Game.java:1)" and closed == [True]


def test_bridge_the_record_says_which_cards_of_a_library_were_seen(forge_worker):
    """What `forge screen` compares: a slot counts as seen by what the script looks at, not by what was found or kept."""
    # Opt: the card it scries to the bottom was seen too
    _, res = _play(forge_worker, {"battlefield": ["Island"], "hand": ["Opt"], "library": ["Sol Ring", "Mana Crypt", "Island"]},
                   "Cast Opt", "bottom")
    assert set(res["tracked"]["card_touched"]) >= {"Sol Ring", "Mana Crypt"} and "Island" not in res["tracked"]["card_touched"]
    assert "library_searched" not in res["tracked"] and "library_searched_land" not in res["tracked"]
    # a tutor sees the whole library; Cultivate and a fetchland see its lands
    lands = ["Plains", "Mountain", "Forest", "Swamp", "Sol Ring"]
    _, res = _probe(forge_worker, {"probe": "play", "battlefield": ["Swamp", "Swamp"], "hand": ["Demonic Tutor"], "library": lands},
                    _cast_or_pass("Demonic Tutor"))
    assert res["tracked"]["library_searched"] == 1 and "library_searched_land" not in res["tracked"]
    _, res = _probe(forge_worker, {"probe": "play", "battlefield": ["Forest"] * 3, "hand": ["Cultivate"], "library": lands},
                    _cast_or_pass("Cultivate"))
    assert res["tracked"]["library_searched_land"] == 1 and "library_searched" not in res["tracked"]
    assert "Sol Ring" not in res["tracked"]["card_touched"]


def test_bridge_a_swapped_card_takes_the_old_ones_place_and_a_real_game_records_what_was_seen(forge_worker):
    main = [{"name": n, "qty": 1} for n in ("Sol Ring", "Opt", "Ponder", "Brainstorm", "Preordain", "Lightning Bolt", "Counterspell",
                                            "Demonic Tutor", "Swords to Plowshares", "Cultivate")] + [{"name": "Island", "qty": 40}]
    swapped = [{**c, "name": "Negate"} if c["name"] == "Counterspell" else c for c in main]

    def seat(name: str, cards: list, **kw) -> dict:
        return {"name": name, "mode": "ai", "commanders": ["Kenrith, the Returned King"], "main": cards, **kw}

    def play(cards: list, **kw) -> dict:
        res = forge_worker.run_game(game_id="keys", seed=8, seats=[seat("A", cards, **kw), seat("B", main)], max_rounds=4, include_log=False)
        return res["stats"]["seats"][0]

    old, new = play(main), play(swapped, main_keys=main)
    where = old["card_initial_pos"]
    assert new["card_initial_pos"] == {("Negate" if name == "Counterspell" else name): pos for name, pos in where.items()}
    assert set(old["opening_hand"]) <= set(old["card_touched"]) and all(old["card_touched"][c] == 0 for c in old["opening_hand"])
    assert set(old["cards_seen"]) <= set(old["card_touched"]) and max(old["card_touched"].values()) >= 2
    with pytest.raises(Exception, match="main_keys"):
        play(swapped, main_keys=main[:-1])


# ---- Boards of hundreds: a Scute Swarm board ran a worker out of memory and ended a run of 480 games (2026-12-21) -------------

_CRASHING_JVM = """
import json, sys
print(json.dumps({"kind": "ready", "boot_ms": 1}), flush=True)
for line in sys.stdin:
    cmd = json.loads(line)
    if cmd.get("seed") == 1:
        print(json.dumps({"kind": "error", "code": "worker_error", "message": "OutOfMemoryError: Java heap space"}), flush=True)
    elif cmd.get("seed") == 2:
        sys.exit(1)
    elif cmd.get("seed") == 4:
        print(json.dumps({"kind": "decision", "decision": "choose_action"}), flush=True)
        sys.exit(1)
    elif cmd.get("seed") == 3:
        print(json.dumps({"kind": "error", "code": "worker_error", "message": "IllegalArgumentException: Card not found"}), flush=True)
    elif cmd.get("cmd") == "run_game":
        print(json.dumps({"kind": "game_result", "game_id": cmd["game_id"], "winner": "A"}), flush=True)
"""


def test_a_worker_that_crashes_loses_its_game_and_plays_the_next(monkeypatch, tmp_path):
    import subprocess
    import sys

    from fcsim.forge.engine import worker as worker_module
    from fcsim.forge.engine.install import ForgeError
    from fcsim.forge.engine.worker import ForgeWorker

    script = tmp_path / "jvm.py"
    script.write_text(_CRASHING_JVM)
    real = subprocess.Popen
    monkeypatch.setattr(worker_module, "forge_dir", lambda root=None: tmp_path)
    monkeypatch.setattr(worker_module, "forge_workdir", lambda root: tmp_path)
    monkeypatch.setattr(worker_module, "forge_jar", lambda root: tmp_path / "forge.jar")
    monkeypatch.setenv("FCSIM_BRIDGE", str(tmp_path))
    monkeypatch.setattr(worker_module, "find_java_bin", lambda tool="java": "java")
    monkeypatch.setattr(worker_module.subprocess, "Popen", lambda cmd, **kw: real([sys.executable, str(script)], **kw))
    seats = [{"name": "A"}, {"name": "B"}]
    with ForgeWorker() as worker:
        def think(frame):
            worker.proc.wait()  # the JVM dies while the pilot thinks
            return {"choices": [0]}

        for seed, why in ((1, "OutOfMemoryError"), (2, "exited unexpectedly"), (4, "gone before it could be written to")):
            lost = worker.run_game(game_id="g", seed=seed, seats=seats, on_decision=think)
            assert why in lost["error"] and lost["win_condition"] == "Crash" and lost["is_draw"] and "winner" not in lost
            assert worker.run_game(game_id="h", seed=9, seats=seats)["winner"] == "A"  # on a fresh JVM
        with pytest.raises(ForgeError, match="Card not found"):  # a fault of the set-up stops the run
            worker.run_game(game_id="g", seed=3, seats=seats)


def test_the_state_says_things_alike_once_with_their_number():
    swarm = {"name": "Scute Swarm", "types": "Creature — Insect", "power": 1, "toughness": 1, "text": "Landfall"}
    trigger = {"controller": "B", "source": "Scute Swarm", "description": "create a token"}
    state = {"viewer": "A", "players": [
        {"name": "B", "alive": True, "life": 40, "hand_count": 0, "battlefield": [swarm] * 900 + [{**swarm, "tapped": True}] * 2}],
        "stack": [{"controller": "A", "source": "Opt", "text": "Scry 1."}, *[trigger] * 500],
        "combat": [{"controller": "B", "attacker": "Scute Swarm", "power": 1, "toughness": 1, "defender": "A", "blockers": []}] * 300,
        "recent_log": ["B triggered Scute Swarm"] * 50 + ["A cast Opt"]}
    text = format_state(state)
    assert "Board: Scute Swarm (1/1) x900; Scute Swarm (1/1; tapped) x2" in text
    assert "  1. A's Opt: Scry 1.\n  2-501. (500 alike) B's Scute Swarm: create a token" in text
    assert "B's Scute Swarm (1/1) -> A (unblocked) x300" in text
    assert "  - B triggered Scute Swarm (x50)\n  - A cast Opt" in text


def test_bridge_a_combat_of_hundreds_is_chosen_in_batches(forge_worker):
    # 60 Bears attack in six batches of ten, with one Elves of its own; an ordinary combat still lists each creature
    frames, res = _probe(forge_worker, {"probe": "attack", "battlefield": ["Grizzly Bears"] * 60 + ["Llanowar Elves"]},
                         pick=lambda f: {"choices": [1, 3, 5, 7, 9, 10, 13], "why": "hold ten bears"})
    (frame,) = frames
    assert [g["label"] for g in frame["groups"]] == ["Grizzly Bears 2/2 x10 (they all do the same)"] * 6 + ["Llanowar Elves 1/1"]
    assert res["ai_fallbacks"] == 0 and res["result"].count("Grizzly Bears -> Opponent") == 50 and len(res["result"]) == 51
    frames, _ = _probe(forge_worker, {"probe": "attack", "battlefield": ["Grizzly Bears"] * 3},
                       pick=lambda f: {"choices": [0, 2, 4], "why": "none"})
    assert [g["label"] for g in frames[0]["groups"]] == ["Grizzly Bears 2/2"] * 3

    # blockers of attackers alike take one each; a batch against one attacker blocks it together
    frames, res = _probe(forge_worker, {"probe": "block", "battlefield": ["Grizzly Bears"] * 3, "attackers": ["Llanowar Elves"] * 60},
                         pick=lambda f: {"choices": [1, 3, 4], "why": "two of us"})
    (frame,) = frames
    assert len(frame["options"]) == 6 and "one of 60 alike (each blocker takes another)" in frame["options"][1]["label"]
    assert res["ai_fallbacks"] == 0 and res["result"] == ["Grizzly Bears -> Llanowar Elves"] * 2
    frames, res = _probe(forge_worker, {"probe": "block", "battlefield": ["Grizzly Bears"] * 60, "attackers": ["Colossal Dreadmaw"]},
                         pick=lambda f: {"choices": [1, 2, 4, 6, 8, 10], "why": "ten of us"})
    assert res["ai_fallbacks"] == 0 and res["result"] == ["Grizzly Bears -> Colossal Dreadmaw"] * 10


def test_bridge_many_triggers_are_ordered_by_kind(forge_worker):
    # each creature entering triggers 15 Soul Wardens and 15 Impact Tremors
    frames, res = _probe(forge_worker, {"probe": "play", "hand": ["Llanowar Elves"], "library": ["Forest"], "their_library": ["Forest"],
                                        "battlefield": ["Forest", *["Soul Warden"] * 15, *["Impact Tremors"] * 15]},
                         pick=lambda f: {"choices": [1, 0] if f.get("ordered") else [0], "why": "Tremors first"})
    (order,) = [f for f in frames if f.get("ordered")]
    assert sorted(o["label"] for o in order["options"]) == ["Impact Tremors (trigger) x15", "Soul Warden (trigger) x15"]
    assert (order["min"], order["max"]) == (2, 2) and "each kind once" in order["title"]
    first = order["options"][1]["label"].split(" (")[0]
    assert res["ai_fallbacks"] == 0 and res["resolved"][1:16] == [first] * 15


def test_bridge_a_pass_until_the_stack_has_resolved_holds_until_it_has(forge_worker):
    def pass_stack(frame: dict) -> dict:
        labels = [o["label"] for o in frame["options"]]
        return {"choices": [next(i for i, said in enumerate(labels) if said.startswith("Pass until the stack has resolved"))], "why": "no"}

    # Two lands under four Scute Swarms: eight triggers, one question. Until 2026-12-21 the pilot was asked before each.
    cmd = {"probe": "respond", "battlefield": ["Mountain"], "hand": ["Lightning Bolt"], "their_battlefield": ["Scute Swarm"] * 4,
           "their_hand": ["Forest", "Forest"], "their_library": ["Forest"] * 3, "library": ["Forest"]}
    frames, res = _probe(forge_worker, cmd, pick=pass_stack)
    assert res["resolved"] == ["Scute Swarm"] * 8 and res["ai_fallbacks"] == 0
    assert [f["decision"] for f in frames] == ["choose_action"]
    # a new spell wakes it, and the rest of the stack is passed with it
    frames, res = _probe(forge_worker, {**cmd, "their_spell": ["Divination"]}, pick=pass_stack)
    assert len(frames) == 2 and frames[1]["state"]["stack"][0]["source"] == "Divination" == res["resolved"][1]
    assert len(res["resolved"]) == 9


def test_a_play_names_its_card_in_its_own_text():
    # Forge writes a card's name in its text as CARDNAME, and a legend's short name as NICKNAME; among the plays of a turn,
    # which come from no one card, both were shown as they are
    options = [{"index": 0, "label": "Activate Breya, Etherium Shaper: {2}, Sacrifice two artifacts: Choose one \n NICKNAME deals 3 damage to target player."},
               {"index": 1, "label": "Cast Flame of Anor {1}{U}{R}", "text": "CARDNAME deals 5 damage to target creature."},
               {"index": 2, "label": "Activate Reassembling Skeleton from graveyard: {1}{B}: Return CARDNAME from your graveyard to the battlefield tapped."},
               {"index": 3, "label": "Pass priority"}]
    shown = format_decision_prompt({"decision": "choose_action", "title": "Your main phase", "options": options, "min": 1, "max": 1, "state": {}})
    assert "Breya deals 3 damage" in shown and "Flame of Anor deals 5 damage" in shown and "Return Reassembling Skeleton from your" in shown
    assert "NICKNAME" not in shown and "CARDNAME" not in shown


def test_an_emblem_says_whose_it_is():
    """"Creatures you control" on the opponent's emblem are the opponent's, and a model that skims takes them for its own (2026-12-24)."""
    seat = {"alive": True, "life": 6, "hand_count": 0}
    text = format_state({"turn": 1, "phase": "MAIN1", "active_player": "Marath", "viewer": "Marath", "players": [
        {"name": "Marath", **seat}, {"name": "Sisay", **seat, "effects": ["Emblem: Creatures you control get +2/+2 and have flying."]}]})
    assert 'Emblem owned by Sisay ("you" is Sisay): Creatures you control get +2/+2 and have flying.' in text


def test_a_recorded_game_is_played_again_from_its_answers(forge_worker, tmp_path: Path):
    """The same game comes out, each question is shown on the way, and where the record is cut the replay stops there."""
    from fcsim.cards import CardDatabase
    from fcsim.forge.batch.replay import render_replay, replay

    class First(ScriptedRunner):
        """Takes as many of the options as it must, the last of them first: to pass, where that is offered."""

        def ask(self, system: str, prompt: str, *, schema=None, tools=None) -> Reply:
            asked = schema["properties"]
            data = {"number": asked["number"]["minimum"]} if "number" in asked else {
                "choices": sorted(range(asked["choices"]["items"]["maximum"] + 1), reverse=self.budget.calls % 3 == 0)[:asked["choices"]["minItems"]]}
            self.budget.calls += 1
            return Reply(data=data | {"why": "by rule"}, text="", cost_usd=0.01, seconds=0.0, model="first")

    for name, commander, card in (("a", "Krenko, Mob Boss", "Raging Goblin"), ("b", "Marwyn, the Nurturer", "Llanowar Elves")):
        (tmp_path / f"{name}.txt").write_text(f"60 {'Mountain' if name == 'a' else 'Forest'}\n39 {card}\n\n1 {commander}\n", encoding="utf-8")
    settings = PlaySettings(workers=1, llm_seats="all", max_rounds=4, allow_illegal=True)
    shown: list[tuple[int, str]] = []
    with settings.pool() as pool:
        played = play_batch([tmp_path / "a.txt", tmp_path / "b.txt"], CardDatabase(), settings, seed=11, out_root=tmp_path / "games", pool=pool,
                            runners=lambda _: First([]), echo=lambda _: None)
        again = replay(played["directory"], out=tmp_path / "again", pool=pool, watch=lambda n, frame: shown.append((n, frame["decision"])), echo=lambda _: None)
        (log,) = Path(played["directory"]).rglob("decisions.jsonl")
        lines = log.read_text(encoding="utf-8").splitlines(keepends=True)
        log.write_text("".join(lines[:12]), encoding="utf-8")
        cut = replay(played["directory"], out=tmp_path / "cut", pool=pool, echo=lambda _: None)
    assert render_replay(again).startswith("The same game")
    assert shown == [(n, json.loads(line)["decision"]) for n, line in enumerate(lines)] and len(lines) > 20
    assert "its record ends here" in render_replay(cut)


def test_the_second_game_of_a_rotated_mirror_match_is_played_again_as_it_was_dealt(forge_worker, tmp_path: Path):
    """The decks were handed over in the order of that game's seats: the first of them, whose swapped cards take the places of others, was
    then another one, and two of one name had changed names (found in a review, 2026-12-25)."""
    from fcsim.cards import CardDatabase
    from fcsim.forge.batch.replay import render_replay, replay

    class Forced(ScriptedRunner):
        def ask(self, system: str, prompt: str, *, schema=None, tools=None) -> Reply:
            asked = schema["properties"]
            data = {"number": asked["number"]["minimum"]} if "number" in asked else {"choices": list(range(asked["choices"]["minItems"]))}
            return Reply(data=data | {"why": "by rule"}, text="", cost_usd=0.01, seconds=0.0, model="forced")

    for name, card in (("a", "Raging Goblin"), ("b", "Goblin Piker")):
        (tmp_path / f"{name}.txt").write_text(f"60 Mountain\n39 {card}\n\n1 Krenko, Mob Boss\n", encoding="utf-8")
    settings = PlaySettings(workers=1, llm_seats="all", max_rounds=3, allow_illegal=True, latin_square=True)
    with settings.pool() as pool:
        played = play_batch([tmp_path / "a.txt", tmp_path / "b.txt"], CardDatabase(), settings, games=2, seed=11, out_root=tmp_path / "games", pool=pool,
                            takes={"Raging Goblin": "Mountain"}, runners=lambda _: Forced([]), echo=lambda _: None)
        again = replay(played["directory"], game_id="game-002", out=tmp_path / "again", pool=pool, echo=lambda _: None)
    assert played["names"] == ["Krenko", "Krenko 1"] and render_replay(again).startswith("The same game"), again


# What the bridge does by itself so as to ask less (2026-12-25): a loop, the lands that pay, a pass where nothing can matter. Each
# is what the pilot would have done, or it is asked.

def _turn(worker, cmd: dict, plays: list, answers: dict[str, object] | None = None) -> tuple[list[dict], dict]:
    """The pilot's turn from its main phase to combat. `plays`: what it does at priority, how it sets up a loop, and any number, in
    order, then it passes; `answers`: to any other question, by a part of its kind, source or title. An answer is part of an
    option's label, a tuple of them, or a number."""
    queue = list(plays)

    def pick(frame: dict) -> dict:
        asked = f"{frame['decision']}|{frame['source']}|{frame['title']}"
        rule = next((a for part, a in (answers or {}).items() if part in asked), None)
        want = rule if rule is not None else queue.pop(0) if queue else "Pass priority"
        if "number_min" in frame:
            return {"number": want, "why": "test"}
        parts = want if isinstance(want, tuple) else (str(want),)
        of = [[o for o in frame["options"] if o["group"] == g["group"]] for g in frame["groups"]] if frame.get("groups") else [frame["options"]] * len(parts)
        return {"choices": [next(o["index"] for o in options if part in o["label"]) for part, options in zip(parts, of, strict=True)], "why": "test"}

    frames, res = _probe(worker, {"probe": "turn", "until": "COMBAT_BEGIN", **cmd}, pick=pick)
    assert res["ai_fallbacks"] == 0 and not queue, (res["fallback_reasons"], queue)
    return frames, res


def _said(frames: list[dict], part: str) -> list[dict]:
    return [f for f in frames if part in f"{f['decision']}|{f['source']}|{f['title']}"]


def test_bridge_a_loop_repeats_what_the_pilot_answered_in_its_first_pass(forge_worker):
    """Until 2026-12-25 Forge's AI answered inside a loop, and loops lost games on its choices. Two creatures that return each other
    could not be looped at all: only one can be cast at a time."""
    frames, res = _turn(forge_worker, {"battlefield": ["Cloudstone Curio", "Impact Tremors", "Raging Goblin", *["Mountain"] * 12], "hand": ["Monastery Swiftspear"]},
                        ["Cast Monastery", "Cast Raging", "Repeat a sequence", ("Cast Monastery", "Cast Raging"), 5],
                        {"Order your": ("Cloudstone", "Impact"), "confirm|Cloudstone": "Yes", "choose_cards|Cloudstone": "{R}", "choose_mana": "Leave"})
    assert res["their_zones"]["life"] == 20 - 2 * 6 and res["zones"]["hand"] == ["Monastery Swiftspear"]
    (steps,) = _said(frames, "choose_loop")
    assert "as you did this turn" in steps["options"][1]["label"]
    in_loop = frames[frames.index(steps) + 2:]
    assert len(_said(in_loop, "choose_cards|Cloudstone")) == 2  # one for each step, though there are five passes
    assert all("inside your loop" in f["description"] for f in in_loop if f["decision"] != "choose_action")


def test_bridge_an_opponents_trigger_ends_a_loop_only_if_the_pilot_says_so(forge_worker):
    cmd = {"battlefield": ["Kiki-Jiki, Mirror Breaker", "Pestermite"], "their_battlefield": ["Soul Warden"]}
    answers = {"choose_targets|Pestermite": "Kiki-Jiki", "choose_targets|Kiki": "Pestermite", "Use this": "Yes", "Tap or untap": "Untap"}
    frames, res = _turn(forge_worker, cmd, ["Repeat a sequence", "Kiki-Jiki", 6], {**answers, "go on with your loop": "Go on"})
    assert res["zones"]["battlefield"].count("Pestermite") == 7 and len(_said(frames, "go on with your loop")) == 1
    assert frames[-1]["description"] == "Your loop is over after 6 of 6 passes: all of them are done."
    frames, res = _turn(forge_worker, cmd, ["Repeat a sequence", "Kiki-Jiki", 6], {**answers, "go on with your loop": "Stop"})
    assert res["zones"]["battlefield"].count("Pestermite") == 2 and "an opponent's Soul Warden is on the stack" in "".join(f.get("description") or "" for f in frames)


def test_bridge_a_loop_that_cannot_start_leaves_the_pilot_its_main_phase(forge_worker):
    """Until 2026-12-25 it passed priority, and with it the phase: Animar lost the turn it was to win in."""
    frames, res = _turn(forge_worker, {"battlefield": ["Volcanic Island"], "hand": ["Shock", "Opt"], "library": ["Island"] * 3},
                        ["Repeat a sequence", "Cast Shock", 2, "Cast Opt"], {"choose_mana": "Tap for {U}", "Scry": "Keep"})
    assert _said(frames, "choose_action")[1]["description"] == "Your loop did not start: Shock can't be cast now."
    assert "Opt" in res["zones"]["graveyard"]


def test_bridge_no_loop_is_offered_to_one_who_has_no_play(forge_worker):
    """The steps were asked for with none to choose from, which nobody can answer (2026-12-26): here Shock is out of reach once the
    only land is tapped for blue."""
    frames, _ = _turn(forge_worker, {"battlefield": ["Volcanic Island"], "hand": ["Shock"]}, ["Tap mana sources"], {"choose_mana": "Tap for {U}"})
    before, after = (["Repeat a sequence" in o["label"] for o in f["options"]] for f in _said(frames, "choose_action")[:2])
    assert any(before) and not any(after)


def test_bridge_mana_that_untaps_its_source_is_a_play_and_loops(forge_worker):
    # Grand Architect taps Pili-Pala for {C}{C}, which untap it for one of any color
    frames, res = _turn(forge_worker, {"battlefield": ["Grand Architect", "Pili-Pala", "Island"], "hand": ["Blue Sun's Zenith"], "library": ["Island"] * 30},
                        ["becomes blue", "Tap an untapped", "Repeat a sequence", ("Activate Pili-Pala", "Tap an untapped"), 20, "Cast Blue Sun's Zenith"],
                        {"to pay": "Pili-Pala", "Mana to Produce": "blue", "floating mana": "Pay with {C}{C}", "Choose X": 15, "choose_targets|Blue": "Probe"})
    assert len(res["zones"]["hand"]) == 15 and len(_said(frames, "Mana to Produce")) == 1
    assert not _said(frames, "Blue Sun's Zenith|Which of your floating mana")  # the Architect's {C}{C} is for artifacts, and not offered for it


def test_bridge_the_pilot_says_what_to_tap_where_it_decides_what_else_can_be_played(forge_worker):
    lands = {"battlefield": ["Island", "Mountain", "Forest"], "hand": ["Mind Stone", "Opt", "Shock", "Giant Growth"]}
    frames, res = _turn(forge_worker, lands, ["Cast Mind Stone"], {"choose_payment": "still cast Shock"})
    (paid,) = _said(frames, "choose_payment")
    assert [o["label"].split(": ")[1] for o in paid["options"]] == ["you could still cast Opt {U}", "you could still cast Shock {R}", "you could still cast Giant Growth {G}"]
    assert "Mountain" in res["zones"]["battlefield"] and res["zones"]["battlefield"].count("Island (tapped)") == 1
    # one way leaves all that the others do: it is not asked about, and it is taken. {U}{U} and {U}{R} are both still there
    frames, res = _turn(forge_worker, {"battlefield": ["Volcanic Island", "Island", "Mountain", "Island"], "hand": ["Goblin Piker", "Counterspell", "Izzet Charm"]},
                        ["Cast Goblin Piker"])
    assert not _said(frames, "choose_payment") and "Volcanic Island" in res["zones"]["battlefield"] and "Island" in res["zones"]["battlefield"]
    assert any(why.startswith("paid: ") for why in res["unasked"])


def test_bridge_the_pilot_says_which_sources_float_and_for_what(forge_worker):
    """All were tapped until 2026-12-25, a dual land for its first color, and Gaea's Cradle for one {G}: its amount is a count."""
    frames, res = _turn(forge_worker, {"battlefield": ["Gaea's Cradle", "Underground Sea", "Ancient Tomb", "Forest", "Forest", *["Grizzly Bears"] * 4], "hand": ["Opt"]},
                        ["Tap mana sources", "Cast Opt"], {"choose_mana": ("Tap for {G}{G}{G}{G}", "Tap for {U}", "Leave it", "Tap 1 for {G}")})
    (asked,) = _said(frames, "choose_mana")
    groups = {g["label"].split(" —")[0].split(" [")[0]: [o["label"] for o in asked["options"] if o["group"] == g["group"]] for g in asked["groups"]}
    assert "Tap for {C}{C} (2 damage to you)" in groups["Ancient Tomb"] and "Tap all 2 for {G} each" in groups["Forest x2"]
    assert set(groups["Underground Sea"]) == {"Tap for {U}", "Tap for {B}", "Leave it untapped"}
    assert "Opt" in res["zones"]["graveyard"] and res["zones"]["life"] == 20
    assert {"Ancient Tomb", "Forest", "Forest (tapped)"} <= set(res["zones"]["battlefield"])


def test_bridge_ones_own_spell_can_be_answered_where_that_does_something(forge_worker):
    # Dualcaster Mage copies as it enters: the Bolt resolved before the pilot was asked, until 2026-12-25
    _, res = _turn(forge_worker, {"battlefield": ["Mountain"] * 6, "hand": ["Lightning Bolt", "Dualcaster Mage"]},
                   ["Cast Lightning Bolt", "Cast Dualcaster"], {"choose_targets": "Opponent"})
    assert res["their_zones"]["life"] == 14
    # nothing to do to it: not asked, unless the pilot has said that it holds priority
    bolts = {"battlefield": ["Mountain"] * 3, "hand": ["Lightning Bolt", "Shock"]}
    frames, _ = _turn(forge_worker, bolts, ["Cast Lightning Bolt"], {"choose_targets": "Opponent"})
    assert all(f["state"]["stack"] == [] for f in _said(frames, "choose_action"))
    frames, res = _turn(forge_worker, bolts, ["Hold priority", "Cast Lightning Bolt", "Cast Shock"], {"choose_targets": "Opponent"})
    assert _said(frames, "choose_action")[3 - 1]["state"]["stack"][0]["source"] == "Lightning Bolt" and res["their_zones"]["life"] == 15


def test_bridge_every_artifact_urza_can_tap_counts_towards_a_cost(forge_worker):
    frames, res = _turn(forge_worker, {"battlefield": ["Urza, Lord High Artificer", "Ornithopter", "Memnite", "Shield Sphere", "Darksteel Relic"], "hand": ["Talrand, Sky Summoner"]},
                        ["Cast Talrand"])
    assert "Talrand, Sky Summoner" in res["zones"]["battlefield"] and "Tap an untapped artifact" in frames[0]["options"][1]["label"]


def test_bridge_the_pilot_chooses_among_its_coins_and_what_it_reveals(forge_worker):
    frames, _ = _turn(forge_worker, {"battlefield": ["Swamp"], "hand": ["Blackmail", "Shock", "Opt", "Ponder", "Duress"]}, ["Cast Blackmail"],
                      {"choose_targets": "Probe", "to reveal": ("Opt", "Ponder", "Duress"), "to discard": "Duress"})
    assert not any("Shock" in o["label"] for o in _said(frames, "to discard")[0]["options"])
    (reveals,) = _said(frames, "to reveal")
    assert reveals["source"] == "Blackmail" and "reveals three cards" in reveals["description"]  # Forge does not say what it asks for


def test_bridge_no_sacrifice_and_no_life_goes_unasked_to_keep_something_else_untapped(forge_worker):
    """What a way of paying costs counts beside what it leaves to play (found in a review, 2026-12-25)."""
    frames, res = _turn(forge_worker, {"battlefield": ["Strip Mine", "Swamp", "Lotus Petal"], "their_battlefield": ["Forest"], "hand": ["Walking Corpse"]},
                        ["Cast Walking Corpse"], {"choose_payment": "sacrifices Lotus Petal"})
    (paid,) = _said(frames, "choose_payment")
    usual, other = (o["label"] for o in paid["options"])
    assert "Petal" not in usual and "(sacrifices Lotus Petal)" in other and "Strip Mine" in other.split(": you could")[1]
    assert "Lotus Petal" in res["zones"]["graveyard"] and "Strip Mine" in res["zones"]["battlefield"]
    # Dismember {1}{B/P}{B/P}: a counterspell can be kept up for two life more. Said once, and not asked again as life
    frames, res = _turn(forge_worker, {"battlefield": ["Island", "Island", "Swamp"], "their_battlefield": ["Serra Angel"], "hand": ["Dismember", "Counterspell"]},
                        ["Cast Dismember"], {"choose_payment": "costs you 4 life", "choose_targets": "Serra Angel"})
    (paid,) = _said(frames, "choose_payment")
    assert "(costs you 2 life)" in paid["options"][0]["label"] and "Counterspell" in paid["options"][1]["label"]
    assert res["zones"]["life"] == 16 and res["zones"]["battlefield"].count("Island") == 2 and not _said(frames, "What to pay for")


def test_bridge_floating_mana_that_cannot_pay_is_not_counted_as_spent(forge_worker):
    # {R} floats for the Bolt whatever pays {U}{U}: the black source is kept without a question whether to keep the red one
    frames, res = _turn(forge_worker, {"battlefield": ["Mountain", "Island", "Volcanic Island", "Underground Sea"], "hand": ["Lightning Bolt", "Fatal Push", "Coral Merfolk"],
                                       "their_battlefield": ["Llanowar Elves"]},
                        ["Tap mana sources", "Cast Coral Merfolk", "Cast Lightning Bolt"], {"choose_mana": ("Tap", "Leave", "Leave", "Leave"), "choose_targets": "Opponent"})
    assert not _said(frames, "choose_payment") and "Underground Sea" in res["zones"]["battlefield"] and res["their_zones"]["life"] == 17


def test_bridge_what_mana_may_be_spent_on_is_said(forge_worker):
    frames, _ = _turn(forge_worker, {"battlefield": ["Eldrazi Temple"], "hand": ["Sol Ring"]}, ["Tap mana sources"], {"choose_mana": "Leave"})
    labels = [o["label"] for o in _said(frames, "choose_mana")[0]["options"]]
    assert labels == ["Tap for {C}{C} (spend this mana only to cast colorless Eldrazi spells or activate abilities of colorless Eldrazi)", "Tap for {C}", "Leave it untapped"]


def test_bridge_a_loops_step_keeps_the_optional_cost_it_was_chosen_with(forge_worker):
    frames, res = _turn(forge_worker, {"battlefield": ["Island"] * 12, "their_battlefield": ["Forest"] * 3, "hand": ["Capsize"]},
                        ["Repeat a sequence", "with Buyback", 2], {"choose_targets": "Forest", "choose_mana": "Leave"})
    assert res["zones"]["hand"] == ["Capsize"] and res["their_zones"]["battlefield"].count("Forest") == 1, _said(frames, "choose_action")[-1]["description"]


def test_bridge_dice_that_cannot_be_paid_for_are_not_asked_about_for_ever(forge_worker):
    frames, res = _turn(forge_worker, {"battlefield": ["Monitor Monitor", "Island", "Island", "Island", "Island"], "hand": ["Contact Other Plane"], "library": ["Island"] * 20},
                        ["Cast Contact Other Plane"], {"rolling again": ("",), "Scry": "Island"})  # from 10 on it scries too
    assert _said(frames, "rolling again")[0]["source"] == "Contact Other Plane"
    assert len(_said(frames, "rolling again")) == 1 and "could not pay" in _said(frames, "choose_action")[-1]["description"]
