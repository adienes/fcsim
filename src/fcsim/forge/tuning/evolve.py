"""A deck improved over generations of candidate lists, for noisy and expensive four-player games.

- Common random numbers: all candidates of a generation and stage meet the same pods, seats and seeds.
- Successive halving: the whole population plays a short first stage, the better half goes on to a deeper one.
- Fitness joins placement (Borda), which varies less, with wins.
- Every list meets the deck's rules (`rules`), and what is cut is guided by what each card did (`breeding`).
- The final best is chosen among decks measured on the same games, then confirmed against the base on fresh shared
  seeds: a paired difference with its standard error.
- The run is written to `evolve_state.json` as it goes, and the same command goes on from there. A resume with other
  settings for the seeds or the rules is refused; the budget counts across resumes, and a halted batch stops the run.
"""

from __future__ import annotations

import json
import math
import os
import random
import shutil
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from ...agents import Budget
from ...cards import CardDatabase
from ...workshop.project import DeckProject, deck_argument
from ...workshop.tags import read_deck_combos
from ..analysis.attribution import stratified_card_attribution
from ..analysis.significance import _t_critical_95
from ..batch.pod import play_forge_batch
from ..batch.records import game_records, load_games
from .breeding import _build_initial_population, _candidate_rank_key, select_next_generation
from .config import EvolutionConfig, pilot_runners, resume_mismatches, write_json
from .rules import build_role_map, classify_deck_bracket, combo_locks, deck_diff_vs_base, deck_signature, format_decklist_mtgo, load_base_deck, validate_candidate, validate_pool_cards


def compute_fitness(win_rate: float, avg_borda: float, *, borda_weight: float = 0.6) -> float:
    """Composite Commander fitness combining lower-variance Borda placement and binary win rate."""
    return round(borda_weight * float(avg_borda) + (1.0 - borda_weight) * float(win_rate), 6)


def select_pod_opponents(opponents: Sequence[Path], *, generation: int, stage: int, seed: int) -> list[Path]:
    """Deterministically select a 3-opponent pod from the gauntlet for `(generation, stage)`.

    All candidates in the same `(generation, stage)` receive the exact same 3 opponents (CRN).
    When `len(opponents) > 3`, pods rotate evenly across generations and stages.
    """
    m = len(opponents)
    if m < 3:
        raise ValueError(f"Evolution gauntlet requires at least 3 opponents (got {m}).")
    if m == 3:
        return list(opponents)
    rng = random.Random(f"evolve-gauntlet-{seed}-{generation}-{stage}")
    indices = list(range(m))
    rng.shuffle(indices)
    return [opponents[i] for i in indices[:3]]


def stage_blocks(config: "EvolutionConfig", *, generation: int, stage: int, games: int) -> list[tuple[str, int, list[Path], int]]:
    """`(key, seed, pod, games)` for each block of a stage, the same for every candidate (common random numbers). With
    `pod_games` 0, or a stage no longer than it, one block against one pod (key ""), as before; otherwise blocks of about
    `pod_games` games, each against its own pod and seeds, so a stage's verdict is not one pod's."""
    stage_seed = config.seed + generation * 100_000 + stage * 10_000
    if config.pod_games <= 0 or games <= config.pod_games:
        return [("", stage_seed, select_pod_opponents(config.opponents, generation=generation, stage=stage, seed=config.seed),
                 games)]
    n_blocks = math.ceil(games / config.pod_games)
    sizes = [games // n_blocks + (1 if k < games % n_blocks else 0) for k in range(n_blocks)]
    return [(f"{k}:", stage_seed + k * 100,
             select_pod_opponents(config.opponents, generation=generation, stage=stage * 1_000 + k + 1, seed=config.seed), n)
            for k, n in enumerate(sizes)]


def _prepare_candidate_deck_arg(
    cand: dict,
    cand_txt_path: Path,
    base_project: DeckProject | None,
    *,
    use_primers: bool,
) -> Path:
    """Return the path to pass to `play_forge_batch`, inheriting `primer.md` when `base_project` has one."""
    if not use_primers or base_project is None or not base_project.primer():
        return cand_txt_path
    proj_dir = cand_txt_path.with_suffix("")
    proj_dir.mkdir(parents=True, exist_ok=True)

    def place(src: Path, name: str) -> None:
        # a candidate's batches may be played at once, each placing these files: replace whole, never truncate one
        # that another batch is reading
        part = proj_dir / f".{name}.{threading.get_ident()}"
        shutil.copyfile(src, part)
        os.replace(part, proj_dir / name)

    place(cand_txt_path, "current.txt")
    for name in ("deck.toml", "primer.md"):
        if (base_project.path / name).is_file():
            place(base_project.path / name, name)
    return proj_dir


def _build_default_evaluator(
    config: EvolutionConfig,
    card_db: CardDatabase,
    base_project: DeckProject | None,
    budget: Budget | None,
    echo: Callable[[str], None],
) -> Callable[..., dict]:
    """Create the default MTG Forge evaluator backed by `play_forge_batch`."""

    def _evaluate(
        *,
        candidate: dict,
        opponents: list[Path],
        games: int,
        seed: int,
        generation: int,
        stage: int,
    ) -> dict:
        cand_path = Path(candidate["deck_path"])
        deck_arg = _prepare_candidate_deck_arg(
            candidate,
            cand_path,
            base_project,
            use_primers=config.primers,
        )
        eval_out = (Path(candidate["eval_dir"]) if candidate.get("eval_dir")
                    else config.out_dir / f"gen-{generation:03d}" / "evals" / f"stage-{stage}" / candidate["id"])
        eval_out.mkdir(parents=True, exist_ok=True)

        needs_runner = config.pilot == "llm" and config.llm_seats.strip().lower() not in ("", "none", "ai", "off")
        # What this batch spent, counted by its own share of the run's budget (batches may be played at once): the summary
        # leaves out the games a limit stopped, which cost too
        batch_budget = budget.child() if budget is not None else None
        summary = play_forge_batch(
            [deck_arg, *opponents],
            card_db,
            games=games,
            workers=config.workers,
            seed=seed,
            llm_seats=config.llm_seats,
            runner_factory=pilot_runners(config, batch_budget) if needs_runner else None,
            budget=batch_budget,
            max_rounds=config.max_rounds,
            timeout_seconds=config.timeout,
            watchdog_seconds=config.watchdog,
            latin_square=config.latin_square,
            deck_primers=config.primers,
            compact_jsonl=config.compact_jsonl,
            ai_simulation=config.ai_simulation,
            forge_root=config.forge_root,
            heap_mb=config.heap_mb,
            out_root=eval_out,
            wait_for_limit=config.wait_for_limit,
            pilot=config.pilot,
            echo=echo,
        )

        # Identify seat 0 reliably from batch.json (even if an opponent shares commander prefix)
        seat0_name: str | None = None
        batch_dir = Path(summary["directory"])
        batch_meta_file = batch_dir / "batch.json"
        if batch_meta_file.is_file():
            meta = json.loads(batch_meta_file.read_text(encoding="utf-8"))
            seats = meta.get("seats") or []
            if seats:
                seat0_name = seats[0].get("name")
        if not seat0_name or seat0_name not in summary.get("decks", {}):
            decks = summary.get("decks") or {}
            seat0_name = next(iter(decks), "")

        # Fitness and card attribution from the games the deck's own pilot played throughout: where it fell back to
        # Forge's AI, part of the game measured Forge's play of the deck, not the pilot's
        played = load_games([batch_dir])
        per_game = game_records(played, seat0_name)
        piloted = {record["game"] for record in per_game if not record["own_fallbacks"]}
        attribution = stratified_card_attribution([g for g in played if str(g.get("game_id")) in piloted], seat0_name)

        return {
            "per_game": per_game,
            "attribution": attribution,
            "estimated_cost_usd": batch_budget.cost_usd if batch_budget is not None
            else float(summary.get("estimated_cost_usd") or 0.0),
            "llm_calls": batch_budget.calls if batch_budget is not None else int(summary.get("llm_calls") or 0),
            "batch_dir": str(batch_dir),
            "halted": summary.get("halted"),
        }

    return _evaluate


def _normalize_eval_result(raw: dict, requested_games: int) -> dict:
    """Normalize an evaluator return dict into standard fields. With per-game records (`per_game`, as `game_records`
    gives them), the games in which the deck under test fell back to Forge's AI are left out of `games`, `wins` and
    `avg_borda` and counted in `excluded_games`; `fallback_games` counts the games in which any seat fell back."""
    per_game = raw.get("per_game")
    if per_game is not None:
        counted = [record for record in per_game if not record.get("own_fallbacks")]
        games = len(counted)
        wins = sum(1 for record in counted if record.get("won"))
        win_rate = wins / games if games else 0.0
        avg_borda = sum(float(record.get("borda", 0.5)) for record in counted) / games if games else 0.0
        excluded = len(per_game) - games
        fallback_games = sum(1 for record in per_game if record.get("own_fallbacks") or record.get("other_fallbacks"))
    else:
        games = int(raw.get("games") if raw.get("games") is not None else requested_games)
        if "wins" in raw and raw["wins"] is not None:
            wins = int(raw["wins"])
            win_rate = float(raw["win_rate"]) if raw.get("win_rate") is not None else (wins / games if games else 0.0)
        else:
            win_rate = float(raw.get("win_rate") or 0.0)
            wins = round(win_rate * games)
        avg_borda = float(raw["avg_borda"]) if raw.get("avg_borda") is not None else win_rate
        excluded = int(raw.get("excluded_games") or 0)
        fallback_games = int(raw.get("fallback_games") or 0)
    return {
        "games": games,
        "wins": wins,
        "win_rate": round(win_rate, 6),
        "avg_borda": round(avg_borda, 6),
        "excluded_games": excluded,
        "fallback_games": fallback_games,
        "per_game": per_game,
        "attribution": raw.get("attribution") or {},
        "estimated_cost_usd": float(raw.get("estimated_cost_usd") or 0.0),
        "llm_calls": int(raw.get("llm_calls") or 0),
        "batch_dir": raw.get("batch_dir"),
        "halted": raw.get("halted"),
    }


def _best_record(cand: dict, base_main: Sequence[str]) -> dict:
    """A generation's best finalist, as best.txt and the confirmation take it."""
    keys = ("id", "generation", "origin", "stage_reached", "games", "wins", "win_rate", "avg_borda", "fitness", "excluded_games")
    return {**{key: cand.get(key) for key in keys}, "commanders": list(cand["commanders"]), "main": list(cand["main"]),
            "diff_vs_base": deck_diff_vs_base(base_main, cand["main"])}


# The confirmation's seeds start far past any generation's (gen * 100_000 + stage * 10_000), so the best is measured on
# games it was not chosen on.
_CONFIRM_SEED_OFFSET = 50_000_000


def _confirmation_pods(config: EvolutionConfig) -> list[tuple[int, list[Path], int]]:
    """`(seed, pod, games)` for each block of the confirmation. A gauntlet of three is one pod; a larger one is split into
    pods of about ten games, rotated as the generations' are, so the verdict is not one pod's."""
    if len(config.opponents) == 3:
        return [(config.seed + _CONFIRM_SEED_OFFSET, list(config.opponents), config.confirm_games)]
    # pods of about ten games, or of `pod_games` when the stages are split so, which lets blocks be played at once
    n_pods = max(1, math.ceil(config.confirm_games / config.pod_games) if config.pod_games > 0
                 else round(config.confirm_games / 10))
    sizes = [config.confirm_games // n_pods + (1 if k < config.confirm_games % n_pods else 0) for k in range(n_pods)]
    return [
        (config.seed + _CONFIRM_SEED_OFFSET + k * 1_000, select_pod_opponents(config.opponents, generation=-1, stage=k, seed=config.seed), n)
        for k, n in enumerate(sizes)
        if n
    ]


def paired_difference(best_games: Sequence[dict], base_games: Sequence[dict], *, borda_weight: float,
                      against: str = "the base deck") -> dict:
    """The best deck's fitness minus the base's, game by game on the same games (same seed, seats and pod, paired by
    `game`), with its standard error and 95% interval. A pair in which either deck's pilot fell back to Forge's AI is
    left out, as fitness leaves such games out."""
    base_by_game = {record["game"]: record for record in base_games}
    diffs: list[float] = []
    dropped = 0
    for record in best_games:
        other = base_by_game.get(record["game"])
        if other is None:
            continue
        if record.get("own_fallbacks") or other.get("own_fallbacks"):
            dropped += 1
            continue
        diffs.append(compute_fitness(float(record["won"]), float(record["borda"]), borda_weight=borda_weight)
                     - compute_fitness(float(other["won"]), float(other["borda"]), borda_weight=borda_weight))
    n = len(diffs)
    mean = sum(diffs) / n if n else None
    se = ci = None
    if n >= 2:
        se = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1) / n)
        half = _t_critical_95(n - 1) * se
        ci = [round(mean - half, 6), round(mean + half, 6)]
    distinguishable = ci is not None and (ci[0] > 0.0 or ci[1] < 0.0)
    dropped_note = f"; {dropped} pair(s) left out for AI fallbacks" if dropped else ""
    if ci is None:
        verdict = f"Too few paired games ({n}) for an interval; the best cannot be told apart from {against}{dropped_note}."
    elif not distinguishable:
        verdict = (f"Not distinguishable from {against}: {mean:+.3f} fitness per game, 95% CI {ci[0]:+.3f} to "
                   f"{ci[1]:+.3f} includes zero ({n} paired games{dropped_note}).")
    else:
        verdict = (f"The best deck {'beat' if mean > 0 else 'did worse than'} {against}: {mean:+.3f} fitness per game, "
                   f"95% CI {ci[0]:+.3f} to {ci[1]:+.3f} ({n} paired games{dropped_note}).")
    return {"pairs": n, "dropped_fallback_pairs": dropped, "mean_diff": round(mean, 6) if mean is not None else None,
            "se": round(se, 6) if se is not None else None, "ci95": ci, "distinguishable": distinguishable, "verdict": verdict}


def confirmation_summary(results: dict[str, dict], *, borda_weight: float, against: str = "the base deck") -> dict:
    """The confirmation's verdict from its batches, keyed `"<block>:base"` and `"<block>:best"`."""
    blocks = sorted({key.split(":", 1)[0] for key in results}, key=int)
    best = [results[f"{k}:best"] for k in blocks]
    base = [results[f"{k}:base"] for k in blocks]

    def pooled_fitness(batches: list[dict]) -> float:
        games = sum(r["games"] for r in batches)
        if not games:
            return 0.0
        return compute_fitness(sum(r["wins"] for r in batches) / games,
                               sum(r["avg_borda"] * r["games"] for r in batches) / games, borda_weight=borda_weight)

    totals = {"best_fitness": pooled_fitness(best), "base_fitness": pooled_fitness(base),
              "games_each": sum(r["games"] + r["excluded_games"] for r in best)}
    if any(r.get("per_game") is None for r in (*best, *base)):
        diff = totals["best_fitness"] - totals["base_fitness"]
        return {**totals, "pairs": 0, "mean_diff": round(diff, 6), "se": None, "ci95": None, "distinguishable": False,
                "verdict": f"{diff:+.3f} fitness against {against}, but without per-game records there is no standard "
                           f"error: not distinguishable from {against} on this evidence."}

    def games_of(label: str) -> list[dict]:  # a game is known by its block and its id: same seed, seats and pod
        return [{**record, "game": f"{k}:{record['game']}"} for k in blocks for record in results[f"{k}:{label}"]["per_game"]]

    return {**totals, **paired_difference(games_of("best"), games_of("base"), borda_weight=borda_weight, against=against)}


def _render_best_diff(
    best: dict,
    base_main: Sequence[str],
    commanders: Sequence[str],
    *,
    card_db: CardDatabase | None = None,
    combos: Sequence[Sequence[str]] | None = None,
    confirmation: dict | None = None,
) -> str:
    """Render a readable Markdown diff of the best evolved deck vs the base deck."""
    diff = deck_diff_vs_base(base_main, best["main"])
    bracket_info = classify_deck_bracket([*commanders, *best["main"]], card_db=card_db, combos=combos)
    lines = [
        f"# Best Evolved Deck: {best['id']}",
        "",
        f"- **Commander(s):** {', '.join(commanders)}",
        f"- **Chosen in generation:** {best['generation']} ({best['origin']}), the best of its finalists, all measured on the same games",
        f"- **Fitness where chosen:** {best['fitness']:.4f} (Borda {best['avg_borda'] * 100:.1f}%, WR {best['win_rate'] * 100:.1f}%, "
        f"{best['wins']}/{best['games']} games); biased upward, since it is the best of several on those games",
        f"- **Against the base on fresh games:** {confirmation['verdict'] if confirmation else 'not confirmed yet'}",
        f"- **Bracket:** {bracket_info.get('min_bracket', bracket_info.get('bracket', '?'))} "
        f"({bracket_info.get('bracket_name', '')}) "
        f"(GCs: {len(bracket_info.get('game_changers') or [])}, PFM: {len(bracket_info.get('permanent_fast_mana') or [])})",
        f"- **Cards changed vs base:** {len(diff['removed'])}",
        "",
        "## Diff vs Base Deck",
        "",
    ]
    if not diff["removed"] and not diff["added"]:
        lines.append("_No changes from base deck._")
    else:
        for card in diff["removed"]:
            lines.append(f"- `- {card}`")
        for card in diff["added"]:
            lines.append(f"- `+ {card}`")
    return "\n".join(lines) + "\n"


def _write_best_artifacts(
    out_dir: Path,
    best: dict,
    base_main: Sequence[str],
    commanders: Sequence[str],
    *,
    card_db: CardDatabase | None = None,
    combos: Sequence[Sequence[str]] | None = None,
    confirmation: dict | None = None,
) -> None:
    (out_dir / "best.txt").write_text(format_decklist_mtgo(commanders, best["main"]), encoding="utf-8")
    (out_dir / "best_diff.md").write_text(
        _render_best_diff(best, base_main, commanders, card_db=card_db, combos=combos, confirmation=confirmation),
        encoding="utf-8",
    )


def _write_generation_decks(gen_dir: Path, population: Sequence[dict]) -> None:
    gen_dir.mkdir(parents=True, exist_ok=True)
    for cand in population:
        deck_path = gen_dir / f"cand-{cand['index']:02d}.txt"
        deck_path.write_text(format_decklist_mtgo(cand["commanders"], cand["main"]), encoding="utf-8")
        cand["deck_path"] = str(deck_path)


def run_evolution(
    config: EvolutionConfig,
    *,
    evaluator: Callable[..., dict] | None = None,
    card_db: CardDatabase | None = None,
    role_map: dict[str, Any] | None = None,
    echo: Callable[[str], None] = lambda line: print(line, flush=True),
) -> dict:
    """Run multi-generation evolutionary deck optimization with CRN + Successive Halving + resume.

    If `config.out_dir / "evolve_state.json"` already exists, automatically resumes from the last
    checkpoint (skipping completed generations and even completed stage/candidate evaluations).
    """
    t0 = time.monotonic()
    out_dir = config.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    state_path = out_dir / "evolve_state.json"

    if len(config.opponents) < 3:
        raise ValueError(f"Evolution gauntlet requires at least 3 opponent decks (got {len(config.opponents)}).")

    owns_db = False
    if evaluator is None and card_db is None:
        card_db = CardDatabase()
        owns_db = True

    try:
        resuming = state_path.is_file()
        if resuming:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if mismatches := resume_mismatches(state.get("config") or {}, config.to_snapshot()):
                raise ValueError(
                    f"Cannot resume the evolution in {out_dir}: these settings differ from the run's, and its candidates "
                    "would no longer share seeds, pods or constraints:\n" + "".join(f"  - {m}\n" for m in mismatches)
                    + "Pass the run's own settings, or choose another --out."
                )
            state.pop("halted", None)  # a resume goes on from where a halt left it
            commanders = list(state["commanders"])
            base_main = list(state["base_main"])
            pool_cards = list(state["pool_cards"])
            combos = state.get("combos")
            _, base_project = deck_argument(config.base_deck)
            echo(
                f"Resuming evolution in {out_dir} from generation {state.get('completed_generations', 0)}/{config.generations}"
            )
        else:
            commanders, base_main, base_project = load_base_deck(config.base_deck, card_db)
            if not commanders:
                raise ValueError(f"Base deck {config.base_deck} has no commander.")
            combos = read_deck_combos(config.base_deck)
            # Before anything is spent: every candidate descends from the base, and an invalid one makes invalid children
            base_ok, base_issues = validate_candidate(
                commanders,
                base_main,
                target_bracket=config.target_bracket,
                locked_cards=config.locked_cards | combo_locks(combos, base_main),
                land_bounds=config.land_bounds,
                card_db=card_db,
                role_map=role_map if role_map is not None else build_role_map(base_main, card_db=card_db),
                combos=combos,
            )
            if not base_ok and not config.allow_invalid_base:
                raise ValueError(
                    f"The base deck {config.base_deck} fails validation, so nothing was played:\n"
                    + "".join(f"  - {issue}\n" for issue in base_issues)
                    + "Fix the list or the constraints, or pass --allow-invalid-base to evolve it as it is."
                )
            pool_cards, rejected_pool = validate_pool_cards(
                config.pool_cards,
                commanders,
                card_db=card_db,
                forge_root=config.forge_root,
                check_forge=(evaluator is None and config.check_forge_pool),
            )
            if not pool_cards:
                detail = f" ({len(rejected_pool)} rejected: {'; '.join(rejected_pool[:5])})" if rejected_pool else ""
                raise ValueError(f"No valid pool cards available for evolution{detail}.")

            state = {
                "schema": 1,
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "updated_at": datetime.now().isoformat(timespec="seconds"),
                "config": config.to_snapshot(),
                "commanders": commanders,
                "base_main": base_main,
                "pool_cards": pool_cards,
                "combos": combos,  # as declared when the run began: the constraints stay those every candidate met
                "rejected_pool": rejected_pool,
                "base_validation": {"valid": base_ok, "issues": base_issues},
                "completed_generations": 0,
                "generations_history": [],
                "last_population": [],
                "partial_generation": None,
                "best_candidate": None,
                "confirmation": None,
                "total_games": 0,
                "total_excluded_games": 0,
                "total_llm_calls": 0,
                "total_cost_usd": 0.0,
                "wall_seconds": 0.0,
            }
            write_json(state_path, state)

        effective_role_map = role_map if role_map is not None else build_role_map([*base_main, *pool_cards], card_db=card_db)
        # The run's constraints: the owner's locks and every piece of a declared combo the base runs
        run_config = replace(config, locked_cards=config.locked_cards | combo_locks(combos, base_main))

        eval_fn = evaluator
        if eval_fn is None:
            assert card_db is not None
            # The limits are the run's, resumes included: the budget starts from what the checkpoint has spent
            budget = Budget(max_calls=config.max_calls, max_cost_usd=config.max_cost_usd,
                            calls=int(state.get("total_llm_calls", 0)), cost_usd=float(state.get("total_cost_usd", 0.0)))
            eval_fn = _build_default_evaluator(config, card_db, base_project, budget, echo)

        def over_budget() -> str | None:
            calls, cost = int(state.get("total_llm_calls", 0)), float(state.get("total_cost_usd", 0.0))
            if calls >= config.max_calls:
                return (f"the run's limit of {config.max_calls} model calls is used up ({calls} made by this run and the "
                        "runs it resumes); raise --max-calls to go on")
            if config.max_cost_usd is not None and cost >= config.max_cost_usd:
                return (f"the run's limit of ${config.max_cost_usd:.2f} (estimated) is used up (${cost:.2f} spent by this "
                        "run and the runs it resumes); raise --max-cost to go on")
            return None

        def halt(reasons: list[str]) -> None:
            state["halted"] = reasons
            state["updated_at"] = datetime.now().isoformat(timespec="seconds")
            write_json(state_path, state)
            echo(f"Evolution stopped; run the same command again to resume from here: {'; '.join(reasons)}")

        lock = threading.RLock()
        stopped = threading.Event()  # a halt: no batch starts after it, and those already playing finish and are kept

        def evaluate(cache: dict, key: str, *, candidate: dict, opponents: list[Path], games: int, seed: int,
                     generation: int, stage: int) -> dict | None:
            """One candidate's batch, from the checkpoint if it was played before. None when the run must stop: the
            budget is used up, or the batch came back halted (a subscription limit, the budget). A halted batch is not
            kept, so a resume plays the candidate's whole batch again on the same seeds and pods."""
            with lock:  # batches may be played at once (`pod_games`): the state and checkpoint are shared
                if key in cache:
                    return cache[key]
                if stopped.is_set():
                    return None
                if why := over_budget():
                    halt([why])
                    stopped.set()
                    return None
            res = _normalize_eval_result(
                eval_fn(candidate=candidate, opponents=opponents, games=games, seed=seed, generation=generation, stage=stage),
                games,
            )
            with lock:
                # Spent is spent, whether or not the batch finished
                state["total_llm_calls"] = int(state.get("total_llm_calls", 0)) + res["llm_calls"]
                state["total_cost_usd"] = round(float(state.get("total_cost_usd", 0.0)) + res["estimated_cost_usd"], 4)
                if res.get("halted"):
                    halt(list(res["halted"]))
                    stopped.set()
                    return None
                cache[key] = res
                state["total_games"] = int(state.get("total_games", 0)) + res["games"] + res["excluded_games"]
                state["total_excluded_games"] = int(state.get("total_excluded_games", 0)) + res["excluded_games"]
                state["updated_at"] = datetime.now().isoformat(timespec="seconds")
                write_json(state_path, state)
                return res

        start_gen = int(state.get("completed_generations", 0))
        if start_gen >= config.generations:
            echo(f"Evolution already completed {start_gen}/{config.generations} generation(s).")

        for gen in range(start_gen, config.generations):
            gen_dir = out_dir / f"gen-{gen:03d}"
            gen_rng = random.Random(f"evolve-gen-{config.seed}-{gen}")

            partial = state.get("partial_generation")
            if isinstance(partial, dict) and partial.get("generation") == gen and partial.get("population"):
                population = partial["population"]
                cached_stage_results: dict[str, dict] = partial.get("stage_results") or {}
            else:
                if gen == 0:
                    population = _build_initial_population(
                        commanders,
                        base_main,
                        pool_cards,
                        config=run_config,
                        rng=gen_rng,
                        role_map=effective_role_map,
                        card_db=card_db,
                        combos=combos,
                    )
                else:
                    population = select_next_generation(
                        state["last_population"],
                        base_main,
                        pool_cards,
                        config=run_config,
                        rng=gen_rng,
                        commanders=commanders,
                        role_map=effective_role_map,
                        card_db=card_db,
                        generation=gen,
                        combos=combos,
                    )
                cached_stage_results = {}

            _write_generation_decks(gen_dir, population)
            state["partial_generation"] = {
                "generation": gen,
                "population": population,
                "stage_results": cached_stage_results,
            }
            write_json(state_path, state)

            # Initialize per-candidate accumulators
            acc: dict[str, dict] = {
                c["id"]: {
                    "games": 0,
                    "wins": 0,
                    "borda_sum": 0.0,
                    "stage_reached": 0,
                    "stages": [],
                    "attribution": {},
                    "llm_calls": 0,
                    "cost_usd": 0.0,
                    "excluded_games": 0,
                    "fallback_games": 0,
                }
                for c in population
            }

            active_ids = [c["id"] for c in population]
            cand_by_id = {c["id"]: c for c in population}
            stage_logs: list[dict] = []
            gen_seed_base = config.seed + gen * 100_000

            for stage_idx, stage_n_games in enumerate(config.stage_games):
                stage_seed = gen_seed_base + stage_idx * 10_000
                blocks = stage_blocks(config, generation=gen, stage=stage_idx, games=stage_n_games)
                pod_opponents = blocks[0][2]
                echo(
                    f"[Gen {gen:02d} Stage {stage_idx + 1}/{len(config.stage_games)}] "
                    f"Evaluating {len(active_ids)} candidate(s) x {stage_n_games} game(s) (seed={stage_seed}"
                    + (f", {len(blocks)} pods" if len(blocks) > 1 else "") + ")"
                )

                def play(job: tuple[str, tuple[str, int, list[Path], int]], stage_idx: int = stage_idx) -> dict | None:
                    cid, (block_key, block_seed, block_pod, block_games) = job
                    candidate = cand_by_id[cid]
                    if block_key:
                        candidate = {**candidate, "eval_dir": str(gen_dir / "evals" / f"stage-{stage_idx}"
                                                                  / f"pod-{block_key[:-1]}" / cid)}
                    return evaluate(cached_stage_results, f"{stage_idx}:{block_key}{cid}", candidate=candidate,
                                    opponents=block_pod, games=block_games, seed=block_seed, generation=gen, stage=stage_idx)

                jobs = [(cid, block) for cid in active_ids for block in blocks]
                at_once = max(1, config.workers // config.pod_games) if config.pod_games > 0 else 1
                outcomes: list[dict | None] = []
                if at_once > 1 and len(jobs) > 1:
                    with ThreadPoolExecutor(max_workers=min(at_once, len(jobs))) as pool:
                        outcomes = list(pool.map(play, jobs))
                else:
                    for job in jobs:
                        outcomes.append(play(job))
                        if outcomes[-1] is None:
                            break
                if len(outcomes) < len(jobs) or any(norm_res is None for norm_res in outcomes):
                    return state

                for (cid, block), norm_res in zip(jobs, outcomes):
                    a = acc[cid]
                    a["games"] += norm_res["games"]
                    a["wins"] += norm_res["wins"]
                    a["borda_sum"] += norm_res["avg_borda"] * norm_res["games"]
                    a["stage_reached"] = stage_idx + 1
                    a["llm_calls"] += norm_res["llm_calls"]
                    a["cost_usd"] = round(a["cost_usd"] + norm_res["estimated_cost_usd"], 4)
                    a["excluded_games"] += norm_res["excluded_games"]
                    a["fallback_games"] += norm_res["fallback_games"]
                    a["stages"].append(
                        {
                            "stage": stage_idx,
                            "pod": block[0][:-1] or None,
                            "seed": block[1],
                            "games": norm_res["games"],
                            "excluded_games": norm_res["excluded_games"],
                            "wins": norm_res["wins"],
                            "win_rate": norm_res["win_rate"],
                            "avg_borda": norm_res["avg_borda"],
                        }
                    )
                    if norm_res.get("attribution"):
                        # Keep attribution from deepest/largest sample for each card
                        for cname, cstats in norm_res["attribution"].items():
                            prev = a["attribution"].get(cname)
                            if prev is None or int(cstats.get("seen", 0)) >= int(prev.get("seen", 0)):
                                a["attribution"][cname] = cstats

                # Compute cumulative fitness for currently active candidates
                for cid in active_ids:
                    a = acc[cid]
                    g_tot = a["games"]
                    wr = (a["wins"] / g_tot) if g_tot else 0.0
                    borda = (a["borda_sum"] / g_tot) if g_tot else 0.0
                    a["win_rate"] = round(wr, 6)
                    a["avg_borda"] = round(borda, 6)
                    a["fitness"] = compute_fitness(wr, borda, borda_weight=config.borda_weight)

                stage_ranking = sorted(
                    active_ids,
                    key=lambda cid: (
                        -acc[cid]["fitness"],
                        -acc[cid]["avg_borda"],
                        -acc[cid]["win_rate"],
                        cid,
                    ),
                )

                # Successive Halving: prune bottom half before next stage
                advanced_ids = list(stage_ranking)
                pruned_ids: list[str] = []
                if stage_idx < len(config.stage_games) - 1 and len(stage_ranking) > 1:
                    half = math.ceil(len(stage_ranking) / 2)
                    keep = max(1, min(len(stage_ranking) - 1, max(config.elites, half)))
                    advanced_ids = stage_ranking[:keep]
                    pruned_ids = stage_ranking[keep:]

                stage_logs.append(
                    {
                        "stage": stage_idx,
                        "games_per_candidate": stage_n_games,
                        "seed": stage_seed,
                        "opponents": [str(p) for p in pod_opponents],
                        **({"pods": [[str(p) for p in block[2]] for block in blocks]} if len(blocks) > 1 else {}),
                        "evaluated": stage_ranking,
                        "advanced": advanced_ids,
                        "pruned": pruned_ids,
                    }
                )
                active_ids = advanced_ids

            # Finalize candidate records for this generation
            evaluated_pop: list[dict] = []
            for cand in population:
                a = acc[cand["id"]]
                rec = {
                    **cand,
                    "games": a["games"],
                    "wins": a["wins"],
                    "win_rate": a.get("win_rate", 0.0),
                    "avg_borda": a.get("avg_borda", 0.0),
                    "fitness": a.get("fitness", 0.0),
                    "stage_reached": a["stage_reached"],
                    "stages": a["stages"],
                    "attribution": a["attribution"],
                    "llm_calls": a["llm_calls"],
                    "cost_usd": a["cost_usd"],
                    # games left out of fitness because this deck's pilot fell back to Forge's AI, and games in
                    # which any seat did
                    "excluded_games": a["excluded_games"],
                    "fallback_games": a["fallback_games"],
                }
                evaluated_pop.append(rec)

            evaluated_pop.sort(key=_candidate_rank_key)
            gen_best = evaluated_pop[0]
            mean_fit = round(sum(c["fitness"] for c in evaluated_pop) / len(evaluated_pop), 6)
            finalists = [c["id"] for c in evaluated_pop if c["stage_reached"] == len(config.stage_games)]

            gen_summary = {
                "generation": gen,
                "population_size": len(evaluated_pop),
                "finalists": finalists,
                "mean_fitness": mean_fit,
                "best_id": gen_best["id"],
                "best_fitness": gen_best["fitness"],
                "best_win_rate": gen_best["win_rate"],
                "best_borda": gen_best["avg_borda"],
                "best_origin": gen_best["origin"],
                "excluded_games": sum(c["excluded_games"] for c in evaluated_pop),
                "stages": stage_logs,
                "candidates": [
                    {k: v for k, v in c.items() if k != "attribution"}
                    for c in evaluated_pop
                ],
            }
            write_json(gen_dir / "summary.json", gen_summary)

            # The best is chosen among this generation's finalists only: they played the same games. A best kept across
            # generations compares scores from different pods, and the luckiest of many draws wins it (winner's curse).
            best = _best_record(gen_best, base_main)
            _write_best_artifacts(out_dir, best, base_main, commanders, card_db=card_db, combos=combos)

            state["completed_generations"] = gen + 1
            state["generations_history"].append(
                {
                    "generation": gen,
                    "population_size": len(evaluated_pop),
                    "finalists": len(finalists),
                    "mean_fitness": mean_fit,
                    "best_id": gen_best["id"],
                    "best_fitness": gen_best["fitness"],
                    "best_win_rate": gen_best["win_rate"],
                    "best_borda": gen_best["avg_borda"],
                    "best_origin": gen_best["origin"],
                    "excluded_games": sum(c["excluded_games"] for c in evaluated_pop),
                }
            )
            state["last_population"] = evaluated_pop
            state["partial_generation"] = None
            state["best_candidate"] = best
            state["wall_seconds"] = round(float(state.get("wall_seconds", 0.0)) + (time.monotonic() - t0), 2)
            t0 = time.monotonic()
            state["updated_at"] = datetime.now().isoformat(timespec="seconds")
            write_json(state_path, state)

            echo(
                f"  -> Gen {gen:02d} complete: best={gen_best['id']} ({gen_best['origin']}) "
                f"fit={gen_best['fitness']:.4f} borda={gen_best['avg_borda'] * 100:.1f}% "
                f"WR={gen_best['win_rate'] * 100:.1f}% | mean={mean_fit:.4f}"
            )

        # Confirmation: the best against the base on fresh seeds and pods that both decks play, game for game. The best
        # won a selection on its generation's games, so its score there is biased upward; on games it was not chosen
        # on, the paired difference is not.
        best = state.get("best_candidate")
        if best is None or config.confirm_games == 0:
            return state
        against_main, against_name, against_key = base_main, "the base deck", None
        if config.confirm_against is not None:
            against_commanders, against_main, _ = load_base_deck(Path(config.confirm_against), card_db)
            if sorted(against_commanders) != sorted(commanders):
                raise ValueError(f"--confirm-against {config.confirm_against} has commanders {against_commanders}, "
                                 f"not the base deck's {commanders}.")
            against_name, against_key = Path(config.confirm_against).name, str(config.confirm_against)
        confirmation = state.get("confirmation") or {}
        if (confirmation.get("best_id") != best["id"] or confirmation.get("games") != config.confirm_games
                or confirmation.get("against") != against_key):
            confirmation = {"best_id": best["id"], "games": config.confirm_games, "against": against_key, "results": {},
                            "summary": None}
            state["confirmation"] = confirmation
        if confirmation["summary"] is None:
            if deck_signature(best["main"]) == deck_signature(against_main):
                confirmation["summary"] = {"same_as_base": True, "distinguishable": False,
                                           "verdict": f"The best deck is {against_name}: there is nothing to confirm."}
            else:
                confirm_dir = out_dir / "confirm"
                confirm_dir.mkdir(parents=True, exist_ok=True)
                decks: dict[str, dict] = {}
                for label, main in (("base", against_main), ("best", best["main"])):
                    path = confirm_dir / f"{label}.txt"
                    path.write_text(format_decklist_mtgo(commanders, main), encoding="utf-8")
                    decks[label] = {"id": f"confirm-{label}", "generation": -1, "origin": label,
                                    "commanders": list(commanders), "main": list(main), "deck_path": str(path)}
                echo(f"[Confirmation] {best['id']} against {against_name}, {config.confirm_games} game(s) each on shared seeds")
                def confirm(job: tuple[int, tuple[int, list[Path], int], str]) -> dict | None:
                    block, (seed, pod, n_games), label = job
                    return evaluate(confirmation["results"], f"{block}:{label}",
                                    candidate={**decks[label], "eval_dir": str(confirm_dir / "evals" / f"pod-{block}" / label)},
                                    opponents=pod, games=n_games, seed=seed, generation=-1, stage=block)

                jobs = [(block, pod, label) for block, pod in enumerate(_confirmation_pods(config)) for label in decks]
                at_once = max(1, config.workers // config.pod_games) if config.pod_games > 0 else 1
                if at_once > 1 and len(jobs) > 1:
                    with ThreadPoolExecutor(max_workers=min(at_once, len(jobs))) as pool:
                        outcomes = list(pool.map(confirm, jobs))
                else:
                    outcomes = []
                    for job in jobs:
                        outcomes.append(confirm(job))
                        if outcomes[-1] is None:
                            break
                if len(outcomes) < len(jobs) or any(res is None for res in outcomes):
                    return state
                confirmation["summary"] = {**confirmation_summary(confirmation["results"], borda_weight=config.borda_weight,
                                                                  against=against_name),
                                           **({"against": against_key} if against_key else {})}
            state["wall_seconds"] = round(float(state.get("wall_seconds", 0.0)) + (time.monotonic() - t0), 2)
            state["updated_at"] = datetime.now().isoformat(timespec="seconds")
            write_json(state_path, state)
            _write_best_artifacts(out_dir, best, base_main, commanders, card_db=card_db, combos=combos,
                                  confirmation=confirmation["summary"])
            echo(f"[Confirmation] {confirmation['summary']['verdict']}")
        return state
    finally:
        if owns_db and card_db is not None:
            card_db.close()


def render_evolution_report(state: dict) -> str:
    """Render a crisp terminal summary report for an evolution state dict."""
    history = state.get("generations_history") or []
    best = state.get("best_candidate")
    cfg = state.get("config") or {}
    target_b = cfg.get("target_bracket")
    bracket_lbl = f"Bracket {target_b}" if target_b is not None else "Unrestricted"
    total_games = int(state.get("total_games") or 0)
    best_fit = f"{best['fitness']:.4f}" if best else "-"

    lines = [
        f"FORGE EVOLUTION REPORT  {len(history)} generation(s) | {total_games} game(s) | {bracket_lbl} | Best fitness: {best_fit}",
    ]
    if excluded := int(state.get("total_excluded_games") or 0):
        lines.append(f"  {excluded} game(s) left out of fitness: the deck under test fell back to Forge's AI in them")
    if state.get("halted"):
        lines.append(f"  STOPPED: {'; '.join(state['halted'])}")
    if state.get("total_llm_calls") or state.get("total_cost_usd"):
        lines.append(
            f"  LLM telemetry: {state.get('total_llm_calls', 0)} call(s), "
            f"${float(state.get('total_cost_usd', 0.0)):.2f} est. | Wall time: {float(state.get('wall_seconds', 0.0)):.1f}s"
        )

    if history:
        lines.append("")
        lines.append("GEN  cands  finalists  best_fit  best_borda  best_wr   mean_fit  best_id")
        for row in history:
            lines.append(
                f" {row['generation']:>2}  {row['population_size']:>5}  {row['finalists']:>9}  "
                f"{row['best_fitness']:>8.4f}  {row['best_borda'] * 100:>9.1f}%  {row['best_win_rate'] * 100:>6.1f}%  "
                f"{row['mean_fitness']:>8.4f}  {row['best_id']} ({row.get('best_origin', '')})"
            )

    summary = (state.get("confirmation") or {}).get("summary")
    if best:
        lines.append("")
        lines.append(f"BEST  {best['id']}, the best finalist of generation {best['generation']} on the games they shared "
                     f"(fitness {best['fitness']:.4f} there, biased upward by the choice)")
        if summary:
            lines.append(f"CONFIRMATION  {summary['verdict']}")
        elif int(cfg.get("confirm_games") or 0) > 0:
            lines.append("CONFIRMATION  not run yet: resume the run to play it")
    if best:
        diff = best.get("diff_vs_base") or {}
        removed = diff.get("removed") or []
        added = diff.get("added") or []
        lines.append("")
        lines.append(f"BEST DECK DIFF VS BASE ({best['id']}, {len(added)} swap(s)):")
        if not removed and not added:
            lines.append("  (identical to base deck)")
        else:
            for card in removed:
                lines.append(f"  - {card}")
            for card in added:
                lines.append(f"  + {card}")

    return "\n".join(lines)
