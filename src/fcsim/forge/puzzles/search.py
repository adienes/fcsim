"""Proof by search: a position is won if some play wins against every answer the opponents have."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Protocol

from ..engine.worker import ForgeWorker, in_order
from .answers import MOST_COMBATS, MOST_QUESTIONS, MOST_REPLIES, Sorted, TooWide, answers, doing, is_play, said
from .tree import Node, Tree, kept

MOST_ANSWERED = 120  # of the opponents': more, and the position cannot be proved; five triggers go in so many orders
END = {"end_game": True}


class OutOfBudget(RuntimeError):
    """The search was stopped before it was done."""


class Guide(Protocol):
    """A way to win that is known, for one game: `script.Line` as someone wrote it down, `book.Along` as a strategy found before."""

    proved: bool  # what it says next is taken to be right until it is refuted

    def hears(self, frame: Mapping, word: str, mine: bool) -> None: ...
    def says(self, frame: Mapping, words: list[str]) -> int | None: ...
    def fit(self, frame: Mapping) -> tuple[int, bool]: ...


class Search:
    """Plays games of a position on Forge until it is known whether the player to move wins it.

    `combats` and `replies`: the most ways to fight and to answer that are tried. `plays`: the most the player to move may make,
    spells, abilities and lands; attacks are free. `doings`: the most the opponents may do, each a play or a creature that blocks;
    what wins against one is not always won. `hints`: cards said to be part of a win, what names one being tried first. `lines`:
    ways to win, how to go on when the opponents interrupt one. A position whose win needs mana that floats says so itself;
    `offer_mana` has Forge offer it whether or not the search would use it. Without `proof` it looks for a good defence, and of
    more answers than can be tried it tries some."""

    def __init__(self, worker: ForgeWorker, position: Mapping, solver: int, *, max_runs: int = 40_000, max_seconds: float = 600.0,
                 seed: int = 1, offer_mana: bool = False, combats: int = MOST_COMBATS, replies: int = MOST_REPLIES, plays: int | None = None,
                 doings: int | None = None, hints: frozenset[str] = frozenset(), lines: Sequence[Callable[[], Guide]] = (),
                 proof: bool = True) -> None:
        self.worker, self.position, self.solver, self.seed = worker, position, solver, seed
        self.by_hand = bool(position.get("tap_by_hand"))
        self.offer_mana = offer_mana or self.by_hand
        self.combats, self.replies, self.plays, self.doings, self.hints, self.lines = combats, replies, plays, doings, hints, lines
        self.proof = proof
        self.max_runs, self.runs = max_runs, 0
        self.tree = Tree()
        self.strays: list[tuple[tuple[dict, ...], tuple[dict, ...]]] = []  # two ways to positions taken for one, after which the same answer led to two (`told_apart`)
        self.allow(max_seconds)

    def allow(self, seconds: float) -> None:
        """Gives the search this long from now."""
        self.deadline = time.monotonic() + seconds

    def left(self) -> float:
        """The seconds it may still take."""
        return self.deadline - time.monotonic()

    def choices(self, frame: dict, mine: bool) -> list[dict]:
        """The answers to a question that are tried."""
        ways = answers(frame, mine=mine, combats=self.combats, by_hand=self.by_hand and mine, most=self.replies if mine else max(self.replies, MOST_ANSWERED),
                       proof=self.proof)
        if mine and self.plays is not None and frame.get("ordered") and frame.get("min") == len(frame["options"]):
            # the order of my own triggers seldom matters, and each doubled all that came after it: at first only what a line says
            ways = [w for i, w in enumerate(ways) if i == 0 or (True, hash(said(frame, w))) in self.tree.luck]
        return ways

    def play(self, solver: Callable[[dict], dict], others: Callable[[dict], dict], **options: object) -> dict:
        """One game on Forge, each question answered by one of these."""
        self.runs += 1
        if self.runs > self.max_runs or time.monotonic() > self.deadline:
            raise OutOfBudget(f"{self.runs - 1} games")
        cmd = {"state": self.position, "solver": self.solver, "seed": self.seed, "timeout_seconds": 20, "show_hands": True, "lean": True,
               **({"tap_by_hand": True} if self.offer_mana else {}), **options}
        return self.worker.run_puzzle(cmd, lambda frame: (solver if frame["seat"] == self.solver else others)(frame), watchdog_seconds=30)

    def try_first(self, words: Iterable[str]) -> None:
        """Has the search try first what these answers say."""
        self.tree.favour(map(in_order, words), 50)

    def follow(self, way: tuple[dict, ...]) -> str | bool | None:
        """Plays these answers and on from there; the key of the question that they lead to, or how the game ended."""
        game = _Game(self, way)
        self.tree.weigh_back(game.path[len(way):])
        if len(game.path) > len(way):
            return game.path[len(way)][0]
        return game.settled or (self.tree.nodes[game.path[-1][0]].then[game.path[-1][1]] if game.path else None)

    def shown(self, way: tuple[dict, ...]) -> None:
        """Has the search begin with a game that is known to be won, and look for no other play in its positions until that one
        is refuted: with five things that might win as well it took a little of each (2026-12-24)."""
        path = _Game(self, way).path
        for k, i in path:
            if self.tree.nodes[k].mine:
                self.tree.nodes[k].shown.add(i)
        self.tree.weigh_back(path)

    def solve(self) -> bool:
        """Whether the player to move can win whatever the opponents do."""
        if self.tree.root is None:
            self.follow(())
        return bool(self.tree.root and self.settle(self.tree.root))

    def settle(self, start: str, games: int | None = None) -> bool | None:
        """Works on the position until it is known whether the player to move wins it, or `games` have been played."""
        nodes, top = self.tree.nodes, self.tree.nodes[start]
        begun = self.runs
        while top.value is None and (games is None or self.runs - begun < games):
            if time.monotonic() > self.deadline:
                if games is None:
                    raise OutOfBudget(f"{self.runs} games")
                break
            walk = self.tree.nearest(start)
            if not walk:
                break
            last, i = walk[-1]
            if nodes[last].then[i] is None:
                game = _Game(self, (*top.way, *(nodes[k].replies[i] for k, i in walk)), [k for k, _ in walk])
                self.tree.weigh_back(game.path[len(top.way):])
            self.tree.weigh_back(walk)
        return top.value

    def settle_all(self, key: str, games: int = 120) -> list[bool | None]:
        """What every answer in this position leads to; None where `games` did not show it."""
        node = self.tree.nodes[key]
        for i, reply in enumerate(node.replies):
            if node.then[i] is None:
                self.follow((*node.way, reply))
                self.tree.weigh(key)
            after = node.then[i]
            if isinstance(after, str) and self.tree.nodes[after].value is None:
                self.settle(after, games)
        return [self.tree.known(node, i) for i in range(len(node.then))]

    def book(self) -> list[dict]:
        """The winning strategy (`Tree.strategy`)."""
        return self.tree.strategy()[0]


class _Game:
    """One game of a search: the forced answers, then at each question the answer that has done best so far, to the end or to a
    position that is settled. Every new position on the way goes into the tree; `path` is the way it took there. `through`: the
    positions that the last of the forced answers are for, as remembered. A game that comes to another one has nothing to do with
    the rest."""

    def __init__(self, search: Search, forced: tuple[dict, ...], through: Sequence[str] = ()) -> None:
        self.search, self.tree, self.forced, self.through = search, search.tree, forced, through
        self.path: list[tuple[str, int]] = []
        self.settled: str | None = None  # the position it was broken off in, there being nothing new to learn
        self.lines = [new() for new in search.lines]
        self._way: list[dict] = []
        self._met: set[str] = set()
        self._broken: Exception | bool = False
        self._used = 0  # plays made by the player to move
        self._done = 0  # what the opponents did
        self._since: list[str] = []  # what was said since the last play: an X or a mode is not on the board until the spell is cast
        self._ends(search.play(self._answer, self._answer))

    def _ends(self, result: dict) -> None:
        if isinstance(self._broken, Exception):
            raise self._broken
        error = result.get("error")
        if self.tree.root is None and error:
            raise ValueError(f"the position cannot be dealt: {error}")
        if self._broken or not self.path:
            return
        key, i = self.path[-1]
        self.tree.nodes[key].then[i] = won = bool(result["won"]) and not error
        if error:
            self.tree.nodes[key].unsure.add(i)
        if won and self.lines:  # the line went on to a win, so that is what to look into first here
            for k, j in self.path[len(self.forced):]:
                if self.tree.nodes[k].mine and not self.tree.nodes[k].shown:
                    self.tree.nodes[k].shown.add(j)
        self.tree.learn(self.path, result["won"])

    def _stop(self, settled: str | None = None) -> dict:
        self._broken, self.settled = self._broken or True, settled
        return END

    def _give_up(self) -> dict:
        """No win is shown this way, and no loss."""
        key, i = self.path[-1]
        node = self.tree.nodes[key]
        if node.then[i] is None:
            node.then[i] = False
            node.unsure.add(i)
        return self._stop()

    def _answer(self, frame: dict) -> dict:
        if self._broken:
            return END
        n = len(self._way)
        if n >= MOST_QUESTIONS:  # a combo without an end: every position keeps the way to it, and gigabytes went on that
            return self._give_up()
        if frame["decision"] == "choose_action":
            self._since.clear()
        if frame.get("undone") and self.path and n >= len(self.forced):  # what is forced was so in the game it is taken from
            # the last play was taken back (Fling, at the creature sacrificed to it): no one is better off for having tried,
            # and Forge does not forget it quite, so the game that follows is not the one it looks like
            key, i = self.path[-1]
            self.tree.nodes[key].then[i] = not self.tree.nodes[key].mine
            return self._stop()
        asked, mine = Sorted(frame), frame["seat"] == self.search.solver
        key = self._key(asked.frame)
        node = self.tree.nodes.get(key)
        if node is None:
            try:
                node = self._found(key, frame, asked, mine)
            except TooWide as exc:
                if self.path:
                    return self._give_up()
                self._broken = exc
                return END
        self._leads_to(key)
        sure = len(self.forced) - len(self.through)
        if sure <= n < len(self.forced) and key != self.through[n - sure]:
            self.search.strays.append((self.tree.nodes[self.through[n - sure]].way, tuple(self._way)))
            self.forced = self.forced[:n]
        if n < len(self.forced):
            i = self._as_forced(node, asked.frame)
        else:
            i = self._likeliest(node, asked.frame) if key not in self._met and node.value is None else None
            if i is None:
                return self._stop(key)
        word = node.word(i)
        for line in self.lines:
            line.hears(asked.frame, word, mine)
        self._met.add(key)
        self.path.append((key, i))
        self._way.append(node.replies[i])
        self._since.append(word)
        self._used += mine and is_play(node.frame, word)
        self._done += 0 if mine else doing(node.frame, word)
        return asked.given(node.replies[i])

    def _key(self, frame: dict) -> str:
        """The position by all that can matter in it: thousands a second are worked out."""
        limits = [*([self._used] if self.search.plays is not None else []), *([self.search.doings - self._done] if self.search.doings is not None else [])]
        labels = [o["label"] for o in (*(frame.get("groups") or []), *(frame.get("options") or []))]
        whole = json.dumps([frame["key"], frame["seat"], frame["decision"], frame.get("source"), frame.get("title"), labels, self._since, *limits])
        return hashlib.blake2b(whole.encode(), digest_size=12).hexdigest()

    def _found(self, key: str, frame: dict, asked: Sorted, mine: bool) -> Node:
        """A position nobody has been in: what can be said there."""
        search = self.search
        replies = [asked.kept(r) for r in search.choices(frame, mine)]
        if not mine and search.doings is not None:
            replies = [r for r in replies if self._done + doing(asked.frame, said(asked.frame, r)) <= search.doings] or replies[-1:]
        if mine and frame["decision"] == "choose_action" and search.plays is not None and self._used >= search.plays:
            replies = replies[-1:]  # to pass is the last of them
        node = self.tree.nodes[key] = Node(mine, kept(asked.frame), replies, tuple(self._way))
        if self.tree.root is None:
            self.tree.root = key
        if mine and search.hints:
            for i, mark in enumerate(node.marks):
                if (True, mark) not in self.tree.luck and any(h in node.word(i) for h in search.hints):
                    self.tree.luck[True, mark] = [6, 6]
        return node

    def _leads_to(self, key: str) -> None:
        """The last answer led to this position."""
        if self.path:
            before, i = self.path[-1]
            node = self.tree.nodes[before]
            if node.then[i] is None or node.value is None:  # what a settled position rests on stays
                node.then[i] = key

    def _as_forced(self, node: Node, frame: dict) -> int:
        reply = self.forced[len(self._way)]
        i = next((i for i, r in enumerate(node.replies) if r == reply), None)
        if i is not None:
            return i
        # an answer this search would not try, on the way to where it begins
        options = len(frame.get("options") or [])
        if any(c >= options for c in reply.get("choices", ())):
            raise ValueError(f"the game went another way than before: asked {frame['decision']} {frame.get('source', '')} {frame.get('title', '')} with "
                             f"{options} options, not {reply}, after {' > '.join(self.tree.nodes[k].word(at) for k, at in self.path[-12:])}")
        return node.add(reply)

    def _likeliest(self, node: Node, frame: dict) -> int | None:
        """What to try of the answers that have not been: what a line says, or what has done best; None if all have."""
        fresh = [i for i, then in enumerate(node.then) if then is None]
        if fresh and self.lines and node.mine and len(fresh) == len(node.then):
            line = max(self.lines, key=lambda line: line.fit(frame))
            told = line.says(frame, [node.word(i) for i in range(len(node.replies))])
            if told is not None:
                if line.proved:  # whether or not this game gets to its end: it may come to a known position
                    node.shown.add(told)
                return told
        return max(fresh, key=lambda i: (self.tree.hope(node, i), -i), default=None)


def fewest_plays(worker: ForgeWorker, position: Mapping, solver: int, *, up_to: int = 8, max_seconds: float = 60.0,
                 combats: int = MOST_COMBATS) -> tuple[int, Search | None]:
    """The fewest plays the player to move needs to win against the best defence, and the search that won with them. Where time
    runs out first, the number no win is as short as, and None.

    The first win a search comes to may be a long way round: a puzzle whose strategy made eleven plays was won with one, the
    opponent being at 1 life (2026-12-23)."""
    end = time.monotonic() + max_seconds
    for n in range(up_to + 1):
        search = Search(worker, position, solver, max_seconds=max(0.0, end - time.monotonic()), plays=n, combats=combats)
        try:
            if search.solve():
                return n, search
        except (OutOfBudget, TooWide):
            return n, None
    return up_to + 1, None


class Unopposed(Search):
    """The same search with opponents who only ever pass, do not block, and take the last thing they may."""

    def choices(self, frame: dict, mine: bool) -> list[dict]:
        if mine:
            return super().choices(frame, mine)
        if frame.get("groups"):  # the first thing each creature may do is to stay out of it
            first: dict[int, int] = {}
            for i, o in enumerate(frame["options"]):
                first.setdefault(o["group"], i)
            return [{"choices": [first[g["group"]] for g in frame["groups"]]}]
        return answers(frame, mine=True)[-1:]

    def wins_after(self, way: tuple[dict, ...], games: int) -> bool:
        """Whether the player to move wins once these answers have been given, found in at most `games`."""
        after = self.follow(way)
        return bool(self.settle(after, games)) if isinstance(after, str) else after is True


def scouted(search: Search, seconds: float) -> bool | None:
    """Looks for a win with no one resisting first, so the search knows which plays tend to be part of one. False: there is
    none even so; None: none was found in the time."""
    scout = Unopposed(search.worker, search.position, search.solver, max_seconds=seconds, seed=search.seed, hints=search.hints)
    try:
        found: bool | None = scout.solve()
    except OutOfBudget:
        found = None
    search.tree.learn_from(scout.tree, mine=True)
    return found


def told_apart(search: Search, most: int = 8) -> list[str]:
    """What the bridge's key of a position leaves out (PositionKey.java), by where the search strayed: the positions that one answer
    in what was taken for one position led to, and in what they differ."""

    def at_the_end(way: tuple[dict, ...]) -> tuple[str, str]:
        """What there is to know where these answers lead, and the last of them in words."""
        met: list[dict] = []

        def answer(frame: dict) -> dict:
            met.append(frame)
            return Sorted(frame).given(way[len(met) - 1]) if len(met) <= len(way) else {"end_game": True}

        search.play(answer, answer, whole_keys=True)
        asked = Sorted(met[-1]).frame
        offered = [f"{'group' if o in (asked.get('groups') or []) else 'option'} {o['label']}" for o in (*(asked.get("groups") or []), *(asked.get("options") or []))]
        return "~".join([met[-1]["key"], asked["decision"], asked.get("source", ""), asked.get("title", ""), *offered]), said(Sorted(met[-2]).frame, way[-1]) if len(met) > 1 else ""

    def pieces(key: str) -> Counter[str]:
        return Counter(re.split(r"[~\n]", key))

    found = []
    for remembered, came in search.strays[:most]:
        (was, _), (now, word) = at_the_end(remembered), at_the_end(came)
        less, more = pieces(was) - pieces(now), pieces(now) - pieces(was)
        found.append(f"after {word}: {' ~ '.join(less) or 'nothing'} BUT NOW {' ~ '.join(more) or 'nothing'}")
    return found
