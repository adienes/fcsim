"""`fcsim goldfish` and `fcsim pod`: playing a game, taking one up again, and several games of one pod as a batch."""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..agents import seconds_until_reset
from ..cards import CardDatabase, read_decklist
from ..cards.database import default_data_dir
from ..cards.edhrec import average_deck, random_commanders
from ..play import goldfish, play_pod
from ..workshop.project import DeckProject, deck_argument
from . import shared


CALLS_A_ROUND = 40   # model calls a pod may make for each round it is asked to play: four-seat games at high effort made 18 to 27 a round
_NO_BACKGROUND = ("Wait for each turn's audit before the next turn begins. By default it is asked while the next turn is played, when nothing "
                  "that arrived needs describing first, and its verdict is applied where a player would next have priority")


def parsers(commands) -> None:
    fish = commands.add_parser("goldfish", help="An agent pilots a deck alone, audited")
    fish.add_argument("deck", help="A decklist or a deck project")
    fish.add_argument("--turns", type=int, default=5,
                      help="Pilot turns to play. Past five or so a real game would have had interaction.")
    fish.add_argument("--seed", type=int, help="Seed for the shuffle (default: drawn at random and recorded)")
    fish.add_argument("--opponents", type=int, choices=(1, 2, 3), default=1,
                      help="Goldfish seats (default 1). Three test a deck that must beat a table: one that wins by drawing each "
                           "opponent out, or acts in each opponent's upkeep")
    fish.add_argument("--primer", action="store_true",
                      help="Give the pilot the deck project's primer (its primer.md), as `pod --primers` does. Off by default: "
                           "measured on ordinary decks, primers bought nothing")
    shared.model_options(fish, audited=True, cost_default=15.0, effort_default=shared.PILOT_EFFORT)
    fish.add_argument("--max-calls", type=int, default=30, help="Hard limit on model calls for this run")
    fish.add_argument("--out", default="games", help="Directory to create the game directory in")
    fish.add_argument("--no-background-audits", action="store_true", help=_NO_BACKGROUND)

    pod = commands.add_parser("pod", help="A multiplayer game: one agent per deck, audited")
    pod.add_argument("decks", nargs="*", help="Two to four decklists or deck projects (with --random-opponents, fewer). Who sits where and who goes first are "
                     "drawn from the seed")
    pod.add_argument("--resume", metavar="GAME_DIR", help="Play --cycles more rounds of an existing game instead of starting one")
    pod.add_argument("--wait-for-limit", action="store_true", help="If the subscription's session limit stops the game, wait for it to "
                     "reset and take the game up again, as often as it takes. Off by default: a game that carries on by itself "
                     "spends the new session's allowance the moment it has one")
    pod.add_argument("--rewind-to", type=int, metavar="EVENT", help="With --resume: first return the game to just after this event. "
                     "What was played after it stays in the journal and is counted by nobody")
    pod.add_argument("--because", default="", help="With --rewind-to: why, for the log")
    pod.add_argument("--audit-every", choices=["turn", "checkpoint"], default="turn",
                     help="Audit each whole turn (default), or every time the pen moves after an action (stricter, much slower)")
    shared.role_options(pod)
    pod.add_argument("--no-background-audits", action="store_true", help=_NO_BACKGROUND)
    pod.add_argument("--cycles", type=int, default=3, help="Turns per seat before the game is stopped (default 3)")
    pod.add_argument("--seed", type=int, help="Seed for the seating, the first player and every shuffle (default: drawn at random and recorded)")
    pod.add_argument("--random-opponents", type=int, default=0, metavar="N",
                     help="Add N opponents drawn at random from EDHREC's most-built commanders (their average lists); with --games, "
                          "each game draws its own")
    pod.add_argument("--allow-illegal", action="store_true",
                     help="Play a list that breaks a deck-building rule (size, colour identity, a banned card) as it is. By default it is refused")
    pod.add_argument("--keep-seating", action="store_true",
                     help="Seat the decks in the order given. By default the seating is drawn from the seed, like who goes first")
    shared.guide_option(pod, "a game keeps the guide it began with")
    pod.add_argument("--primers", action="store_true",
                     help="Give each pilot its deck's primer (decks/NAME/primer.md, what `deck learn` wrote from its earlier games) and tell the "
                          "others its Gameplan. Off by default: a pilot plays on the table's manual, the position as the table counts it and "
                          "its own list, and the others know only its commander")
    pod.add_argument("--primer", action="append", metavar="DECK", default=[],
                     help="Give this deck project's pilot its primer, and the others its Gameplan, as --primers does for every deck; "
                          "repeat for more. For a deck whose plan its cards do not show, beside opponents who play unguided")
    pod.add_argument("--games", type=int, default=1, help="Play this many games of the same pod, with seeds counting up from --seed")
    pod.add_argument("--parallel", type=int, default=2, help="With --games, how many to play at once (default 2)")
    shared.model_options(pod, audited=True, cost_default=40.0, effort_default=shared.PILOT_EFFORT)
    pod.add_argument("--max-calls", type=int, default=None,
                     help=f"Hard limit on model calls for this game (default: {CALLS_A_ROUND} for each round asked for with --cycles, "
                          "so 120 for the default three; --max-cost is what bounds the spending)")
    pod.add_argument("--out", default="games", help="Directory to create the game directory in (default: games)")


def _played(report: dict) -> int:
    """A game is over or has stopped: its report, where everything is, and the exit status."""
    shared.printed(f"{report['directory']}/report.md")
    print(f"Everything is in {report['directory']}")
    return 0 if not report["stopped"] else 1


def _project_name(given: str) -> str:
    """The deck project a --primer names, as a directory or its current.txt: the directory's name."""
    path = Path(given)
    return path.parent.name if path.name == "current.txt" else path.name


def _goldfish(args: argparse.Namespace) -> int:
    budget = shared.budget_of(args)
    report = goldfish(args.deck, shared.runner_of(args, budget, timeout=1800),
                      shared.runner_of(args, budget, backend=args.audit_backend or args.backend, model=args.audit_model, effort=args.audit_effort), CardDatabase(),
                      turns=args.turns, seed=args.seed, out_root=args.out, rules=shared.rules_reference(),
                      hook_library=default_data_dir() / "hooks.json", background_audits=not args.no_background_audits,
                      opponents=args.opponents, primer=args.primer)
    return _played(report)


def _random_opponents(args: argparse.Namespace) -> list[str]:
    """Opponents drawn from EDHREC's most built commanders, other than the ones already at the table: each a deck project
    like any other, so that what its games teach has somewhere to be kept. Drawn again, an opponent plays the list it
    has, and with --primers the primer."""
    mine = tuple(entry.name for path in args.decks for entry in read_decklist(deck_argument(path)[0]).commanders)
    drawn = []
    for pick in random_commanders(args.random_opponents, seed=args.seed, exclude=mine):
        os.makedirs("decks", exist_ok=True)
        target, project = os.path.join("decks", f"{pick['slug']}.txt"), os.path.join("decks", pick["slug"])
        if not os.path.isfile(os.path.join(project, "current.txt")):
            if not os.path.isfile(target):
                shared.written(target, average_deck(pick["name"], page_slug=pick["slug"]))
            try:
                DeckProject.init(target, CardDatabase(), root="decks", name=pick["slug"])
            except ValueError:
                project = target  # a list the card data does not know in full is played as it is, and teaches nobody
        print(f"opponent: {pick['name']} ({project})", flush=True)
        drawn.append(project)
    return drawn


def _pod(args: argparse.Namespace) -> int:
    if args.resume:
        with open(f"{args.resume}/config.json", encoding="utf-8") as config:
            args.decks = json.load(config)["seats"]  # one runner per seat; the decks are the game's own copies
    elif args.random_opponents:
        args.decks += _random_opponents(args)
    if not args.resume and not 2 <= len(args.decks) <= 4:
        raise ValueError("A pod is two to four decks.")
    if args.max_calls is None:  # a limit that did not grow with the rounds stopped a ten-round game in its seventh
        args.max_calls = CALLS_A_ROUND * args.cycles
    budget, rules = shared.budget_of(args), shared.rules_reference()
    resume, cycles, rewind_to = args.resume, args.cycles, args.rewind_to if args.resume else None
    cap = rounds_begun(resume) - 1 + cycles if resume else cycles   # the round the game is to end with, however often it is taken up again
    while True:
        report = play_pod(args.decks, shared.roles_of(args, len(args.decks), budget), CardDatabase(), cycles=cycles,
                          seed=args.seed, out_root=args.out, rules=rules, resume=resume, audit_every=args.audit_every,
                          allow_illegal=args.allow_illegal, background_audits=not args.no_background_audits,
                          hook_library=default_data_dir() / "hooks.json", shuffle_seats=not args.keep_seating,
                          rewind_to=rewind_to, rewind_because=args.because, generic_guide=shared.guide_file(args.guide),
                          deck_primers=args.primers or frozenset(_project_name(name) for name in args.primer))
        wait = seconds_until_reset(str(report["stopped"] or "")) if args.wait_for_limit else None
        if wait is None:
            break
        # The second batch lost two games to the limit an hour in, and they sat stopped until somebody looked. A game taken
        # up again goes through the same resume as any other: the journal is replayed, and the audit it is owed is made.
        print(f"The session limit is reached; waiting {wait // 60} minutes for it to reset, then taking the game up again.", flush=True)
        time.sleep(wait)
        resume, rewind_to = report["directory"], None
        args.decks = report["seats"]
        cycles = max(cap - (rounds_begun(resume) - 1), 1)
    return _played(report)


def rounds_begun(game_dir: str) -> int:
    """Which of its own turns the active player of a stopped game is in: a resumed game counts its rounds from there."""
    with open(os.path.join(game_dir, "state.json"), encoding="utf-8") as state:
        game = json.load(state)
    return max(int(game["seats"][game["turn"]["active"]]["turns_taken"]), 1)


_AS_A_CHILD = [sys.executable, "-c", "import sys; from fcsim.cli import main; sys.exit(main(sys.argv[1:]))"]   # this command line, in a process of its own


def pods(args: argparse.Namespace, argv: list[str]) -> int:
    """Several games of one pod, each its own process with its own seed, log and limits; then the
    report over all of them. Separate processes keep the games from sharing anything but the disk."""
    first = args.seed if args.seed is not None else secrets.randbelow(2 ** 31 - args.games)
    passed_on, skip = [], 0
    for word in argv:  # everything but --games, --parallel and --seed is the child's business
        if skip:
            skip -= 1
        elif word in ("--games", "--parallel", "--seed"):
            skip = 1
        elif not word.startswith(("--games=", "--parallel=", "--seed=")):
            passed_on.append(word)

    logs = os.path.join(args.out, time.strftime("batch_%Y-%m-%d_%H%M%S"))
    os.makedirs(logs, exist_ok=True)
    print(f"{args.games} games, {max(1, args.parallel)} at a time; each game's progress is in {logs}/game-N.log", flush=True)

    def one(index: int) -> tuple[int, str | None, int]:
        time.sleep(2 * (index % max(1, args.parallel)))  # game directories are named by the second
        path = os.path.join(logs, f"game-{index + 1}.log")
        with open(path, "w", encoding="utf-8") as log:  # written as the game goes, so a batch can be watched like a single game
            child = subprocess.run([*_AS_A_CHILD, *passed_on, "--seed", str(first + index)], stdout=log, stderr=subprocess.STDOUT, text=True, check=False)
        with open(path, encoding="utf-8") as log:
            told = log.read()
        where = re.search(r"^Everything is in (.+)$", told, re.M)
        print(f"game {index + 1} of {args.games} (seed {first + index}): "
              + (where[1] if where else "did not finish: " + (told.strip().splitlines() or ["no output"])[-1]), flush=True)
        return index, where[1] if where else None, child.returncode
    with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        results = list(pool.map(one, range(args.games)))
    finished = [where for _, where, _ in results if where]
    if finished:
        # In a process of its own, like the games: a batch runs for hours, and this one was started on code older than its
        # later games were played on. The second batch's report died replaying a game whose triggers it did not know.
        report = subprocess.run([*_AS_A_CHILD, "report", *finished], capture_output=True, text=True, check=False)
        print("\n" + (report.stdout if report.returncode == 0 else f"The report could not be made: {(report.stderr.strip().splitlines() or ['no output'])[-1]}"))
    return 0 if len(finished) == args.games and not any(code for _, _, code in results) else 1


COMMANDS = {"goldfish": _goldfish, "pod": _pod}
