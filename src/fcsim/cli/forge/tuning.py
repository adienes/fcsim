"""Runs of many games to a purpose: a deck evolved, its swaps screened, the pilot measured."""

from __future__ import annotations

import argparse
from pathlib import Path

from ...forge.tuning.calibrate import read_pilots, render_pilots, run_pilots
from ...forge.tuning.compare import read_compare, render_compare, run_compare
from ...forge.tuning.config import EvolutionConfig, TuningConfig
from ...forge.tuning.evolve import run_evolution
from ...forge.tuning.evolved import render_evolution_report
from ...forge.tuning.lists import load_pool_file
from ...forge.tuning.screen import parse_slots, read_screen, render_screen, run_screen
from .. import shared
from .options import play_options, play_settings


def _constraints(parser: argparse.ArgumentParser) -> None:
    """What every list of the run must be."""
    parser.add_argument("--target-bracket", type=int, default=3, help="WotC Dec 2026 bracket ceiling (1-5, or 0 for none; default 3)")
    parser.add_argument("--lock", action="append", default=[], metavar="CARD", help="A card that is never cut (repeatable)")
    parser.add_argument("--lock-file", help="Text file of cards that are never cut")
    parser.add_argument("--land-bounds", type=_land_bounds, default="34,40", metavar="MIN,MAX", help="Allowed land count (default 34,40; 'none' to disable)")


def _land_bounds(text: str) -> tuple[int, int] | None:
    if text.strip().lower() == "none":
        return None
    low, high = map(int, text.split(","))
    return low, high


def _constraints_of(args: argparse.Namespace) -> dict:
    return {"target_bracket": args.target_bracket or None, "land_bounds": args.land_bounds,
            "locked_cards": frozenset([*args.lock, *(load_pool_file(args.lock_file) if args.lock_file else ())])}


def _numbers(text: str) -> tuple[int, ...]:
    return tuple(int(number) for number in text.split(",") if number.strip())


def parsers(actions) -> None:
    evo = actions.add_parser(
        "evolve",
        help="Evolutionary / genetic Commander deck optimizer with CRN, Successive Halving, attribution-guided mutations, and Dec 2026 bracket compliance",
    )
    evo.add_argument("base_deck", help="Base decklist or deck project to evolve")
    evo.add_argument("--pool", required=True, help="Text file of candidate pool cards (one per line or MTGO decklist format)")
    evo.add_argument("--opponents", nargs="+", required=True, help="At least 3 opponent decklists or deck projects")
    evo.add_argument("--out", required=True, help="Output / checkpoint directory for evolution generations")
    evo.add_argument("--generations", type=int, default=5, help="Number of generations to run (default 5)")
    evo.add_argument("--population", type=int, default=6, help="Population size per generation (default 6)")
    evo.add_argument("--elites", type=int, default=2, help="Top elites preserved each generation (default 2)")
    evo.add_argument("--stage-games", type=_numbers, default="4,8", help="Comma-separated Successive Halving game schedule per stage (default 4,8)")
    evo.add_argument("--swaps", type=_numbers, default="1,3", help="Min,max card swaps per mutation (default 1,3)")
    evo.add_argument("--confirm-games", type=int, default=40,
                     help="Games the final best and the base deck each play on the same fresh seeds and pods, for a paired "
                     "difference with its standard error; 0 to skip (default 40)")
    evo.add_argument("--confirm-against", type=Path, default=None, metavar="DECK",
                     help="Confirm the final best against this deck (same commanders) instead of the base: an earlier list, "
                          "when the run starts from a revised one")
    evo.add_argument("--pod-games", type=int, default=0, metavar="N",
                     help="Split each stage's games into pods of about N games, each against its own opponents and seeds "
                          "(every candidate on the same ones), and play candidates at once up to --workers games; "
                          "default 0: a stage is one pod, candidates one at a time")
    evo.add_argument("--crossover-rate", type=float, default=0.4, help="Fraction of non-elite offspring built by package crossover (default 0.4)")
    evo.add_argument("--no-preserve-roles", action="store_true", help="Allow unrestricted cross-role card swaps")
    evo.add_argument("--allow-invalid-base", action="store_true",
                     help="Evolve a base deck that fails validation (size, singleton, locks, lands, bracket) instead of "
                     "stopping before any game; mutations then repair what swaps can")
    evo.add_argument("--borda-weight", type=float, default=0.6, help="Weight on avg Borda vs win rate in fitness (default 0.6)")
    evo.add_argument("--seed", type=int, default=42, help="Base RNG seed for evolution and CRN pods (default 42)")
    _constraints(evo)
    play_options(evo, seats="all", workers=4, max_calls=3000, stream=True, effort="low")
    evo.set_defaults(run=_evolve)

    scr = actions.add_parser(
        "screen",
        help="Which of many one-for-one swaps help a deck: every game flips a coin for each contested slot, and each swap is measured over the games its slot was seen in",
    )
    scr.add_argument("base_deck", nargs="?", help="Decklist or deck project holding every slot's old card (not needed with --report)")
    scr.add_argument("--slots", metavar="FILE", help="Text file, one slot a line: 'Old Card -> New Card' ('A + B -> C + D' swaps a package whole)")
    scr.add_argument("--opponents", nargs="+", default=[], help="At least 3 opponent decklists or deck projects; each pair of games takes the next three")
    scr.add_argument("--out", required=True, help="Directory for the games; the same command again goes on from them, and a larger --games adds to them")
    scr.add_argument("--games", type=int, default=480, help="Games to play, in pairs that flip every slot (default 480)")
    scr.add_argument("--dry-run", action="store_true", help="Check every list the slots make and save the design, playing nothing")
    scr.add_argument("--report", action="store_true", help="Show the effects over the games in --out so far, playing nothing")
    scr.add_argument("--seed", type=int, default=42, help="Seed of the coin flips, shuffles and opponents (default 42)")
    _constraints(scr)
    play_options(scr, seats="all", workers=4, max_calls=3000, stream=True, effort="low")
    scr.set_defaults(run=_screen)

    com = actions.add_parser("compare", help="Which of two lists of a deck does better: each pod is played once with either, on the same seed and seats")
    com.add_argument("deck", nargs="?", help="The new list: a decklist or deck project (not needed with --report)")
    com.add_argument("old", nargs="?", help="The list it is compared with, of the same commander")
    com.add_argument("--opponents", nargs="+", default=[], help="At least 3 opponent decklists or deck projects; each pod takes the next three")
    com.add_argument("--out", required=True, help="Directory for the games; the same command again goes on from them, and a larger --pods adds to them")
    com.add_argument("--pods", type=int, default=20, help="Pods to play, two games each (default 20)")
    com.add_argument("--report", action="store_true", help="Show the result over the games in --out so far, playing nothing")
    com.add_argument("--seed", type=int, default=42, help="Seed of the seats, shuffles and opponents (default 42)")
    play_options(com, seats="all", workers=4, max_calls=3000, stream=True, effort="low")
    com.set_defaults(run=_compare)

    pil = actions.add_parser(
        "pilots",
        help="How much the pilot matters: --model plays one seat a game, drawn at random, and --opponent-model the others",
    )
    pil.add_argument("deck", nargs="?", help="Decklist or deck project in every pod, whoever plays it (not needed with --report)")
    pil.add_argument("--opponents", nargs="+", default=[], help="At least 3 opponent decklists or deck projects; each game takes the next three")
    pil.add_argument("--out", required=True, help="Directory for the games; the same command again goes on from them, and a larger --games adds to them")
    pil.add_argument("--games", type=int, default=64, help="Games to play, in blocks of four that seat --model once at each place at the table (default 64)")
    pil.add_argument("--report", action="store_true", help="Show the result over the games in --out so far, playing nothing")
    pil.add_argument("--seed", type=int, default=42, help="Seed of the seats, shuffles and opponents (default 42)")
    play_options(pil, seats="all", workers=4, max_calls=3000, stream=True, effort="low")
    pil.set_defaults(run=_pilots)


def _given(args: argparse.Namespace, deck: str) -> dict:
    """What every run is given, as `TuningConfig` takes it."""
    return {"base_deck": Path(deck), "opponents": [Path(p) for p in args.opponents], "out_dir": Path(args.out), "seed": args.seed, **play_settings(args)}


def _evolve(args: argparse.Namespace) -> None:
    same = ("generations", "elites", "crossover_rate", "stage_games", "confirm_games", "confirm_against", "pod_games", "borda_weight", "allow_invalid_base")
    config = EvolutionConfig(**_given(args, args.base_deck), **_constraints_of(args), **{name: getattr(args, name) for name in same},
                             pool_cards=load_pool_file(args.pool), population_size=args.population, swaps_per_mutation=(args.swaps[0], args.swaps[-1]),
                             preserve_roles=not args.no_preserve_roles)
    shared.show(args, run_evolution(config), render_evolution_report)
    print(f"\nSaved evolution run to {config.out_dir}")


def _screen(args: argparse.Namespace) -> None:
    if args.report:
        return shared.show(args, read_screen(args.out), render_screen)
    if not args.base_deck or not args.slots or not args.opponents:
        raise ValueError("Give the base deck, --slots FILE and --opponents (or --report, for the games already in --out).")
    if args.primers:
        raise ValueError("--primers is not supported here: a slot's list has no primer, and its opponents would have theirs.")
    slots = parse_slots(Path(args.slots).read_text(encoding="utf-8"))
    config = TuningConfig(**_given(args, args.base_deck), **_constraints_of(args))
    return shared.show(args, run_screen(config, slots, args.games, dry_run=args.dry_run), render_screen)


def _compare(args: argparse.Namespace) -> None:
    if args.report:
        return shared.show(args, read_compare(args.out), render_compare)
    if not args.deck or not args.old or not args.opponents:
        raise ValueError("Give the two lists and --opponents (or --report, for the games already in --out).")
    return shared.show(args, run_compare(TuningConfig(**_given(args, args.deck)), Path(args.old), args.pods), render_compare)


def _pilots(args: argparse.Namespace) -> None:
    if args.report:
        return shared.show(args, read_pilots(args.out), render_pilots)
    if not args.deck or not args.opponents:
        raise ValueError("Give the deck in every pod and --opponents (or --report, for the games already in --out).")
    if args.pilot != "llm" or args.llm.strip().lower() != "all":
        raise ValueError("Every seat is played by a model here: --pilot llm and --llm all.")
    if not (args.opponent_model or args.opponent_backend or args.opponent_effort):
        raise ValueError("Say who plays the other seats: --opponent-model (or --opponent-backend, --opponent-effort).")
    if args.primers:
        raise ValueError("--primers is not supported here.")
    return shared.show(args, run_pilots(TuningConfig(**_given(args, args.deck)), args.games), render_pilots)
