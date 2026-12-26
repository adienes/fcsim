"""A deck improved over generations of candidate lists, for noisy and expensive four-player games.

- Common random numbers: all candidates of a generation and stage meet the same pods, seats and seeds.
- Successive halving: the whole population plays a short first stage, the better half goes on to a deeper one.
- Fitness joins placement (Borda), which varies less, with wins.
- Every list meets the deck's rules (`rules`), and what is cut is guided by what each card did (`breeding`).
- The final best is chosen among decks measured on the same games, then confirmed against the base on fresh shared
  seeds: a paired difference with its standard error (`confirm`).
- The run is written to `evolve_state.json` as it goes, and the same command goes on from there. A resume with other
  settings for the seeds or the rules is refused; the budget counts across resumes, and a halted batch stops the run.
"""

from __future__ import annotations

import math
import random
import shutil
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ...cards import CardDatabase
from ...decks.project import deck_argument
from ...decks.tags import read_deck_combos
from ...files import read_json, write_json
from ..analysis.attribution import stratified_card_attribution
from ..analysis.directory import load_games
from ..analysis.records import game_records
from ..batch.pod import play_batch
from ..engine.pool import WorkerPool, each
from .breeding import first_generation, next_generation, rank_key
from .config import EvolutionConfig, resume_mismatches
from .confirm import compute_fitness, confirmation_summary
from .evolved import render_best
from .lists import deck_diff_vs_base, deck_signature, format_decklist_mtgo, load_base_deck
from .rules import CardFacts, DeckRules, combo_locks, playable

Echo = Callable[[str], None]

# The confirmation's seeds start far past any generation's (generation * 100_000 + stage * 10_000), so the best is measured
# on games it was not chosen on.
_CONFIRM_SEED_OFFSET = 50_000_000


@dataclass(frozen=True)
class Block:
    """Games against one pod, the same for every list that plays them."""

    seed: int
    pod: list[Path]
    games: int
    number: int | None = None  # of the blocks a stage is split into; None where it is whole


@dataclass(frozen=True)
class Batch:
    """A block played by one list. `key` is where the checkpoint keeps what came of it."""

    key: str
    candidate: dict  # its "id", "main", "deck_path", and the "eval_dir" its games go to
    block: Block
    generation: int
    stage: int


class Stopped(Exception):
    """A limit was reached. What was played is in the checkpoint, and the same command goes on from it."""


def select_pod_opponents(opponents: Sequence[Path], *, generation: int, stage: int, seed: int) -> list[Path]:
    """The pod of a generation's stage: three opponents, the same for all its candidates, drawn anew from a larger gauntlet
    for each stage."""
    if len(opponents) == 3:
        return list(opponents)
    order = list(range(len(opponents)))
    random.Random(f"evolve-gauntlet-{seed}-{generation}-{stage}").shuffle(order)
    return [opponents[i] for i in order[:3]]


def _shares(games: int, parts: int) -> list[int]:
    return [games // parts + (part < games % parts) for part in range(parts)]


def stage_blocks(config: EvolutionConfig, *, generation: int, stage: int, games: int) -> list[Block]:
    """A stage's games: against one pod, or with `pod_games` in blocks of about that many, each against its own pod and on
    its own seeds, so that a stage's verdict is not one pod's."""
    seed = config.seed + generation * 100_000 + stage * 10_000
    if not config.pod_games or games <= config.pod_games:
        return [Block(seed, select_pod_opponents(config.opponents, generation=generation, stage=stage, seed=config.seed), games)]
    return [Block(seed + k * 100, select_pod_opponents(config.opponents, generation=generation, stage=stage * 1_000 + k + 1, seed=config.seed), n, k)
            for k, n in enumerate(_shares(games, math.ceil(games / config.pod_games)))]


def confirmation_blocks(config: EvolutionConfig) -> list[Block]:
    """The confirmation's games. A gauntlet of three is one pod; a larger one is split into pods of about ten games, or of
    `pod_games`, rotated as the generations' are."""
    seed = config.seed + _CONFIRM_SEED_OFFSET
    if len(config.opponents) == 3:
        return [Block(seed, list(config.opponents), config.confirm_games, 0)]
    pods = max(1, math.ceil(config.confirm_games / config.pod_games) if config.pod_games else round(config.confirm_games / 10))
    return [Block(seed + k * 1_000, select_pod_opponents(config.opponents, generation=-1, stage=k, seed=config.seed), n, k)
            for k, n in enumerate(_shares(config.confirm_games, pods)) if n]


@dataclass
class Tally:
    """What a candidate's batches came to. The games in which its pilot fell back to Forge's AI are not counted in them: part
    of such a game measured Forge's play of the deck, not the pilot's."""

    games: int = 0
    wins: int = 0
    borda: float = 0.0
    stage_reached: int = 0
    stages: list[dict] = field(default_factory=list)
    attribution: dict[str, dict] = field(default_factory=dict)
    llm_calls: int = 0
    cost_usd: float = 0.0
    excluded_games: int = 0
    fallback_games: int = 0

    def add(self, batch: Batch, came: dict) -> None:
        self.games += came["games"]
        self.wins += came["wins"]
        self.borda += came["avg_borda"] * came["games"]
        self.stage_reached = batch.stage + 1
        self.llm_calls += came["llm_calls"]
        self.cost_usd = round(self.cost_usd + came["estimated_cost_usd"], 4)
        self.excluded_games += came["excluded_games"]
        self.fallback_games += came["fallback_games"]
        self.stages.append({"stage": batch.stage, "pod": None if batch.block.number is None else str(batch.block.number), "seed": batch.block.seed,
                            **{key: came[key] for key in ("games", "excluded_games", "wins", "win_rate", "avg_borda")}})
        for card, stats in came["attribution"].items():  # each card's figures from the batch that saw it most
            if card not in self.attribution or stats["seen"] >= self.attribution[card]["seen"]:
                self.attribution[card] = stats

    def record(self, borda_weight: float) -> dict:
        win_rate, borda = (self.wins / self.games, self.borda / self.games) if self.games else (0.0, 0.0)
        return {**{key: getattr(self, key) for key in ("games", "wins", "stage_reached", "stages", "attribution", "llm_calls", "cost_usd",
                                                       "excluded_games", "fallback_games")},
                "win_rate": round(win_rate, 6), "avg_borda": round(borda, 6), "fitness": compute_fitness(win_rate, borda, borda_weight=borda_weight)}


def _counted(raw: dict) -> dict:
    """An evaluator's batch as the checkpoint keeps it: the games the deck's own pilot played throughout, and how many not."""
    per_game = raw["per_game"]
    counted = [game for game in per_game if not game["own_fallbacks"]]
    games, wins = len(counted), sum(1 for game in counted if game["won"])
    return {
        "games": games,
        "wins": wins,
        "win_rate": round(wins / games, 6) if games else 0.0,
        "avg_borda": round(sum(float(game["borda"]) for game in counted) / games, 6) if games else 0.0,
        "excluded_games": len(per_game) - games,
        "fallback_games": sum(1 for game in per_game if game["own_fallbacks"] or game["other_fallbacks"]),
        **{key: raw.get(key) for key in ("per_game", "attribution", "estimated_cost_usd", "llm_calls", "batch_dir", "halted")},
    }


class Evolution:
    """A run as it stands. `state` is what `evolve_state.json` holds: written after every batch, and read to go on."""

    def __init__(self, config: EvolutionConfig, facts: CardFacts, echo: Echo, *, check_forge: bool) -> None:
        self.config, self.echo = config, echo
        self.out_dir = config.out_dir
        self.path = self.out_dir / "evolve_state.json"
        self.lock = threading.RLock()  # batches may be played at once, and share the state
        self.stopped = threading.Event()  # no batch begins after it; those already playing finish and are kept
        if self.path.is_file():
            self.state = self._resumed()
            self.rules = self._rules(facts)
            _, self.project = deck_argument(config.base_deck)
        else:
            commanders, main, self.project = load_base_deck(config.base_deck, facts.card_db)
            if not commanders:
                raise ValueError(f"Base deck {config.base_deck} has no commander.")
            # The combos as declared when the run began: the constraints stay those every candidate met
            self.state = {**_nothing_yet(), "created_at": _now(), "config": config.to_snapshot(), "commanders": commanders, "base_main": main,
                          "combos": read_deck_combos(config.base_deck)}
            self.rules = self._rules(facts)
            self._check(check_forge)
            self._save()
        self.before, self.began = self.state["wall_seconds"], time.monotonic()

    def _rules(self, facts: CardFacts) -> DeckRules:
        config, state = self.config, self.state
        return DeckRules(commanders=state["commanders"], facts=facts, target_bracket=config.target_bracket, land_bounds=config.land_bounds,
                         locked=config.locked_cards | combo_locks(state["combos"], state["base_main"]), combos=state["combos"])

    def _resumed(self) -> dict:
        state = {**_nothing_yet(), **read_json(self.path)}
        if differ := resume_mismatches(state["config"], self.config.to_snapshot()):
            raise ValueError(f"Cannot resume the evolution in {self.out_dir}: these settings differ from the run's, and its candidates "
                             "would no longer share seeds, pods or constraints:\n" + "".join(f"  - {d}\n" for d in differ)
                             + "Pass the run's own settings, or choose another --out.")
        state.pop("halted", None)  # it goes on from where a halt left it
        self.echo(f"Resuming evolution in {self.out_dir} from generation {state['completed_generations']}/{self.config.generations}")
        return state

    def _check(self, check_forge: bool) -> None:
        """Before anything is spent: every candidate descends from the base, and an invalid one makes invalid children."""
        config = self.config
        issues = self.rules.problems(self.state["base_main"])
        if issues and not config.allow_invalid_base:
            raise ValueError(f"The base deck {config.base_deck} fails validation, so nothing was played:\n" + "".join(f"  - {i}\n" for i in issues)
                             + "Fix the list or the constraints, or pass --allow-invalid-base to evolve it as it is.")
        pool, rejected = playable(config.pool_cards, self.rules, forge_root=config.forge_root, check_forge=check_forge and config.check_forge_pool)
        if not pool:
            detail = f" ({len(rejected)} rejected: {'; '.join(rejected[:5])})" if rejected else ""
            raise ValueError(f"No valid pool cards available for evolution{detail}.")
        self.state |= {"pool_cards": pool, "rejected_pool": rejected, "base_validation": {"valid": not issues, "issues": issues}}

    def _save(self) -> None:
        self.state["updated_at"] = _now()
        write_json(self.path, self.state)

    def _clock(self) -> None:
        self.state["wall_seconds"] = round(self.before + time.monotonic() - self.began, 2)

    # ------------------------------------------------------------------ batches

    def _halt(self, reasons: list[str]) -> None:
        self.state["halted"] = reasons
        self._save()
        self.stopped.set()
        self.echo(f"Evolution stopped; run the same command again to resume from here: {'; '.join(reasons)}")

    def _used_up(self) -> str | None:
        calls, cost, config = self.state["total_llm_calls"], self.state["total_cost_usd"], self.config
        if calls >= config.max_calls:
            return (f"the run's limit of {config.max_calls} model calls is used up ({calls} made by this run and the "
                    "runs it resumes); raise --max-calls to go on")
        if config.max_cost_usd is not None and cost >= config.max_cost_usd:
            return (f"the run's limit of ${config.max_cost_usd:.2f} (estimated) is used up (${cost:.2f} spent by this "
                    "run and the runs it resumes); raise --max-cost to go on")
        return None

    def _play(self, batches: Sequence[Batch], kept: dict) -> list[dict]:
        """What came of each batch, from the checkpoint (`kept`) if it was played before. A batch a limit broke off is not
        kept: a resume goes on with it (`play_batch`), and what it had spent is spent."""

        state = self.state

        def one(batch: Batch) -> dict | None:
            with self.lock:
                if batch.key in kept:
                    return kept[batch.key]
                if self.stopped.is_set():
                    return None
                if why := self._used_up():
                    self._halt([why])
                    return None
            block = batch.block
            came = _counted(self.evaluate(candidate=batch.candidate, opponents=block.pod, games=block.games, seed=block.seed,
                                          generation=batch.generation, stage=batch.stage))
            with self.lock:
                state["total_llm_calls"] += came["llm_calls"]  # spent is spent, whether or not the batch finished
                state["total_cost_usd"] = round(state["total_cost_usd"] + came["estimated_cost_usd"], 4)
                if came["halted"]:
                    self._halt(list(came["halted"]))
                    return None
                kept[batch.key] = came
                state["total_games"] += came["games"] + came["excluded_games"]
                state["total_excluded_games"] += came["excluded_games"]
                self._save()
                return came

        results = each(batches, one, at_once=self.config.batches_at_once, stop=self.stopped)
        if any(came is None for came in results):
            raise Stopped
        return results

    def _placed(self, folder: Path, name: str, main: Sequence[str]) -> str:
        """Where a batch finds a list: a file; or with `primers` and a base that has one, a deck project beside its primer."""
        text = format_decklist_mtgo(self.state["commanders"], main)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.txt"
        path.write_text(text, encoding="utf-8")
        if not self.config.primers or self.project is None or not self.project.primer():
            return str(path)
        home = folder / name
        home.mkdir(exist_ok=True)
        (home / "current.txt").write_text(text, encoding="utf-8")
        for given in ("deck.toml", "primer.md"):
            if (self.project.path / given).is_file():
                shutil.copyfile(self.project.path / given, home / given)
        return str(home)

    # ------------------------------------------------------------------ generations

    def play(self, evaluate: Callable[..., dict]) -> dict:
        """The run to its end, or to a limit; its state."""
        self.evaluate = evaluate
        done, wanted = self.state["completed_generations"], self.config.generations
        if done >= wanted:
            self.echo(f"Evolution already completed {done}/{wanted} generation(s).")
        try:
            for number in range(done, wanted):
                self._generation(number)
            self._confirm()
        except Stopped:
            pass
        return self.state

    def _population(self, number: int) -> dict:
        """The generation's candidates and what is known of them: as the checkpoint has it, else bred now."""
        config, state = self.config, self.state
        partial = state["partial_generation"]
        if not partial or partial["generation"] != number:
            rng = random.Random(f"evolve-gen-{config.seed}-{number}")
            base, pool = state["base_main"], state["pool_cards"]
            population = (next_generation(state["last_population"], base, pool, self.rules, config, rng, number) if number
                          else first_generation(base, pool, self.rules, config, rng))
            partial = state["partial_generation"] = {"generation": number, "population": population, "stage_results": {}}
        for candidate in partial["population"]:
            candidate["deck_path"] = self._placed(self.out_dir / f"gen-{number:03d}", f"cand-{candidate['index']:02d}", candidate["main"])
        self._save()
        return partial

    def _generation(self, number: int) -> None:
        config = self.config
        folder = self.out_dir / f"gen-{number:03d}"
        partial = self._population(number)
        population = {candidate["id"]: candidate for candidate in partial["population"]}
        tallies = {one: Tally() for one in population}
        active, stages = list(population), []
        for stage, games in enumerate(config.stage_games):
            blocks = stage_blocks(config, generation=number, stage=stage, games=games)
            split = len(blocks) > 1
            self.echo(f"[Gen {number:02d} Stage {stage + 1}/{len(config.stage_games)}] Evaluating {len(active)} candidate(s) x {games} game(s) "
                      f"(seed={blocks[0].seed}" + (f", {len(blocks)} pods" if split else "") + ")")
            batches = []
            for one in active:
                for block in blocks:
                    where, part = folder / "evals" / f"stage-{stage}", ""
                    if block.number is not None:
                        where, part = where / f"pod-{block.number}", f"{block.number}:"
                    batches.append(Batch(f"{stage}:{part}{one}", {**population[one], "eval_dir": str(where / one)}, block, number, stage))
            for batch, came in zip(batches, self._play(batches, partial["stage_results"]), strict=True):
                tallies[batch.candidate["id"]].add(batch, came)
            ranking = sorted(active, key=lambda one: rank_key({"id": one, **tallies[one].record(config.borda_weight)}))
            keep = len(ranking)
            if stage + 1 < len(config.stage_games) and keep > 1:
                keep = min(keep - 1, max(config.elites, math.ceil(keep / 2)))
            active = ranking[:keep]
            stages.append({"stage": stage, "games_per_candidate": games, "seed": blocks[0].seed, "opponents": [str(p) for p in blocks[0].pod],
                           **({"pods": [[str(p) for p in block.pod] for block in blocks]} if split else {}),
                           "evaluated": ranking, "advanced": active, "pruned": ranking[keep:]})
        measured = sorted(({**candidate, **tallies[one].record(config.borda_weight)} for one, candidate in population.items()), key=rank_key)
        self._conclude(number, measured, stages, folder)

    def _conclude(self, number: int, measured: list[dict], stages: list[dict], folder: Path) -> None:
        """What a generation came to. The best is chosen among its finalists only: they played the same games. A best kept
        across generations compares scores from different pods, and the luckiest of many draws wins it."""
        state = self.state
        best = measured[0]
        finalists = [c["id"] for c in measured if c["stage_reached"] == len(self.config.stage_games)]
        told = {"generation": number, "population_size": len(measured), "mean_fitness": round(sum(c["fitness"] for c in measured) / len(measured), 6),
                "best_id": best["id"], "best_fitness": best["fitness"], "best_win_rate": best["win_rate"], "best_borda": best["avg_borda"],
                "best_origin": best["origin"], "excluded_games": sum(c["excluded_games"] for c in measured)}
        write_json(folder / "summary.json", {**told, "finalists": finalists, "stages": stages,
                                             "candidates": [{k: v for k, v in c.items() if k != "attribution"} for c in measured]})
        state["generations_history"].append({**told, "finalists": len(finalists)})
        state["best_candidate"] = {**{key: best[key] for key in ("id", "generation", "origin", "stage_reached", "games", "wins", "win_rate", "avg_borda",
                                                                 "fitness", "excluded_games", "commanders", "main")},
                                   "diff_vs_base": deck_diff_vs_base(state["base_main"], best["main"])}
        state["completed_generations"], state["last_population"], state["partial_generation"] = number + 1, measured, None
        self._clock()
        self._save()
        self._show_best()
        self.echo(f"  -> Gen {number:02d} complete: best={best['id']} ({best['origin']}) fit={best['fitness']:.4f} "
                  f"borda={best['avg_borda'] * 100:.1f}% WR={best['win_rate'] * 100:.1f}% | mean={told['mean_fitness']:.4f}")

    def _show_best(self) -> None:
        best = self.state["best_candidate"]["main"]
        (self.out_dir / "best.txt").write_text(format_decklist_mtgo(self.state["commanders"], best), encoding="utf-8")
        (self.out_dir / "best_diff.md").write_text(render_best(self.state, self.rules.bracket(best)), encoding="utf-8")

    # ------------------------------------------------------------------ the confirmation

    def _confirm(self) -> None:
        """The best against the base, or against `confirm_against`, on fresh seeds and pods that both decks play, game for
        game. The best won a selection on its generation's games, so its score there is biased upward; on games it was not
        chosen on, the paired difference is not."""
        config, state = self.config, self.state
        best = state["best_candidate"]
        if best is None or not config.confirm_games:
            return
        other, name, given = state["base_main"], "the base deck", None
        if config.confirm_against is not None:
            commanders, other, _ = load_base_deck(Path(config.confirm_against), self.rules.facts.card_db)
            if sorted(commanders) != sorted(state["commanders"]):
                raise ValueError(f"--confirm-against {config.confirm_against} has commanders {commanders}, not the base deck's {state['commanders']}.")
            name, given = Path(config.confirm_against).name, str(config.confirm_against)
        asked = {"best_id": best["id"], "games": config.confirm_games, "against": given}
        now = state["confirmation"]
        if now is None or any(now.get(key) != value for key, value in asked.items()):
            now = state["confirmation"] = {**asked, "results": {}, "summary": None}
        if now["summary"] is None:
            if deck_signature(best["main"]) == deck_signature(other):
                now["summary"] = {"same_as_base": True, "distinguishable": False, "verdict": f"The best deck is {name}: there is nothing to confirm."}
            else:
                self.echo(f"[Confirmation] {best['id']} against {name}, {config.confirm_games} game(s) each on shared seeds")
                folder = self.out_dir / "confirm"
                decks = {label: {"id": f"confirm-{label}", "generation": -1, "origin": label, "commanders": list(state["commanders"]), "main": list(main),
                                 "deck_path": self._placed(folder, label, main)} for label, main in (("base", other), ("best", best["main"]))}
                self._play([Batch(f"{block.number}:{label}", {**deck, "eval_dir": str(folder / "evals" / f"pod-{block.number}" / label)}, block, -1, block.number)
                            for block in confirmation_blocks(config) for label, deck in decks.items()], now["results"])
                now["summary"] = {**confirmation_summary(now["results"], borda_weight=config.borda_weight, against=name),
                                  **({"against": given} if given else {})}
            self._clock()
        self._save()
        self._show_best()
        self.echo(f"[Confirmation] {now['summary']['verdict']}")


def _nothing_yet() -> dict:
    return {"schema": 1, "completed_generations": 0, "generations_history": [], "last_population": [], "partial_generation": None,
            "best_candidate": None, "confirmation": None, "total_games": 0, "total_excluded_games": 0, "total_llm_calls": 0,
            "total_cost_usd": 0.0, "wall_seconds": 0.0}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def forge_evaluator(config: EvolutionConfig, card_db: CardDatabase, spent: dict, pool: WorkerPool, echo: Echo) -> Callable[..., dict]:
    """Measures a candidate by playing it on Forge. The run's limits count what its checkpoint has `spent`, resumes included."""
    budget = config.budget(calls=spent["total_llm_calls"], cost_usd=spent["total_cost_usd"])

    def evaluate(*, candidate: dict, opponents: list[Path], games: int, seed: int, generation: int, stage: int) -> dict:
        # What this batch spent, counted by its own share of the budget (batches may be played at once): the summary leaves
        # out the games a limit stopped, which cost too
        own = budget.child()
        summary = play_batch([candidate["deck_path"], *opponents], card_db, config, games=games, seed=seed, out_root=candidate["eval_dir"], go_on=True,
                             pool=pool, budget=own, echo=echo)
        name = summary["names"][0]
        played = load_games([summary["directory"]])
        per_game = game_records(played, name)
        piloted = {record["game"] for record in per_game if not record["own_fallbacks"]}
        return {"per_game": per_game, "attribution": stratified_card_attribution([g for g in played if g["game_id"] in piloted], name),
                "estimated_cost_usd": own.cost_usd, "llm_calls": own.calls, "batch_dir": summary["directory"], "halted": summary.get("halted")}

    return evaluate


def run_evolution(config: EvolutionConfig, *, evaluator: Callable[..., dict] | None = None, card_db: CardDatabase | None = None,
                  facts: CardFacts | None = None, echo: Echo = lambda line: print(line, flush=True)) -> dict:
    """Improve `config.base_deck` with cards of the pool; the state of the run at its end, or where a limit stopped it. The
    same command again goes on from there. `evaluator` stands in for Forge, and `facts` for what the database says."""
    if len(config.opponents) < 3:
        raise ValueError(f"Evolution gauntlet requires at least 3 opponent decks (got {len(config.opponents)}).")
    if evaluator is None and card_db is None:
        card_db = CardDatabase()
    with config.pool() as pool:
        run = Evolution(config, facts or CardFacts(card_db), echo, check_forge=evaluator is None)
        return run.play(evaluator or forge_evaluator(config, card_db, run.state, pool, echo))
