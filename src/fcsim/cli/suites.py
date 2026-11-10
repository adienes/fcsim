"""`fcsim audit` and `fcsim pilot-suite`: the two suites of written scenarios, each a measure of one model's work."""

from __future__ import annotations

import argparse
import json
import os

from .. import pilot
from ..audit import Auditor, build, load_scenarios, materials, play, run_suite
from ..audit import problems as audit_problems
from ..audit import render as render_audits
from ..cards import CardDatabase
from . import shared


def _audit_parser(commands) -> None:
    audit = commands.add_parser("audit", help="Measure the rules auditor against written scenarios")
    audit_actions = audit.add_subparsers(dest="action", required=True)
    audit_actions.add_parser("list", help="List the scenarios")
    shown = audit_actions.add_parser("show", help="Print what the auditor is shown for one scenario; no model call")
    shown.add_argument("scenario")
    audit_actions.add_parser("check", help="Check every scenario as written: its cards are in the card data and its script plays; no model call")
    suite = audit_actions.add_parser("suite", help="Run scenarios through the auditor using a local model CLI login")
    suite.add_argument("--only", nargs="+", metavar="ID", help="Run just these scenarios")
    suite.add_argument("--tier", choices=sorted({s["tier"] for s in load_scenarios()}), help="Run just this tier: a file of the suite")
    shared.model_options(suite, audited=False, cost_default=10.0)
    suite.add_argument("--max-calls", type=int, default=40, help="Hard limit on model calls for this run (default 40: fewer than the suite has scenarios)")
    suite.add_argument("--json", action="store_true", help="Print the full report as JSON")
    suite.add_argument("--out", help="Also write the full report, verdicts included, to this JSON file")


def _chosen(scenarios: list[dict], args: argparse.Namespace, suite: str) -> list[dict]:
    """The scenarios of a suite a run was asked for, by --only and --tier."""
    chosen = [s for s in scenarios if (not args.only or s["id"] in args.only) and (not args.tier or s["tier"] == args.tier)]
    if not chosen:
        raise ValueError(f"No scenarios match; see `fcsim {suite} list`.")
    return chosen


def _named(scenarios: list[dict], wanted: str, suite: str) -> dict:
    scenario = next((s for s in scenarios if s["id"] == wanted), None)
    if scenario is None:
        raise ValueError(f"No scenario called {wanted!r}; see `fcsim {suite} list`.")
    return scenario


def _suite_report(args: argparse.Namespace, report: dict, render) -> None:
    """What a suite's run found: written whole to --out, and printed whole with --json or as its summary."""
    if args.out:
        shared.written(args.out, json.dumps(report, indent=2, ensure_ascii=False))
    shared.show(args, report, lambda whole: render({"results": [], "summary": whole["summary"]}))


def _audit(args: argparse.Namespace) -> int:
    scenarios = load_scenarios()
    if args.action == "list":
        print("\n".join(f"{s['tier']:<9}{s['id']:<36}{s['about']}" for s in scenarios))
        return 0
    database = CardDatabase()
    if args.action == "check":
        found = {s["id"]: audit_problems(s, database) for s in scenarios}
        for s in scenarios:
            print(f"  {'ok  ' if not found[s['id']] else 'BAD '}  {s['tier']:<9}{s['id']}" + "".join(f"\n          {p}" for p in found[s["id"]]))
        bad = sum(1 for wrong in found.values() if wrong)
        print(f"\n{len(scenarios) - bad} of {len(scenarios)} scenarios name only cards the card data has and play as written.")
        return 1 if bad else 0
    if args.action == "show":
        scenario = _named(scenarios, args.scenario, "audit")
        table, runner = build(scenario, database)
        before, names, since = Auditor(None, database).snapshot(table)
        play(scenario, runner)
        print(materials(table, before, since, database, names))
        print("\nEXPECTED\n" + json.dumps(scenario["expect"], indent=2))
        return 0
    chosen = _chosen(scenarios, args, "audit")
    report = run_suite(Auditor(shared.runner_of(args), database), chosen,
                       progress=None if args.json else lambda r: print(render_audits({"results": [r], "summary": None}), flush=True))
    _suite_report(args, report, render_audits)
    done = [r for r in report["results"] if "passed" in r]
    return 0 if done and all(r["passed"] for r in done) else 1


def _pilot_suite_parser(commands) -> None:
    tiers = sorted({s["tier"] for s in pilot.load_scenarios()})   # the tiers are the suite's files, whatever they are called
    suite = commands.add_parser("pilot-suite", help="Measure a pilot against written positions that have one right answer")
    actions = suite.add_subparsers(dest="action", required=True)
    listed = actions.add_parser("list", help="List the scenarios")
    listed.add_argument("--tier", choices=tiers)
    shown = actions.add_parser("show", help="Print exactly what the pilot is shown for one scenario, as the game's driver makes it; no model call")
    shown.add_argument("scenario")
    shown.add_argument("--guide", default=shared.GUIDE, metavar="FILE|none", help=f"The general guide in the pilot's prompt (default: {shared.GUIDE}, if it exists)")
    shown.add_argument("--tools", action="store_true", help="Also print each tool of the session as the server describes it: the pilot's manual, some 3,000 words")
    actions.add_parser("check", help="Play every scenario's written right line and wrong line and say which scenarios do not tell them apart; no model call")
    run = actions.add_parser("run", help="Put scenarios to a pilot using a local model CLI login, and score what it does from the table")
    run.add_argument("--only", nargs="+", metavar="ID", help="Run just these scenarios")
    run.add_argument("--tier", choices=tiers)
    run.add_argument("--repeat", type=int, default=1, metavar="K", help="Run each scenario K times and report how often it passed: one decision is noisy")
    run.add_argument("--guide", default=shared.GUIDE, metavar="FILE|none", help=f"The general guide in the pilot's prompt (default: {shared.GUIDE}, if it exists); "
                     "run with two guides, or with none, to see what a guide is worth")
    run.add_argument("--triage-model", help="Model for the quick questions a game asks without tools (default: the pilot's model)")
    run.add_argument("--triage-effort", default="low", help="Reasoning effort for those questions, as `fcsim pod` has it (default: low)")
    shared.model_options(run, audited=False, cost_default=20.0)
    run.add_argument("--max-calls", type=int, default=150, metavar="N", help="Hard limit on model calls for this run (default 150; a scenario is one to four)")
    run.add_argument("--keep", metavar="DIR", help="Keep each scenario's game directory (journal, transcript) under DIR")
    run.add_argument("--json", action="store_true", help="Print the full report as JSON")
    run.add_argument("--out", help="Also write the full report, with what each run did, to this JSON file")


def _guide(path: str) -> str:
    """The general guide's text: none when asked for none, or when the default is not there; a file named and missing is an error."""
    if path.lower() == "none" or (path == shared.GUIDE and not os.path.isfile(path)):
        return ""
    with open(path, encoding="utf-8") as text:
        return text.read().strip()


def _pilot_suite(args: argparse.Namespace) -> int:
    scenarios = pilot.load_scenarios()
    if args.action == "list":
        print("\n".join(f"{s['tier']:<13}{s['decision']:<9}{s['id']:<30}{s['about']}" for s in scenarios if not args.tier or s["tier"] == args.tier))
        return 0
    database = CardDatabase()
    if args.action == "check":
        found = pilot.check_written(scenarios, database)
        for row in found:
            print(f"  {'ok  ' if not row['problems'] else 'BAD '}  {row['tier']:<13}{row['id']}" + "".join(f"\n          {p}" for p in row["problems"]))
        bad = sum(1 for row in found if row["problems"])
        planned = sum(1 for s in scenarios if s.get("as_plan"))
        print(f"\n{len(found) - bad} of {len(found)} scenarios are legal positions whose right line passes and whose wrong line fails; "
              f"{planned} of them were also played with the right line as one `plan` call.")
        return 1 if bad else 0
    rules = shared.rules_reference()
    if args.action == "show":
        scenario = _named(scenarios, args.scenario, "pilot-suite")
        print(pilot.show(scenario, database, generic=_guide(args.guide), rules=rules, manual=args.tools))
        print("\n=== NOT SHOWN TO THE PILOT: what its outcome is checked for\n" + json.dumps(scenario["expect"], indent=2))
        return 0
    chosen = _chosen(scenarios, args, "pilot-suite")
    if args.repeat < 1:
        raise ValueError("--repeat must be positive.")
    budget = shared.budget_of(args)   # the pilot's runner has a turn's time; the quick questions of a game go to one of their own
    runner, quick = shared.runner_of(args, budget, timeout=1800), shared.runner_of(args, budget, model=args.triage_model or args.model, effort=args.triage_effort)
    report = pilot.run_suite(chosen, runner, database, quick=quick, repeat=args.repeat, generic=_guide(args.guide), rules=rules, out_root=args.keep,
                             progress=None if args.json else lambda r: print(pilot.render({"results": [r], "summary": None}), flush=True))
    report["summary"]["guide"] = args.guide if _guide(args.guide) else None
    _suite_report(args, report, pilot.render)
    summary = report["summary"]
    return 0 if summary["runs"] and summary["passes"] == summary["runs"] and not summary["stopped"] else 1



def parsers(commands) -> None:
    _audit_parser(commands)
    _pilot_suite_parser(commands)


COMMANDS = {"audit": _audit, "pilot-suite": _pilot_suite}
