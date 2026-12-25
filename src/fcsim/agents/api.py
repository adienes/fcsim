"""Direct stateless HTTP/HTTPS API runners with explicit prompt caching and keep-alive connections.

Supports:
  - `anthropic-api`: Anthropic Messages API (`ANTHROPIC_API_KEY`) with `cache_control: {"type": "ephemeral"}`
    on the system prompt, structured outputs in one format for every decision frame (preserving the prompt cache
    across varying option counts), client-side per-frame schema validation, and exact token + cache + USD accounting.
  - `gemini-api`: Google Gemini `generateContent` API (`GEMINI_API_KEY`) with `responseMimeType` +
    `responseSchema`, implicit (or optional TTL-managed explicit `cachedContents`) prefix caching,
    thinking-budget-safe `maxOutputTokens`, and USD accounting.
  - `openai-compat`: OpenAI-compatible `/v1/chat/completions` (`FCSIM_API_BASE` + optional `FCSIM_API_KEY`),
    working out-of-the-box with local `llama-server` / MLX / vLLM at $0 as well as hosted endpoints.

Uses only the Python standard library (`http.client`, `ssl`, `urllib.parse`, `json`).
"""

from __future__ import annotations

import http.client
import json
import os
import random
import re
import ssl
import threading
import time
import urllib.parse
import warnings
from typing import Any

from ..mcp.connection import McpConnection
from .runner import _PAUSES, Budget, Halt, Reply, RunnerError, UnusableReply
from .stream import compact_schema_instruction, extract_json_object, validate_against_schema

# The cheapest current model: this backend is billed by the token, and the owner's own API batches run Haiku 5.5. Haiku 4.5,
# the old default, rejects the `effort` the pod sends by default.
DEFAULT_ANTHROPIC_MODEL = "claude-haiku-5-5"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash-lite"
DEFAULT_OPENAI_COMPAT_BASE = "http://127.0.0.1:8080/v1"
DEFAULT_OPENAI_COMPAT_MODEL = "local"

# The pauses the CLI runners take before trying a failed call again: an overloaded API or a rate limit seldom clears in
# seconds, and four tries in fifteen seconds once handed a decision to Forge's AI. A `retry-after` header overrides them.
_DEFAULT_RETRY_DELAYS: tuple[float, ...] = tuple(float(p) for p in _PAUSES)
_MAX_RETRY_AFTER = 900.0  # seconds: past this a header is more likely a mistake than a plan

# Protects shared Budget instances accessed concurrently across Forge worker threads.
_BUDGET_LOCK = threading.Lock()

# USD per million tokens as (base input, cache hit, output), from the docs' pricing page, "Model pricing". Cache hits are
# listed rather than derived: they are 0.025x base input on Fable and Mythos 5.1-5.2, 0.05x on Opus and Sonnet 5.5-5.6, and
# 0.1x elsewhere. Cache writes are derived ("Prompt caching": 5-minute writes 1.25x base input, 1-hour writes 2x). Each
# model maps prompt lengths to rates: a request whose prompt (input, cache reads and cache writes together) is over a key
# pays that key's rates ("Long context pricing": Haiku 5.5 over 100,000 tokens). Keys are exact model ids, matched after
# a date suffix is removed: a prefix match once priced Haiku 5.5 as Haiku 5's guess, and would price a new model as an old one.
_ANTHROPIC_PRICES: dict[str, dict[int, tuple[float, float, float]]] = {
    "claude-fable-5-2": {0: (8.0, 0.20, 40.0)},
    "claude-mythos-5-2": {0: (8.0, 0.20, 40.0)},
    "claude-fable-5-1": {0: (10.0, 0.25, 50.0)},
    "claude-mythos-5-1": {0: (10.0, 0.25, 50.0)},
    "claude-fable-5": {0: (10.0, 1.0, 50.0)},
    "claude-mythos-5": {0: (10.0, 1.0, 50.0)},
    "claude-opus-5-6": {0: (4.0, 0.20, 20.0)},
    "claude-opus-5-5": {0: (4.0, 0.20, 20.0)},
    "claude-opus-5": {0: (5.0, 0.50, 25.0)},
    "claude-opus-4-8": {0: (5.0, 0.50, 25.0)},
    "claude-opus-4-7": {0: (5.0, 0.50, 25.0)},
    "claude-opus-4-6": {0: (5.0, 0.50, 25.0)},
    "claude-opus-4-5": {0: (5.0, 0.50, 25.0)},
    "claude-opus-4-1": {0: (15.0, 1.50, 75.0)},
    "claude-opus-4": {0: (15.0, 1.50, 75.0)},
    "claude-sonnet-5-6": {0: (2.0, 0.10, 10.0)},
    "claude-sonnet-5-5": {0: (2.0, 0.10, 10.0)},
    "claude-sonnet-5": {0: (2.0, 0.20, 10.0)},
    "claude-sonnet-4-6": {0: (3.0, 0.30, 15.0)},
    "claude-sonnet-4-5": {0: (3.0, 0.30, 15.0)},
    "claude-sonnet-4": {0: (3.0, 0.30, 15.0)},
    "claude-haiku-5-5": {0: (0.10, 0.01, 0.50), 100_000: (0.50, 0.05, 2.50)},
    "claude-haiku-4-5": {0: (1.0, 0.10, 5.0)},
}
_CACHE_WRITE_5M = 1.25
_CACHE_WRITE_1H = 2.0

# Prices in USD per 1M tokens: (input_per_m, cache_read_per_m, output_per_m).
_GEMINI_PRICES: dict[str, tuple[float, float, float]] = {
    "gemini-2.5-flash-lite": (0.10, 0.01, 0.40),
    "gemini-2.5-flash": (0.30, 0.03, 2.50),
    "gemini-2.5-pro": (1.25, 0.125, 10.0),
    "gemini-2.0-flash-lite": (0.075, 0.01875, 0.30),
    "gemini-2.0-flash": (0.10, 0.025, 0.40),
}

# Known hosted OpenAI-compatible prices in USD per 1M tokens: (input_per_m, cache_read_per_m, output_per_m).
_OPENAI_PRICES: dict[str, tuple[float, float, float]] = {
    "gpt-4.1-nano": (0.10, 0.025, 0.40),
    "gpt-4.1-mini": (0.40, 0.10, 1.60),
    "gpt-4.1": (2.00, 0.50, 8.00),
    "gpt-4o-mini": (0.15, 0.075, 0.60),
    "gpt-4o": (2.50, 1.25, 10.00),
}

_GEMINI_EFFORT_BUDGETS: dict[str, int] = {
    "none": 0,
    "low": 256,
    "medium": 1024,
    "high": 4096,
    "xhigh": 8192,
    "max": 8192,
}

# One output format for every Forge decision frame, sent byte for byte the same: the docs say changing
# `output_config.format` invalidates the prompt cache, and the cached system prompt (deck list, primer) is most of each
# request. So the frame's own bounds stay out of it. Strict mode could not carry most of them anyway: it rejects
# `minimum`, `maximum`, `maxItems` and `uniqueItems` with a 400, and takes `minItems` only as 0 or 1; an `enum` of the legal
# indices would fit, at the price of a new format, and a new cache, whenever the option count changed. The prompt states
# the bounds, `validate_against_schema` checks them, and a miss is asked again.
_DECISION_FORMAT: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["why"],
    "properties": {
        "why": {"type": "string", "description": "One short sentence."},
        "choices": {"type": "array", "items": {"type": "integer"},
                    "description": "The indices of the options chosen, for a decision that lists options."},
        "number": {"type": "integer", "description": "The number chosen, for a decision that asks for a number."},
        "plan": {"type": "string", "description": "The seat's plan, when it is new or has changed: a sentence or two."},
    },
}

# What strict mode cannot carry (docs: Structured outputs schema rules). Constraints are dropped and named in the
# description, as the SDK helpers do; the reply is still checked against the full schema here. A `pattern` goes too: some
# regex features are a 400, and a 400 stops the run. Keywords whose meaning would be lost, or that can 400 in ways not
# worth predicting ($ref may recurse, allOf may conflict), send the schema in words instead.
_STRICT_DROPPED = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength", "maxLength",
                   "maxItems", "uniqueItems", "minProperties", "maxProperties", "pattern")
_STRICT_UNSUPPORTED = ("not", "if", "then", "else", "patternProperties", "propertyNames", "dependentRequired",
                       "dependentSchemas", "prefixItems", "contains", "unevaluatedProperties", "$ref", "allOf")
_STRICT_FORMATS = frozenset({"date-time", "time", "date", "duration", "email", "hostname", "uri", "ipv4", "ipv6", "uuid"})
_STRICT_MAX_OPTIONAL = 24
_STRICT_MAX_UNIONS = 16


def _strict_form(schema: dict) -> dict | None:
    """The schema as strict structured outputs accept it, or None where it would change what the schema means (an object
    with keys of its own choosing, a keyword with no strict form) or pass the documented complexity limits."""
    counts = {"optional": 0, "unions": 0}

    def convert(node: Any) -> Any:
        if not isinstance(node, dict):
            return node
        if any(k in node for k in _STRICT_UNSUPPORTED):
            raise ValueError
        if ("anyOf" in node or "oneOf" in node) and ("type" in node or "properties" in node):
            raise ValueError  # a union beside `type` or `properties` is a 400
        if any(isinstance(v, (dict, list)) for v in node.get("enum") or ()):
            raise ValueError  # enum values must be scalars
        out: dict[str, Any] = {}
        notes = []
        for key, value in node.items():
            if key in _STRICT_DROPPED or (key == "minItems" and value not in (0, 1)) or (key == "format" and value not in _STRICT_FORMATS):
                notes.append(f"{key}: {json.dumps(value)}")
            elif key == "properties":
                out[key] = {k: convert(v) for k, v in value.items()}
            elif key == "items":
                out[key] = convert(value)
            elif key in ("anyOf", "oneOf"):
                out["anyOf"] = [convert(v) for v in value]  # oneOf is a 400; for answers this simple anyOf means the same
            else:
                out[key] = value
        if notes:
            out["description"] = "; ".join(filter(None, [out.get("description"), "{" + ", ".join(notes) + "}"]))
        if "anyOf" in out or isinstance(out.get("type"), list):
            counts["unions"] += 1
        if out.get("type") == "object" or "properties" in out:
            if not out.get("properties") or node.get("additionalProperties") not in (None, False):
                raise ValueError  # keys of the model's own choosing: strict mode would allow only {}
            out["additionalProperties"] = False
            counts["optional"] += len(set(out["properties"]) - set(out.get("required") or ()))
        return out

    try:
        converted = convert(schema)
    except ValueError:
        return None
    if counts["optional"] > _STRICT_MAX_OPTIONAL or counts["unions"] > _STRICT_MAX_UNIONS:
        return None
    return converted


_REASONING_OPENAI_RE = re.compile(r"^(o[134](?:\b|-)|gpt-5(?:\b|-))", re.I)
_VERSION_SEGMENT_RE = re.compile(r"/v\d+(?:alpha|beta)?(?:/|$)", re.I)


def _is_forge_decision_schema(schema: dict) -> bool:
    props = schema.get("properties")
    req = set(schema.get("required") or ())
    if not isinstance(props, dict):
        return False
    keys = set(props) - {"plan"}  # optional in every decision answer since 2026-12-20
    return (req == {"choices", "why"} and keys == {"choices", "why"}) or (req == {"number", "why"} and keys == {"number", "why"})


def _match_prefix(model: str, table: dict[str, Any]) -> Any | None:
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


def _anthropic_rates(model: str) -> dict[int, tuple[float, float, float]] | None:
    key = re.sub(r"[-@]\d{8}$", "", model.lower().strip().rsplit("/", 1)[-1])
    return _ANTHROPIC_PRICES.get(key)


def anthropic_cost_usd(
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
    cache_creation_1h_tokens: int = 0,
) -> float | None:
    """List price of one request. `cache_creation_tokens` is every cache write, of which `cache_creation_1h_tokens` went to
    the 1-hour cache. None for a model not in the table."""
    tiers = _anthropic_rates(model)
    if tiers is None:
        return None
    prompt = input_tokens + cache_read_tokens + cache_creation_tokens
    in_rate, hit_rate, out_rate = tiers[max(over for over in tiers if over == 0 or prompt > over)]
    writes_1h = min(cache_creation_1h_tokens, cache_creation_tokens)
    return (
        input_tokens * in_rate
        + (cache_creation_tokens - writes_1h) * in_rate * _CACHE_WRITE_5M
        + writes_1h * in_rate * _CACHE_WRITE_1H
        + cache_read_tokens * hit_rate
        + output_tokens * out_rate
    ) / 1_000_000.0


def gemini_cost_usd(
    model: str,
    *,
    uncached_input_tokens: int,
    cache_read_tokens: int = 0,
    output_tokens: int = 0,
    thinking_tokens: int = 0,
) -> float | None:
    rates = _match_prefix(model, _GEMINI_PRICES)
    if rates is None:
        return None
    in_rate, read_rate, out_rate = rates
    return (
        uncached_input_tokens * in_rate
        + cache_read_tokens * read_rate
        + (output_tokens + thinking_tokens) * out_rate
    ) / 1_000_000.0


def _is_local_host(host: str | None) -> bool:
    if not host:
        return False
    low = host.lower().strip("[]")
    return low in ("localhost", "127.0.0.1", "::1", "0.0.0.0")


def _to_gemini_schema(schema: dict) -> dict:
    """Convert standard JSON Schema into Gemini's OpenAPI-subset `responseSchema`."""
    out: dict[str, Any] = {}
    t = schema.get("type")
    if isinstance(t, list):
        non_null = [x for x in t if x != "null"]
        if non_null:
            out["type"] = non_null[0].upper()
        if "null" in t:
            out["nullable"] = True
    elif isinstance(t, str):
        out["type"] = t.upper()

    for key in ("description", "enum", "minimum", "maximum", "minItems", "maxItems"):
        if key in schema:
            out[key] = schema[key]
    if "required" in schema:
        out["required"] = list(schema["required"])
    if "properties" in schema and isinstance(schema["properties"], dict):
        out["properties"] = {k: _to_gemini_schema(v) for k, v in schema["properties"].items() if isinstance(v, dict)}
    if "items" in schema and isinstance(schema["items"], dict):
        out["items"] = _to_gemini_schema(schema["items"])
    return out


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


class _BaseApiRunner:
    """Shared lifecycle, retry/backoff, and thread-safe budget accounting for stateless HTTP API runners."""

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
        retry_delays: tuple[float, ...] = _DEFAULT_RETRY_DELAYS,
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
                              f"(${self.budget.max_cost_usd:.2f}) cannot be kept. Add its prices to the table in "
                              f"agents/api.py, or run without --max-cost and bound the run with --max-calls.")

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
        with _BUDGET_LOCK:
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
                with _BUDGET_LOCK:
                    self.budget.lost_replies += 1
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
        with _BUDGET_LOCK:
            self.budget.begin()
        started = time.monotonic()
        recorded = False
        try:
            reply, validation_err = self._ask_http(system, prompt, schema=schema)
            reply.seconds = time.monotonic() - started
            # Record billed tokens & cost even if the returned JSON failed schema validation.
            self._record_usage(reply)
            recorded = True
            if validation_err is not None:
                raise UnusableReply(validation_err, reply)
            return reply
        except Exception:
            if not recorded:
                with _BUDGET_LOCK:
                    self.budget.seconds += time.monotonic() - started
            raise

    def _ask_http(self, system: str, prompt: str, *, schema: dict | None = None) -> tuple[Reply, str | None]:
        raise NotImplementedError


ANTHROPIC_EFFORTS = ("low", "medium", "high", "xhigh", "max")


class AnthropicApiRunner(_BaseApiRunner):
    """Direct Anthropic Messages API runner: the system prompt cached, the answer's shape held by structured outputs
    (`output_config.format`) in one format for every Forge frame, effort sent as `output_config.effort`, and every reply's
    tokens priced. Thinking is left at the model's default: adaptive and always on for current models."""

    backend = "anthropic-api"
    _expect_priced = True

    def __init__(
        self,
        *,
        model: str | None = None,
        effort: str | None = None,
        budget: Budget | None = None,
        # Ten minutes, the SDKs' default: a reply that thinks at length takes minutes, and a request cut off is a lost reply.
        timeout: int = 600,
        # Thinking counts toward `max_tokens`; the docs suggest about 16,000 for a non-streaming request, enough to think and
        # still under the HTTP timeouts. A decision's answer is a few dozen tokens.
        max_tokens: int = 16_000,
        api_key: str | None = None,
        base_url: str | None = None,
        retry_delays: tuple[float, ...] = _DEFAULT_RETRY_DELAYS,
        sleep=time.sleep,
    ):
        resolved_key = api_key if api_key is not None else os.environ.get("ANTHROPIC_API_KEY", "")
        if not resolved_key:
            raise RunnerError("ANTHROPIC_API_KEY is not set; required for `--backend anthropic-api`.")
        effort = effort or None
        if effort not in (None, *ANTHROPIC_EFFORTS):
            raise RunnerError(f"Unsupported effort {effort!r} for anthropic-api; use {', '.join(ANTHROPIC_EFFORTS)}.")
        self._api_key = resolved_key
        resolved_base = base_url or os.environ.get("FCSIM_ANTHROPIC_BASE") or "https://api.anthropic.com"
        super().__init__(
            base_url=resolved_base,
            model=model or DEFAULT_ANTHROPIC_MODEL,
            effort=effort,
            budget=budget or Budget(max_cost_usd=10.0),
            timeout=timeout,
            max_tokens=max_tokens,
            retry_delays=retry_delays,
            sleep=sleep,
        )

    def _priced(self, model: str) -> bool:
        return _anthropic_rates(model) is not None

    def _ask_http(self, system: str, prompt: str, *, schema: dict | None = None) -> tuple[Reply, str | None]:
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system.strip():
            payload["system"] = [
                {
                    "type": "text",
                    "text": system,
                    "cache_control": {"type": "ephemeral"},
                }
            ]
        output_config: dict[str, Any] = {}
        if self.effort:
            output_config["effort"] = self.effort
        # Structured outputs, not a forced tool call: `tool_choice` "tool" and "any" are a 400 on Opus 5.5, Sonnet 5.5 and
        # Fable 5.1 and later, and the docs point a request that wants "the response itself in a fixed JSON shape" here.
        decision = schema is not None and _is_forge_decision_schema(schema)
        sent = _DECISION_FORMAT if decision else _strict_form(schema) if schema is not None else None
        if sent is not None:
            output_config["format"] = {"type": "json_schema", "schema": sent}
        elif schema is not None:
            payload["messages"][0]["content"] = prompt.strip() + compact_schema_instruction(schema)
        if output_config:
            payload["output_config"] = output_config

        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
        }
        status, resp_headers, raw = self._post_with_retries("/v1/messages", payload, headers)
        body = self._body_or_raise(status, resp_headers, raw)

        usage = body.get("usage") or {}
        in_tok = int(usage.get("input_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or 0)
        cache_read = int(usage.get("cache_read_input_tokens") or 0)
        cache_create = int(usage.get("cache_creation_input_tokens") or 0)
        tokens = {
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cache_read_input_tokens": cache_read,
            "cache_creation_input_tokens": cache_create,
        }
        model_used = str(body.get("model") or self.model)
        writes = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
        # The reply names the model that ran; a name the table lacks (a new snapshot id) is priced as the one asked for.
        cost = anthropic_cost_usd(
            model_used if self._priced(model_used) else self.model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cache_read_tokens=cache_read,
            cache_creation_tokens=cache_create,
            cache_creation_1h_tokens=int(writes.get("ephemeral_1h_input_tokens") or 0),
        )

        # Thinking blocks come first and are empty by default; the answer is the text.
        text = "\n".join(
            b["text"] for b in body.get("content") or [] if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
        ).strip()
        data = extract_json_object(text) if schema is not None else None
        if decision and data is not None:
            # The format is every frame's answer at once: judge this one on its own keys, whatever else it filled in.
            data = {k: v for k, v in data.items() if k in schema["properties"]}
        reply = Reply(data=data, text=text, cost_usd=cost, model=model_used, tokens=tokens)

        # The docs: parse the JSON only when the turn ended; a cut-off or declined reply need not match the schema.
        stop = body.get("stop_reason")
        problem: str | None = None
        if stop == "refusal":
            category = (body.get("stop_details") or {}).get("category")
            problem = f"declined to answer (stop_reason refusal, category {category})"
        elif stop in ("max_tokens", "model_context_window_exceeded"):
            problem = f"was cut off (stop_reason {stop}, max_tokens {self.max_tokens}) before it finished"
        elif stop not in ("end_turn", "stop_sequence"):
            problem = f"stopped with stop_reason {stop!r} and no answer"
        elif schema is not None and data is None:
            problem = "ended its turn with no JSON answer"
        elif schema is not None and (err := validate_against_schema(data, schema)) is not None:
            problem = f"did not match schema ({err})"
        return reply, problem and f"anthropic-api reply {problem}: {text[:300]}"


class GeminiApiRunner(_BaseApiRunner):
    """Direct Google Gemini `generateContent` runner with JSON schema enforcement and prefix caching."""

    backend = "gemini-api"
    _expect_priced = True

    def __init__(
        self,
        *,
        model: str | None = None,
        effort: str | None = None,
        budget: Budget | None = None,
        timeout: int = 120,
        max_tokens: int = 1024,
        api_key: str | None = None,
        base_url: str | None = None,
        explicit_cache: bool = False,
        cache_ttl_seconds: int = 1800,
        cached_content: str | None = None,
        retry_delays: tuple[float, ...] = _DEFAULT_RETRY_DELAYS,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        resolved_key = api_key if api_key is not None else (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "")
        if not resolved_key:
            raise RunnerError("GEMINI_API_KEY is not set; required for `--backend gemini-api`.")
        self._api_key = resolved_key
        self._explicit_cache = bool(explicit_cache)
        self._cache_ttl_seconds = max(60, int(cache_ttl_seconds))
        self._cached_content = cached_content
        self._cached_system: str | None = None
        self._cached_expires_at: float | None = None
        self._caller_supplied_cache = cached_content is not None
        self._cache_lock = threading.Lock()
        self._clock = clock
        resolved_base = base_url or os.environ.get("FCSIM_GEMINI_BASE") or "https://generativelanguage.googleapis.com"
        super().__init__(
            base_url=resolved_base,
            model=model or DEFAULT_GEMINI_MODEL,
            effort=effort,
            budget=budget or Budget(max_cost_usd=10.0),
            timeout=timeout,
            max_tokens=max_tokens,
            retry_delays=retry_delays,
            sleep=sleep,
        )

    def _priced(self, model: str) -> bool:
        return _match_prefix(model, _GEMINI_PRICES) is not None

    def _thinking_budget(self) -> int | None:
        if self.effort is None or self.effort not in _GEMINI_EFFORT_BUDGETS:
            return None
        budget = _GEMINI_EFFORT_BUDGETS[self.effort]
        low = self.model.lower()
        # Gemini 2.5 Pro does not support thinkingBudget == 0 (minimum is 128).
        if "2.5-pro" in low and budget == 0:
            return 128
        return budget

    def _maybe_ensure_explicit_cache(self, system: str, headers: dict[str, str]) -> str | None:
        now = self._clock()
        with self._cache_lock:
            if self._cached_content:
                expired = self._cached_expires_at is not None and now >= self._cached_expires_at
                system_matches = self._cached_system == system or (self._caller_supplied_cache and self._cached_system is None)
                if not expired and system_matches:
                    if self._caller_supplied_cache and self._cached_system is None:
                        self._cached_system = system
                    return self._cached_content
                if expired:
                    self._cached_content = None
                    self._cached_system = None
                    self._cached_expires_at = None

            if not self._explicit_cache or not system.strip():
                return None
            cache_payload = {
                "model": f"models/{self.model}",
                "systemInstruction": {"parts": [{"text": system}]},
                "ttl": f"{self._cache_ttl_seconds}s",
            }
            try:
                status, _, raw = self._client.post_json("/v1beta/cachedContents", cache_payload, headers)
                if status == 200:
                    body = json.loads(raw.decode("utf-8", errors="replace"))
                    name = body.get("name")
                    if isinstance(name, str) and name:
                        self._cached_content = name
                        self._cached_system = system
                        # Refresh 60s ahead of server TTL expiry (or half-TTL for short test TTLs).
                        margin = min(60.0, self._cache_ttl_seconds / 2.0)
                        self._cached_expires_at = now + max(1.0, self._cache_ttl_seconds - margin)
                        return name
            except (OSError, http.client.HTTPException, ValueError):
                pass
            return None

    def _invalidate_cache(self) -> None:
        with self._cache_lock:
            self._cached_content = None
            self._cached_system = None
            self._cached_expires_at = None
            self._caller_supplied_cache = False

    def _ask_http(self, system: str, prompt: str, *, schema: dict | None = None) -> tuple[Reply, str | None]:
        headers = {"x-goog-api-key": self._api_key}
        think_budget = self._thinking_budget()
        # On Gemini 2.5, maxOutputTokens includes thinking tokens; add thinkingBudget so JSON output is never truncated.
        gen_cfg: dict[str, Any] = {"maxOutputTokens": self.max_tokens + (think_budget or 0)}
        if schema is not None:
            gen_cfg["responseMimeType"] = "application/json"
            gen_cfg["responseSchema"] = _to_gemini_schema(schema)
        if think_budget is not None:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": think_budget}

        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen_cfg,
        }
        cache_name = self._maybe_ensure_explicit_cache(system, headers)
        if cache_name:
            payload["cachedContent"] = cache_name
        elif system.strip():
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        model_path = urllib.parse.quote(self.model, safe="")
        endpoint = f"/v1beta/models/{model_path}:generateContent"
        status, resp_headers, raw = self._post_with_retries(endpoint, payload, headers)

        # If an explicit cache expired server-side, invalidate and retry once with inline systemInstruction.
        if cache_name and status in (400, 404):
            self._invalidate_cache()
            payload.pop("cachedContent", None)
            if system.strip():
                payload["systemInstruction"] = {"parts": [{"text": system}]}
            status, resp_headers, raw = self._post_with_retries(endpoint, payload, headers)

        body = self._body_or_raise(status, resp_headers, raw)

        usage = body.get("usageMetadata") or {}
        prompt_tok = int(usage.get("promptTokenCount") or 0)
        cache_read = int(usage.get("cachedContentTokenCount") or 0)
        uncached_in = max(0, prompt_tok - cache_read)
        out_tok = int(usage.get("candidatesTokenCount") or 0)
        think_tok = int(usage.get("thoughtsTokenCount") or 0)
        tokens: dict[str, int] = {
            "input_tokens": uncached_in,
            "output_tokens": out_tok,
            "cache_read_input_tokens": cache_read,
        }
        if think_tok:
            tokens["thinking_tokens"] = think_tok
        model_used = str(body.get("modelVersion") or self.model)
        cost = gemini_cost_usd(
            model_used,
            uncached_input_tokens=uncached_in,
            cache_read_tokens=cache_read,
            output_tokens=out_tok,
            thinking_tokens=think_tok,
        )

        candidates = body.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text = "\n".join(
            str(p.get("text") or "")
            for p in parts
            if isinstance(p, dict) and not p.get("thought") and isinstance(p.get("text"), str)
        ).strip()
        data = extract_json_object(text) if schema is not None else None
        validation_err: str | None = None
        if schema is not None:
            err = validate_against_schema(data, schema)
            if err is not None:
                validation_err = f"gemini-api did not match schema ({err}): {text[:300]}"

        return Reply(data=data, text=text, cost_usd=cost, model=model_used, tokens=tokens), validation_err


class OpenAiCompatRunner(_BaseApiRunner):
    """OpenAI-compatible `/v1/chat/completions` runner (local llama-server / MLX / vLLM or hosted)."""

    backend = "openai-compat"

    def __init__(
        self,
        *,
        model: str | None = None,
        effort: str | None = None,
        budget: Budget | None = None,
        timeout: int = 120,
        max_tokens: int = 1024,
        api_key: str | None = None,
        base_url: str | None = None,
        retry_delays: tuple[float, ...] = _DEFAULT_RETRY_DELAYS,
        sleep=time.sleep,
    ):
        resolved_base = (base_url or os.environ.get("FCSIM_API_BASE") or DEFAULT_OPENAI_COMPAT_BASE).strip()
        resolved_key = api_key if api_key is not None else (os.environ.get("FCSIM_API_KEY") or os.environ.get("OPENAI_API_KEY") or "")
        resolved_model = model or os.environ.get("FCSIM_API_MODEL") or DEFAULT_OPENAI_COMPAT_MODEL
        self._api_key = resolved_key
        self._supports_json_schema = True
        parsed = urllib.parse.urlsplit(resolved_base)
        self._is_local = _is_local_host(parsed.hostname)
        # Normalize base URL vs endpoint path (handles /v1, /v1beta/openai, /chat/completions, or bare host).
        path = parsed.path.rstrip("/")
        if path.endswith("/chat/completions"):
            self._endpoint = ""
        elif _VERSION_SEGMENT_RE.search(path) or path.endswith("/openai"):
            self._endpoint = "/chat/completions"
        else:
            self._endpoint = "/v1/chat/completions"
        super().__init__(
            base_url=resolved_base,
            model=resolved_model,
            effort=effort,
            budget=budget or Budget(max_cost_usd=None),
            timeout=timeout,
            max_tokens=max_tokens,
            retry_delays=retry_delays,
            sleep=sleep,
        )

    def _build_payload(self, system: str, prompt: str, *, schema: dict | None, use_json_schema: bool) -> dict:
        messages: list[dict[str, str]] = []
        if system.strip():
            messages.append({"role": "system", "content": system})
        user_text = prompt
        base_model = self.model.rsplit("/", 1)[-1]
        is_reasoning = bool(_REASONING_OPENAI_RE.match(base_model))
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
        }
        if is_reasoning:
            payload["max_completion_tokens"] = self.max_tokens
        else:
            payload["max_tokens"] = self.max_tokens
            payload["temperature"] = 0.0
        if schema is not None:
            if use_json_schema:
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "decision",
                        "strict": True,
                        "schema": schema,
                    },
                }
            else:
                payload["response_format"] = {"type": "json_object"}
                user_text = prompt.strip() + compact_schema_instruction(schema)
        messages.append({"role": "user", "content": user_text})
        return payload

    def _ask_http(self, system: str, prompt: str, *, schema: dict | None = None) -> tuple[Reply, str | None]:
        headers: dict[str, str] = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        use_schema = schema is not None and self._supports_json_schema
        payload = self._build_payload(system, prompt, schema=schema, use_json_schema=use_schema)
        status, resp_headers, raw = self._post_with_retries(self._endpoint, payload, headers)

        # Graceful downgrade specifically when a server rejects `response_format.type = "json_schema"`.
        if status == 400 and use_schema:
            low_raw = raw.decode("utf-8", errors="replace").lower()
            if "json_schema" in low_raw:
                self._supports_json_schema = False
                payload = self._build_payload(system, prompt, schema=schema, use_json_schema=False)
                status, resp_headers, raw = self._post_with_retries(self._endpoint, payload, headers)

        body = self._body_or_raise(status, resp_headers, raw)

        usage = body.get("usage") or {}
        prompt_tok = int(usage.get("prompt_tokens") or 0)
        out_tok = int(usage.get("completion_tokens") or 0)
        details = usage.get("prompt_tokens_details") or {}
        cache_read = int(details.get("cached_tokens") or usage.get("prompt_cache_hit_tokens") or 0)
        uncached_in = max(0, prompt_tok - cache_read)
        tokens = {
            "input_tokens": uncached_in,
            "output_tokens": out_tok,
            "cache_read_input_tokens": cache_read,
        }
        model_used = str(body.get("model") or self.model)
        cost: float | None
        if self._is_local:
            cost = 0.0
        else:
            rates = _match_prefix(model_used, _OPENAI_PRICES)
            if rates is not None:
                in_rate, read_rate, out_rate = rates
                cost = (uncached_in * in_rate + cache_read * read_rate + out_tok * out_rate) / 1_000_000.0
            else:
                cost = None

        choices = body.get("choices") or []
        msg_obj = (choices[0].get("message") or {}) if choices else {}
        text = str(msg_obj.get("content") or "").strip()
        data = extract_json_object(text) if schema is not None else None
        validation_err: str | None = None
        if schema is not None:
            err = validate_against_schema(data, schema)
            if err is not None:
                validation_err = f"openai-compat did not match schema ({err}): {text[:300]}"

        return Reply(data=data, text=text, cost_usd=cost, model=model_used, tokens=tokens), validation_err
