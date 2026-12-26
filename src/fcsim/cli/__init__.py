"""The command line: `fcsim COMMAND ...`.

A package with a module for each group of commands, in the order of a deck's life: the rules and the cards
(`reference`), a deck (`deck`), the two suites that measure the auditor and the pilot (`suites`), playing a game
(`play`), reading what was played (`games`). Each module adds its commands to the parser (`parsers`) and says which
function each command is (`COMMANDS`); a command's function prints and returns the exit status. What several of them
share is in `shared`. Here are the parser, the commands and `main`, which runs one and turns an error into a line of
JSON on stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from ..agents import RunnerError
from ..cards import CardsError
from ..forge.engine.install import ForgeError
from ..rules import RulesError
from . import deck, forge, games, play, reference, shared, suites

_GROUPS = (reference, deck, suites, play, games, forge)
COMMANDS = {name: run for group in _GROUPS for name, run in group.COMMANDS.items()}


def parser() -> argparse.ArgumentParser:
    made = argparse.ArgumentParser(prog="fcsim")
    commands = made.add_subparsers(dest="command", required=True)
    for group in _GROUPS:
        group.parsers(commands)
    return made


def error_code(error: Exception, command: str) -> str:
    """Where an error came from: the card data, the rules reference or a model where the exception says so, and
    otherwise the command that was run (a file it could not read, an argument it could not use)."""
    return next((code for kind, code in ((CardsError, "cards_error"), (RulesError, "rules_error"), (RunnerError, "model_error"), (ForgeError, "forge_error"))
                 if isinstance(error, kind)), f"{command}_error")


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if hasattr(args, "stay_awake"):  # the commands that ask a model, and so can run for hours
        if args.stay_awake or os.environ.get("FCSIM_STAY_AWAKE") == "1":
            shared.stay_awake()
        elif sys.platform == "darwin":
            print("The machine may go to sleep while this runs, and the run stops while it sleeps; pass --stay-awake or set "
                  "FCSIM_STAY_AWAKE=1 to keep it awake.", file=sys.stderr, flush=True)
    if args.command == "pod" and args.games > 1 and not args.resume:
        return play.pods(args, list(argv) if argv is not None else sys.argv[1:])
    try:
        return COMMANDS[args.command](args)
    except (CardsError, RulesError, RunnerError, ForgeError, ValueError, OSError) as exc:
        print(json.dumps({"error": {"code": error_code(exc, args.command), "message": str(exc)}}), file=sys.stderr)
        return 2
