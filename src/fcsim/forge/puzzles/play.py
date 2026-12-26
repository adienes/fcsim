"""A puzzle played: against an answerer, by Forge's AI, at random, and what won it."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path

from ...agents import Runner
from ..engine.worker import ForgeWorker
from ..seat.frames import check_answer
from ..seat.pilots import RandomPilot, SeatAgent
from ..seat.prompt import build_system_prompt
from .book import check_book
from .position import board_of


def first_answer(frame: Mapping) -> dict:
    """An answer that only keeps to the rules: pass, no block, no attack, yes, the first cards offered."""
    if "number_min" in frame:
        return {"number": frame["number_max"], "why": "default"}
    options = frame["options"]
    if frame.get("groups"):
        firsts: dict[int, int] = {}
        for i, option in enumerate(options):
            firsts.setdefault(option["group"], i)
        return {"choices": [firsts[g["group"]] for g in frame["groups"]], "why": "default"}
    if frame["decision"] == "choose_action":
        return {"choices": [next(i for i, o in enumerate(options) if o.get("action") == "pass")], "why": "default"}
    lo, hi = int(frame.get("min", 1)), int(frame.get("max", 1))
    if frame.get("ordered") and hi == len(options):
        lo = hi
    picked: list[int] = []
    for i, option in enumerate(options):  # an option that stands for several alike counts once for each
        picked += [i] * (option.get("copies", 1) if frame.get("repeats") else 1)
    if "least" in frame:  # so many as together are worth enough
        picked.sort(key=lambda i: -options[i]["worth"])
        lo = next(n for n in range(1, len(picked) + 1) if sum(options[i]["worth"] for i in picked[:n]) >= frame["least"])
    return {"choices": picked[:lo], "why": "default"}


def play(worker: ForgeWorker, position: Mapping, solver: int, line: Callable[[dict], dict], defence: Callable[[dict], dict],
         **options: object) -> dict:
    """One attempt at a position: the solver's seat is asked of `line`, every other of `defence`."""

    def answer(frame: dict) -> dict:
        return (line if frame["seat"] == solver else defence)(frame)

    return worker.run_puzzle({"state": board_of(position), "solver": solver, "timeout_seconds": 20, **options}, answer)


RANDOM_TRIES = 20


def how_won(result: Mapping, solver: str) -> list[str]:
    """What ended each opponent, the commonest first."""
    ways: Counter[str] = Counter()
    for name, player in result["players"].items():
        if name == solver:
            if player.get("won_by"):
                ways[f"{player['won_by']} wins the game"] += 1
            continue
        lost = player.get("lost", "")
        fought, burned = result["combat_damage"].get(name, 0), result["noncombat_damage"].get(name, 0)
        if lost == "LifeReachedZero":
            ways["combat damage" if fought and fought >= burned else "damage from spells and abilities" if burned else "life loss"] += 1
        elif lost and lost != "OpponentWon":
            ways[{"CommanderDamage": "commander damage", "Milled": "an empty library", "Poisoned": "poison"}.get(lost, "an effect")] += 1
    return [w for w, _ in ways.most_common()]


def naive_wins(worker: ForgeWorker, position: Mapping, solver: int, **options: object) -> dict:
    """How far players without a plan get against opponents who do nothing: attacking with everything, Forge's own AI, and
    answers drawn at random. A puzzle one of them solves is easy, whatever its line looks like."""

    def drawn(seed: int) -> Callable[[dict], dict]:
        pilot = RandomPilot(seat_index=solver, name="random", seed=seed)

        def answer(frame: dict) -> dict:
            data = pilot.answer(frame)
            return data if check_answer(frame, data) is None else {"fallback_ai": True}

        return answer

    def attacks(frame: dict) -> dict:
        """Every creature attacks the first player it can."""
        if frame["decision"] != "declare_attackers":
            return first_answer(frame)
        each = [[(i, o["label"]) for i, o in enumerate(frame["options"]) if o["group"] == g["group"]] for g in frame["groups"]]
        return {"choices": [next((i for i, label in ways if label.startswith("Attack")), ways[0][0]) for ways in each]}

    def tried(line: Callable[[dict], dict]) -> bool:
        return bool(play(worker, position, solver, line, first_answer, seed=1, **options)["won"])

    return {"attack_with_everything": tried(attacks), "forge_ai": tried(lambda _: {"fallback_ai": True}),
            "random": f"{sum(tried(drawn(n)) for n in range(RANDOM_TRIES))}/{RANDOM_TRIES}"}


def read_puzzle(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def check_puzzle(worker: ForgeWorker, puzzle: Mapping, *, max_runs: int = 4000, max_seconds: float = 600.0) -> tuple[bool, str, int]:
    """Whether a puzzle's own way to win still does, what was found, and in how many games: a change to Forge or to the
    bridge may have broken it."""
    solver = puzzle["position"]["names"].index(puzzle["to_move"])
    return check_book(worker, board_of(puzzle["position"]), solver, puzzle["proof"]["book"], most=max_runs, max_seconds=max_seconds)


def pilot_of(puzzle: Mapping, runner: Runner) -> SeatAgent:
    """A model to play a puzzle, asked as in any game: the board, its options, and which it chooses. It is not told that
    this is a puzzle, that there is a win to find, or how it is scored, and is given no advice on how to play."""
    seat = puzzle["position"]["names"].index(puzzle["to_move"])
    cards: Counter[str] = Counter(puzzle["commander"] or [])
    for line in puzzle["position"]["board"]:
        zone = re.fullmatch(rf"p{seat}(hand|library|graveyard|exile|battlefield)=(.+)", line)
        for card in zone[2].split(";") if zone else ():
            name = card.split("|")[0].rstrip("+")
            if not name.startswith(("t:", "T:")) and "|Owner:" not in card and "|IsCommander" not in card:
                cards[name] += 1
    decklist = "\n".join(f"{n} {name}" for name, n in sorted(cards.items()))
    return SeatAgent(seat_index=seat, name=puzzle["to_move"], runner=runner,
                     system_prompt=build_system_prompt(puzzle["to_move"], puzzle["commander"] or [], decklist, advice=False))
