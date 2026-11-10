"""The seats of a scenario that are not a model: the other players, a pilot that plays a written line, and one that
only writes down what it is shown.

All three stand where a runner stands, so the driver asks them exactly as it asks a model. A question without tools is
told apart by the answer it wants (the schema's keys), as the driver's own tests tell them apart.

A written line, as a scenario gives it under `lines`:

    {"answers": {"keep": false, "respond": true, "act": true},     what it says to a question without tools
     "steps": [["cast", {"card": "@Lightning Bolt", "payment": {"tap": ["@Mountain"]}, "targets": [{"seat": 1}]}], ...]}

Steps are tool calls, made in order through the same MCP server a model's calls go through, whenever the line is woken
with tools; "@Card Name" is the pilot's handle for that card, "$Card Name" the stack item of that name, "!words" its
waiting trigger whose text has those words and "?" the question waiting for it, each read from its own view as the call
is made. A step may be a `plan`, whose own steps are then all read from the view as it stood
before the first of them. A step the table refuses ends the line there, and so does one that names a card, a stack item,
a trigger or a question that is not there (`NotThere`); a plan that stops short counts as refused. When the steps run
out it stops, and the driver does for it what it does for a model that stopped with the table still waiting.
"""

from __future__ import annotations

import json
import urllib.request

from ..agents import Budget, Reply
from ..table import ScriptedRunner, ScriptError, Table


class NotThere(ValueError):
    """A written line names something its player cannot see as the step is made: the line is wrong, or the table has changed under it."""


def _call(tools, method: str, params: dict, call_id: str = "1") -> dict:
    """One request to the MCP server a session was given, as a model's client would make it."""
    request = urllib.request.Request(tools.url, data=json.dumps({"jsonrpc": "2.0", "id": call_id, "method": method, "params": params}).encode(),
                                     headers={**tools.headers, "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())["result"]


def _wants(schema: dict | None) -> str:
    keys = (schema or {}).get("properties", {})
    return next((key for key in ("keep", "triggers", "reply", "act", "respond") if key in keys), "")


def _answer(schema: dict | None, said: dict) -> dict:
    """An answer in the form a tool-less question asks for; `said` is what this seat says, the rest is silence."""
    return {"keep": {"keep": said.get("keep", True), "bottom": [], "why": "scripted"}, "triggers": {"triggers": []}, "reply": {"reply": ""},
            "act": {"act": said.get("act", False), "why": "scripted"},
            "respond": {"respond": said.get("respond", False), "ask_again": False, "why": "scripted"}}.get(_wants(schema), {})


class StandIn:
    """Another player at the table: keeps its hand, responds to nothing, says nothing. The suite never wakes it with
    tools; what it does with the pen is the scenario's to say (`driver.play`)."""
    backend, model, effort = "scripted", "stand-in", None

    def __init__(self) -> None:
        self.budget = Budget(max_calls=10 ** 9, max_cost_usd=None)

    def ask(self, system: str, prompt: str, *, schema: dict | None = None, tools=None) -> Reply:
        return Reply(data=_answer(schema, {}), text="", cost_usd=0.0, model=self.model)


class ScriptedPilot:
    """Plays a written line where the model would play."""
    backend, model, effort = "scripted", "scripted", None

    def __init__(self, line: dict, table: Table, seat: int):
        self.answers, self.steps = dict(line.get("answers", {})), [list(step) for step in line.get("steps", [])]
        self.table, self.seat, self.budget, self.refused = table, seat, Budget(max_calls=10 ** 9, max_cost_usd=None), []

    def _fill(self, value):
        if isinstance(value, dict):
            return {key: self._fill(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._fill(item) for item in value]
        if not isinstance(value, str) or value[:1] not in ("@", "$", "!", "?"):
            return value
        name = self.table.game.seats[self.seat].name
        if value[:1] in ("@", "$"):
            try:
                return ScriptedRunner(self.table).handle(self.seat, value)
            except ScriptError:
                raise NotThere(f"The written line names {value!r}, and {name} can see nothing of that name.") from None
        view = self.table.view(self.seat)
        waiting = [t["handle"] for t in view["waiting_triggers"] if t["seat"] == self.seat and value[1:] in t["text"]] if value[:1] == "!" else \
            [q["handle"] for q in view["questions"] if q["waiting"][:1] == [self.seat]]
        if not waiting:
            raise NotThere(f"The written line names {value!r}, and nothing of that kind is waiting for {name}.")
        return waiting[0]

    def ask(self, system: str, prompt: str, *, schema: dict | None = None, tools=None) -> Reply:
        if tools is None:
            return Reply(data=_answer(schema, self.answers), text="", cost_usd=0.0, model=self.model)
        made = 0
        while self.steps:
            tool, *rest = self.steps.pop(0)
            try:
                arguments = self._fill(rest[0] if rest else {})
            except NotThere as missing:  # the line ends here, as at a refusal: whoever checks the scenario is told, and the next scenario is still played
                self.refused.append({"tool": tool, "code": "not_there", "message": str(missing)})
                self.steps.clear()
                break
            made += 1
            answer = _call(tools, "tools/call", {"name": tool, "arguments": arguments}, f"{id(self)}-{len(self.steps)}")
            result = json.loads(answer["content"][0]["text"])
            if "error" in result:
                self.refused.append({"tool": tool, **result["error"]})
                self.steps.clear()
            elif (result.get("plan") or {}).get("stopped"):  # a plan is written to be made whole: one that stopped short was not
                self.refused.append({"tool": tool, "code": "plan_stopped", "message": result["plan"]["stopped"]})
            if "error" in result or "wake" in result:
                break
        return Reply(data=None, text=f"Played {made} step(s) of a written line.", cost_usd=0.0, model=self.model)


class Recorder:
    """Writes down what a pilot is shown and decides nothing. With `agree` it says yes to "do you respond" and "do you
    act", so that the session a yes leads to is shown as well; it does not act in it."""
    backend, model, effort = "scripted", "recorder", None

    def __init__(self, *, agree: bool = False) -> None:
        self.budget, self.shown, self.woken, self.agree = Budget(max_calls=10 ** 9, max_cost_usd=None), [], False, agree

    def ask(self, system: str, prompt: str, *, schema: dict | None = None, tools=None) -> Reply:
        served = _call(tools, "tools/list", {})["tools"] if tools is not None else None   # the tools as the server describes them to this seat
        self.shown.append({"system": system, "prompt": prompt, "schema": schema, "tools": list(tools.allowed_tools) if tools is not None else None,
                           "manual": [t for t in served if t["name"] in tools.allowed_tools] if served is not None else None})
        self.woken = self.woken or tools is not None or _wants(schema) == "keep"
        return Reply(data=_answer(schema, {"respond": self.agree, "act": self.agree}) if tools is None else None, text="", cost_usd=0.0, model=self.model)


class Measured:
    """A pilot's runner, with what the scenario asked of it counted: questions, seconds, estimated cost (`into` another's
    count as well, for the runner that answers the same pilot's quick questions). With `first_only`,
    for an opening hand, only the first question reaches it: a mulligan deals seven cards nobody wrote a check for, and
    the stand-in keeps them."""

    def __init__(self, runner, *, first_only: bool = False, into: Measured | None = None):
        self.runner, self.first_only, self.asked, self.seconds, self.cost, self.into = runner, first_only, 0, 0.0, 0.0, into
        self.backend, self.model, self.effort, self.budget = getattr(runner, "backend", "custom"), runner.model, getattr(runner, "effort", None), runner.budget

    def ask(self, system: str, prompt: str, *, schema: dict | None = None, tools=None) -> Reply:
        if self.first_only and self.asked:
            return Reply(data=_answer(schema, {}), text="", cost_usd=0.0, model="stand-in")
        reply = self.runner.ask(system, prompt, schema=schema, tools=tools)
        for count in (self, self.into) if self.into is not None else (self,):
            count.asked, count.seconds, count.cost = count.asked + 1, count.seconds + reply.seconds, count.cost + (reply.cost_usd or 0.0)
        return reply
