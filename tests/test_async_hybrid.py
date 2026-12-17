"""Tests for Phase 4: direct HTTP prompt-cached API runners, combat `--llm-facts sim`, and dual-process Hybrid pilot."""

from __future__ import annotations

import http.server
import json
import threading
from pathlib import Path

import pytest

from fcsim.agents import (
    BACKENDS,
    AnthropicApiRunner,
    Budget,
    GeminiApiRunner,
    OpenAiCompatRunner,
    Reply,
    RunnerError,
    make_runner,
)
from fcsim.cli import parser
from fcsim.forge.pod import play_forge_batch
from fcsim.forge.report import aggregate_forge, render_report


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
                status, resp_headers, resp_body = server_ref.handler_fn(idx, req)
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
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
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
# 1. Direct HTTP Prompt-Cached API Runners
# ---------------------------------------------------------------------------

def test_anthropic_api_cache_control_schema_cost_and_keepalive():
    answers = [
        {"choices": [0], "why": "Best line."},
        {"choices": [1, 4], "why": "Two targets."},
        {"number": 12, "why": "X=12."},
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
            "content": [{"type": "tool_use", "id": "tu_1", "name": "answer", "input": answers[idx]}],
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
            model="claude-haiku-5-5",
            api_key="sk-ant-test",
            base_url=srv.url,
            budget=budget,
            retry_delays=(0.0,),
        ) as runner:
            r1 = runner.ask("System primer + decklist", "Turn 1 prompt", schema=_DECISION_SCHEMA)
            r2 = runner.ask("System primer + decklist", "Turn 2 prompt", schema=schema_two)
            r3 = runner.ask("System primer + decklist", "Turn 3 prompt", schema=schema_num)
            assert runner.connections_opened == 1  # HTTP/1.1 keep-alive reused one socket

    assert r1.data == answers[0] and r2.data == answers[1] and r3.data == answers[2]
    assert len(srv.requests) == 3

    # Verify cache_control, stateless single-turn messages, and INVARIANT tool schema across varying frame schemas!
    req0, req1, req2 = srv.requests
    assert req0["path"] == "/v1/messages"
    assert req0["headers"]["x-api-key"] == "sk-ant-test"
    assert req0["headers"]["anthropic-version"] == "2023-06-01"
    assert req0["body"]["system"] == [{"type": "text", "text": "System primer + decklist", "cache_control": {"type": "ephemeral"}}]
    assert req0["body"]["messages"] == [{"role": "user", "content": "Turn 1 prompt"}]
    assert req0["body"]["tool_choice"] == {"type": "tool", "name": "answer"}
    assert req0["body"]["tools"] == req1["body"]["tools"] == req2["body"]["tools"]  # prompt cache never busted!
    assert len(req1["body"]["messages"]) == 1  # stateless: no history growth

    # Exact Haiku 5.5 pricing ($1/M in, $1.25/M cache write, $0.10/M cache read, $5/M out)
    expected_c1 = (100 * 1.0 + 2000 * 1.25 + 20 * 5.0) / 1_000_000.0
    expected_c2 = (120 * 1.0 + 2000 * 0.10 + 15 * 5.0) / 1_000_000.0
    assert r1.cost_usd == pytest.approx(expected_c1)
    assert r2.cost_usd == pytest.approx(expected_c2)
    assert budget.calls == 3
    assert budget.tokens["cache_creation_input_tokens"] == 2000
    assert budget.tokens["cache_read_input_tokens"] == 4000


def test_api_records_billed_cost_on_schema_failure_and_never_retries_timeout():
    def handle(idx: int, req: dict):
        return 200, {}, {
            "type": "message",
            "model": "claude-haiku-4-5",
            "content": [{"type": "tool_use", "id": "tu_1", "name": "answer", "input": {"choices": [99], "why": "out of bounds"}}],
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
            with pytest.raises(RunnerError, match="did not match schema"):
                runner.ask("sys", "prompt", schema=_DECISION_SCHEMA)
            # Even though validation failed, the billed 200 response's tokens and USD cost MUST be recorded!
            expected_cost = (500 * 1.0 + 40 * 5.0) / 1_000_000.0
            assert budget.cost_usd == pytest.approx(expected_cost)
            assert budget.tokens["input_tokens"] == 500 and budget.tokens["output_tokens"] == 40

            # Timeout must fail fast without retrying a billed POST!
            calls_attempted = 0

            def raise_timeout(*args, **kwargs):
                nonlocal calls_attempted
                calls_attempted += 1
                raise TimeoutError("read timed out")

            runner._client.post_json = raise_timeout
            with pytest.raises(RunnerError, match="timed out"):
                runner.ask("sys", "prompt", schema=_DECISION_SCHEMA)
            assert calls_attempted == 1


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
                "content": [{"type": "tool_use", "id": "tu_1", "name": "answer", "input": {"choices": [2], "why": "Recovered."}}],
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

            # 400 must fail immediately with zero retries
            with pytest.raises(RunnerError, match="HTTP 400"):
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


def test_factory_and_cli_wire_api_backends_and_hybrid_pilot(monkeypatch: pytest.MonkeyPatch):
    assert {"claude", "codex", "agy", "anthropic-api", "gemini-api", "openai-compat"} <= set(BACKENDS)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-k")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-k")

    assert isinstance(make_runner("anthropic-api", persistent=True), AnthropicApiRunner)
    assert isinstance(make_runner("gemini-api", persistent=True), GeminiApiRunner)
    assert isinstance(make_runner("openai-compat", base_url="http://127.0.0.1:8080"), OpenAiCompatRunner)

    args = parser().parse_args([
        "forge", "pod", "a", "b",
        "--pilot", "hybrid",
        "--backend", "anthropic-api",
        "--model", "claude-haiku-4-5",
        "--hybrid-margin", "0.025",
        "--hybrid-swing", "0.07",
        "--hybrid-choose-cards-min", "4",
        "--hybrid-no-mulligans",
    ])
    assert args.pilot == "hybrid"
    assert args.backend == "anthropic-api"
    assert args.hybrid_margin == pytest.approx(0.025)
    assert args.hybrid_swing == pytest.approx(0.07)
    assert args.hybrid_choose_cards_min == 4
    assert args.hybrid_mulligans is False


# ---------------------------------------------------------------------------
# 2. Live ForgeWorker Probes: Combat `--llm-facts sim` & HybridPlayerController
# ---------------------------------------------------------------------------

def _forge_worker():
    from fcsim.forge.runtime import ForgeError, ForgeWorker, find_java_bin, forge_dir
    try:
        forge_dir()
        find_java_bin("javac")
    except ForgeError as exc:
        pytest.skip(f"no Forge checkout to probe: {exc}")
    return ForgeWorker()


@pytest.fixture(scope="module")
def forge_worker():
    worker = _forge_worker()
    with worker:
        yield worker


def _probe(worker, cmd: dict, pick=lambda frame: {"choices": [0], "why": "probe"}) -> tuple[list[dict], dict]:
    frames: list[dict] = []

    def answer(frame: dict) -> dict:
        frames.append(frame)
        return pick(frame)

    return frames, worker.probe(cmd, answer)


def test_bridge_llm_facts_on_declare_attackers_single_and_multi(forge_worker):
    # Single attacker: direct per-option simulation on "Don't attack" and "Attack Opponent"
    frames, res = _probe(
        forge_worker,
        {
            "probe": "attack",
            "seed": 7,
            "battlefield": ["Serra Angel"],
            "library": ["Plains"] * 5,
            "their_library": ["Forest"] * 5,
            "their_life": 4,
            "llm_facts": {"candidates": 6, "rollouts": 2},
        },
        pick=lambda f: {"choices": [1], "why": "lethal"},
    )
    (frame,) = frames
    assert frame["decision"] == "declare_attackers"
    assert len(frame["options"]) == 2
    for o in frame["options"]:
        assert "sim" in o and "simulated_win_chance" in o
        assert 0.0 <= o["sim"]["win"] <= 1.0 and o["sim"]["samples"] >= 2
    assert frame["options"][1]["sim"]["win"] == 1.0  # 4/4 flier kills opponent on 4 life
    assert res["facts"]["fact_decisions"] == 1

    # Multiple attackers: options get max-marginal projected facts + frame gets sim_plans summary
    frames, res = _probe(
        forge_worker,
        {
            "probe": "attack",
            "seed": 7,
            "battlefield": ["Grizzly Bears", "Serra Angel"],
            "library": ["Plains"] * 5,
            "their_library": ["Forest"] * 5,
            "their_life": 10,
            "llm_facts": {"candidates": 6, "rollouts": 2},
        },
        pick=lambda f: {"choices": [0, 2], "why": "hold"},
    )
    (frame,) = frames
    assert frame.get("sim_plans") and len(frame["sim_plans"]) >= 2
    assert "Simulated attack plans:" in (frame.get("description") or "")
    assert any("sim" in o and "simulated_win_chance" in o for o in frame["options"])
    assert res["facts"]["fact_decisions"] == 1


def test_bridge_llm_facts_on_declare_blockers(forge_worker):
    # Lethal incoming attack (7 dmg at 5 life): "no blocks" has 0.0 win prob while blocking survives
    frames, res = _probe(
        forge_worker,
        {
            "probe": "block",
            "seed": 11,
            "my_life": 5,
            "battlefield": ["Llanowar Elves", "Elvish Mystic"],
            "attackers": ["Grizzly Bears", "Grizzly Bears", "Hill Giant"],
            "library": ["Forest"] * 5,
            "their_library": ["Forest"] * 5,
            "llm_facts": {"candidates": 6, "rollouts": 2},
        },
        pick=lambda f: {"choices": [0, 4], "why": "probe"},
    )
    (frame,) = frames
    assert frame["decision"] == "declare_blockers"
    assert frame.get("sim_plans") and len(frame["sim_plans"]) >= 2
    plans = {p["label"]: p["sim"]["win"] for p in frame["sim_plans"]}
    assert plans["no blocks"] == 0.0
    assert plans["the heuristic's blocks"] > 0.0
    assert "Simulated block plans:" in (frame.get("description") or "")
    assert any("sim" in o and "simulated_win_chance" in o for o in frame["options"])
    assert res["facts"]["fact_decisions"] == 1


def test_bridge_hybrid_handles_routine_decisions_locally_with_zero_llm_calls(forge_worker):
    # Clear lethal attack: heuristic attacks for lethal (1.0) vs no attack (< 0.8), huge separation -> 0 LLM calls
    frames, res = _probe(
        forge_worker,
        {
            "probe": "hybrid_probe",
            "decision": "attack",
            "seed": 11,
            "battlefield": ["Serra Angel"],
            "their_life": 4,
            "library": ["Plains"] * 5,
            "their_library": ["Forest"] * 5,
            "search": {"candidates": 6, "rollouts": 2},
            "hybrid": {"escalate_margin": 0.03, "high_leverage_swing": 0.06},
        },
    )
    r = res["result"]
    assert frames == [] and r["llm_calls"] == 0
    assert r["hybrid"]["handled_locally"] == 1 and r["hybrid"]["escalated"] == 0
    assert r["attackers"] == ["Serra Angel -> Opponent"]

    # Clear survival block: heuristic blocks survive (>0) vs no blocks (0.0) -> 0 LLM calls
    frames, res = _probe(
        forge_worker,
        {
            "probe": "hybrid_probe",
            "decision": "block",
            "seed": 11,
            "my_life": 5,
            "battlefield": ["Llanowar Elves", "Elvish Mystic"],
            "attackers": ["Grizzly Bears", "Grizzly Bears", "Hill Giant"],
            "library": ["Forest"] * 5,
            "their_library": ["Forest"] * 5,
            "search": {"candidates": 6, "rollouts": 2},
            "hybrid": {"escalate_margin": 0.03, "high_leverage_swing": 0.06},
        },
    )
    r = res["result"]
    assert frames == [] and r["llm_calls"] == 0
    assert r["hybrid"]["handled_locally"] == 1 and r["hybrid"]["escalated"] == 0
    assert len(r["blocks"]) == 2


def test_bridge_hybrid_escalates_tutors_offers_numbers_and_copy_targets(forge_worker):
    # 1. Library tutor with >= 3 distinct cards escalates; < 3 distinct cards stays local
    frames, res = _probe(
        forge_worker,
        {
            "probe": "hybrid_probe",
            "decision": "tutor",
            "library": ["Sol Ring", "Time Warp", "Counterspell"],
        },
        pick=lambda f: {"choices": [next(o["index"] for o in f["options"] if "Time Warp" in o["label"])], "why": "combo"},
    )
    r = res["result"]
    assert len(frames) == 1 and r["llm_calls"] == 1 and r["picked"] == "Time Warp"
    assert r["hybrid"]["escalation_reasons"].get("tutor") == 1

    frames_small, res_small = _probe(
        forge_worker,
        {
            "probe": "hybrid_probe",
            "decision": "tutor",
            "library": ["Sol Ring", "Counterspell"],
        },
    )
    assert frames_small == [] and res_small["result"]["llm_calls"] == 0
    assert res_small["result"]["hybrid"]["handled_locally"] == 1

    # 2. PlayEffect free-cast offer escalates WITH already-computed sim facts & logs disagreement when LLM != Search
    frames, res = _probe(
        forge_worker,
        {
            "probe": "hybrid_probe",
            "decision": "combat_trigger",
            "seed": 11,
            "battlefield": ["Gandalf, Party Guest", "Island"],
            "hand": ["Lightning Bolt", "Opt"],
            "library": ["Island"] * 5,
            "their_library": ["Forest"] * 5,
            "their_life": 3,
            "their_battlefield": ["Grizzly Bears"],
            "search": {"candidates": 6, "rollouts": 2},
        },
        # Search picks lethal Lightning Bolt; LLM intentionally disagrees and picks Opt!
        pick=lambda f: {"choices": [next(o["index"] for o in f["options"] if "Opt" in o["label"])], "why": "cantrip"},
    )
    r = res["result"]
    assert len(frames) == 1 and r["llm_calls"] == 1
    assert r["hybrid"]["escalation_reasons"].get("play_offer") == 1
    # Verify precomputed sim facts were attached without duplicate rollouts!
    offer_opts = frames[0]["options"]
    bolt_opt = next(o for o in offer_opts if "Lightning Bolt" in o["label"])
    assert bolt_opt["sim"]["win"] == 1.0 and "simulated_win_chance" in bolt_opt
    assert r["hybrid"]["disagreements"] == 1 and len(r["disagreements"]) == 1
    d = r["disagreements"][0]
    assert d["decision"] == "choose_entity" and "Lightning Bolt" in d["search_choice"] and "Opt" in d["llm_choice"]
    assert r["stack"] == ["Opt"]

    # 3. choose_number escalates
    frames, res = _probe(
        forge_worker,
        {"probe": "hybrid_probe", "decision": "number", "min": 0, "max": 20},
        pick=lambda f: {"choices": [7], "why": "X=7"},
    )
    assert len(frames) == 1 and res["result"]["value"] == 7
    assert res["result"]["hybrid"]["escalation_reasons"].get("choose_number") == 1

    # 4. Spell-copy target choices (chooseNewTargetsForCopy) escalate directly on Narset's Reversal copying Lightning Bolt
    frames, res = _probe(
        forge_worker,
        {
            "probe": "hybrid_probe",
            "decision": "cast_and_resolve",
            "battlefield": ["Grizzly Bears"],
            "hand": ["Lightning Bolt", "Narset's Reversal"],
            "cast": ["Lightning Bolt", "Narset's Reversal"],
            "their_battlefield": ["Hill Giant"],
            "their_library": ["Island"] * 5,
            "search": {"candidates": 4, "rollouts": 2},
            "hybrid": {"escalate_margin": 0.0, "high_leverage_swing": 0.0},
        },
        pick=lambda f: {"choices": [next(i for i, o in enumerate(f["options"]) if "Hill Giant" in o["label"])], "why": "retarget copy"},
    )
    r = res["result"]
    assert r["hybrid"]["escalation_reasons"].get("copy_targets", 0) >= 1
    assert any(f["title"].startswith("Choose the targets") for f in frames)


def test_bridge_hybrid_escalates_close_priority_with_precomputed_facts(forge_worker):
    # Force close_margin escalation on priority, verify precomputed sim facts are attached and zero extra rollouts run
    frames, res = _probe(
        forge_worker,
        {
            "probe": "hybrid_probe",
            "decision": "priority",
            "seed": 5,
            "battlefield": ["Mountain", "Forest"],
            "hand": ["Grizzly Bears", "Lightning Bolt", "Forest"],
            "library": ["Forest"] * 5,
            "their_library": ["Forest"] * 5,
            "search": {"candidates": 6, "rollouts": 2},
            "hybrid": {"escalate_margin": 0.50},
        },
        pick=lambda f: {"choices": [next(o["index"] for o in f["options"] if o.get("action") == "pass")], "why": "hold"},
    )
    r = res["result"]
    assert len(frames) == 1 and r["llm_calls"] == 1
    assert r["hybrid"]["escalated"] == 1
    assert any("sim" in o and "simulated_win_chance" in o for o in frames[0]["options"])
    # Search ran once (1 priority_searched), not twice!
    assert r["search"]["priority_searched"] == 1
    assert r["play"] == "pass"


def test_bridge_hybrid_llm_fallback_keeps_search_decision_and_logs_no_disagreement(forge_worker):
    # Force escalation on a clear lethal attack, then return fallback_ai=True from the pilot.
    # Hybrid MUST keep System 1's already-computed search decision (not Forge AI) and record 0 disagreements!
    frames, res = _probe(
        forge_worker,
        {
            "probe": "hybrid_probe",
            "decision": "attack",
            "seed": 11,
            "battlefield": ["Serra Angel"],
            "their_life": 4,
            "library": ["Plains"] * 5,
            "their_library": ["Forest"] * 5,
            "search": {"candidates": 6, "rollouts": 2},
            "hybrid": {"escalate_margin": 1.0},
        },
        pick=lambda f: {"fallback_ai": True, "reason": "simulated api error"},
    )
    r = res["result"]
    assert len(frames) == 1
    assert r["attackers"] == ["Serra Angel -> Opponent"]
    assert r["hybrid"]["disagreements"] == 0 and r["disagreements"] == []
    assert r["hybrid"]["escalated"] == 0
    assert r["hybrid"]["local_reasons"].get("attack_search_after_llm_fallback") == 1


def test_bridge_hybrid_logs_attack_and_block_disagreements(forge_worker):
    # 1. Attack disagreement: Search attacks for lethal; LLM chooses "Don't attack"
    frames, res = _probe(
        forge_worker,
        {
            "probe": "hybrid_probe",
            "decision": "attack",
            "seed": 11,
            "battlefield": ["Serra Angel"],
            "their_life": 4,
            "library": ["Plains"] * 5,
            "their_library": ["Forest"] * 5,
            "search": {"candidates": 6, "rollouts": 2},
            "hybrid": {"escalate_margin": 1.0},
        },
        pick=lambda f: {"choices": [0], "why": "hold back"},
    )
    r = res["result"]
    assert len(frames) == 1 and r["attackers"] == []
    assert r["hybrid"]["disagreements"] == 1 and len(r["disagreements"]) == 1
    assert r["disagreements"][0]["decision"] == "declare_attackers"
    assert r["disagreements"][0]["llm_choice"] == "no attack"

    # 2. Block disagreement: Search blocks to survive lethal; LLM chooses "Don't block" for all creatures
    frames, res = _probe(
        forge_worker,
        {
            "probe": "hybrid_probe",
            "decision": "block",
            "seed": 11,
            "my_life": 5,
            "battlefield": ["Llanowar Elves", "Elvish Mystic"],
            "attackers": ["Grizzly Bears", "Grizzly Bears", "Hill Giant"],
            "library": ["Forest"] * 5,
            "their_library": ["Forest"] * 5,
            "search": {"candidates": 6, "rollouts": 2},
            "hybrid": {"escalate_margin": 1.0},
        },
        pick=lambda f: {
            "choices": [next(o["index"] for o in f["options"] if o["group"] == g["group"] and o["label"] == "Don't block")
                        for g in f["groups"]],
            "why": "no blocks",
        },
    )
    r = res["result"]
    assert len(frames) == 1 and r["blocks"] == []
    assert r["hybrid"]["disagreements"] == 1 and len(r["disagreements"]) == 1
    assert r["disagreements"][0]["decision"] == "declare_blockers"
    assert r["disagreements"][0]["llm_choice"] == "no blocks"


def test_bridge_hybrid_full_4p_commander_game_call_reduction_and_disagreements_jsonl(tmp_path: Path):
    from fcsim.cards import CardDatabase
    from fcsim.forge.runtime import ForgeError, find_java_bin, forge_dir

    try:
        forge_dir()
        find_java_bin("javac")
    except ForgeError as exc:
        pytest.skip(f"no Forge checkout for full game test: {exc}")

    repo_root = Path(__file__).resolve().parent.parent
    decks = [
        repo_root / "decks" / "gandalf" / "current.txt",
        repo_root / "decks" / "lathril" / "current.txt",
        repo_root / "decks" / "miirym" / "current.txt",
        repo_root / "decks" / "wilhelt" / "current.txt",
    ]
    for d in decks:
        if not d.is_file():
            pytest.skip(f"missing deck fixture {d}")

    class _GroupAwareMockRunner:
        backend = "mock"
        model = "mock-group"

        def __init__(self):
            self.budget = Budget(max_calls=5000, max_cost_usd=None)
            self.calls_made = 0

        def ask(self, system: str, prompt: str, *, schema: dict | None = None, tools=None) -> Reply:
            self.calls_made += 1
            assert schema is not None
            props = schema["properties"]
            if "number" in props:
                lo = props["number"]["minimum"]
                data = {"number": lo, "why": "mock"}
                return Reply(data=data, text=json.dumps(data), cost_usd=0.0, seconds=0.001, model=self.model)
            lo = props["choices"]["minItems"]
            if "exactly one option index from each group" in prompt:
                # Pick the first option index under each group header after OPTIONS:
                opts_section = prompt.split("OPTIONS:\n", 1)[-1]
                choices: list[int] = []
                in_group = False
                for line in opts_section.splitlines():
                    if line.startswith("ANSWER:"):
                        break
                    if not line.startswith("  ["):
                        in_group = True
                    elif in_group and line.startswith("  ["):
                        idx = int(line.split("[", 1)[1].split("]", 1)[0])
                        choices.append(idx)
                        in_group = False
                data = {"choices": choices, "why": "mock"}
            else:
                # Parse legal options and avoid picking "Repeat a sequence" / "Tap your untapped mana" so the mock
                # behaves like a real pilot (alternating between first play and passing to trigger genuine disagreements).
                opts_section = prompt.split("OPTIONS:\n", 1)[-1]
                pass_idx: int | None = None
                for line in opts_section.splitlines():
                    if line.startswith("ANSWER:"):
                        break
                    if line.startswith("  [") and "Pass priority" in line:
                        pass_idx = int(line.split("[", 1)[1].split("]", 1)[0])
                        break
                if lo == 1 and pass_idx is not None and (self.calls_made % 2 == 0):
                    data = {"choices": [pass_idx], "why": "mock pass"}
                else:
                    data = {"choices": list(range(lo)), "why": "mock"}
            return Reply(data=data, text=json.dumps(data), cost_usd=0.0, seconds=0.001, model=self.model)

    db = CardDatabase()
    seed = 42
    max_rounds = 6

    # Baseline: full LLM on seat 0 (all decisions go over BridgeProtocol)
    full_summary = play_forge_batch(
        decks,
        db,
        games=1,
        workers=1,
        seed=seed,
        llm_seats="0",
        pilot="llm",
        runner_factory=lambda orig, name: _GroupAwareMockRunner(),
        max_rounds=max_rounds,
        shuffle_seats=False,
        save_logs=False,
        out_root=tmp_path / "full",
        echo=lambda line: None,
    )
    full_calls = full_summary["llm_calls"]
    assert full_calls > 0

    # Hybrid: dual-process Search + selective LLM on seat 0 (same seed, same decks)
    hybrid_summary = play_forge_batch(
        decks,
        db,
        games=1,
        workers=1,
        seed=seed,
        llm_seats="0",
        pilot="hybrid",
        search={"candidates": 6, "rollouts": 2, "decisions": "offers,triggers,blocks"},
        hybrid={"escalate_margin": 0.005, "high_leverage_swing": 0.06},
        runner_factory=lambda orig, name: _GroupAwareMockRunner(),
        max_rounds=max_rounds,
        shuffle_seats=False,
        save_logs=False,
        out_root=tmp_path / "hybrid",
        echo=lambda line: None,
    )
    hybrid_calls = hybrid_summary["llm_calls"]
    hybrid_dir = Path(hybrid_summary["directory"])
    game_dir = hybrid_dir / "games" / "game-001"
    result_json = json.loads((game_dir / "result.json").read_text(encoding="utf-8"))
    disagreements_path = game_dir / "disagreements.jsonl"

    assert result_json.get("error") is None
    assert "hybrid" in result_json
    h = result_json["hybrid"]
    assert {"handled_locally", "escalated", "escalation_reasons", "agreements", "disagreements"} <= set(h)
    assert h["handled_locally"] > 0
    assert disagreements_path.exists()
    for line in disagreements_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            assert rec["search_choice"] != rec["llm_choice"]
            assert {"seat", "decision", "escalation_reason", "search_choice", "llm_choice"} <= set(rec)

    # Verify report aggregation & rendering work with hybrid telemetry
    agg = aggregate_forge([hybrid_dir])
    assert "hybrid" in agg
    rendered = render_report(agg)
    assert "Hybrid telemetry:" in rendered

    # Call reduction: with CRN shuffles and Search v2 pass latches (keeping redundant passes in auto_passes rather
    # than inflating handled_locally), Hybrid should still handle >= 45% of non-trivial decisions locally and cut
    # total LLM calls substantially vs full LLM even in a short 6-round game with mandatory mulligan/tutor/offer pivots.
    reduction = 1.0 - (hybrid_calls / max(1, full_calls))
    print(f"\n[4p Commander live check] full_llm_calls={full_calls}, hybrid_calls={hybrid_calls}, "
          f"reduction={reduction * 100:.1f}%, local_rate={h['local_rate'] * 100:.1f}%, "
          f"handled_locally={h['handled_locally']}, escalated={h['escalated']}, "
          f"reasons={h['escalation_reasons']}, agreements={h['agreements']}, disagreements={h['disagreements']}")
    assert h["local_rate"] >= 0.45, f"Expected >=45% local handling of non-trivial decisions, got {h}"
    assert reduction >= 0.35, f"Expected >=35% LLM call reduction vs full LLM ({full_calls} -> {hybrid_calls}), got {reduction:.1%}"
