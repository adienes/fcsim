"""`fcsim rules` and `fcsim cards`: the pinned rules reference, and the local card data with research over it."""

from __future__ import annotations

import argparse
import json
from datetime import date

from ..cards import CardDatabase, read_decklist, resolve
from ..cards.search import render as render_search
from ..cards.search import search as search_cards
from ..rules import RulesReference
from ..workshop.project import deck_argument
from . import shared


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
        shared.show(args, result, lambda found: "\n".join(card["name"] for card in found["cards"]) if args.names else render_search(found))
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



def parsers(commands) -> None:
    _rules_parser(commands)
    _cards_parser(commands)


COMMANDS = {"rules": _rules, "cards": _cards}
