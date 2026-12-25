"""Which of many one-for-one swaps make a deck better: every game settles every contested slot by a coin flip.

Each slot holds its old card or its new one. A game's assignment is drawn at random, slot by slot, and its partner game
plays the complement on the same seed, seats and opponents, so every slot is compared over all the games at once, and a
table's difficulty cancels inside each pair. A new card takes the old one's place in the shuffled library.

The effect is measured over the games in which the slot's card was *seen* (drawn, milled, looked at, or in a library that
was searched), old card against new. Whether and when a slot is first seen is settled before its card can matter, so it is
the same for both cards: that keeps the comparison fair, where "games the card was seen in" against "games it was not"
measures how long the deck survived. The games in which the slot was never seen can hold no effect, and only add noise;
they are the check instead: a difference there is a fault of the method, or a pilot playing its decklist, not its hand.
"""

from __future__ import annotations

import json
import math
import random
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..agents import Budget
from ..cards import CardDatabase, normalize_name
from .evolve import (
    EvolutionConfig,
    _is_basic_land,
    _is_land_name,
    _load_base_deck,
    _write_json_atomic,
    combo_locks,
    format_decklist_mtgo,
    game_records,
    pilot_runners,
    resume_mismatches,
    validate_candidate,
    validate_pool_cards,
)
from .pod import play_forge_batch
from .report import _errored, _format_pval, _holm, load_games
from .stats import _two_sided_t_p
from .tags import read_deck_combos

ARMS = ("a", "b")  # a pair's two games: an assignment, and its complement
# The own turn a slot was first seen on, in bands: a card first seen late is seen in games the deck survived, old card or
# new, so the comparison is made within a band. Explained 13% of the outcome's variance over 476 Haiku games.
_TURN_BANDS = (0, 2, 4, 7)
_MIN_UNSEEN = 20  # fewer games than this in which a slot went unseen say nothing about the method


@dataclass(frozen=True)
class Slot:
    """A contested slot: the cards the base runs (`old`) and those that would replace them. Several cards are one slot
    that is swapped whole, for a package that only works together."""

    old: tuple[str, ...]
    new: tuple[str, ...]

    @property
    def label(self) -> str:
        return f"{' + '.join(self.old)} -> {' + '.join(self.new)}"


def parse_slots(text: str) -> list[Slot]:
    """One slot a line, `Old Card -> New Card`; `A + B -> C + D` swaps a package whole; `#` starts a comment."""
    slots = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        old, arrow, new = line.partition("->")
        sides = [tuple(name.strip() for name in side.split(" + ") if name.strip()) for side in (old, new)]
        if not arrow or not sides[0] or len(sides[0]) != len(sides[1]):
            raise ValueError(f"Line {number}: {line!r} is not `Old Card -> New Card`, with as many cards on each side.")
        slots.append(Slot(*sides))
    if not slots:
        raise ValueError("No slots: give at least one `Old Card -> New Card` line.")
    return slots


def check_slots(slots: Sequence[Slot], base_main: Sequence[str], *, locked: frozenset[str], card_db: CardDatabase | None) -> list[Slot]:
    """The slots with their cards' full names. Raises, naming every fault, when the slots cannot be flipped independently."""
    def full(name: str) -> str:
        card = card_db.find(name) if card_db is not None else None
        return card.name if card is not None else name

    slots = [Slot(tuple(map(full, s.old)), tuple(map(full, s.new))) for s in slots]
    count = {}
    for name in base_main:
        count[normalize_name(name)] = count.get(normalize_name(name), 0) + 1
    locks = {normalize_name(name) for name in locked}
    faults, used = [], set()
    for slot in slots:
        for name in (*slot.old, *slot.new):
            norm = normalize_name(name)
            if norm in used:
                faults.append(f"{name} is in two slots")
            used.add(norm)
            if _is_basic_land(name, card_db=card_db):
                faults.append(f"{name}: a basic land has several copies, so which one was seen is not recorded")
        for name in slot.old:
            if count.get(normalize_name(name), 0) != 1:
                faults.append(f"{name} is not in the base deck once")
            if normalize_name(name) in locks:
                faults.append(f"{name} is locked, or a piece of a declared combo")
        faults += [f"{name} is already in the base deck" for name in slot.new if normalize_name(name) in count]
    if faults:
        raise ValueError("These slots cannot be screened:\n" + "".join(f"  - {fault}\n" for fault in faults))
    return slots


def assignment(seed: int, pair: int, n_slots: int) -> list[int]:
    """The coin flips of a pair's first game, 1 for the new card; its second game plays the complement. Drawn pair by
    pair, so a longer run begins with the shorter one's games."""
    rng = random.Random(f"screen-{seed}-{pair}")
    return [rng.randrange(2) for _ in range(n_slots)]


def pair_opponents(opponents: Sequence[Path], seed: int, pair: int) -> list[Path]:
    """The pair's three opponents: the gauntlet is dealt out in threes, reshuffled each time it runs out."""
    pods = len(opponents) // 3
    order = list(opponents)
    random.Random(f"screen-pods-{seed}-{pair // pods}").shuffle(order)
    return order[3 * (pair % pods):][:3]


def deck_with(base_main: Sequence[str], slots: Sequence[Slot], new: Sequence[int]) -> tuple[list[str], dict[str, str]]:
    """The base with the new cards of the slots set to 1, each on the old card's line, and which old card's place in the
    library each of them takes."""
    takes = {card: old for slot, on in zip(slots, new, strict=True) if on for old, card in zip(slot.old, slot.new, strict=True)}
    replaced = {normalize_name(old): card for card, old in takes.items()}
    return [replaced.get(normalize_name(name), name) for name in base_main], takes


def first_seen(seat: Mapping, cards: Sequence[str], *, land: bool) -> int | None:
    """The seat's own turn when a slot holding `cards` was first seen, 0 before play began, None for never. A search of
    the library sees every slot, whatever it finds: counting only what it fetched would count the better card more often.
    A search for lands sees the slots that hold a land in either version (`land`)."""
    if "card_touched" not in seat:
        raise ValueError("this game was recorded by a bridge that does not say which cards were seen; rebuild it (`fcsim forge setup`)")
    fronts = {normalize_name(name.split(" // ")[0]) for name in cards}
    turns = [int(turn) for name, turn in seat["card_touched"].items() if normalize_name(name.split(" // ")[0]) in fronts]
    turns += [int(seat[key]) for key in ("library_searched", *(("library_searched_land",) if land else ())) if key in seat]
    return min(turns, default=None)


# ---------------------------------------------------------------------------
# The effects
# ---------------------------------------------------------------------------


def _band(turn: int) -> int:
    return next((i for i, last in enumerate(_TURN_BANDS) if turn <= last), len(_TURN_BANDS))


def _difference(rows: Sequence[tuple[float, int, int, int]]) -> tuple[float, float, int] | None:
    """New minus old over `(outcome, is_new, stratum, pair)` rows, compared within each stratum: the least-squares
    coefficient of `is_new` beside a mean per stratum, with its standard error clustered by pair, and the pairs. None
    where too few games were played to say."""
    strata: dict[int, list[tuple[float, int, int, int]]] = {}
    for row in rows:
        strata.setdefault(row[2], []).append(row)
    centred = []
    for group in strata.values():
        mean_y = sum(y for y, *_ in group) / len(group)
        mean_z = sum(z for _, z, *_ in group) / len(group)
        centred += [(y - mean_y, z - mean_z, pair) for y, z, _, pair in group]
    spread = sum(z * z for _, z, _ in centred)
    n, pairs = len(rows), len({pair for *_, pair in rows})
    params = 1 + len(strata)
    if spread <= 1e-9 or n <= params or pairs < 3:
        return None
    effect = sum(y * z for y, z, _ in centred) / spread
    score: dict[int, float] = {}
    for y, z, pair in centred:
        score[pair] = score.get(pair, 0.0) + z * (y - effect * z)
    variance = sum(v * v for v in score.values()) / spread**2 * (pairs / (pairs - 1)) * ((n - 1) / (n - params))
    return effect, math.sqrt(variance), pairs


def slot_effects(rows: Sequence[Mapping], n_slots: int) -> list[dict]:
    """Each slot's effect, new card minus old, from the finished games (`new` and `seen` per slot, `borda`, `won`, `pair`).

    `borda`: over the games the slot was seen in. `per_game`: over all games, the first times the share seen. `best_guess`:
    `per_game` drawn toward zero by how much of the slots' spread is noise, since the largest of many estimates is
    mostly the luckiest. `unseen`: over the games the slot was never seen in, which should be zero."""
    out = []
    for j in range(n_slots):
        seen = [r for r in rows if r["seen"][j] is not None]
        unseen = [r for r in rows if r["seen"][j] is None]
        share = len(seen) / len(rows) if rows else 0.0
        effect: dict = {"slot": j, "seen": len(seen), "seen_new": sum(r["new"][j] for r in seen), "share_seen": round(share, 4)}
        for key, group, outcome in (("borda", seen, "borda"), ("won", seen, "won"), ("unseen", unseen, "borda")):
            found = _difference([(float(r[outcome]), r["new"][j], _band(r["seen"][j]) if group is seen else 0, r["pair"]) for r in group])
            if key == "unseen" and len(group) < _MIN_UNSEEN:
                found = None
            effect[key], effect[f"{key}_se"] = (found[0], found[1]) if found else (None, None)
            if key == "borda":
                effect["p"] = _two_sided_t_p(found[0] / found[1], found[2] - 1) if found and found[1] > 1e-9 else None
        if effect["borda"] is not None:
            effect["per_game"] = share * effect["borda"]
            effect["per_game_se"] = math.sqrt((share * effect["borda_se"]) ** 2 + effect["borda"] ** 2 * share * (1 - share) / len(rows))
        else:
            effect["per_game"] = effect["per_game_se"] = None
        out.append(effect)
    for effect, adjusted in zip(out, _holm([e["p"] for e in out]), strict=True):
        effect["p_holm"] = adjusted
    known = [e for e in out if e["per_game"] is not None]
    real = max(0.0, sum(e["per_game"] ** 2 - e["per_game_se"] ** 2 for e in known) / len(known)) if known else 0.0
    for effect in out:
        se = effect["per_game_se"]
        effect["best_guess"] = None if effect["per_game"] is None else effect["per_game"] * real / (real + se**2) if real + se**2 > 0 else 0.0
    return out


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------

# What a resumed screen must share with the run it resumes; the games, budget, workers and timeouts may change
_SAME = ("base_deck", "opponents", "target_bracket", "locked_cards", "land_bounds", "seed", "pilot", "llm_seats", "max_rounds",
         "primers", "session_turns", "backend", "model", "effort", "opponent_backend", "opponent_model", "opponent_effort")


def play_one(config: EvolutionConfig, card_db: CardDatabase, budget: Budget, decks: Sequence[Path], *, seed: int, out_dir: Path,
             echo: Callable[[str], None], own: int = 0, takes: Mapping[str, str] | None = None) -> dict:
    """One game of a pod as the config says, `model` playing the deck at place `own`: the game, the decks' names at the
    table in the order given, and what it cost now. A game broken off in `out_dir` (a limit, the budget, a kill) goes on
    from its last answer."""
    past = broken_off(out_dir) if config.pilot == "llm" else None
    spent = budget.child()  # what this game spent; games are played at once
    needs_runner = config.pilot == "llm" and config.llm_seats.strip().lower() not in ("", "none", "ai", "off")
    summary = play_forge_batch(
        list(decks), card_db, games=1, workers=1, seed=seed, llm_seats=config.llm_seats,
        runner_factory=pilot_runners(config, spent, own=own) if needs_runner else None, budget=spent, max_rounds=config.max_rounds,
        timeout_seconds=config.timeout, watchdog_seconds=config.watchdog, compact_jsonl=True, forge_root=config.forge_root,
        heap_mb=config.heap_mb, out_root=out_dir, wait_for_limit=config.wait_for_limit, pilot=config.pilot,
        library_keys=takes, save_logs=True, recorded=past, echo=echo,
    )
    batch = Path(summary["directory"])
    if past is not None and any(str(game.get("stopped", "")).startswith("RecordMismatch") for game in load_games([batch])):
        echo(f"seed={seed} cannot go on from its record, so it is played again from the start: {'; '.join(summary.get('halted') or [])}")
        for log in out_dir.glob("*/decisions/*.jsonl"):
            log.rename(log.with_suffix(".unusable"))
        return play_one(config, card_db, budget, decks, seed=seed, out_dir=out_dir, echo=echo, own=own, takes=takes)
    names = [seat["name"] for seat in json.loads((batch / "batch.json").read_text(encoding="utf-8"))["seats"]]
    return {"games": load_games([batch]), "names": names, "batch_dir": str(batch), "halted": summary.get("halted"),
            "cost_usd": spent.cost_usd, "llm_calls": spent.calls}


def broken_off(where: Path) -> Path | None:
    """The decisions log to go on from, for a game that has no result yet: the longest, since each attempt's log begins with
    the answers it was given from the one before."""
    logs = [(sum(1 for _ in log.open("rb")), log) for log in where.glob("*/decisions/*.jsonl")]
    return max(logs)[1] if logs else None


def play_out(jobs: Sequence, play: Callable[[Any], tuple[dict, list[str] | None]], rows: list[dict], rows_path: Path, *,
             workers: int) -> list[str]:
    """Play the jobs, several at once, adding each game's row to `rows` and its file as it ends. `play` gives the row and
    why the run must stop, if it must (a limit was reached): the games already begun finish, no more are begun, and the
    reasons are returned."""
    lock, stopped, halted = threading.Lock(), threading.Event(), []

    def one(job: Any) -> None:
        if stopped.is_set():
            return
        try:
            row, halt = play(job)
        except BaseException:
            stopped.set()  # a fault of the run, not of a game: the others finish, and it is raised
            raise
        with lock:
            rows.append(row)
            with rows_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            if halt or row["kind"] == "stopped":
                halted.extend(halt or [])
                stopped.set()

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for future in as_completed([pool.submit(one, job) for job in jobs]):
            future.result()
    return halted


def spent_budget(config: EvolutionConfig, rows: Sequence[Mapping]) -> Budget:
    """The run's budget with what its games have cost so far already counted."""
    return Budget(max_calls=config.max_calls, max_cost_usd=config.max_cost_usd, calls=sum(r["llm_calls"] for r in rows),
                  cost_usd=sum(r["cost_usd"] for r in rows))


def game_echo(echo: Callable[[str], None], label: str) -> Callable[[str], None]:
    """What a run of many games says of one: its result, and a game that is going on long."""
    return lambda line: echo(f"[{label}] {line.strip()}") if "seed=" in line or "topped" in line else None


def read_rows(path: Path) -> list[dict]:
    """The games played so far; a last line cut short by a kill is dropped, and its game played again."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _game_row(result: dict, slots: Sequence[Slot], new: Sequence[int], land: Sequence[bool]) -> dict:
    """What the effects need of one game: `kind` is "played", "error" (the engine broke off) or "stopped" (a limit)."""
    game = next(iter(result["games"]), None)
    if game is None or game.get("stopped"):
        return {"kind": "stopped"}
    if _errored(game):
        return {"kind": "error", "error": str(game.get("error") or game.get("win_condition"))[:300]}
    name = result["names"][0]
    (record,) = game_records([game], name)
    seat = next(s for s in game["stats"]["seats"] if s["name"] == name)
    return {"kind": "played", "won": record["won"], "borda": record["borda"], "own_fallbacks": record["own_fallbacks"],
            "other_fallbacks": record["other_fallbacks"], "rounds": game["stats"].get("rounds"),
            "opponents": [s["name"] for s in game["stats"]["seats"] if s is not seat],
            "seen": [first_seen(seat, slot.new if on else slot.old, land=is_land)
                     for slot, on, is_land in zip(slots, new, land, strict=True)]}


def run_screen(config: EvolutionConfig, slots: Sequence[Slot], games: int, *, dry_run: bool = False,
               player: Callable[..., dict] | None = None, card_db: CardDatabase | None = None,
               echo: Callable[[str], None] = lambda line: print(line, flush=True)) -> dict:
    """Play `games` games (rounded up to whole pairs) and measure each slot; `config` gives the deck, the opponents, the
    constraints every list must meet, and how games are played. The same command again goes on from the games in
    `out_dir`; a larger `games` adds pairs. With `dry_run`, every list is checked and the design saved, and nothing played."""
    if len(config.opponents) < 3:
        raise ValueError(f"A screen needs at least 3 opponent decks (got {len(config.opponents)}).")
    pairs = max(1, math.ceil(games / 2))
    out_dir = config.out_dir
    if card_db is None and player is None:
        card_db = CardDatabase()
    commanders, base_main, _ = _load_base_deck(config.base_deck, card_db)
    combos = read_deck_combos(config.base_deck)
    locked = config.locked_cards | combo_locks(combos, base_main)
    slots = check_slots(slots, base_main, locked=locked, card_db=card_db)
    land = [any(_is_land_name(card, card_db=card_db) for card in (*slot.old, *slot.new)) for slot in slots]

    design_path, rows_path = out_dir / "design.json", out_dir / "games.jsonl"
    design = {"schema": 1, "created_at": datetime.now().isoformat(timespec="seconds"), "config": config.to_snapshot(),
              "commanders": commanders, "base_main": base_main, "slots": [[list(s.old), list(s.new)] for s in slots]}
    if design_path.is_file():
        saved = json.loads(design_path.read_text(encoding="utf-8"))
        differ = resume_mismatches(saved["config"], design["config"], keys=_SAME)
        differ += [f"{key} changed" for key in ("commanders", "base_main", "slots") if saved[key] != design[key]]
        if differ:
            raise ValueError(f"Cannot go on with the screen in {out_dir}: its games were played with other settings:\n"
                             + "".join(f"  - {d}\n" for d in differ) + "Pass the run's own settings, or choose another --out.")

    # Every list the coin flips make must be legal and within the constraints, before anything is spent
    if card_db is not None:
        new_cards = [card for slot in slots for card in slot.new]
        _, rejected = validate_pool_cards(new_cards, commanders, card_db=card_db, forge_root=config.forge_root,
                                          check_forge=player is None and config.check_forge_pool)
        if rejected:
            raise ValueError("These new cards cannot be played:\n" + "".join(f"  - {r}\n" for r in rejected))
    faults: dict[str, int] = {}
    jobs = []
    for pair in range(pairs):
        flips = assignment(config.seed, pair, len(slots))
        for arm, new in zip(ARMS, (flips, [1 - f for f in flips]), strict=True):
            main, takes = deck_with(base_main, slots, new)
            _, issues = validate_candidate(commanders, main, target_bracket=config.target_bracket, locked_cards=locked,
                                           land_bounds=config.land_bounds, card_db=card_db, combos=combos)
            for issue in issues:
                faults[issue] = faults.get(issue, 0) + 1
            jobs.append((pair, arm, new, main, takes))
    if faults:
        raise ValueError(f"Some of the {len(jobs)} lists these slots make break the deck's constraints, so nothing was played:\n"
                         + "".join(f"  - {issue} ({n} lists)\n" for issue, n in sorted(faults.items(), key=lambda kv: -kv[1])[:12]))
    out_dir.mkdir(parents=True, exist_ok=True)
    if not design_path.is_file():
        _write_json_atomic(design_path, design)

    rows = read_rows(rows_path)
    done = {(r["pair"], r["arm"]) for r in rows if r["kind"] != "stopped"}
    todo = [job for job in jobs if job[:2] not in done]
    if dry_run or not todo:
        return screen_summary(slots, rows, planned=len(jobs))
    if player is None:
        assert card_db is not None
        budget = spent_budget(config, rows)

        def player(*, deck: Path, opponents: list[Path], **game) -> dict:
            return play_one(config, card_db, budget, [deck, *opponents], **game)

    echo(f"Screening {len(slots)} slot(s): {len(todo)} game(s) to play, {len(done)} already played")

    def play(job: tuple) -> tuple[dict, list[str] | None]:
        pair, arm, new, main, takes = job
        where = out_dir / "pairs" / f"{pair:03d}{arm}"
        where.mkdir(parents=True, exist_ok=True)
        deck = where / "deck.txt"
        deck.write_text(format_decklist_mtgo(commanders, main), encoding="utf-8")
        result = player(deck=deck, takes=takes, opponents=pair_opponents(config.opponents, config.seed, pair),
                        seed=config.seed + pair, out_dir=where, echo=game_echo(echo, f"{pair:03d}{arm}"))
        return {"pair": pair, "arm": arm, "new": list(new), "seed": config.seed + pair, **_game_row(result, slots, new, land),
                "cost_usd": result["cost_usd"], "llm_calls": result["llm_calls"], "batch_dir": result["batch_dir"]}, result["halted"]

    halted = play_out(todo, play, rows, rows_path, workers=config.workers)
    summary = screen_summary(slots, rows, planned=len(jobs))
    if halted:
        summary["halted"] = halted
        echo(f"Stopped early; run the same command again to go on: {'; '.join(halted)}")
    _write_json_atomic(out_dir / "summary.json", summary)
    (out_dir / "report.md").write_text(render_screen(summary) + "\n", encoding="utf-8")
    return summary


def read_screen(out_dir: str | Path) -> dict:
    """The summary of the games a screen has played so far, finished or not."""
    out_dir = Path(out_dir)
    design = json.loads((out_dir / "design.json").read_text(encoding="utf-8"))
    return screen_summary([Slot(tuple(old), tuple(new)) for old, new in design["slots"]], read_rows(out_dir / "games.jsonl"))


def screen_summary(slots: Sequence[Slot], rows: Sequence[dict], *, planned: int | None = None) -> dict:
    """The slots' effects over the games the deck's own pilot played throughout."""
    played = [r for r in rows if r["kind"] == "played"]
    clean = [r for r in played if not r["own_fallbacks"]]
    effects = slot_effects(clean, len(slots))
    checks = [(e["unseen"] / e["unseen_se"]) ** 2 for e in effects if e["unseen_se"] and e["unseen_se"] > 1e-9]
    return {
        "slots": [{**effect, "label": slot.label} for slot, effect in zip(slots, effects, strict=True)],
        "games": len(clean), "planned": planned, "pairs": len({r["pair"] for r in clean}),
        "left_out_fallbacks": len(played) - len(clean), "left_out_errors": sum(r["kind"] == "error" for r in rows),
        "wins": sum(r["won"] for r in clean), "avg_borda": sum(r["borda"] for r in clean) / len(clean) if clean else None,
        "unseen_check": sum(checks) / len(checks) if checks else None,
        "llm_calls": sum(r["llm_calls"] for r in rows), "estimated_cost_usd": round(sum(r["cost_usd"] for r in rows), 4),
    }


def render_screen(summary: dict) -> str:
    """The slots, clearest effect first, in Borda points (a place at a four-player table is 33)."""
    n = summary["games"]
    lines = [f"SCREEN: {len(summary['slots'])} slot(s), {n} game(s) in {summary['pairs']} pair(s)"
             + (f" of {summary['planned']} planned" if summary.get("planned") else "")
             + (f"; left out: {summary['left_out_fallbacks']} with AI fallbacks, {summary['left_out_errors']} broken off"
                if summary["left_out_fallbacks"] or summary["left_out_errors"] else "")]
    if not n:
        return "\n".join([*lines, *(f"  {s['label']}" for s in summary["slots"])])
    lines += [
        f"The deck over all its versions: {summary['wins']} wins ({summary['wins'] / n * 100:.0f}%), Borda "
        f"{summary['avg_borda'] * 100:.1f}% (par 50%). {summary['llm_calls']} model calls, ${summary['estimated_cost_usd']:.2f} estimated.",
        "New card minus old, in points. `when seen`: over games the slot was seen in; `per game`: over all games; `best guess`: "
        "per game, drawn toward zero for noise; `unseen`: games the slot was never seen in, which should be zero.",
        "",
        f"  {'slot':<58} {'seen':>5}  {'when seen':>12}  {'per game':>11}  {'best guess':>10}  {'win when seen':>13}  {'p':>6}  {'Holm p':>6}  {'unseen':>12}",
    ]

    def cell(value: float | None, se: float | None, width: int) -> str:
        return (f"{value * 100:+.1f} ±{se * 100:.1f}" if value is not None and se is not None else "-").rjust(width)

    def clarity(slot: dict) -> float:
        return abs(slot["borda"]) / slot["borda_se"] if slot["borda_se"] else 0.0

    for s in sorted(summary["slots"], key=lambda s: -clarity(s)):
        guess = f"{s['best_guess'] * 100:+.1f}" if s["best_guess"] is not None else "-"
        lines.append(f"  {s['label'][:58]:<58} {s['share_seen'] * 100:4.0f}%  {cell(s['borda'], s['borda_se'], 12)}  "
                     f"{cell(s['per_game'], s['per_game_se'], 11)}  {guess:>10}  {cell(s['won'], s['won_se'], 13)}  "
                     f"{_format_pval(s['p'])}  {_format_pval(s['p_holm'])}  {cell(s['unseen'], s['unseen_se'], 12)}")
    found = [s for s in summary["slots"] if s["p_holm"] is not None and s["p_holm"] < 0.05]
    lines += ["", "Told apart after allowing for the number of slots (Holm p < 0.05): "
              + (", ".join(f"{s['label']} ({'new' if s['borda'] > 0 else 'old'} card better)" for s in found) if found else
                 "none. The rows above are leads at most: retest the ones that matter on fresh games") + "."]
    if summary["unseen_check"] is not None:
        lines.append(f"Check on the method: unseen slots' squared z averages {summary['unseen_check']:.2f} (about 1 when nothing is wrong).")
    return "\n".join(lines)
