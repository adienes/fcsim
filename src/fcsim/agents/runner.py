"""Runner contract, shared accounting, and the Claude Code and test adapters."""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Protocol

from ..mcp.connection import McpConnection


def seconds_until_reset(message: str, now: datetime.datetime | None = None) -> int | None:
    """How long until the subscription's limit resets, from what the CLI says when it is reached, or None if the message is
    about something else. Claude Code gives a clock time ("You've hit your session limit · resets 3:30pm (America/New_York)"),
    read as this machine's local time; Antigravity a span ("Individual quota reached. Please upgrade your subscription to
    increase your limits. Resets in 61h8m10s."). Two minutes to spare either way."""
    found = re.search(r"session limit.*?resets\s+(\d{1,2})(?::(\d{2}))?\s*([ap]m)", message, re.I | re.S)
    if found:
        now = now or datetime.datetime.now()
        hour = int(found[1]) % 12 + (12 if found[3].lower() == "pm" else 0)
        reset = now.replace(hour=hour, minute=int(found[2] or 0), second=0, microsecond=0)
        if reset <= now:
            reset += datetime.timedelta(days=1)
        return int((reset - now).total_seconds()) + 120
    span = re.search(r"resets in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+)s)?", message, re.I)
    if span and any(span.groups()) and "quota" in message.lower():
        hours, minutes, seconds = (int(part or 0) for part in span.groups())
        return hours * 3600 + minutes * 60 + seconds + 120
    return None


# Every call is a fresh process, and a bare call spent a median 1.3 s outside the API starting up and shutting down, with
# update checks and telemetry among it; without them 0.65 s. About two hundred calls a game.
_QUIET = {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1", "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1"}

DEFAULT_MODEL = "claude-opus-5-5"
AUDIT_EFFORT = "medium"  # never left to the CLI's default, which drifted: see `cli.shared.model_options`

_TRANSIENT = re.compile(r"\b(429|500|502|503|504|529)\b|overloaded|server-side issue|internal server error|try again in a moment"
                        r"|resource.?exhausted|rate.?limit|did not answer within", re.I)  # a hung call too: a sixth game stopped on an audit that never came back
# what `agy` says while it cannot reach its server, as in the first seconds after the machine wakes: four decisions of a game
# went to Forge's AI that way (2026-12-24). It says the same when it is not logged in, or of a model that does not exist
_NOT_REACHED = re.compile(r"authentication required|invalid model selection", re.I)
_PAUSES = (30, 90, 180)  # seconds before each of three more attempts at a call that failed on the server's side


def transient(message: str) -> bool:
    """Whether the error is the API's own passing trouble (a 500, a 529 Overloaded, a 429 for too many requests a minute),
    worth trying again, as against a subscription limit (`seconds_until_reset`), a bad request or a model that would not
    answer in form. Two games in one evening stopped on such errors, one of them at round 8 of a game that had gone well; a
    player at a table would have waited a minute. Antigravity's quota comes as a 429 too, with the hours until it resets."""
    return bool(_TRANSIENT.search(message)) and "session limit" not in message.lower() and seconds_until_reset(message) is None


def not_reached(message: str) -> bool:
    """Whether the CLI could not start a session at all: worth waiting for, and if it goes on, nothing will be answered."""
    return bool(_NOT_REACHED.search(message))


class RunnerError(RuntimeError):
    """The model could not be run, or did not answer in the form asked for."""


class UnusableReply(RunnerError):
    """A reply that came back, and was billed, without an answer in the form asked for: it broke the schema, was cut off,
    or was declined. It carries the reply, so a caller that asks again can count what the miss cost."""

    def __init__(self, message: str, reply: Reply):
        super().__init__(message)
        self.reply = reply


class Halt(RunnerError):
    """No further call will be answered in this run as things stand: a limit is reached, or the API refuses every request
    (a bad key, no credit, a request it will never accept). A game stops where it is rather than go on with another player
    in the seat, and a batch stops with it: a game finished by Forge's AI would be recorded as the pilot's."""


class BudgetExceeded(Halt):
    """A hard limit was reached. Nothing further is sent."""


class LimitReached(Halt):
    """The subscription's limit was reached (Claude Code's session limit, Antigravity's quota): no call will be answered
    until it resets, `seconds` from when this was raised."""

    def __init__(self, message: str, seconds: int):
        super().__init__(message)
        self.seconds = seconds


@dataclass
class Budget:
    """Attempt limit and optional reported-cost limit, shared by every role in a run.

    Backends without dollar estimates must use max_cost_usd=None. Their usage is
    counted in calls and tokens; a missing cost is never reported as zero.
    """
    max_calls: int = 50
    max_cost_usd: float | None = 5.0
    calls: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0
    tokens: dict[str, int] = field(default_factory=dict)
    unpriced_calls: int = 0
    # Requests that went out and whose reply never came (a reset or a timeout after sending): the server may have run them
    # and billed them, at a cost no one here knows, so they make the estimate unavailable rather than low.
    lost_replies: int = 0

    def check(self) -> None:
        if self.calls >= self.max_calls:
            raise BudgetExceeded(f"The run's limit of {self.max_calls} model calls is used up.")
        if self.max_cost_usd is not None and self.cost_usd >= self.max_cost_usd:
            raise BudgetExceeded(f"The run's limit of ${self.max_cost_usd:.2f} (estimated) is used up.")

    def begin(self) -> None:
        """Count the attempt before it is launched, so a call that fails still uses up the limit."""
        self.check()
        self.calls += 1

    def record(self, reply: Reply) -> None:
        if reply.cost_usd is None:
            self.unpriced_calls += 1
        else:
            self.cost_usd += reply.cost_usd
        self.seconds += reply.seconds
        for key, value in reply.tokens.items():
            self.tokens[key] = self.tokens.get(key, 0) + value

    def child(self) -> "ChildBudget":
        """A budget for one batch among several played at once: it counts that batch's own calls and cost, and counts
        them in this one too, which keeps the limits."""
        return ChildBudget(parent=self, max_calls=self.max_calls, max_cost_usd=self.max_cost_usd)

    def to_dict(self) -> dict:
        return {"calls": self.calls, "max_calls": self.max_calls,
                "estimated_cost_usd": None if self.unpriced_calls or self.lost_replies else round(self.cost_usd, 4),
                "reported_cost_usd": round(self.cost_usd, 4), "unpriced_calls": self.unpriced_calls,
                "lost_replies": self.lost_replies,
                "max_cost_usd": self.max_cost_usd, "seconds": round(self.seconds, 1), "tokens": self.tokens}



_SHARED = threading.Lock()  # the budget batches played at once share


@dataclass
class ChildBudget(Budget):
    """One batch's share of a run's budget (`Budget.child`). Batches played at once each see what they spent, which a
    difference of the shared budget before and after would mix up; every call and cost is also counted in the parent,
    whose limits stop every batch."""

    parent: Budget | None = None

    def check(self) -> None:
        if self.parent is not None:
            self.parent.check()
        super().check()

    def begin(self) -> None:
        if self.parent is not None:
            with _SHARED:
                self.parent.begin()
        self.calls += 1

    def record(self, reply: "Reply") -> None:
        if self.parent is not None:
            with _SHARED:
                self.parent.record(reply)
        super().record(reply)

@dataclass
class Reply:
    data: dict | None          # the structured answer, when a schema was given
    text: str
    cost_usd: float | None = None
    seconds: float = 0.0
    tokens: dict[str, int] = field(default_factory=dict)
    model: str = ""

    @property
    def estimated_cost_usd(self) -> float | None:
        return round(self.cost_usd, 4) if self.cost_usd is not None else None


class Runner(Protocol):
    backend: str
    model: str
    budget: Budget

    def ask(self, system: str, prompt: str, *, schema: dict | None = None,
            tools: McpConnection | None = None) -> Reply: ...


def cost_summary(usage: dict) -> str:
    cost = usage["estimated_cost_usd"]
    if cost is None:
        unknown = usage["unpriced_calls"] + usage.get("lost_replies", 0)
        return (f"USD estimate unavailable for {unknown} call(s); "
                f"${usage['reported_cost_usd']:.2f} reported for the remaining calls")
    return f"${cost:.2f} estimated at list prices (subscription usage, not a charge)"


class ClaudeCodeRunner:
    backend = "claude"

    def __init__(self, *, model: str = DEFAULT_MODEL, effort: str | None = None, budget: Budget | None = None,
                 timeout: int = 600, executable: str = "claude"):
        if effort not in (None, "low", "medium", "high", "xhigh", "max"):
            raise RunnerError(f"Unsupported Claude effort: {effort!r}; use low, medium, high, xhigh or max.")
        self.model, self.effort, self.timeout, self.executable = model, effort, timeout, executable
        self.budget = budget or Budget()

    def ask(self, system: str, prompt: str, *, schema: dict | None = None,
            tools: McpConnection | None = None) -> Reply:
        """One fresh session, requesting structured output when a schema is supplied. A question without tools that fails on
        the API's side, or hangs, is asked again, up to three more times with a pause between; everything else is raised at
        once. A session with tools is not: it may have acted at the table before it failed, and asked again with the same
        prompt it would act from a board that has moved. Its caller knows what it did, and decides."""
        for pause in (*_PAUSES, None):
            try:
                return self._ask(system, prompt, schema=schema, tools=tools)
            except RunnerError as error:
                if pause is None or tools is not None or not transient(str(error)):
                    raise
                self.tell(f"the model's API failed on its own side ({str(error)[:120]}); trying again in {pause} s")
                time.sleep(pause)
        raise AssertionError("unreachable")  # pragma: no cover

    tell = staticmethod(lambda line: print(f"         {line}", flush=True))  # where a retry is announced; a test replaces it

    def _ask(self, system: str, prompt: str, *, schema: dict | None = None, tools: McpConnection | None = None) -> Reply:
        if shutil.which(self.executable) is None:
            raise RunnerError(f"`{self.executable}` is not on PATH. Install Claude Code and log in.")
        self.budget.begin()
        with tempfile.TemporaryDirectory(prefix="fcsim-") as scratch:  # an empty directory: no CLAUDE.md to find
            command = [self.executable, "--print", "--output-format", "json", "--model", self.model,
                       "--system-prompt", system, "--tools", "", "--strict-mcp-config",
                       "--setting-sources", "", "--no-session-persistence"]
            if self.budget.max_cost_usd is not None:
                command += ["--max-budget-usd", f"{max(self.budget.max_cost_usd - self.budget.cost_usd, 0.01):.2f}"]
            if self.effort:
                command += ["--effort", self.effort]
            if schema is not None:
                command += ["--json-schema", json.dumps(schema)]
            if tools is not None:
                config = {"mcpServers": {tools.name: {"type": "http", "url": tools.url, "headers": tools.headers}}}
                command += ["--mcp-config", json.dumps(config)]
                command += ["--allowedTools", ",".join(f"mcp__{tools.name}__{name}" for name in tools.allowed_tools)]
            started = time.monotonic()
            try:
                done = subprocess.run(command, input=prompt, capture_output=True, text=True, cwd=scratch,
                                      timeout=self.timeout, check=False, env={**os.environ, **_QUIET})
            except subprocess.TimeoutExpired as exc:
                self.budget.seconds += time.monotonic() - started  # its cost is unknown; its time and the attempt count
                raise RunnerError(f"The model did not answer within {self.timeout} seconds.") from exc
            seconds = time.monotonic() - started
        try:
            result = json.loads(done.stdout)
        except ValueError as exc:
            self.budget.seconds += seconds
            raise RunnerError(f"Claude Code did not return JSON (exit {done.returncode}): "
                              f"{(done.stderr or done.stdout)[:500]}") from exc
        usage = result.get("usage") or {}
        reply = Reply(data=result.get("structured_output"), text=str(result.get("result", "")),
                      cost_usd=float(result.get("total_cost_usd") or 0), seconds=seconds, model=self.model,
                      tokens={key: int(usage.get(key) or 0) for key in
                              ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")})
        self.budget.record(reply)
        if done.returncode or result.get("is_error"):
            raise RunnerError(f"Claude Code reported an error: {reply.text[:500]}")
        if schema is not None and not isinstance(reply.data, dict):
            raise RunnerError(f"The model did not answer in the requested form: {reply.text[:500]}")
        return reply


class FakeRunner:
    """Answers from a list, for tests. Records what it was asked."""

    backend = "fake"

    def __init__(self, answers: list[dict], budget: Budget | None = None):
        self.answers, self.asked, self.budget = list(answers), [], budget or Budget()
        self.model = "fake"

    def ask(self, system: str, prompt: str, *, schema: dict | None = None, **_) -> Reply:
        self.budget.begin()
        self.asked.append({"system": system, "prompt": prompt, "schema": schema})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        reply = Reply(data=answer, text="", cost_usd=0.01, seconds=0.0, model="fake")
        self.budget.record(reply)
        return reply
