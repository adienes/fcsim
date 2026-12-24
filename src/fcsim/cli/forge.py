"""CLI commands for the MTG Forge + LLM simulator: `fcsim forge setup|check|pod|report|evolve|screen|pilots|puzzles|counterfact`."""

from __future__ import annotations

import argparse
from pathlib import Path

from ..agents import BACKENDS, make_runner
from ..agents.stream import SESSION_TURNS
from ..cards import CardDatabase, read_decklist
from ..forge import judge, puzzles, workshop
from ..forge.evolve import classify_deck_bracket
from ..forge import (
    EvolutionConfig,
    ForgeWorker,
    aggregate_forge,
    ensure_bridge_compiled,
    find_java_bin,
    forge_dir,
    forge_jar,
    forge_workdir,
    infer_deck_tags,
    load_counterfactuals,
    load_pool_file,
    normalize_tags,
    parse_slots,
    parse_swap_spec,
    play_forge_batch,
    read_deck_combos,
    read_deck_tags,
    read_pilots,
    read_screen,
    render_against,
    render_counterfactual_report,
    render_evolution_report,
    render_pilots,
    render_report,
    render_screen,
    run_counterfactual_batch,
    run_evolution,
    run_pilots,
    run_screen,
    summarize_counterfactuals,
    write_deck_tags,
)
from ..workshop.project import deck_argument
from . import play as play_cli
from . import shared


def _play_options(parser: argparse.ArgumentParser) -> None:
    """How a tuning run's games are played, whatever it makes of them (`evolve`, `screen`, `pilots`)."""
    parser.add_argument("--llm", default="all", metavar="SEATS", help="Which seats use an LLM pilot (default 'all')")
    parser.add_argument("--pilot", choices=["llm", "random"], default="llm", help="Pilot mode ('llm' or 'random')")
    parser.add_argument("--workers", type=int, default=4, help="Parallel Forge workers (default 4)")
    parser.add_argument("--max-rounds", type=int, default=15, help="Round cap per game (default 15)")
    parser.add_argument("--timeout", type=int, default=1800, help="Forge engine timeout per game in seconds (default 1800)")
    parser.add_argument("--watchdog", type=float, default=None, metavar="SEC", help="Hard wall-clock watchdog per game")
    parser.add_argument("--primers", action="store_true", default=False, help="Include deck primers (default off: they measured no better than none)")
    parser.add_argument("--no-primers", dest="primers", action="store_false", help="Disable deck primers")
    parser.add_argument("--stream-json", action="store_true", default=True, help="Use persistent stream-json sessions (default on)")
    parser.add_argument("--no-stream-json", dest="stream_json", action="store_false", help="Disable persistent stream-json sessions")
    parser.add_argument("--session-turns", type=int, default=SESSION_TURNS, help=f"Max decisions per stream-json session (default {SESSION_TURNS})")
    parser.add_argument("--max-calls", type=int, default=3000,
                     help="Max LLM calls for the whole run, counted across resumes as --max-cost is (default 3000)")
    parser.add_argument("--heap-mb", type=int, default=2048, help="JVM heap MB per Forge worker (default 2048)")
    parser.add_argument("--forge-dir", help="Path to local MTG Forge fork checkout")
    parser.add_argument("--opponent-backend", choices=BACKENDS, help="Backend for opponent LLM seats")
    parser.add_argument("--opponent-model", help="Model for opponent LLM seats")
    parser.add_argument("--opponent-effort", help="Effort for opponent LLM seats")
    parser.add_argument("--wait-for-limit", action="store_true", help="Wait for subscription limit reset instead of stopping")


def _puzzles(args: argparse.Namespace) -> int:
    library = Path(getattr(args, "library", "puzzles"))
    if args.puzzles_action == "survey":
        puzzles.survey([Path(g) for g in args.games], Path(args.out), limit=args.limit, seed=args.seed, workers=args.workers,
                       bridge=Path(args.bridge) if args.bridge else None)
        return 0
    if args.puzzles_action == "build":
        rows = puzzles.worth_proving(puzzles.read_journal(Path(args.survey) / "survey.jsonl"))
        if args.names:
            rows = [r for r in rows if r["name"] in args.names]
        puzzles.build(Path(args.survey), library, rows, workers=args.workers, max_seconds=args.max_seconds)
        return 0
    if args.puzzles_action == "compose":
        workshop.compose_many(Path(args.journal), hours=args.hours, minutes=args.minutes, workers=args.workers, tag=args.tag, only=args.themes)
        return 0
    if args.puzzles_action == "published":
        workshop.prove_published(Path(args.journal), max_seconds=args.max_seconds, workers=args.workers)
        return 0
    if args.puzzles_action == "design":
        workshop.prove_designed([Path(f) for f in args.files], Path(args.journal), max_seconds=args.max_seconds, workers=args.workers, hours=args.hours)
        return 0
    if args.puzzles_action == "sharpen":
        workshop.sharpen(Path(args.designed), Path(args.journal), minutes=args.minutes, times=args.times, workers=args.workers, hours=args.hours, only=args.names)
        return 0
    if args.puzzles_action == "gather":
        chosen = workshop.gather([Path(c) for c in args.composed], Path(args.published), Path(args.designed), Path(args.out), workers=args.workers)
        print(f"{len(chosen)} puzzles, no two alike")
        if not args.dry_run:
            workshop.write_suite(chosen, library)
        return 0
    if args.puzzles_action == "show":
        print(puzzles.render_puzzle(puzzles.read_puzzle(library / f"{args.id}.json"), solution=args.solution))
        return 0
    found = [puzzles.read_puzzle(p) for p in sorted(library.glob("*.json"))]
    if getattr(args, "named", None):
        names = (library / f"{args.named}.txt").read_text(encoding="utf-8").split()
        found = [p for p in found if p["id"] in names]
    if args.puzzles_action == "choose":
        chosen = puzzles.choose_set(found)
        print(puzzles.render_library(chosen))
        if not args.dry_run:
            (library / "core.txt").write_text("".join(f"{p['id']}\n" for p in chosen), encoding="utf-8")
        return 0
    if args.puzzles_action == "list":
        print(puzzles.render_library(found))
        return 0
    if args.puzzles_action == "play":
        rows = puzzles.read_journal(Path(args.out) / "attempts.jsonl")
        if not args.report:
            budget = shared.budget_of(args)
            wanted = [p for p in found if not args.ids or p["id"] in args.ids]

            def runner():
                return make_runner(args.backend, model=args.model, effort=args.effort, budget=budget, timeout=1800, persistent=True)

            for play, some in ((judge.play_set, [p for p in wanted if "book" in p["proof"]]), (puzzles.play_library, [p for p in wanted if "book" not in p["proof"]])):
                if some:
                    rows = play(some, Path(args.out), runner, repeat=args.repeat, workers=args.workers)
        print(puzzles.render_attempts(rows, found))
        return 0
    broken = 0
    with ForgeWorker(one_core=True) as worker:
        for puzzle in found:
            if args.ids and puzzle["id"] not in args.ids:
                continue
            proof = puzzles.check_puzzle(worker, puzzle)
            broken += not proof.won
            print(f"{puzzle['id']}: {proof.why} ({proof.runs} games)" + "".join(f"\n  {r}" for r in proof.refutation))
    return 1 if broken else 0


def _play_settings(args: argparse.Namespace) -> dict:
    """`_play_options` and the model options, as `EvolutionConfig` takes them."""
    budget = shared.budget_of(args)  # --max-cost is SUPPRESSed when not given: the shared default decides
    return {
        "pilot": args.pilot, "llm_seats": args.llm, "workers": args.workers, "max_rounds": args.max_rounds,
        "timeout": args.timeout, "watchdog": args.watchdog, "primers": args.primers, "stream_json": args.stream_json,
        "session_turns": args.session_turns, "heap_mb": args.heap_mb,
        "forge_root": Path(args.forge_dir) if args.forge_dir else None,
        "backend": args.backend, "model": args.model, "effort": args.effort,
        "max_calls": budget.max_calls, "max_cost_usd": budget.max_cost_usd,
        "opponent_backend": args.opponent_backend, "opponent_model": args.opponent_model,
        "opponent_effort": args.opponent_effort, "wait_for_limit": args.wait_for_limit,
    }


def _constraints(args: argparse.Namespace) -> tuple[int | None, tuple[int, int] | None, set[str]]:
    """The bracket ceiling, the land bounds and the locked cards every list of a tuning run must meet."""
    land_bounds: tuple[int, int] | None = None
    if str(args.land_bounds).strip().lower() != "none":
        low, high = (int(x) for x in args.land_bounds.split(","))
        land_bounds = (low, high)
    locked = set(args.lock)
    if args.lock_file:
        locked.update(load_pool_file(args.lock_file))
    return args.target_bracket or None, land_bounds, locked


def parsers(commands) -> None:
    forge = commands.add_parser(
        "forge",
        help="Fast, rules-enforced Commander playtesting and bulk sims on MTG Forge + optional LLM seats",
    )
    sub = forge.add_subparsers(dest="forge_action", required=True)

    setup = sub.add_parser("setup", help="Verify Java 17+, local MTG Forge fork build, and compile the Java bridge")
    setup.add_argument("--forge-dir", help="Path to local MTG Forge fork checkout (default: ../forge or $FCSIM_FORGE_DIR)")
    setup.add_argument("--rebuild", action="store_true", help="Force recompile of the Java bridge")

    chk = sub.add_parser("check", help="Check that every card in one or more decklists exists in MTG Forge's card database")
    chk.add_argument("decks", nargs="+", help="Decklists or deck projects to check against Forge")
    chk.add_argument("--forge-dir", help="Path to local MTG Forge fork checkout")

    pod = sub.add_parser(
        "pod",
        help="Run 1 to N games of a custom 2-4 player Commander pod on Forge with any mix of LLM and Forge AI seats",
    )
    pod.add_argument("decks", nargs="*", help="Two to four decklists or deck projects")
    pod.add_argument("--random-opponents", type=int, default=0, metavar="N", help="Add N random EDHREC opponents")
    pod.add_argument("--games", type=int, default=1, help="Number of games to simulate (default 1)")
    pod.add_argument("--workers", type=int, default=1, help="Parallel persistent Forge JVM workers (default 1)")
    pod.add_argument(
        "--llm",
        default="0",
        metavar="SEATS",
        help="Which seats use an LLM pilot: 'none' (pure Forge AI bulk sim), '0' (first deck only, default), '0,1', 'all', or a deck name substring like 'gandalf'",
    )
    pod.add_argument(
        "--pilot",
        choices=["llm", "random"],
        default="llm",
        help="Who answers the seats --llm names: 'llm' (a model, default) or 'random' (a seeded random choice among the "
        "legal options Forge lists: no model calls; a baseline and a fuzzer for the bridge)",
    )
    pod.add_argument("--ai-sim", action="store_true", help="Enable Forge's hybrid lookahead simulation on AI seats (stronger AI, slightly slower)")
    pod.add_argument("--max-rounds", "--cycles", dest="max_rounds", type=int, default=15, help="Round cap before declaring a draw (default 15)")
    pod.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="Per-game limit on Forge's own time, in seconds (default 1800; 0 for none): the game ends as a draw, win "
        "condition 'Timeout', at the next turn, step or spell after it. Time waiting for an LLM pilot's answers does not count",
    )
    pod.add_argument("--seed", type=int, help="Base RNG seed (game i uses seed + i)")
    pod.add_argument("--keep-seating", action="store_true", help="Keep seat order as passed instead of shuffling per game")
    pod.add_argument("--latin-square", action="store_true", help="Run games in balanced 4-seat Latin-Square rotation blocks (each deck plays every seat 0..3 once per pod seed)")
    pod.add_argument("--watchdog", type=float, default=None, metavar="SEC", help="Hard per-game wall-clock watchdog timeout in seconds (kills and respawns a wedged Forge JVM)")
    pod.add_argument("--compact-jsonl", action="store_true", help="Stream results into sharded results-NNN.jsonl files instead of creating per-game directories")
    pod.add_argument("--allow-illegal", action="store_true", help="Allow lists with Commander legality errors")
    pod.add_argument("--primers", action="store_true", help="Include each deck project's primer.md in its LLM system prompt")
    pod.add_argument("--primer", action="append", metavar="DECK", default=[], help="Include primer.md for a specific deck project")
    pod.add_argument("--save-logs", action="store_true", default=None, help="Save full Forge text logs for every game")
    pod.add_argument("--no-logs", dest="save_logs", action="store_false", help="Skip saving Forge text logs (faster for huge bulk sims)")
    pod.add_argument("--heap-mb", type=int, default=2048, help="JVM heap size per Forge worker in MB (default 2048)")
    pod.add_argument("--forge-dir", help="Path to local MTG Forge fork checkout")
    pod.add_argument("--out", default="games", help="Output root directory (default: games)")
    pod.add_argument("--max-calls", type=int, default=1800, help="Hard limit on total LLM calls across the run (default 1800)")
    pod.add_argument("--opponent-backend", choices=BACKENDS, help="Backend for non-seat-0 LLM seats (default: inherit --backend)")
    pod.add_argument("--opponent-model", help="Model for non-seat-0 LLM seats (default: inherit --model if same backend)")
    pod.add_argument("--opponent-effort", help="Effort for non-seat-0 LLM seats (default: inherit --effort)")
    pod.add_argument(
        "--stream-json",
        action="store_true",
        help="Use persistent `stream-json` sessions per pilot seat (claude/agy) to avoid cold CLI startup and reuse prompt cache",
    )
    pod.add_argument(
        "--session-turns",
        type=int,
        default=SESSION_TURNS,
        help=f"Max decisions per persistent stream-json session before recycling (default {SESSION_TURNS}: past it a Haiku 5.5 "
        "session's prompts cross the 100,000-token price tier)",
    )
    pod.add_argument(
        "--wait-for-limit",
        action="store_true",
        help="If a pilot's subscription limit is reached (Claude Code's session limit, Antigravity's quota), wait for it to "
        "reset and go on; by default the game it came in is recorded as stopped and the rest of the batch is not played",
    )
    pod.add_argument("--json", action="store_true", help="Print full aggregate JSON")
    shared.model_options(pod, audited=False, cost_default=10.0, effort_default="medium")

    rep = sub.add_parser("report", help="Aggregate and compare Forge sim batches or game directories")
    rep.add_argument("paths", nargs="+", help="One or more Forge batch directories, game directories, result.json, or .jsonl files")
    rep.add_argument("--deck", help="Show unconfounded draw-turn stratified card attribution, play rate, and opponent-tag matchups for this deck")
    rep.add_argument("--by-tag", action="store_true", help="Show archetype tags over the opponents' seats (the --deck deck's left out): win rate against each game's expectation, z over games, Holm p")
    rep.add_argument("--against", nargs="+", metavar="PATH", help="Second set of Forge games/batches for A/B comparison")
    rep.add_argument("--json", action="store_true", help="Print full JSON")
    rep.add_argument("--pool-lists", action="store_true",
                     help="One row per deck name and pilot, pooling the lists it was played with (a tuning run's "
                          "variants), so each card is measured over every list that ran it; by default each list is a row")

    tg = sub.add_parser("tags", help="Inspect, infer, or update non-disjoint archetype tags in deck.toml")
    tg.add_argument("decks", nargs="+", help="One or more deck projects or decklists")
    tg.add_argument("--set", dest="set_tags", help="Comma-separated tags to write into deck.toml (e.g. spellslinger,extra-turns,combo)")
    tg.add_argument("--infer", action="store_true", help="Infer tags from commander, decklist, and primer (add --write to save)")
    tg.add_argument("--write", action="store_true", help="Persist inferred tags into deck.toml")

    evo = sub.add_parser(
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
    evo.add_argument("--stage-games", default="4,8", help="Comma-separated Successive Halving game schedule per stage (default 4,8)")
    evo.add_argument("--swaps", default="1,3", help="Min,max card swaps per mutation (default 1,3)")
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
    evo.add_argument("--target-bracket", type=int, default=3, help="WotC Dec 2026 bracket ceiling (1-5, or 0 for none; default 3)")
    evo.add_argument("--lock", action="append", default=[], metavar="CARD", help="Card name that mutations must never cut (repeatable)")
    evo.add_argument("--lock-file", help="Text file of card names to lock from cutting")
    evo.add_argument("--land-bounds", default="34,40", help="Allowed land count min,max (default 34,40; 'none' to disable)")
    evo.add_argument("--no-preserve-roles", action="store_true", help="Allow unrestricted cross-role card swaps")
    evo.add_argument("--allow-invalid-base", action="store_true",
                     help="Evolve a base deck that fails validation (size, singleton, locks, lands, bracket) instead of "
                     "stopping before any game; mutations then repair what swaps can")
    evo.add_argument("--borda-weight", type=float, default=0.6, help="Weight on avg Borda vs win rate in fitness (default 0.6)")
    evo.add_argument("--seed", type=int, default=42, help="Base RNG seed for evolution and CRN pods (default 42)")
    _play_options(evo)
    evo.add_argument("--json", action="store_true", help="Print full evolution state JSON")
    shared.model_options(evo, audited=False, cost_default=10.0, effort_default="low")

    scr = sub.add_parser(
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
    scr.add_argument("--target-bracket", type=int, default=3, help="WotC Dec 2026 bracket ceiling (1-5, or 0 for none; default 3)")
    scr.add_argument("--lock", action="append", default=[], metavar="CARD", help="Card no slot may cut (repeatable)")
    scr.add_argument("--lock-file", help="Text file of cards no slot may cut")
    scr.add_argument("--land-bounds", default="34,40", help="Allowed land count min,max (default 34,40; 'none' to disable)")
    scr.add_argument("--seed", type=int, default=42, help="Seed of the coin flips, shuffles and opponents (default 42)")
    _play_options(scr)
    scr.add_argument("--json", action="store_true", help="Print the full summary as JSON")
    shared.model_options(scr, audited=False, cost_default=10.0, effort_default="low")

    pil = sub.add_parser(
        "pilots",
        help="How much the pilot matters: --model plays one seat a game, drawn at random, and --opponent-model the others",
    )
    pil.add_argument("deck", nargs="?", help="Decklist or deck project in every pod, whoever plays it (not needed with --report)")
    pil.add_argument("--opponents", nargs="+", default=[], help="At least 3 opponent decklists or deck projects; each game takes the next three")
    pil.add_argument("--out", required=True, help="Directory for the games; the same command again goes on from them, and a larger --games adds to them")
    pil.add_argument("--games", type=int, default=64, help="Games to play, in blocks of four that seat --model once at each place at the table (default 64)")
    pil.add_argument("--report", action="store_true", help="Show the result over the games in --out so far, playing nothing")
    pil.add_argument("--seed", type=int, default=42, help="Seed of the seats, shuffles and opponents (default 42)")
    _play_options(pil)
    pil.add_argument("--json", action="store_true", help="Print the full summary as JSON")
    shared.model_options(pil, audited=False, cost_default=10.0, effort_default="low")

    puz = sub.add_parser("puzzles", help="Endgame puzzles from recorded games: a win to find, proved to hold whatever the opponents do")
    steps = puz.add_subparsers(dest="puzzles_action", required=True)
    find = steps.add_parser("survey", help="Save the board at the start of each recorded game's last turns, and say which wins need no luck")
    find.add_argument("games", nargs="+", help="Directories of recorded games (batches with decisions/ and logs/)")
    find.add_argument("--out", default="games/puzzles/survey", help="Where the boards go (default games/puzzles/survey); the same command again goes on")
    find.add_argument("--bridge", help="Compiled classes of the bridge version the games were played on, if it is not the present one")
    find.add_argument("--limit", type=int, help="Only the first N games of the order --seed draws")
    find.add_argument("--seed", type=int, default=1, help="Seed of the order the games are taken in (default 1)")
    make = steps.add_parser("build", help="Prove surveyed wins against every defence, and add each one that holds to the library")
    make.add_argument("names", nargs="*", help="Surveyed games by name (default: all, those with most opponents and plays first)")
    make.add_argument("--survey", default="games/puzzles/survey", help="The survey to take them from (default games/puzzles/survey)")
    make.add_argument("--max-seconds", type=float, default=600.0, help="Give up a proof after this long (default 600)")
    comp = steps.add_parser("compose", help="Make puzzles: positions drawn to a theme, solved against every defence, and changed until most ways to play them lose")
    comp.add_argument("themes", nargs="*", help="Themes by part of their name (default: all)")
    comp.add_argument("--hours", type=float, default=1.0, help="Begin no more after this long (default 1)")
    comp.add_argument("--minutes", type=float, default=5.0, help="Time for each (default 5)")
    comp.add_argument("--tag", default="r", help="Names the seeds: another tag gives other puzzles (default r)")
    publ = steps.add_parser("published", help="Solve the puzzles that come with Forge, whose solutions are not given")
    publ.add_argument("--max-seconds", type=float, default=240.0, help="Give one up after this long (default 240)")
    desi = steps.add_parser("design", help="Say of positions somebody thought up whether each is won against every defence, how, and how hard it is")
    desi.add_argument("files", nargs="+", help='JSON lists of {"name", "idea", "me", "them"}, each side with "life" and its zones as lists of cards')
    desi.add_argument("--max-seconds", type=float, default=60.0, help="Give one up after this long (default 60)")
    shar = steps.add_parser("sharpen", help="Make proved designs harder: decoys, more answers, a land or some life more or less, as compose does to what it draws")
    shar.add_argument("names", nargs="*", help="Designs by part of their name (default: all)")
    shar.add_argument("--minutes", type=float, default=8.0, help="Time for each (default 8)")
    shar.add_argument("--times", type=int, default=2, help="How often each, with other changes (default 2)")
    shar.add_argument("--journal", default="games/puzzles/composed/sharpened.jsonl", help="Where the results go")
    gath = steps.add_parser("gather", help="Measure all that was composed and solved the same way, and make the suite of the hard ones, no two alike")
    gath.add_argument("--dry-run", action="store_true", help="Write no puzzles")
    comp.add_argument("--journal", default="games/puzzles/composed/composed.jsonl", help="Journal of the composed positions")
    gath.add_argument("--composed", nargs="+", default=["games/puzzles/composed/composed.jsonl", "games/puzzles/composed/sharpened.jsonl"], help="Journals of the composed positions")
    for step in (publ, gath):
        step.add_argument("--published" if step is gath else "--journal", default="games/puzzles/published.jsonl", help="Journal of the published ones")
    for step in (desi, shar):
        step.add_argument("--hours", type=float, help="Begin no more after this long (default: until all are done)")
    for step in (desi, shar, gath):
        step.add_argument("--designed" if step is not desi else "--journal", default="games/puzzles/designed.jsonl", help="Journal of the designed ones")
    gath.add_argument("--out", default="games/puzzles/gathered", help="Directory for what was measured and checked")
    for step in (find, make, comp, publ, desi, shar, gath):
        step.add_argument("--workers", type=int, default=3, help="Forge JVMs, a core and a third each (default 3)")
    listed = steps.add_parser("list", help="The library, the shortest lines first")
    shown = steps.add_parser("show", help="One puzzle as its player sees it")
    shown.add_argument("id")
    shown.add_argument("--solution", action="store_true", help="With the plays that win")
    core = steps.add_parser("choose", help="Pick a varied benchmark set from the library, and write it to core.txt there")
    core.add_argument("--dry-run", action="store_true", help="Show the set without writing it")
    again = steps.add_parser("check", help="Prove puzzles again, after a change to Forge or the bridge")
    again.add_argument("ids", nargs="*", help="Puzzles by id (default: all)")
    tried = steps.add_parser("play", help="A model plays the library: shown each board and asked for its next move, told nothing of a win")
    tried.add_argument("ids", nargs="*", help="Puzzles by id (default: all)")
    tried.add_argument("--out", required=True, help="Directory for the attempts; the same command again goes on from them")
    tried.add_argument("--repeat", type=int, default=1, help="Attempts at each puzzle (default 1)")
    tried.add_argument("--report", action="store_true", help="Show the result of the attempts in --out so far, asking nothing")
    tried.add_argument("--workers", type=int, default=3, help="Attempts at once (default 3)")
    tried.add_argument("--max-calls", type=int, default=3000, help="Hard limit on model calls in this run (default 3000)")
    shared.model_options(tried, audited=False, cost_default=10.0)
    for step in (listed, tried):
        step.add_argument("--set", dest="named", help="Only the puzzles named in this file of the library, e.g. core")
    for step in (make, listed, shown, core, again, tried, gath):
        step.add_argument("--library", default="puzzles", help="The library's directory (default puzzles)")

    cf = sub.add_parser(
        "counterfact",
        help="Multi-slot amortized Branch-at-Draw ('Ghost-Card Counterfactuals') via GameCopier for fast 1-card swap testing (Forge's AI in every seat, never an LLM)",
    )
    cf.add_argument("decks", nargs="*", help="Two to four decklists or deck projects (first deck is the target deck by default)")
    cf.add_argument("--summarize", nargs="+", metavar="PATH", help="Summarize existing counterfactuals.jsonl file(s) or batch directories instead of running new games")
    cf.add_argument("--random-opponents", type=int, default=0, metavar="N", help="Add N random EDHREC opponents")
    cf.add_argument("--swap", action="append", default=[], metavar="OUT->IN", help="Candidate 1-card swap 'Out Card -> In Card' (repeatable)")
    cf.add_argument("--target", type=int, default=0, help="0-based index of the deck being tuned (default 0)")
    cf.add_argument("--games", type=int, default=20, help="Number of base games to run (default 20)")
    cf.add_argument("--workers", type=int, default=1, help="Parallel persistent Forge JVM workers (default 1)")
    cf.add_argument("--ai-sim", action="store_true", help="Enable Forge hybrid lookahead simulation on AI seats")
    cf.add_argument("--max-rounds", type=int, default=15, help="Round cap before declaring a draw (default 15)")
    cf.add_argument("--timeout", type=int, default=600, help="Base game timeout in seconds (default 600)")
    cf.add_argument("--branch-timeout", type=int, default=300, help="Per-branch timeout in seconds (default 300)")
    cf.add_argument("--untouched-rate", type=float, default=0.2, metavar="Q",
                    help="Share of games in which a swap the base game never touched is also played from the start, since "
                         "Forge's AI plans from the whole list (default 0.2; 0 assumes those games unchanged, a bias)")
    cf.add_argument("--watchdog", type=float, default=None, metavar="SEC", help="Hard wall-clock watchdog timeout in seconds")
    cf.add_argument("--seed", type=int, help="Base RNG seed")
    cf.add_argument("--keep-seating", action="store_true", help="Keep seat order fixed instead of shuffling")
    cf.add_argument("--latin-square", action="store_true", help="Run games in balanced Latin-Square seat rotation blocks")
    cf.add_argument("--allow-illegal", action="store_true", help="Allow lists with Commander legality errors")
    cf.add_argument("--alpha", type=float, default=0.05, help="mSPRT always-valid significance level (default 0.05)")
    cf.add_argument("--tau", type=float, default=0.15, help="mSPRT mixing prior scale (default 0.15)")
    cf.add_argument("--heap-mb", type=int, default=2048, help="JVM heap size per Forge worker in MB (default 2048)")
    cf.add_argument("--forge-dir", help="Path to local MTG Forge fork checkout")
    cf.add_argument("--out", default="games", help="Output root directory (default: games)")
    cf.add_argument("--json", action="store_true", help="Print full JSON")


def _project_name(given: str) -> str:
    p = Path(given)
    return p.parent.name if p.name == "current.txt" else p.name


def _run_forge(args: argparse.Namespace) -> int:
    action = args.forge_action
    if action == "setup":
        java = find_java_bin("java")
        javac = find_java_bin("javac")
        root = forge_dir(args.forge_dir)
        jar = forge_jar(root)
        workdir = forge_workdir(root)
        build = ensure_bridge_compiled(root, force=args.rebuild)
        print(f"Java:        {java}")
        print(f"Javac:       {javac}")
        print(f"Forge dir:   {root}")
        print(f"Forge jar:   {jar}")
        print(f"Forge cwd:   {workdir}")
        print(f"Bridge dir:  {build}")
        with ForgeWorker(root) as worker:
            print(f"Worker boot: OK ({worker.boot_ms} ms)")
        return 0

    if action == "check":
        card_db = CardDatabase()
        with ForgeWorker(args.forge_dir) as worker:
            all_ok = True
            for raw in args.decks:
                path, _ = deck_argument(raw)
                dl = read_decklist(path)
                names = list(dict.fromkeys([e.name for e in dl.commanders] + [e.name for e in dl.main]))
                res = worker.check_cards(names)
                missing = res.get("missing") or []
                status = "OK" if not missing else f"MISSING {len(missing)}"
                # the same bracket the evolver enforces: Game Changers, extra turns, land denial and declared combos
                br = classify_deck_bracket(names, card_db=card_db, combos=read_deck_combos(path))
                tags = read_deck_tags(path)
                tag_str = f"  tags={','.join(tags)}" if tags else ""
                pfm_str = f", {br['pfm_count']} PFM" if br["pfm_count"] else ""
                unchecked = f"  ({', '.join(br['unchecked'])} unchecked)" if br["unchecked"] else ""
                print(
                    f"{raw:<36} {res['found']}/{res['total']} in Forge  [{status}]  "
                    f"B{br['min_bracket']} {br['bracket_name']} ({br['gc_count']} GC{pfm_str}){tag_str}{unchecked}"
                )
                for reason in br["reasons"]:
                    print(f"  - {reason}")
                if missing:
                    all_ok = False
                    for m in missing:
                        print(f"  - {m}")
                for asked, shown in (res.get("renamed") or {}).items():
                    all_ok = False
                    print(f"  ~ {asked} loads as a printing named {shown!r}, the name its pilot will see")
            return 0 if all_ok else 1

    if action == "pod":
        if args.latin_square and args.keep_seating:
            raise ValueError("Cannot combine --latin-square and --keep-seating.")
        decks = list(args.decks)
        if args.random_opponents:
            decks += play_cli._random_opponents(args)
        if not 2 <= len(decks) <= 4:
            raise ValueError("A Forge pod needs 2 to 4 decks.")

        budget = shared.budget_of(args)

        def runner_factory(orig_index: int, seat_name: str):
            is_opp = orig_index > 0
            backend = (args.opponent_backend if is_opp and args.opponent_backend else args.backend)
            model = (
                args.opponent_model
                if is_opp and args.opponent_model
                else (args.model if backend == args.backend else None)
            )
            effort = (args.opponent_effort if is_opp and args.opponent_effort else args.effort)
            return make_runner(
                backend,
                model=model,
                effort=effort,
                budget=budget,
                timeout=max(120, args.timeout),
                persistent=args.stream_json,
                max_turns=args.session_turns,
            )

        deck_primers: bool | frozenset[str] = args.primers or frozenset(_project_name(p) for p in args.primer)
        summary = play_forge_batch(
            decks,
            CardDatabase(),
            games=args.games,
            workers=args.workers,
            seed=args.seed,
            llm_seats=args.llm,
            runner_factory=runner_factory,
            budget=budget,
            max_rounds=args.max_rounds,
            timeout_seconds=args.timeout,
            watchdog_seconds=args.watchdog,
            shuffle_seats=not args.keep_seating,
            latin_square=args.latin_square,
            deck_primers=deck_primers,
            allow_illegal=args.allow_illegal,
            ai_simulation=args.ai_sim,
            save_logs=args.save_logs,
            compact_jsonl=args.compact_jsonl,
            forge_root=args.forge_dir,
            heap_mb=args.heap_mb,
            out_root=args.out,
            wait_for_limit=args.wait_for_limit,
            pilot=args.pilot,
        )
        print()
        shared.show(args, summary, render_report)
        print(f"\nSaved to {summary['directory']}")
        return 0

    if action == "report":
        if args.against:
            a = aggregate_forge(args.paths, focus=args.deck, pool_lists=args.pool_lists)
            b = aggregate_forge(args.against, focus=args.deck, pool_lists=args.pool_lists)
            shared.show(args, {"a": a, "b": b}, lambda d: render_against(d["a"], d["b"]))
        else:
            summary = aggregate_forge(args.paths, focus=args.deck, pool_lists=args.pool_lists)
            shared.show(args, summary, lambda s: render_report(s, deck=args.deck, by_tag=args.by_tag))
        return 0

    if action == "tags":
        for raw in args.decks:
            path, project = deck_argument(raw)
            if args.set_tags is not None:
                if project is None:
                    raise ValueError(f"{raw} is not a deck project directory (no deck.toml).")
                saved = write_deck_tags(project.path, normalize_tags(args.set_tags.split(",")))
                print(f"{raw:<36} tags = {saved}")
            elif args.infer:
                dl = read_decklist(path)
                primer = project.primer() if project is not None else ""
                inferred = infer_deck_tags(
                    [e.name for e in dl.commanders],
                    [e.name for e in dl.main],
                    primer=primer,
                )
                if args.write:
                    if project is None:
                        raise ValueError(f"{raw} is not a deck project directory (no deck.toml).")
                    inferred = write_deck_tags(project.path, inferred)
                print(f"{raw:<36} inferred = {inferred}")
            else:
                tags = read_deck_tags(path)
                print(f"{raw:<36} tags = {tags}")
        return 0

    if action == "evolve":
        pool_cards = load_pool_file(args.pool)
        stage_games = tuple(int(x.strip()) for x in args.stage_games.split(",") if x.strip())
        swaps_parts = [int(x.strip()) for x in args.swaps.split(",") if x.strip()]
        swaps_range = (swaps_parts[0], swaps_parts[0] if len(swaps_parts) == 1 else swaps_parts[1])
        target_bracket, land_bounds, locked = _constraints(args)
        cfg = EvolutionConfig(
            base_deck=Path(args.base_deck),
            pool_cards=pool_cards,
            opponents=[Path(p) for p in args.opponents],
            out_dir=Path(args.out),
            generations=args.generations,
            population_size=args.population,
            elites=args.elites,
            swaps_per_mutation=swaps_range,
            crossover_rate=args.crossover_rate,
            stage_games=stage_games,
            confirm_games=args.confirm_games,
            target_bracket=target_bracket,
            locked_cards=frozenset(locked),
            land_bounds=land_bounds,
            preserve_roles=not args.no_preserve_roles,
            allow_invalid_base=args.allow_invalid_base,
            borda_weight=args.borda_weight,
            seed=args.seed,
            **_play_settings(args),
            pod_games=args.pod_games,
            confirm_against=args.confirm_against,
        )
        state = run_evolution(cfg)
        shared.show(args, state, render_evolution_report)
        print(f"\nSaved evolution run to {cfg.out_dir}")
        return 0

    if action == "screen":
        if args.report:
            shared.show(args, read_screen(args.out), render_screen)
            return 0
        if not args.base_deck or not args.slots or not args.opponents:
            raise ValueError("Give the base deck, --slots FILE and --opponents (or --report, for the games already in --out).")
        if args.primers:
            raise ValueError("--primers is not supported here: a slot's list has no primer, and its opponents would have theirs.")
        target_bracket, land_bounds, locked = _constraints(args)
        cfg = EvolutionConfig(
            base_deck=Path(args.base_deck), pool_cards=[], opponents=[Path(p) for p in args.opponents], out_dir=Path(args.out),
            target_bracket=target_bracket, locked_cards=frozenset(locked), land_bounds=land_bounds, seed=args.seed,
            **_play_settings(args),
        )
        slots = parse_slots(Path(args.slots).read_text(encoding="utf-8"))
        summary = run_screen(cfg, slots, args.games, dry_run=args.dry_run)
        shared.show(args, summary, render_screen)
        return 0

    if action == "pilots":
        if args.report:
            shared.show(args, read_pilots(args.out), render_pilots)
            return 0
        if not args.deck or not args.opponents:
            raise ValueError("Give the deck in every pod and --opponents (or --report, for the games already in --out).")
        if args.pilot != "llm" or args.llm.strip().lower() != "all":
            raise ValueError("Every seat is played by a model here: --pilot llm and --llm all.")
        if not (args.opponent_model or args.opponent_backend or args.opponent_effort):
            raise ValueError("Say who plays the other seats: --opponent-model (or --opponent-backend, --opponent-effort).")
        if args.primers:
            raise ValueError("--primers is not supported here.")
        cfg = EvolutionConfig(base_deck=Path(args.deck), pool_cards=[], opponents=[Path(p) for p in args.opponents],
                              out_dir=Path(args.out), seed=args.seed, **_play_settings(args))
        shared.show(args, run_pilots(cfg, args.games), render_pilots)
        return 0

    if action == "puzzles":
        return _puzzles(args)

    if action == "counterfact":
        if args.summarize:
            recs = load_counterfactuals(args.summarize)
            summary = summarize_counterfactuals(recs, alpha=args.alpha, tau=args.tau)
            shared.show(args, summary, render_counterfactual_report)
            return 0
        if args.latin_square and args.keep_seating:
            raise ValueError("Cannot combine --latin-square and --keep-seating.")
        if not args.swap:
            raise ValueError("Provide at least one --swap 'Out Card -> In Card' (or --summarize DIR).")
        decks = list(args.decks)
        if args.random_opponents:
            decks += play_cli._random_opponents(args)
        if not 2 <= len(decks) <= 4:
            raise ValueError("A Forge pod needs 2 to 4 decks.")
        swaps = [parse_swap_spec(raw) for raw in args.swap]
        summary = run_counterfactual_batch(
            decks,
            swaps,
            CardDatabase(),
            games=args.games,
            workers=args.workers,
            seed=args.seed,
            target_index=args.target,
            max_rounds=args.max_rounds,
            timeout_seconds=args.timeout,
            branch_timeout_seconds=args.branch_timeout,
            untouched_rate=args.untouched_rate,
            watchdog_seconds=args.watchdog,
            latin_square=args.latin_square,
            shuffle_seats=not args.keep_seating,
            allow_illegal=args.allow_illegal,
            ai_simulation=args.ai_sim,
            forge_root=args.forge_dir,
            heap_mb=args.heap_mb,
            out_root=args.out,
            alpha=args.alpha,
            tau=args.tau,
        )
        print()
        shared.show(args, summary, render_counterfactual_report)
        print(f"\nSaved to {summary['directory']}")
        return 0

    raise ValueError(f"Unknown forge action: {action}")


COMMANDS = {"forge": _run_forge}
