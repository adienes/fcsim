"""CLI commands for the MTG Forge + LLM hybrid simulator: `fcsim forge setup|check|pod|report`."""

from __future__ import annotations

import argparse
from pathlib import Path

from ..agents import BACKENDS, make_runner
from ..cards import CardDatabase, read_decklist
from ..forge import (
    ForgeWorker,
    aggregate_forge,
    compile_brain,
    ensure_bridge_compiled,
    find_java_bin,
    forge_dir,
    forge_jar,
    forge_workdir,
    load_counterfactuals,
    parse_swap_spec,
    play_forge_batch,
    render_against,
    render_counterfactual_report,
    render_report,
    run_counterfactual_batch,
    summarize_counterfactuals,
)
from ..workshop.project import deck_argument
from . import play as play_cli
from . import shared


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
        choices=["llm", "random", "search", "hybrid"],
        default="llm",
        help="Who answers the seats --llm names: 'llm' (a model, default), 'hybrid' (dual-process System 1 Search + "
        "selective System 2 LLM escalation with precomputed sim facts), or 'random' (a seeded random choice among the "
        "legal options Forge lists: no model calls; a baseline and a fuzzer for the bridge). 'search' plays EVERY seat "
        "with the same search program and budget (--llm is ignored): no model calls",
    )
    pod.add_argument("--hybrid-margin", type=float, default=0.005, metavar="M",
                     help="--pilot hybrid: escalate searched decisions when top-2 candidate win probabilities are within M (default 0.005)")
    pod.add_argument("--hybrid-swing", type=float, default=0.06, metavar="S",
                     help="--pilot hybrid: escalate searched decisions when best challenger beats heuristic by at least S (default 0.06)")
    pod.add_argument("--hybrid-no-mulligans", dest="hybrid_mulligans", action="store_false", default=True,
                     help="--pilot hybrid: handle mulligans locally instead of escalating to LLM")
    pod.add_argument("--hybrid-no-offers", dest="hybrid_offers", action="store_false", default=True,
                     help="--pilot hybrid: handle PlayEffect free-cast offers locally unless search is close/unresolved")
    pod.add_argument("--hybrid-no-tutors", dest="hybrid_choose_cards", action="store_false", default=True,
                     help="--pilot hybrid: handle library tutors and zone choose_cards locally instead of escalating")
    pod.add_argument("--hybrid-choose-cards-min", type=int, default=3, metavar="N",
                     help="--pilot hybrid: minimum distinct options for choose_cards / tutor escalation (default 3)")
    pod.add_argument("--hybrid-no-numbers", dest="hybrid_choose_number", action="store_false", default=True,
                     help="--pilot hybrid: handle choose_number / X-spell values locally instead of escalating")
    pod.add_argument("--hybrid-no-copy-targets", dest="hybrid_copy_targets", action="store_false", default=True,
                     help="--pilot hybrid: handle spell-copy target choices locally instead of escalating")
    pod.add_argument("--search-seats", default=None, metavar="SEATS",
                     help="--pilot search: only these seats search ('0', '0,1', a deck name substring), the rest play Forge's "
                     "heuristic AI. An asymmetric game, for measuring the pilot's strength, never a deck's (default: every seat)")
    pod.add_argument("--search-margin", type=float, default=0.001, metavar="M",
                     help="--pilot search: the floor: the gain in the seat's probability of winning over the heuristic's "
                     "own choice, paired seed by seed, that another candidate's lower confidence bound (at --search-z) must "
                     "exceed to replace it; with --search-z 0, a fixed margin on the mean gain (default 0.001)")
    pod.add_argument("--search-z", type=float, default=1.0, metavar="Z",
                     help="--pilot search: confidence of an override, as a normal quantile: a candidate replaces the "
                     "heuristic's choice when its paired gain minus t*SE is above --search-margin (default 1; 0 compares the mean)")
    pod.add_argument("--search-max-rollouts", type=int, default=6, metavar="N",
                     help="--pilot search: seeds one decision may use in all; past the first --search-rollouts, only the "
                     "heuristic's choice and the challengers still unresolved at --search-z get more (default 6)")
    pod.add_argument("--search-contenders", type=int, default=2, metavar="K",
                     help="--pilot search: unresolved challengers played on each extra seed, the most promising first (default 2)")
    pod.add_argument("--search-extra-turns", type=int, default=3, metavar="N",
                     help="--pilot search: extra turns the active player is owed are played out before a rollout is judged, up to N (default 3)")
    pod.add_argument("--search-horizon", type=int, default=0, metavar="H",
                     help="--pilot search: how far a rollout plays before it is judged, in rounds: to the end of this "
                     "turn (0, default), or on through every seat's whole turns until the searching seat's next turn is the "
                     "one to come (1, the full round: the opponents' turns, the crack-back included), and so on")
    pod.add_argument("--search-candidates", type=int, default=8, metavar="C",
                     help="--pilot search: candidates compared per decision, the heuristic's choice first (default 8)")
    pod.add_argument("--search-rollouts", type=int, default=4, metavar="R",
                     help="--pilot search: rollouts per candidate, on the same seeds for every candidate (default 4)")
    pod.add_argument("--search-decisions", default="choices,offers,triggers,blocks", metavar="KINDS",
                     help="--pilot search: which decisions besides priority plays and attacks are searched, comma-separated: "
                     "'choices' (a play's modes, targets and spell-copy targets), 'offers' (\"you may cast\"), 'triggers' "
                     "(optional \"you may\"), 'blocks', 'mulligans' (keep or not, and what goes to the bottom); 'all' "
                     "(includes 'mulligans') or 'none' (default: choices,offers,triggers,blocks)")
    pod.add_argument("--search-mulligan-turns", type=int, default=3, metavar="N",
                     help="--pilot search: a mulligan rollout plays every seat's turns through the searching seat's N-th "
                     "turn before it is judged (default 3)")
    pod.add_argument("--search-targets", type=int, default=2, metavar="K",
                     help="--pilot search: targets tried for a targeted play, best first by a cheap pre-score (default 2)")
    pod.add_argument("--search-temperature", type=float, default=2000.0, metavar="T",
                     help="--pilot search, --search-eval forge: softmax temperature turning Forge's evaluator scores into win "
                     "probabilities (default 2000)")
    pod.add_argument("--search-eval", choices=["gbm", "linear", "forge"], default="gbm",
                     help="--pilot search: how a rollout's end is judged: 'gbm' (win probabilities from monotone "
                     "gradient-boosted trees fitted on recorded games, forge-bridge/eval/position-gbm.json; default), "
                     "'linear' (a linear model, forge-bridge/eval/position-weights.json) or 'forge' (Forge's "
                     "GameStateEvaluator and a softmax at --search-temperature)")
    pod.add_argument("--search-weights", metavar="FILE",
                     help="--pilot search: the evaluator model to use instead of the default file of --search-eval's kind")
    pod.add_argument("--llm-facts", choices=["none", "sim"], default="none",
                     help="'sim': before an LLM seat answers a priority play or pass, attack, block, a \"you may cast\" offer, "
                     "an optional trigger or a mulligan, the search plays each option out in copies of the game (with the "
                     "--search-* budget and evaluator) and puts its simulated chance to win on the option; the LLM still chooses. "
                     "The same for every LLM seat (default none: unmeasured)")
    pod.add_argument("--positions", action="store_true",
                     help="Save every player's position features at the end of each turn (games/.../positions.json), the "
                     "data the search evaluator is fitted on")
    pod.add_argument("--ai-sim", action="store_true", help="Enable Forge's hybrid lookahead simulation on AI seats (stronger AI, slightly slower)")
    pod.add_argument("--max-rounds", "--cycles", dest="max_rounds", type=int, default=15, help="Round cap before declaring a draw (default 15)")
    pod.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="Per-game limit on Forge's own time, in seconds (default 1800; 0 for none): the game ends as a draw, win "
        "condition 'Timeout', at the next turn, step or spell after it. Time waiting for an LLM pilot's answers does not "
        "count; a search pilot's does (it runs inside Forge)",
    )
    pod.add_argument("--seed", type=int, help="Base RNG seed (game i uses seed + i)")
    pod.add_argument("--keep-seating", action="store_true", help="Keep seat order as passed instead of shuffling per game")
    pod.add_argument("--latin-square", action="store_true", help="Run games in balanced 4-seat Latin-Square rotation blocks (each deck plays every seat 0..3 once per pod seed)")
    pod.add_argument("--watchdog", type=float, default=None, metavar="SEC", help="Hard per-game wall-clock watchdog timeout in seconds (kills and respawns a wedged Forge JVM)")
    pod.add_argument("--compact-jsonl", action="store_true", help="Stream results into sharded results-NNN.jsonl files instead of creating per-game directories")
    pod.add_argument("--allow-illegal", action="store_true", help="Allow lists with Commander legality errors")
    pod.add_argument("--primers", action="store_true", help="Include each deck project's primer.md in its LLM system prompt")
    pod.add_argument("--primer", action="append", metavar="DECK", default=[], help="Include primer.md for a specific deck project")
    pod.add_argument("--brains", action="store_true",
                     help="Auto-load each deck project's compiled brain.json (if present) into --pilot search seats")
    pod.add_argument("--brain", action="append", metavar="SEAT=PATH", default=[],
                     help="Attach a compiled brain.json to a seat (e.g. '0=brain.json' or 'gandalf=path/to/brain.json'); repeatable")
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
        default=20,
        help="Max decisions per persistent stream-json session before recycling (default 20)",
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
    rep.add_argument("--deck", help="Show unconfounded draw-turn stratified card attribution and play rate for this deck")
    rep.add_argument("--against", nargs="+", metavar="PATH", help="Second set of Forge games/batches for A/B comparison")
    rep.add_argument("--json", action="store_true", help="Print full JSON")

    cf = sub.add_parser(
        "counterfact",
        help="Multi-slot amortized Branch-at-Draw ('Ghost-Card Counterfactuals') via GameCopier for fast 1-card swap testing (AI/Search seats; does not support LLM seats)",
    )
    cf.add_argument("decks", nargs="*", help="Two to four decklists or deck projects (first deck is the target deck by default)")
    cf.add_argument("--summarize", nargs="+", metavar="PATH", help="Summarize existing counterfactuals.jsonl file(s) or batch directories instead of running new games")
    cf.add_argument("--random-opponents", type=int, default=0, metavar="N", help="Add N random EDHREC opponents")
    cf.add_argument("--swap", action="append", default=[], metavar="OUT->IN", help="Candidate 1-card swap 'Out Card -> In Card' (repeatable)")
    cf.add_argument("--target", type=int, default=0, help="0-based index of the deck being tuned (default 0)")
    cf.add_argument("--games", type=int, default=20, help="Number of base games to run (default 20)")
    cf.add_argument("--workers", type=int, default=1, help="Parallel persistent Forge JVM workers (default 1)")
    cf.add_argument("--pilot", choices=["ai", "search"], default="ai", help="Pilot for base and branch games: 'ai' (default) or 'search'")
    cf.add_argument("--search-candidates", type=int, default=8, metavar="C")
    cf.add_argument("--search-rollouts", type=int, default=4, metavar="R")
    cf.add_argument("--search-eval", choices=["gbm", "linear", "forge"], default="gbm")
    cf.add_argument("--search-weights", metavar="FILE")
    cf.add_argument("--ai-sim", action="store_true", help="Enable Forge hybrid lookahead simulation on AI seats")
    cf.add_argument("--max-rounds", type=int, default=15, help="Round cap before declaring a draw (default 15)")
    cf.add_argument("--timeout", type=int, default=600, help="Base game timeout in seconds (default 600)")
    cf.add_argument("--branch-timeout", type=int, default=300, help="Per-branch timeout in seconds (default 300)")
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

    cb = sub.add_parser(
        "compile-brain",
        help="Compile a deck's strategic plan once with an LLM into a card-validated brain.json for zero-token SearchPilot play",
    )
    cb.add_argument("deck", help="Decklist file or deck project directory")
    cb.add_argument("--out", metavar="FILE", help="Destination brain.json path (default: <deck_project>/brain.json or stdout)")
    cb.add_argument("--refine", metavar="GAMES_DIR", help="Refine an existing brain.json using recent Forge game telemetry")
    cb.add_argument("--from", dest="from_brain", metavar="FILE", help="Existing brain.json to refine with --refine")
    cb.add_argument("--backend", choices=BACKENDS, default="claude", help="Model backend (default: claude)")
    cb.add_argument("--model", default=None, help="Model to compile with (default: claude-opus-5-5 for claude, else backend default)")
    cb.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"], help="Reasoning effort (default: high)")
    cb.add_argument("--max-cost", type=float, default=2.0, metavar="USD", help="Max estimated compile cost in USD (default: 2.0)")
    cb.add_argument("--offline", action="store_true", help="Do not query Scryfall online; use local card cache only")
    cb.add_argument("--json", action="store_true", help="Print compiled brain.json to stdout")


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
        with ForgeWorker(args.forge_dir) as worker:
            all_ok = True
            for raw in args.decks:
                path, _ = deck_argument(raw)
                dl = read_decklist(path)
                names = list(dict.fromkeys([e.name for e in dl.commanders] + [e.name for e in dl.main]))
                res = worker.check_cards(names)
                missing = res.get("missing") or []
                status = "OK" if not missing else f"MISSING {len(missing)}"
                print(f"{raw:<36} {res['found']}/{res['total']} in Forge  [{status}]")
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
            search_seats=args.search_seats if args.pilot == "search" else None,
            brains=args.brains,
            seat_brains=args.brain or None,
            search={"candidates": args.search_candidates, "rollouts": args.search_rollouts,
                    "temperature": args.search_temperature, "evaluator": args.search_eval, "weights": args.search_weights,
                    "margin": args.search_margin, "z": args.search_z, "max_rollouts": args.search_max_rollouts,
                    "contenders": args.search_contenders, "horizon": args.search_horizon, "extra_turns": args.search_extra_turns,
                    "decisions": args.search_decisions, "targets": args.search_targets,
                    "mulligan_turns": args.search_mulligan_turns} if args.pilot in ("search", "hybrid") or args.llm_facts == "sim" else None,
            hybrid={"escalate_margin": args.hybrid_margin, "high_leverage_swing": args.hybrid_swing,
                    "escalate_mulligans": args.hybrid_mulligans, "escalate_offers": args.hybrid_offers,
                    "escalate_choose_cards": args.hybrid_choose_cards, "choose_cards_min_options": args.hybrid_choose_cards_min,
                    "escalate_choose_number": args.hybrid_choose_number,
                    "escalate_copy_targets": args.hybrid_copy_targets} if args.pilot == "hybrid" else None,
            llm_facts=args.llm_facts,
            positions=args.positions,
        )
        print()
        shared.show(args, summary, render_report)
        print(f"\nSaved to {summary['directory']}")
        return 0

    if action == "report":
        if args.against:
            a = aggregate_forge(args.paths)
            b = aggregate_forge(args.against)
            shared.show(args, {"a": a, "b": b}, lambda d: render_against(d["a"], d["b"]))
        else:
            summary = aggregate_forge(args.paths)
            shared.show(args, summary, lambda s: render_report(s, deck=args.deck))
        return 0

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
            pilot=args.pilot,
            search={
                "candidates": args.search_candidates,
                "rollouts": args.search_rollouts,
                "evaluator": args.search_eval,
                "weights": args.search_weights,
            }
            if args.pilot == "search"
            else None,
            max_rounds=args.max_rounds,
            timeout_seconds=args.timeout,
            branch_timeout_seconds=args.branch_timeout,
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

    if action == "compile-brain":
        import json
        from ..agents import Budget

        chosen_model = args.model or ("claude-opus-5-5" if args.backend == "claude" else None)
        runner = make_runner(
            args.backend,
            model=chosen_model,
            effort=args.effort,
            budget=Budget(max_calls=2, max_cost_usd=args.max_cost),
        )
        brain, saved, reply = compile_brain(
            args.deck,
            CardDatabase(),
            runner=runner,
            model=chosen_model or "claude-opus-5-5",
            effort=args.effort,
            out_path=args.out,
            refine_from=args.refine,
            from_brain=args.from_brain,
            online=not args.offline,
            max_cost_usd=args.max_cost,
        )
        if args.json or saved is None:
            print(json.dumps(brain, indent=2, ensure_ascii=False))
        else:
            tutors = len(brain.get("tutors") or [])
            synergy = len(brain.get("synergy_weights") or [])
            guards = len((brain.get("timing_guards") or {}).get("hold_for_opponent_turn") or [])
            sweepers = len((brain.get("timing_guards") or {}).get("sweeper_restraint") or [])
            wl = len(brain.get("priority_whitelist") or [])
            loops = len(brain.get("combo_loops") or [])
            cost = f"${reply.cost_usd:.3f}" if reply.cost_usd is not None else "n/a"
            print(
                f"Compiled brain for {brain.get('deck_name', args.deck)} -> {saved}\n"
                f"  tutors={tutors}, synergy_weights={synergy}, hold_guards={guards}, "
                f"sweeper_guards={sweepers}, whitelist={wl}, combo_loops={loops}\n"
                f"  model={reply.model} ({reply.seconds:.1f}s, {cost})"
            )
        return 0

    raise ValueError(f"Unknown forge action: {action}")


COMMANDS = {"forge": _run_forge}
