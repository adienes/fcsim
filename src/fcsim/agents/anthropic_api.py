"""Anthropic's Messages API (`ANTHROPIC_API_KEY`): `cache_control: {"type": "ephemeral"}` on the system prompt, structured
outputs in one format for every question of a kind (`answer_form`, which preserves the prompt cache), every reply checked against
its own question's schema, and exact token, cache and USD accounting."""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from .runner import Budget, Reply, RunnerError, checked_effort
from .schemas import compact_schema_instruction, extract_json_object, validate_against_schema
from .transport import RETRY_DELAYS, ApiRunner

# The cheapest current model: this backend is billed by the token, and the owner's own API batches run Haiku 5.5. Haiku 4.5,
# the old default, rejects the `effort` the pod sends by default.
DEFAULT_ANTHROPIC_MODEL = "claude-haiku-5-5"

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


class AnthropicApiRunner(ApiRunner):
    """Direct Anthropic Messages API runner: the system prompt cached, the answer's shape held by structured outputs
    (`output_config.format`), effort sent as `output_config.effort`, and every reply's tokens priced. Thinking is left at the
    model's default: adaptive and always on for current models.

    `answer_form`: one schema wide enough for every answer this runner will be asked for, sent with each question in the place
    of its own, as it stands. Another format is another prompt cache (docs: "changing `output_config.format` invalidates the
    prompt cache"), and the cached system prompt is most of each request. A reply is still held to its question's own schema."""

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
        retry_delays: tuple[float, ...] = RETRY_DELAYS,
        sleep=time.sleep,
        answer_form: dict | None = None,
    ):
        resolved_key = api_key if api_key is not None else os.environ.get("ANTHROPIC_API_KEY", "")
        if not resolved_key:
            raise RunnerError("ANTHROPIC_API_KEY is not set; required for `--backend anthropic-api`.")
        self._api_key, self.answer_form = resolved_key, answer_form
        resolved_base = base_url or os.environ.get("FCSIM_ANTHROPIC_BASE") or "https://api.anthropic.com"
        super().__init__(
            base_url=resolved_base,
            model=model or DEFAULT_ANTHROPIC_MODEL,
            effort=checked_effort(self.backend, effort),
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
        sent = None if schema is None else self.answer_form or _strict_form(schema)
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
        if self.answer_form and data is not None:
            # The form is every question's answer at once: judge this one on its own keys, whatever else it filled in.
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
