"""`fcsim forge ...`: Commander on MTG Forge, its seats played by models or by Forge's own AI.

A module for each group of its commands: playing pods and reading them (`pods`), improving a deck or measuring a pilot over
many games (`tuning`), the endgame puzzles (`puzzles`). Each command's function stands beside its options.
"""

from __future__ import annotations

import argparse

from . import pods, puzzles, tuning


def parsers(commands) -> None:
    forge = commands.add_parser("forge", help="Fast, rules-enforced Commander playtesting and bulk sims on MTG Forge + optional LLM seats")
    actions = forge.add_subparsers(dest="forge_action", required=True)
    for group in (pods, tuning, puzzles):
        group.parsers(actions)


def _run(args: argparse.Namespace) -> int:
    return args.run(args) or 0


COMMANDS = {"forge": _run}
