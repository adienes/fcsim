"""Antigravity (`agy`) CLI runner for headless structured-output model calls."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time

from ..mcp.connection import McpConnection
from .runner import _PAUSES, Budget, Reply, RunnerError, transient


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
        for pause in (*_PAUSES, None):
            try:
                return self._ask(system, prompt, schema=schema)
            except RunnerError as error:
                if pause is None or not transient(str(error)):
                    raise
                time.sleep(pause)
        raise AssertionError("unreachable")  # pragma: no cover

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
            ]
            if self.model:
                command += ["--model", self.model]
            model_low = self.model.strip().lower()
            encodes_effort = "helium" in model_low or any(
                model_low.endswith(s) for s in ("(low)", "(medium)", "(high)", "(xhigh)", "(max)", "(none)")
            )
            if self.effort and not encodes_effort:
                command += ["--effort", self.effort]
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
                self.budget.seconds += time.monotonic() - started
                raise RunnerError(f"agy did not answer within {self.timeout} seconds.") from exc
            seconds = time.monotonic() - started

        stdout = done.stdout.strip()
        try:
            # Parse the last JSON line in case anything was printed before the JSON envelope
            json_line = next((ln for ln in reversed(stdout.splitlines()) if ln.strip().startswith("{")), stdout)
            result = json.loads(json_line)
        except ValueError as exc:
            self.budget.seconds += seconds
            raise RunnerError(f"agy did not return JSON (exit {done.returncode}): {(done.stderr or stdout)[:500]}") from exc

        status = str(result.get("status") or "")
        if done.returncode or (status and status.upper() != "SUCCESS"):
            self.budget.seconds += seconds
            raise RunnerError(f"agy failed ({status or done.returncode}): {(result.get('error') or done.stderr or stdout)[:500]}")

        data = result.get("structured_output")
        text = str(result.get("response") or "")
        if schema is not None and data is None and text.strip():
            try:
                data = json.loads(text)
            except ValueError:
                data = None
        if schema is not None and not isinstance(data, dict):
            self.budget.seconds += seconds
            raise RunnerError(f"agy did not return structured JSON output: {text[:300]}")

        usage = result.get("usage") or {}
        reply = Reply(
            data=data,
            text=text,
            cost_usd=None,  # agy does not report USD cost
            seconds=float(result.get("duration_seconds") or seconds),
            model=self.model or "agy-default",
            tokens={k: int(usage.get(k) or 0) for k in ("input_tokens", "output_tokens", "thinking_tokens", "cache_read_tokens") if k in usage},
        )
        self.budget.record(reply)
        return reply
