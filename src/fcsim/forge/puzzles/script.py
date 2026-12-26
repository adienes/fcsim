"""A line of play written down by whoever thought it up, and played out on Forge."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping
from typing import NamedTuple

from ..engine.worker import ForgeWorker
from .answers import Sorted, TooWide, said
from .search import Search, Unopposed


class Rehearsal(NamedTuple):
    won: bool
    words: list[str]  # what was said by the player to move
    told: list[str]  # the game, question by question
    missed: str  # the first item that was never offered
    way: tuple[dict, ...]  # every answer, as a search takes them


class Script:
    """The plays of one side in a line, one after the other: which of the things that can be said is the next of them."""

    heard = 0
    WHEN = re.compile("^(then|after blocks|after combat|in answer|to theirs|in their turn) ")

    def __init__(self, items: list[str], names: list[str]) -> None:
        items = [re.sub(r"\bopponent (\d)\b", lambda m: names[int(m[1])], item) for item in items]
        self.whose = re.compile(rf" \[[^\]]*\]|\b(?:{'|'.join(map(re.escape, names))})'s ")
        self.todo = [((m := self.WHEN.match(item)) and m.group(1) or "", self.parts(item[m.end():] if m else item)) for item in items]

    def parts(self, item: str) -> list[str] | frozenset[str]:
        """What an answer has to hold; or, with "only", all that is chosen: the creatures to attack with, or so many cards."""
        only = re.match("only (.*?)( attacks?)?$", item)
        return frozenset(self.plain(n) for n in only[1].split(" + ")) if only else [self.plain(p) for p in item.split(" + ")]

    def plain(self, text: str) -> str:
        """Without a creature's keywords and whose it is, unless these are asked for."""
        text = text.strip()
        return (text if re.search(r"(?<!\]) \[[^\]]*$", text) else self.whose.sub("", text)).lower()

    def due(self, frame: Mapping, theirs: bool) -> bool:
        """`theirs`: the other side has done what the line has it do."""
        when = self.todo[0][0] if self.todo else None
        busy = any(o["label"].startswith("Pass until the stack") for o in frame.get("options") or [])
        return {"": True, "then": not busy, "in answer": busy, "to theirs": theirs, "after blocks": frame.get("phase") == "COMBAT_DECLARE_BLOCKERS",
                "after combat": not busy and frame.get("phase") == "MAIN2", "in their turn": bool(re.search(r"priority on (?!your turn)", frame.get("title") or ""))}.get(when, False)

    def fits(self, word: str) -> bool:
        if self.todo[0][1] == ["none"]:
            return not word
        if isinstance(self.todo[0][1], frozenset):
            only, each = tuple(self.todo[0][1]), [one.partition(": ") for one in self.plain(word).split(" / ")]
            if not any(does for _, _, does in each):
                return len(each) == len(only) and all(who.startswith(only) for who, _, _ in each)
            return all(does.startswith(("attack", "don't attack")) and does.startswith("attack") == who.startswith(only) for who, _, does in each)
        ones = word.split(" / ")
        return all(any(re.search(r", -?\d+ life$", one) and ("(you)" in one) == (part == "me") for one in ones) if part in ("me", "opponent") else
                   self.has(word, part) and (times == 1 or sum(self.has(one, part) for one in ones) >= times)  # "Pestermite + Pestermite" are two
                   for part, times in Counter(self.todo[0][1]).items())

    def has(self, word: str, part: str) -> bool:
        """"untapped Angel Token" is one of several that is not "[tapped]"; "Bear Cub attacks opponent 2" and "Bear Cub blocks
        Memnite" are what they say, as whoever writes a line puts it (2026-12-26)."""
        if part.startswith("untapped "):
            return "[tapped]" not in word and self.has(word, part.removeprefix("untapped "))
        if part in (word.lower() if "[" in part else self.plain(word)):
            return True
        does = re.fullmatch(r"(.+?) (attack|block)s?(?: (.+))?", part)
        whom = "" if not does or does[3] in (None, "opponent") else f" {does[3]}"
        return bool(does) and any(who.startswith(does[1]) and what.startswith(does[2] + whom) for who, _, what in (one.partition(": ") for one in self.plain(word).split(" / ")))

    def in_order(self, word: str) -> bool:
        at = [(word.lower() if "[" in part else self.plain(word)).find(part) for part in self.todo[0][1]]
        return at == sorted(at)

    def hears(self, frame: Mapping, word: str, theirs: bool) -> None:
        """What has been said for this side, by the line or not."""
        if self.due(frame, theirs) and self.fits(word):
            self.todo.pop(0)
            self.heard += 1

    def says(self, frame: Mapping, words: list[str], theirs: bool) -> int:
        """Which to say: the line's next, if it is time for it and there it is; else to pass, not to pay, an opponent as the target, or the first."""
        fitting = [i for i, word in enumerate(words) if self.fits(word)] if self.due(frame, theirs) else []
        # the first; of cards to choose, as few as were named: "any number of targets" was always as many as could be; of
        # triggers to order, in the order they were named; and of several alike, the plainest, that nothing is aimed at or done to yet
        at = min(fitting, key=lambda i: (bool(frame.get("ordered")) and not self.in_order(words[i]), 0 if frame.get("groups") else words[i].count(" / "),
                                         sum(map(len, re.findall(r"\[.*?\]", words[i])))), default=None)
        if at is None and frame["decision"] == "choose_action":
            at = next(i for i, word in enumerate(words) if word.startswith("Pass"))
        return at if at is not None else next((i for i, word in enumerate(words) if word == "Don't pay" or re.search(r"^(?!.* / ).*(?<!\(you\)), -?\d+ life$", word)), 0)


class Line:
    """A line of a design with what the opponent does in it: "play" and "they"."""

    proved = True  # taken to be right until it is refuted, as a strategy found before is

    def __init__(self, line: Mapping, names: list[str]) -> None:
        self.side = {True: Script(line["play"], names), False: Script(line.get("they") or [], names)}

    def hears(self, frame: Mapping, word: str, mine: bool) -> None:
        self.side[mine].hears(frame, word, not self.side[not mine].todo)

    def says(self, frame: Mapping, words: list[str], mine: bool = True) -> int:
        return self.side[mine].says(frame, words, not self.side[not mine].todo)

    def speaks(self, frame: Mapping, mine: bool = True) -> bool:
        return self.side[mine].due(frame, not self.side[not mine].todo)

    def fit(self, frame: Mapping) -> tuple[int, bool]:
        """How well it goes with what has been said so far, and whether it has something to say now."""
        return sum(s.heard for s in self.side.values()), self.speaks(frame)


def rehearsed(worker: ForgeWorker, design: Mapping, line: Mapping | None = None) -> Rehearsal:
    """Plays one line out: a design's "play" against an opponent who does nothing, or one of its "answers", {"they": [...],
    "play": [...]}, against one who does what "they" says. Each item is part of an option's text, "+" between the parts where
    several things are chosen at once; "opponent" ("opponent 2" for the second) and "me" are the players as targets. Before an
    item, "then" waits until the stack is empty, "in answer" until something is on it, "to theirs" until they have done all that
    "they" says, "after blocks", "after combat" and "in their turn" for those moments. "only Bear Cub + Giant Spider attack": of the
    creatures that can attack, those; without "attack", of the cards that can be chosen. "still a land. [Land" is the Mutavault that
    is no creature yet, as the option tells it from the others, and "untapped Angel Token" one that is not tapped; "none" chooses
    nothing where that can be. What no item speaks of is passed, not paid, or answered with the first there is.

    A designer mostly knows the line, and a search that has to stumble on seven plays in a row does not get there (2026-12-24)."""
    line = Line(line or design, design["position"]["names"])
    words: list[str] = []
    told: list[str] = []
    way: list[dict] = []
    search = Unopposed(worker, design["position"], 0, max_runs=2, max_seconds=30, replies=100_000)  # all there is to choose from, since a line says which

    def answer(frame: dict) -> dict:
        asked, mine = Sorted(frame), frame["seat"] == 0
        try:
            ways = Search.choices(search, frame, mine)
        except TooWide:
            ways = search.choices(frame, mine)
        says = [said(frame, w) for w in ways]
        at = line.says(frame, says, mine)
        if not mine and not (line.speaks(frame, False) and line.side[False].fits(says[at])):
            quiet = search.choices(frame, False)[0]
            at = next((i for i, w in enumerate(ways) if w == quiet), len(ways) - 1)
        line.hears(frame, says[at], mine)
        if mine:
            words.append(says[at])
        if len(ways) > 1:
            offered = "; ".join(dict.fromkeys(o["label"][:110] for o in frame.get("options") or []))[:2400]
            told.append(f"{'' if mine else 'THEY, '}{frame.get('phase', '')}, {frame.get('title') or frame['decision']}: {says[at]} (of: {offered})")
        way.append(asked.kept(ways[at]))
        return ways[at]

    result = search.play(answer, answer)
    left = line.side[True].todo or line.side[False].todo
    return Rehearsal(bool(result["won"]), words, [*told, f"ended: {result.get('error') or result['ended']}"], " + ".join(left[0][1]) if left else "", tuple(way))
