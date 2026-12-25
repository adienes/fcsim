"""Endgame puzzles from recorded games: a board, one player to move, and a win to find before an opponent's next turn.

A position comes from the end of a game the pilots played: the start of the winner's last stretch of turns with no
opponent's turn between them. The game's own win proves nothing (an opponent may have blocked badly, or held a counterspell
and not cast it), so a position is kept only with a line that wins in it whatever the opponents do: `prove` plays the line
against every block and every play they have, and with other shuffles.
"""

from __future__ import annotations

import gzip
import hashlib
import itertools
import json
import math
import random
import re
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from queue import Queue
from typing import TypeVar

from fcsim.cards import CardDatabase
from fcsim.agents import Halt, Runner
from fcsim.forge.agent import (
    RandomPilot,
    SeatAgent,
    _option_keys,
    build_system_prompt,
    card_texts,
    check_answer,
    format_state,
    recorded_answers,
)
from fcsim.forge.pod import _load_seat_specs
from fcsim.forge.runtime import ForgeError, ForgeWorker
from fcsim.forge.solve import as_done


T = TypeVar("T")

BOARD = ("names", "round", "board", "copies", "commander_damage", "commander_casts", "turns", "goal", "opening")  # what the bridge deals a position from


def _board(position: Mapping) -> dict:
    """What the bridge deals; a board saved before it said its round has it in its views."""
    return {"round": (position.get("views") or [{"round": 0}])[0]["round"]} | {k: position[k] for k in BOARD if k in position}


class ReplayDiverged(RuntimeError):
    """The recorded game does not play out again as it did: the bridge, Forge or a list has changed since."""


# --- The recorded game, up to its winning turns -------------------------------------------------


@dataclass
class Ending:
    """Where a recorded game's last stretch begins: the winner's turns after the last turn of anyone else."""

    batch: Path
    number: int
    winner: str
    turn: int
    answers: list[dict] = field(repr=False)  # every seat's, in order
    result: dict = field(repr=False)


def endings(batch: Path) -> list[Ending]:
    """The games of a batch that were won on the winner's own turn."""
    found = []
    results = [json.loads(line) for part in sorted(batch.glob("results-*.jsonl")) for line in part.read_text().splitlines()]
    for result in results:
        number = int(re.search(r"(\d+)$", str(result.get("game_id", "0")))[1])
        log, decisions = batch / f"logs/game-{number:03d}.txt", batch / f"decisions/game-{number:03d}.jsonl"
        if not result.get("winner") or result.get("is_draw") or not log.exists() or not decisions.exists():
            continue
        turns = [(int(m[1]), m[2]) for m in re.finditer(r"^Turn (\d+) \((.*)\)$", log.read_text(), re.M)]
        first = len(turns)
        while first and turns[first - 1][1] == result["winner"]:
            first -= 1
        if first == len(turns):
            continue  # won in someone else's turn
        answers = [json.loads(line) for line in decisions.read_text().splitlines()]
        found.append(Ending(batch, number, result["winner"], turns[first][0], answers, result))
    return found


def same_answer(frame: Mapping, past: Mapping) -> dict | None:
    """A recorded answer to this question, its options found by what they say, or None if it is another question."""
    if frame.get("decision") != past["decision"]:
        return None
    if "fallback" in past:
        return {"fallback_ai": True}
    if "number" in past:
        return {"number": past["number"], "why": "recorded"}
    now, then = _option_keys(frame), _option_keys(past)
    if any(then[i] not in now for i in past["choices"]):
        return None
    return {"choices": [now.index(then[i]) for i in past["choices"]], **({"name": past["name"]} if past.get("name") else {}), "why": "recorded"}


def save_positions(worker: ForgeWorker, ending: Ending, seats: list[dict]) -> list[tuple[dict, list[dict]]]:
    """Plays the recorded game again and saves the board at the start of each of the winner's last turns, before the first
    thing they did in it with nothing on the stack: with each board, their recorded answers from there to the end."""
    queues = recorded_answers(ending.batch / f"decisions/game-{ending.number:03d}.jsonl")
    found: list[tuple[dict, list[dict]]] = []
    turns: set[int] = set()
    failed: list[str] = []

    def answer(frame: dict) -> dict:
        state, name = frame["state"], frame["seat_name"]
        if name == ending.winner and state["turn"] >= ending.turn and state["turn"] not in turns and not state["stack"]:
            begins = state["phase"] == "MAIN1" or frame["decision"] == "declare_attackers"  # no play before the attack
            if begins and frame["decision"] in ("choose_action", "declare_attackers"):
                if "saved" not in frame:
                    return {"save": True}
                turns.add(state["turn"])
                saved = frame["saved"]
                saved["board"] = ["activephase=MAIN1" if l.startswith("activephase=") else l for l in saved["board"]]
                saved["turn"] = state["turn"]
                found.append((saved, list(queues[name])))
        if not queues.get(name):
            failed.append(f"{name} has no answer left")
            return {"end_game": True}
        reply = same_answer(frame, queues[name].popleft())
        if reply is None:
            failed.append(f"{name} was asked something else in turn {state['turn']}")
            return {"end_game": True}
        return reply

    worker.run_game(game_id="replay", seed=ending.result["seed"], seats=seats, max_rounds=99, include_log=False, on_decision=answer)
    if not found:
        raise ReplayDiverged(failed[0] if failed else "the winning turn never came")
    return found


# --- Playing a position ---------------------------------------------------------------------------


def _said(label: str) -> str:
    """An option's label without what the game may have changed in it: life, sizes, counts."""
    return re.sub(r"\d+", "#", label)


def _is_pass(option: Mapping) -> bool:
    return str(option.get("action", "")).startswith("pass")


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
    return {"choices": picked[:lo], "why": "default"}


@dataclass
class Line:
    """Follows a recorded line where it can: each answer is the recorded one to the same question, wherever it comes. A play
    whose moment has not come is waited for, and one that can no longer be made is left out. So the line goes on after an
    opponent does what they did not do in the game, without a new idea in it: what it wins, it wins as it stands.

    It passes one step at a time, and so has more moments to act than the game's pilot, who may have passed a whole stack at
    once; where that upsets the line, `to_the_letter` follows the record exactly until something else is asked."""

    answers: list[dict]
    dropped: frozenset[int] = frozenset()  # plays left out, by their place among the line's plays
    to_the_letter: bool = False  # answer as recorded, passes and all, while it is asked what was asked in the game
    used: set[int] = field(default_factory=set)
    unscripted: int = 0

    def __post_init__(self) -> None:
        turns = sorted({a["turn"] for a in self.answers})
        self.when = [(turns.index(a["turn"]), self._PHASES.index(a["phase"]) if a["phase"] in self._PHASES else 0) for a in self.answers]
        self.first_turn: int | None = None
        plays = [i for i, a in enumerate(self.answers) if self._is_play(a)]
        self.used |= {i for n, i in enumerate(plays) if n in self.dropped}
        self.in_step = self.to_the_letter

    _PHASES = ("UNTAP", "UPKEEP", "DRAW", "MAIN1", "COMBAT_BEGIN", "COMBAT_DECLARE_ATTACKERS", "COMBAT_DECLARE_BLOCKERS",
               "COMBAT_FIRST_STRIKE_DAMAGE", "COMBAT_DAMAGE", "COMBAT_END", "MAIN2", "END_OF_TURN", "CLEANUP")

    @staticmethod
    def _is_play(answer: Mapping) -> bool:
        return (answer["decision"] == "choose_action" and "fallback" not in answer
                and not _is_pass(answer["options"][answer["choices"][0]]))

    def __call__(self, frame: dict) -> dict:
        state = frame["state"]
        if self.first_turn is None:
            self.first_turn = state["turn"]
        self.turns_seen = getattr(self, "turns_seen", [])
        if state["turn"] not in self.turns_seen:
            self.turns_seen.append(state["turn"])
        if self.in_step:
            n = len(self.used)
            past = self.answers[n] if n < len(self.answers) else None
            if past and past.get("title") == frame.get("title", "") and past.get("source") == frame.get("source", ""):
                reply = same_answer(frame, past)
                if reply:
                    self.used.add(n)
                    return reply
            self.in_step = False
        now = (len(self.turns_seen) - 1, self._PHASES.index(state["phase"]) if state["phase"] in self._PHASES else 0)
        found = self._play(frame, now) if frame["decision"] == "choose_action" else self._choice(frame)
        if found is None:
            self.unscripted += 1
            return self._attack(frame) if frame["decision"] == "declare_attackers" else first_answer(frame)
        return found

    def _play(self, frame: dict, now: tuple[int, int]) -> dict | None:
        labels = [_said(o["label"]) for o in frame["options"]]
        waiting = bool(frame["state"]["stack"])
        for i, a in enumerate(self.answers):
            if i in self.used or not self._is_play(a):
                continue
            if self.when[i] > now:
                break
            wanted = _said(a["labels"][0])
            if waiting and a["title"].startswith("Your main phase"):
                break  # it was made with nothing on the stack: let the stack resolve first
            if wanted in labels:
                self.used.add(i)
                return {"choices": [labels.index(wanted)], "why": "line"}
            if waiting:
                break
        return first_answer(frame)

    def _choice(self, frame: dict) -> dict | None:
        for exact in (True, False):
            for i, a in enumerate(self.answers):
                if i in self.used or a["decision"] != frame["decision"] or "fallback" in a:
                    continue
                if a.get("source", "") != frame.get("source", "") or _said(a["title"]) != _said(frame.get("title", "")):
                    continue
                data = self._same(frame, a, exact)
                if data is not None:
                    self.used.add(i)
                    return data
        return None

    @staticmethod
    def _same(frame: dict, past: dict, exact: bool) -> dict | None:
        if "number" in past:
            if "number_min" not in frame:
                return None
            number = min(max(past["number"], frame["number_min"]), frame["number_max"])
            return {"number": number, "why": "line"} if number == past["number"] or not exact else None
        if "number_min" in frame:
            return None
        if frame.get("groups"):
            return Line._groups(frame, past, exact)
        same = (lambda s: s) if exact else _said
        now = [same(o["label"]) for o in frame["options"]]
        taken: Counter[int] = Counter()
        picked = []
        for i in past["choices"]:
            label = same(past["options"][i]["label"])
            spots = [k for k, l in enumerate(now) if l == label and taken[k] < (frame["options"][k].get("copies", 1) if frame.get("repeats") else 1)]
            if not spots:
                if exact:
                    return None
                continue
            taken[spots[0]] += 1
            picked.append(spots[0])
        lo, hi = int(frame.get("min", 1)), int(frame.get("max", 1))
        if frame.get("ordered") and lo == hi:  # the order of what is there now: the recorded order first, then the rest
            rest = [k for k, o in enumerate(frame["options"]) for _ in range((o.get("copies", 1) if frame.get("repeats") else 1) - taken[k])]
            picked += rest
        return {"choices": picked[:hi], "why": "line"} if lo <= len(picked[:hi]) and (picked or lo == 0) else None

    @staticmethod
    def _groups(frame: dict, past: dict, exact: bool) -> dict | None:
        """Combat: each creature does what one like it did in the line; one the line did not have follows the others."""
        same = (lambda s: s) if exact else _said
        did: dict[str, deque[str]] = {}
        names = {g["group"]: same(g["label"]) for g in past["groups"]}
        for i in past["choices"]:
            option = past["options"][i]
            did.setdefault(names[option["group"]], deque()).append(_said(option["label"]))
        if exact and sorted(names.values()) != sorted(same(g["label"]) for g in frame["groups"]):
            return None
        common = Counter(l for q in did.values() for l in q if l.startswith("Attack")).most_common(1)
        picked = []
        for g in frame["groups"]:
            mine = [(k, _said(o["label"])) for k, o in enumerate(frame["options"]) if o["group"] == g["group"]]
            q = did.get(same(g["label"]))
            want = q.popleft() if q else common[0][0] if common else None
            hit = [k for k, l in mine if l == want] or [k for k, l in mine if want and l.split(",")[0] == want.split(",")[0]]
            picked.append(hit[0] if hit else mine[0][0])
        return {"choices": picked, "why": "line"}

    @staticmethod
    def _attack(frame: dict) -> dict:
        """A combat the line did not have: everything attacks the first player it can."""
        picked = []
        for g in frame["groups"]:
            mine = [(k, o["label"]) for k, o in enumerate(frame["options"]) if o["group"] == g["group"]]
            picked.append(next((k for k, l in mine if l.startswith("Attack")), mine[0][0]))
        return {"choices": picked, "why": "default"}


@dataclass
class Defence:
    """The opponents: the answers given to it, in order, then what lets the solver be. Keeps every question it was asked."""

    plan: list[dict] = field(default_factory=list)
    asked: list[dict] = field(default_factory=list)

    def __call__(self, frame: dict) -> dict:
        n = len(self.asked)
        reply = self.plan[n] if n < len(self.plan) else first_answer(frame)
        self.asked.append({"seat": frame["seat_name"], "decision": frame["decision"], "source": frame.get("source", ""),
                           "title": frame.get("title", ""), "phase": frame["state"]["phase"], "stack": frame["state"]["stack"],
                           "frame": {k: v for k, v in frame.items() if k != "state"}, "reply": reply})
        return reply


def play(worker: ForgeWorker, position: Mapping, solver: int, line: Callable[[dict], dict], defence: Callable[[dict], dict],
         **options: object) -> dict:
    """One attempt at a position: the solver's seat is asked of `line`, every other of `defence`."""

    def answer(frame: dict) -> dict:
        return (line if frame["seat"] == solver else defence)(frame)

    return worker.run_puzzle({"state": _board(position), "solver": solver, "timeout_seconds": 20, **options}, answer)


# --- Proving a line ------------------------------------------------------------------------------

SHUFFLES = 8  # orders of the libraries a line must win with, unopposed
SEARCHES = 3  # orders of the libraries it must win with against every defence
REPLIES = 40  # the most answers tried to one question; more, and the position is not proved


def board_key(state: Mapping, *more: object) -> str:
    """A board as a player sees it, without what differs between two ways to the same one: ids, the log, the order in play."""
    def bare(value: object) -> object:
        if isinstance(value, dict):
            return {k: bare(v) for k, v in value.items() if k not in ("id", "attached_to_id", "attacker_id")}
        return [bare(v) for v in value] if isinstance(value, list) else value

    shown = bare({k: v for k, v in state.items() if k not in ("recent_log", "log_size", "round", "turn", "viewer")})
    for player in shown["players"]:
        player["battlefield"].sort(key=lambda c: json.dumps(c, sort_keys=True))
        player.pop("mana_sources", None)
    return json.dumps([shown, *more], sort_keys=True, default=str)


def replies(frame: Mapping) -> list[dict] | None:
    """Every answer to an opponent's question that is another play, block or choice; None if they are too many to try."""
    if "number_min" in frame:
        span = range(frame["number_min"], frame["number_max"] + 1)
        return [{"number": n} for n in span] if len(span) <= REPLIES else None
    options = frame["options"]
    if frame.get("groups"):
        ways: list[list[int]] = [[]]
        for g in frame["groups"]:
            seen: dict[str, int] = {}
            for i, o in enumerate(options):
                if o["group"] == g["group"]:
                    seen.setdefault(o["label"], i)
            ways = [w + [i] for w in ways for i in seen.values()]
            if len(ways) > REPLIES * 8:
                return None
        done = {as_done([(g["label"], options[i]["label"]) for g, i in zip(frame["groups"], w)]): w for w in reversed(ways)}
        return [{"choices": w} for w in sorted(done.values())]
    if frame["decision"] == "choose_action":
        plays = [i for i, o in enumerate(options) if "action" not in o]
        return [{"choices": [i]} for i in (*plays, next(i for i, o in enumerate(options) if o.get("action") == "pass"))]
    lo, hi = int(frame.get("min", 1)), int(frame.get("max", 1))
    if frame.get("ordered") and lo == hi == len(options):
        orders = list(itertools.islice(itertools.permutations(range(len(options))), 7))
        return [{"choices": list(o)} for o in orders] if len(orders) <= 6 else [first_answer(frame)]  # the order of many triggers
    distinct: dict[tuple[str, ...], list[int]] = {}
    for n in range(lo, min(hi, len(options)) + 1):
        if math.comb(len(options), n) > 5000:
            return None
        for pick in itertools.combinations(range(len(options)), n):
            distinct.setdefault(tuple(sorted(options[i]["label"] for i in pick)), list(pick))
    return [{"choices": pick} for pick in distinct.values()] if len(distinct) <= REPLIES else None


def needs_of_luck(attempt: Callable[..., dict]) -> tuple[str, str]:
    """What a line needs of the libraries, unopposed: "any" order, or the one the solver is "shown" (whatever the order of the
    opponents', and however a library shuffled on the way comes out); or "" and why it is not sure."""
    first = attempt(seed=1)
    if first.get("error") or not first["won"]:
        return "", f"the line does not win here: {first.get('error') or first['ended']}"
    for library, shuffled in (("any", "all"), ("shown", "others")):
        if all(attempt(seed=n, shuffle=shuffled)["won"] for n in range(1, SHUFFLES + 1)):
            return library, ""
    return "", "the line needs luck"


@dataclass
class Proof:
    """Whether a line wins whatever the opponents do, and how that was checked."""

    won: bool
    why: str
    library: str = ""  # "any": it wins whatever the order of the libraries; "shown": it needs the order the solver is shown
    runs: int = 0
    questions: int = 0  # the different questions the opponents were asked, each tried with every answer
    replies: list[str] = field(default_factory=list)  # what the opponents did in the runs, by kind
    unheard: int = 0  # runs in which Forge's AI answered for an opponent, whose own answer it could not carry out
    refutation: list[str] = field(default_factory=list)
    plan: list[dict] | None = None  # the opponents' answers that refute it


def _told(asked: Mapping) -> str:
    frame, reply = asked["frame"], asked["reply"]
    said = str(reply["number"]) if "number" in reply else "; ".join(frame["options"][i]["label"] for i in reply["choices"])
    return f"{asked['seat']} in {asked['phase']}: {frame.get('source') or frame['decision']}: {said}"


def prove(worker: ForgeWorker, position: Mapping, solver: int, make_line: Callable[[], Callable[[dict], dict]], *,
          max_runs: int = 600, max_seconds: float = 240.0, luck: bool = True) -> Proof:
    """Plays the line against every answer the opponents could give, with their real cards and mana.

    First without opposition, with other shuffles: a line that needs a lucky draw is out. Then a search over the opponents'
    answers, as the libraries lie and again with other shuffles: each run is a game from the start in which they answer by a plan; at every question a run comes to that no run
    has met on this board, each other answer makes a new plan. When no plan is left, every defence has been played, except
    for how Forge taps the opponents' mana, the order of four or more simultaneous triggers of theirs, and a play held back
    through several identical triggers. The line itself never learns: it may be that the solver could still win by another
    way where this says it does not. Without `luck` the libraries are taken as they lie."""
    proof = Proof(False, "")
    started = time.monotonic()

    def run(plan: list[dict], **options: object) -> tuple[dict, Defence]:
        proof.runs += 1
        defence = Defence(plan)
        line = make_line()

        def answer(frame: dict) -> dict:
            defence.line_used = frozenset(getattr(line, "used", ()))  # what is left of the line is part of the situation
            return line(frame)

        defence.keys = []

        def defend(frame: dict) -> dict:
            used = getattr(defence, "line_used", frozenset())
            defence.keys.append(hash(board_key(frame["state"], frame["seat"], frame["decision"], frame.get("source"), frame.get("title"),
                                               [o["label"] for o in frame.get("options") or []], sorted(used))))
            return defence(frame)

        return play(worker, position, solver, answer, defend, **options), defence

    if luck:
        proof.library, proof.why = needs_of_luck(lambda **options: run([], **options)[0])
        if not proof.library:
            return proof

    kinds: Counter[str] = Counter()
    for seed in range(1, (SEARCHES if luck else 1) + 1):  # the first as the libraries lie, the others with a shuffle the line may meet
        order = {} if seed == 1 else {"shuffle": "all" if proof.library == "any" else "others"}
        met: set[int] = set()
        plans: list[list[dict]] = [[]]
        while plans:
            if proof.runs >= max_runs:
                proof.why = f"more than {max_runs} runs"
                return proof
            if time.monotonic() - started > max_seconds:
                proof.why = f"more than {max_seconds:.0f} seconds"
                return proof
            plan = plans.pop()
            result, defence = run(plan, seed=seed, **order)
            proof.unheard += any(why.startswith(f"{a['seat']}: bridge") for why in result["fallback_reasons"] for a in defence.asked)
            if not result["won"]:
                proof.why = "refuted" if not result.get("error") else f"error: {result['error']}"
                proof.plan = plan
                proof.refutation = [_told(a) for a in defence.asked[: len(plan)] if a["reply"] != first_answer(a["frame"])]
                return proof
            for n in range(len(plan), len(defence.asked)):
                if defence.keys[n] in met:
                    break  # another run came here: what follows has been tried from there
                met.add(defence.keys[n])
                frame = defence.asked[n]["frame"]
                ways = replies(frame)
                if ways is None:
                    proof.why = f"too many answers to try: {frame['decision']} ({len(frame.get('groups') or frame.get('options') or [])})"
                    return proof
                given = [a["reply"] for a in defence.asked[:n]]
                now = defence.asked[n]["reply"].get("choices", defence.asked[n]["reply"].get("number"))
                others = [w for w in ways if w.get("choices", w.get("number")) != now]
                if seed == 1:
                    kinds[frame["decision"]] += len(others)
                plans += [[*given, {**w, "why": "tried"}] for w in others]
        proof.questions = max(proof.questions, len(met))
    proof.won, proof.why = True, "every defence loses"
    proof.replies = [f"{k}: {n}" for k, n in kinds.most_common()]
    return proof


# --- What kind of puzzle it is --------------------------------------------------------------------

RANDOM_TRIES = 20


def needed_plays(worker: ForgeWorker, position: Mapping, solver: int, line: list[dict], **options: object) -> tuple[frozenset[int], list[str]]:
    """The plays of a line it wins without, and the labels of those it needs (against opponents who do nothing)."""
    plays = [a for a in line if Line._is_play(a)]
    dropped: set[int] = set()
    for n in reversed(range(len(plays))):
        if play(worker, position, solver, Line(line, frozenset(dropped | {n})), Defence(), seed=1, **options)["won"]:
            dropped.add(n)
    return frozenset(dropped), [a["labels"][0] for n, a in enumerate(plays) if n not in dropped]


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

    def tried(line: Callable[[dict], dict]) -> bool:
        return bool(play(worker, position, solver, line, Defence(), seed=1, **options)["won"])

    return {"attack_with_everything": tried(Line([])), "forge_ai": tried(lambda _: {"fallback_ai": True}),
            "random": f"{sum(tried(drawn(n)) for n in range(RANDOM_TRIES))}/{RANDOM_TRIES}"}


# --- The library ----------------------------------------------------------------------------------


def seats_of(ending: Ending, database: CardDatabase, root: Path) -> list[dict]:
    """The decks of a recorded game in its seating order, from the lists its batch names (paths from the checkout `root`)."""
    meta = json.loads((ending.batch / "batch.json").read_text())
    paths = [root / s["path"] for s in meta["seats"]]
    specs = _load_seat_specs([p.parent if (p.parent / "deck.toml").exists() else p for p in paths], database, allow_illegal=True)
    by_name = {s["name"]: s for s in specs}
    seats = [{"name": s["name"], "mode": "llm", "commanders": by_name[s["name"]]["commanders"], "main": by_name[s["name"]]["main"]}
             for s in ending.result["stats"]["seats"]]
    design = next((d for d in (p / "design.json" for p in ending.batch.parents) if d.exists()), None)
    slots = json.loads(design.read_text()).get("slots") if design else None
    if slots:  # a screen's game: a card swapped in took the place in the library of the one it replaced
        takes = {new: old for olds, news in slots for old, new in zip(olds, news)}
        own = next(s for s in seats if s["name"] == meta["seats"][0]["name"])
        own["main_keys"] = [{**card, "name": takes.get(card["name"], card["name"])} for card in own["main"]]
    return seats


def make_puzzle(worker: ForgeWorker, record: Mapping, start: int, *, to_the_letter: bool, max_runs: int, max_seconds: float) -> tuple[dict | None, Proof]:
    """A puzzle of a surveyed position whose line is proved, with what kind it is; or None and why not."""
    position, line, winner = record["starts"][start]["position"], record["starts"][start]["line"], record["winner"]
    solver = position["names"].index(winner)
    limits = {"max_runs": max_runs, "max_seconds": max_seconds}
    proof = prove(worker, position, solver, lambda: Line(line, to_the_letter=to_the_letter), **limits)
    if not proof.won:
        return None, proof
    dropped, needed = (frozenset(), []) if to_the_letter else needed_plays(worker, position, solver, line)
    if dropped:  # the same win with nothing in it that it does without, if that holds against every defence too
        short = prove(worker, position, solver, lambda: Line(line, dropped), **limits)
        if short.won and (short.library == proof.library or short.library == "any"):
            proof = short
        else:
            dropped = frozenset()
    if not dropped:
        needed = [a["labels"][0] for a in line if Line._is_play(a)]
    shown = {"hands": True, "library": proof.library == "shown"}
    result = play(worker, position, solver, Line(line, dropped, to_the_letter), Defence(), seed=1,
                  show_hands=shown["hands"], show_library=shown["library"])
    moves: list[int] = []

    def counted(frame: dict) -> dict:
        reply = follow(frame)
        moves.append(len(frame.get("options") or []))
        return reply

    follow = Line(line, dropped, to_the_letter)
    play(worker, position, solver, counted, Defence(), seed=1)
    attack = prove(worker, position, solver, lambda: Line([]), max_runs=max_runs, max_seconds=max_seconds / 4)
    naive = naive_wins(worker, position, solver)
    view = next(v for v in position["views"] if v["viewer"] == winner)
    players = {p["name"]: p for p in view["players"]}
    opponents = [n for n in position["names"] if n != winner]
    return {
        "id": f"{record['name']}-t{position['turn']}",
        "scored": "won if the game is won before an opponent takes a turn",  # for the referee: the player is told nothing of it
        "to_move": winner,
        "commander": record["commander"],
        "shown": shown,
        "view": result["views"][solver],
        "kind": {
            "opponents": len(opponents),
            "their_life": {n: players[n]["life"] for n in opponents},
            "won_by": how_won(result, winner),
            "plays": len(needed),
            "questions": len(moves),
            "widest_choice": max(moves, default=0),
            "extra_turns": result["extra_turns"],
            "shuffles": result["shuffles"],
            "attack_wins": "always" if attack.won else "unopposed" if naive["attack_with_everything"] else "no",
            "forge_ai_wins_unopposed": naive["forge_ai"],
            "random_wins_unopposed": naive["random"],
        },
        "proof": {"plays": needed, "library": proof.library, "runs": proof.runs, "opponents_questions": proof.questions,
                  "opponents_answers": proof.replies, "unheard": proof.unheard, "dropped": sorted(dropped), "to_the_letter": to_the_letter,
                  "line": [{k: v for k, v in a.items() if k not in ("why", "plan", "seconds", "cost_usd")} for a in line]},
        "source": {"batch": record["batch"], "game": record["game"], "seed": record["seed"], "turn": position["turn"]},
        "position": _board(position),
    }, proof


_PERMANENT = ("name", "types", "text", "tapped", "sick", "power", "toughness", "counters", "attached_to", "chosen_type", "chosen_color",
              "class_level", "named_cards", "imprinted")
_PLAYER = ("life", "hand_count", "library_count", "counters", "graveyard", "lands_played_this_turn", "mana_pool")
_LOST = "lost: "  # what no card in play shows: an effect that lasted, a face-down card its player could look at


def differences(was: list[dict], dealt: list[dict]) -> list[str]:
    """What a dealt position has otherwise than the game it was saved in, by what each seat was shown: every permanent, hand and
    zone. What does not touch the cards in play is left out: who goaded a creature, commander damage by a player who is out."""
    found = []
    for before, after in zip(was, dealt):
        mine = before["viewer"]
        now = {p["name"]: p for p in after["players"]}
        old = next(p for p in before["players"] if p["name"] == mine)
        new = now[mine]
        found += [f"{mine}: {k}: {old.get(k)} -> {new.get(k)}" for k in _PLAYER if old.get(k) != new.get(k)]
        found += [f"{_LOST}{mine}: {e}" for e in (Counter(old.get("effects") or []) - Counter(new.get("effects") or [])).elements()]
        if old.get("exile") != new.get("exile"):
            hidden = [[re.sub(r".* \(face down\)", "a face-down card", c) for c in p.get("exile") or []] for p in (old, new)]
            found.append(f"{_LOST if hidden[0] == hidden[1] else ''}{mine}: exile: {old.get('exile')} -> {new.get('exile')}")
        for zone, a, b in (("hand", before["hand"], after["hand"]), ("command zone", old["command_zone"], new["command_zone"])):
            names = [Counter((c["name"], c.get("times_cast")) for c in cards) for cards in (a, b)]
            if names[0] != names[1]:
                found.append(f"{mine}: {zone}: {sorted(names[0] - names[1])} -> {sorted(names[1] - names[0])}")
        facts = [Counter(json.dumps([*(c.get(k) for k in _PERMANENT), sorted(c.get("keywords") or [])]) for c in p["battlefield"]) for p in (old, new)]
        gone, come = [[json.loads(x) for x in d.elements()] for d in (facts[0] - facts[1], facts[1] - facts[0])]
        for g in gone:
            c = next((c for c in come if c[0] == g[0]), None)
            if c is None:
                found.append(f"{mine}: {g[0]} is not in play")
                continue
            come.remove(c)
            found += [f"{mine}: {g[0]}: {k}: {str(x)[:80]} -> {str(y)[:80]}" for k, x, y in zip((*_PERMANENT, "keywords"), g, c) if x != y]
        found += [f"{mine}: {c[0]} is in play" for c in come]
    return found


def look(worker: ForgeWorker, position: dict, line: list[dict], winner: str) -> dict:
    """What a position is, before anything is proved: whether it comes back as it was, whether its line wins unopposed
    without luck (`to_the_letter` or not), and what it takes."""
    solver = position["names"].index(winner)
    row: dict = {"turn": position["turn"], "opponents": len(position["names"]) - 1, "library": "", "why": ""}
    dealt = worker.run_puzzle({"state": _board(position), "solver": solver, "seed": 1}, lambda _: {"end_game": True})
    row["differs"] = differences(position["views"], dealt.get("views") or [])
    wrong = [d for d in row["differs"] if not d.startswith(_LOST)]
    if "views" not in dealt or wrong:
        row["why"] = "the board does not come back as it was: " + (wrong or [str(dealt.get("error"))])[0]
        return row
    for to_the_letter in (False, True):
        def attempt(**options: object) -> dict:
            return play(worker, position, solver, Line(line, to_the_letter=to_the_letter), Defence(), **options)

        row["library"], row["why"] = needs_of_luck(attempt)
        if row["library"]:
            result = attempt(seed=1)
            naive = play(worker, position, solver, Line([]), Defence(), seed=1)
            row |= {"to_the_letter": to_the_letter, "won_by": how_won(result, winner), "extra_turns": result["extra_turns"],
                    "plays": sum(map(Line._is_play, line)), "attack_wins_unopposed": naive["won"]}
            row["needs"] = needed_plays(worker, position, solver, line)[1] if not to_the_letter else None
            return row
    return row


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


def survey(roots: list[Path], out: Path, *, limit: int | None = None, seed: int = 1, workers: int = 4, bridge: Path | None = None,
           echo: Callable[[str], None] = print) -> None:
    """Saves every position the recorded games end with to `out`, and says what each is (`look`), proving nothing yet.

    A game plays out again only on the bridge it was played on: `bridge` is the compiled classes of that version, with
    `BridgePuzzle` in it to save the board. The positions are dealt and played by the present one."""
    database = CardDatabase()
    replayers: dict[int, ForgeWorker] = {}

    def work(worker: ForgeWorker, game: tuple[Path, int]) -> dict:
        ending = next((e for e in endings(game[0]) if e.number == game[1]), None)
        if ending is None:
            return {"result": "not won on the winner's own turn"}
        starts = []
        replayer = worker if bridge is None else replayers.setdefault(id(worker), ForgeWorker(one_core=True, bridge=bridge))
        try:
            found = save_positions(replayer, ending, seats_of(ending, database, _checkout(ending.batch)))
        except ForgeError:
            replayer.kill()
            raise
        name = f"{re.sub(r'[^a-z0-9]+', '-', ending.winner.lower()).strip('-')}-{hashlib.sha1(f'{_where(ending.batch)}/{ending.number}'.encode()).hexdigest()[:8]}"
        for position, line in found:
            starts.append(look(worker, position, line, ending.winner))
        commanders = {s["name"]: s.get("commanders") for s in json.loads((ending.batch / "batch.json").read_text())["seats"]}
        with gzip.open(out / f"{name}.json.gz", "wt", encoding="utf-8") as fh:
            json.dump({"name": name, "winner": ending.winner, "commander": commanders.get(ending.winner), "seed": ending.result["seed"],
                       "batch": _where(ending.batch), "game": ending.number,
                       "starts": [{"position": p, "line": l} for p, l in found]}, fh, ensure_ascii=False)
        sure = [s for s in starts if s["library"]]
        return {"name": name, "winner": ending.winner, "starts": starts,
                "result": f"{name}: {len(sure)} of {len(starts)} starts sure" + (
                    f"; from turn {sure[0]['turn']}: {sure[0]['opponents']} opponents, {len(sure[0]['needs'] or []) or sure[0]['plays']} plays, {', '.join(sure[0]['won_by'])}" if sure else f"; {starts[0]['why']}")}

    batches = sorted({p.parent for root in roots for p in root.glob("**/batch.json")})
    games = [(b, int(m[1])) for b in batches for d in sorted(b.glob("decisions/game-*.jsonl")) if (m := re.search(r"(\d+)$", d.stem))]
    random.Random(seed).shuffle(games)
    try:
        _in_parallel([(f"{_where(b)}/{n}", (b, n)) for b, n in games[:limit]], out / "survey.jsonl", work, workers=workers, echo=echo)
    finally:
        for replayer in replayers.values():
            replayer.close()


def worth_proving(surveyed: list[dict]) -> list[dict]:
    """The surveyed games with a win that needs no luck, those that look hardest first: more opponents to beat, then more plays
    the line needs, and last the wins that attacking with everything finds."""
    def first(row: Mapping) -> dict:
        return next(s for s in row["starts"] if s["library"])

    def weight(row: Mapping) -> tuple:
        s = first(row)
        return s["attack_wins_unopposed"], -s["opponents"], -(len(s["needs"]) if s["needs"] is not None else s["plays"]), row["name"]

    return sorted((r for r in surveyed if any(s["library"] for s in r.get("starts", []))), key=weight)


def build(surveyed: Path, out: Path, rows: list[dict], *, workers: int = 4, max_runs: int = 4000, max_seconds: float = 600.0,
          echo: Callable[[str], None] = print) -> None:
    """Proves the surveyed games in `rows`, in their order, and writes each puzzle to `out`: a game gives one at most, from the
    earliest of its winner's last turns that is proved."""
    out.mkdir(parents=True, exist_ok=True)

    def work(worker: ForgeWorker, row: dict) -> dict:
        with gzip.open(surveyed / f"{row['name']}.json.gz", "rt", encoding="utf-8") as fh:
            record = json.load(fh)
        said = []
        for start, looked in enumerate(row["starts"]):
            if not looked["library"]:
                continue
            puzzle, proof = make_puzzle(worker, record, start, to_the_letter=looked["to_the_letter"], max_runs=max_runs, max_seconds=max_seconds)
            said.append(f"turn {looked['turn']}: {proof.why} ({proof.runs} runs)" + (f": {'; '.join(proof.refutation)[:300]}" if proof.refutation else ""))
            if puzzle:
                puzzle["source"]["lost"] = [d.removeprefix(_LOST) for d in looked["differs"]]
                (out / f"{puzzle['id']}.json").write_text(json.dumps(puzzle, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
                kind = puzzle["kind"]
                return {"puzzle": puzzle["id"], "said": said, "result": f"PUZZLE {puzzle['id']}: {kind['opponents']} opponents, {kind['plays']} plays, "
                        f"{', '.join(kind['won_by'])}, attack wins: {kind['attack_wins']}, random {kind['random_wins_unopposed']}, {proof.runs} runs"}
        return {"said": said, "result": f"{row['name']}: " + " | ".join(said)}

    _in_parallel([(row["name"], row) for row in rows], surveyed / "proofs.jsonl", work, workers=workers, echo=echo)


def _checkout(batch: Path) -> Path:
    """The checkout a batch was played from: what holds its `games` directory."""
    parts = batch.resolve().parts
    return Path(*parts[: parts.index("games")])


def _where(batch: Path) -> str:
    """A batch by its checkout's name and its path in it, for a source that means the same on another machine."""
    root = _checkout(batch)
    return str(Path(root.name) / batch.resolve().relative_to(root))


def read_puzzle(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def check_puzzle(worker: ForgeWorker, puzzle: Mapping, *, max_runs: int = 4000, max_seconds: float = 600.0) -> Proof:
    """Proves a puzzle's own line again: a change to Forge or to the bridge may have broken it."""
    how = puzzle["proof"]
    return prove(worker, puzzle["position"], puzzle["position"]["names"].index(puzzle["to_move"]),
                 lambda: Line(how["line"], frozenset(how["dropped"]), how["to_the_letter"]), max_runs=max_runs, max_seconds=max_seconds)


HARD = 30  # the measure from which a puzzle belongs in the suite, see `compose.score_of`
TIERS = {"warm-up": 6, "easy": 12, "medium": 18, "hard": 24}  # how many of each the benchmark set takes


def tier(puzzle: Mapping) -> str:
    """How hard a puzzle looks before any model has tried it: by how often random play finds the win with no one resisting, and
    by how many plays its line needs. How often models solve it says more, once some have."""
    kind = puzzle["kind"]
    if "measure" in puzzle:  # composed: solved outright, so it says itself how much of what one can do loses
        return "hard" if puzzle["measure"]["score"] >= HARD else "medium"
    by_chance = int(kind["random_wins_unopposed"].split("/")[0]) / RANDOM_TRIES
    if kind["attack_wins"] == "always" or by_chance >= 0.5:
        return "warm-up"
    if by_chance > 0.1:
        return "easy"
    return "hard" if kind["plays"] >= 3 else "medium"


def choose_set(puzzles: list[dict], sizes: Mapping[str, int] = TIERS) -> list[dict]:
    """A benchmark set as varied as the library allows: tier by tier, always the puzzle least like those chosen already, in
    its winner's deck first, then in how it is won, how many opponents there are, and whether they can answer."""
    chosen: list[dict] = []
    seen: Counter[tuple[str, object]] = Counter()

    def traits(p: Mapping) -> list[tuple[str, object, float]]:
        k = p["kind"]
        return [("deck", p["to_move"], 4.0), ("won", tuple(k["won_by"]), 1.0), ("opponents", k["opponents"], 0.5), ("plays", k["plays"], 0.5),
                ("answers", p["proof"]["opponents_questions"] > 0, 0.25), ("extra turns", k["extra_turns"] > 0, 0.25)]

    for name in ("hard", "medium", "easy", "warm-up"):
        left = sorted((p for p in puzzles if tier(p) == name), key=lambda p: p["id"])
        for _ in range(min(sizes.get(name, 0), len(left))):
            best = min(left, key=lambda p: sum(weight * seen[what, value] for what, value, weight in traits(p)))
            left.remove(best)
            chosen.append(best)
            seen.update((what, value) for what, value, _ in traits(best))
    return chosen


def render_library(puzzles: list[dict]) -> str:
    """The library as a table, the shortest lines first."""
    rows = [("puzzle", "tier", "foes", "plays", "extra turns", "won by", "library", "attacking wins", "random wins")]
    for p in sorted(puzzles, key=lambda p: (p["kind"]["plays"], p["kind"]["opponents"], p["id"])):
        k = p["kind"]
        rows.append((p["id"], tier(p), str(k["opponents"]), str(k["plays"]), str(k["extra_turns"]), ", ".join(k["won_by"]),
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


BRANCHES = 8  # defences a model answers in one attempt; one that beats them all and still has a hole is not settled


class Moves:
    """The answers a model has given in a puzzle, each to the board it saw. Asked the same again it says the same, so the
    game can be gone through again up to where an opponent does something else."""

    def __init__(self) -> None:
        self.given: dict[tuple[str, int], dict] = {}

    def played(self, fresh: Callable[[dict], tuple[dict, dict | None]], heard: Callable[[dict], None]) -> Callable[[dict], dict]:
        """One game's answers: what was said to this question before, or else what `fresh` says, with its record if it is to
        be kept. `heard` is told of each kept answer as it is given, again or for the first time."""
        asked: Counter[str] = Counter()

        def answer(frame: dict) -> dict:
            question = board_key(frame["state"], frame["decision"], frame.get("source"), frame.get("title"), [o["label"] for o in frame.get("options") or []])
            asked[question] += 1  # two like triggers ask the same twice, and may be answered differently
            key = question, asked[question]
            record = self.given.get(key)
            reply = same_answer(frame, record) if record else None
            if reply is None:
                reply, record = fresh(frame)
                if record is None:
                    return reply
                self.given[key] = record
            heard(record)
            return reply

        return answer


def attempt(worker: ForgeWorker, puzzle: Mapping, new_runner: Callable[[], Runner], *, max_runs: int = 5000, max_seconds: float = 900.0) -> dict:
    """One attempt by a model, a move at a time and none taken back, until it has won or an opponent's turn begins.

    First the opponents do nothing. A win is then tried against every defence with the moves the model made; where one
    breaks it, the model plays on from there, by itself and without a memory of the game in which they did nothing (a new
    conversation: only its plan goes with it, as in any game). It has solved the puzzle when no defence is left."""
    seat, position = puzzle["position"]["names"].index(puzzle["to_move"]), puzzle["position"]
    moves = Moves()
    plan: list[dict] = []
    row: dict = {"id": puzzle["id"], "solved": None, "why": "", "won_unopposed": False, "branches": 0, "moves": 0, "fallbacks": 0,
                 "cost_usd": 0.0, "games": []}
    while True:
        pilot = pilot_of(puzzle, new_runner())
        told: list[dict] = []

        def fresh(frame: dict, pilot: SeatAgent = pilot) -> tuple[dict, dict]:
            reply = pilot.decide(frame)
            return reply, {"decision": frame["decision"], "fallback": reply["reason"]} if "fallback_ai" in reply else pilot.history[-1]

        def heard(record: dict, pilot: SeatAgent = pilot, told: list[dict] = told) -> None:
            pilot._keep_plan(record.get("plan"), record.get("round", 0))
            told.append(record)

        try:
            result = play(worker, position, seat, moves.played(fresh, heard), Defence(plan), seed=1, timeout_seconds=600,
                          show_hands=puzzle["shown"]["hands"], show_library=puzzle["shown"]["library"])
        finally:
            close = getattr(pilot.runner, "close", None)
            if callable(close):
                close()
        row["moves"] += pilot.calls
        row["fallbacks"] += pilot.fallbacks
        row["cost_usd"] = round(row["cost_usd"] + pilot.cost_usd, 6)
        row["games"].append({"won": result["won"], "ended": result["ended"], "answers": [{k: v for k, v in a.items() if k not in ("options", "groups")} for a in told]})
        if not result["won"]:
            row["solved"] = False
            row["why"] = row["why"] or f"no win: {result['ended']}"
            return row
        row["won_unopposed"] = True
        recorded = [a for a in told if "fallback" not in a]
        proof = prove(worker, position, seat, lambda recorded=recorded: _Replayed(moves, Line(recorded)), max_runs=max_runs, max_seconds=max_seconds, luck=False)
        if proof.won:
            return row | {"solved": True, "why": "beats every defence"}
        if proof.plan is None or row["branches"] == BRANCHES:
            return row | {"why": f"not settled: {proof.why}"}
        plan = proof.plan
        row["branches"] += 1
        row["why"] = "lost to: " + "; ".join(proof.refutation)[:400]


class _Replayed:
    """A model's own answers where it gave one to this very board, and its line, followed as far as it goes, where not."""

    def __init__(self, moves: Moves, line: Line) -> None:
        self.line = line
        self.used = line.used
        self._place = {id(a): i for i, a in enumerate(line.answers)}
        self._answer = moves.played(lambda frame: (line(frame), None), self._heard)

    def _heard(self, record: dict) -> None:
        if id(record) in self._place:
            self.used.add(self._place[id(record)])

    def __call__(self, frame: dict) -> dict:
        return self._answer(frame)


def play_library(puzzles: list[dict], out: Path, new_runner: Callable[[], Runner], *, repeat: int = 1, workers: int = 4,
                 echo: Callable[[str], None] = print) -> list[dict]:
    """A model's attempts at each puzzle, `repeat` times, written to `out`/attempts.jsonl as they end. The same call again
    goes on with those that are missing."""

    def work(worker: ForgeWorker, puzzle: dict) -> dict:
        row = attempt(worker, puzzle, new_runner)
        said = {True: "SOLVED", False: "missed", None: "unsettled"}[row["solved"]]
        return row | {"result": f"{puzzle['id']}: {said}, {row['why'][:160]} ({row['moves']} moves asked, ${row['cost_usd']:.2f})"}

    _in_parallel([(f"{p['id']}#{n}", p) for n in range(1, repeat + 1) for p in puzzles], out / "attempts.jsonl", work, workers=workers, echo=echo)
    return read_journal(out / "attempts.jsonl")


def render_attempts(rows: list[dict], puzzles: list[dict]) -> str:
    """How a model did: solved of attempted, all told and by what kind of puzzle it was."""
    kinds = {p["id"]: p["kind"] | {"tier": tier(p), "they_can_answer": p["proof"]["opponents_questions"] > 0} for p in puzzles}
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

    lines = [f"Solved {share(rows)}; won when nobody resisted: {sum(r.get('won_unopposed', r['solved']) for r in rows)}/{len(rows)}; "
             f"{sum(r['moves'] for r in rows)} moves asked, ${sum(r['cost_usd'] for r in rows):.2f}"]
    if unsettled := [r["id"] for r in rows if r["solved"] is None]:
        lines.append(f"Not settled, and not counted: {', '.join(unsettled)}")
    lines += by("tier", lambda k: k["tier"])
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
        if "book" in proof:
            how = f"Checked in {proof['runs']} games: " + ("every defence loses." if proof["whole"] else "as many defences, drawn at random, lose.")
            return "\n".join([*lines, "", f"{puzzle['id']}, {puzzle['scored']}. A WAY TO WIN:", *render_book(proof["book"]), how])
        lines += ["", f"{puzzle['id']}, {puzzle['scored']}. THE LINE:", *(f"{n}. {play}" for n, play in enumerate(proof["plays"], 1)),
                  f"Proved in {proof['runs']} games, against every answer to the {proof['opponents_questions']} questions the opponents are asked."]
    return "\n".join(lines)
