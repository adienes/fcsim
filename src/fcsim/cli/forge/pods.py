"""Pods on Forge: setting it up, checking lists, playing games, and reading and tagging what was played."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ...cards import CardDatabase, read_decklist
from ...forge.analysis.against import render_against
from ...forge.analysis.aggregate import aggregate_forge
from ...forge.analysis.report import render_report
from ...forge.batch.pod import play_batch
from ...forge.batch.replay import render_replay, replay
from ...forge.batch.settings import PlaySettings
from ...forge.engine.install import ensure_bridge_compiled, find_java_bin, forge_dir, forge_jar, forge_workdir
from ...forge.engine.worker import ForgeWorker
from ...forge.tuning.rules import CardFacts, DeckRules
from ...workshop.archetypes import infer_deck_tags
from ...workshop.project import deck_argument
from ...workshop.tags import normalize_tags, read_deck_combos, read_deck_tags, write_deck_tags
from .. import shared
from ..play import random_opponents
from .options import forge_option, play_options, play_settings


def parsers(actions) -> None:
    setup = actions.add_parser("setup", help="Verify Java 17+, local MTG Forge fork build, and compile the Java bridge")
    forge_option(setup)
    setup.set_defaults(run=_setup)

    check = actions.add_parser("check", help="Check that every card in one or more decklists exists in MTG Forge's card database")
    check.add_argument("decks", nargs="+", help="Decklists or deck projects to check against Forge")
    forge_option(check)
    check.set_defaults(run=_check)

    pod = actions.add_parser("pod", help="Run 1 to N games of a custom 2-4 player Commander pod on Forge with any mix of LLM and Forge AI seats")
    pod.add_argument("decks", nargs="*", help="Two to four decklists or deck projects")
    pod.add_argument("--random-opponents", type=int, default=0, metavar="N", help="Add N random EDHREC opponents")
    pod.add_argument("--games", type=int, default=1, help="Number of games to simulate (default 1)")
    pod.add_argument("--ai-sim", action="store_true", help="Enable Forge's hybrid lookahead simulation on AI seats (stronger AI, slightly slower)")
    pod.add_argument("--seed", type=int, help="Base RNG seed (game i uses seed + i)")
    pod.add_argument("--keep-seating", action="store_true", help="Keep seat order as passed instead of shuffling per game")
    pod.add_argument("--latin-square", action="store_true", help="Run games in balanced 4-seat Latin-Square rotation blocks (each deck plays every seat 0..3 once per pod seed)")
    pod.add_argument("--compact-jsonl", action="store_true", help="Stream results into sharded results-NNN.jsonl files instead of creating per-game directories")
    pod.add_argument("--allow-illegal", action="store_true", help="Allow lists with Commander legality errors")
    pod.add_argument("--primer", action="append", metavar="DECK", default=[], help="Include primer.md for a specific deck project")
    pod.add_argument("--save-logs", action="store_true", default=None, help="Save full Forge text logs for every game")
    pod.add_argument("--no-logs", dest="save_logs", action="store_false", help="Skip saving Forge text logs (faster for huge bulk sims)")
    pod.add_argument("--out", default="games", help="Output root directory (default: games)")
    play_options(pod, seats="0", workers=1, max_calls=1800, stream=False, effort="medium")
    pod.set_defaults(run=_pod)

    rpl = actions.add_parser("replay", help="Play a recorded game again on Forge, every pilot giving the answers it gave: to look into a game, at no cost")
    rpl.add_argument("path", help="The game's own folder, or its batch's")
    rpl.add_argument("--game", help="Which game of a batch with several (game-003)")
    rpl.add_argument("--questions", metavar="N[,N...]", help="Print these questions as the pilot saw them, board and all: by their lines in the game's decisions log, from 0; or 'all'")
    rpl.add_argument("--out", default="games/replays", help="Where the game played again goes (default: games/replays)")
    forge_option(rpl)
    rpl.set_defaults(run=_replay)

    rep = actions.add_parser("report", help="Aggregate and compare Forge sim batches or game directories")
    rep.add_argument("paths", nargs="+", help="One or more Forge batch directories, game directories, result.json, or .jsonl files")
    rep.add_argument("--deck", help="Show unconfounded draw-turn stratified card attribution, play rate, and opponent-tag matchups for this deck")
    rep.add_argument("--by-tag", action="store_true", help="Show archetype tags over the opponents' seats (the --deck deck's left out): win rate against each game's expectation, z over games, Holm p")
    rep.add_argument("--against", nargs="+", metavar="PATH", help="Second set of Forge games/batches for A/B comparison")
    rep.add_argument("--json", action="store_true", help="Print full JSON")
    rep.add_argument("--pool-lists", action="store_true",
                     help="One row per deck name and pilot, pooling the lists it was played with (a tuning run's "
                          "variants), so each card is measured over every list that ran it; by default each list is a row")
    rep.set_defaults(run=_report)

    tg = actions.add_parser("tags", help="Inspect, infer, or update non-disjoint archetype tags in deck.toml")
    tg.add_argument("decks", nargs="+", help="One or more deck projects or decklists")
    tg.add_argument("--set", dest="set_tags", help="Comma-separated tags to write into deck.toml (e.g. spellslinger,extra-turns,combo)")
    tg.add_argument("--infer", action="store_true", help="Infer tags from commander, decklist, and primer (add --write to save)")
    tg.add_argument("--write", action="store_true", help="Persist inferred tags into deck.toml")
    tg.set_defaults(run=_tags)


def _setup(args: argparse.Namespace) -> None:
    java = find_java_bin("java")
    javac = find_java_bin("javac")
    root = forge_dir(args.forge_dir)
    jar = forge_jar(root)
    workdir = forge_workdir(root)
    build = ensure_bridge_compiled(root)
    print(f"Java:        {java}")
    print(f"Javac:       {javac}")
    print(f"Forge dir:   {root}")
    print(f"Forge jar:   {jar}")
    print(f"Forge cwd:   {workdir}")
    print(f"Bridge dir:  {build}")
    with ForgeWorker(root) as worker:
        print(f"Worker boot: OK ({worker.boot_ms} ms)")


def _check(args: argparse.Namespace) -> int:
    facts, all_ok = CardFacts(CardDatabase()), True
    with ForgeWorker(args.forge_dir) as worker:
        for given in args.decks:
            path, _ = deck_argument(given)
            listed = read_decklist(path)
            names = list(dict.fromkeys(entry.name for entry in (*listed.commanders, *listed.main)))
            found = worker.check_cards(names)
            missing, renamed = found.get("missing") or [], found.get("renamed") or {}
            # The same bracket the evolution enforces: Game Changers, extra turns, land denial and declared combos
            bracket = DeckRules(commanders=(), facts=facts, combos=read_deck_combos(path)).bracket(names)
            tags = read_deck_tags(path)
            print(f"{given:<36} {found['found']}/{found['total']} in Forge  [{f'MISSING {len(missing)}' if missing else 'OK'}]  "
                  f"B{bracket['min_bracket']} {bracket['bracket_name']} ({bracket['gc_count']} GC"
                  + (f", {bracket['pfm_count']} PFM" if bracket["pfm_count"] else "") + ")" + (f"  tags={','.join(tags)}" if tags else "")
                  + (f"  ({', '.join(bracket['unchecked'])} unchecked)" if bracket["unchecked"] else ""))
            for line in (*bracket["reasons"], *missing):
                print(f"  - {line}")
            for asked, shown in renamed.items():
                print(f"  ~ {asked} loads as a printing named {shown!r}, the name its pilot will see")
            all_ok = all_ok and not missing and not renamed
    return 0 if all_ok else 1


def _project_name(given: str) -> str:
    path = Path(given)
    return path.parent.name if path.name == "current.txt" else path.name


def _pod(args: argparse.Namespace) -> None:
    decks = [*args.decks, *(random_opponents(args) if args.random_opponents else ())]
    primers = args.primers or frozenset(map(_project_name, args.primer))
    settings = PlaySettings(**play_settings(args) | {"primers": primers}, shuffle_seats=not args.keep_seating, latin_square=args.latin_square,
                            allow_illegal=args.allow_illegal, ai_simulation=args.ai_sim, compact_jsonl=args.compact_jsonl, save_logs=args.save_logs)
    summary = play_batch(decks, CardDatabase(), settings, games=args.games, seed=args.seed, out_root=args.out)
    print()
    shared.show(args, summary, render_report)
    print(f"\nSaved to {summary['directory']}")


def _replay(args: argparse.Namespace) -> None:
    wanted = range(10**9) if args.questions == "all" else {int(n) for n in (args.questions or "").split(",") if n.strip()}

    def watch(n: int, frame: dict) -> None:
        if n in wanted:
            print(f"QUESTION {n}: {json.dumps(frame, ensure_ascii=False)}", flush=True)

    summary = replay(args.path, game_id=args.game, out=args.out, watch=watch, forge_root=Path(args.forge_dir) if args.forge_dir else None)
    print("\n" + render_replay(summary))


def _report(args: argparse.Namespace) -> None:
    def of(paths: list[str]) -> dict:
        return aggregate_forge(paths, focus=args.deck, pool_lists=args.pool_lists)

    if args.against:
        shared.show(args, {"a": of(args.paths), "b": of(args.against)}, lambda both: render_against(both["a"], both["b"]))
    else:
        shared.show(args, of(args.paths), lambda summary: render_report(summary, deck=args.deck, by_tag=args.by_tag))


def _tags(args: argparse.Namespace) -> None:
    for given in args.decks:
        path, project = deck_argument(given)
        if project is None and (args.set_tags is not None or (args.infer and args.write)):
            raise ValueError(f"{given} is not a deck project directory (no deck.toml).")
        if args.set_tags is not None:
            said, tags = "tags", write_deck_tags(project.path, normalize_tags(args.set_tags.split(",")))
        elif args.infer:
            listed = read_decklist(path)
            said, tags = "inferred", infer_deck_tags([e.name for e in listed.commanders], [e.name for e in listed.main],
                                                     primer=project.primer() if project is not None else "")
            if args.write:
                tags = write_deck_tags(project.path, tags)
        else:
            said, tags = "tags", read_deck_tags(path)
        print(f"{given:<36} {said} = {tags}")
