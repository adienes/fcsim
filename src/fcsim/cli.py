"""The command line: `fcsim COMMAND ...`.

The file reads in the order of a deck's life: the rules and the cards, a deck, the two suites that measure the auditor
and the pilot, playing a game, reading what was played. Each of those is a section: the function that adds its commands
to the parser, then the function each command runs, which prints and returns the exit status. At the end, `_COMMANDS`
says which function a command is, and `main` runs it and turns an error into a line of JSON on stderr.

What several commands share comes first: the options of a command that asks a model, a game's roles as options give
them, the one budget a run's models share, and how a result is printed. Three commands only read a game and print what
they found (`_GAME_READERS`): to add another is to add a line there. `deck` is the one command with a table of its own
(`_DECK_ACTIONS`), since it is a dozen: those that read a list, those that keep a project, and those that study its
games (`learn`, `lessons`, `rule`).

The file is long and stays one file on purpose: tests of the game's driver stand a fake where `learn_lessons` and
`make_runner` are named here, so a command's function has to find those names in this module.
"""

import argparse
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from . import pilot
from .agents import BACKENDS, Budget, Role, Roles, RunnerError, make_runner, seconds_until_reset
from .agents.roles import STANDS_IN
from .agents.runner import AUDIT_EFFORT
from .audit import Auditor, build, load_scenarios, materials, play, run_suite
from .audit import problems as audit_problems
from .audit import render as render_audits
from .cards import CardDatabase, CardsError, read_decklist, resolve
from .cards.database import default_data_dir
from .cards.edhrec import average_deck, random_commanders
from .cards.search import render as render_search
from .cards.search import search as search_cards
from .play import goldfish, play_pod
from .play.aggregate import aggregate, render_against
from .play.aggregate import compare as compare_games
from .play.aggregate import render as render_aggregate
from .play.hooklib import HookLibrary, describe_cards
from .play.narrative import STYLES, summarize
from .play.pilotlog import pilot_record, render_pilots
from .play.recap import recap
from .play.recap import render as render_recap
from .play.rubric import measure as measure_rubric
from .play.rubric import render as render_rubric
from .play.status import render as render_status
from .play.status import status
from .play import void
from .rules import RulesError, RulesReference
from .workshop import learn as learning
from .workshop.check import check_deck
from .workshop.check import render as render_check
from .workshop.learn import KINDS as LESSON_KINDS
from .workshop.learn import learn as learn_lessons
from .workshop.project import DeckProject, GenericGuide, deck_argument, every_guidance, guidance
from .workshop.rulings import listed as lessons_listed
from .workshop.rulings import render_listed, rule_recorded
from .workshop.review import apply as apply_review
from .workshop.review import review as review_deck

_GUIDE = os.path.join("decks", "_generic", "primer.md")  # how to play Commander well, whatever the deck: every pilot reads it


# ---- what several commands share ---------------------------------------------------------------------------------------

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


def _model_options(parser: argparse.ArgumentParser, *, audited: bool, cost_default: float) -> None:
    """The options of a command that asks a model: which, at what effort, up to what cost, and whether the machine is kept awake."""
    parser.add_argument("--backend", choices=BACKENDS, default="claude", help="Model CLI backend (default: claude)")
    parser.add_argument("--model", help="Model ID for this backend (default: Claude Opus 5.5 or Codex's built-in default)")
    parser.add_argument("--effort", help="Backend reasoning effort, e.g. low, medium, high or xhigh")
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


def _role_options(parser: argparse.ArgumentParser) -> None:
    for role, (options, what) in _ROLE_OPTIONS.items():
        whose = "the players'" if STANDS_IN[role] == "seat" else "the auditor's"
        for option in options:
            default = _ROLE_DEFAULTS.get((role, option))
            parser.add_argument(f"--{role}-{option}", default=default, **({"choices": BACKENDS} if option == "backend" else {}),
                                help=f"{'Reasoning effort' if option == 'effort' else option.capitalize()} for {what} (default: {default or whose})")


def _roles(args: argparse.Namespace, seats: int, budget: Budget) -> Roles:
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


def _budget(args: argparse.Namespace) -> Budget:
    if args.max_calls <= 0:
        raise ValueError("--max-calls must be positive.")
    backends = {args.backend, getattr(args, "audit_backend", None) or args.backend}
    cost = getattr(args, "max_cost", None if "codex" in backends else args.default_max_cost)
    if "codex" in backends and cost is not None:
        raise ValueError("Codex has no USD estimate; choose --max-cost none and bound the run with --max-calls.")
    return Budget(max_calls=args.max_calls, max_cost_usd=cost)


def _runner(args: argparse.Namespace, budget: Budget | None = None, **given):
    """The runner a command's own options ask for (--backend, --model, --effort), on `budget` or on a budget of its
    own. `given` says otherwise for one of them, or adds an option: another effort, a turn's time."""
    return make_runner(**{"backend": args.backend, "model": args.model, "effort": args.effort, "budget": budget or _budget(args), **given})


def _rules_reference() -> RulesReference | None:
    """The pinned rules, for the players and the judge to look things up in; a game is played without them if they cannot be read."""
    try:
        return RulesReference()
    except RulesError:
        return None


def _show(args: argparse.Namespace, result, render) -> None:
    """A command's result: whole, as JSON, with --json; else as `render` tells it."""
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render(result))


def _written(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as out:
        out.write(text)


def _printed(path: str) -> None:
    """Print a file a command has just written: its report, its review, its narrative."""
    with open(path, encoding="utf-8") as text:
        print("\n" + text.read())


# ---- rules: the pinned rules reference ---------------------------------------------------------------------------------

def _rules_parser(commands) -> None:
    rules = commands.add_parser("rules", help="Look up a pinned local rules snapshot")
    rules.add_argument("--directory", help="Rules directory, e.g. games/example/rules")
    rules.add_argument("--version", help="Explicit manifest version (default: the pinned default)")
    rules.add_argument("--as-of", type=date.fromisoformat, help="Check effective date against YYYY-MM-DD")
    rules.add_argument("--allow-future", action="store_true", help="Explicitly permit a not-yet-effective snapshot")
    actions = rules.add_subparsers(dest="action", required=True)
    actions.add_parser("info", help="Verify files and show provenance and entry counts")
    get = actions.add_parser("get", help="Get an exact numbered rule with context")
    get.add_argument("number")
    for name, what in (("lookup", "Whatever the query is: a rule by its number, a glossary term, or else a search"), ("search", "Search the rules' text")):
        action = actions.add_parser(name, help=what)
        action.add_argument("query")
        action.add_argument("--limit", type=int, default=10, help="The most rules to return (default 10)")
    section = actions.add_parser("section", help="Browse a numbered section, with pagination")
    section.add_argument("number")
    section.add_argument("--offset", type=int, default=0, help="The first rule of the section to return (default 0)")
    section.add_argument("--limit", type=int, default=20, help="How many (default 20)")
    glossary = actions.add_parser("glossary", help="Get a glossary entry by its exact term")
    glossary.add_argument("term")
    export = actions.add_parser("export", help="Copy this pin into a new game/reference directory")
    export.add_argument("destination")


def _rules(args: argparse.Namespace) -> int:
    reference = RulesReference(args.directory, version=args.version, as_of=args.as_of,
                               allow_future=args.allow_future)
    match args.action:
        case "info":
            result = reference.info()
        case "get":
            result = reference.get_rule(args.number)
        case "section":
            result = reference.get_section(args.number, offset=args.offset, limit=args.limit)
        case "glossary":
            result = reference.get_glossary(args.term)
        case "search":
            result = reference.search_rules(args.query, limit=args.limit)
        case "lookup":
            result = reference.lookup_rule(args.query, limit=args.limit)
        case "export":
            result = reference.export_snapshot(args.destination)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


# ---- cards: the local card data, and research over it ------------------------------------------------------------------

def _cards_parser(commands) -> None:
    cards = commands.add_parser("cards", help="Manage the local copy of Scryfall's card data")
    card_actions = cards.add_subparsers(dest="action", required=True)
    card_actions.add_parser("update", help="Download Scryfall's current card data and rulings and rebuild the index (the one command here that needs the network, "
                            "with the EDHREC lists of `deck random`, `deck average` and `pod --random-opponents`)")
    card_actions.add_parser("info", help="Show where the card data came from and how old it is")
    searched = card_actions.add_parser("search", help="Card research in Scryfall's search syntax, over the local card data",
                                       description="Example: fcsim cards search 'o:\"from exile\" id<=rwb mv<=3 -t:creature'. Understood: words and "
                                       "\"phrases\" in the name; o: (text or /regex/), t:, kw:, name:; id:/id<=/id= (letters, c, or mardu, jeskai ...); "
                                       "mv, pow, tou, usd, edhrec with = < <= > >=; produces:; is:commander|land|permanent|gamechanger; banned:commander; "
                                       "-term to negate; or; order:edhrec|usd|mv|name, direction:desc; include:illegal. --deck leaves out what a list "
                                       "already runs and keeps to its colour identity.")
    searched.add_argument("query")
    searched.add_argument("--limit", type=int, default=20, help="The most cards to show (default 20)")
    searched.add_argument("--deck", help="A decklist or deck project: stay within its colour identity and leave out cards it already runs")
    searched.add_argument("--names", action="store_true", help="Names only, one a line")
    searched.add_argument("--json", action="store_true", help="The result as JSON, text included")
    show = card_actions.add_parser("show", help="Look up one card by its exact name, as JSON")
    show.add_argument("name")


def _cards(args: argparse.Namespace) -> int:
    if args.action == "search":
        database, query, running = CardDatabase(), args.query, set()
        if args.deck:
            deck = resolve(read_decklist(deck_argument(args.deck)[0]), database)
            running = {card.name for card, _ in deck.cards} | {card.name for card in deck.commanders}
            query = f"{query} id<={''.join(sorted(deck.identity)).lower() or 'c'}"
        result = search_cards(query, database, limit=args.limit + len(running))
        result["cards"] = [card for card in result["cards"] if card["name"] not in running][:args.limit]
        result["total"] -= sum(1 for card in running if card in {c["name"] for c in result["cards"]})
        _show(args, result, lambda found: "\n".join(card["name"] for card in found["cards"]) if args.names else render_search(found))
        return 0
    match args.action:
        case "update":
            result = CardDatabase.update()
        case "info":
            result = CardDatabase().info()
        case "show":
            result = CardDatabase().get(args.name).to_dict()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


# ---- deck: decklists and deck projects ---------------------------------------------------------------------------------

def _deck_parser(commands) -> None:
    deck = commands.add_parser("deck", help="Work with decklists and deck projects")
    deck_actions = deck.add_subparsers(dest="action", required=True)
    check = deck_actions.add_parser("check", help="Legality, composition and shuffle statistics for a decklist; exits 1 if it is not a legal Commander deck")
    check.add_argument("path")
    check.add_argument("--commander", action="append", default=[], metavar="NAME",
                       help="Name a commander the file does not mark; repeat for partners")
    check.add_argument("--trials", type=int, default=5000, help="Shuffle simulation trials (0 to skip)")
    check.add_argument("--turns", type=int, default=10, help="How many turns each simulated game draws (default 10)")
    check.add_argument("--seed", type=int, help="Seed for the shuffles, to get the same numbers again")
    check.add_argument("--json", action="store_true", help="Print the full result as JSON")
    check.add_argument("--verbose", action="store_true", help="List the cards in each role and the policy")
    applied = deck_actions.add_parser("apply", help="Make the ticked swaps of a review; writes a new list, never the old one unless told to")
    applied.add_argument("path")
    applied.add_argument("review")
    where_to = applied.add_mutually_exclusive_group(required=True)
    where_to.add_argument("-o", "--out", help="Where to write the new list")
    where_to.add_argument("--in-place", action="store_true", help="Overwrite the list")
    applied.add_argument("--all", action="store_true", help="Make every proposed swap, ticked or not")
    begun = deck_actions.add_parser("init", help="Make a deck project from a list: the deck's identity, its primer and its lessons, kept across list revisions")
    begun.add_argument("path", help="The list; it is copied, and stays where it is")
    begun.add_argument("--name", help="The project's name (default: the commander's)")
    begun.add_argument("--root", default="decks", help="Where deck projects live (default: decks)")
    revised = deck_actions.add_parser("revise", help="Replace a deck project's list with a new one, as one recorded step: the list is checked, CHANGELOG.md "
                                      "gets the cards in and out, and the lessons and primer sentences that speak of cards now gone are reported; no model call")
    revised.add_argument("project", help="A deck project directory")
    revised.add_argument("new_list", help="The list that replaces current.txt; it stays where it is")
    revised.add_argument("--allow-illegal", action="store_true", help="Take a list that breaks a deck-building rule (size, colour identity, a banned "
                         "card). By default it is refused and nothing is changed")
    revised.add_argument("--strip-primer", action="store_true", help="Delete from primer.md exactly the sentences that name a card no longer in the list, "
                         "and a bullet left empty with them. Nothing is written in their place")
    taught = deck_actions.add_parser("learn", help="Study finished games for piloting lessons and rewrite the project's primer (uses the model)")
    taught.add_argument("project", help="A deck project directory, or `all` for every deck project that played in these games: each learns "
                                        "from its own games, three model calls a project")
    taught.add_argument("game_dirs", nargs="+")
    taught.add_argument("--root", default="decks", help="With `all`: where the projects are (default: decks)")
    taught.add_argument("--max-calls", type=int, default=8, help="Hard limit on model calls, for each project (default 8: a study is three to seven)")
    taught.add_argument("--judge-model", help="Model for the ruling on the lessons that state how a card or a rule works (default: the study's)")
    taught.add_argument("--judge-effort", help="Reasoning effort for that ruling (default: the study's)")
    _model_options(taught, audited=False, cost_default=5.0)
    recorded = deck_actions.add_parser("lessons", help="List the lessons on record, each with how it stands, its games, whether it states how a card or a rule works, "
                                       "whether its evidence rests on an audit finding and what was ruled of it; no model call")
    recorded.add_argument("project", nargs="?", help="A deck project directory, or decks/_generic for the general guide (default: every project under --root)")
    recorded.add_argument("--root", default="decks", help="Where the projects are (default: decks)")
    recorded.add_argument("--kind", action="append", choices=LESSON_KINDS, help="Only lessons of this kind; repeat for several")
    recorded.add_argument("--rules", action="store_true", help="Only lessons that state how a card or a rule works: by their kind, by a rule they cite, or by a "
                          "sentence that says what one of their cards is or does")
    recorded.add_argument("--text", action="store_true", help="Beside each lesson, the text of the cards it names, as a model is shown a card (needs the card data)")
    recorded.add_argument("--evidence", action="store_true", help="Beside each lesson, its evidence")
    recorded.add_argument("--json", action="store_true", help="Print the rows as JSON")
    ruled = deck_actions.add_parser("rule", help="Have the judge rule on the recorded lessons that state how a card or a rule works, from the cards' text and the "
                                    "rules reference and nothing of any game; the rulings are recorded, and a lesson not upheld is no longer taught (uses the model)")
    ruled.add_argument("project", help="A deck project directory, or decks/_generic for the general guide")
    ruled.add_argument("ids", nargs="*", metavar="ID", help="Only these lessons (L004 ...); by default every one that states a rule and has no ruling")
    ruled.add_argument("--again", action="store_true", help="Rule again on lessons that already have a ruling")
    ruled.add_argument("--max-calls", type=int, default=2, help="Hard limit on model calls (default 2: it is one)")
    _model_options(ruled, audited=False, cost_default=3.0)
    described = deck_actions.add_parser("describe", help="Have the auditor write the table's hooks for a deck's cards before its first game, into the "
                                        "hook library: only the cards the library does not describe yet (uses the model)")
    described.add_argument("path", help="A decklist or a deck project")
    described.add_argument("--library", help="The hook library to read and write (default: hooks.json in the data directory, which `pod` and `goldfish` use)")
    described.add_argument("--batch", type=int, default=8, help="Cards to a model call (default 8)")
    described.add_argument("--max-calls", type=int, default=20, help="Hard limit on model calls (default 20: a hundred cards are thirteen)")
    _model_options(described, audited=False, cost_default=10.0)
    sampled = deck_actions.add_parser("random", help="Write EDHREC average decks for commanders drawn at random from its hundred most built")
    sampled.add_argument("--count", type=int, default=3, help="How many commanders (default 3)")
    sampled.add_argument("--seed", type=int, help="Seed for the draw")
    sampled.add_argument("--exclude", action="append", default=[], metavar="COMMANDER", help="Never pick this one; repeat as needed")
    sampled.add_argument("--window", choices=["week", "month", "year"], default="year", help="Popular over the past week, month or two years")
    sampled.add_argument("--out", default="decks", help="Directory to write the lists into")
    average = deck_actions.add_parser("average", help="Write EDHREC's average deck for a commander: a placeholder opponent")
    average.add_argument("commander")
    average.add_argument("--out", help="File to write (default: print)")


def _deck_check(args: argparse.Namespace) -> int:
    result = check_deck(args.path, CardDatabase(), commanders=tuple(args.commander), trials=args.trials,
                        turns=args.turns, seed=args.seed, online=True)
    _show(args, result, lambda checked: render_check(checked, verbose=args.verbose))
    return 0 if result["legal"] else 1


def _deck_init(args: argparse.Namespace) -> int:
    project = DeckProject.init(args.path, CardDatabase(), root=args.root, name=args.name)
    print(f"Made {project.path}: current.txt, primer.md (empty until `fcsim deck learn`), lessons.jsonl, CHANGELOG.md.\n"
          f"Play it with `fcsim pod {project.path} ...`; its pilot is given the primer.")
    return 0


def _deck_revise(args: argparse.Namespace) -> int:
    done = DeckProject(args.project).revise(args.new_list, CardDatabase(), allow_illegal=args.allow_illegal, strip_primer=args.strip_primer, online=True)

    def told(cards: list) -> str:
        return ", ".join(f"{count} {name}" if count > 1 else name for name, count in cards) or "nothing"
    if not done["cards_in"] and not done["cards_out"]:
        print(f"{args.new_list} has the cards {done['project']} already has: nothing was changed.")
    else:
        print(f"{done['project']}/current.txt is now {args.new_list}; CHANGELOG.md has the change.\n"
              f"  in  ({sum(n for _, n in done['cards_in'])}): {told(done['cards_in'])}\n  out ({sum(n for _, n in done['cards_out'])}): {told(done['cards_out'])}")
    for issue in done["issues"]:
        print(f"  ALLOWED THOUGH ILLEGAL: {issue}")
    if done["stale_lessons"]:
        print("Lessons that lean only on cards the list does not run. They are kept in lessons.jsonl, marked stale, and not taught:")
        for lesson in done["stale_lessons"]:
            print(f"  {lesson['id']}{'' if lesson['left_now'] else ' (stale before this revision)'} [{', '.join(lesson['cards'])}] {lesson['claim']}")
    if done["primer"]:
        print("Sentences of primer.md that name a card no longer in the list" + (", now taken out:" if done["stripped"] else
              " (still there: --strip-primer deletes exactly these, and `fcsim deck learn` rewrites the primer):"))
        for sentence in done["primer"]:
            print(f"  line {sentence['line']} [{', '.join(sentence['cards'])}] {sentence['text']}")
    return 0


def _deck_apply(args: argparse.Namespace) -> int:
    decklist, made, refused = apply_review(args.path, args.review, CardDatabase(), everything=args.all)
    for swap in made:
        print(f"cut {swap['cut']}, add {swap['add']}")
    for line in refused:
        print(f"refused: {line}")
    if not made:
        print("No swaps to make: tick the ones you want in the review, or pass --all.")
        return 1
    target = args.path if args.in_place else args.out
    _written(target, decklist.to_mtgo())
    print(f"Wrote {target}; check it with `fcsim deck check {target}`.")
    return 0


def _study(args: argparse.Namespace, project: str, games: list[str], **more) -> dict:
    """One project's study of its games, on a budget of its own. The ruling on the lessons that state a rule is the
    study's own runner's unless a model or an effort is given for it, and then that runner's, on the same budget."""
    budget = _budget(args)
    if args.judge_model or args.judge_effort:
        more["judge"] = _runner(args, budget, model=args.judge_model or args.model, effort=args.judge_effort or args.effort)
    return learn_lessons(project, games, _runner(args, budget), CardDatabase(), **more)


def _deck_lessons(args: argparse.Namespace) -> int:
    books = [guidance(args.project)] if args.project else every_guidance(args.root)
    rows = lessons_listed(books, CardDatabase() if args.text else None, kinds=args.kind, rules_only=args.rules)
    _show(args, rows, lambda found: render_listed(found, text=args.text, evidence=args.evidence))
    return 0


def _deck_rule(args: argparse.Namespace) -> int:
    book = guidance(args.project)
    done = rule_recorded(book, _runner(args, effort=args.effort or AUDIT_EFFORT), CardDatabase(), ids=args.ids, again=args.again, rules=_rules_reference())
    if done["not_rules"]:
        print(f"Not asked about, since they state no rule: {', '.join(done['not_rules'])}.")
    if not done["asked"]:
        print("No lesson on record states a rule and lacks a ruling: nothing was asked." if not args.ids else "Nothing was asked.")
        return 0
    for decision, ids in sorted(done["by_decision"].items()):
        print(f"{decision}: {', '.join(ids)}")
    unanswered = [i for i in done["asked"] if not any(i in ids for ids in done["by_decision"].values())]
    if unanswered:
        print(f"no ruling came back for: {', '.join(unanswered)}. They stay unverified.")
    if any(decision != "upheld" for decision in done["by_decision"]):
        print(f"What was not upheld is kept in lessons.jsonl and no longer taught. {book.path}/primer.md is not rewritten by this command: read it for what it still "
              "says of these, or run `fcsim deck learn` to have it rewritten.")
    print(f"`fcsim deck lessons {book.path} --rules` shows each ruling.")
    return 0


def _deck_learn(args: argparse.Namespace) -> int:
    if args.project != "all":
        result = _study(args, args.project, args.game_dirs)
        print(json.dumps(result, indent=2))
        _printed(os.path.join(args.project, "primer.md"))
        return 0
    # The opponents' pilots meet their decks as strangers too, and a playtest is only as good as the table it is played
    # at. Every project that sat in these games learns from the ones it sat in.
    played: dict[str, list[str]] = {}
    for game_dir in args.game_dirs:
        with open(os.path.join(game_dir, "config.json"), encoding="utf-8") as config:
            for project in json.load(config).get("projects") or []:
                if project and os.path.isfile(os.path.join(args.root, project["deck_id"], "deck.toml")):
                    played.setdefault(os.path.join(args.root, project["deck_id"]), []).append(game_dir)
    if not played:
        raise ValueError(f"No deck project under {args.root} played in these games.")
    changed = False
    for project, games in played.items():   # each on a budget of its own
        result = _study(args, project, games, rewrite_guide=False)
        changed |= bool(result.get("general_added") or result.get("general_validated"))
        print(json.dumps(result, indent=2), flush=True)
    if changed:  # the guide every pilot reads, once, from everything these games taught
        learning.rewrite_generic(GenericGuide(args.root), _runner(args), why=f"after studying {len(args.game_dirs)} game(s) for {len(played)} deck(s)")
    return 0


def _deck_describe(args: argparse.Namespace) -> int:
    database = CardDatabase()
    deck = resolve(read_decklist(deck_argument(args.path)[0]), database)   # a deck given may be a project directory
    if deck.unknown:
        raise ValueError(f"{args.path} has cards the card data does not know: {', '.join(entry.name for entry in deck.unknown[:5])}. Run `fcsim deck check` on it first.")
    library = HookLibrary(args.library or default_data_dir() / "hooks.json", database)
    # The one who describes a card is the auditor, at the effort an audit is made with unless another is asked for.
    runner = _runner(args, effort=args.effort or AUDIT_EFFORT)
    result = describe_cards([card.name for card in [*deck.commanders, *(c for c, _ in deck.cards)]], Auditor(runner, database), library,
                            batch=args.batch, echo=lambda line: print(line, flush=True))
    print(f"{len(result['written'])} of the {len(result['asked'])} cards asked about are now in {library.path}; {result['already']} needed nothing written."
          + (f" Left out by the auditor, to be written by the first audit that meets them: {', '.join(n for n in result['asked'] if n not in result['written'])}."
             if len(result["written"]) < len(result["asked"]) else "")
          + (f" Still fewer hooks than their text has abilities: {', '.join(result['incomplete'])}." if result["incomplete"] else ""))
    return 0


def _deck_random(args: argparse.Namespace) -> int:
    database, written = CardDatabase(), []
    for pick in random_commanders(args.count, seed=args.seed, exclude=tuple(args.exclude), window=args.window):
        target = os.path.join(args.out, f"{pick['slug']}.txt")
        os.makedirs(args.out, exist_ok=True)
        _written(target, average_deck(pick["name"], page_slug=pick["slug"]))
        checked = check_deck(target, database, trials=0, online=True)
        written.append(target)
        print(f"{pick['name']} ({pick['decks']:,} decks on EDHREC) -> {target}: " + ("legal" if checked["legal"] else
              "; ".join(issue["message"] for issue in checked["issues"])))
    print(" ".join(written))
    return 0


def _deck_average(args: argparse.Namespace) -> int:
    text = average_deck(args.commander)
    if args.out:
        _written(args.out, text)
        print(f"Wrote {args.out}: {sum(int(line.split()[0]) for line in text.splitlines() if line)} cards")
    else:
        print(text, end="")
    return 0


_DECK_ACTIONS = {"check": _deck_check, "init": _deck_init, "revise": _deck_revise, "apply": _deck_apply, "learn": _deck_learn, "lessons": _deck_lessons,
                 "rule": _deck_rule, "describe": _deck_describe, "random": _deck_random, "average": _deck_average}


def _deck(args: argparse.Namespace) -> int:
    return _DECK_ACTIONS[args.action](args)


# ---- audit and pilot-suite: the two suites, each a measure of one model's work ------------------------------------------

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
    _model_options(suite, audited=False, cost_default=10.0)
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
        _written(args.out, json.dumps(report, indent=2, ensure_ascii=False))
    _show(args, report, lambda whole: render({"results": [], "summary": whole["summary"]}))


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
    report = run_suite(Auditor(_runner(args), database), chosen,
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
    shown.add_argument("--guide", default=_GUIDE, metavar="FILE|none", help=f"The general guide in the pilot's prompt (default: {_GUIDE}, if it exists)")
    shown.add_argument("--tools", action="store_true", help="Also print each tool of the session as the server describes it: the pilot's manual, some 3,000 words")
    actions.add_parser("check", help="Play every scenario's written right line and wrong line and say which scenarios do not tell them apart; no model call")
    run = actions.add_parser("run", help="Put scenarios to a pilot using a local model CLI login, and score what it does from the table")
    run.add_argument("--only", nargs="+", metavar="ID", help="Run just these scenarios")
    run.add_argument("--tier", choices=tiers)
    run.add_argument("--repeat", type=int, default=1, metavar="K", help="Run each scenario K times and report how often it passed: one decision is noisy")
    run.add_argument("--guide", default=_GUIDE, metavar="FILE|none", help=f"The general guide in the pilot's prompt (default: {_GUIDE}, if it exists); "
                     "run with two guides, or with none, to see what a guide is worth")
    run.add_argument("--triage-model", help="Model for the quick questions a game asks without tools (default: the pilot's model)")
    run.add_argument("--triage-effort", default="low", help="Reasoning effort for those questions, as `fcsim pod` has it (default: low)")
    _model_options(run, audited=False, cost_default=20.0)
    run.add_argument("--max-calls", type=int, default=150, metavar="N", help="Hard limit on model calls for this run (default 150; a scenario is one to four)")
    run.add_argument("--keep", metavar="DIR", help="Keep each scenario's game directory (journal, transcript) under DIR")
    run.add_argument("--json", action="store_true", help="Print the full report as JSON")
    run.add_argument("--out", help="Also write the full report, with what each run did, to this JSON file")


def _guide(path: str) -> str:
    """The general guide's text: none when asked for none, or when the default is not there; a file named and missing is an error."""
    if path.lower() == "none" or (path == _GUIDE and not os.path.isfile(path)):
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
    rules = _rules_reference()
    if args.action == "show":
        scenario = _named(scenarios, args.scenario, "pilot-suite")
        print(pilot.show(scenario, database, generic=_guide(args.guide), rules=rules, manual=args.tools))
        print("\n=== NOT SHOWN TO THE PILOT: what its outcome is checked for\n" + json.dumps(scenario["expect"], indent=2))
        return 0
    chosen = _chosen(scenarios, args, "pilot-suite")
    if args.repeat < 1:
        raise ValueError("--repeat must be positive.")
    budget = _budget(args)   # the pilot's runner has a turn's time; the quick questions of a game go to one of their own
    runner, quick = _runner(args, budget, timeout=1800), _runner(args, budget, model=args.triage_model or args.model, effort=args.triage_effort)
    report = pilot.run_suite(chosen, runner, database, quick=quick, repeat=args.repeat, generic=_guide(args.guide), rules=rules, out_root=args.keep,
                             progress=None if args.json else lambda r: print(pilot.render({"results": [r], "summary": None}), flush=True))
    report["summary"]["guide"] = args.guide if _guide(args.guide) else None
    _suite_report(args, report, pilot.render)
    summary = report["summary"]
    return 0 if summary["runs"] and summary["passes"] == summary["runs"] and not summary["stopped"] else 1


# ---- goldfish and pod: playing a game ----------------------------------------------------------------------------------

_NO_BACKGROUND = ("Wait for each turn's audit before the next turn begins. By default it is asked while the next turn is played, when nothing "
                  "that arrived needs describing first, and its verdict is applied where a player would next have priority")


def _play_parsers(commands) -> None:
    fish = commands.add_parser("goldfish", help="An agent pilots a deck alone, audited")
    fish.add_argument("deck", help="A decklist or a deck project")
    fish.add_argument("--turns", type=int, default=5,
                      help="Pilot turns to play. Past five or so a real game would have had interaction.")
    fish.add_argument("--seed", type=int, help="Seed for the shuffle (default: drawn at random and recorded)")
    _model_options(fish, audited=True, cost_default=15.0)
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
    _role_options(pod)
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
    pod.add_argument("--games", type=int, default=1, help="Play this many games of the same pod, with seeds counting up from --seed")
    pod.add_argument("--parallel", type=int, default=2, help="With --games, how many to play at once (default 2)")
    _model_options(pod, audited=True, cost_default=40.0)
    pod.add_argument("--max-calls", type=int, default=120, help="Hard limit on model calls for this game")
    pod.add_argument("--out", default="games", help="Directory to create the game directory in (default: games)")


def _played(report: dict) -> int:
    """A game is over or has stopped: its report, where everything is, and the exit status."""
    _printed(f"{report['directory']}/report.md")
    print(f"Everything is in {report['directory']}")
    return 0 if not report["stopped"] else 1


def _goldfish(args: argparse.Namespace) -> int:
    budget = _budget(args)
    report = goldfish(args.deck, _runner(args, budget, timeout=1800),
                      _runner(args, budget, backend=args.audit_backend or args.backend, model=args.audit_model, effort=args.audit_effort), CardDatabase(),
                      turns=args.turns, seed=args.seed, out_root=args.out, rules=_rules_reference(),
                      hook_library=default_data_dir() / "hooks.json", background_audits=not args.no_background_audits)
    return _played(report)


def _random_opponents(args: argparse.Namespace) -> list[str]:
    """Opponents drawn from EDHREC's most built commanders, other than the ones already at the table: each a deck project
    like any other, so that the next pilot of the same commander is given what the last ones learned. Drawn again, an
    opponent plays the list and the primer it has."""
    mine = tuple(entry.name for path in args.decks for entry in read_decklist(deck_argument(path)[0]).commanders)
    drawn = []
    for pick in random_commanders(args.random_opponents, seed=args.seed, exclude=mine):
        os.makedirs("decks", exist_ok=True)
        target, project = os.path.join("decks", f"{pick['slug']}.txt"), os.path.join("decks", pick["slug"])
        if not os.path.isfile(os.path.join(project, "current.txt")):
            if not os.path.isfile(target):
                _written(target, average_deck(pick["name"], page_slug=pick["slug"]))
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
    budget, rules = _budget(args), _rules_reference()
    resume, cycles, rewind_to = args.resume, args.cycles, args.rewind_to if args.resume else None
    cap = _rounds_begun(resume) - 1 + cycles if resume else cycles   # the round the game is to end with, however often it is taken up again
    while True:
        report = play_pod(args.decks, _roles(args, len(args.decks), budget), CardDatabase(), cycles=cycles,
                          seed=args.seed, out_root=args.out, rules=rules, resume=resume, audit_every=args.audit_every,
                          allow_illegal=args.allow_illegal, background_audits=not args.no_background_audits,
                          hook_library=default_data_dir() / "hooks.json", shuffle_seats=not args.keep_seating,
                          rewind_to=rewind_to, rewind_because=args.because, generic_guide=_GUIDE)
        wait = seconds_until_reset(str(report["stopped"] or "")) if args.wait_for_limit else None
        if wait is None:
            break
        # The second batch lost two games to the limit an hour in, and they sat stopped until somebody looked. A game taken
        # up again goes through the same resume as any other: the journal is replayed, and the audit it is owed is made.
        print(f"The session limit is reached; waiting {wait // 60} minutes for it to reset, then taking the game up again.", flush=True)
        time.sleep(wait)
        resume, rewind_to = report["directory"], None
        args.decks = report["seats"]
        cycles = max(cap - (_rounds_begun(resume) - 1), 1)
    return _played(report)


def _rounds_begun(game_dir: str) -> int:
    """Which of its own turns the active player of a stopped game is in: a resumed game counts its rounds from there."""
    with open(os.path.join(game_dir, "state.json"), encoding="utf-8") as state:
        game = json.load(state)
    return max(int(game["seats"][game["turn"]["active"]]["turns_taken"]), 1)


_AS_A_CHILD = [sys.executable, "-c", "import sys; from fcsim.cli import main; sys.exit(main(sys.argv[1:]))"]   # this command line, in a process of its own


def _pods(args: argparse.Namespace, argv: list[str]) -> int:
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


def _stay_awake() -> None:
    """On macOS, keep the machine from idle sleep for as long as this process lives. Only when asked: with --stay-awake
    or FCSIM_STAY_AWAKE=1. A laptop on battery sleeps within minutes of its owner leaving, and the second pod lost
    ninety minutes to it: model calls simply stop, and the monotonic clock that times them stops too, so nothing
    shows. Whether to trade that for a machine that does not sleep is its owner's to decide, each time."""
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---- reading games: what is made of a game once it is played, or while it is --------------------------------------------

# The commands that read one game's directory and print what they found, with no model: what computes it, what tells it, and
# what --help says of it. Each takes the game directory and --json.
_GAME_READERS = {
    "status": (status, render_status, "Where a game stands, where its time went and how the players' calls ran; works while it is being played"),
    "recap": (recap, render_recap, "What happened in a game, on one screen, from its journal: who won or who stands where, each elimination and what "
                                   "caused it, the biggest swings, each commander's casts, the clock and the cost; no model call"),
    "rubric": (measure_rubric, render_rubric, "Score a game against the table-quality rubric, from its log; no model call"),
}


def _after_parsers(commands) -> None:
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
    _model_options(story, audited=False, cost_default=5.0)

    reviewed = commands.add_parser("review", help="Review how a deck fared in its games and propose a few swaps (uses the model)")
    reviewed.add_argument("deck", help="The decklist that was played")
    reviewed.add_argument("game_dirs", nargs="+", help="Games it played in; run `fcsim summarize` on them first for a better review")
    reviewed.add_argument("--swaps", type=int, default=5, help="The most swaps to propose")
    reviewed.add_argument("--out", help="Where to write the review (default: beside the list, as <list>.review.md)")
    reviewed.add_argument("--no-check", action="store_true", help="Skip the second pass that checks the review's facts against the record")
    reviewed.add_argument("--max-calls", type=int, default=5, help="Hard limit on model calls for this run")
    _model_options(reviewed, audited=False, cost_default=5.0)


def _read_game(args: argparse.Namespace) -> int:
    compute, render, _ = _GAME_READERS[args.command]
    _show(args, compute(args.game_dir), render)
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
    _show(args, {**record, "seats": [record["seats"][i] for i in wanted]}, lambda _: render_pilots(record, wanted))
    return 0


def _report(args: argparse.Namespace) -> int:
    if args.against:
        _show(args, compare_games(args.game_dirs, args.against), render_against)
    else:
        _show(args, aggregate(args.game_dirs), lambda result: render_aggregate(result, deck=args.deck))
    return 0


def _summarize(args: argparse.Namespace) -> int:
    result = summarize(args.game_dir, _runner(args), CardDatabase(), style=args.style)
    _printed(result["narrative"])
    print(f"Written to {result['narrative']}")
    return 0


def _review(args: argparse.Namespace) -> int:
    result = review_deck(args.deck, args.game_dirs, _runner(args), CardDatabase(), swaps=args.swaps, out=args.out, check=not args.no_check)
    _printed(result["review"])
    print(f"Written to {result['review']}")
    return 0


# ---- the parser, the commands and main ---------------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fcsim")
    commands = parser.add_subparsers(dest="command", required=True)
    for add in (_rules_parser, _cards_parser, _deck_parser, _audit_parser, _pilot_suite_parser, _play_parsers, _after_parsers):
        add(commands)
    return parser


_COMMANDS = {"rules": _rules, "cards": _cards, "deck": _deck, "audit": _audit, "pilot-suite": _pilot_suite, "goldfish": _goldfish, "pod": _pod,
             **dict.fromkeys(_GAME_READERS, _read_game), "game": _game, "pilot": _pilot, "report": _report, "summarize": _summarize, "review": _review}


def _error_code(error: Exception, command: str) -> str:
    """Where an error came from: the card data, the rules reference or a model where the exception says so, and
    otherwise the command that was run (a file it could not read, an argument it could not use)."""
    return next((code for kind, code in ((CardsError, "cards_error"), (RulesError, "rules_error"), (RunnerError, "model_error"))
                 if isinstance(error, kind)), f"{command}_error")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if hasattr(args, "stay_awake"):  # the commands that ask a model, and so can run for hours
        if args.stay_awake or os.environ.get("FCSIM_STAY_AWAKE") == "1":
            _stay_awake()
        elif sys.platform == "darwin":
            print("The machine may go to sleep while this runs, and the run stops while it sleeps; pass --stay-awake or set "
                  "FCSIM_STAY_AWAKE=1 to keep it awake.", file=sys.stderr, flush=True)
    if args.command == "pod" and args.games > 1 and not args.resume:
        return _pods(args, list(argv) if argv is not None else sys.argv[1:])
    try:
        return _COMMANDS[args.command](args)
    except (CardsError, RulesError, RunnerError, ValueError, OSError) as exc:
        print(json.dumps({"error": {"code": _error_code(exc, args.command), "message": str(exc)}}), file=sys.stderr)
        return 2
