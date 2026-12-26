"""OpenAI-compatible `/v1/chat/completions` (`FCSIM_API_BASE`, and `FCSIM_API_KEY` where one is needed): a local `llama-server`,
MLX or vLLM at $0, or a hosted endpoint."""

from __future__ import annotations

import os
import re
import time
import urllib.parse
from typing import Any

from .runner import Budget, Reply
from .schemas import compact_schema_instruction, extract_json_object, strict_schema, strip_optional_nulls, validate_against_schema
from .transport import RETRY_DELAYS, ApiRunner, match_prefix

DEFAULT_OPENAI_COMPAT_BASE = "http://127.0.0.1:8080/v1"
DEFAULT_OPENAI_COMPAT_MODEL = "local"

# Known hosted OpenAI-compatible prices in USD per 1M tokens: (input_per_m, cache_read_per_m, output_per_m).
_OPENAI_PRICES: dict[str, tuple[float, float, float]] = {
    "gpt-4.1-nano": (0.10, 0.025, 0.40),
    "gpt-4.1-mini": (0.40, 0.10, 1.60),
    "gpt-4.1": (2.00, 0.50, 8.00),
    "gpt-4o-mini": (0.15, 0.075, 0.60),
    "gpt-4o": (2.50, 1.25, 10.00),
}

_REASONING_OPENAI_RE = re.compile(r"^(o[134](?:\b|-)|gpt-5(?:\b|-))", re.I)
_VERSION_SEGMENT_RE = re.compile(r"/v\d+(?:alpha|beta)?(?:/|$)", re.I)


def _is_local_host(host: str | None) -> bool:
    if not host:
        return False
    low = host.lower().strip("[]")
    return low in ("localhost", "127.0.0.1", "::1", "0.0.0.0")


class OpenAiCompatRunner(ApiRunner):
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
        retry_delays: tuple[float, ...] = RETRY_DELAYS,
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
                        "schema": strict_schema(schema),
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

        # A server that knows no `json_schema`, or not all of this one: the schema goes in words instead.
        if status == 400 and use_schema:
            low_raw = raw.decode("utf-8", errors="replace").lower()
            if "schema" in low_raw or "response_format" in low_raw:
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
            rates = match_prefix(model_used, _OPENAI_PRICES)
            if rates is not None:
                in_rate, read_rate, out_rate = rates
                cost = (uncached_in * in_rate + cache_read * read_rate + out_tok * out_rate) / 1_000_000.0
            else:
                cost = None

        choices = body.get("choices") or []
        msg_obj = (choices[0].get("message") or {}) if choices else {}
        text = str(msg_obj.get("content") or "").strip()
        data = strip_optional_nulls(extract_json_object(text), schema) if schema is not None else None
        validation_err: str | None = None
        if schema is not None:
            err = validate_against_schema(data, schema)
            if err is not None:
                validation_err = f"openai-compat did not match schema ({err}): {text[:300]}"

        return Reply(data=data, text=text, cost_usd=cost, model=model_used, tokens=tokens), validation_err
