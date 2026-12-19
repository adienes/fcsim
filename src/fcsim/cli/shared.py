"""What several commands share: the options of a command that asks a model, a game's roles as options give them, the
one budget a run's models share, how a result is printed, and keeping the machine awake where its owner asks."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys

from ..agents import BACKENDS, Budget, Role, Roles, make_runner
from ..agents.api import DEFAULT_ANTHROPIC_MODEL, DEFAULT_GEMINI_MODEL
from ..agents.runner import DEFAULT_MODEL
from ..agents.roles import STANDS_IN
from ..rules import RulesError, RulesReference

GUIDE = os.path.join("decks", "_generic", "primer.md")  # how to play Commander well, whatever the deck, as `deck learn` writes it from finished games


def guide_option(parser: argparse.ArgumentParser, why: str = "") -> None:
    # None by default. Put to the pilot suite in November 2026, the pilots passed 90 of 92 runs without the guide and no more
    # with it, and one game played twice from the same shuffles was the livelier without guide and primers (FINDINGS.md, F49).
    parser.add_argument("--guide", default="none", metavar="FILE",
                        help=f"A general guide to put in every pilot's prompt, such as {GUIDE}, which `deck learn` writes from finished "
                             "games (default: none, and the pilots play on what they know)" + (f"; {why}" if why else ""))


def guide_file(path: str) -> str | None:
    """The general guide a command was asked for, or none. A file named and missing is an error, since a game played
    without the guide it was to be measured with measures nothing."""
    if path.lower() == "none":
        return None
    if not os.path.isfile(path):
        raise ValueError(f"There is no guide at {path}; pass a file, or leave --guide out for no guide.")
    return path


def guide_text(path: str) -> str:
    found = guide_file(path)
    if found is None:
        return ""
    with open(found, encoding="utf-8") as text:
        return text.read().strip()


def _cost_limit(value: str) -> float | None:
    if value.lower() == "none":
        return None
    try:
        amount = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use a positive USD amount or 'none'.") from exc
    if not math.isfinite(amount) or amount <= 0:
        raise argparse.ArgumentTypeError("Use a positive USD amount or 'none'.")
    return amount


# The effort of a pilot, where the command line gives none. At medium the suite's `attack-before-the-sacrifice` passed 1 run of 5
# and at high 3 of 3; game 0317 played from one seed at both had 7 findings against play and no winner in ten rounds at medium,
# and 1 finding and a winner in round 9 at high, for $24 against $38 (FINDINGS.md, F50). Left unset it is the CLI's own
# default, which has changed under this project three times.
PILOT_EFFORT = "high"


def model_options(parser: argparse.ArgumentParser, *, audited: bool, cost_default: float, effort_default: str | None = None) -> None:
    """The options of a command that asks a model: which, at what effort, up to what cost, and whether the machine is kept awake.
    `effort_default` is the effort where none is given: a command that seats pilots gives `PILOT_EFFORT`, and the others leave
    it to the backend."""
    parser.add_argument("--backend", choices=BACKENDS, default="claude", help="Model CLI backend (default: claude)")
    parser.add_argument("--model", help=f"Model ID for this backend (default: {DEFAULT_MODEL} for claude, {DEFAULT_ANTHROPIC_MODEL} "
                        f"for anthropic-api, {DEFAULT_GEMINI_MODEL} for gemini-api, else the backend's own)")
    parser.add_argument("--effort", default=effort_default, help="Backend reasoning effort, e.g. low, medium, high or xhigh"
                        + (f" (default: {effort_default})" if effort_default else " (default: the backend's own)"))
    if audited:
        parser.add_argument("--audit-backend", choices=BACKENDS, help="Auditor backend (default: inherit --backend)")
        parser.add_argument("--audit-model", help="Auditor model (default: its backend's default)")
        # Left unset, the effort was the CLI's own default, and after three CLI updates the same audit took 66 s and 5,557
        # tokens of thought where it had taken under 20. Opus 5.5 at medium found the same errors, and no false ones, at 15-25 s.
        parser.add_argument("--audit-effort", default="medium", help="Auditor reasoning effort (default: medium)")
    parser.add_argument("--max-cost", type=_cost_limit, default=argparse.SUPPRESS, metavar="USD|none",
                        help=f"Reported-cost limit (default: {cost_default:g} USD for Claude-only runs, none with Codex)")
    parser.set_defaults(default_max_cost=cost_default)
    parser.add_argument("--stay-awake", action="store_true", help="On macOS, keep the machine from idle sleep while this runs "
                        "(or set FCSIM_STAY_AWAKE=1). Off by default: whether the machine stays awake is its owner's decision")


# The roles of a game besides its seats and its auditor (`agents.roles`): the options each has on the command line, and what it
# answers. A role none of whose options is given is played by the role it stands in for.
_ROLE_OPTIONS = {
    "triage": (("backend", "model", "effort"), "the questions a seat is asked without tools: respond or pass, a window, a waiting trigger, table talk"),
    "bookkeeping": (("model", "effort"), "a seat's wakes that carry out what is already decided: its triggers, a resolution, combat damage, a held step"),
    "judge": (("backend", "model", "effort"), "the ruling on a contested finding"),
    "refresh": (("model", "effort"), "power and toughness, worked out again before blocks"),
}
_ROLE_DEFAULTS = {("triage", "effort"): "low"}  # a yes or a no, asked two hundred times a game


def role_options(parser: argparse.ArgumentParser) -> None:
    for role, (options, what) in _ROLE_OPTIONS.items():
        whose = "the players'" if STANDS_IN[role] == "seat" else "the auditor's"
        for option in options:
            default = _ROLE_DEFAULTS.get((role, option))
            parser.add_argument(f"--{role}-{option}", default=default, **({"choices": BACKENDS} if option == "backend" else {}),
                                help=f"{'Reasoning effort' if option == 'effort' else option.capitalize()} for {what} (default: {default or whose})")


def roles_of(args: argparse.Namespace, seats: int, budget: Budget) -> Roles:
    """The roles of a game as the command line gives them, all on one budget. A role none of whose options was given
    is left out, and the role it stands in for plays it; one given in part takes the rest from that role, except that
    a model belongs to its backend: on another backend it is that backend's default."""
    table = {"seat": Role(args.backend, args.model, args.effort),
             "auditor": Role(args.audit_backend or args.backend, args.audit_model, args.audit_effort)}
    notes = {}
    for role, (options, _) in _ROLE_OPTIONS.items():
        base, given = table[STANDS_IN[role]], {option: getattr(args, f"{role}_{option}") for option in options}
        if not any(given.values()):
            continue
        backend = given.get("backend") or base.backend
        table[role] = Role(backend, given["model"] or (base.model if backend == base.backend else None), given["effort"] or base.effort)
        if not given["model"] and backend == base.backend:
            notes[role] = ("the players' model" if STANDS_IN[role] == "seat" else "the auditor's model") + f": no --{role}-model was given"
    return Roles.build(table, seats, budget, notes=notes, timeout=1800)


_UNPRICED_LABELS = {
    "codex": "Codex",
    "agy": "Antigravity",
    "openai-compat": "openai-compat",
}


def budget_of(args: argparse.Namespace) -> Budget:
    if args.max_calls <= 0:
        raise ValueError("--max-calls must be positive.")
    backends = {
        args.backend,
        getattr(args, "audit_backend", None) or args.backend,
        getattr(args, "opponent_backend", None) or args.backend,
    }
    unpriced = backends & _UNPRICED_LABELS.keys()
    cost = getattr(args, "max_cost", None if unpriced else args.default_max_cost)
    if unpriced and cost is not None and backends <= unpriced:
        labels = ", ".join(_UNPRICED_LABELS[b] for b in sorted(unpriced))
        raise ValueError(f"{labels} has no USD estimate; choose --max-cost none and bound the run with --max-calls.")
    return Budget(max_calls=args.max_calls, max_cost_usd=cost)


def runner_of(args: argparse.Namespace, budget: Budget | None = None, **given):
    """The runner a command's own options ask for (--backend, --model, --effort), on `budget` or on a budget of its
    own. `given` says otherwise for one of them, or adds an option: another effort, a turn's time."""
    return make_runner(**{"backend": args.backend, "model": args.model, "effort": args.effort, "budget": budget or budget_of(args), **given})


def rules_reference() -> RulesReference | None:
    """The pinned rules, for the players and the judge to look things up in; a game is played without them if they cannot be read."""
    try:
        return RulesReference()
    except RulesError:
        return None


def show(args: argparse.Namespace, result, render) -> None:
    """A command's result: whole, as JSON, with --json; else as `render` tells it."""
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result))


def written(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as out:
        out.write(text)


def printed(path: str) -> None:
    """Print a file a command has just written: its report, its review, its narrative."""
    with open(path, encoding="utf-8") as text:
        print("\n" + text.read())


def stay_awake() -> None:
    """On macOS, keep the machine from idle sleep for as long as this process lives. Only when asked: with --stay-awake
    or FCSIM_STAY_AWAKE=1. A laptop on battery sleeps within minutes of its owner leaving, and the second pod lost
    ninety minutes to it: model calls simply stop, and the monotonic clock that times them stops too, so nothing
    shows. Whether to trade that for a machine that does not sleep is its owner's to decide, each time."""
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
