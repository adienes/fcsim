"""Proof by search: a position is won if some play wins against every answer the opponents have."""

from __future__ import annotations

import hashlib
import json
import math
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from ..engine.worker import ForgeWorker, in_order
from .answers import MOST_COMBATS, MOST_QUESTIONS, MOST_REPLIES, OUT_OF_THE_WAY, Sorted, TooWide, answers, doing, is_play, said

MOST_ANSWERED = 120  # of the opponents': more, and the position cannot be proved; five triggers go in so many orders


class OutOfBudget(RuntimeError):
    """The search was stopped before it was done."""


@dataclass
class Node:
    """A question in a position: whose it is, what can be said, where each answer leads, and how far it is from settled.

    `proof` and `disproof` are the numbers of proof-number search: the fewest positions still to be won, or lost, before this
    one is known to be. 0 and infinite are settled."""

    mine: bool
    frame: dict
    replies: list[dict]
    way: tuple[dict, ...]  # the answers that lead here from the start
    then: list[str | bool | None] = field(default_factory=list)  # the next question's key, or how the game ended
    proof: float = 1.0
    disproof: float = 1.0
    unsure: set[int] = field(default_factory=set)  # answers taken for lost without having been followed to the end
    doubt: bool = False  # lost, but only as far as such answers are
    shown: set[int] = field(default_factory=set)  # my answers in a game that is known to be won
    best: int = -1  # the answer first known to win: what it leads to was won before this was, so a strategy of these comes to an end

    def __post_init__(self) -> None:
        self.then = [None] * len(self.replies)
        # what each answer says, by its hash: as text, a thousand ways to block took a megabyte a position
        self.marks = [hash(said(self.frame, r)) for r in self.replies]

    def word(self, i: int) -> str:
        return said(self.frame, self.replies[i])

    @property
    def value(self) -> bool | None:
        """Whether the player to move wins from here, once that is known."""
        return True if self.proof == 0 else False if self.disproof == 0 else None


class Search:
    def __init__(self, worker: ForgeWorker, position: Mapping, solver: int, *, max_runs: int = 40_000,
                 max_seconds: float = 600.0, **options: object) -> None:
        self.by_hand = bool(position.get("tap_by_hand"))  # a position whose win needs mana that floats says so
        self.options = options | ({"tap_by_hand": True} if self.by_hand else {})  # of every game: `seed`, `tap_by_hand`
        self.worker, self.position, self.solver = worker, position, solver
        self.max_runs, self.deadline = max_runs, time.monotonic() + max_seconds
        self.nodes: dict[str, Node] = {}
        self.runs = 0
        self.strays: list[tuple[tuple[dict, ...], tuple[dict, ...]]] = []  # two ways to positions taken for one, after which the same answer led to two (`told_apart`)
        self.root: str | None = None
        self.steer = 2.0  # how much further off an answer counts that has seldom been on the winning side
        self.stopped_at: str | None = None  # the position the last game was broken off in, there being nothing new to learn
        self.luck: dict[tuple[bool, int], list[int]] = {}  # how often an answer, by what it says, was on the winning side

    combats = MOST_COMBATS
    replies = MOST_REPLIES
    hints: frozenset[str] = frozenset()  # cards said to be part of a win: what names one is tried first
    lines: list[Callable[[], object]] = []  # `workshop.Line`s, or `Along`s, that win: how to go on when the opponents interrupt one
    plays: int | None = None  # the most plays the player to move may make: spells, abilities and lands; attacks are free
    doings: int | None = None  # the most the opponents may do, each a play or a creature that blocks: what wins against one is not always won

    def _ways(self, frame: dict, mine: bool) -> list[dict]:
        ways = answers(frame, mine=mine, combats=self.combats, by_hand=self.by_hand and mine, most=self.replies if mine else max(self.replies, MOST_ANSWERED))
        if mine and self.plays is not None and frame.get("ordered") and frame.get("min") == len(frame["options"]):
            # the order of my own triggers seldom matters, and each doubled all that came after it: at first only what a line says
            ways = [w for i, w in enumerate(ways) if i == 0 or (True, hash(said(frame, w))) in self.luck]
        return ways

    # -- one game ----------------------------------------------------------------------------------

    def play(self, solver: Callable[[dict], dict], others: Callable[[dict], dict], *, lean: bool = True, **options: object) -> dict:
        self.runs += 1
        if self.runs > self.max_runs or time.monotonic() > self.deadline:
            raise OutOfBudget(f"{self.runs - 1} games")
        cmd = {"state": self.position, "solver": self.solver, "seed": 1, "timeout_seconds": 20, "show_hands": True, **self.options, **options}
        if lean:
            cmd["lean"] = True
        return self.worker.run_puzzle(cmd, lambda frame: (solver if frame["seat"] == self.solver else others)(frame), watchdog_seconds=30)

    def _game(self, forced: tuple[dict, ...], through: Sequence[str] = ()) -> list[tuple[str, int]]:
        """One game: the forced answers, then at each question the answer that has done best so far, to the end or to a
        position that is settled. Every new position on the way is added; returns the path. `through`: the positions that the
        last of the forced answers are for, as remembered. A game that comes to another one has nothing to do with the rest."""
        sure = len(forced) - len(through)
        path: list[tuple[str, int]] = []
        way: list[dict] = []
        met: set[str] = set()
        stop: list[object] = []
        self.stopped_at = None
        used = 0  # plays made by the player to move
        done = 0  # what the opponents did
        lines = [new() for new in self.lines]
        since: list[str] = []  # what was said since the last play: an X or a mode is not on the board until the spell is cast

        def give_up(why: str) -> None:  # no win is shown this way, and no loss
            before, i = path[-1]
            if self.nodes[before].then[i] is None:
                self.nodes[before].then[i] = False
                self.nodes[before].unsure.add(i)
            stop.append(why)

        def answer(frame: dict) -> dict:
            nonlocal used, done, forced
            if stop:
                return {"end_game": True}
            if len(way) >= MOST_QUESTIONS:  # a combo without an end: every position keeps the way to it, and gigabytes went on that
                give_up("too long")
                return {"end_game": True}
            mine = frame["seat"] == self.solver
            if frame["decision"] == "choose_action":
                since.clear()
            if frame.get("undone") and path and len(way) >= len(forced):  # what is forced was so in the game it is taken from
                # the last play was taken back (Fling, at the creature sacrificed to it): no one is better off for having tried,
                # and Forge does not forget it quite, so the game that follows is not the one it looks like
                before, i = path[-1]
                self.nodes[before].then[i] = not self.nodes[before].mine
                stop.append("undone")
                return {"end_game": True}
            as_asked, asked = frame, Sorted(frame)
            frame = asked.frame
            labels = [o["label"] for o in (*(frame.get("groups") or []), *(frame.get("options") or []))]
            whole = json.dumps([frame["key"], frame["seat"], frame["decision"], frame.get("source"), frame.get("title"), labels, since, *([used] if self.plays is not None else []), *([self.doings - done] if self.doings is not None else [])])
            key = hashlib.blake2b(whole.encode(), digest_size=12).hexdigest()  # there are thousands a second of these
            node = self.nodes.get(key)
            if node is None:
                try:
                    replies = [asked.kept(r) for r in self._ways(as_asked, mine)]
                    if not mine and self.doings is not None:
                        replies = [r for r in replies if done + doing(frame, said(frame, r)) <= self.doings] or replies[-1:]
                    if mine and frame["decision"] == "choose_action" and self.plays is not None and used >= self.plays:
                        replies = replies[-1:]  # to pass is the last of them
                except TooWide as exc:
                    if not path:
                        stop.append(exc)
                    else:
                        give_up("too wide")
                    return {"end_game": True}
                slim = {k: frame[k] for k in ("decision", "source", "title", "groups", "phase", "ordered", "number_min", "number_max") if k in frame}
                # the same few labels come back in every position: one copy of each is kept
                slim["options"] = [{k: sys.intern(o[k]) if isinstance(o[k], str) else o[k] for k in ("label", "group", "action") if k in o} for o in frame.get("options") or []]
                node = self.nodes[key] = Node(mine, slim, replies, tuple(way))
                if self.root is None:
                    self.root = key
                if mine and self.hints:
                    for i, mark in enumerate(node.marks):
                        if (True, mark) not in self.luck and any(h in node.word(i) for h in self.hints):
                            self.luck[True, mark] = [6, 6]
            if path:
                before, i = path[-1]
                if self.nodes[before].then[i] is None or self.nodes[before].value is None:  # what a settled position rests on stays
                    self.nodes[before].then[i] = key if key not in met else False  # round in a circle, nothing is won
            n = len(way)
            if sure <= n < len(forced) and key != through[n - sure]:
                self.strays.append((self.nodes[through[n - sure]].way, tuple(way)))
                forced = forced[:n]
            if n < len(forced):
                i = next((i for i, r in enumerate(node.replies) if r == forced[n]), None)
                if i is None:  # an answer this search would not try, on the way to where it begins
                    if any(c >= len(frame.get("options") or []) for c in forced[n].get("choices", ())):
                        raise ValueError(f"the game went another way than before: asked {frame['decision']} {frame.get('source', '')} {frame.get('title', '')} with "
                                         f"{len(labels)} options, not {forced[n]}, after {' > '.join(self.nodes[k].word(at) for k, at in path[-12:])}")
                    node.replies.append(forced[n])
                    node.marks.append(hash(said(node.frame, forced[n])))
                    node.then.append(None)
                    i = len(node.replies) - 1
            elif key in met or node.value is not None:
                stop.append(key)
                self.stopped_at = key
                return {"end_game": True}
            else:
                fresh = [i for i, t in enumerate(node.then) if t is None]
                if not fresh:
                    stop.append(key)
                    self.stopped_at = key
                    return {"end_game": True}
                i = max(fresh, key=lambda i: (self._hope(node, i), -i))
                if lines and mine and len(fresh) == len(node.then):
                    best = max(lines, key=lambda line: line.fit(frame))
                    told = best.says(frame, [node.word(i) for i in range(len(node.replies))])
                    if told is not None:
                        i = told
                        if getattr(best, "proved", False):  # whether or not this game gets to its end: it may come to a known position
                            node.shown.add(i)
            for line in lines:
                line.hears(frame, node.word(i), mine)
            met.add(key)
            path.append((key, i))
            way.append(node.replies[i])
            since.append(node.word(i))
            used += mine and is_play(node.frame, node.word(i))
            done += 0 if mine else doing(node.frame, node.word(i))
            return asked.given(node.replies[i])

        result = self.play(answer, answer)
        if stop and isinstance(stop[0], Exception):
            raise stop[0]
        if self.root is None and result.get("error"):
            raise ValueError(f"the position cannot be dealt: {result['error']}")
        if not stop and path:
            key, i = path[-1]
            self.nodes[key].then[i] = won = bool(result["won"]) and not result.get("error")
            if result.get("error"):
                self.nodes[key].unsure.add(i)
            if won and lines:  # the line went on to a win, so that is what to look into first here
                for k, j in path[len(forced):]:
                    if self.nodes[k].mine and not self.nodes[k].shown:
                        self.nodes[k].shown.add(j)
            for k, j in path:
                node = self.nodes[k]
                tally = self.luck.setdefault((node.mine, node.marks[j]), [0, 0])
                tally[0] += result["won"] == node.mine
                tally[1] += 1
        return path

    def steered(self, book: list[dict]) -> None:
        """Has the search try first what a strategy says."""
        for page in book:
            if "say" in page:
                self.luck[True, hash(in_order(page["say"]))] = [50, 50]

    def shown(self, way: tuple[dict, ...]) -> None:
        """Has the search begin with a game that is known to be won, and look for no other play in its positions until that one
        is refuted: with five things that might win as well it took a little of each (2026-12-24)."""
        for k, i in reversed(self._game(way)):
            if self.nodes[k].mine:
                self.nodes[k].shown.add(i)
            self._weigh(k)

    def _hope(self, node: Node, i: int) -> float:
        good, tried = self.luck.get((node.mine, node.marks[i]), (0, 0))
        return (good + 1) / (tried + 2)

    # -- the search --------------------------------------------------------------------------------

    def _numbers(self, node: Node, i: int, above: set[str]) -> tuple[float, float]:
        then, mine = node.then[i], node.mine
        if isinstance(then, bool):
            return (0.0, math.inf) if then else (math.inf, 0.0)
        if then is not None:
            if then in above:
                return math.inf, 0.0
            after = self.nodes[then]
            if after.value is not None:
                return after.proof, after.disproof
        if node.shown and i not in node.shown and any(self._open(node, j) for j in node.shown):
            return OUT_OF_THE_WAY, 1.0
        if then is not None:
            return after.proof, after.disproof
        hope = self._hope(node, i)
        # not looked at yet: the further from settled, the seldomer such an answer has been on the winning side
        far = 1.0 + self.steer * (1.0 - hope)
        return (far, 1.0) if mine else (1.0, far)

    def _open(self, node: Node, i: int) -> bool:
        """Whether this answer is not refuted yet."""
        then = node.then[i]
        return then is not False and not (isinstance(then, str) and self.nodes[then].value is False)

    def _weigh(self, key: str, above: set[str] = frozenset()) -> None:
        node = self.nodes[key]
        if node.value is not None:
            return
        pairs = [self._numbers(node, i, above) for i in range(len(node.then))]
        if node.mine:
            node.proof, node.disproof = min(p for p, _ in pairs), sum(d for _, d in pairs)
            if node.proof == 0:
                node.best = next(i for i, (p, _) in enumerate(pairs) if p == 0)
        else:
            node.proof, node.disproof = sum(p for p, _ in pairs), min(d for _, d in pairs)
        if node.disproof == 0:
            lost = [self._doubted(node, i) for i, (_, d) in enumerate(pairs) if d == 0]
            node.doubt = any(lost) if node.mine else all(lost)

    def _doubted(self, node: Node, i: int) -> bool:
        then = node.then[i]
        return self.nodes[then].doubt if isinstance(then, str) else i in node.unsure

    def known(self, node: Node, i: int) -> bool | None:
        """Whether this answer wins, where that has been shown."""
        then = node.then[i]
        value = self.nodes[then].value if isinstance(then, str) else then
        return None if value is False and self._doubted(node, i) else value

    def settle(self, start: str, games: int | None = None) -> bool | None:
        """Works on the position until it is known whether the player to move wins it, or `games` have been played."""
        top = self.nodes[start]
        begun = self.runs
        idle = 0  # turns of this loop since the last game: positions that lead back to each other can keep it going round
        while top.value is None and (games is None or self.runs - begun < games):
            idle += 1
            if idle > 100 or time.monotonic() > self.deadline:
                if games is None:
                    raise OutOfBudget("going round in circles" if idle > 100 else f"{self.runs} games")
                break
            walk: list[tuple[str, int]] = []
            above: set[str] = set()
            key = start
            while True:  # down to the position nearest to settling this one
                node = self.nodes[key]
                self._weigh(key, above)
                if node.value is not None:
                    break
                above.add(key)
                pairs = [self._numbers(node, i, above) for i in range(len(node.then))]
                which = 0 if node.mine else 1
                open_ = [i for i, pair in enumerate(pairs) if 0 < pair[which] < math.inf]
                if not open_:
                    break
                i = min(open_, key=lambda i: (pairs[i][which], -self._hope(node, i), i))
                walk.append((key, i))
                after = node.then[i]
                if not isinstance(after, str):
                    break
                key = after
            if walk and self.nodes[walk[-1][0]].then[walk[-1][1]] is None:
                idle = 0
                path = self._game((*top.way, *(self.nodes[k].replies[i] for k, i in walk)), [k for k, _ in walk])
                for k, _ in reversed(path[len(top.way):]):
                    self._weigh(k)
            for k, _ in reversed(walk):
                self._weigh(k)
            if not walk:
                break
        return top.value

    def solve(self) -> bool:
        """Whether the player to move can win whatever the opponents do."""
        if self.root is None:
            for k, _ in reversed(self._game(())):
                self._weigh(k)
        return bool(self.root and self.settle(self.root))

    def settle_all(self, key: str, games: int = 120) -> list[bool | None]:
        """What every answer in this position leads to; None where `games` did not show it."""
        node = self.nodes[key]
        for i, reply in enumerate(node.replies):
            if node.then[i] is None:
                for k, _ in reversed(self._game((*node.way, reply))[len(node.way):]):
                    self._weigh(k)
            after = node.then[i]
            if isinstance(after, str) and self.nodes[after].value is None:
                self.settle(after, games)
        return [self.known(node, i) for i in range(len(node.then))]

    def refuted(self, most: int = 12) -> list[str]:
        """How the opponents stop what seemed the likeliest way to win, where they can: what was said, passes left out."""
        words: list[str] = []
        key: object = self.root
        seen: set[str] = set()
        while isinstance(key, str) and key not in seen and len(words) < most:
            seen.add(key)
            node = self.nodes[key]
            tried = [i for i, t in enumerate(node.then) if t is not None and (node.mine or self._numbers(node, i, set())[1] == 0)]
            if not tried:
                break
            i = max(tried, key=lambda i: (self._hope(node, i), -i))
            if len(node.replies) > 1 and not node.word(i).startswith("Pass"):
                words.append(("" if node.mine else "THEY: ") + node.word(i)[:70])
            key = node.then[i]
        return words

    # -- what the solution is like -----------------------------------------------------------------

    def book(self) -> list[dict]:
        """The winning strategy: a list of positions, the first the start. In one of the solver's, "say" is what wins and
        "then" the place in the list of what follows; in an opponent's, "if" gives that for each of their answers. -1 is won."""
        places: dict[str, int] = {}
        pages: list[dict] = []

        def page(key: str | bool | None) -> int:
            if key is True:
                return -1
            if not isinstance(key, str):
                raise ValueError("the strategy has a hole")
            if key in places:
                return places[key]
            places[key] = here = len(pages)
            node = self.nodes[key]
            entry: dict = {"ask": [node.frame["decision"], node.frame.get("source", ""), node.frame.get("title", ""), node.frame.get("phase", "")]}
            pages.append(entry)
            if node.mine:
                i = node.best
                entry |= {"say": node.word(i), "of": len(node.replies)}
                entry["then"] = page(node.then[i])
            else:
                entry["if"] = {node.word(i): page(node.then[i]) for i in range(len(node.replies))}
            return here

        page(self.root)
        self.places = places
        return pages

    def pages(self) -> list[str]:
        """The keys of the positions the winning strategy can come to."""
        order: list[str] = []
        todo: list[str | bool | None] = [self.root]
        seen: set[str] = set()
        while todo:
            key = todo.pop()
            if not isinstance(key, str) or key in seen:
                continue
            seen.add(key)
            order.append(key)
            node = self.nodes[key]
            todo += [node.then[node.best]] if node.mine else node.then
        return order


def fewest_plays(worker: ForgeWorker, position: Mapping, solver: int, *, up_to: int = 8, max_seconds: float = 60.0,
                 combats: int = MOST_COMBATS) -> tuple[int, Search | None]:
    """The fewest plays the player to move needs to win against the best defence, and the search that won with them. Where time
    runs out first, the number no win is as short as, and None.

    The first win a search comes to may be a long way round: a puzzle whose strategy made eleven plays was won with one, the
    opponent being at 1 life (2026-12-23)."""
    end = time.monotonic() + max_seconds
    for n in range(up_to + 1):
        search = Search(worker, position, solver, max_seconds=max(0.0, end - time.monotonic()))
        search.plays, search.combats = n, combats
        try:
            if search.solve():
                return n, search
        except (OutOfBudget, TooWide):
            return n, None
    return up_to + 1, None


class Unopposed(Search):
    """The same search with opponents who only ever pass, do not block, and take the last thing they may."""

    def _ways(self, frame: dict, mine: bool) -> list[dict]:
        if mine:
            return super()._ways(frame, mine)
        if frame.get("groups"):  # the first thing each creature may do is to stay out of it
            first: dict[int, int] = {}
            for i, o in enumerate(frame["options"]):
                first.setdefault(o["group"], i)
            return [{"choices": [first[g["group"]] for g in frame["groups"]]}]
        return answers(frame, mine=True)[-1:]

    def wins_after(self, way: tuple[dict, ...], games: int) -> bool:
        """Whether the player to move wins once these answers have been given, found in at most `games`."""
        path = self._game(way)
        for k, _ in reversed(path[len(way):]):
            self._weigh(k)
        if len(path) <= len(way):
            last = self.nodes[path[-1][0]].then[path[-1][1]] if path else False
            return last is True
        return bool(self.settle(path[len(way)][0], games))
