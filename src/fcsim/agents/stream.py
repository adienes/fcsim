"""Persistent NDJSON (`stream-json`) pilot sessions for `claude` and `agy`.

Keeps one warm CLI process per seat across up to `max_turns` decisions so startup/auth is
amortized, system prompt + deck primer + recent turns stay in prompt cache, and pilots
retain multi-turn strategic memory, while automatically recycling sessions to prevent
unbounded late-game context growth.
"""

from __future__ import annotations

import json
import os
import re
import selectors
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any

from ..mcp.connection import McpConnection
from .runner import _PAUSES, _QUIET, DEFAULT_MODEL, Budget, Halt, Reply, RunnerError, not_reached, transient

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S | re.I)

# Decisions per session before a fresh one. A session's prompt grows by about 3K tokens a decision on a system prompt of
# about 6K, and Claude Haiku 5.5 bills a whole request at 5x (input, cache reads and writes, output) once its prompt passes
# 100,000 tokens, cache reads included (docs: pricing, "Long context pricing"). At 60 the second half of each session was
# over the line, about five times the cost per decision of 20, which ends near 70K with room for repair turns. Other
# current models are priced flat across their context window; for them a fresh session costs only a cache write.
SESSION_TURNS = 20


def extract_json_object(text: str) -> dict | None:
    """Extract a JSON object from raw text, stripping markdown code fences if present."""
    raw = (text or "").strip()
    if not raw:
        return None
    for candidate in (raw,):
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    m = _FENCE_RE.search(raw)
    if m:
        try:
            obj = json.loads(m.group(1).strip())
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(raw[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    return None


def _matches_type(value: Any, expected: str | list[str]) -> bool:
    types = [expected] if isinstance(expected, str) else list(expected)
    for t in types:
        if t == "null" and value is None:
            return True
        if t == "boolean" and isinstance(value, bool):
            return True
        if t == "integer" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if t == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
            return True
        if t == "string" and isinstance(value, str):
            return True
        if t == "array" and isinstance(value, list):
            return True
        if t == "object" and isinstance(value, dict):
            return True
    return False


def _bounds_error(key: str, val: Any, spec: dict) -> str | None:
    """JSON Schema's numeric and array bounds: minimum/maximum, minItems/maxItems, uniqueItems."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if "minimum" in spec and val < spec["minimum"]:
            return f"key {key!r} must be at least {spec['minimum']}, got {val}"
        if "maximum" in spec and val > spec["maximum"]:
            return f"key {key!r} must be at most {spec['maximum']}, got {val}"
    if isinstance(val, list):
        if "minItems" in spec and len(val) < spec["minItems"]:
            return f"key {key!r} needs at least {spec['minItems']} items, got {len(val)}"
        if "maxItems" in spec and len(val) > spec["maxItems"]:
            return f"key {key!r} takes at most {spec['maxItems']} items, got {len(val)}"
        if spec.get("uniqueItems") and len({json.dumps(v, sort_keys=True) for v in val}) < len(val):
            return f"key {key!r} has repeated items"
    return None


def validate_against_schema(data: Any, schema: dict | None) -> str | None:
    """Lightweight JSON-schema validator for Forge decision frames. Returns error message or None."""
    if schema is None:
        return None
    if not isinstance(data, dict):
        return "response must be a JSON object"
    for req in schema.get("required") or ():
        if req not in data:
            return f"missing required key {req!r}"
    props = schema.get("properties") or {}
    if schema.get("additionalProperties") is False:
        extra = set(data) - set(props)
        if extra:
            return f"unexpected keys: {sorted(extra)}"
    for key, val in data.items():
        spec = props.get(key)
        if not isinstance(spec, dict):
            continue
        if "type" in spec and not _matches_type(val, spec["type"]):
            return f"key {key!r} has wrong type (got {type(val).__name__}, expected {spec['type']})"
        if "enum" in spec and val not in spec["enum"]:
            return f"key {key!r} must be one of {spec['enum']}, got {val!r}"
        if err := _bounds_error(key, val, spec):
            return err
        if isinstance(val, list) and isinstance(spec.get("items"), dict):
            item_spec = spec["items"]
            for i, item in enumerate(val):
                if "type" in item_spec and not _matches_type(item, item_spec["type"]):
                    return f"key {key!r}[{i}] has wrong type"
                if err := _bounds_error(f"{key}[{i}]", item, item_spec):
                    return err
                if item_spec.get("type") == "object" and isinstance(item, dict):
                    err = validate_against_schema(item, item_spec)
                    if err:
                        return f"key {key!r}[{i}]: {err}"
    return None


def compact_schema_instruction(schema: dict) -> str:
    """Turn a decision JSON schema into a short, unambiguous single-line output contract."""
    compact = json.dumps(schema, separators=(",", ":"))
    return (
        "\n\nOUTPUT CONTRACT: Reply ONLY with one raw JSON object (no markdown fences, no commentary) "
        f"strictly matching this JSON Schema: {compact}"
    )


class PersistentStreamRunner:
    """Persistent `stream-json` subprocess runner for `claude` and `agy`.

    Amortizes CLI startup and keeps recent turns in prompt cache, recycling the underlying
    process every `max_turns` decisions (or on error/timeout) to cap context size.
    """

    def __init__(
        self,
        backend: str,
        *,
        model: str | None = None,
        effort: str | None = None,
        budget: Budget | None = None,
        timeout: int = 120,
        max_turns: int = SESSION_TURNS,
        executable: str | None = None,
    ):
        if backend not in ("claude", "agy"):
            raise RunnerError(f"Persistent stream-json is only supported for 'claude' and 'agy', not {backend!r}.")
        self.backend = backend
        self.model = (model or DEFAULT_MODEL) if backend == "claude" else (model or "")
        self.effort = effort
        self.timeout = timeout
        self.max_turns = max(1, int(max_turns))
        self.executable = executable or backend
        self.budget = budget or Budget(max_cost_usd=None if backend == "agy" else 10.0)

        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._scratch: tempfile.TemporaryDirectory[str] | None = None
        self._buf = bytearray()
        self._system = ""
        self._turns_in_session = 0
        self._last_total_cost = 0.0
        self._last_tokens: dict[str, int] = {}
        self.sessions_started = 0

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def __enter__(self) -> PersistentStreamRunner:
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def _close_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._buf.clear()
        self._turns_in_session = 0
        self._last_total_cost = 0.0
        self._last_tokens = {}
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
        if self._scratch is not None:
            try:
                self._scratch.cleanup()
            except OSError:
                pass
            self._scratch = None

    def starts_session(self, system: str) -> bool:
        """Whether the next ask starts a new conversation, with nothing said before in its context."""
        with self._lock:
            return (self._proc is None or self._proc.poll() is not None or self._turns_in_session >= self.max_turns
                    or system != self._system)

    def _ensure_session_locked(self, system: str) -> None:
        needs_restart = (
            self._proc is None
            or self._proc.poll() is not None
            or self._turns_in_session >= self.max_turns
            or system != self._system
        )
        if not needs_restart:
            return
        self._close_locked()
        if shutil.which(self.executable) is None:
            raise RunnerError(f"`{self.executable}` is not on PATH.")

        self._scratch = tempfile.TemporaryDirectory(prefix=f"fcsim-stream-{self.backend}-")
        self._system = system
        env = dict(os.environ)
        if self.backend == "claude":
            env.update(_QUIET)
            cmd = [
                self.executable,
                "-p",
                "--verbose",
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
                "--model",
                self.model,
                "--tools",
                "",
                "--strict-mcp-config",
                "--setting-sources",
                "",
                "--no-session-persistence",
                "--disable-slash-commands",
            ]
            if self.effort:
                cmd += ["--effort", self.effort]
            if system.strip():
                cmd += ["--system-prompt", system.strip()]
        else:
            cmd = [
                self.executable,
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
                "--disable-slash-commands",
            ]
            if self.model:
                cmd += ["--model", self.model]
            model_low = (self.model or "").strip().lower()
            encodes_effort = "helium" in model_low or any(
                model_low.endswith(s) for s in ("(low)", "(medium)", "(high)", "(xhigh)", "(max)", "(none)")
            )
            if self.effort and not encodes_effort:
                cmd += ["--effort", self.effort]

        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self._scratch.name,
            env=env,
        )
        self.sessions_started += 1

        if self.backend == "agy":
            # Consume the startup init frame so turn 1 timing measures only the turn.
            init_line = self._readline_locked(deadline=time.monotonic() + min(60, self.timeout))
            if init_line is None:
                err = self._read_stderr_snippet_locked()
                self._close_locked()
                raise RunnerError(f"agy stream session closed during startup: {err}")

    def _read_stderr_snippet_locked(self) -> str:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return ""
        try:
            fd = proc.stderr.fileno()
            sel = selectors.DefaultSelector()
            sel.register(fd, selectors.EVENT_READ)
            chunks = []
            while sel.select(timeout=0.05):
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                chunks.append(chunk)
                if sum(len(c) for c in chunks) > 2048:
                    break
            sel.close()
            return b"".join(chunks).decode("utf-8", errors="replace").strip()[:400]
        except OSError:
            return ""

    def _readline_locked(self, *, deadline: float) -> str | None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return None
        fd = proc.stdout.fileno()
        while True:
            nl = self._buf.find(b"\n")
            if nl != -1:
                line = bytes(self._buf[:nl]).decode("utf-8", errors="replace")
                del self._buf[: nl + 1]
                return line
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{self.backend} stream turn timed out after {self.timeout}s")
            sel = selectors.DefaultSelector()
            try:
                sel.register(fd, selectors.EVENT_READ)
                ready = sel.select(timeout=min(remaining, 1.0))
            finally:
                sel.close()
            if not ready:
                if proc.poll() is not None:
                    if self._buf:
                        line = bytes(self._buf).decode("utf-8", errors="replace")
                        self._buf.clear()
                        return line
                    return None
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                if self._buf:
                    line = bytes(self._buf).decode("utf-8", errors="replace")
                    self._buf.clear()
                    return line
                return None
            self._buf.extend(chunk)

    def _send_turn_locked(self, content: str) -> tuple[str, float | None, dict[str, int], float]:
        assert self._proc is not None and self._proc.stdin is not None
        if self.backend == "claude":
            envelope = {"type": "user", "message": {"role": "user", "content": content}}
        else:
            envelope = {"event": "user", "message": {"role": "user", "content": content}}

        started = time.monotonic()
        deadline = started + self.timeout
        try:
            self._proc.stdin.write((json.dumps(envelope, ensure_ascii=False) + "\n").encode("utf-8"))
            self._proc.stdin.flush()
        except OSError as exc:
            err = self._read_stderr_snippet_locked()
            self._close_locked()
            raise RunnerError(f"{self.backend} stream write failed: {exc} {err}") from exc

        result_event: dict | None = None
        while True:
            try:
                line = self._readline_locked(deadline=deadline)
            except TimeoutError as exc:
                self._close_locked()
                raise RunnerError(f"{self.backend} did not answer within {self.timeout} seconds.") from exc
            if line is None:
                err = self._read_stderr_snippet_locked()
                self._close_locked()
                raise RunnerError(f"{self.backend} stream session exited unexpectedly: {err}")
            stripped = line.strip()
            if not stripped or not stripped.startswith("{"):
                continue
            try:
                ev = json.loads(stripped)
            except ValueError:
                continue
            if self.backend == "claude" and ev.get("type") == "result":
                result_event = ev
                break
            if self.backend == "agy" and ev.get("event") == "result":
                result_event = ev
                break

        dt = time.monotonic() - started
        self._turns_in_session += 1

        if self.backend == "claude":
            assert result_event is not None
            if result_event.get("is_error") or result_event.get("subtype") not in (None, "success"):
                msg = str(result_event.get("result") or result_event.get("error") or result_event)
                self._close_locked()
                raise RunnerError(f"claude stream error: {msg[:400]}")
            text = str(result_event.get("result") or "")
            total_cost = result_event.get("total_cost_usd")
            cost_delta: float | None = None
            if total_cost is not None:
                cur_cost = float(total_cost)
                cost_delta = max(0.0, cur_cost - self._last_total_cost)
                self._last_total_cost = cur_cost
            usage = result_event.get("usage") or {}
            tokens = {
                k: int(usage.get(k) or 0)
                for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
                if k in usage
            }
            return text, cost_delta, tokens, dt

        # agy result envelope
        assert result_event is not None
        res = result_event.get("result") or {}
        status = str(res.get("status") or "")
        if status and status.upper() != "SUCCESS":
            msg = str(res.get("error") or res)
            self._close_locked()
            raise RunnerError(f"agy stream error ({status}): {msg[:400]}")
        text = str(res.get("response") or "")
        usage = res.get("usage") or {}
        tokens: dict[str, int] = {}
        for k in ("input_tokens", "output_tokens", "thinking_tokens", "cache_read_tokens"):
            if k in usage:
                cur = int(usage.get(k) or 0)
                tokens[k] = max(0, cur - self._last_tokens.get(k, 0))
                self._last_tokens[k] = cur
        return text, None, tokens, dt

    def ask(
        self,
        system: str,
        prompt: str,
        *,
        schema: dict | None = None,
        tools: McpConnection | None = None,
    ) -> Reply:
        if tools is not None:
            raise RunnerError("PersistentStreamRunner does not support live MCP tool sessions; use it with `fcsim forge`.")
        for pause in (*_PAUSES, None):
            try:
                return self._ask_once(system, prompt, schema=schema)
            except RunnerError as error:
                away = not_reached(str(error))
                if pause is None and away:
                    raise Halt(str(error)) from error
                if pause is None or not (away or transient(str(error))):
                    raise
                time.sleep(pause if away else min(pause, 30))
        raise AssertionError("unreachable")  # pragma: no cover

    def _ask_once(self, system: str, prompt: str, *, schema: dict | None = None) -> Reply:
        with self._lock:
            self.budget.begin()
            self._ensure_session_locked(system)

            body = prompt.strip()
            if schema is not None:
                body += compact_schema_instruction(schema)
            # For agy, prepend system prompt on turn 1 of each session (claude takes --system-prompt).
            if self.backend == "agy" and self._turns_in_session == 0 and system.strip():
                body = f"{system.strip()}\n\n---\n\n{body}"

            text, cost_delta, tokens, dt = self._send_turn_locked(body)
            data = extract_json_object(text) if schema is not None else None
            err = validate_against_schema(data, schema)

            if schema is not None and err is not None:
                # One fast in-session repair turn before failing
                repair = (
                    f"Your previous reply did not satisfy the JSON schema ({err}). "
                    "Reply ONLY with one valid raw JSON object matching the schema."
                )
                r_text, r_cost, r_tokens, r_dt = self._send_turn_locked(repair)
                dt += r_dt
                if cost_delta is not None or r_cost is not None:
                    cost_delta = (cost_delta or 0.0) + (r_cost or 0.0)
                for k, v in r_tokens.items():
                    tokens[k] = tokens.get(k, 0) + v
                text = r_text
                data = extract_json_object(text)
                err = validate_against_schema(data, schema)
                if err is not None:
                    self._close_locked()
                    self.budget.seconds += dt
                    raise RunnerError(f"{self.backend} stream returned invalid JSON ({err}): {text[:240]}")

            reply = Reply(
                data=data,
                text=text,
                cost_usd=cost_delta,
                seconds=dt,
                model=self.model or f"{self.backend}-default",
                tokens=tokens,
            )
            self.budget.record(reply)
            return reply
