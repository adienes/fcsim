"""The shape of an answer: found in a reply's text, held to its schema, and the schema as the backends take it."""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S | re.I)


def extract_json_object(text: str) -> dict | None:
    """The JSON object in a reply: the whole of it, what a markdown fence holds, or from the first brace to the last."""
    raw = (text or "").strip()
    fenced = _FENCE_RE.search(raw)
    for candidate in (raw, fenced[1] if fenced else "", raw[raw.find("{"):raw.rfind("}") + 1]):
        try:
            found = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(found, dict):
            return found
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


def strict_schema(schema: dict) -> dict:
    """The schema as OpenAI's strict structured outputs take it: every property required, an optional one nullable, and without
    `uniqueItems`, which they refuse (docs: Structured outputs, "Supported schemas"). The schema given stays what the answer is
    held to, once `strip_optional_nulls` has undone this."""
    result = {key: value for key, value in schema.items() if key != "uniqueItems"}
    if "properties" in schema:
        required = schema.get("required", [])
        result["properties"] = {
            key: strict_schema(value) if key in required else {"anyOf": [strict_schema(value), {"type": "null"}]}
            for key, value in schema["properties"].items()
        }
        result["required"] = list(schema["properties"])
        result["additionalProperties"] = False
    if "items" in schema:
        result["items"] = strict_schema(schema["items"])
    for keyword in ("anyOf", "oneOf", "allOf"):
        if keyword in schema:
            result[keyword] = [strict_schema(value) for value in schema[keyword]]
    return result


def strip_optional_nulls(value, schema: dict):
    if isinstance(value, dict) and "properties" in schema:
        properties, required = schema["properties"], schema.get("required", [])
        return {key: strip_optional_nulls(item, properties.get(key, {})) for key, item in value.items()
                if not (key in properties and key not in required and item is None)}
    if isinstance(value, list):
        return [strip_optional_nulls(item, schema.get("items", {})) for item in value]
    return value
