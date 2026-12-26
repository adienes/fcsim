"""How hard a proved puzzle looks before anyone has tried it."""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from .answers import TooWide, played_card
from .search import OutOfBudget, Search, Unopposed


def hardest_way(book: list[dict], looked: Mapping[int, Sequence[int]]) -> dict[str, float]:
    """What the solver has to get right on the hardest way through a strategy, and in how many places its next play depends on
    what the opponents answered. `looked` has, by page, how many answers there are, how many of them were shown to lose, and
    how many of those would win if no one resisted.

    `bits` is how unlikely plays drawn at random are to win against the best defence, in coin flips, taking every answer not
    shown to lose for one that wins: what the search did not get to the end of is no sign of a hard puzzle.

    One way through, since that is what a player faces: added up over all branches, a puzzle of two plays that an opponent can
    answer in ten ways came out harder than a counter war (2026-12-23)."""
    known: dict[int, tuple[int, int, int, int]] = {-1: (0, 0, 0, 0)}
    chance: dict[int, float] = {-1: 1.0}

    def wins(at: int) -> float:
        if at not in chance:
            page = book[at]
            of, lose, _ = looked.get(at, (1, 0, 0))
            chance[at] = wins(page["then"]) * (1 - lose / of) if "say" in page else min(map(wins, page["if"].values()))
        return chance[at]

    def down(at: int) -> tuple[int, int, int, int]:
        if at not in known:
            page = book[at]
            if "say" in page:
                _, lose, trap = looked.get(at, (0, 0, 0))
                play = page["ask"][0] == "choose_action" and not page["say"].startswith("Pass")
                known[at] = tuple(a + b for a, b in zip(down(page["then"]), (page["of"] > 1, lose > 0, trap > 0, play), strict=True))
            else:
                known[at] = max((down(then) for then in page["if"].values()), key=lambda w: (w[0] / 2 + w[1] + w[2], w))
        return known[at]

    def next_play(at: int) -> str:
        while at >= 0 and ("if" in book[at] or book[at]["of"] == 1 or book[at]["say"].startswith("Pass")):
            at = book[at]["then"] if "say" in book[at] else min(book[at]["if"].values())
        return book[at]["say"] if at >= 0 else "won"

    decisions, losing, trapped, plays = down(0)
    forks = sum(len({next_play(then) for then in page["if"].values()}) > 1 for page in book if "if" in page)
    return {"bits": round(math.log2(1 / max(wins(0), 1e-9)), 1), "decisions": decisions, "losing": losing, "trapped": trapped, "plays": plays, "forks": forks}


def score_of(measure: Mapping) -> float:
    """How hard a puzzle looks before anyone has tried it: how unlikely random play is to win it, and, as far as that is
    unlikely, what there is to go wrong on the way. Most of all the answers that would win if no one resisted: of the first 17
    puzzles Opus 5.6 missed two and Haiku 5.5 twelve, and those had more of them. How many plays and decisions a win takes
    told nothing (2026-12-23), so it does not count."""
    see = 1.5 * min(measure["losing"], 8) + 4 * min(measure["trapped"], 6) + 2 * min(measure["forks"], 5)
    return round(min(measure["bits"], 16) / 2 + min(1.0, measure["bits"] / 5) * see, 1)


@dataclass
class Measure:
    """How hard a solved position is."""

    way: dict[str, float]  # see `hardest_way`
    first: tuple[int, int]  # first moves not shown to lose, of how many
    on_theme: bool
    book: list[dict]
    looked: dict[int, tuple[int, int, int]]
    unsure: dict[int, int]  # by page, how many answers it could not tell of: a crowded board scores low since most are, not since it is easy

    def told(self) -> dict:
        found = {**self.way, "first": list(self.first), "pages": len(self.book), "unsure": sum(self.unsure.values())}
        return {"score": score_of(found), **found}

    @property
    def score(self) -> float:
        return score_of(self.told()) - (0 if self.on_theme else 20)


def on_theme(search: Search, key: Collection[str]) -> bool:
    """Whether the strategy plays one of these cards."""
    nodes = [search.tree.nodes[k] for k in search.tree.pages()]
    return any(n.mine and n.frame["decision"] == "choose_action" and played_card(n.word(n.best)) in key for n in nodes)


def measure(search: Search, key: Collection[str] | None, most: int = 40, looked: int = 8, games: int = 120) -> Measure:
    """Looks into every answer on the way of a won search's strategy. `key`: cards one of which the solver has to play for the
    puzzle to be on its theme."""
    tree = search.tree
    book, places = tree.strategy()
    mine = [k for k in tree.pages() if tree.nodes[k].mine]
    seen: dict[int, tuple[int, int, int]] = {}
    unsure: dict[int, int] = {}
    for n, at in enumerate([k for k in mine if len(tree.nodes[k].replies) > 1][:most]):
        node = tree.nodes[at]
        try:
            values = search.settle_all(at, games)
        except (OutOfBudget, TooWide):
            break  # what has been looked at stands
        losing = [i for i, v in enumerate(values) if v is False]
        traps = 0
        if n < looked and losing:
            free = Unopposed(search.worker, search.position, search.solver, max_runs=len(losing) * 25, max_seconds=search.left())
            try:
                for i in losing:
                    traps += free.wins_after((*node.way, node.replies[i]), 24)
            except (OutOfBudget, TooWide):
                pass
        seen[places[at]] = (len(values), len(losing), traps)
        unsure[places[at]] = sum(v is None for v in values)
    root = tree.nodes[tree.root]
    first = [tree.known(root, i) is not False for i in range(len(root.then))] if root.mine else []
    return Measure(hardest_way(book, seen), (sum(first), len(first)), key is None or on_theme(search, key), book, seen, unsure)
