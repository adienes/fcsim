"""Forge's questions and what counts as an answer to one.

Every decision Forge sends is a list of legal options the engine enumerated, and every answer is the indices of the options
chosen: `{"choices": [...], "why": ...}`. A frame is `{decision, source, title, description?, options: [{index, label,
...facts}], min, max}` beside the state. Two shapes extend it: a frame of combat, or of the mana sources to tap, lists `groups`
(one per creature or source) and its options name their group, and the answer takes one option from each; a number from a range too wide to list (more than
`MAX_LISTED_NUMBERS` values, in the bridge) has `number_min`/`number_max` and no options, and the answer is `{"number": n}`.
`repeats` lets an index come more than once (at most its `copies` times, when an option stands for that many interchangeable
cards) and `ordered` says the order of the choices is the order they are carried out.
"""

from __future__ import annotations

from collections import Counter

DECISIONS = (
    "mulligan", "mulligan_bottom", "choose_action", "choose_loop", "declare_attackers", "declare_blockers",
    "choose_targets", "choose_modes", "choose_cards", "choose_entity", "confirm", "choose_number", "choose_mana", "choose_payment",
)
_WHY = {"type": "string", "description": "One short sentence."}


def is_number_frame(frame: dict) -> bool:
    return "number_min" in frame


def choice_bounds(frame: dict) -> tuple[int, int]:
    """How many choices the answer takes: one per group where there are groups, else the frame's min and max."""
    if frame.get("groups"):
        n = len(frame["groups"])
        return n, n
    return int(frame.get("min", 1)), int(frame.get("max", 1))


PLAN_MAX_CHARS = 400
_PLAN = {"type": "string", "maxLength": PLAN_MAX_CHARS}

# The answer to any frame, for a backend that is to be sent the same format with each (`AnthropicApiRunner.answer_form`). A
# frame's own bounds stay out of it: strict structured outputs reject `minimum`, `maximum`, `maxItems` and `uniqueItems` with a
# 400, and take `minItems` only as 0 or 1; an `enum` of the legal indices would be a new format whenever the option count
# changed. The prompt states the bounds, the frame's `answer_schema` checks them, and a miss is asked again.
ANSWER_FORM = {
    "type": "object", "additionalProperties": False, "required": ["why"],
    "properties": {
        "why": _WHY,
        "choices": {"type": "array", "items": {"type": "integer"}, "description": "The indices of the options chosen, for a decision that lists options."},
        "name": {"type": "string", "description": "A card's name, where an option chosen says to write one."},
        "number": {"type": "integer", "description": "The number chosen, for a decision that asks for a number."},
        "plan": {"type": "string", "description": "The seat's plan, when it is new or has changed: a sentence or two."},
    },
}


def answer_schema(frame: dict) -> dict:
    """The JSON schema of an answer to this frame: indices into its options, as many as it allows; or a bounded number.
    Either may carry a `plan`, which the seat is shown with its next decisions."""
    if is_number_frame(frame):
        number = {"type": "integer", "minimum": frame["number_min"], "maximum": frame["number_max"]}
        return {"type": "object", "additionalProperties": False, "required": ["number", "why"],
                "properties": {"number": number, "why": _WHY, "plan": _PLAN}}
    lo, hi = choice_bounds(frame)
    n = len(frame.get("options") or [])
    choices: dict = {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": max(0, n - 1)},
                     "minItems": lo, "maxItems": hi}
    if not frame.get("repeats"):
        choices["uniqueItems"] = True
    name = {"name": {"type": "string", "maxLength": 150}} if any(o.get("write") for o in frame.get("options") or []) else {}
    return {"type": "object", "additionalProperties": False, "required": ["choices", "why"],
            "properties": {"choices": choices, **name, "why": _WHY, "plan": _PLAN}}


def check_answer(frame: dict, data: object) -> str | None:
    """Why an answer breaks the frame's rules, or None. The bridge checks the same rules again before acting on it."""
    if not isinstance(data, dict):
        return "the answer is not a JSON object"
    if is_number_frame(frame):
        number = data.get("number")
        if not isinstance(number, int) or isinstance(number, bool):
            return "the answer has no integer `number`"
        if not frame["number_min"] <= number <= frame["number_max"]:
            return f"{number} is outside {frame['number_min']} to {frame['number_max']}"
        return None
    choices = data.get("choices")
    if not isinstance(choices, list) or not all(isinstance(c, int) and not isinstance(c, bool) for c in choices):
        return "the answer has no list of option indices in `choices`"
    options = frame.get("options") or []
    for c in choices:
        if not 0 <= c < len(options):
            return f"choice {c} is not one of the {len(options)} options"
    if not frame.get("repeats") and len(set(choices)) < len(choices):
        return "an option was chosen twice"
    for c, times in Counter(choices).items():
        copies = options[c].get("copies")
        if copies is not None and times > copies:
            return f"option {c} was chosen {times} times and has {copies} copies"
        if options[c].get("write") and not str(data.get("name") or "").strip():
            return f"option {c} needs the card's name in `name`"
    if frame.get("groups"):
        per_group = Counter(options[c].get("group") for c in choices)
        for g in range(len(frame["groups"])):
            if per_group[g] != 1:
                return f"group {g} ({frame['groups'][g].get('label', '')}) needs exactly one choice, got {per_group[g]}"
        return None
    lo, hi = choice_bounds(frame)
    if not lo <= len(choices) <= hi:
        return f"{len(choices)} choices where {lo} to {hi} are allowed"
    if (worth := sum(options[c].get("worth", 0) for c in choices)) < frame.get("least", 0):
        return f"the options chosen add up to {worth} where {frame['least']} or more is needed"
    return None


def chosen_labels(frame: dict, data: dict) -> list[str]:
    """The labels of the options an answer chose (or the number it gave)."""
    if is_number_frame(frame):
        return [str(data.get("number"))]
    options = frame.get("options") or []
    return [f"Another card: {data.get('name')}" if options[c].get("write") else options[c]["label"]
            for c in data.get("choices") or [] if isinstance(c, int) and 0 <= c < len(options)]
