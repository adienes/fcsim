from __future__ import annotations

import json
import subprocess
import tomllib
from pathlib import Path

import pytest

from fcsim.agents import BOOKKEEPING, Budget, BudgetExceeded, ClaudeCodeRunner, CodexRunner, Reply, Role, Roles, RunnerError, cost_summary, make_runner
from fcsim.agents.schemas import strict_schema, strip_optional_nulls
from fcsim.audit import VERDICT_SCHEMA
from fcsim.cli import main
from fcsim.mcp import McpConnection
from test_hooks import at_the_command_line

CONNECTION = McpConnection("fcsim", "http://127.0.0.1:12345/mcp", {"Authorization": "Bearer test"}, ("get_view", "keep"))
HELP = "--ignore-user-config --ignore-rules --ephemeral --output-schema --output-last-message"


def test_factory_defaults_are_specific_to_backend():
    assert isinstance(make_runner(), ClaudeCodeRunner)
    assert make_runner().model == "claude-opus-5-5"
    assert make_runner("codex").model == "codex-default"
    assert make_runner("codex", model="chosen").model == "chosen"
    with pytest.raises(RunnerError, match="Unknown model backend"):
        make_runner("unknown")
    with pytest.raises(RunnerError, match="no USD estimate"):
        make_runner("codex", budget=Budget())
    with pytest.raises(RunnerError, match="Unsupported codex effort"):
        make_runner("codex", effort="max")


def test_unknown_cost_is_not_zero_and_call_limit_still_applies():
    budget = Budget(max_calls=2, max_cost_usd=None)
    budget.begin()
    budget.record(Reply(None, "claude", cost_usd=.4, tokens={"input_tokens": 10}))
    budget.begin()
    budget.record(Reply(None, "codex", tokens={"input_tokens": 20}))
    assert budget.to_dict()["estimated_cost_usd"] is None
    assert budget.to_dict()["reported_cost_usd"] == .4
    assert budget.tokens["input_tokens"] == 30
    assert "unavailable" in cost_summary(budget.to_dict())
    with pytest.raises(BudgetExceeded):
        budget.begin()


@pytest.mark.parametrize("limit", [None, 5])
def test_claude_receives_only_the_granted_mcp_tools(monkeypatch, limit):
    monkeypatch.setattr("shutil.which", lambda _: "/bin/claude")
    def run(command, **kwargs):
        assert kwargs["input"] == "wake"
        assert command[command.index("--system-prompt") + 1] == "system"
        assert command[command.index("--tools") + 1] == ""
        assert "--strict-mcp-config" in command and "--no-session-persistence" in command
        config = json.loads(command[command.index("--mcp-config") + 1])
        assert config["mcpServers"]["fcsim"]["headers"] == CONNECTION.headers
        assert command[command.index("--allowedTools") + 1] == "mcp__fcsim__get_view,mcp__fcsim__keep"
        assert ("--max-budget-usd" in command) == (limit is not None)
        return subprocess.CompletedProcess(command, 0, json.dumps({"result": "kept", "total_cost_usd": .2}), "")
    monkeypatch.setattr(subprocess, "run", run)
    runner = ClaudeCodeRunner(budget=Budget(max_cost_usd=limit))
    assert runner.ask("system", "wake", tools=CONNECTION).text == "kept"
    assert runner.budget.cost_usd == .2


def codex_stub(monkeypatch, *, events=None, answer='{"ok":true}', returncode=0, failure=None):
    calls = []
    monkeypatch.setattr("shutil.which", lambda _: "/bin/codex")
    def run(command, **kwargs):
        if command == ["codex", "exec", "--help"]:
            return subprocess.CompletedProcess(command, 0, HELP, "")
        calls.append((command, kwargs))
        if failure:
            raise failure
        Path(command[command.index("--output-last-message") + 1]).write_text(answer)
        lines = events if events is not None else [{"type": "turn.completed", "usage": {
            "input_tokens": 30, "cached_input_tokens": 20, "output_tokens": 5}}]
        return subprocess.CompletedProcess(command, returncode, "\n".join(json.dumps(e) for e in lines), "failure")
    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_codex_configuration_and_accounting(monkeypatch):
    calls = codex_stub(monkeypatch)
    runner = CodexRunner(effort="high")
    reply = runner.ask("system", "wake", schema={"type": "object", "properties": {"ok": {"type": "boolean"}}}, tools=CONNECTION)
    command, options = calls[0]
    assert options["input"] == "wake"
    assert not Path(options["cwd"]).exists()  # private instructions and answer were removed
    assert "--model" not in command  # never send Claude's default model to Codex
    config = tomllib.loads("\n".join(command[i + 1] for i, value in enumerate(command) if value == "--config"))
    assert config["approval_policy"] == "never" and config["web_search"] == "disabled"
    assert config["features"]["shell_tool"] is False and config["features"]["plugins"] is False
    assert config["features"]["skip_host_skill_discovery"] is True
    assert config["mcp_servers"]["fcsim"]["enabled_tools"] == ["get_view", "keep"]
    assert config["mcp_servers"]["fcsim"]["http_headers"] == CONNECTION.headers
    assert reply.data == {"ok": True} and reply.cost_usd is None
    assert runner.budget.tokens["input_tokens"] == 10
    assert runner.budget.tokens["cache_read_input_tokens"] == 20
    assert runner.budget.to_dict()["estimated_cost_usd"] is None


@pytest.mark.parametrize("events,answer,returncode", [
    ([{"type": "turn.failed", "error": {"message": "failed"}}], "answer", 0),
    ([{"type": "turn.completed"}], "answer", 1),
    ([], "answer", 0),
    ([{"type": "turn.completed"}], "", 0),
    (["not an event"], "answer", 0),
])
def test_codex_failed_attempts_are_counted(monkeypatch, events, answer, returncode):
    codex_stub(monkeypatch, events=events, answer=answer, returncode=returncode)
    runner = CodexRunner(budget=Budget(max_calls=1, max_cost_usd=None))
    with pytest.raises(RunnerError):
        runner.ask("system", "wake")
    assert runner.budget.calls == 1 and runner.budget.unpriced_calls == 1
    with pytest.raises(BudgetExceeded):
        runner.ask("system", "wake")


def test_codex_timeout_and_invalid_structured_output(monkeypatch):
    slept = []
    monkeypatch.setattr("time.sleep", slept.append)
    codex_stub(monkeypatch, failure=subprocess.TimeoutExpired("codex", 1))
    runner = CodexRunner(timeout=1)
    with pytest.raises(RunnerError, match="did not answer within 1 seconds"):
        runner.ask("system", "wake", tools=CONNECTION)  # it may have acted at the table before it hung
    assert runner.budget.calls == runner.budget.lost_replies == 1 and not slept
    with pytest.raises(RunnerError, match="did not answer within 1 seconds"):
        runner.ask("system", "wake")
    assert runner.budget.calls == runner.budget.lost_replies == 5 and slept == [30, 90, 180]
    codex_stub(monkeypatch, answer="not json")
    with pytest.raises(RunnerError, match="JSON object"):
        runner.ask("system", "wake", schema=VERDICT_SCHEMA)
    assert runner.budget.calls == 6


def test_old_codex_fails_before_a_model_attempt(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _: "/bin/codex")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 0, "old help", ""))
    runner = CodexRunner()
    with pytest.raises(RunnerError, match="Update Codex CLI"):
        runner.ask("system", "wake")
    assert runner.budget.calls == 0


def test_optional_schema_fields_round_trip_without_null_hooks():
    strict = strict_schema(VERDICT_SCHEMA)
    hook_schema = strict["properties"]["hooks"]["items"]
    assert set(hook_schema["required"]) == set(hook_schema["properties"])
    assert "seat" not in VERDICT_SCHEMA["properties"]["hooks"]["items"]["required"]
    hook = {"kind": "event_trigger", "handle": "c1", "source": "Example", "text": "Trigger",
            "step": None, "seat": None, "whose": None, "controller": None}
    answer = {"verdict": "ok", "findings": [], "hooks": [hook]}
    restored = strip_optional_nulls(answer, VERDICT_SCHEMA)
    assert restored["hooks"][0] == {key: value for key, value in hook.items() if value is not None}


@pytest.mark.parametrize("command", ["goldfish", "pod"])
@pytest.mark.parametrize("backend,auditor,cost", [("claude", None, 15), ("codex", None, None), ("claude", "codex", None)])
def test_cli_selects_backends_and_shared_budget(monkeypatch, tmp_path, command, backend, auditor, cost):
    (tmp_path / "report.md").write_text("Report")
    seen = []
    def play(*args, **kwargs):
        seen.extend([*args[1].seats, args[1].auditor] if command == "pod" else [args[1], args[2]])   # a pod is given its roles; a goldfish its pilot and its auditor
        return {"directory": str(tmp_path), "stopped": False}
    at_the_command_line(monkeypatch, "goldfish" if command == "goldfish" else "play_pod", play)
    at_the_command_line(monkeypatch, "CardDatabase", lambda: None)
    at_the_command_line(monkeypatch, "RulesReference", lambda: None)
    argv = [command, "deck.txt"] + (["other.txt"] if command == "pod" else []) + ["--backend", backend]
    if auditor:
        argv += ["--audit-backend", auditor]
    assert main(argv) == 0
    assert all(r.backend == backend for r in seen[:-1])
    assert seen[-1].backend == (auditor or backend)
    assert all(r.budget is seen[0].budget for r in seen)
    assert seen[0].budget.max_cost_usd == (40 if command == "pod" and cost else cost)


def test_the_cli_builds_the_roles_of_a_game_from_its_options(monkeypatch, tmp_path):
    (tmp_path / "report.md").write_text("Report")
    seen = {}
    at_the_command_line(monkeypatch, "play_pod", lambda decks, roles, database, **kwargs: seen.update(roles=roles, **kwargs) or {"directory": str(tmp_path), "stopped": False})
    at_the_command_line(monkeypatch, "CardDatabase", lambda: None)
    at_the_command_line(monkeypatch, "RulesReference", lambda: None)
    assert main(["pod", "a.txt", "b.txt", "--model", "big", "--effort", "high"]) == 0
    roles = seen["roles"]
    # Said nothing, a game runs as it always did: quick questions to the players' model at low effort, and nobody else stands apart.
    assert [(r.model, r.effort) for r in roles.triage] == [("big", "low")] * 2 and roles.bookkeeping is None and roles.judge is None and roles.refresh is None
    assert roles.notes == {"triage": "the players' model: no --triage-model was given"} and seen["background_audits"] is True
    assert roles.record()["judge"] == roles.record()["auditor"] and roles.record()["notes"]["judge"] == "the auditor's runner"
    assert all(r.budget is roles.auditor.budget for r in [*roles.seats, *roles.triage])
    assert main(["pod", "a.txt", "b.txt", "c.txt", "--model", "big", "--effort", "high", "--bookkeeping-effort", "low", "--judge-model", "wise", "--judge-effort", "max",
                 "--refresh-effort", "low", "--triage-model", "small", "--triage-backend", "codex", "--max-cost", "none", "--no-background-audits"]) == 0
    roles = seen["roles"]
    assert [(r.backend, r.model, r.effort) for r in roles.bookkeeping] == [("claude", "big", "low")] * 3                      # in part: the rest is the players'
    assert (roles.judge.model, roles.judge.effort) == ("wise", "max") and (roles.refresh.model, roles.refresh.effort) == (roles.auditor.model, "low")
    assert [(r.backend, r.model) for r in roles.triage] == [("codex", "small")] * 3 and seen["background_audits"] is False
    assert roles.notes == {"bookkeeping": "the players' model: no --bookkeeping-model was given", "refresh": "the auditor's model: no --refresh-model was given"}
    assert roles.seats[0].timeout == roles.bookkeeping[0].timeout == 1800 != roles.judge.timeout                               # whoever plays a wake has a turn's time
    # A goldfish reads the hook library and can wait for each audit, as a pod can.
    fished = {}
    at_the_command_line(monkeypatch, "goldfish", lambda *args, **kwargs: fished.update(kwargs) or {"directory": str(tmp_path), "stopped": False})
    assert main(["goldfish", "deck.txt", "--no-background-audits"]) == 0
    assert str(fished["hook_library"]).endswith("hooks.json") and fished["background_audits"] is False


def test_cli_rejects_an_unenforceable_dollar_limit(capsys):
    assert main(["goldfish", "deck.txt", "--backend", "codex", "--max-cost", "1"]) == 2
    assert "Codex has no USD estimate" in capsys.readouterr().err


def test_the_session_limits_own_message_says_how_long_to_wait():
    import datetime

    from fcsim.agents import seconds_until_reset
    said = "model error: Claude Code reported an error: You've hit your session limit · resets 3:30pm (America/New_York)"
    assert seconds_until_reset(said, datetime.datetime(2026, 9, 21, 13, 35)) == 115 * 60 + 120
    assert seconds_until_reset(said, datetime.datetime(2026, 9, 21, 15, 31)) == (24 * 60 - 1) * 60 + 120      # that time has passed: tomorrow's
    assert seconds_until_reset("limit · resets 12am", datetime.datetime(2026, 9, 21, 23, 0)) is None             # not the session limit's message
    assert seconds_until_reset("You've hit your session limit · resets 12am", datetime.datetime(2026, 9, 21, 23, 0)) == 3600 + 120
    assert seconds_until_reset("model error: The model did not answer within 600 seconds.") is None
    # Antigravity's quota, which says how long rather than when; and its per-minute 429s, which are only worth a pause
    quota = "agy failed (ERROR): Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 61h8m10s."
    assert seconds_until_reset(quota) == 61 * 3600 + 8 * 60 + 10 + 120
    assert seconds_until_reset("RESOURCE_EXHAUSTED (code 429): Individual quota reached. Resets in 45m.") == 45 * 60 + 120
    per_minute = "RESOURCE_EXHAUSTED (code 429): Quota exceeded for quota metric 'Non-Inference Requests' per minute"
    assert seconds_until_reset(per_minute) is None

    from fcsim.agents.runner import transient
    assert transient(per_minute) and not transient(quota + ": RESOURCE_EXHAUSTED (code 429)")


def test_an_error_on_the_apis_own_side_is_tried_again_and_the_rest_are_not(monkeypatch):
    import json
    import subprocess

    from fcsim.agents import claude, runner
    from fcsim.agents.runner import transient

    assert transient("Claude Code reported an error: API Error: 529 Overloaded. This is a server-side issue, usually temporary")
    assert transient("API Error: 500 Internal server error") and not transient("You've hit your session limit · resets 3:30pm") \
        and not transient("The model did not answer in the requested form: hello")
    answers = [{"is_error": True, "result": "API Error: 500 Internal server error. This is a server-side issue, usually temporary — try again in a moment."},
               {"is_error": True, "result": "API Error: 529 Overloaded"},
               {"result": "fine", "structured_output": {"ok": True}, "total_cost_usd": 0.01, "usage": {}}]
    slept, told = [], []
    monkeypatch.setattr(claude.shutil, "which", lambda name: "/usr/bin/claude")
    monkeypatch.setattr(claude.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, stdout=json.dumps(answers.pop(0)), stderr=""))
    monkeypatch.setattr(runner.time, "sleep", slept.append)
    monkeypatch.setattr(ClaudeCodeRunner, "tell", staticmethod(told.append))
    reply = ClaudeCodeRunner().ask("system", "prompt", schema={"type": "object"})
    assert reply.data == {"ok": True} and slept == [30, 90] and len(told) == 2 and "529 Overloaded" in told[1]
    answers[:] = [{"is_error": True, "result": "You've hit your session limit · resets 3:30pm (America/New_York)"}]
    with pytest.raises(RunnerError, match="session limit"):
        ClaudeCodeRunner().ask("system", "prompt")
    assert slept == [30, 90]                                                                     # not the API's trouble: raised at once
    answers[:] = [{"is_error": True, "result": "API Error: 529 Overloaded"}] * 4
    with pytest.raises(RunnerError, match="529"):
        ClaudeCodeRunner().ask("system", "prompt")
    assert slept == [30, 90, 30, 90, 180]                                                        # three more tries, then it is raised
    assert transient("The model did not answer within 600 seconds.")                            # a hung call is tried again too
    from fcsim.mcp.connection import McpConnection
    answers[:] = [{"is_error": True, "result": "API Error: 529 Overloaded"}]
    with pytest.raises(RunnerError, match="529"):                                               # a session with tools is its caller's to retry
        ClaudeCodeRunner().ask("system", "prompt", tools=McpConnection(name="table", url="http://127.0.0.1:1/mcp", headers={}, allowed_tools=("pass_priority",)))
    assert slept == [30, 90, 30, 90, 180]


def test_an_error_is_labelled_by_where_it_came_from(capsys, tmp_path):
    from fcsim import cli
    from fcsim.cards import CardsError
    from fcsim.rules import RulesError
    assert main(["rubric", str(tmp_path / "no-such-game")]) == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "rubric_error"          # once every error was a cards_error
    assert cli.error_code(CardsError("x"), "pod") == "cards_error" and cli.error_code(RulesError("x"), "pod") == "rules_error"
    assert cli.error_code(RunnerError("x"), "pod") == "model_error" and cli.error_code(OSError("x"), "pod") == "pod_error"
    assert set(cli.COMMANDS) == set(cli.parser()._subparsers._group_actions[0].choices)   # every command has its parser and its function


def test_the_roles_of_a_game_are_one_table_and_a_role_left_out_is_played_by_the_one_it_stands_in_for():
    budget = Budget()
    roles = Roles.build({"seat": Role("claude", "claude-opus-5-5", "medium"), "triage": Role("claude", "claude-haiku-4-5", "low"),
                         "auditor": Role("claude", None, "medium"), "bookkeeping": [Role(effort="low"), Role(effort="low"), Role(effort="high")]},
                        seats=3, budget=budget, notes={"triage": "asked for"}, timeout=1800)
    assert [r.effort for r in roles.seats] == ["medium"] * 3 and roles.seats[0].timeout == 1800 and roles.triage[0].timeout != 1800
    assert all(r.budget is budget for r in [*roles.seats, *roles.triage, *roles.bookkeeping, roles.auditor])     # one budget caps the game
    # A wake that carries out what is decided goes to the bookkeeping runner; every other wake to the seat's own.
    assert BOOKKEEPING == {"triggers", "resolution", "combat_damage", "held_step"}
    assert roles.wake(2, "triggers") is roles.bookkeeping[2] and roles.wake(2, "priority") is roles.seats[2] and roles.wake(0, "correction") is roles.seats[0]
    assert roles.of("triage", 1) is roles.triage[1] and roles.of("judge") is roles.auditor and roles.of("refresh") is roles.auditor
    record = roles.record()
    assert record["triage"][0] == {"backend": "claude", "model": "claude-haiku-4-5", "effort": "low"} and record["bookkeeping"][2]["effort"] == "high"
    assert record["judge"] == record["auditor"] == record["refresh"]
    assert record["notes"] == {"judge": "the auditor's runner", "refresh": "the auditor's runner", "triage": "asked for"}
    assert roles.seated([2, 0, 1]).bookkeeping[0] is roles.bookkeeping[2] and roles.seated([2, 0, 1]).auditor is roles.auditor
    # With nothing said, a seat's own runner answers everything asked of the seat: a game played as games were.
    plain = Roles(seats=roles.seats, auditor=roles.auditor)
    assert plain.wake(1, "triggers") is plain.seats[1] and plain.of("triage", 1) is plain.seats[1]
    assert plain.record()["notes"] == {"bookkeeping": "the seat's runner", "triage": "the seat's runner", "judge": "the auditor's runner",
                                       "refresh": "the auditor's runner"}
