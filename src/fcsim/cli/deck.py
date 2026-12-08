"""`fcsim deck`: a dozen actions on a decklist or a deck project. Those that read a list (`check`, `apply`, `random`,
`average`), those that keep a project (`init`, `revise`, `describe`), and those that study its games (`learn`,
`lessons`, `rule`). `_ACTIONS` says which function each is."""

from __future__ import annotations

import argparse
import json
import os

from ..agents.runner import AUDIT_EFFORT
from ..audit import Auditor
from ..cards import CardDatabase, read_decklist, resolve
from ..cards.database import default_data_dir
from ..cards.edhrec import average_deck, random_commanders
from ..play.hooklib import HookLibrary, describe_cards
from ..workshop import learn as learning
from ..workshop.check import check_deck
from ..workshop.check import render as render_check
from ..workshop.learn import KINDS as LESSON_KINDS
from ..workshop.learn import learn as learn_lessons
from ..workshop.project import DeckProject, GenericGuide, deck_argument, every_guidance, guidance
from ..workshop.review import apply as apply_review
from ..workshop.rulings import listed as lessons_listed
from ..workshop.rulings import render_listed, rule_recorded
from . import shared


def parsers(commands) -> None:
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
    shared.model_options(taught, audited=False, cost_default=5.0)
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
    shared.model_options(ruled, audited=False, cost_default=3.0)
    described = deck_actions.add_parser("describe", help="Have the auditor write the table's hooks for a deck's cards before its first game, into the "
                                        "hook library: only the cards the library does not describe yet (uses the model)")
    described.add_argument("path", help="A decklist or a deck project")
    described.add_argument("--library", help="The hook library to read and write (default: hooks.json in the data directory, which `pod` and `goldfish` use)")
    described.add_argument("--batch", type=int, default=8, help="Cards to a model call (default 8)")
    described.add_argument("--max-calls", type=int, default=20, help="Hard limit on model calls (default 20: a hundred cards are thirteen)")
    shared.model_options(described, audited=False, cost_default=10.0)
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
    shared.show(args, result, lambda checked: render_check(checked, verbose=args.verbose))
    return 0 if result["legal"] else 1


def _deck_init(args: argparse.Namespace) -> int:
    project = DeckProject.init(args.path, CardDatabase(), root=args.root, name=args.name)
    print(f"Made {project.path}: current.txt, primer.md (empty until `fcsim deck learn`), lessons.jsonl, CHANGELOG.md.\n"
          f"Play it with `fcsim pod {project.path} ...`; with `--primers` its pilot is given the primer.")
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
    shared.written(target, decklist.to_mtgo())
    print(f"Wrote {target}; check it with `fcsim deck check {target}`.")
    return 0


def _study(args: argparse.Namespace, project: str, games: list[str], **more) -> dict:
    """One project's study of its games, on a budget of its own. The ruling on the lessons that state a rule is the
    study's own runner's unless a model or an effort is given for it, and then that runner's, on the same budget."""
    budget = shared.budget_of(args)
    if args.judge_model or args.judge_effort:
        more["judge"] = shared.runner_of(args, budget, model=args.judge_model or args.model, effort=args.judge_effort or args.effort)
    return learn_lessons(project, games, shared.runner_of(args, budget), CardDatabase(), **more)


def _deck_lessons(args: argparse.Namespace) -> int:
    books = [guidance(args.project)] if args.project else every_guidance(args.root)
    rows = lessons_listed(books, CardDatabase() if args.text else None, kinds=args.kind, rules_only=args.rules)
    shared.show(args, rows, lambda found: render_listed(found, text=args.text, evidence=args.evidence))
    return 0


def _deck_rule(args: argparse.Namespace) -> int:
    book = guidance(args.project)
    done = rule_recorded(book, shared.runner_of(args, effort=args.effort or AUDIT_EFFORT), CardDatabase(), ids=args.ids, again=args.again, rules=shared.rules_reference())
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
        shared.printed(os.path.join(args.project, "primer.md"))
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
        learning.rewrite_generic(GenericGuide(args.root), shared.runner_of(args), why=f"after studying {len(args.game_dirs)} game(s) for {len(played)} deck(s)")
    return 0


def _deck_describe(args: argparse.Namespace) -> int:
    database = CardDatabase()
    deck = resolve(read_decklist(deck_argument(args.path)[0]), database)   # a deck given may be a project directory
    if deck.unknown:
        raise ValueError(f"{args.path} has cards the card data does not know: {', '.join(entry.name for entry in deck.unknown[:5])}. Run `fcsim deck check` on it first.")
    library = HookLibrary(args.library or default_data_dir() / "hooks.json", database)
    # The one who describes a card is the auditor, at the effort an audit is made with unless another is asked for.
    runner = shared.runner_of(args, effort=args.effort or AUDIT_EFFORT)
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
        shared.written(target, average_deck(pick["name"], page_slug=pick["slug"]))
        checked = check_deck(target, database, trials=0, online=True)
        written.append(target)
        print(f"{pick['name']} ({pick['decks']:,} decks on EDHREC) -> {target}: " + ("legal" if checked["legal"] else
              "; ".join(issue["message"] for issue in checked["issues"])))
    print(" ".join(written))
    return 0


def _deck_average(args: argparse.Namespace) -> int:
    text = average_deck(args.commander)
    if args.out:
        shared.written(args.out, text)
        print(f"Wrote {args.out}: {sum(int(line.split()[0]) for line in text.splitlines() if line)} cards")
    else:
        print(text, end="")
    return 0


_ACTIONS = {"check": _deck_check, "init": _deck_init, "revise": _deck_revise, "apply": _deck_apply, "learn": _deck_learn, "lessons": _deck_lessons,
                 "rule": _deck_rule, "describe": _deck_describe, "random": _deck_random, "average": _deck_average}


def _deck(args: argparse.Namespace) -> int:
    return _ACTIONS[args.action](args)



COMMANDS = {"deck": _deck}
