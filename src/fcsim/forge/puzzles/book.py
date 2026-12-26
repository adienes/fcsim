"""A strategy: what to play at every question, whatever the opponents do, followed, checked and adapted."""

from __future__ import annotations

import random
import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from ..engine.worker import ForgeWorker, in_order
from .answers import Sorted, TooWide, answers, said
from .search import OutOfBudget, Search, Unopposed


def idle(words: Collection[str]) -> str:
    """Of an opponent's answers, the one that does nothing."""
    return next((w for w in words if w.startswith("Pass")), None) or next((w for w in words if all("Don't block" in one for one in w.split(" / "))), None) or next(iter(words))


def own_words(book: Collection[dict]) -> list[str]:
    """All that a strategy says for the player to move."""
    return [page["say"] for page in book if "say" in page]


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


def along(worker: ForgeWorker, position: Mapping, book: list[dict], seconds: float = 150.0, *, seed: int = 1) -> tuple[Search | None, str]:
    """A position won along the lines of a strategy that does not quite fit it any more, then from the beginning; or why it is not."""
    for share in (0.7, 1.0):
        search = Search(worker, position, 0, max_seconds=seconds * share, seed=seed, lines=[lambda: Along(book)] if share < 1 else ())
        if share < 1:
            search.try_first(own_words(book))
        try:
            return (search, "") if search.solve() else (None, "the opponent can stop every line: " + " > ".join(search.tree.refuted()))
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
        was, now = next((a[2], b[2]) for a, b in zip(kept, after.told, strict=False) if a != b)
        return False, f"it is won only by who knows what will be drawn: {now} instead of {was}", 0, None
    return *check_book(worker, position, 0, other, most=most, seed=seed), other
