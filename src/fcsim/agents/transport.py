"""What the runners that call a model's HTTP API share: a connection kept open, when to ask again, and what each call took.

Uses only the Python standard library."""

from __future__ import annotations

import http.client
import json
import random
import ssl
import threading
import time
import urllib.parse
import warnings
from typing import Any

from ..mcp.connection import McpConnection
from .runner import PAUSES, Budget, Halt, Reply, RunnerError, UnusableReply

# The pauses the CLI runners take before trying a failed call again: an overloaded API or a rate limit seldom clears in
# seconds, and four tries in fifteen seconds once handed a decision to Forge's AI. A `retry-after` header overrides them.
RETRY_DELAYS: tuple[float, ...] = tuple(float(p) for p in PAUSES)
_MAX_RETRY_AFTER = 900.0  # seconds: past this a header is more likely a mistake than a plan


def match_prefix(model: str, table: dict[str, Any]) -> Any | None:
    low = model.lower().strip()
    if "/" in low:
        low = low.rsplit("/", 1)[-1]
    best_key = ""
    best_val = None
    for prefix, val in table.items():
        if low.startswith(prefix) and len(prefix) > len(best_key):
            best_key = prefix
            best_val = val
    return best_val


class _KeepAliveClient:
    """Thread-safe persistent HTTP/1.1 keep-alive connection using stdlib `http.client`."""

    def __init__(self, base_url: str, *, timeout: float = 120.0):
        parsed = urllib.parse.urlsplit(base_url.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise RunnerError(f"Invalid API base URL: {base_url!r}")
        self.scheme = parsed.scheme
        self.host = parsed.hostname
        self.port = parsed.port or (443 if self.scheme == "https" else 80)
        self.base_path = parsed.path.rstrip("/")
        self.timeout = float(timeout)
        self._ssl_ctx = ssl.create_default_context() if self.scheme == "https" else None
        self._lock = threading.Lock()
        self._conn: http.client.HTTPConnection | None = None
        self.connections_opened = 0

    def _connect_locked(self) -> http.client.HTTPConnection:
        if self._conn is None:
            if self.scheme == "https":
                self._conn = http.client.HTTPSConnection(
                    self.host, self.port, timeout=self.timeout, context=self._ssl_ctx
                )
            else:
                self._conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
            self.connections_opened += 1
        return self._conn

    def _close_locked(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except OSError:
                pass
            self._conn = None

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def post_json(
        self,
        path: str,
        payload: dict,
        headers: dict[str, str],
    ) -> tuple[int, dict[str, str], bytes]:
        """POST and read the whole reply. Raises `_Unanswered` when the request went out and no complete reply came back
        (the server may have run it), and the transport's own error when it never went out."""
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Connection": "keep-alive",
            **headers,
        }
        clean = path.lstrip("/")
        if self.base_path and clean:
            full_path = f"{self.base_path}/{clean}"
        elif self.base_path:
            full_path = self.base_path
        else:
            full_path = f"/{clean}"
        with self._lock:
            for attempt in range(2):
                was_reused = self._conn is not None
                conn = self._connect_locked()
                try:
                    conn.request("POST", full_path, body=body, headers=req_headers)
                except (OSError, http.client.HTTPException):
                    self._close_locked()
                    if attempt == 0 and was_reused:
                        continue  # a kept-alive socket the server had closed: nothing was sent
                    raise
                try:
                    resp = conn.getresponse()
                except http.client.RemoteDisconnected as exc:
                    self._close_locked()
                    if attempt == 0 and was_reused:
                        # Closed without a status line on a socket that sat idle: the server dropped the idle connection,
                        # and the request was not run.
                        continue
                    raise _Unanswered(f"connection closed before a reply: {exc}") from exc
                except (OSError, http.client.HTTPException) as exc:
                    self._close_locked()
                    raise _Unanswered(f"no reply ({type(exc).__name__}: {exc})") from exc
                try:
                    raw = resp.read()
                except (OSError, http.client.HTTPException) as exc:
                    self._close_locked()
                    raise _Unanswered(f"reply cut off ({type(exc).__name__}: {exc})") from exc
                resp_headers = {k.lower(): v for k, v in resp.getheaders()}
                if resp_headers.get("connection", "").lower() == "close":
                    self._close_locked()
                return resp.status, resp_headers, raw
        raise AssertionError("unreachable")  # pragma: no cover


class _Unanswered(OSError):
    """The request went out and no complete reply came back: a reset, a timeout. The server may have run it and billed it."""


def _parse_retry_after(headers: dict[str, str]) -> float | None:
    raw = headers.get("retry-after")
    if not raw:
        return None
    try:
        val = float(raw.strip())
    except ValueError:
        return None
    return max(0.0, min(val, _MAX_RETRY_AFTER))


def _decode(raw: bytes) -> dict | None:
    try:
        body = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _error_fields(body: dict | None) -> tuple[str, str, str]:
    """(type, error code, message) of an error body: Anthropic's `error.type` and `error.details.error_code`, Gemini's
    `error.status`, OpenAI's `error.code`."""
    err = (body or {}).get("error")
    if not isinstance(err, dict):
        return "", "", str(err or "")
    details = err.get("details")
    code = details.get("error_code") if isinstance(details, dict) else err.get("code")
    return str(err.get("type") or err.get("status") or ""), str(code or ""), str(err.get("message") or "")


def _will_not_clear(status: int, code: str) -> bool:
    """Whether asking again cannot help. A 4xx other than a timeout, a conflict or a rate limit is the request, the key or
    the account (400 invalid request, which is also a spend limit you set; 401; 402 billing; 403; 404 no such model; 413);
    a 429 whose code is a spend limit keeps failing until access resumes (docs: Claude API errors)."""
    if status == 429:
        return code.endswith("spend_limit_reached")
    return 400 <= status < 500 and status not in (408, 409)


def _worth_retrying(status: int, headers: dict[str, str], code: str) -> bool:
    """The SDKs' rule: follow `x-should-retry` when the server sends it, else retry 408, 409, 429 and every 5xx."""
    should = headers.get("x-should-retry", "").lower()
    if should in ("true", "false"):
        return should == "true"
    return not _will_not_clear(status, code) and (status in (408, 409, 429) or status >= 500)


class ApiRunner:
    """Shared lifecycle, retry/backoff and budget accounting for stateless HTTP API runners."""

    backend: str = ""
    _expect_priced: bool = False

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        effort: str | None = None,
        budget: Budget | None = None,
        timeout: int = 120,
        max_tokens: int = 1024,
        retry_delays: tuple[float, ...] = RETRY_DELAYS,
        sleep=time.sleep,
    ):
        self.model = model
        self.effort = effort
        self.timeout = timeout
        self.max_tokens = max(64, int(max_tokens))
        self.budget = budget or Budget()
        self._retry_delays = tuple(retry_delays)
        self._sleep = sleep
        self._client = _KeepAliveClient(base_url, timeout=timeout)
        self._warned_unpriced = False
        if self._expect_priced and self.budget.max_cost_usd is not None and not self._priced(model):
            raise RunnerError(f"{self.backend} has no price for model {model!r}, so --max-cost "
                              f"(${self.budget.max_cost_usd:.2f}) cannot be kept. Add its prices to that backend's "
                              f"table in fcsim/agents, or run without --max-cost and bound the run with --max-calls.")

    def _priced(self, model: str) -> bool:
        return True

    @property
    def connections_opened(self) -> int:
        return self._client.connections_opened

    def close(self) -> None:
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def _record_usage(self, reply: Reply) -> None:
        if self._expect_priced and reply.cost_usd is None and self.budget.max_cost_usd is not None and not self._warned_unpriced:
            self._warned_unpriced = True
            warnings.warn(
                f"{self.backend} model {reply.model!r} is not in the price table; --max-cost cannot bound unpriced calls.",
                RuntimeWarning,
                stacklevel=3,
            )
        self.budget.record(reply)

    def _post_with_retries(
        self,
        path: str,
        payload: dict,
        headers: dict[str, str],
    ) -> tuple[int, dict[str, str], bytes]:
        """POST, trying again with the pauses in `retry_delays` (or as long as `retry-after` says) while the failure is the
        API's passing trouble or the network's. A request whose reply was lost is counted in the budget's `lost_replies`
        before it is sent again: it may have been run and billed."""
        problem = ""
        for attempt in range(len(self._retry_delays) + 1):
            retry_after = None
            try:
                status, resp_headers, raw = self._client.post_json(path, payload, headers)
            except _Unanswered as exc:
                self.budget.unanswered(lost=True)
                problem = f"the request went out and its reply was lost: {exc}"
            except (OSError, http.client.HTTPException) as exc:
                problem = f"could not reach the API ({type(exc).__name__}: {exc})"
            else:
                if status == 200:
                    return status, resp_headers, raw
                kind, code, message = _error_fields(_decode(raw))
                if not _worth_retrying(status, resp_headers, code):
                    return status, resp_headers, raw
                retry_after = _parse_retry_after(resp_headers)
                problem = f"HTTP {status} {kind}: {message[:300]}"
            if attempt == len(self._retry_delays):
                break
            delay = retry_after if retry_after is not None else self._retry_delays[attempt] * (0.8 + 0.4 * random.random())
            if delay > 0:
                self._sleep(delay)
        raise RunnerError(f"{self.backend} failed {len(self._retry_delays) + 1} times, the last: {problem}")

    def _body_or_raise(self, status: int, headers: dict[str, str], raw: bytes) -> dict:
        """The decoded reply, or the error it reports: `Halt` when asking again cannot help, else `RunnerError`."""
        body = _decode(raw)
        kind, code, message = _error_fields(body)
        if status == 200 and body is not None and not kind and "error" not in body:
            return body
        request_id = headers.get("request-id") or str((body or {}).get("request_id") or "")
        label = ", ".join(x for x in (f"HTTP {status}", kind, code, request_id and f"request {request_id}") if x)
        what = f"{self.backend} error ({label}): {(message or raw[:400].decode('utf-8', errors='replace'))[:400]}"
        if status != 200 and _will_not_clear(status, code):
            raise Halt(f"{what}. Asking again cannot clear this, so the run stops rather than hand the seat to Forge's AI.")
        raise RunnerError(what)

    def ask(
        self,
        system: str,
        prompt: str,
        *,
        schema: dict | None = None,
        tools: McpConnection | None = None,
    ) -> Reply:
        if tools is not None:
            raise RunnerError(f"{self.backend} runner does not support live MCP tool sessions; use it with `fcsim forge` or tool-less calls.")
        self.budget.begin()
        started = time.monotonic()
        try:
            reply, validation_err = self._ask_http(system, prompt, schema=schema)
        except Exception:
            self.budget.unanswered(time.monotonic() - started)
            raise
        reply.seconds = time.monotonic() - started
        self._record_usage(reply)
        if validation_err is not None:
            raise UnusableReply(validation_err, reply)
        return reply

    def _ask_http(self, system: str, prompt: str, *, schema: dict | None = None) -> tuple[Reply, str | None]:
        raise NotImplementedError
