"""The commands that read a game once it is played, or while it is: `status`, `recap`, `rubric`, `pilot`, `report`,
`game void`, and the two that ask a model about one, `summarize` and `review`. Three only read a game's directory and
print what they found (`_GAME_READERS`): to add another is to add a line there."""

from __future__ import annotations

import argparse

from ..cards import CardDatabase
from ..play import void
from ..play.aggregate import aggregate, render_against
from ..play.aggregate import compare as compare_games
from ..play.aggregate import render as render_aggregate
from ..play.narrative import STYLES, summarize
from ..play.pilotlog import pilot_record, render_pilots
from ..play.recap import recap
from ..play.recap import render as render_recap
from ..play.rubric import measure as measure_rubric
from ..play.rubric import render as render_rubric
from ..play.status import render as render_status
from ..play.status import status
from ..workshop.review import review as review_deck
from . import shared


# The commands that read one game's directory and print what they found, with no model: what computes it, what tells it, and
# what --help says of it. Each takes the game directory and --json.
_GAME_READERS = {
    "status": (status, render_status, "Where a game stands, where its time went and how the players' calls ran; works while it is being played"),
    "recap": (recap, render_recap, "What happened in a game, on one screen, from its journal: who won or who stands where, each elimination and what "
                                   "caused it, the biggest swings, each commander's casts, the clock and the cost; no model call"),
    "rubric": (measure_rubric, render_rubric, "Score a game against the table-quality rubric, from its log; no model call"),
}


def parsers(commands) -> None:
    for name, (_, _, what) in _GAME_READERS.items():
        reader = commands.add_parser(name, help=what)
        reader.add_argument("game_dir")
        reader.add_argument("--json", action="store_true", help="Print the full result as JSON")

    game = commands.add_parser("game", help="Mark a played game as one that did not happen, or did not end as its journal says")
    game_actions = game.add_subparsers(dest="action", required=True)
    voided = game_actions.add_parser("void", help="Mark a game void, as a whole or from one event on; show the mark; or lift it. No model call",
                                     description="A game decided by a wrong ruling replays and reports a winner like any other. Marked void from an event, it is read "
                                     "by every command as the game that stopped just before that event: its turns up to there count, it has no winner, and nobody "
                                     "went out after it. Marked void with no event, it is shown under the mark and left out of whatever adds games up or studies "
                                     "them. The mark is void.json in the game's directory. With neither --because nor --lift, the mark is shown.")
    voided.add_argument("game_dir")
    voided.add_argument("--from", dest="from_event", type=int, metavar="EVENT", help="The number of the first event that is not to be believed, as log.md and "
                        "`fcsim status` give it. Left out, the whole game is void")
    voided.add_argument("--because", help="Why, in your words: every command that shows the game repeats it")
    voided.add_argument("--by", help="Who marks it (default: the user running this)")
    voided.add_argument("--lift", action="store_true", help="Take the mark off")

    piloted = commands.add_parser("pilot", help="How each seat of one game was piloted, turn by turn, from its journal: the hand it kept, land drops, what each "
                                  "card it held could be paid with, mana left unused beside castable cards, open attacks left at home; no model call "
                                  "(the scenario suite is `fcsim pilot-suite`)")
    piloted.add_argument("game_dir")
    piloted.add_argument("--seat", help="Only the seat whose name contains this")
    piloted.add_argument("--json", action="store_true", help="Print the record, a row for each turn, as JSON")

    several = commands.add_parser("report", help="Several games side by side: rubric verdicts, each deck's showing, how each was piloted, the cards each held "
                                  "for want of a colour; with --against, two sets of games compared; no model call")
    several.add_argument("game_dirs", nargs="+")
    several.add_argument("--against", nargs="+", metavar="GAME_DIR", help="A second set of games (those before a change, say): the two sets' piloting "
                         "is put side by side as counts, each with what it is out of")
    several.add_argument("--deck", help="Also list every card this deck's pilot saw (part of the seat's name), with how often it was cast, payable and passed "
                         "over, short of mana or short of a colour on the turns it was held; not with --against")
    several.add_argument("--json", action="store_true", help="Print the full result as JSON")

    story = commands.add_parser("summarize", help="Write narrative.md, the story of a game, from its directory (uses the model)")
    story.add_argument("game_dir")
    story.add_argument("--style", choices=sorted(STYLES), default="story", help="How it is told (default: story)")
    story.add_argument("--max-calls", type=int, default=30, help="Hard limit on model calls for this run")
    shared.model_options(story, audited=False, cost_default=5.0)

    reviewed = commands.add_parser("review", help="Review how a deck fared in its games and propose a few swaps (uses the model)")
    reviewed.add_argument("deck", help="The decklist that was played")
    reviewed.add_argument("game_dirs", nargs="+", help="Games it played in; run `fcsim summarize` on them first for a better review")
    reviewed.add_argument("--swaps", type=int, default=5, help="The most swaps to propose")
    reviewed.add_argument("--out", help="Where to write the review (default: beside the list, as <list>.review.md)")
    reviewed.add_argument("--no-check", action="store_true", help="Skip the second pass that checks the review's facts against the record")
    reviewed.add_argument("--max-calls", type=int, default=5, help="Hard limit on model calls for this run")
    shared.model_options(reviewed, audited=False, cost_default=5.0)


def _read_game(args: argparse.Namespace) -> int:
    compute, render, _ = _GAME_READERS[args.command]
    shared.show(args, compute(args.game_dir), render)
    return 0


def _game(args: argparse.Namespace) -> int:
    """`fcsim game void`: lift the mark, show it, or put it on and say what was marked."""
    if args.lift:
        was = void.lift(args.game_dir)
        print(f"The mark is lifted: {args.game_dir} is read whole again. It said: {was['because']}" if was else f"{args.game_dir} carries no mark.")
        return 0
    if args.because is None:
        if args.from_event is not None:
            raise ValueError("A game is marked void for a reason: say it with --because.")
        lying, in_force = void.written(args.game_dir), void.read(args.game_dir)
        print("\n".join(void.said(in_force)) or (f"{args.game_dir} carries no mark." if lying is None else
              f"{args.game_dir} carries a mark that is no longer in force: it is void from event {lying['from']}, which a rewind has since taken back, and the game "
              f"played on from before it is read whole. It said: {lying['because']} `--lift` removes it."))
        return 0
    marked = void.mark(args.game_dir, because=args.because, from_event=args.from_event, by=args.by)
    print("\n".join(void.said(marked)))
    if marked["from"] is not None:
        event = void.Believed.open(args.game_dir).whole()[marked["from"]]
        print(f"The event it is void from: `{event['n']}` turn {event['turn']} {event['step']}, {event['tool']}: " + (" ".join(event["public"]) or "(nothing said at the table)")[:400])
    print(f"`fcsim game void {args.game_dir} --lift` takes the mark off.")
    return 0


def _pilot(args: argparse.Namespace) -> int:
    record = pilot_record(args.game_dir)
    wanted = [i for i, seat in enumerate(record["seats"]) if not args.seat or args.seat.casefold() in seat["name"].casefold()]
    shared.show(args, {**record, "seats": [record["seats"][i] for i in wanted]}, lambda _: render_pilots(record, wanted))
    return 0


def _report(args: argparse.Namespace) -> int:
    if args.against:
        shared.show(args, compare_games(args.game_dirs, args.against), render_against)
    else:
        shared.show(args, aggregate(args.game_dirs), lambda result: render_aggregate(result, deck=args.deck))
    return 0


def _summarize(args: argparse.Namespace) -> int:
    result = summarize(args.game_dir, shared.runner_of(args), CardDatabase(), style=args.style)
    shared.printed(result["narrative"])
    print(f"Written to {result['narrative']}")
    return 0


def _review(args: argparse.Namespace) -> int:
    result = review_deck(args.deck, args.game_dirs, shared.runner_of(args), CardDatabase(), swaps=args.swaps, out=args.out, check=not args.no_check)
    shared.printed(result["review"])
    print(f"Written to {result['review']}")
    return 0



COMMANDS = {**dict.fromkeys(_GAME_READERS, _read_game), "game": _game, "pilot": _pilot, "report": _report, "summarize": _summarize, "review": _review}
