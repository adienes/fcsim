"""Google's Gemini `generateContent` API (`GEMINI_API_KEY`): `responseMimeType` and `responseSchema`, implicit (or optional
TTL-managed explicit `cachedContents`) prefix caching, thinking-budget-safe `maxOutputTokens`, and USD accounting."""

from __future__ import annotations

import http.client
import json
import os
import threading
import time
import urllib.parse
from typing import Any

from .runner import Budget, Reply, RunnerError
from .schemas import extract_json_object, validate_against_schema
from .transport import RETRY_DELAYS, ApiRunner, match_prefix

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash-lite"

# Prices in USD per 1M tokens: (input_per_m, cache_read_per_m, output_per_m).
_GEMINI_PRICES: dict[str, tuple[float, float, float]] = {
    "gemini-2.5-flash-lite": (0.10, 0.01, 0.40),
    "gemini-2.5-flash": (0.30, 0.03, 2.50),
    "gemini-2.5-pro": (1.25, 0.125, 10.0),
    "gemini-2.0-flash-lite": (0.075, 0.01875, 0.30),
    "gemini-2.0-flash": (0.10, 0.025, 0.40),
}

_GEMINI_EFFORT_BUDGETS: dict[str, int] = {
    "none": 0,
    "low": 256,
    "medium": 1024,
    "high": 4096,
    "xhigh": 8192,
    "max": 8192,
}


def gemini_cost_usd(
    model: str,
    *,
    uncached_input_tokens: int,
    cache_read_tokens: int = 0,
    output_tokens: int = 0,
    thinking_tokens: int = 0,
) -> float | None:
    rates = match_prefix(model, _GEMINI_PRICES)
    if rates is None:
        return None
    in_rate, read_rate, out_rate = rates
    return (
        uncached_input_tokens * in_rate
        + cache_read_tokens * read_rate
        + (output_tokens + thinking_tokens) * out_rate
    ) / 1_000_000.0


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


class GeminiApiRunner(ApiRunner):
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
        retry_delays: tuple[float, ...] = RETRY_DELAYS,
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
        return match_prefix(model, _GEMINI_PRICES) is not None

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
