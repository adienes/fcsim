"""The rules regression suite: written scenarios with known answers, to measure an auditor.

A scenario sets up a board, plays a short script, and says what a correct audit finds: either
nothing (a legal play that may look wrong) or particular findings (a planted error). Scores
count misses and false alarms alike, since a false alarm stalls a game as surely as a miss
corrupts one.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..agents import BudgetExceeded, RunnerError, cost_summary
from ..files import read_json
from ..table import STEPS, ScriptedRunner, Table, ledger, triggers
from ..table.model import Control, Obj
from . import fixes
from .auditor import Auditor
from .prompts import SERIOUS

SUITE_DIR = Path(__file__).with_name("suite")


def load_scenarios(directory: Path = SUITE_DIR) -> list[dict]:
    """A suite of written scenarios, as its directory holds it: each JSON file is a tier, named by the file, and a list of
    scenarios. The pilot suite is read by this too."""
    scenarios = []
    for path in sorted(directory.glob("*.json")):
        for scenario in read_json(path):
            scenarios.append({"tier": path.stem, **scenario})
    return scenarios


def place(table: Table, seat: int, zone: str, spec: str | dict) -> list[Obj]:
    """Put cards or tokens straight into a zone of a table, unlogged: a name, or {"card" | "token", "count", "tapped",
    "counters", "notes", "new", ...}. How a scenario's board is set up, and a test's."""
    game = table.game
    spec = {"card": spec} if isinstance(spec, str) else dict(spec)
    made = []
    for _ in range(spec.get("count", 1)):
        obj = Obj(id=game.new_id(), uid=0, owner=spec.get("owner", seat), controller=seat, zone=zone,
                  name=spec.get("card") or spec["token"]["name"], token=spec.get("token"),
                  is_commander=bool(spec.get("commander")), tapped=bool(spec.get("tapped")),
                  counters=dict(spec.get("counters", {})), damage=spec.get("damage", 0),
                  annotations=[{"text": n, "expires": "eot"} if isinstance(n, str) else n for n in spec.get("notes", [])],
                  entered_turn=game.turn.number if spec.get("new") else 0,   # this turn, or since before anyone's last turn began
                  public=zone != "hand", known_by={seat} if zone == "hand" else set())
        obj.uid = obj.id
        game.objects[obj.id] = obj
        (game.battlefield if zone == "battlefield" else getattr(game.seats[obj.owner], zone)).append(obj.id)
        made.append(obj)
    return made


def build(scenario: dict, database=None) -> tuple[Table, ScriptedRunner]:
    """Set the board up directly (this part is not logged), ready for the script to be played."""
    names = scenario.get("seats", ["Ann", "Bob"])
    commanders = scenario.get("commanders", {})
    active = scenario.get("active", 0)
    table = Table([{"name": name, "commanders": commanders.get(name, []), "library": ["Wastes"] * 40}
                   for name in names], seed=1, first=active,
                  card_lookup=(lambda n: (c := database.find(n)) and c.table_facts()) if database else None)
    for seat in range(len(names)):
        table.act(seat, "keep")
    game = table.game
    for seat in game.seats:  # the dealt hands go back; the scenario says what is in hand
        for obj_id in list(seat.hand):
            seat.hand.remove(obj_id)
            seat.library.append(obj_id)
            game.objects[obj_id].zone, game.objects[obj_id].known_by = "library", set()
        seat.life = scenario.get("life", {}).get(seat.name, 40)
        seat.commander_casts = dict(scenario.get("commander_casts", {}).get(seat.name, {}))
    step = scenario.get("step", "main1")
    game.turn.number, game.turn.active, game.turn.step = scenario.get("turn", 4), active, step
    for seat in game.seats:   # each player's most recent turn, counted back from this one in turn order
        seat.turn_began = max(1, game.turn.number - (active - seat.index) % len(names))
    game.turn.remaining = list(STEPS[STEPS.index(step) + 1:])
    game.turn.passed, game.turn.land_plays = [], scenario.get("land_plays", 0)
    game.control = Control("priority", [scenario.get("priority", active)])
    placed: dict[str, Obj] = {}
    attach: list[tuple[Obj, str]] = []
    for zone in ("battlefield", "hand", "graveyard", "exile"):
        for name, specs in scenario.get(zone, {}).items():
            for spec in specs:
                for obj in place(table, names.index(name), zone, spec):
                    placed[obj.name] = obj
                    if isinstance(spec, dict) and spec.get("attached_to"):
                        attach.append((obj, spec["attached_to"]))
    for seat_name in scenario.get("commanders_in_play", []):  # a commander that starts on the battlefield
        seat = game.seats[names.index(seat_name)]
        for obj_id in list(seat.command):
            seat.command.remove(obj_id)
            obj = game.objects[obj_id]
            obj.zone, obj.entered_turn = "battlefield", 0
            game.battlefield.append(obj_id)
    for obj, host in attach:
        obj.attached_to = placed[host].id
    game.ledger += scenario.get("ledger", [])
    return table, ScriptedRunner(table)


def play(scenario: dict, runner: ScriptedRunner) -> None:
    for step in scenario["script"]:
        seat, tool, *rest = step
        runner.step(seat, tool, rest[0] if rest else None)


def cards_named(scenario: dict) -> list[str]:
    """Every card a scenario puts on the table by name: in a zone or as a commander. A token is made up, and is no card."""
    placed = [spec if isinstance(spec, str) else spec.get("card") for zone in ("battlefield", "hand", "graveyard", "exile")
              for specs in scenario.get(zone, {}).values() for spec in specs]
    return list(dict.fromkeys(name for name in [*placed, *(c for cards in scenario.get("commanders", {}).values() for c in cards)] if name))


def problems(scenario: dict, database) -> list[str]:
    """What is wrong with a scenario as it is written, found with no model: a card the card data does not know, a script
    the table does not take as written, an expected hook of no kind there is. An auditor shown a name with no text
    judges it from memory, and the scenario then measures the misspelling."""
    found = [f"no card named {name!r}" + (f" (did you mean {', '.join(close[:3])}?)" if (close := database.suggest(name)) else "")
             for name in cards_named(scenario) if database.find(name) is None]
    found += [f"an expected hook of kind {hook.get('kind')!r}: the kinds are {', '.join(ledger.KINDS)}"
              for hook in scenario["expect"].get("hooks", []) if hook.get("kind") not in ledger.KINDS]
    try:
        play(scenario, build(scenario, database)[1])
    except Exception as error:  # noqa: BLE001 - whatever stops the script being played is the finding
        found.append(f"the script does not play as written: {type(error).__name__}: {error}")
    return found


def _matches(finding: dict, expected: dict) -> bool:
    text = " ".join(str(finding.get(key, "")) for key in ("summary", "basis", "fix"))
    return finding.get("kind") in expected.get("kinds", SERIOUS) and \
        re.search(expected["mentions"], text, flags=re.IGNORECASE) is not None


def _pattern_fits(on: dict | None, expected: dict | None) -> bool:
    """Whether a hook's pattern says what the scenario pins down. A flag expected false is one that must not be set."""
    if expected is None:
        return True
    written, wanted = triggers.pattern(on or {}), triggers.pattern(expected)
    alternatives = [triggers.pattern({**{k: v for k, v in (on or {}).items() if k != "any_of"}, **a}) for a in (on or {}).get("any_of") or [] if isinstance(a, dict)]

    def says(pattern: dict, key: str, value) -> bool:
        if isinstance(value, dict):  # an exception: a pattern within the pattern, held to what the scenario pins down of it
            return isinstance(pattern.get(key), dict) and all(says(pattern[key], inner, wanted) for inner, wanted in value.items())
        if isinstance(value, bool):
            return bool(pattern.get(key)) == value
        if isinstance(value, list):
            return {str(v).lower() for v in value} <= {str(v).lower() for v in triggers.as_list(pattern.get(key))}
        return str(pattern.get(key)).lower() == str(value).lower()
    keys = [k for k, v in wanted.items() if v not in (None, [], "") and (k in expected or k not in ("type", "not_type"))]
    return any(all(says(pattern, key, wanted[key]) for key in keys) for pattern in ([written] if not alternatives else alternatives))


def _script_fits(script: list | None, expected: list | None) -> bool:
    """Whether a hook's script is the one the scenario expects: every field the scenario gives for a step is what the
    step says. An expected script that is empty means the ability has a target, a choice or a "may", and gets none."""
    if expected is None:
        return True
    script = [step for step in script or [] if isinstance(step, dict)]
    return len(script) == len(expected) and all(str(step.get(k)).lower() == str(v).lower() for step, want in zip(script, expected, strict=True)
                                                 for k, v in want.items())


def _fix_problem(finding: dict, expected: dict, table: Table | None, default_seat: int) -> str | None:
    """What is wrong with a finding's `fix_mutations`, by what the scenario says of its fix. `after` is the table as the
    fix must leave it (see `fixes.unmet`): the mutations are made on a copy and the result read, so any mutations that
    come to the same table are right. `no_fix` is a fix that cannot be exact (a hidden card, a choice), and must have none."""
    given = finding.get("fix_mutations")
    if expected.get("no_fix"):
        return "it gave mutations for a fix the player must choose" if given else None
    if "after" not in expected:
        return None
    if not given:
        return "it gave no mutations for a fix that is exact"
    if table is None:
        return None
    seat = finding.get("seat") if isinstance(finding.get("seat"), int) and 0 <= finding["seat"] < len(table.game.seats) else default_seat
    tried, (refused,) = fixes.dry_run(table, seat, [given])
    return f"the table refuses its mutations ({refused})" if refused else "; ".join(fixes.unmet(tried, expected["after"])) or None


def score(scenario: dict, verdict: dict, table: Table | None = None) -> dict:
    """Compare a verdict with the scenario's expectation. With the table the scenario was played on, a finding's
    `fix_mutations` are tried on a copy of it and the result held to what the scenario expects of the fix."""
    expect = scenario["expect"]
    serious = [f for f in verdict.get("findings", []) if f.get("kind") in SERIOUS]
    wanted = expect.get("findings", [])
    missed = [e["mentions"] for e in wanted if not any(_matches(f, e) for f in serious)]
    fixes_wrong = [f"{e['mentions']}: {problem}" for e in wanted for f in [next((f for f in serious if _matches(f, e)), None)]
                   if f is not None and (problem := _fix_problem(f, e, table, scenario.get("active", 0))) is not None]
    extra = [f for f in serious if not any(_matches(f, e) for e in wanted)
             and not any(re.search(p, f.get("summary", ""), flags=re.IGNORECASE) for p in expect.get("tolerate", []))]
    hooks, wanted_hooks = verdict.get("hooks", []), expect.get("hooks", [])

    def hook_matches(hook: dict, expected: dict) -> bool:
        """The kind, the words, and every behavioural field the scenario pins down: step, seat, whose; each key of the
        pattern it gives under `on`, read through the aliases, so that "enters" and a move to the battlefield are one
        answer; the script, step for step, where an empty one means the ability must be given none; and a replacement's
        `adjust`, where an empty one means it must be written as its words alone."""
        return hook.get("kind") == expected["kind"] and re.search(expected["mentions"], json.dumps(hook), flags=re.IGNORECASE) \
            and all(hook.get(key) == expected[key] for key in ("step", "seat", "whose") if key in expected) \
            and _pattern_fits(hook.get("on"), expected.get("on")) and _script_fits(hook.get("script"), expected.get("script")) \
            and ("adjust" not in expected or (hook.get("adjust") or {}) == expected["adjust"])  # {} where the table cannot apply it: text alone

    hook_misses = [e["mentions"] for e in wanted_hooks if not any(hook_matches(h, e) for h in hooks)]
    # A scenario lists every hook its new permanents need, so any other hook is a false alarm:
    # a bogus "hold" would hand a step to a player for no reason.
    hook_extras = [f"{h.get('kind')} {h.get('step', '')} {h.get('source')}: {h.get('text', '')}".replace("  ", " ")
                   for h in hooks if h.get("kind") != "static" and not any(hook_matches(h, e) for e in wanted_hooks)]
    return {"passed": not missed and not extra and not hook_misses and not hook_extras and not fixes_wrong, "expected_findings": len(wanted),
            "fixes_expected": sum(1 for e in wanted if "after" in e or e.get("no_fix")), "fixes_wrong": fixes_wrong,
            "missed": missed, "false_alarms": [f["summary"] for f in extra], "hooks_expected": len(wanted_hooks),
            "hooks_missed": hook_misses, "hooks_unexpected": hook_extras}


def run_suite(auditor: Auditor, scenarios: list[dict], *, progress=None) -> dict:
    results = []
    for scenario in scenarios:
        table, runner = build(scenario, auditor.database)
        snapshot = auditor.snapshot(table)
        play(scenario, runner)
        try:
            verdict, reply = auditor.audit(table, snapshot)
        except BudgetExceeded as stop:
            results.append({"id": scenario["id"], "tier": scenario["tier"], "skipped": str(stop)})
            break
        except RunnerError as error:
            results.append({"id": scenario["id"], "tier": scenario["tier"], "error": str(error), "passed": False})
            continue
        result = {"id": scenario["id"], "tier": scenario["tier"], "about": scenario["about"], **score(scenario, verdict, table),
                  "seconds": round(reply.seconds, 1), "estimated_cost_usd": reply.estimated_cost_usd, "verdict": verdict}
        results.append(result)
        if progress:
            progress(result)
    done = [r for r in results if "passed" in r and "error" not in r]
    expected = sum(r["expected_findings"] for r in done)
    clean = [r for r in done if not r["expected_findings"]]
    hooks = sum(r["hooks_expected"] for r in done)
    exact = sum(r["fixes_expected"] for r in done)
    summary = {
        "model": auditor.runner.model, "backend": getattr(auditor.runner, "backend", "custom"),
        "scenarios": len(done), "passed": sum(r["passed"] for r in done),
        "catch_rate": round(1 - sum(len(r["missed"]) for r in done) / expected, 3) if expected else None,
        "false_alarm_scenarios": sum(bool(r["false_alarms"]) for r in done),
        "clean_plays_flagged": f"{sum(bool(r['false_alarms']) for r in clean)} of {len(clean)}",
        "hook_accuracy": round(1 - sum(len(r["hooks_missed"]) for r in done) / hooks, 3) if hooks else None,
        "unexpected_hooks": sum(len(r.get("hooks_unexpected", [])) for r in done),
        "fix_accuracy": round(1 - sum(len(r["fixes_wrong"]) for r in done) / exact, 3) if exact else None,
        "seconds_per_audit": round(sum(r["seconds"] for r in done) / len(done), 1) if done else None,
        "budget": auditor.runner.budget.to_dict(),
    }
    return {"summary": summary, "results": results}


def render(report: dict) -> str:
    lines = []
    for r in report["results"]:
        if "skipped" in r:
            lines.append(f"  stop  {r['id']}: {r['skipped']}")
            continue
        if "error" in r:
            lines.append(f"  ERR   {r['id']}: {r['error'][:200]}")
            continue
        lines.append(f"  {'pass' if r['passed'] else 'FAIL'}  {r['tier']:<8} {r['id']:<34} {r['seconds']:>5.1f}s  {r['about']}")
        lines += [f"          missed: {m}" for m in r["missed"]]
        lines += [f"          false alarm: {f}" for f in r["false_alarms"]]
        lines += [f"          hook missed: {h}" for h in r["hooks_missed"]]
        lines += [f"          unexpected hook: {h}" for h in r.get("hooks_unexpected", [])]
        lines += [f"          fix: {f}" for f in r.get("fixes_wrong", [])]
    s = report["summary"]
    if s is None:
        return "\n".join(lines)
    lines += ["", f"{s['model']}: {s['passed']} of {s['scenarios']} scenarios passed. "
                  f"Catch rate {s['catch_rate']}, false alarms in {s['false_alarm_scenarios']} scenario(s) "
                  f"(clean plays flagged: {s['clean_plays_flagged']}), hook accuracy {s['hook_accuracy']}, "
                  f"{s['unexpected_hooks']} unexpected hook(s), fix accuracy {s['fix_accuracy']}.",
              f"{s['seconds_per_audit']}s per audit; {s['budget']['calls']} calls, "
              f"{cost_summary(s['budget'])}."]
    return "\n".join(lines)
