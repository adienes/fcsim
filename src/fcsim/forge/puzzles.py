"""The library of endgame puzzles: a board, one player to move, and a win to find before an opponent's next turn.

Each comes with a strategy that wins whatever the opponents do, with every block and every play they have (`solve`). They
are gathered from published puzzles, from designs and from drawn positions (`workshop`, `compose`), and a model that plays
one is judged against opponents who defend as well as can be found (`judge`).
"""

from __future__ import annotations

import itertools
import json
import math
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from typing import TypeVar

from fcsim.agents import Halt, Runner
from fcsim.forge.agent import (
    RandomPilot,
    SeatAgent,
    build_system_prompt,
    card_texts,
    check_answer,
    format_state,
)
from fcsim.forge.runtime import ForgeError, ForgeWorker
from fcsim.forge.solve import check_book


T = TypeVar("T")

BOARD = ("names", "round", "board", "copies", "commander_damage", "commander_casts", "turns", "goal", "opening", "starting_life")  # what the bridge deals a position from


def _board(position: Mapping) -> dict:
    """What the bridge deals; a board saved before it said its round has it in its views."""
    return {"round": (position.get("views") or [{"round": 0}])[0]["round"]} | {k: position[k] for k in BOARD if k in position}


# --- Playing a position ---------------------------------------------------------------------------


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

    return worker.run_puzzle({"state": _board(position), "solver": solver, "timeout_seconds": 20, **options}, answer)


# --- What kind of puzzle it is --------------------------------------------------------------------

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


# --- The library ----------------------------------------------------------------------------------


WARMING_UP = 75.0  # seconds in which a new JVM compiles its code beside the game, on up to 0.7 of another core


def _in_parallel(jobs: list[tuple[str, T]], journal: Path, work: Callable[[ForgeWorker, T], dict], *, workers: int,
                 echo: Callable[[str], None], hours: float | None = None) -> None:
    """Does `work` on every job, some at once, and writes what it returns to `journal`, a line a job, under the job's key. A
    key with a line there is not done again, so a stopped run goes on. After `hours` no job is begun. A worker is one JVM on
    one core, and they start one after another: three warming up at once took five and a half cores (2026-12-23)."""
    end = time.monotonic() + hours * 3600 if hours is not None else math.inf
    journal.parent.mkdir(parents=True, exist_ok=True)
    done = {row["key"] for row in read_journal(journal)}
    jobs = [(key, job) for key, job in jobs if key not in done]
    pool: Queue[ForgeWorker] = Queue()
    starts = [threading.Timer(n * WARMING_UP, pool.put, (ForgeWorker(one_core=True),)) for n in range(workers)]
    for start in starts:
        start.daemon = True
        start.start()
    lock = threading.Lock()
    count = itertools.count(1)
    halted: list[str] = []

    def one(item: tuple[str, T]) -> None:
        if halted or time.monotonic() > end:
            return
        key, job = item
        row: dict = {"key": key}
        worker = pool.get()
        started = time.monotonic()
        try:
            row |= work(worker, job)
        except Halt as exc:  # a budget or a subscription limit: this job is left for the next run
            halted.append(str(exc))
            return
        except Exception as exc:  # noqa: BLE001 - one job's failure is written down, and the others go on
            row["result"] = f"{type(exc).__name__}: {str(exc)[:200]}"
            if isinstance(exc, ForgeError):
                worker.kill()  # the next job boots a fresh one
        finally:
            pool.put(worker)
        row["seconds"] = round(time.monotonic() - started, 1)
        with lock:
            with journal.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            echo(f"[{next(count)}/{len(jobs)}] {row['result'][:300]} ({row['seconds']:.0f}s)")

    try:
        with ThreadPoolExecutor(workers) as threads:
            list(threads.map(one, jobs))
    finally:
        for start in starts:
            start.cancel()
        while not pool.empty():
            pool.get().close()
    if halted:
        echo(f"Stopped early: {halted[0]} The same command goes on from here.")


def read_journal(journal: Path) -> list[dict]:
    return [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()] if journal.exists() else []


def read_puzzle(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def check_puzzle(worker: ForgeWorker, puzzle: Mapping, *, max_runs: int = 4000, max_seconds: float = 600.0) -> tuple[bool, str, int]:
    """Whether a puzzle's own way to win still does, what was found, and in how many games: a change to Forge or to the
    bridge may have broken it."""
    solver = puzzle["position"]["names"].index(puzzle["to_move"])
    return check_book(worker, _board(puzzle["position"]), solver, puzzle["proof"]["book"], most=max_runs, max_seconds=max_seconds)


def render_library(puzzles: list[dict]) -> str:
    """The library as a table, the shortest lines first."""
    rows = [("puzzle", "foes", "plays", "extra turns", "won by", "library", "attacking wins", "random wins")]
    for p in sorted(puzzles, key=lambda p: (p["kind"]["plays"], p["kind"]["opponents"], p["id"])):
        k = p["kind"]
        rows.append((p["id"], str(k["opponents"]), str(k["plays"]), str(k["extra_turns"]), ", ".join(k["won_by"]),
                     "shown" if p["shown"]["library"] else "any order", k["attack_wins"], k["random_wins_unopposed"]))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip() for row in rows)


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


def render_attempts(rows: list[dict], puzzles: list[dict]) -> str:
    """How a model did: solved of attempted, all told and by what kind of puzzle it was."""
    kinds = {p["id"]: p["kind"] | {"they_can_answer": p["proof"]["opponents_questions"] > 0} for p in puzzles}
    rows = [r for r in rows if "solved" in r and r["id"] in kinds]

    def share(some: list[dict]) -> str:
        settled = [r for r in some if r["solved"] is not None]
        solved = sum(bool(r["solved"]) for r in settled)
        return f"{solved}/{len(settled)}" + (f" ({100 * solved / len(settled):.0f}%)" if settled else "")

    def by(name: str, of: Callable[[dict], str]) -> list[str]:
        groups: dict[str, list[dict]] = {}
        for r in rows:
            groups.setdefault(of(kinds[r["id"]]), []).append(r)
        return [f"  {name} {g}: {share(some)}" for g, some in sorted(groups.items())]

    lines = [f"Solved {share(rows)}; {sum(r['moves'] for r in rows)} moves asked, ${sum(r['cost_usd'] for r in rows):.2f}"]
    if unsettled := [r["id"] for r in rows if r["solved"] is None]:
        lines.append(f"Not settled, and not counted: {', '.join(unsettled)}")
    lines += by("opponents", lambda k: str(k["opponents"]))
    lines += by("plays", lambda k: "0-1" if k["plays"] < 2 else "2-3" if k["plays"] < 4 else "4-6" if k["plays"] < 7 else "7 or more")
    lines += by("extra turns", lambda k: "none" if not k["extra_turns"] else "some")
    lines += by("opponents' answers", lambda k: "matter" if k["they_can_answer"] else "none")
    return "\n".join(lines)


def render_book(book: list[dict]) -> list[str]:
    """A strategy to be read: what the solver does, and under each answer the opponents have, what it does then. A place come
    to twice is written out once."""
    lines: list[str] = []
    numbered: dict[int, int] = {}

    def walk(at: int, depth: int) -> None:
        pad = "  " * depth
        while at >= 0:
            if at in numbered:
                lines.append(f"{pad}and on as from ({numbered[at]})")
                return
            page = book[at]
            decision, source, _, phase = page["ask"]
            if "say" in page:
                passes = decision == "choose_action" and page["say"].startswith("Pass")
                if page["of"] > 1 and not passes:
                    numbered[at] = len(numbered) + 1
                    lines.append(f"{pad}({numbered[at]}) {phase.lower().replace('_', ' ')}: " + (f"{source}: " if source and decision != "choose_action" else "") + page["say"])
                at = page["then"]
                continue
            after: dict[int, list[str]] = {}
            for word, then in page["if"].items():
                after.setdefault(then, []).append(word)
            if len(after) == 1:
                at = next(iter(after))
                continue
            for then, words in sorted(after.items(), key=lambda x: x[1][0].startswith("Pass")):
                lines.append(f"{pad}they: {' | '.join(words[:3])}" + (f" and {len(words) - 3} more" if len(words) > 3 else ""))
                walk(then, depth + 1)
            return
        lines.append(f"{pad}won")

    walk(0, 0)
    return lines


def render_puzzle(puzzle: Mapping, *, solution: bool = False) -> str:
    """A puzzle as its player is shown it, and with `solution` the plays that win and how they were proved."""
    lines = [format_state(puzzle["view"], card_texts(puzzle["view"]))]
    if solution:
        proof = puzzle["proof"]
        how = f"Checked in {proof['runs']} games: " + ("every defence loses." if proof["whole"] else "as many defences, drawn at random, lose.")
        lines += ["", f"{puzzle['id']}, {puzzle['scored']}. A WAY TO WIN:", *render_book(proof["book"]), how]
    return "\n".join(lines)
