"""Endgame puzzles: made, proved, looked at, and put to a model."""

from __future__ import annotations

import argparse
from pathlib import Path

from ...files import read_lines
from ...forge.engine.install import ForgeError
from ...forge.engine.pool import WorkerPool, each
from ...forge.puzzles.compose import compose_many, sharpen
from ...forge.puzzles.judge import play_set
from ...forge.puzzles.library import gather, write_suite
from ...forge.puzzles.play import check_puzzle, read_puzzle
from ...forge.puzzles.prove import prove_designed, prove_published
from ...forge.puzzles.search import OutOfBudget
from ...forge.puzzles.show import render_attempts, render_library, render_puzzle
from ...forge.seat.frames import ANSWER_FORM
from .. import shared


def parsers(actions) -> None:
    puzzles = actions.add_parser("puzzles", help="Endgame puzzles: a win to find, proved to hold whatever the opponents do")
    steps = puzzles.add_subparsers(dest="puzzles_action", required=True)

    compose = _step(steps, "compose", _compose, "Make puzzles: positions drawn to a theme, solved against every defence, and changed until most ways to play them lose",
                    journal="composed/composed.jsonl", hours=1.0)
    compose.add_argument("themes", nargs="*", help="Themes by part of their name (default: all)")
    compose.add_argument("--minutes", type=float, default=5.0, help="Time for each (default 5)")
    compose.add_argument("--tag", default="r", help="Names the seeds: another tag gives other puzzles (default r)")

    published = _step(steps, "published", _published, "Solve the puzzles that come with Forge, whose solutions are not given", journal="published.jsonl")
    published.add_argument("names", nargs="*", help="These only, in this order, as the files are called (default: all)")
    published.add_argument("--max-seconds", type=float, default=240.0, help="Give one up after this long (default 240)")

    design = _step(steps, "design", _design, "Say of positions somebody thought up whether each is won against every defence, how, and how hard it is",
                   journal="designed.jsonl", hours=None)
    design.add_argument("files", nargs="+", help='JSON lists of {"name", "idea", "me", "them"}, each side with "life" and its zones as lists of cards')
    design.add_argument("--max-seconds", type=float, default=60.0, help="Give one up after this long (default 60)")

    sharper = _step(steps, "sharpen", _sharpen, "Make proved designs harder: decoys, more answers, a land or some life more or less, as compose does to what it draws",
                    journal="composed/sharpened.jsonl", hours=None)
    sharper.add_argument("names", nargs="*", help="Designs by part of their name (default: all)")
    sharper.add_argument("--designed", default="games/puzzles/designed.jsonl", help="Journal of the designed ones")
    sharper.add_argument("--minutes", type=float, default=8.0, help="Time for each (default 8)")
    sharper.add_argument("--times", type=int, default=2, help="How often each, with other changes (default 2)")

    gathered = _step(steps, "gather", _gather, "Make the library out of candidates: each proved again on the build of today, and no generated one like another puzzle",
                     library=True)
    gathered.add_argument("candidates", help='A line each: {"key", "name", "position", "book", "source"}, a generated one before those it is to be kept over')
    gathered.add_argument("--add", action="store_true", help="Keep the library's puzzles as they are and prove only the candidates it does not have")
    gathered.add_argument("--dry-run", action="store_true", help="Write no puzzles")
    gathered.add_argument("--out", default="games/puzzles/gathered", help="Directory for what was proved again")

    _step(steps, "list", _list, "The library, the shortest lines first", workers=False, library=True)

    show = _step(steps, "show", _show, "One puzzle as its player sees it", workers=False, library=True)
    show.add_argument("id")
    show.add_argument("--solution", action="store_true", help="With the plays that win")

    check = _step(steps, "check", _check, "Prove puzzles again, after a change to Forge or the bridge", library=True)
    check.add_argument("ids", nargs="*", help="Puzzles by id (default: all)")

    play = _step(steps, "play", _play, "A model plays the library: shown each board and asked for its next move, told nothing of a win", library=True)
    play.add_argument("ids", nargs="*", help="Puzzles by id (default: all)")
    play.add_argument("--out", required=True, help="Directory for the attempts; the same command again goes on from them")
    play.add_argument("--repeat", type=int, default=1, help="Attempts at each puzzle (default 1)")
    play.add_argument("--report", action="store_true", help="Show the result of the attempts in --out so far, asking nothing")
    play.add_argument("--max-calls", type=int, default=3000, help="Hard limit on model calls in this run (default 3000)")
    shared.model_options(play, audited=False, cost_default=10.0)


def _step(steps, name: str, run, told: str, *, workers: bool = True, library: bool = False, journal: str | None = None,
          hours: float | None | bool = False) -> argparse.ArgumentParser:
    """A command with the options several of them have; `hours` False is a command without that option."""
    step = steps.add_parser(name, help=told)
    step.set_defaults(run=run)
    if workers:
        step.add_argument("--workers", type=int, default=3, help="Forge JVMs, a core each (default 3)")
    if library:
        step.add_argument("--library", type=Path, default=Path("puzzles"), help="The library's directory (default puzzles)")
    if journal:
        step.add_argument("--journal", type=Path, default=Path("games/puzzles") / journal, help="Where the results go, a line each")
    if hours is not False:
        step.add_argument("--hours", type=float, default=hours, help=f"Begin no more after this long (default {f'{hours:g}' if hours else 'until all are done'})")
    return step


def _compose(args: argparse.Namespace) -> None:
    compose_many(args.journal, hours=args.hours, minutes=args.minutes, workers=args.workers, tag=args.tag, only=args.themes)


def _published(args: argparse.Namespace) -> None:
    prove_published(args.journal, args.names, max_seconds=args.max_seconds, workers=args.workers)


def _design(args: argparse.Namespace) -> None:
    prove_designed([Path(f) for f in args.files], args.journal, max_seconds=args.max_seconds, workers=args.workers, hours=args.hours)


def _sharpen(args: argparse.Namespace) -> None:
    sharpen(Path(args.designed), args.journal, minutes=args.minutes, times=args.times, workers=args.workers, hours=args.hours, only=args.names)


def _gather(args: argparse.Namespace) -> None:
    chosen = gather(read_lines(Path(args.candidates)), Path(args.out), held=_found(args) if args.add else (), workers=args.workers)
    print(f"{len(chosen)} puzzles")
    if not args.dry_run:
        write_suite(chosen, args.library)


def _found(args: argparse.Namespace) -> list[dict]:
    """The library's puzzles, or those named."""
    wanted = set(getattr(args, "ids", ()))
    return [read_puzzle(path) for path in sorted(args.library.glob("*.json")) if not wanted or path.stem in wanted]


def _list(args: argparse.Namespace) -> None:
    print(render_library(_found(args)))


def _show(args: argparse.Namespace) -> None:
    print(render_puzzle(read_puzzle(args.library / f"{args.id}.json"), solution=args.solution))


def _check(args: argparse.Namespace) -> int:
    with WorkerPool(args.workers) as pool:

        def one(puzzle: dict) -> bool:
            try:
                with pool.worker() as worker:
                    won, found_out, games = check_puzzle(worker, puzzle)
            except (ForgeError, OutOfBudget) as exc:  # this one is not shown to be won, and the others are looked at all the same
                won, found_out, games = False, f"{type(exc).__name__}: {exc}", 0
            print(f"{puzzle['id']}: {found_out} ({games} games)", flush=True)
            return won

        return 0 if all(each(_found(args), one, at_once=args.workers)) else 1


def _play(args: argparse.Namespace) -> None:
    out, found = Path(args.out), _found(args)
    if args.report:
        rows = read_lines(out / "attempts.jsonl")
    else:
        budget = shared.budget_of(args)
        rows = play_set(found, out, lambda: shared.runner_of(args, budget, timeout=1800, persistent=True, answer_form=ANSWER_FORM), repeat=args.repeat, workers=args.workers)
    print(render_attempts(rows, found))
