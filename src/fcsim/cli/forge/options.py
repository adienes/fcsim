"""How the games of a `fcsim forge` command are played, whatever it makes of them: one set of options, and the settings they give."""

from __future__ import annotations

import argparse
from pathlib import Path

from ...agents import BACKENDS
from ...agents.stream import SESSION_TURNS
from .. import shared


def play_options(parser: argparse.ArgumentParser, *, seats: str, workers: int, max_calls: int, stream: bool, effort: str) -> None:
    add = parser.add_argument
    add("--llm", default=seats, metavar="SEATS", help="The seats --pilot plays, Forge's AI playing the others: 'none', '0' (the first deck), '0,1', 'all', "
        f"or part of a deck's name (default {seats!r})")
    add("--pilot", choices=["llm", "random"], default="llm", help="Who plays the seats --llm names: a model (default), or a seeded random choice among "
        "the options Forge lists: no model calls; a baseline, and a fuzzer for the bridge")
    add("--workers", type=int, default=workers, help=f"Games at once, each on a Forge JVM of one core (default {workers})")
    add("--max-rounds", "--cycles", dest="max_rounds", type=int, default=15, help="Round cap before declaring a draw (default 15)")
    add("--timeout", type=int, default=1800, help="Limit on Forge's own time for a game, in seconds (default 1800; 0 for none): the game ends as a draw, "
        "win condition 'Timeout', at the next turn, step or spell after it. Time waiting for a model's answers does not count")
    add("--watchdog", type=float, metavar="SEC", help="Hard wall-clock limit for a game: kills and restarts a Forge JVM that is stuck")
    add("--primers", action="store_true", help="Include each deck project's primer.md in its pilot's prompt (default off: they measured no better than none)")
    add("--no-primers", dest="primers", action="store_false", help=argparse.SUPPRESS)
    add("--stream-json", action=argparse.BooleanOptionalAction, default=stream, help="A persistent `stream-json` session for each seat (claude, agy), which "
        "saves a CLI start for every answer and reuses the prompt cache")
    add("--session-turns", type=int, default=SESSION_TURNS, help=f"Answers of a persistent session before a new one (default {SESSION_TURNS}: past it a "
        "Haiku 5.5 session's prompts cross the 100,000-token price tier)")
    add("--max-calls", type=int, default=max_calls, help=f"Limit on model calls for the whole run, counted across resumes as --max-cost is (default {max_calls})")
    add("--heap-mb", type=int, default=2048, help="Heap of each Forge JVM in MB (default 2048)")
    forge_option(parser)
    add("--opponent-backend", choices=BACKENDS, help="Backend for the other seats a model plays (default: --backend)")
    add("--opponent-model", help="Model for them (default: --model, on the same backend)")
    add("--opponent-effort", help="Effort for them (default: --effort)")
    add("--wait-for-limit", action="store_true", help="If a pilot's subscription limit is reached (Claude Code's session limit, Antigravity's quota), wait "
        "for it to reset and go on; by default the game it came in is recorded as stopped, and no other is begun")
    add("--json", action="store_true", help="Print the whole result as JSON")
    shared.model_options(parser, audited=False, cost_default=10.0, effort_default=effort)


def forge_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--forge-dir", help="Path to the local MTG Forge fork checkout (default: $FCSIM_FORGE_DIR or ../forge)")


def play_settings(args: argparse.Namespace) -> dict:
    """The options, as `PlaySettings` takes them."""
    budget = shared.budget_of(args)  # --max-cost is SUPPRESSed when not given: the shared default decides
    same = ("pilot", "workers", "max_rounds", "timeout", "watchdog", "primers", "stream_json", "session_turns", "heap_mb", "backend", "model",
            "effort", "opponent_backend", "opponent_model", "opponent_effort", "wait_for_limit")
    return {**{name: getattr(args, name) for name in same}, "llm_seats": args.llm, "forge_root": Path(args.forge_dir) if args.forge_dir else None,
            "max_calls": budget.max_calls, "max_cost_usd": budget.max_cost_usd}
