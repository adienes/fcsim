"""Unit tests for direct HTTP prompt-cached API runners (`src/fcsim/agents/transport.py` and the three `*_api.py`)."""

from __future__ import annotations

import http.server
import json
import socket
import threading

import pytest

from fcsim.agents import (
    BACKENDS,
    AnthropicApiRunner,
    Budget,
    GeminiApiRunner,
    Halt,
    OpenAiCompatRunner,
    RunnerError,
    UnusableReply,
    make_runner,
)
from fcsim.agents.anthropic_api import _strict_form, anthropic_cost_usd
from fcsim.cli import parser
from fcsim.forge.seat.frames import ANSWER_FORM, answer_schema
from fcsim.forge.seat.pilots import SeatAgent

# ---------------------------------------------------------------------------
# Local HTTP/1.1 Keep-Alive Mock Server
# ---------------------------------------------------------------------------

class _MockServer:
    """In-process HTTP/1.1 keep-alive mock server recording every request and headers."""

    def __init__(self, handler_fn):
        self.handler_fn = handler_fn
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        server_ref = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):  # noqa: A002
                pass

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b""
                body = json.loads(raw.decode("utf-8")) if raw else {}
                req = {
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body,
                }
                with server_ref._lock:
                    idx = len(server_ref.requests)
                    server_ref.requests.append(req)
                answer = server_ref.handler_fn(idx, req)
                if answer is None:  # drop the connection with no reply, after the request was read
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                status, resp_headers, resp_body = answer
                encoded = json.dumps(resp_body).encode("utf-8") if isinstance(resp_body, (dict, list)) else str(resp_body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                for k, v in (resp_headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(encoded)

        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self._httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=lambda: self._httpd.serve_forever(poll_interval=0.02), daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def __enter__(self) -> _MockServer:
        return self

    def __exit__(self, *args) -> None:
        self.close()


_DECISION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["choices", "why"],
    "properties": {
        "choices": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 2}, "minItems": 1, "maxItems": 1, "uniqueItems": True},
        "why": {"type": "string", "description": "One short sentence."},
    },
}


# ---------------------------------------------------------------------------
# Direct HTTP Prompt-Cached API Runners
# ---------------------------------------------------------------------------

def test_anthropic_api_cache_control_schema_cost_and_keepalive():
    answers = [
        {"choices": [0], "why": "Best line."},
        {"choices": [1, 4], "why": "Two targets."},
        {"number": 12, "why": "X=12."},
        {"choices": [1], "name": "Fog", "why": "They have it."},
    ]

    def handle(idx: int, req: dict):
        if idx == 0:
            usage = {"input_tokens": 100, "output_tokens": 20, "cache_creation_input_tokens": 2000, "cache_read_input_tokens": 0}
        else:
            usage = {"input_tokens": 120, "output_tokens": 15, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 2000}
        return 200, {}, {
            "id": f"msg_{idx}",
            "type": "message",
            "model": "claude-haiku-5-5",
            "stop_reason": "end_turn",
            # Thinking first (empty at the default display), then the answer as text
            "content": [{"type": "thinking", "thinking": "", "signature": "sig"}, {"type": "text", "text": json.dumps(answers[idx])}],
            "usage": usage,
        }

    schema_two = {
        "type": "object",
        "additionalProperties": False,
        "required": ["choices", "why"],
        "properties": {
            "choices": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 6}, "minItems": 2, "maxItems": 2, "uniqueItems": True},
            "why": {"type": "string"},
        },
    }
    schema_num = {
        "type": "object",
        "additionalProperties": False,
        "required": ["number", "why"],
        "properties": {
            "number": {"type": "integer", "minimum": 0, "maximum": 95},
            "why": {"type": "string"},
        },
    }

    budget = Budget(max_calls=10, max_cost_usd=5.0)
    with _MockServer(handle) as srv:
        with AnthropicApiRunner(
            answer_form=ANSWER_FORM,
            model="claude-haiku-5-5",
            effort="low",
            api_key="sk-ant-test",
            base_url=srv.url,
            budget=budget,
            retry_delays=(0.0,),
        ) as runner:
            r1 = runner.ask("System primer + decklist", "Turn 1 prompt", schema=_DECISION_SCHEMA)
            r2 = runner.ask("System primer + decklist", "Turn 2 prompt", schema=schema_two)
            r3 = runner.ask("System primer + decklist", "Turn 3 prompt", schema=schema_num)
            named = answer_schema({"options": [{"label": "Island"}, {"label": "Another card", "write": True}]})
            r4 = runner.ask("System primer + decklist", "Turn 4 prompt", schema=named)
            assert runner.connections_opened == 1  # HTTP/1.1 keep-alive reused one socket

    assert r1.data == answers[0] and r2.data == answers[1] and r3.data == answers[2] and r4.data == answers[3]
    assert len(srv.requests) == 4

    # Verify cache_control, stateless single-turn messages, and ONE output format across varying frame schemas
    req0, req1, req2, req3 = srv.requests
    assert req0["path"] == "/v1/messages"
    assert req0["headers"]["x-api-key"] == "sk-ant-test"
    assert req0["headers"]["anthropic-version"] == "2023-06-01"
    assert req0["body"]["system"] == [{"type": "text", "text": "System primer + decklist", "cache_control": {"type": "ephemeral"}}]
    assert req0["body"]["messages"] == [{"role": "user", "content": "Turn 1 prompt"}]
    # No forced tool call (a 400 on Opus 5.5, Sonnet 5.5, Fable 5.1+), no tools at all: structured outputs and effort
    assert "tool_choice" not in req0["body"] and "tools" not in req0["body"] and "thinking" not in req0["body"]
    assert req0["body"]["max_tokens"] == 16_000
    assert req0["body"]["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": ANSWER_FORM}}
    assert req0["body"]["output_config"] == req1["body"]["output_config"] == req2["body"]["output_config"] == req3["body"]["output_config"]  # prompt cache kept
    fmt = req0["body"]["output_config"]["format"]["schema"]
    assert fmt["additionalProperties"] is False and set(fmt["properties"]) == {"choices", "name", "number", "why", "plan"} and fmt["required"] == ["why"]
    assert len(req1["body"]["messages"]) == 1  # stateless: no history growth

    # Haiku 5.5 at the docs' prices for prompts up to 100,000 tokens: $0.10 in, $0.125 5-minute write, $0.01 hit, $0.50 out
    expected_c1 = (100 * 0.10 + 2000 * 0.125 + 20 * 0.50) / 1_000_000.0
    expected_c2 = (120 * 0.10 + 2000 * 0.01 + 15 * 0.50) / 1_000_000.0
    assert r1.cost_usd == pytest.approx(expected_c1)
    assert r2.cost_usd == pytest.approx(expected_c2)
    assert budget.calls == 4
    assert budget.tokens["cache_creation_input_tokens"] == 2000
    assert budget.tokens["cache_read_input_tokens"] == 6000


def test_api_records_billed_cost_on_schema_failure():
    def handle(idx: int, req: dict):
        return 200, {}, {
            "type": "message",
            "model": "claude-haiku-4-5",
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": json.dumps({"choices": [99], "why": "out of bounds"})}],
            "usage": {"input_tokens": 500, "output_tokens": 40},
        }

    budget = Budget(max_calls=10, max_cost_usd=5.0)
    with _MockServer(handle) as srv:
        with AnthropicApiRunner(
            model="claude-haiku-4-5",
            api_key="sk-ant-test",
            base_url=srv.url,
            budget=budget,
            retry_delays=(0.0, 0.0),
        ) as runner:
            with pytest.raises(UnusableReply, match="did not match schema") as raised:
                runner.ask("sys", "prompt", schema=_DECISION_SCHEMA)
            assert raised.value.reply.data == {"choices": [99], "why": "out of bounds"}
            # Even though validation failed, the billed 200 response's tokens and USD cost MUST be recorded!
            expected_cost = (500 * 1.0 + 40 * 5.0) / 1_000_000.0
            assert budget.cost_usd == pytest.approx(expected_cost)
            assert budget.tokens["input_tokens"] == 500 and budget.tokens["output_tokens"] == 40



def test_anthropic_api_retries_429_529_and_fails_fast_on_400():
    slept: list[float] = []

    def handle(idx: int, req: dict):
        if idx == 0:
            return 429, {"Retry-After": "0.25"}, {"type": "error", "error": {"message": "rate limited"}}
        if idx == 1:
            return 529, {}, {"type": "error", "error": {"message": "overloaded"}}
        if idx == 2:
            return 200, {}, {
                "type": "message",
                "model": "claude-haiku-4-5",
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": json.dumps({"choices": [2], "why": "Recovered."})}],
                "usage": {"input_tokens": 50, "output_tokens": 10},
            }
        return 400, {}, {"type": "error", "error": {"message": "invalid_request_error"}}

    budget = Budget(max_calls=10, max_cost_usd=5.0)
    with _MockServer(handle) as srv:
        with AnthropicApiRunner(
            model="claude-haiku-4-5",
            api_key="sk-ant-test",
            base_url=srv.url,
            budget=budget,
            retry_delays=(0.1, 0.2, 0.4),
            sleep=slept.append,
        ) as runner:
            reply = runner.ask("sys", "prompt", schema=_DECISION_SCHEMA)
            assert reply.data == {"choices": [2], "why": "Recovered."}
            assert len(slept) == 2 and slept[0] == pytest.approx(0.25)
            assert budget.calls == 1

            # 400 must fail immediately with zero retries, and halt: asking again cannot clear it
            with pytest.raises(Halt, match="HTTP 400"):
                runner.ask("sys", "bad", schema=_DECISION_SCHEMA)
            assert len(srv.requests) == 4  # 3 for retried call + 1 for 400


def test_gemini_api_schema_cost_implicit_and_explicit_cache():
    def handle(idx: int, req: dict):
        if req["path"] == "/v1beta/cachedContents":
            return 200, {}, {"name": "cachedContents/sys-abc123"}
        return 200, {}, {
            "modelVersion": "gemini-2.5-flash-lite",
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "internal thought", "thought": True},
                            {"text": json.dumps({"choices": [1], "why": "Curve out."})},
                        ]
                    }
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 1200,
                "cachedContentTokenCount": 1000,
                "candidatesTokenCount": 25,
                "thoughtsTokenCount": 50,
            },
        }

    with _MockServer(handle) as srv:
        # Implicit prefix caching + schema conversion
        with GeminiApiRunner(
            model="gemini-2.5-flash-lite",
            effort="low",
            api_key="gem-key",
            base_url=srv.url,
            retry_delays=(0.0,),
        ) as runner:
            r = runner.ask("Commander system prompt", "Choose play", schema=_DECISION_SCHEMA)
            assert r.data == {"choices": [1], "why": "Curve out."}
            assert r.tokens == {"input_tokens": 200, "output_tokens": 25, "cache_read_input_tokens": 1000, "thinking_tokens": 50}
            expected_cost = (200 * 0.10 + 1000 * 0.01 + (25 + 50) * 0.40) / 1_000_000.0
            assert r.cost_usd == pytest.approx(expected_cost)

            body = srv.requests[0]["body"]
            assert srv.requests[0]["headers"]["x-goog-api-key"] == "gem-key"
            assert body["systemInstruction"] == {"parts": [{"text": "Commander system prompt"}]}
            gen_cfg = body["generationConfig"]
            assert gen_cfg["responseMimeType"] == "application/json"
            assert gen_cfg["responseSchema"]["type"] == "OBJECT"
            assert "additionalProperties" not in gen_cfg["responseSchema"]
            assert "uniqueItems" not in gen_cfg["responseSchema"]["properties"]["choices"]
            assert gen_cfg["thinkingConfig"] == {"thinkingBudget": 256}
            assert gen_cfg["maxOutputTokens"] == 1024 + 256  # thinkingBudget does not starve JSON output

        # Gemini 2.5 Pro clamps effort="none" to minimum thinkingBudget=128
        with GeminiApiRunner(
            model="gemini-2.5-pro",
            effort="none",
            api_key="gem-key",
            base_url=srv.url,
            retry_delays=(0.0,),
        ) as pro_runner:
            pro_runner.ask("Sys", "Q", schema=_DECISION_SCHEMA)
            pro_cfg = srv.requests[-1]["body"]["generationConfig"]
            assert pro_cfg["thinkingConfig"] == {"thinkingBudget": 128}
            assert pro_cfg["maxOutputTokens"] == 1024 + 128

        # Explicit prefix caching creates cachedContents once, reuses before TTL, and refreshes after TTL expiry
        now = [1000.0]
        with GeminiApiRunner(
            model="gemini-2.5-flash-lite",
            api_key="gem-key",
            base_url=srv.url,
            explicit_cache=True,
            cache_ttl_seconds=120,
            retry_delays=(0.0,),
            clock=lambda: now[0],
        ) as runner:
            runner.ask("Large system prompt", "Q1", schema=_DECISION_SCHEMA)
            runner.ask("Large system prompt", "Q2", schema=_DECISION_SCHEMA)
            now[0] += 130.0  # past TTL: must refresh cachedContents
            runner.ask("Large system prompt", "Q3", schema=_DECISION_SCHEMA)
            assert runner.connections_opened == 1

    cache_calls = [r for r in srv.requests if r["path"] == "/v1beta/cachedContents"]
    assert len(cache_calls) == 2
    gen_calls = [r for r in srv.requests if ":generateContent" in r["path"]]
    assert gen_calls[-1]["body"]["cachedContent"] == "cachedContents/sys-abc123"
    assert "systemInstruction" not in gen_calls[-1]["body"]


def test_openai_compat_local_zero_cost_schema_and_400_fallback():
    def handle(idx: int, req: dict):
        rf = req["body"].get("response_format") or {}
        if idx == 1 and rf.get("type") == "json_schema":
            return 400, {}, {"error": {"message": "Unsupported response_format type json_schema"}}
        return 200, {}, {
            "model": "qwen3-8b-local",
            "choices": [{"message": {"role": "assistant", "content": json.dumps({"choices": [0], "why": "Local MLX."})}}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 18, "prompt_tokens_details": {"cached_tokens": 700}},
        }

    with _MockServer(handle) as srv:
        with OpenAiCompatRunner(
            model="qwen3-8b-local",
            api_key="",
            base_url=f"{srv.url}/v1",
            retry_delays=(0.0,),
        ) as runner:
            r1 = runner.ask("System", "Turn 1", schema=_DECISION_SCHEMA)
            assert r1.data == {"choices": [0], "why": "Local MLX."}
            assert r1.cost_usd == 0.0  # loopback local server runs at $0
            assert r1.tokens == {"input_tokens": 200, "output_tokens": 18, "cache_read_input_tokens": 700}
            assert "authorization" not in srv.requests[0]["headers"]
            assert srv.requests[0]["path"] == "/v1/chat/completions"
            assert srv.requests[0]["body"]["response_format"]["type"] == "json_schema"

            # Second call triggers 400 on json_schema -> gracefully downgrades to json_object
            r2 = runner.ask("System", "Turn 2", schema=_DECISION_SCHEMA)
            assert r2.data == {"choices": [0], "why": "Local MLX."}
            assert srv.requests[2]["body"]["response_format"] == {"type": "json_object"}
            assert "OUTPUT CONTRACT:" in srv.requests[2]["body"]["messages"][-1]["content"]

            # Third call remembers downgrade (no extra 400)
            r3 = runner.ask("System", "Turn 3", schema=_DECISION_SCHEMA)
            assert r3.data == {"choices": [0], "why": "Local MLX."}
            assert len(srv.requests) == 4
            assert srv.requests[3]["body"]["response_format"] == {"type": "json_object"}


def test_an_optional_field_is_sent_as_openais_strict_mode_takes_it_and_comes_back_as_it_was_asked():
    """Strict mode refuses a schema with a field that is not `required`, and one with `uniqueItems`: with a 400, which stopped the run at
    its first decision, as every Forge frame has an optional `plan` (found in a review, 2026-12-25)."""
    frame = {"decision": "choose_action", "options": [{"index": 0, "label": "Pass"}], "min": 1, "max": 1}

    def handle(idx: int, req: dict):
        schema = req["body"]["response_format"]["json_schema"]["schema"]
        if set(schema["required"]) != set(schema["properties"]) or "uniqueItems" in json.dumps(schema):
            return 400, {}, {"error": {"message": "Invalid schema for response_format 'decision': 'required' is required to be supplied"}}
        return 200, {}, {"model": "m", "choices": [{"message": {"content": json.dumps({"choices": [0], "why": "x", "plan": None})}}], "usage": {}}

    with _MockServer(handle) as srv, OpenAiCompatRunner(model="m", api_key="", base_url=f"{srv.url}/v1", retry_delays=(0.0,)) as runner:
        assert runner.ask("s", "q", schema=answer_schema(frame)).data == {"choices": [0], "why": "x"}
        assert len(srv.requests) == 1


def test_factory_and_cli_wire_api_backends(monkeypatch: pytest.MonkeyPatch):
    assert {"claude", "codex", "agy", "anthropic-api", "gemini-api", "openai-compat"} <= set(BACKENDS)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-k")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-k")

    assert isinstance(make_runner("anthropic-api", persistent=True), AnthropicApiRunner)
    assert make_runner("anthropic-api").model == "claude-haiku-5-5"
    assert isinstance(make_runner("gemini-api", persistent=True), GeminiApiRunner)
    assert isinstance(make_runner("openai-compat", base_url="http://127.0.0.1:8080"), OpenAiCompatRunner)

    args = parser().parse_args([
        "forge", "pod", "a", "b",
        "--pilot", "llm",
        "--backend", "anthropic-api",
        "--model", "claude-haiku-4-5",
    ])
    assert args.pilot == "llm"
    assert args.backend == "anthropic-api"
    assert args.model == "claude-haiku-4-5"


def _ok(idx: int = 0, answer: dict | None = None) -> tuple[int, dict, dict]:
    return 200, {}, {"type": "message", "model": "claude-haiku-4-5", "stop_reason": "end_turn",
                     "content": [{"type": "text", "text": json.dumps(answer or {"choices": [0], "why": "Keep."})}],
                     "usage": {"input_tokens": 50, "output_tokens": 10}}


_FRAME = {"decision": "mulligan", "title": "Mulligan?", "state": {}, "min": 1, "max": 1,
          "options": [{"index": 0, "label": "Keep"}, {"index": 1, "label": "Mulligan"}]}


@pytest.mark.parametrize(("status", "kind", "code"), [
    (400, "invalid_request_error", None),
    (401, "authentication_error", None),
    (402, "billing_error", None),
    (403, "permission_error", None),
    (429, "rate_limit_error", "enforced_spend_limit_reached"),
])
def test_an_error_that_will_never_clear_stops_the_game_instead_of_falling_back(status, kind, code):
    """A bad key, no credit, a spend cap or a request the API will never take: every later decision would fail the same
    way, so the seat halts the game at once, with the API's words, rather than hand the game to Forge's AI."""
    error = {"type": kind, "message": f"{kind} from the mock"}
    if code:
        error["details"] = {"error_code": code}
    slept: list[float] = []
    with _MockServer(lambda idx, req: (status, {"request-id": "req_123"}, {"type": "error", "error": error})) as srv:
        with AnthropicApiRunner(model="claude-haiku-5-5", api_key="sk-ant-test", base_url=srv.url, sleep=slept.append,
                                budget=Budget(max_calls=10, max_cost_usd=5.0)) as runner:
            agent = SeatAgent(seat_index=0, name="Gandalf", runner=runner, system_prompt="sys")
            with pytest.raises(Halt) as raised:
                agent.decide(_FRAME)
    assert f"HTTP {status}" in str(raised.value) and kind in str(raised.value) and "request req_123" in str(raised.value)
    assert len(srv.requests) == 1 and slept == []  # not retried
    assert agent.fallbacks == 0


def test_transient_errors_back_off_like_the_cli_runner_and_honour_retry_after(monkeypatch: pytest.MonkeyPatch):
    """529 and 500 wait the CLI runner's 30 and 90 s (with jitter); a 429 waits what its `retry-after` says. The clock is
    injected: nothing sleeps."""
    monkeypatch.setattr("fcsim.agents.transport.random.random", lambda: 0.5)  # no jitter
    script = [
        (529, {}, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}),
        (500, {}, {"type": "error", "error": {"type": "api_error", "message": "Internal server error"}}),
        (429, {"retry-after": "7"}, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}),
        _ok(),
    ]
    slept: list[float] = []
    with _MockServer(lambda idx, req: script[idx]) as srv:
        with AnthropicApiRunner(model="claude-haiku-5-5", api_key="sk-ant-test", base_url=srv.url, sleep=slept.append) as runner:
            reply = runner.ask("sys", "prompt", schema=_DECISION_SCHEMA)
    assert reply.data == {"choices": [0], "why": "Keep."}
    assert slept == [30.0, 90.0, 7.0] and len(srv.requests) == 4


def test_retries_run_out_into_a_plain_error_and_x_should_retry_is_followed():
    overloaded = (529, {}, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}})
    slept: list[float] = []
    with _MockServer(lambda idx, req: overloaded) as srv:
        with AnthropicApiRunner(model="claude-haiku-5-5", api_key="sk-ant-test", base_url=srv.url, sleep=slept.append) as runner:
            with pytest.raises(RunnerError, match="failed 4 times, the last: HTTP 529 overloaded_error") as raised:
                runner.ask("sys", "prompt")
    assert not isinstance(raised.value, Halt) and len(slept) == 3 and len(srv.requests) == 4

    no_retry = (500, {"x-should-retry": "false"}, {"type": "error", "error": {"type": "api_error", "message": "boom"}})
    with _MockServer(lambda idx, req: no_retry) as srv:
        with AnthropicApiRunner(model="claude-haiku-5-5", api_key="sk-ant-test", base_url=srv.url, sleep=slept.append) as runner:
            with pytest.raises(RunnerError, match="HTTP 500") as raised:
                runner.ask("sys", "prompt")
    assert not isinstance(raised.value, Halt) and len(srv.requests) == 1


def test_a_reply_lost_after_the_request_went_out_is_recorded_then_asked_again():
    """The server reads the request and drops the connection: it may have run and billed it. The budget counts it, which
    makes its USD estimate unavailable rather than low, and the call is tried again after the usual pause."""
    slept: list[float] = []
    budget = Budget(max_calls=10, max_cost_usd=5.0)
    with _MockServer(lambda idx, req: None if idx == 0 else _ok()) as srv:
        with AnthropicApiRunner(model="claude-haiku-4-5", api_key="sk-ant-test", base_url=srv.url, budget=budget,
                                sleep=slept.append) as runner:
            reply = runner.ask("sys", "prompt", schema=_DECISION_SCHEMA)
    assert reply.data == {"choices": [0], "why": "Keep."} and len(srv.requests) == 2 and len(slept) == 1
    assert budget.lost_replies == 1 and budget.calls == 1
    assert budget.to_dict()["estimated_cost_usd"] is None and budget.to_dict()["lost_replies"] == 1


def test_a_read_timeout_is_recorded_as_a_lost_reply_and_retried():
    from fcsim.agents.transport import _Unanswered

    budget = Budget(max_calls=10, max_cost_usd=5.0)
    slept: list[float] = []
    with AnthropicApiRunner(model="claude-haiku-4-5", api_key="sk-ant-test", base_url="http://127.0.0.1:9", budget=budget,
                            sleep=slept.append) as runner:
        attempts = []

        def time_out(*args, **kwargs):
            attempts.append(1)
            raise _Unanswered("no reply (TimeoutError: timed out)")

        runner._client.post_json = time_out
        with pytest.raises(RunnerError, match="reply was lost: no reply \\(TimeoutError"):
            runner.ask("sys", "prompt")
    assert len(attempts) == 4 and budget.lost_replies == 4 and len(slept) == 3


def test_a_schema_miss_is_asked_again_and_counted_on_the_seat():
    """The miss was billed: it reaches the run's budget and the seat's own calls and cost, and the seat asks once more
    with the fault named, as it does for any broken answer."""
    script = [_ok(answer={"choices": [7], "why": "No such option."}), _ok(answer={"choices": [1], "why": "Mulligan."})]
    budget = Budget(max_calls=10, max_cost_usd=5.0)
    with _MockServer(lambda idx, req: script[idx]) as srv:
        with AnthropicApiRunner(model="claude-haiku-4-5", api_key="sk-ant-test", base_url=srv.url, budget=budget) as runner:
            agent = SeatAgent(seat_index=0, name="Gandalf", runner=runner, system_prompt="sys")
            assert agent.decide(_FRAME)["choices"] == [1]
    one_call = (50 * 1.0 + 10 * 5.0) / 1_000_000.0  # Haiku 4.5: $1 in, $5 out per million
    assert agent.calls == 2 and agent.fallbacks == 0 and agent.cost_usd == pytest.approx(2 * one_call)
    assert budget.calls == 2 and budget.cost_usd == pytest.approx(2 * one_call)
    assert "broke a rule" in srv.requests[1]["body"]["messages"][0]["content"]
    assert agent.history[0]["choices"] == [1] and agent.history[0]["cost_usd"] == pytest.approx(2 * one_call, abs=1e-4)


def _reply(text: str, stop: str = "end_turn", **extra) -> tuple[int, dict, dict]:
    return 200, {}, {"type": "message", "model": "claude-haiku-4-5", "stop_reason": stop,
                     "content": [{"type": "text", "text": text}] if text else [],
                     "usage": {"input_tokens": 50, "output_tokens": 10}, **extra}


@pytest.mark.parametrize(("first", "fault"), [
    (_reply('{"choices": [0', stop="max_tokens"), "was cut off (stop_reason max_tokens, max_tokens 16000)"),
    (_reply("", stop="refusal", stop_details={"type": "refusal", "category": "cyber", "explanation": None}),
     "declined to answer (stop_reason refusal, category cyber)"),
    (_reply("I keep."), "ended its turn with no JSON answer"),
    (_reply('{"choices": [0], "why": "Keep."}', stop="pause_turn"), "stopped with stop_reason 'pause_turn'"),
])
def test_a_reply_that_did_not_finish_its_answer_is_asked_again(first, fault):
    """Only a turn that ended is read for its JSON (the docs: a refusal or the max_tokens limit can end a response that does
    not match the schema). Anything else is a billed miss: counted on the seat and asked once more, with the fault named."""
    script = [first, _reply('{"choices": [1], "why": "Mulligan."}')]
    with _MockServer(lambda idx, req: script[idx]) as srv:
        with AnthropicApiRunner(model="claude-haiku-4-5", api_key="sk-ant-test", base_url=srv.url,
                                budget=Budget(max_calls=10, max_cost_usd=5.0)) as runner:
            agent = SeatAgent(seat_index=0, name="Gandalf", runner=runner, system_prompt="sys")
            assert agent.decide(_FRAME)["choices"] == [1]
    assert agent.calls == 2 and agent.fallbacks == 0
    assert fault in srv.requests[1]["body"]["messages"][0]["content"]


def test_a_decision_answer_is_judged_on_its_own_frame_keys():
    """The one format is every frame's answer at once; a `number` filled in on an options frame is not this frame's key,
    and is dropped rather than failing the answer."""
    with _MockServer(lambda idx, req: _reply('{"why": "Keep.", "choices": [0], "number": 3}')) as srv:
        with AnthropicApiRunner(answer_form=ANSWER_FORM, model="claude-haiku-4-5", api_key="sk-ant-test", base_url=srv.url) as runner:
            reply = runner.ask("sys", "prompt", schema=answer_schema(_FRAME))
    assert reply.data == {"why": "Keep.", "choices": [0]}


def test_a_general_schema_is_sent_in_its_strict_form_and_checked_in_full():
    schema = {"type": "object", "additionalProperties": False, "required": ["n", "tags"], "properties": {
        "n": {"type": "integer", "minimum": 1, "maximum": 5, "description": "How many."},
        "tags": {"type": "array", "items": {"type": "string", "format": "card-name"}, "minItems": 2, "uniqueItems": True}}}
    strict = _strict_form(schema)
    assert strict["properties"]["n"] == {"type": "integer", "description": "How many.; {minimum: 1, maximum: 5}"}
    assert strict["properties"]["tags"] == {"type": "array", "items": {"type": "string", "description": '{format: "card-name"}'},
                                            "description": "{minItems: 2, uniqueItems: true}"}
    # Keys of the model's own choosing cannot be strict: such a schema is asked for in words instead
    free = {"type": "object", "required": ["fix"], "properties": {"fix": {"type": "array", "items": {"type": "object"}}}}
    assert _strict_form(free) is None
    assert _strict_form({"type": "object", "properties": {f"k{i}": {"type": "string"} for i in range(25)}}) is None  # > 24 optional
    assert _strict_form({"type": "object", "properties": {"a": {"type": "string", "anyOf": [{"enum": ["x"]}]}}}) is None  # a 400
    assert _strict_form({"type": "object", "properties": {"a": {"oneOf": [{"type": "string"}, {"type": "integer"}]}}}) == {
        "type": "object", "properties": {"a": {"anyOf": [{"type": "string"}, {"type": "integer"}]}}, "additionalProperties": False}

    with _MockServer(lambda idx, req: _reply('{"n": 9, "tags": ["a", "b"]}')) as srv:
        with AnthropicApiRunner(model="claude-haiku-4-5", api_key="sk-ant-test", base_url=srv.url) as runner:
            with pytest.raises(UnusableReply, match="must be at most 5"):
                runner.ask("sys", "prompt", schema=schema)
            with pytest.raises(UnusableReply):
                runner.ask("sys", "prompt", schema=free)
    assert srv.requests[0]["body"]["output_config"]["format"]["schema"] == strict
    assert "output_config" not in srv.requests[1]["body"] and "OUTPUT CONTRACT" in srv.requests[1]["body"]["messages"][0]["content"]


def test_effort_is_checked_before_any_call():
    with pytest.raises(RunnerError, match="Unsupported anthropic-api effort: 'extreme'"):
        AnthropicApiRunner(model="claude-haiku-5-5", effort="extreme", api_key="sk-ant-test", base_url="http://127.0.0.1:9")
    runner = AnthropicApiRunner(model="claude-haiku-5-5", effort="", api_key="sk-ant-test", base_url="http://127.0.0.1:9")
    assert runner.effort is None


@pytest.mark.parametrize(("model", "usage", "dollars"), [
    # Each line is the docs' "Model pricing" row times the tokens, worked by hand: base input, 5m write (1.25x base),
    # 1h write (2x base), cache hit, output.
    ("claude-opus-5-5", dict(input_tokens=1000, cache_read_tokens=50_000, cache_creation_tokens=4000, output_tokens=300),
     1000 * 4 + 50_000 * 0.20 + 4000 * 5 + 300 * 20),
    ("claude-sonnet-5-5", dict(input_tokens=1000, cache_read_tokens=50_000, output_tokens=300), 1000 * 2 + 50_000 * 0.10 + 300 * 10),
    ("claude-fable-5-2", dict(input_tokens=1000, cache_read_tokens=50_000, output_tokens=300), 1000 * 8 + 50_000 * 0.20 + 300 * 40),
    ("claude-mythos-5-1", dict(input_tokens=1000, cache_read_tokens=50_000, output_tokens=300), 1000 * 10 + 50_000 * 0.25 + 300 * 50),
    ("claude-fable-5", dict(input_tokens=1000, cache_read_tokens=50_000, output_tokens=300), 1000 * 10 + 50_000 * 1 + 300 * 50),
    ("claude-sonnet-5", dict(input_tokens=1000, cache_read_tokens=50_000, output_tokens=300), 1000 * 2 + 50_000 * 0.20 + 300 * 10),
    ("claude-haiku-4-5-20251001", dict(input_tokens=1000, cache_read_tokens=50_000, output_tokens=300), 1000 * 1 + 50_000 * 0.10 + 300 * 5),
    ("claude-opus-4-1", dict(input_tokens=1000, output_tokens=300), 1000 * 15 + 300 * 75),
    # 1-hour writes at 2x base: 3000 of the 4000 written
    ("claude-opus-5", dict(input_tokens=100, cache_creation_tokens=4000, cache_creation_1h_tokens=3000, output_tokens=10),
     100 * 5 + 1000 * 6.25 + 3000 * 10 + 10 * 25),
    # Haiku 5.5 at exactly 100,000 prompt tokens pays the lower prices; one more, counting cache reads, pays the higher on all
    ("claude-haiku-5-5", dict(input_tokens=2000, cache_read_tokens=97_000, cache_creation_tokens=1000, output_tokens=100),
     2000 * 0.10 + 97_000 * 0.01 + 1000 * 0.125 + 100 * 0.50),
    ("claude-haiku-5-5", dict(input_tokens=2001, cache_read_tokens=97_000, cache_creation_tokens=1000, output_tokens=100),
     2001 * 0.50 + 97_000 * 0.05 + 1000 * 0.625 + 100 * 2.50),
])
def test_anthropic_prices_match_the_docs(model, usage, dollars):
    assert anthropic_cost_usd(model, **usage) == pytest.approx(dollars / 1_000_000.0)


def test_a_model_without_a_price_fails_loudly_only_under_a_cost_limit():
    assert anthropic_cost_usd("claude-opus-9", input_tokens=10, output_tokens=10) is None
    assert anthropic_cost_usd("claude-mythos-preview", input_tokens=10, output_tokens=10) is None  # not on the pricing page
    with pytest.raises(RunnerError, match="no price for model 'claude-opus-9'.*--max-cost"):
        AnthropicApiRunner(model="claude-opus-9", api_key="sk-ant-test", base_url="http://127.0.0.1:9",
                           budget=Budget(max_calls=10, max_cost_usd=5.0))
    # Without a cost limit it runs, and its calls are counted as unpriced rather than free
    with _MockServer(lambda idx, req: (200, {}, {**_reply('{"choices": [0], "why": "Keep."}')[2], "model": "claude-opus-9"})) as srv:
        budget = Budget(max_calls=10, max_cost_usd=None)
        with AnthropicApiRunner(model="claude-opus-9", api_key="sk-ant-test", base_url=srv.url, budget=budget) as runner:
            agent = SeatAgent(seat_index=0, name="Gandalf", runner=runner, system_prompt="sys")
            agent.decide(_FRAME)
    assert budget.unpriced_calls == 1 and budget.to_dict()["estimated_cost_usd"] is None
    assert agent.unpriced_calls == 1 and agent.cost_usd == 0.0


def test_a_reply_from_a_snapshot_the_table_lacks_is_priced_as_the_model_asked_for():
    body = {**_reply('{"choices": [0], "why": "Keep."}')[2], "model": "claude-sonnet-5-5-preview",
            "usage": {"input_tokens": 1000, "output_tokens": 100, "cache_creation": {"ephemeral_5m_input_tokens": 0,
                      "ephemeral_1h_input_tokens": 0}}}
    with _MockServer(lambda idx, req: (200, {}, body)) as srv:
        with AnthropicApiRunner(model="claude-sonnet-5-5", api_key="sk-ant-test", base_url=srv.url) as runner:
            reply = runner.ask("sys", "prompt", schema=_DECISION_SCHEMA)
    assert reply.model == "claude-sonnet-5-5-preview" and reply.cost_usd == pytest.approx((1000 * 2 + 100 * 10) / 1_000_000.0)
