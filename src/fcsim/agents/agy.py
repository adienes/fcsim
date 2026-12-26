"""Antigravity (`agy`) CLI runner for headless structured-output model calls."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time

from ..mcp.connection import McpConnection
from .runner import Budget, Reply, RunnerError, UnusableReply, retrying


def model_arguments(model: str, effort: str | None) -> list[str]:
    """The model and the effort, as `agy` takes them: no effort beside a name that says it, "Gemini 3.5 Flash (Low)", or
    beside a Helium, whose name does too."""
    named = model.strip().lower()
    says_effort = "helium" in named or named.endswith(("(none)", "(low)", "(medium)", "(high)", "(xhigh)", "(max)"))
    return [*(["--model", model] if model else []), *(["--effort", effort] if effort and not says_effort else [])]


class AgyRunner:
    """One fresh `agy --print` invocation per call, returning structured JSON output."""

    backend = "agy"

    def __init__(
        self,
        *,
        model: str | None = None,
        effort: str | None = None,
        budget: Budget | None = None,
        timeout: int = 300,
        executable: str = "agy",
    ):
        if effort not in (None, "none", "low", "medium", "high", "xhigh", "max"):
            raise RunnerError(f"Unsupported agy effort: {effort!r}; use none, low, medium, high, xhigh or max.")
        self.model = model or ""
        self.effort = effort
        self.timeout = timeout
        self.executable = executable
        self.budget = budget or Budget(max_cost_usd=None)

    def ask(
        self,
        system: str,
        prompt: str,
        *,
        schema: dict | None = None,
        tools: McpConnection | None = None,
    ) -> Reply:
        if tools is not None:
            raise RunnerError("AgyRunner does not support live MCP tool sessions; use it with `fcsim forge` or tool-less calls.")
        return retrying(lambda: self._ask(system, prompt, schema=schema))

    def _ask(self, system: str, prompt: str, *, schema: dict | None = None) -> Reply:
        if shutil.which(self.executable) is None:
            raise RunnerError(f"`{self.executable}` is not on PATH.")
        self.budget.begin()
        combined = f"{system.strip()}\n\n---\n\n{prompt.strip()}" if system.strip() else prompt.strip()
        with tempfile.TemporaryDirectory(prefix="fcsim-agy-") as scratch:
            command = [
                self.executable,
                "--output-format",
                "json",
                "--disable-slash-commands",
                *model_arguments(self.model, self.effort),
            ]
            if schema is not None:
                schema_file = f"{scratch}/schema.json"
                with open(schema_file, "w", encoding="utf-8") as fh:
                    json.dump(schema, fh)
                command += ["--json-schema", schema_file]
            command.append(f"--print={combined}")
            started = time.monotonic()
            try:
                done = subprocess.run(
                    command,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    cwd=scratch,
                    timeout=self.timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                self.budget.unanswered(time.monotonic() - started, lost=True)
                raise RunnerError(f"agy did not answer within {self.timeout} seconds.") from exc
            seconds = time.monotonic() - started

        stdout = done.stdout.strip()
        try:
            # Parse the last JSON line in case anything was printed before the JSON envelope
            json_line = next((ln for ln in reversed(stdout.splitlines()) if ln.strip().startswith("{")), stdout)
            result = json.loads(json_line)
        except ValueError as exc:
            self.budget.unanswered(seconds)
            raise RunnerError(f"agy did not return JSON (exit {done.returncode}): {(done.stderr or stdout)[:500]}") from exc

        usage = result.get("usage") or {}
        reply = Reply(
            data=result.get("structured_output"),
            text=str(result.get("response") or ""),
            cost_usd=None,  # agy does not report USD cost
            seconds=float(result.get("duration_seconds") or seconds),
            model=self.model or "agy-default",
            tokens={k: int(usage.get(k) or 0) for k in ("input_tokens", "output_tokens", "thinking_tokens", "cache_read_tokens") if k in usage},
        )
        self.budget.record(reply)
        status = str(result.get("status") or "")
        if done.returncode or (status and status.upper() != "SUCCESS"):
            raise RunnerError(f"agy failed ({status or done.returncode}): {(result.get('error') or done.stderr or stdout)[:500]}")
        if schema is not None and reply.data is None and reply.text.strip():
            try:
                reply.data = json.loads(reply.text)
            except ValueError:
                pass
        if schema is not None and not isinstance(reply.data, dict):
            raise UnusableReply(f"agy did not return structured JSON output: {reply.text[:300]}", reply)
        return reply
