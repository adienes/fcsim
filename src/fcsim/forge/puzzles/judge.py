"""A model's attempt at a puzzle, against opponents who defend as well as can be found.

The opponents answer by search (`search`): from the position the model has brought about, the answer after which it can no
longer win, if there is one, and otherwise the one that leaves it the fewest ways to. A model that wins has then to win again
from the forks it passed, where the opponents could have answered another way: a win against one defence may be luck.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping

from ...agents import Runner
from ..engine.worker import ForgeWorker
from ..seat.pilots import SeatAgent
from .answers import Sorted, TooWide, said
from .play import pilot_of
from .position import board_of
from .runs import in_parallel, read_journal
from .search import Node, OutOfBudget, Search

FORKS = 4  # other defences a win is tried against, the hardest first


class Defender:
    """The opponents' answers, by a search that is told every answer as it is given: to the question in the search's own order
    (`Sorted`), not in the one it was asked in. Until 2026-12-24 it was told the latter, and searched another game."""

    def __init__(self, worker: ForgeWorker, puzzle: Mapping, *, games: int = 400, seconds: float = 60.0) -> None:
        self.search = Search(worker, board_of(puzzle["position"]), puzzle["position"]["names"].index(puzzle["to_move"]),
                             max_runs=10**9, max_seconds=10**9, tap_by_hand=True)
        self.search.by_hand = bool(puzzle["position"].get("tap_by_hand"))
        self.games, self.seconds = games, seconds

    def _key(self, way: tuple[dict, ...]) -> str | None:
        """The question these answers lead to, as the search knows it."""
        path = self.search._game(way)
        for k, _ in reversed(path[len(way):]):
            self.search._weigh(k)
        return path[len(way)][0] if len(path) > len(way) else self.search.stopped_at

    def ranked(self, way: tuple[dict, ...], frame: Mapping) -> list[tuple[str, bool | None]]:
        """What the opponent can answer to this question (sorted), the hardest to meet first, each with whether the model still
        wins after it. None when the search ran out of time."""
        self.search.deadline = time.monotonic() + self.seconds
        try:
            key = self._key(way)
            if key is None:
                return []
            node: Node = self.search.nodes[key]
            asked, found = ([f["decision"], [o["label"] for o in f.get("options") or []]] for f in (frame, node.frame))
            if asked != found:
                only = [[label for label in a[1] if label not in b[1]] for a, b in ((asked, found), (found, asked))]
                raise ValueError(f"the opponents' search is in another game: asked {asked[0]} with {only[0]} besides, it is at {found[0]} with {only[1]} besides; {len(way)} answers in"[:900])
            if self.search.settle(key, self.games) is False:
                values = [t if isinstance(t, bool) or t is None else self.search.nodes[t].value for t in node.then]
            else:
                values = self.search.settle_all(key, max(40, self.games // max(1, len(node.replies))))
        except (OutOfBudget, TooWide):
            return []
        finally:
            self.search.deadline = float("inf")

        def ease(i: int) -> tuple[int, float]:
            after = node.then[i]
            left = self.search.nodes[after].proof if isinstance(after, str) else 0.0
            return {False: 0, None: 1, True: 2}[values[i]], -left

        return [(node.word(i), values[i]) for i in sorted(range(len(values)), key=ease)]


def attempt(worker: ForgeWorker, helper: ForgeWorker, puzzle: Mapping, new_runner: Callable[[], Runner], *, forks: int = FORKS) -> dict:
    """One attempt: a move at a time, none taken back. `helper` is the JVM the opponents think in.

    The row says whether it was solved, and where not, the move after which the best defence wins and that defence."""
    seat = puzzle["position"]["names"].index(puzzle["to_move"])
    defender = Defender(helper, puzzle)
    given: dict[tuple[str, ...], dict] = {}  # the model's answers, by all that was said before
    row: dict = {"id": puzzle["id"], "solved": False, "why": "", "games": [], "moves": 0, "fallbacks": 0, "cost_usd": 0.0}
    todo: list[tuple[str, ...]] = [()]  # what the opponents are to say, as far as it is laid down
    tried: set[tuple[str, ...]] = set()
    while todo and len(row["games"]) <= forks:
        plan = todo.pop(0)
        if plan in tried:
            continue
        tried.add(plan)
        pilot: SeatAgent = pilot_of(puzzle, new_runner())
        way: list[dict] = []
        words: list[str] = []
        theirs: list[str] = []
        told: list[dict] = []
        turning: list[tuple[str, int]] = []  # the model's last play before a winning defence was there, and where that began
        last_play = [("", 0)]
        others: list[tuple[str, ...]] = []

        def answer(frame: dict) -> dict:
            asked = Sorted(frame)
            if frame["seat"] == seat:
                past = given.get(tuple(words))
                if past is None:
                    reply = pilot.decide(frame)
                    if "fallback_ai" in reply:
                        past = {"fallback": reply.get("reason", "")}
                    else:
                        past = {**pilot.history[-1], "reply": {k: reply[k] for k in ("choices", "number", "name") if k in reply}}
                    given[tuple(words)] = past
                else:
                    pilot._keep_plan(past.get("plan"), past.get("round", 0))
                told.append(past)
                if past.get("decision") in ("choose_action", "declare_attackers"):
                    last_play[0] = (" / ".join(past.get("labels", []))[:160], len(theirs))
                if "fallback" in past:
                    words.append("(Forge's AI)")
                    return {"fallback_ai": True}
                reply = past["reply"]
            else:
                ways = [asked.kept(w) for w in defender.search._ways(frame, False)]
                by_word = {said(asked.frame, w): w for w in ways}
                n = len(theirs)
                if n < len(plan):
                    word = plan[n]
                elif len(ways) == 1:
                    word = next(iter(by_word))
                else:
                    ranked = [r for r in defender.ranked(tuple(way), asked.frame) if r[0] in by_word]
                    word = ranked[0][0] if ranked else next(iter(by_word))
                    if ranked and ranked[0][1] is False and not turning:
                        turning.append(last_play[0])
                    others.extend((*theirs, w) for w, _ in ranked[1:])
                kept = by_word.get(word) or ways[-1]
                theirs.append(word)
                way.append(kept)
                words.append(said(asked.frame, kept))
                return asked.given(kept)
            way.append(asked.kept(reply))
            words.append(said(frame, reply))
            return reply

        try:
            result = worker.run_puzzle({"state": board_of(puzzle["position"]), "solver": seat, "seed": 1, "timeout_seconds": 900,
                                        "tap_by_hand": True, "show_hands": puzzle["shown"]["hands"], "show_library": puzzle["shown"]["library"]}, answer,
                                       watchdog_seconds=None)
        finally:
            close = getattr(pilot.runner, "close", None)
            if callable(close):
                close()
        row["moves"] += pilot.calls
        row["fallbacks"] += pilot.fallbacks
        row["cost_usd"] = round(row["cost_usd"] + pilot.cost_usd, 6)
        row["games"].append({"won": result["won"], "ended": result["ended"], "opponents": theirs, "answers": [{k: v for k, v in a.items() if k not in ("options", "groups")} for a in told]})
        if result.get("error"):
            return row | {"solved": None, "why": f"broke off: {result['error']}"}
        if not result["won"]:
            if turning:
                play, since = turning[0]
                return row | {"why": f"after {play!r}: {' ; '.join(theirs[since:])[:200]}"}
            return row | {"why": f"no win: {result['ended']}"}
        todo += others
    return row | {"solved": True, "why": f"won against {len(row['games'])} defences"}


def play_set(puzzles: list[dict], out, new_runner: Callable[[], Runner], *, repeat: int = 1, workers: int = 4, echo: Callable[[str], None] = print) -> list[dict]:
    """A model's attempts at each puzzle, written to `out`/attempts.jsonl; the same call again goes on with those missing."""

    def work(worker: ForgeWorker, puzzle: dict) -> dict:
        with ForgeWorker(one_core=True) as helper:
            row = attempt(worker, helper, puzzle, new_runner)
        said = {True: "SOLVED", False: "missed", None: "not judged"}[row["solved"]]
        return row | {"result": f"{puzzle['id']}: {said}, {row['why'][:200]} ({row['moves']} moves, ${row['cost_usd']:.2f})"}

    in_parallel([(f"{p['id']}#{n}", p) for n in range(1, repeat + 1) for p in puzzles], out / "attempts.jsonl", work, workers=workers, echo=echo)
    return read_journal(out / "attempts.jsonl")
