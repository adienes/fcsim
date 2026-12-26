"""A model's attempt at a puzzle, against opponents who defend as well as can be found.

The opponents answer by search (`search`): from the position the model has brought about, the answer after which it can no
longer win, if there is one, and otherwise the one that leaves it the fewest ways to. A model that wins has then to win again
from the forks it passed, where the opponents could have answered another way: a win against one defence may be luck.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping

from ...agents import Runner
from ...files import read_lines
from ..engine.pool import WorkerPool
from ..engine.worker import ForgeWorker
from ..seat.pilots import BROKE_THE_RULES, SeatAgent
from .answers import Sorted, TooWide, said
from .play import pilot_of
from .position import board_of
from .runs import in_parallel
from .search import OutOfBudget, Search

FORKS = 4  # other defences a win is tried against, the hardest first


class Defender:
    """The opponents' answers, by a search that is told every answer as it is given: to the question in the search's own order
    (`Sorted`), not in the one it was asked in. Until 2026-12-24 it was told the latter, and searched another game."""

    def __init__(self, worker: ForgeWorker, puzzle: Mapping, *, games: int = 400, seconds: float = 60.0) -> None:
        self.search = Search(worker, board_of(puzzle["position"]), puzzle["position"]["names"].index(puzzle["to_move"]),
                             max_runs=10**9, max_seconds=math.inf, offer_mana=True)
        self.games, self.seconds = games, seconds

    def ranked(self, way: tuple[dict, ...], frame: Mapping) -> list[tuple[str, bool | None]]:
        """What the opponent can answer to this question (sorted), the hardest to meet first, each with whether the model still
        wins after it. None when the search ran out of time."""
        nodes = self.search.tree.nodes
        self.search.allow(self.seconds)
        try:
            key = self.search.follow(way)
            if not isinstance(key, str):
                return []
            node = nodes[key]
            asked, found = ([f["decision"], [o["label"] for o in f.get("options") or []]] for f in (frame, node.frame))
            if asked != found:
                only = [[label for label in a[1] if label not in b[1]] for a, b in ((asked, found), (found, asked))]
                raise ValueError(f"the opponents' search is in another game: asked {asked[0]} with {only[0]} besides, it is at {found[0]} with {only[1]} besides; {len(way)} answers in"[:900])
            if self.search.settle(key, self.games) is False:
                values = [t if isinstance(t, bool) or t is None else nodes[t].value for t in node.then]
            else:
                values = self.search.settle_all(key, max(40, self.games // max(1, len(node.replies))))
        except (OutOfBudget, TooWide):
            return []
        finally:
            self.search.allow(math.inf)

        def ease(i: int) -> tuple[int, float]:
            after = node.then[i]
            left = nodes[after].proof if isinstance(after, str) else 0.0
            return {False: 0, None: 1, True: 2}[values[i]], -left

        return [(node.word(i), values[i]) for i in sorted(range(len(values)), key=ease)]


class _Game:
    """One game of an attempt, called with each question: the model's are answered by its pilot, or, where the game has gone
    as one before it, as it answered then; the opponents say what is in `plan`, and from its end on the hardest there is."""

    def __init__(self, seat: int, pilot: SeatAgent, defender: Defender, plan: tuple[str, ...], given: dict[tuple[str, ...], dict]) -> None:
        self.seat, self.pilot, self.defender, self.plan, self.given = seat, pilot, defender, plan, given
        self.way: list[dict] = []  # every answer so far, as the search takes it
        self.words: list[str] = []  # and in words
        self.theirs: list[str] = []  # what the opponents said
        self.told: list[dict] = []  # what the model did, with its reasons
        self.others: list[tuple[str, ...]] = []  # what the opponents could have said instead, as plans
        self.last_play = ("", 0)  # the model's, and how much the opponents had said before it
        self.turned: tuple[str, int] | None = None  # its last play before a winning defence was there
        self.no_answer: str | None = None  # why the model gave none, which ends the game: nobody plays on for it

    def __call__(self, frame: dict) -> dict:
        return self._model(frame) if frame["seat"] == self.seat else self._opponent(frame)

    def _model(self, frame: dict) -> dict:
        before = tuple(self.words)
        if before not in self.given:
            reply = self.pilot.decide(frame)
            if "fallback_ai" in reply:
                self.no_answer = reply["reason"]
                return {"end_game": True}
            self.given[before] = {**self.pilot.history[-1], "reply": {k: reply[k] for k in ("choices", "number", "name") if k in reply}}
        else:
            self.pilot.keep_plan(self.given[before].get("plan"), self.given[before].get("round", 0))
        did = self.given[before]
        self.told.append(did)
        if did.get("decision") in ("choose_action", "declare_attackers"):
            self.last_play = (" / ".join(did.get("labels", []))[:160], len(self.theirs))
        self.way.append(Sorted(frame).kept(did["reply"]))
        self.words.append(said(frame, did["reply"]))
        return did["reply"]

    def _opponent(self, frame: dict) -> dict:
        asked = Sorted(frame)
        ways = [asked.kept(way) for way in self.defender.search.choices(frame, False)]
        by_word = {said(asked.frame, way): way for way in ways}
        if len(self.theirs) < len(self.plan):
            word = self.plan[len(self.theirs)]
        elif len(ways) == 1:
            word = next(iter(by_word))
        else:
            ranked = [r for r in self.defender.ranked(tuple(self.way), asked.frame) if r[0] in by_word]
            word = ranked[0][0] if ranked else next(iter(by_word))
            if ranked and ranked[0][1] is False and self.turned is None:
                self.turned = self.last_play
            self.others += [(*self.theirs, other) for other, _ in ranked[1:]]
        kept = by_word.get(word) or ways[-1]
        self.theirs.append(word)
        self.way.append(kept)
        self.words.append(said(asked.frame, kept))
        return asked.given(kept)

    def row(self, result: Mapping) -> dict:
        return {"won": result["won"], "ended": result["ended"], "opponents": self.theirs,
                "answers": [{k: v for k, v in did.items() if k not in ("options", "groups")} for did in self.told]}

    def lost(self, result: Mapping) -> str:
        """The play after which the best defence wins, and that defence."""
        if self.turned is None:
            return f"no win: {result['ended']}"
        play, since = self.turned
        return f"after {play!r}: {' ; '.join(self.theirs[since:])[:200]}"


def attempt(worker: ForgeWorker, helper: ForgeWorker, puzzle: Mapping, new_runner: Callable[[], Runner], *, forks: int = FORKS) -> dict:
    """One attempt: a move at a time, none taken back. `helper` is the JVM the opponents think in.

    The row says whether it was solved, and where not, the move after which the best defence wins and that defence. A model that
    twice gives an answer the question does not allow has missed; one that could not be asked is not judged."""
    seat = puzzle["position"]["names"].index(puzzle["to_move"])
    dealt = {"state": board_of(puzzle["position"]), "solver": seat, "seed": 1, "timeout_seconds": 900, "tap_by_hand": True,
             "show_hands": puzzle["shown"]["hands"], "show_library": puzzle["shown"]["library"]}
    defender = Defender(helper, puzzle)
    given: dict[tuple[str, ...], dict] = {}  # the model's answers, by all that was said before
    row: dict = {"id": puzzle["id"], "solved": False, "why": "", "games": [], "moves": 0, "cost_usd": 0.0}
    todo: list[tuple[str, ...]] = [()]
    tried: set[tuple[str, ...]] = set()
    while todo and len(row["games"]) <= forks:
        plan = todo.pop(0)
        if plan in tried:
            continue
        tried.add(plan)
        pilot: SeatAgent = pilot_of(puzzle, new_runner())
        game = _Game(seat, pilot, defender, plan, given)
        try:
            result = worker.run_puzzle(dealt, game, watchdog_seconds=None)
        finally:
            pilot.close()
        row["moves"] += pilot.calls
        row["cost_usd"] = round(row["cost_usd"] + pilot.cost_usd, 6)
        row["games"].append(game.row(result))
        if result.get("error"):
            return row | {"solved": None, "why": f"broke off: {result['error']}"}
        if game.no_answer:
            return row | {"solved": False if game.no_answer.startswith(BROKE_THE_RULES) else None, "why": game.no_answer}
        if not result["won"]:
            return row | {"why": game.lost(result)}
        todo += game.others
    return row | {"solved": True, "why": f"won against {len(row['games'])} defences"}


def play_set(puzzles: list[dict], out, new_runner: Callable[[], Runner], *, repeat: int = 1, workers: int = 4, echo: Callable[[str], None] = print) -> list[dict]:
    """A model's attempts at each puzzle, written to `out`/attempts.jsonl; the same call again goes on with those missing."""

    def work(worker: ForgeWorker, puzzle: dict) -> dict:
        with helpers.worker() as helper:
            row = attempt(worker, helper, puzzle, new_runner)
        said = {True: "SOLVED", False: "missed", None: "not judged"}[row["solved"]]
        return row | {"result": f"{puzzle['id']}: {said}, {row['why'][:200]} ({row['moves']} moves, ${row['cost_usd']:.2f})"}

    with WorkerPool(workers) as helpers:
        in_parallel([(f"{p['id']}#{n}", p) for n in range(1, repeat + 1) for p in puzzles], out / "attempts.jsonl", work, workers=workers, echo=echo)
    return read_lines(out / "attempts.jsonl")
