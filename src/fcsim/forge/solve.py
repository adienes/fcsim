"""A puzzle solved by search: every play of the player to move against every answer of the opponents, to the end.

A recorded line proves a win only where nothing the opponents do changes what comes next. A win that branches (a threat for
the first counterspell, another for the second) needs a strategy: what to play after each answer. `Search` finds one, or
shows there is none, by playing the position over and over in Forge, each time from the start, and remembering what it
learned of every position it met. What it found is a `Book`: the winning play in each position the opponents can bring
about. It also says how hard the puzzle is: in how many positions only one play wins, and what the others lose to.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import random
import re
import sys
import time
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from fcsim.forge.runtime import ForgeWorker, in_order

MOST_COMBATS = 1500  # ways to block that are tried
MOST_QUESTIONS = 200  # in one game; a win further off than that is not looked for
OUT_OF_THE_WAY = 1e6  # how far from won a play looks beside one that is known to win if nobody resists
MOST_REPLIES = 60  # answers tried to one question
MOST_ANSWERED = 120  # of the opponents': more, and the position cannot be proved; five triggers go in so many orders


class TooWide(RuntimeError):
    """An opponent has more answers to a question than are tried."""


class OutOfBudget(RuntimeError):
    """The search was stopped before it was done."""


NUMBERED = re.compile(r" #\d+(?= \(attacking|,|$)")  # as the bridge tells attackers apart that read the same


def said(frame: Mapping, reply: Mapping) -> str:
    """An answer by what it says, the same whatever the options' order."""
    if "number" in reply:
        return str(reply["number"])
    if frame.get("groups"):
        return " / ".join(sorted(f"{g['label']}: {frame['options'][i]['label']}" for g, i in zip(frame["groups"], reply["choices"])))
    labels = [frame["options"][i]["label"] for i in reply["choices"]]
    return " / ".join(labels if frame.get("ordered") else sorted(labels))


def picks(options: list[dict], room: list[int], n: int) -> Iterator[list[int]]:
    """The different ways to choose `n` of the options, each up to `room` times and those that say the same being one: the
    first options before the others."""
    alike: dict[str, list[int]] = {}
    for i, o in enumerate(options):
        alike.setdefault(o["label"], []).extend([i] * room[i])
    kinds = list(alike.values())
    after = [sum(map(len, kinds[k:])) for k in range(len(kinds) + 1)]

    def rest(k: int, n: int) -> Iterator[list[int]]:
        if n == 0:
            yield []
        elif n <= after[k]:
            for some in range(min(n, len(kinds[k])), -1, -1):
                for more in rest(k + 1, n - some):
                    yield kinds[k][:some] + more

    return rest(0, n)


def orders(options: list[dict], room: list[int], n: int) -> Iterator[list[int]]:
    """The different ways to put `n` of the options in order, each up to `room` times and those that say the same being one."""
    alike: dict[str, list[int]] = {}
    for i, o in enumerate(options):
        alike.setdefault(o["label"], []).extend([i] * room[i])

    def rest(used: tuple[int, ...], n: int) -> Iterator[list[int]]:
        if n == 0:
            yield []
            return
        for k, same in enumerate(alike.values()):
            if used[k] < len(same):
                for more in rest((*used[:k], used[k] + 1, *used[k + 1:]), n - 1):
                    yield [same[used[k]], *more]

    return rest((0,) * len(alike), n)


def spread(ways: list[list[int]], most: int) -> list[list[int]]:
    """At most `most` of them, of every number of cards: the first and the last, and evenly between."""
    sizes: dict[int, list[list[int]]] = {}
    for way in ways:
        sizes.setdefault(len(way), []).append(way)
    left, kept = most, []
    for k, some in enumerate(sorted(sizes.values(), key=len)):  # what the small ones do not need goes to the others
        n = max(1, min(len(some), left // (len(sizes) - k)))
        left -= n
        kept += some if n == len(some) else [some[round(i * (len(some) - 1) / max(1, n - 1))] for i in range(n)]
    chosen = {tuple(way) for way in kept}
    return [way for way in ways if tuple(way) in chosen]


def as_done(did: list[tuple[str, str]]) -> str:
    """An attack or a block as what tells it from others. Of attackers that read the same, which the bridge numbers ("Block Bear
    Cub 2/2 #2"), it does not matter which one is blocked, but it does whether two blockers share one."""
    on: dict[str, list[str]] = {}
    for who, what in did:
        on.setdefault(what if NUMBERED.search(what) else f"{who}: {what}", []).append(who)
    return json.dumps(sorted((NUMBERED.sub("", what), sorted(who)) for what, who in on.items()))


def answers(frame: Mapping, *, mine: bool, combats: int = MOST_COMBATS, by_hand: bool = False, most: int = MOST_REPLIES) -> list[dict]:
    """The different answers to a question, those likeliest to matter first. For the player to move, too many are thinned out (a
    win among them is still a win); for an opponent that would prove nothing, so it is `TooWide`. `by_hand`: also lands
    tapped for their mana with nothing to pay yet, which are otherwise left to Forge's payer."""
    if "number_min" in frame:
        lo, hi = frame["number_min"], frame["number_max"]  # up to 2**31: never written out
        if hi - lo < most:
            return [{"number": n} for n in range(hi, lo - 1, -1)]
        if not mine:
            raise TooWide(frame.get("title", ""))
        return [{"number": n} for n in (*range(hi, hi - most // 2, -1), *range(lo, lo + most // 2))]
    options = frame["options"]
    if frame.get("groups"):
        per: list[list[int]] = []
        for g in frame["groups"]:
            seen: dict[str, int] = {}
            for i, o in enumerate(options):
                if o["group"] == g["group"]:
                    seen.setdefault(o["label"], i)
            per.append(list(seen.values())[1:] + list(seen.values())[:1])  # attack or block before staying back
        alike: dict[tuple[str, ...], list[int]] = {}  # of creatures that are alike it does not matter which does what
        for n, (g, may) in enumerate(zip(frame["groups"], per)):
            alike.setdefault((g["label"], *(options[i]["label"] for i in may)), []).append(n)
        if math.prod(math.comb(len(per[who[0]]) + len(who) - 1, len(who)) for who in alike.values()) > 12 * combats and not mine:
            raise TooWide(frame["decision"])
        shares = itertools.product(*(itertools.combinations_with_replacement(range(len(per[who[0]])), len(who)) for who in alike.values()))
        distinct: dict[str, dict] = {}
        for share in itertools.islice(shares, combats if mine else None):
            does = {n: per[n][k] for who, ks in zip(alike.values(), share) for n, k in zip(who, ks)}
            way = [does[n] for n in range(len(per))]
            distinct.setdefault(as_done([(g["label"], options[i]["label"]) for g, i in zip(frame["groups"], way)]), {"choices": way})
            if len(distinct) > combats:
                raise TooWide(frame["decision"])
        return list(distinct.values())[: most if mine else None]
    if frame["decision"] == "choose_action":
        plays = [i for i, o in enumerate(options) if "action" not in o and (by_hand or not o.get("by_hand"))]
        done = next(i for i, o in enumerate(options) if o.get("action") == "pass")
        return [{"choices": [i]} for i in (*plays, done)]
    lo, hi = int(frame.get("min", 1)), int(frame.get("max", 1))
    once = 1 if any("copies" in o for o in options) else hi  # one mode of Fiery Confluence, three times
    room = [min(hi, o.get("copies", once)) if frame.get("repeats") else 1 for o in options]
    if frame.get("ordered"):  # until 2026-12-24 an opponent's four triggers, or two alike and a third, were put in one order only
        ways = list(itertools.islice((way for n in range(min(hi, sum(room)), lo - 1, -1) for way in orders(options, room, n)), 5_000))
        if len(ways) > most and not mine:
            raise TooWide(frame.get("title", ""))
        few = 6 if lo == sum(room) and most <= MOST_REPLIES else most  # a search tries few orders of its own triggers; a line may name any
        return [{"choices": way} for way in (spread(ways, few) if mine else ways)]
    ways = [way for n in range(min(hi, sum(room)), lo - 1, -1) for way in itertools.islice(picks(options, room, n), 20_000)]
    if "least" in frame:  # creatures to crew with: all of them, or none that is not needed
        worth = [sum(options[i]["worth"] for i in way) for way in ways]
        ways = [way for way, all_told in zip(ways, worth) if all_told >= frame["least"]
                and (way == ways[0] or all(all_told - options[i]["worth"] < frame["least"] for i in way))]
    if len(ways) > most:
        if not mine:
            raise TooWide(frame.get("title", ""))
        # until 2026-12-24 these were the first ones, so of eight mana no more than six could be red, and no one discarded nothing
        ways = spread(ways, most)
    return [{"choices": way} for way in ways]


class Sorted:
    """A question with its options, and its groups, in an order of their own, and the way back to the order it was asked in.

    Forge lists cards as they came to where they are, so two ways to one position offer the same things in another order: an
    answer kept as the third option was another answer when the position was come to the other way (2026-12-23)."""

    def __init__(self, frame: Mapping) -> None:
        options, groups = frame.get("options") or [], frame.get("groups") or []
        self.groups = sorted(range(len(groups)), key=lambda i: groups[i]["label"])
        place = {groups[i]["group"]: n for n, i in enumerate(self.groups)}
        self.order = sorted(range(len(options)), key=lambda i: (place.get(options[i].get("group"), -1), options[i]["label"]))
        self.back = {i: n for n, i in enumerate(self.order)}
        self.asis = self.order == list(range(len(options))) and self.groups == list(range(len(groups)))
        self.frame = frame if self.asis else {**frame, "options": [options[i] for i in self.order]} | ({"groups": [groups[i] for i in self.groups]} if groups else {})

    def kept(self, reply: dict) -> dict:
        """An answer to the question as asked, as one to it sorted."""
        if self.asis or "choices" not in reply:
            return reply
        chosen = reply["choices"]
        if self.groups:  # one for each group
            chosen = [chosen[i] for i in self.groups]
        return {**reply, "choices": [self.back[c] for c in chosen]}

    def given(self, reply: dict) -> dict:
        """An answer to the sorted question, as one to it as asked."""
        if self.asis or "choices" not in reply:
            return reply
        chosen = [self.order[c] for c in reply["choices"]]
        if self.groups:
            chosen = [c for _, c in sorted(zip(self.groups, chosen))]
        return {**reply, "choices": chosen}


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


def is_play(frame: Mapping, word: str) -> bool:
    return frame["decision"] == "choose_action" and not word.startswith("Pass")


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


def idle(words: Collection[str]) -> str:
    """Of an opponent's answers, the one that does nothing."""
    return next((w for w in words if w.startswith("Pass")), None) or next((w for w in words if all("Don't block" in one for one in w.split(" / "))), None) or next(iter(words))


def doing(frame: Mapping, word: str) -> int:
    """How much an opponent does with an answer: a play is one thing, and each creature that blocks."""
    if frame["decision"] == "choose_action":
        return not word.startswith("Pass")
    return sum("Don't block" not in one for one in word.split(" / ")) if frame["decision"] == "declare_blockers" else 0


def near(word: str, words: Collection[str]) -> str | None:
    """This answer among these: as it is, or the one with most of its marks in brackets, which change with the bridge."""
    if word in words:
        return word

    def marks(one: str) -> set[str]:
        return {mark for bracket in re.findall(r" \[([^\]]*)\]", one) for mark in bracket.split(", ")}

    plain = re.sub(r" \[[^\]]*\]", "", word)
    return max((one for one in words if re.sub(r" \[[^\]]*\]", "", one) == plain), key=lambda one: (len(marks(one) & marks(word)), -len(marks(one))), default=None)


class Along:
    """A strategy found before as a search's line: also in a position that has changed since, where it goes on with its plan as far
    as it can when the opponent does what it has no answer to, or other cards are drawn than those it names."""

    def __init__(self, book: list[dict]) -> None:
        self.book, self.at, self.heard, self.left = book, 0, 0, False
        self.proved = True  # nothing has been said yet that the strategy has no answer to

    def hears(self, frame: Mapping, word: str, mine: bool) -> None:
        if self.left or not 0 <= self.at < len(self.book):
            return
        self.at = self.asked_now(frame, mine)
        page = self.book[self.at]
        if mine != ("say" in page):
            return  # a question the strategy does not know
        told = near(word, [page["say"]] if mine else list(page["if"]))
        if mine and told is None and not self.drawn_otherwise(frame, page):
            self.left = page["ask"][0] == frame["decision"]  # another way than the strategy's
            return
        self.heard += 1
        self.proved = self.proved and told is not None
        self.at = page["then"] if mine else page["if"][told if told is not None else idle(page["if"])]

    def asked_now(self, frame: Mapping, mine: bool) -> int:
        """The page of this question: the next one, or one behind questions that are no longer asked, such as for an X that can
        only be 1. That a play is to be chosen is always asked."""
        def fits(at: int) -> bool:
            return at >= 0 and self.book[at]["ask"][:2] == [frame["decision"], frame.get("source", "")] and mine == ("say" in self.book[at])

        ahead = [self.at]
        for at in ahead:
            if fits(at):
                return at
            if at >= 0 and self.book[at]["ask"][0] != "choose_action":
                after = [self.book[at]["then"]] if "say" in self.book[at] else self.book[at]["if"].values()
                ahead += [n for n in dict.fromkeys(after) if n not in ahead]
        return self.at

    def says(self, frame: Mapping, words: list[str]) -> int | None:
        page = self.book[self.asked_now(frame, True)] if not self.left and 0 <= self.at < len(self.book) else {}
        if "say" in page and self.drawn_otherwise(frame, page):
            named, later = page["say"].split(" / "), " / ".join(p.get("say", "") for p in self.book[self.at + 1:])
            kinds = Counter(kind for card in named for kind in card.partition(" \u2014 ")[2].split())

            def like(word: str) -> tuple[int, int, int]:
                """The cards it has in common with what the plan says, then the fewer that the plan has a use for, then of the same kinds."""
                cards = word.split(" / ")
                return ((Counter(cards) & Counter(named)).total(), -sum(re.split(r" [{(\u2014]", card)[0] in later for card in cards),
                        (Counter(kind for card in cards for kind in card.partition(" \u2014 ")[2].split()) & kinds).total())

            return words.index(max(words, key=like))
        return None if "say" not in page or (word := near(page["say"], words)) is None else words.index(word)

    @staticmethod
    def drawn_otherwise(frame: Mapping, page: Mapping) -> bool:
        """Whether this is the page's question about cards, and those that it names are not all there."""
        return frame["decision"] == "choose_cards" and [frame["decision"], frame.get("source", "")] == page["ask"][:2] \
            and not Counter(page["say"].split(" / ")) <= Counter(o["label"] for o in frame["options"] for _ in range(o.get("copies", 1)))

    def fit(self, frame: Mapping) -> tuple[int, bool]:
        return self.heard, not self.left


def scouted(search: Search, seconds: float) -> bool | None:
    """Looks for a win with no one resisting first, so the search knows which plays tend to be part of one. False: there is
    none even so; None: none was found in the time."""
    scout = Unopposed(search.worker, search.position, search.solver, max_seconds=seconds, **search.options)
    scout.hints = search.hints
    try:
        found: bool | None = scout.solve()
    except OutOfBudget:
        found = None
    search.luck.update({k: list(v) for k, v in scout.luck.items() if k[0]})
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


class Follower:
    """Plays a book: says what it says for the solver, and turns the page by what the opponents answer."""

    def __init__(self, book: list[dict]) -> None:
        # one written down before 2026-12-23 may have the keywords of a creature in another order
        self.book = [page | {k: in_order(page[k]) if k == "say" else {in_order(w): t for w, t in page[k].items()} for k in ("say", "if") if k in page} for page in book]
        self.at = 0
        self.lost_its_place = ""

    def _page(self, frame: Mapping, mine: bool) -> dict | None:
        if self.at < 0 or self.lost_its_place:
            return None
        page = self.book[self.at]
        if mine != ("say" in page) or [frame["decision"], frame.get("source", ""), frame.get("title", "")] != page["ask"][:3]:
            self.lost_its_place = f"page {self.at} is {page['ask']}, asked {frame['decision']} {frame.get('source', '')} {frame.get('title', '')}"
            return None
        return page

    def solver(self, frame: dict) -> dict:
        page = self._page(frame, True)
        for reply in answers(frame, mine=True, by_hand=True, most=100_000):  # what it says may not be among the first
            if page and said(frame, reply) == page["say"]:
                self.at = page["then"]
                return reply
        self.lost_its_place = self.lost_its_place or f"page {self.at}: {page and page['say']} is not offered, but {[said(frame, r) for r in answers(frame, mine=True)][:4]}"
        return answers(frame, mine=True)[-1]

    def heard(self, frame: dict, reply: dict) -> None:
        page = self._page(frame, False)
        if page:
            word = said(frame, reply)
            if word in page["if"]:
                self.at = page["if"][word]
            else:
                self.lost_its_place = f"page {self.at}: no answer to {word}"


@dataclass
class PlayedOut:
    """One game of a strategy against a plan of the opponents' answers."""

    result: dict
    given: list[int]  # which of its answers an opponent gave, question by question
    ways: list[int]  # and how many it had
    told: list[tuple[str, str, str]]  # whose question, or "" for an opponent's: the decision, the phase, and what was said
    void: bool  # Forge took an opponent's play back, having no legal target: there is no such defence
    lost_its_place: str
    fitted: int = 0  # how much of what was told went by the strategy: having lost its place it passes


def played_out(search: Search, book: list[dict], plan: Sequence[int] = ()) -> PlayedOut:
    """The strategy against the opponents' answers of this plan, and the first they have where it ends."""
    follow = Follower(book)
    game = PlayedOut({}, [], [], [], False, "")

    def over(frame: dict) -> bool:
        """Whether the last play was taken back: one of the strategy's own would be a hole in it."""
        if frame.get("undone") and not game.void and not game.lost_its_place:
            if game.told[-1][0]:
                game.lost_its_place = f"cannot be played: {game.told[-1][2]}"
            else:
                game.void = True
        return game.void or bool(game.lost_its_place)

    def mine(frame: dict) -> dict:
        if over(frame):
            return {"end_game": True}
        reply = follow.solver(frame)
        game.told.append((frame["decision"], frame.get("phase", ""), said(frame, reply)))
        game.fitted += not follow.lost_its_place
        return reply

    def theirs(frame: dict) -> dict:
        if over(frame):
            return {"end_game": True}
        can, n = answers(frame, mine=False), len(game.given)
        game.given.append(plan[n] if n < len(plan) else 0)
        game.ways.append(len(can))
        reply = can[game.given[n]]
        follow.heard(frame, reply)
        game.told.append(("", frame.get("phase", ""), said(frame, reply)))
        game.fitted += not follow.lost_its_place
        return reply

    game.result = search.play(mine, theirs)
    game.lost_its_place = game.lost_its_place or follow.lost_its_place
    return game


def check_book(worker: ForgeWorker, position: Mapping, solver: int, book: list[dict], *, most: int = 1500,
               max_seconds: float = 240.0, seed: int = 1, taken_back: set[str] | None = None) -> tuple[bool, str, int]:
    """Plays the book out to the end against the opponents' answers, all of them if they are at most `most` games, else that
    many drawn at random: (whether it always won, why not, the games played). `taken_back` gets the opponents' plays that Forge
    took back, each with what was said before it, to be looked over: a legal one would be a defence nobody tried."""
    search = Search(worker, position, solver, max_runs=most + 1, max_seconds=max_seconds, seed=seed)
    todo: list[tuple[int, ...]] = [()]
    games = 0
    rng = random.Random(1)
    while todo and games < most:
        plan = todo.pop(rng.randrange(len(todo)) if len(todo) > most else -1)
        try:
            game = played_out(search, book, plan)
        except TooWide as exc:
            return False, f"more answers than can be tried: {exc}", games
        games += 1
        if game.void and taken_back is not None:
            taken_back.add(" > ".join(words if decision else f"THEY: {words}" for decision, _, words in game.told[-6:]))
        if not game.result["won"] and not game.void:
            return False, game.lost_its_place or f"lost to {plan}: {game.result.get('error') or game.result['ended']}", games
        for n in range(len(plan), len(game.ways)):
            todo += [(*plan, *([0] * (n - len(plan))), i) for i in range(1, game.ways[n])]
    return True, f"{games} defences lose, of more" if todo else "every defence loses", games


def along(worker: ForgeWorker, position: Mapping, book: list[dict], seconds: float = 150.0, **options: object) -> tuple[Search | None, str]:
    """A position won along the lines of a strategy that does not quite fit it any more, then from the beginning; or why it is not."""
    for share in (0.7, 1.0):
        search = Search(worker, position, 0, max_seconds=seconds * share, **options)
        if share < 1:
            search.steered(book)
            search.lines = [lambda: Along(book)]
        try:
            return (search, "") if search.solve() else (None, "the opponent can stop every line: " + " > ".join(search.refuted()))
        except OutOfBudget as exc:
            why = f"not settled, {exc}"
    return None, why


def adapted(worker: ForgeWorker, position: Mapping, book: list[dict], seed: int, *, most: int = 80, seconds: float = 60.0,
            known: list[dict] | None = None) -> tuple[bool, str, int, list[dict] | None]:
    """Whether the position is won after another shuffle where the strategy does not fit what is drawn, as `check_book` tells it,
    and by which other strategy; `known`: the one that did it before. A search knows what a shuffle will bring, and a player does
    not: until the strategy no longer fits, it has to be kept to."""
    before = played_out(Search(worker, position, 0, seed=seed), book)
    kept = before.told[: before.fitted]
    if known and played_out(Search(worker, position, 0, seed=seed), known).told[: len(kept)] == kept:
        sure, why, games = check_book(worker, position, 0, known, most=most, seed=seed)
        if sure:
            return sure, why, games, known
    search, why = along(worker, position, known or book, seconds, seed=seed)
    if search is None:
        return False, why, 0, None
    after = played_out(Search(worker, position, 0, seed=seed), other := search.book())
    if after.told[: len(kept)] != kept:
        was, now = next((a[2], b[2]) for a, b in zip(kept, after.told) if a != b)
        return False, f"it is won only by who knows what will be drawn: {now} instead of {was}", 0, None
    return *check_book(worker, position, 0, other, most=most, seed=seed), other
