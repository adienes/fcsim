"""What a run is held to and told it cost: every reply is counted that came back, whatever it said, and every one that did not."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from fcsim.agents import AgyRunner, Budget, ClaudeCodeRunner, Halt, PersistentStreamRunner, Reply, RunnerError, UnusableReply

SCHEMA = {"type": "object", "properties": {"choice": {"type": "integer"}}, "required": ["choice"]}
SILENT = "sys.stdin.read() if 'stream-json' in sys.argv else time.sleep(5)"  # answers nothing; a session ends when its input does


def cli(tmp_path: Path, body: str) -> str:
    """A command that runs this Python in place of `claude` or `agy`."""
    path = tmp_path / "cli"
    path.write_text(f"#!{sys.executable}\nimport json, sys, time\n{body}", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def claude_turns(*turns: dict) -> str:
    """A `claude` session that answers each line it is sent with the next of these results."""
    return (f"turns = json.loads({json.dumps(json.dumps(turns))})\n"
            "for line, turn in zip(sys.stdin, turns):\n"
            "    print(json.dumps({'type': 'result', 'subtype': 'success', **turn}), flush=True)\n")


def test_a_reply_in_the_wrong_form_is_an_unusable_reply_with_what_it_cost_from_every_cli(tmp_path):
    budget = Budget(max_calls=9)
    with pytest.raises(UnusableReply) as raised:
        ClaudeCodeRunner(budget=budget, executable=cli(tmp_path, "print(json.dumps({'result': 'no', 'total_cost_usd': 1.5}))")).ask("s", "p", schema=SCHEMA)
    assert raised.value.reply.cost_usd == budget.cost_usd == 1.5

    # The persistent session asks again in the same session; the cost it tells is the session's so far. All of it was dropped.
    budget = Budget(max_calls=9)
    turns = claude_turns({"result": "no", "total_cost_usd": 1.5, "usage": {"input_tokens": 100}}, {"result": "still no", "total_cost_usd": 2.0, "usage": {"input_tokens": 150}})
    with PersistentStreamRunner("claude", budget=budget, executable=cli(tmp_path, turns)) as runner, pytest.raises(UnusableReply) as raised:
        runner.ask("s", "p", schema=SCHEMA)
    assert raised.value.reply.cost_usd == budget.cost_usd == 2.0 and raised.value.reply.tokens == budget.tokens == {"input_tokens": 250} and budget.calls == 2

    # `agy` gives no cost, so its tokens are all there is to count.
    budget = Budget(max_calls=9, max_cost_usd=None)
    with pytest.raises(UnusableReply) as raised:
        AgyRunner(budget=budget, executable=cli(tmp_path, "print(json.dumps({'status': 'SUCCESS', 'response': 'no', 'usage': {'input_tokens': 70}}))")).ask("s", "p", schema=SCHEMA)
    assert raised.value.reply.tokens == budget.tokens == {"input_tokens": 70} and budget.unpriced_calls == 1


def test_a_reply_that_reports_an_error_is_counted_and_a_session_keeps_what_its_first_turn_cost_when_the_repair_fails(tmp_path):
    budget = Budget(max_calls=9)
    with PersistentStreamRunner("claude", budget=budget, executable=cli(tmp_path, claude_turns({"is_error": True, "result": "bad request", "total_cost_usd": 0.5}))) as runner:
        with pytest.raises(RunnerError, match="bad request") as raised:
            runner.ask("s", "p", schema=SCHEMA)
    assert budget.cost_usd == 0.5 and not isinstance(raised.value, UnusableReply)          # it answers nothing: its caller must see the error, as a limit reached
    turns = claude_turns({"result": "no", "total_cost_usd": 0.5}, {"is_error": True, "result": "bad request", "total_cost_usd": 0.75})
    with PersistentStreamRunner("claude", budget=budget, executable=cli(tmp_path, turns)) as runner, pytest.raises(RunnerError, match="bad request"):
        runner.ask("s", "p", schema=SCHEMA)
    assert budget.cost_usd == 1.25
    budget = Budget(max_calls=9, max_cost_usd=None)
    failed = "print(json.dumps({'status': 'ERROR', 'error': 'bad request', 'usage': {'input_tokens': 70}}))"
    with pytest.raises(RunnerError, match="bad request"):
        AgyRunner(budget=budget, executable=cli(tmp_path, failed)).ask("s", "p", schema=SCHEMA)
    assert budget.tokens == {"input_tokens": 70}


@pytest.mark.parametrize("make", [lambda **more: ClaudeCodeRunner(**more), lambda **more: PersistentStreamRunner("claude", **more), lambda **more: AgyRunner(**more)])
def test_a_call_that_never_came_back_leaves_the_estimate_unknown_in_the_run_as_in_the_batch(tmp_path, monkeypatch, make):
    """The model may have run and been billed. The time and the lost reply of a batch's call were not in the run's count at all."""
    run, silent = Budget(max_calls=9, max_cost_usd=None), cli(tmp_path, SILENT)
    batch = run.child()
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    monkeypatch.setattr(ClaudeCodeRunner, "tell", staticmethod(lambda line: None))
    with pytest.raises(RunnerError, match="did not answer within"):
        make(budget=batch, timeout=0.1, executable=silent).ask("s", "p")
    for budget in (run, batch):
        assert (budget.calls, budget.lost_replies, budget.to_dict()["estimated_cost_usd"]) == (4, 4, None) and budget.seconds >= 0.4


def test_a_batchs_share_of_a_run_is_told_what_the_run_has_left_not_what_the_batch_has(tmp_path):
    run = Budget(max_calls=9, max_cost_usd=5.0)
    mine, other = run.child(), run.child()
    other.begin()
    other.record(Reply(None, "", cost_usd=4.0))
    told = "print(json.dumps({'result': sys.argv[sys.argv.index('--max-budget-usd') + 1], 'total_cost_usd': 0.25}))"
    assert ClaudeCodeRunner(budget=mine, executable=cli(tmp_path, told)).ask("s", "p").text == "1.00"
    assert (mine.cost_usd, run.cost_usd, mine.calls, run.calls) == (0.25, 4.25, 1, 2)
    assert mine.left_usd() == run.left_usd() == 0.75 and Budget(max_cost_usd=None).left_usd() is None


def test_every_cli_waits_and_then_stops_the_run_where_it_cannot_start_a_session(tmp_path, monkeypatch):
    """Only the persistent sessions did: a one-shot `agy` that was not logged in handed its decision to Forge's AI at once."""
    slept: list[float] = []
    monkeypatch.setattr("time.sleep", lambda seconds: slept.append(seconds) if seconds >= 1 else None)   # subprocess waits in milliseconds too
    runner = AgyRunner(budget=Budget(max_calls=9, max_cost_usd=None), executable=cli(tmp_path, "sys.exit('Error: authentication required')"))
    with pytest.raises(Halt, match="authentication required"):
        runner.ask("s", "p", schema=SCHEMA)
    assert slept == [30, 90, 180] and runner.budget.calls == 4


def test_an_agy_session_that_never_starts_is_an_error_like_any_other(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    with PersistentStreamRunner("agy", budget=Budget(max_calls=9, max_cost_usd=None), timeout=0.1, executable=cli(tmp_path, SILENT)) as runner:
        with pytest.raises(RunnerError, match="did not answer within"):
            runner.ask("s", "p", schema=SCHEMA)
