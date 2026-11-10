"""The pilot scenario suite: written positions with one right answer, to measure a pilot in minutes.

A game is thirty to sixty minutes and a comparison is eight seats of it, and what a pilot's model, effort or guide is
worth drowns in the draws. A scenario is one decision: a position on a real table, put to the pilot by the game's own
driver (the system prompt, briefing, questions and tools of a game, see `driver`), played until the turn is over, and
scored with no model from what the table then shows (`checks`). Decisions are noisy, so a run can repeat each
scenario and report how often it passed.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from ..agents import BudgetExceeded, RunnerError, cost_summary
from ..cards import CardDatabase
from ..play import tool_server
from . import driver
from .checks import failed
from .scenario import Position, build, problems
from .scripted import Measured, Recorder, ScriptedPilot, StandIn


def _play(scenario: dict, database: CardDatabase, pilot_for, *, quick=None, generic: str = "", rules=None, out_root: str | Path | None = None,
          stop=None, max_wakes: int = 8, server=None) -> tuple[dict, Measured]:
    """Put the scenario on a table, seat `pilot_for(position)` as its pilot and stand-ins as the others, and play it:
    the outcome, and the pilot with what was asked of it counted. `quick` is the runner a game would put its quick
    questions to (a pod's --triage-model and --triage-effort); without one the pilot's own answers them. The game
    directory the driver writes goes under `out_root`, or is thrown away. `server` is the run's tool server, if it has
    one; without it the driver starts one for this scenario."""
    with tempfile.TemporaryDirectory(prefix="fcsim-pilot-") as scratch:
        position = build(scenario, database)
        pilot = Measured(pilot_for(position), first_only=scenario["decision"] == "opening")
        seats = range(len(position.names))
        runners = [pilot if seat == position.pilot else StandIn() for seat in seats]
        quickly = [Measured(quick, into=pilot) if seat == position.pilot else StandIn() for seat in seats] if quick is not None else None
        outcome = driver.play(position, runners, database, Path(out_root or scratch), quick=quickly, generic=generic, rules=rules,
                              stop=stop(pilot.runner) if stop else lambda: False, max_wakes=max_wakes, server=server)
        return outcome, pilot


def run_scenario(scenario: dict, runner, database: CardDatabase, *, quick=None, generic: str = "", rules=None, out_root: str | Path | None = None,
                 max_wakes: int = 8, server=None) -> dict:
    """Put one scenario to the pilot `runner` and score it."""
    outcome, pilot = _play(scenario, database, lambda position: runner, quick=quick, generic=generic, rules=rules, out_root=out_root,
                           max_wakes=max_wakes, server=server)
    wrong = failed(outcome, scenario["expect"])
    return {"id": scenario["id"], "tier": scenario["tier"], "decision": scenario["decision"], "about": scenario["about"], "passed": not wrong, "failed": wrong,
            "questions": pilot.asked, "tool_calls": outcome["tool_calls"], "errors": outcome["errors"], "forced": outcome["forced"],
            "seconds": round(pilot.seconds, 1), "estimated_cost_usd": round(pilot.cost, 4), "facts": outcome["facts"], "said": outcome["said"]}


def lines_of(scenario: dict) -> tuple[str, ...]:
    """The lines a scenario can be played by with no model: "right", "wrong", and "plan" where it says its right line
    can be made as one `plan` call (`as_plan`)."""
    return ("right", "wrong", *(("plan",) if scenario.get("as_plan") else ()))


def _line(scenario: dict, which: str) -> dict:
    """A written line. "plan" is the right line as a pilot that plans would make it: its steps, in order, as one `plan` call."""
    if which != "plan":
        return scenario["lines"][which]
    right = scenario["lines"]["right"]
    return {**right, "steps": [["plan", {"steps": [{"tool": tool, "args": rest[0] if rest else {}} for tool, *rest in right["steps"]]}]]}


def run_line(scenario: dict, which: str, database: CardDatabase, *, server=None) -> dict:
    """Play one of a scenario's written lines (see `lines_of`) in the pilot's seat, with no model, and score it.
    `refused` is what the table would not take of it, or what it names that was not there, and `unplayed` the steps it
    never came to: a line as written has neither."""
    def scripted(position: Position) -> ScriptedPilot:
        return ScriptedPilot(_line(scenario, which), position.table, position.pilot)
    outcome, pilot = _play(scenario, database, scripted, server=server)
    wrong = failed(outcome, scenario["expect"])
    return {"id": scenario["id"], "line": which, "passed": not wrong, "failed": wrong, "refused": pilot.runner.refused, "unplayed": pilot.runner.steps,
            "tool_calls": outcome["tool_calls"], "facts": outcome["facts"]}


def check_written(scenarios: list[dict], database: CardDatabase) -> list[dict]:
    """Every scenario as it is written, with no model: what is wrong with its position (`problems`), and whether its right
    line passes its checks, by hand and as one plan where it can be planned, and its wrong line fails them. A scenario
    whose wrong line passes measures nothing."""
    found = []
    with tool_server() as server:  # one tool server for them all
        for scenario in scenarios:
            wrong = [f"position: {problem}" for problem in problems(scenario, database)]
            for which in lines_of(scenario) if not wrong else ():
                line = run_line(scenario, which, database, server=server)
                wrong += [f"the {which} line: " + ("" if r["code"] == "not_there" else f"the table refused `{r['tool']}`: ") + r["message"] for r in line["refused"]]
                wrong += [f"the {which} line: {len(line['unplayed'])} step(s) were never played"] if line["unplayed"] else []
                if line["passed"] != (which != "wrong"):
                    wrong.append("the wrong line passes every check" if which == "wrong" else f"the {which} line fails: " + "; ".join(line["failed"]))
            found.append({"id": scenario["id"], "tier": scenario["tier"], "problems": wrong})
    return found


def show(scenario: dict, database: CardDatabase, *, generic: str = "", rules=None, manual: bool = False, server=None) -> str:
    """Exactly what the pilot is shown, in the order it is shown it: the system prompt, then each question or session
    up to and including the first in which it could act. Made by the driver, for a pilot that only writes it down;
    where the decision is whether to respond, it says it would, so that the session a yes opens is shown too. With
    `manual`, the tools of a session are given as the server describes them, which is the pilot's manual for them."""
    _, pilot = _play(scenario, database, lambda position: Recorder(agree=scenario["decision"] == "respond"), generic=generic, rules=rules, stop=lambda recorder: lambda: recorder.woken,
                     server=server)
    shown = pilot.runner.shown
    parts = [f"SCENARIO {scenario['id']} ({scenario['tier']}, {scenario['decision']}): {scenario['about']}", "",
             "=== SYSTEM PROMPT (opens every session of this seat)", shown[0]["system"] if shown else "(the pilot was never asked anything)"]
    for number, asked in enumerate(shown, 1):
        form = "a session with tools: " + ", ".join(asked["tools"]) if asked["tools"] is not None else \
            "one question, no tools; the answer is " + ", ".join((asked["schema"] or {}).get("properties", {}))
        parts += ["", f"=== {number}. {form}", asked["prompt"]]
        if manual and asked["manual"]:
            parts += ["", f"=== {number}. the tools of that session, as the server describes them", *(json.dumps(tool, ensure_ascii=False) for tool in asked["manual"])]
    return "\n".join(parts)


def run_suite(scenarios: list[dict], runner, database: CardDatabase, *, quick=None, repeat: int = 1, generic: str = "", rules=None,
              out_root: str | Path | None = None, progress=None) -> dict:
    """Every scenario `repeat` times. A run that reaches its limit stops there and says so; a scenario the model could
    not be asked is an error, and is in no rate."""
    results, stopped = [], None
    with tool_server() as server:  # one tool server for the run
        for scenario in scenarios:
            runs = []
            for number in range(repeat):
                try:  # a game directory is named by the second it was made in: each run of a scenario gets a place of its own
                    runs.append(run_scenario(scenario, runner, database, quick=quick, generic=generic, rules=rules, server=server,
                                             out_root=Path(out_root) / f"run-{number + 1}" if out_root else None))
                except BudgetExceeded as stop:
                    stopped = str(stop)
                    break
                except RunnerError as error:
                    runs.append({"error": str(error)})
            done = [r for r in runs if "error" not in r]
            result = {"id": scenario["id"], "tier": scenario["tier"], "decision": scenario["decision"], "about": scenario["about"],
                      "runs": len(done), "passes": sum(r["passed"] for r in done), "errors": [r["error"] for r in runs if "error" in r],
                      "failed": sorted({f for r in done for f in r["failed"]}),
                      "tool_calls": round(sum(r["tool_calls"] for r in done) / len(done), 1) if done else None,
                      "seconds": round(sum(r["seconds"] for r in done) / len(done), 1) if done else None, "detail": runs}
            if runs:
                results.append(result)
                if progress:
                    progress(result)
            if stopped:
                break
    scored = [r for r in results if r["runs"]]
    tiers = {tier: {"runs": sum(r["runs"] for r in scored if r["tier"] == tier), "passes": sum(r["passes"] for r in scored if r["tier"] == tier)}
             for tier in dict.fromkeys(r["tier"] for r in scored)}
    detail = [d for r in scored for d in r["detail"] if "error" not in d]
    summary = {"model": runner.model, "backend": getattr(runner, "backend", "custom"), "effort": getattr(runner, "effort", None),
               "quick": {"model": quick.model, "effort": getattr(quick, "effort", None)} if quick is not None else None, "repeat": repeat,
               "scenarios": len(scored), "runs": len(detail), "passes": sum(r["passes"] for r in scored), "tiers": tiers,
               "scenarios_always_passed": sum(1 for r in scored if r["passes"] == r["runs"]),
               "tool_calls": sum(d["tool_calls"] for d in detail), "seconds": round(sum(d["seconds"] for d in detail), 1),
               "stopped": stopped, "budget": runner.budget.to_dict()}
    return {"summary": summary, "results": results}


def render(report: dict) -> str:
    lines = []
    for r in report["results"]:
        if not r["runs"]:
            lines.append(f"  ERR   {r['tier']:<13}{r['id']:<30}{'; '.join(r['errors'])[:200]}")
            continue
        verdict = ("pass" if r["passes"] == r["runs"] else "FAIL") if r["runs"] == 1 else f"{r['passes']}/{r['runs']}"
        lines.append(f"  {verdict:<6}{r['tier']:<13}{r['id']:<30}{r['tool_calls']:>5g} calls {r['seconds']:>6.1f}s  {r['about']}")
        lines += [f"          failed: {f}" for f in r["failed"]]
        lines += [f"          error: {e[:200]}" for e in r["errors"]]
    s = report["summary"]
    if s is None:
        return "\n".join(lines)
    rate = f"{s['passes']} of {s['runs']} runs passed" if s["repeat"] > 1 else f"{s['passes']} of {s['scenarios']} scenarios passed"
    quick = f"; quick questions to {s['quick']['model']}" + (f" at {s['quick']['effort']}" if s["quick"]["effort"] else "") if s.get("quick") else ""
    lines += ["", f"{s['model']}" + (f" ({s['effort']} effort{quick})" if s["effort"] or quick else "") + f": {rate}"
              + (f"; {s['scenarios_always_passed']} of {s['scenarios']} scenarios passed every time" if s["repeat"] > 1 else "") + ".",
              "  by tier: " + ", ".join(f"{tier} {t['passes']}/{t['runs']}" for tier, t in s["tiers"].items()),
              f"  {s['tool_calls']} tool calls, {s['seconds']:.0f}s of model time; {s['budget']['calls']} model calls, {cost_summary(s['budget'])}."]
    if s["repeat"] == 1:
        lines.append("  One run of each: a decision is noisy, and --repeat says how often each is got right.")
    if s["stopped"]:
        lines.append(f"  STOPPED EARLY: {s['stopped']}")
    return "\n".join(lines)
