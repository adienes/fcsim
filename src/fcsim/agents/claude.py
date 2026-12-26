"""The Claude Code CLI (`claude --print`), one fresh session a call, with structured output and the table's tools."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time

from ..mcp.connection import McpConnection
from .runner import DEFAULT_MODEL, QUIET, Budget, Reply, RunnerError, UnusableReply, checked_effort, retrying


class ClaudeCodeRunner:
    backend = "claude"

    def __init__(self, *, model: str = DEFAULT_MODEL, effort: str | None = None, budget: Budget | None = None,
                 timeout: int = 600, executable: str = "claude"):
        self.model, self.effort, self.timeout, self.executable = model, checked_effort(self.backend, effort), timeout, executable
        self.budget = budget or Budget()

    def ask(self, system: str, prompt: str, *, schema: dict | None = None,
            tools: McpConnection | None = None) -> Reply:
        """One fresh session, requesting structured output when a schema is supplied. A question without tools that fails on
        the API's side, or hangs, is asked again, up to three more times with a pause between; everything else is raised at
        once. A session with tools is not: it may have acted at the table before it failed, and asked again with the same
        prompt it would act from a board that has moved. Its caller knows what it did, and decides."""
        return retrying(lambda: self._ask(system, prompt, schema=schema, tools=tools), unless=lambda: tools is not None, tell=self.tell)

    tell = staticmethod(lambda line: print(f"         {line}", flush=True))  # where a retry is announced; a test replaces it

    def _ask(self, system: str, prompt: str, *, schema: dict | None = None, tools: McpConnection | None = None) -> Reply:
        if shutil.which(self.executable) is None:
            raise RunnerError(f"`{self.executable}` is not on PATH. Install Claude Code and log in.")
        self.budget.begin()
        with tempfile.TemporaryDirectory(prefix="fcsim-") as scratch:  # an empty directory: no CLAUDE.md to find
            command = [self.executable, "--print", "--output-format", "json", "--model", self.model,
                       "--system-prompt", system, "--tools", "", "--strict-mcp-config",
                       "--setting-sources", "", "--no-session-persistence"]
            if (left := self.budget.left_usd()) is not None:
                command += ["--max-budget-usd", f"{max(left, 0.01):.2f}"]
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
                                      timeout=self.timeout, check=False, env={**os.environ, **QUIET})
            except subprocess.TimeoutExpired as exc:
                self.budget.unanswered(time.monotonic() - started, lost=True)
                raise RunnerError(f"The model did not answer within {self.timeout} seconds.") from exc
            seconds = time.monotonic() - started
        try:
            result = json.loads(done.stdout)
        except ValueError as exc:
            self.budget.unanswered(seconds)
            raise RunnerError(f"Claude Code did not return JSON (exit {done.returncode}): "
                              f"{(done.stderr or done.stdout)[:500]}") from exc
        usage, cost = result.get("usage") or {}, result.get("total_cost_usd")
        reply = Reply(data=result.get("structured_output"), text=str(result.get("result", "")),
                      cost_usd=None if cost is None else float(cost), seconds=seconds, model=self.model,
                      tokens={key: int(usage.get(key) or 0) for key in
                              ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")})
        self.budget.record(reply)
        if done.returncode or result.get("is_error"):
            raise RunnerError(f"Claude Code reported an error: {reply.text[:500]}")
        if schema is not None and not isinstance(reply.data, dict):
            raise UnusableReply(f"The model did not answer in the requested form: {reply.text[:500]}", reply)
        return reply
