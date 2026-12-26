"""The positions a search knows, and how far each is from being shown won or lost."""

from __future__ import annotations

import math
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .answers import OUT_OF_THE_WAY, said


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

    def add(self, reply: dict) -> int:
        """One more answer than was thought of at first."""
        self.replies.append(reply)
        self.marks.append(hash(said(self.frame, reply)))
        self.then.append(None)
        return len(self.replies) - 1

    @property
    def value(self) -> bool | None:
        """Whether the player to move wins from here, once that is known."""
        return True if self.proof == 0 else False if self.disproof == 0 else None


class Tree:
    """Positions by their keys, `root` the first of them, and what the answers in games so far have been worth."""

    steer = 2.0  # how much further off an answer counts that has seldom been on the winning side

    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}
        self.root: str | None = None
        self.luck: dict[tuple[bool, int], list[int]] = {}  # how often an answer, by what it says, was on the winning side, and how often it was given

    # -- what tends to win -------------------------------------------------------------------------

    def favour(self, words: Iterable[str], good: int) -> None:
        """Has these of my answers tried first: as if each had been given, and had won, so many times."""
        for word in words:
            self.luck[True, hash(word)] = [good, good]

    def learn(self, path: list[tuple[str, int]], won: bool) -> None:
        for key, i in path:
            node = self.nodes[key]
            tally = self.luck.setdefault((node.mine, node.marks[i]), [0, 0])
            tally[0] += won == node.mine
            tally[1] += 1

    def learn_from(self, other: Tree, *, mine: bool = False) -> None:
        """Takes over what another search found out, or as much of it as is about my own answers."""
        self.luck.update({k: list(v) for k, v in other.luck.items() if k[0] or not mine})

    def hope(self, node: Node, i: int) -> float:
        good, tried = self.luck.get((node.mine, node.marks[i]), (0, 0))
        return (good + 1) / (tried + 2)

    # -- how far from settled ----------------------------------------------------------------------

    def numbers(self, node: Node, i: int, above: set[str] = frozenset()) -> tuple[float, float]:
        """The proof and disproof numbers of an answer. `above`: positions on the way here: to come back to one wins nothing."""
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
        # not looked at yet: the further from settled, the seldomer such an answer has been on the winning side
        far = 1.0 + self.steer * (1.0 - self.hope(node, i))
        return (far, 1.0) if mine else (1.0, far)

    def _open(self, node: Node, i: int) -> bool:
        """Whether this answer is not refuted yet."""
        then = node.then[i]
        return then is not False and not (isinstance(then, str) and self.nodes[then].value is False)

    def weigh(self, key: str, above: set[str] = frozenset()) -> None:
        """Works out a position's numbers from those of what its answers lead to."""
        node = self.nodes[key]
        if node.value is not None:
            return
        pairs = [self.numbers(node, i, above) for i in range(len(node.then))]
        if node.mine:
            node.proof, node.disproof = min(p for p, _ in pairs), sum(d for _, d in pairs)
            if node.proof == 0:
                node.best = next(i for i, (p, _) in enumerate(pairs) if p == 0)
        else:
            node.proof, node.disproof = sum(p for p, _ in pairs), min(d for _, d in pairs)
        if node.disproof == 0:
            lost = [self._doubted(node, i) for i, (_, d) in enumerate(pairs) if d == 0]
            node.doubt = any(lost) if node.mine else all(lost)

    def weigh_back(self, path: list[tuple[str, int]]) -> None:
        for key, _ in reversed(path):
            self.weigh(key)

    def _doubted(self, node: Node, i: int) -> bool:
        then = node.then[i]
        return self.nodes[then].doubt if isinstance(then, str) else i in node.unsure

    def known(self, node: Node, i: int) -> bool | None:
        """Whether this answer wins, where that has been shown."""
        then = node.then[i]
        value = self.nodes[then].value if isinstance(then, str) else then
        return None if value is False and self._doubted(node, i) else value

    def nearest(self, start: str) -> list[tuple[str, int]]:
        """The way down from a position to the answer that is nearest to settling it; empty where it is settled, or where every
        answer leads back."""
        walk: list[tuple[str, int]] = []
        above: set[str] = set()
        key = start
        while True:
            node = self.nodes[key]
            self.weigh(key, above)
            if node.value is not None:
                return walk
            above.add(key)
            pairs = [self.numbers(node, i, above) for i in range(len(node.then))]
            which = 0 if node.mine else 1
            open_ = [i for i, pair in enumerate(pairs) if 0 < pair[which] < math.inf]
            if not open_:
                return walk
            i = min(open_, key=lambda i: (pairs[i][which], -self.hope(node, i), i))
            walk.append((key, i))
            if not isinstance(node.then[i], str):
                return walk
            key = node.then[i]

    # -- what was found ----------------------------------------------------------------------------

    def refuted(self, most: int = 12) -> list[str]:
        """How the opponents stop what seemed the likeliest way to win, where they can: what was said, passes left out."""
        words: list[str] = []
        key: object = self.root
        seen: set[str] = set()
        while isinstance(key, str) and key not in seen and len(words) < most:
            seen.add(key)
            node = self.nodes[key]
            tried = [i for i, t in enumerate(node.then) if t is not None and (node.mine or self.numbers(node, i)[1] == 0)]
            if not tried:
                break
            i = max(tried, key=lambda i: (self.hope(node, i), -i))
            if len(node.replies) > 1 and not node.word(i).startswith("Pass"):
                words.append(("" if node.mine else "THEY: ") + node.word(i)[:70])
            key = node.then[i]
        return words

    def strategy(self) -> tuple[list[dict], dict[str, int]]:
        """The winning strategy: a list of positions, the first the start, and each position's place in it by its key. In one of
        the solver's, "say" is what wins and "then" the place in the list of what follows; in an opponent's, "if" gives that for
        each of their answers. -1 is won."""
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
                entry |= {"say": node.word(node.best), "of": len(node.replies)}
                entry["then"] = page(node.then[node.best])
            else:
                entry["if"] = {node.word(i): page(node.then[i]) for i in range(len(node.replies))}
            return here

        page(self.root)
        return pages, places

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


def kept(frame: Mapping) -> dict:
    """As much of a question as is needed to say what its answers mean; the same few labels come back in every position, and
    one copy of each is kept."""
    slim = {k: frame[k] for k in ("decision", "source", "title", "groups", "phase", "ordered", "number_min", "number_max") if k in frame}
    slim["options"] = [{k: sys.intern(o[k]) if isinstance(o[k], str) else o[k] for k in ("label", "group", "action") if k in o} for o in frame.get("options") or []]
    return slim
