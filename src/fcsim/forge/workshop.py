"""The long runs that fill the suite: composing puzzles theme by theme, proving published ones, and gathering what they find.

`compose_many` and `prove_published` write a journal, a line a position tried, and go on from it when started again.
`gather` proves every candidate again on the build of today, and with other shuffles.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import subprocess
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import NamedTuple

from fcsim.cards import CardDatabase
from fcsim.forge import themes
from fcsim.forge.compose import BASICS, COMMANDERS, FILLER, OPPONENTS, Draft, admit, alike, compose, identities, measure, shortest
from fcsim.forge.puzzles import _in_parallel, read_journal
from fcsim.forge.runtime import ForgeWorker, forge_dir, pinned_build
from fcsim.forge.solve import OutOfBudget, Search, Sorted, TooWide, Unopposed, along, check_book, said, scouted

ALIKE = 0.6  # two puzzles with more than this of their played cards in common are one puzzle twice
LIMIT_GB = 5.0


def _end_if_it_grows(limit_gb: float = LIMIT_GB) -> None:
    """Ends this program should it grow past what it has any use for: twice a bug here has taken the machine's memory."""

    def watch() -> None:
        while True:
            kb = int(subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True, check=False).stdout or 0)
            if kb > limit_gb * 2**20:
                print(f"STOPPED: {kb / 2**20:.1f} GB in use. The same command goes on from here.", flush=True)
                os._exit(9)
            time.sleep(3)

    threading.Thread(target=watch, daemon=True).start()


def _say(text: str) -> None:
    print(text, flush=True)  # these runs are watched through a file


# --- Composing ------------------------------------------------------------------------------------


def compose_many(journal: Path, *, hours: float, minutes: float = 5.0, workers: int = 3, tag: str = "r", only: Iterable[str] = (),
                 echo: Callable[[str], None] = _say) -> None:
    """Composes for `hours`, a theme after the other, `minutes` on each; `tag` names the seeds, so another one gives others."""
    _end_if_it_grows()
    stock, junk, known = themes.stocked(CardDatabase(), forge_dir())
    wanted = [t for t in stock if not only or any(o in t.name for o in only)]

    def work(worker: ForgeWorker, job: tuple[themes.Theme, str]) -> dict:
        theme, seed = job
        made, why = compose(worker, theme, seed, known, junk, minutes=minutes)
        said = f"{made['measure']['score']:.0f}, {why}" if made else f"no: {why}"
        return {"theme": theme.name, "seed": seed, "why": why, "result": f"{theme.name} {seed}: {said}"} | ({"puzzle": made} if made else {})

    jobs = [(f"{t.name} {tag}{n}", (t, f"{tag}{n}")) for n in range(500) for t in wanted]
    _in_parallel(jobs, journal, work, workers=workers, echo=echo, hours=hours)


# --- Published ------------------------------------------------------------------------------------


def read_published(path: Path) -> tuple[dict, dict]:
    """One of the puzzles that come with Forge: what its file says about it, and its position."""
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r", "")
    head, state = text.split("[state]", 1)
    about = {k: v.strip() for k, v in re.findall(r"^(\w+):(.*)$", head, re.MULTILINE)}
    board: list[str] = []
    for line in map(str.strip, state.splitlines()):
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = re.sub(r"^ai", "p1", re.sub(r"^human", "p0", key.lower()))
        if key == "activeplayer":
            value = {"human": "p0", "ai": "p1"}.get(value.strip().lower(), value)
        board.append(f"{key}={value}")
    for key, value in (("activephase", "MAIN1"), ("activeplayer", "p0")):
        if not any(line.startswith(key) for line in board):
            board.insert(0, f"{key}={value}")
    for seat in (0, 1):  # "assume any card you could draw is irrelevant": with too few there, whoever draws would lose (six of five for PS_HOB2)
        library = f"p{seat}library"
        empty = not any(line.startswith(library) and line.split("=", 1)[1] for line in board)
        if empty and not (seat == 0 and re.search(r"(zero|no) (more )?cards (left )?in your library", about.get("Description", ""), re.IGNORECASE)):
            board = [line for line in board if not line.startswith(library)] + [f"{library}=" + ";".join(FILLER * 4)]
    return about, seated(board)


def published_design(name: str) -> dict:
    """One of the puzzles that come with Forge, in the form `read_designs` gives."""
    about, position = read_published(forge_dir() / "forge-gui/res/puzzle" / f"{name}.pzl")
    zones = {key: value for key, value in (line.split("=", 1) for line in position["board"])}
    me, them = ({zone: value.split(";") for zone in ZONES if (value := zones.get(f"p{seat}{zone}"))} | {"life": int(zones.get(f"p{seat}life", 20))} for seat in (0, 1))
    return {"name": name, "idea": about.get("Description", ""), "url": about.get("URL", ""), "me": me, "them": them, "position": position}


def seated(board: list[str], names: list[str] | None = None) -> dict:
    """A published board as a table of ours: each side with a commander's name, and that commander in the command zone, too dear
    to cast, as in composed puzzles. The players were "You" and "Opponent", which reads oddly in a prompt. `names`: the commanders
    of the table this one is made from, or else a strategy for it says nothing that is said here. A table of ours starts at 40
    life and what was published at 20, which is said where a card counts from it (Torgaar, Famine Incarnate)."""
    database = CardDatabase()
    named = {card.split("|")[0] for line in board if re.match(rf"p\d({'|'.join(ZONES)})=", line) for card in line.split("=", 1)[1].split(";")}
    from_twenty = any((card := database.find(name)) and "starting life total" in card.text for name in named)
    cards = [card.split("|")[0] for line in board if re.match(r"p0(hand|battlefield|graveyard|library|exile)=", line) for card in line.split("=", 1)[1].split(";")]
    colors = frozenset().union(*identities(database, sorted(set(cards) - set(FILLER))).values())
    mine = COMMANDERS[min((c for c in COMMANDERS if colors <= set(c)), key=len)]
    others = max(int(m[1]) for line in board if (m := re.match(r"p(\d)life=", line)))
    first = sum(map(ord, "".join(board)))
    names = names or [mine, *(OPPONENTS[(first + n) % len(OPPONENTS)] for n in range(others))]
    copies = []
    for n, (seat, inplay) in ((n, m.groups()) for n, line in enumerate(board) if (m := re.match(r"p(\d)battlefield=(.+)", line))):
        each = [(card[:2].lower() == "t:", card, re.search(r"\|CopyOf:([^|]+)", card)) for card in inplay.split(";")]
        copies += [{"player": int(seat), "token": token, "place": sum(t == token for t, _, _ in each[:i]), "of": of[1]} for i, (token, _, of) in enumerate(each) if of]
        board = [*board[:n], f"p{seat}battlefield=" + ";".join(card.replace(of[0], "") if of else card for _, card, of in each), *board[n + 1:]]
    return {"names": [n.split(",")[0] for n in names], "round": 6, "board": board + [f"p{seat}command={n}|IsCommander" for seat, n in enumerate(names)], "copies": copies,
            "commander_damage": [], "commander_casts": [{"owner": seat, "commander": n, "n": 4} for seat, n in enumerate(names)]} | ({"starting_life": 20} if from_twenty else {})


def prove_published(journal: Path, names: Iterable[str] = (), *, max_seconds: float = 240.0, workers: int = 3, echo: Callable[[str], None] = _say) -> None:
    """Solves the one-turn wins among the puzzles that come with Forge, which are published without their solutions: by search
    alone, one in five in four minutes. `names`: these, in this order."""
    _end_if_it_grows()
    files = []
    for path in sorted((forge_dir() / "forge-gui/res/puzzle").glob("*.pzl")):
        about, _ = read_published(path)
        if about.get("Goal") == "Win" and about.get("Turns") == "1" and "HumanControl" not in about:
            files.append(path)
    random.Random(11).shuffle(files)
    if names:
        files = [path for name in names for path in files if path.stem == name]

    def work(worker: ForgeWorker, path: Path) -> dict:
        about, position = read_published(path)
        search = Search(worker, position, 0, max_seconds=max_seconds)
        row: dict = {"name": path.stem, "difficulty": about.get("Difficulty", ""), "description": about.get("Description", ""), "url": about.get("URL", ""), "won": None}
        try:
            row["won"] = scouted(search, max_seconds / 4) is not False and search.solve()
            if row["won"]:
                book = search.book()
                row["checked"] = check_book(worker, position, 0, book)
                if row["checked"][0]:
                    row |= {"book": book, "position": position}
        except (TooWide, OutOfBudget) as exc:
            row["why"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        return row | {"result": f"{path.stem} {row['difficulty']}: {row['won']} {row.get('why', '')} ({search.runs} games)"}

    _in_parallel([(path.stem, path) for path in files], journal, work, workers=workers, echo=echo)


# --- Designed -------------------------------------------------------------------------------------

ZONES = ("battlefield", "hand", "graveyard", "library", "exile")


def sides(design: Mapping) -> list[dict]:
    """The player to move, and the opponents: "them" is a list where there is more than one."""
    return [design["me"], *(design["them"] if isinstance(design["them"], list) else [design["them"]])]


def read_designs(path: Path) -> list[dict]:
    """Positions thought up by a person or a model: a JSON list of {"name", "idea", "me", "them"}, "them" a list where there is
    more than one opponent. Each side has its "life", its zones as lists of cards (as in Forge's state files: "Bear Cub|Tapped",
    "Walking Ballista|Counters:P1P1=2"; "Clone|CopyOf:Bear Cub", or any token with it, is a copy), "poison", "mana" that floats as it begins ("G G G"),
    "stack", what of its own is on the stack as it begins: a card that is cast, or "Grimoire of the Dead:2" for its second ability,
    and "empty_library": true where it has no card to draw: a library that is not given is filled.

    "play": the winning line, and "answers": what wins against other defences, as `rehearsed` reads them. "loose": "play" is
    only where to look first. "tap_by_hand": the win needs lands tapped for mana that floats, which a search otherwise does
    not try. "phase": "MAIN2" where combat is over, "UPKEEP" where that step only begins, "COMBAT_DECLARE_ATTACKERS" where the
    cards with "|Attacking" have just been declared to attack. "turns": how many of its own turns the player to move has, where
    that is more than this one. "goal": "survive" where it has to live to its next turn instead. "turn": "theirs" where it is
    the opponent's: "opening" is what the opponent does before it passes, each a part of the label to choose ("Cast Distress",
    then its target; "me" is the player to move). "starting_life": where a card counts from it and it was not 20. "commanders": those of the position it is made from, where a strategy for
    that one is to be followed."""
    designs = json.loads(path.read_text(encoding="utf-8"))
    for design in designs:
        theirs = design.get("turn") == "theirs"
        phase = design.get("phase", "MAIN1")
        begins = ["turn=2", "activephase=UNTAP", "activephaseadvance=UPKEEP"] if phase == "UPKEEP" else [f"activephase={phase}"]  # turn 1 has no draw
        board = [f"activeplayer=p{int(theirs)}", *begins]
        for seat, side in enumerate(sides(design)):
            board.append(f"p{seat}life={side.get('life', 20)}")
            if side.get("poison"):
                board.append(f"p{seat}counters=POISON={side['poison']}")
            if side.get("mana"):
                board.append(f"p{seat}manapool={side['mana']}")
            if side.get("stack"):
                board.append(f"p{seat}putonstack={';'.join(side['stack'])}")
            for zone in ZONES:
                cards = side.get(zone) or (FILLER * (seat + 1) if zone == "library" and not side.get("empty_library") else [])
                board.append(f"p{seat}{zone}={';'.join(cards)}")
        design["position"] = seated(board, design.get("commanders")) | {key: design[key] for key in ("tap_by_hand", "turns", "goal", "starting_life") if design.get(key)}
        if theirs:
            players = dict(zip(("me", "opponent", "opponent 2", "opponent 3"), design["position"]["names"]))
            design["position"]["opening"] = [" + ".join(players.get(part, part) for part in item.split(" + ")) for item in design.get("opening", ())]
    return designs


def unknown_cards(design: Mapping, database: CardDatabase, known: frozenset[str]) -> list[str]:
    """What it names that is no card legal in Commander, or none that Forge can play."""
    wrong = []
    for side in sides(design):
        for name in dict.fromkeys(name for zone in ZONES for c in side.get(zone) or [] for name in (c.split("|")[0], *re.findall(r"\|CopyOf:([^|]+)", c))):
            card = None if name.startswith(("t:", "T:")) else database.find(name)
            if not name.startswith(("t:", "T:")) and (card is None or card.legality != "legal" or card.front.name not in known):
                wrong.append(name)
    return wrong


def hinted(design: Mapping) -> frozenset[str]:
    """The cards its designer says win it: its "line", or those of the position named after the words "winning line"."""
    if design.get("line"):
        return frozenset(design["line"])
    told = re.split(r"winning line", design.get("idea") or "", flags=re.IGNORECASE)[-1]
    return frozenset(name for side in sides(design) for zone in ZONES for c in side.get(zone) or () if (name := c.split("|")[0]) in told and name not in FILLER)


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
        """"untapped Angel Token" is one of several that is not "[tapped]"."""
        if part.startswith("untapped "):
            return "[tapped]" not in word and self.has(word, part.removeprefix("untapped "))
        return part in (word.lower() if "[" in part else self.plain(word))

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
    search = Unopposed(worker, design["position"], 0, max_runs=2, max_seconds=30)
    search.replies = 100_000  # all there is to choose from, since a line says which

    def answer(frame: dict) -> dict:
        asked, mine = Sorted(frame), frame["seat"] == 0
        try:
            ways = Search._ways(search, frame, mine)
        except TooWide:
            ways = search._ways(frame, mine)
        says = [said(frame, w) for w in ways]
        at = line.says(frame, says, mine)
        if not mine and not (line.speaks(frame, False) and line.side[False].fits(says[at])):
            quiet = search._ways(frame, False)[0]
            at = next((i for i, w in enumerate(ways) if w == quiet), len(ways) - 1)
        line.hears(frame, says[at], mine)
        if mine:
            words.append(says[at])
        if len(ways) > 1:
            told.append(("" if mine else "THEY, ") + f"{frame.get('phase', '')}, {frame.get('title') or frame['decision']}: {says[at]}" + f" (of: {'; '.join(dict.fromkeys(o['label'][:110] for o in frame.get('options') or []))[:2400]})")
        way.append(asked.kept(ways[at]))
        return ways[at]

    result = search.play(answer, answer)
    left = line.side[True].todo or line.side[False].todo
    return Rehearsal(bool(result["won"]), words, [*told, f"ended: {result.get('error') or result['ended']}"], " + ".join(left[0][1]) if left else "", tuple(way))


def proved(worker: ForgeWorker, design: Mapping, seconds: float) -> tuple[Search | None, str]:
    """A won search of a design, or why there is none. First with few plays, as many as its line has and one or two more: that
    leaves most of what there is to try out, and a win is a win."""
    end = time.monotonic() + seconds
    hints = hinted(design)
    own = {c.split("|")[0] for zone in ZONES for c in design["me"].get(zone) or ()}
    few = max(2, len(hints & own))
    why = ""
    lines: list[Rehearsal] = []
    if design.get("play"):
        lines = [rehearsed(worker, design), *(rehearsed(worker, design, line) for line in design.get("answers") or [])]
        if not lines[0].won and not design.get("loose"):
            return None, "the line given does not win even if the opponent does nothing" + (f" (never offered: {lines[0].missed!r})" if lines[0].missed else "") + ": " + " | ".join(lines[0].told[-6:])
        few = max(sum(word.startswith(("Cast", "Activate", "Play")) for word in line.words) for line in lines)
    for plays, share in ((few, 0.35), (few + 2, 0.6), (None, 1.0)):
        search = Search(worker, design["position"], 0, max_seconds=(end - time.monotonic()) * share)
        search.hints, search.plays = hints, plays
        search.steered([{"say": word} for line in lines for word in line.words])
        try:
            search.lines = [partial(Line, line, design["position"]["names"]) for line in (design, *(design.get("answers") or [])) if line.get("play")]
            for line in lines:
                if line.won:
                    search.shown(line.way)
            if plays == few and not lines and scouted(search, seconds / 8) is False:
                return None, "not won even if the opponent does nothing"
            if search.solve():
                return search, ""
            if plays is None:
                doubt = ", as far as they were followed" if search.nodes[search.root].doubt else ""
                return None, f"the opponent can stop every line{doubt}: {' > '.join(search.refuted())}"
        except (TooWide, OutOfBudget) as exc:
            why = f"not settled, {type(exc).__name__} {exc}"
        finally:
            if search.strays:
                design["strays"] = design.get("strays", 0) + len(search.strays)  # goes into the journal
    return None, why


def verdicts(journal: Path) -> dict[str, dict]:
    """The row that counts for each design: the last that settled it, or the last there is. Tried again with less time, a design
    that had been won read "not settled" (2026-12-23)."""
    found: dict[str, dict] = {}
    for row in read_journal(journal):
        key = re.sub(r", \d+s$", "", row["key"])  # tried again, it has the time it was given after it
        if key not in found or _settled(row) or not _settled(found[key]):
            found[key] = row
    return found


def _settled(row: Mapping) -> bool:
    return "name" in row and "not settled" not in row["result"]


def prove_designed(files: list[Path], journal: Path, *, max_seconds: float = 60.0, workers: int = 1, hours: float | None = None, echo: Callable[[str], None] = _say) -> None:
    """Says of each design whether it is won against every defence, by which strategy and how hard it is, or what is wrong.
    One that was not settled is tried again where there is more time than there was."""
    _end_if_it_grows()
    database, known = CardDatabase(), themes.playable(forge_dir())
    jobs = []
    before = verdicts(journal)
    for path in files:
        for design in read_designs(path):
            design["by"] = path.stem
            key = f"{path.stem}/{design['name']} {hashlib.sha1(json.dumps(design['position']).encode()).hexdigest()[:6]}"
            if (row := before.get(key)) and not _settled(row) and row.get("allowed", 0) < max_seconds:  # an error, or too little time
                key += f", {max_seconds:.0f}s"  # there is more time for it now
            jobs.append((key, design))

    def work(worker: ForgeWorker, design: dict) -> dict:
        row = {k: design.get(k) for k in ("name", "by", "idea", "position")} | {"design": design, "allowed": max_seconds}
        wrong = unknown_cards(design, database, known)
        if wrong:
            return row | {"result": f"{design['name']}: no such card: {', '.join(wrong)}"}
        search, why = proved(worker, design, max_seconds)
        if search is None:
            return row | {"result": f"{design['name']}: {why}"}
        try:
            search = shortest(worker, design["position"], "win", max_seconds, search.book())
            search.deadline = time.monotonic() + max_seconds
            found = measure(search, None)
        except (TooWide, OutOfBudget) as exc:
            return row | {"book": search.book(), "result": f"{design['name']}: won, but not measured, {type(exc).__name__} {exc}"}
        void: set[str] = set()
        sure = check_book(worker, design["position"], 0, found.book, taken_back=void)
        told = found.told()
        if not sure[0]:
            return row | {"result": f"{design['name']}: the strategy fails, {sure[1]}"}
        return row | {"book": found.book, "checked": sure[1:], "taken_back": sorted(void)[:40], "measure": told,
                      "result": f"{design['name']}: {told['score']:.0f}, won; {told['trapped']} traps, {told['losing']} of {told['decisions']} choices can lose it, {told['forks']} forks, {told['plays']} plays"}

    _in_parallel(jobs, journal, work, workers=workers, echo=echo, hours=hours)


def as_draft(design: Mapping, kind: themes.Theme, colors: Mapping[str, frozenset[str]]) -> Draft:
    """A design as what the composer changes: its basic lands as a pattern of colours, all else of it kept."""
    letters = {name: letter for letter, name in BASICS.items()}
    mine = {zone: list(design["me"].get(zone) or []) for zone in ZONES}
    theirs = {zone: list(design["them"].get(zone) or []) for zone in ZONES if zone != "library"}
    pattern = "".join(letters[c] for c in mine["battlefield"] if c in letters)
    mine["battlefield"] = [c for c in mine["battlefield"] if c not in letters]
    own = [c for zone in ("hand", "battlefield") for c in mine[zone]]
    fixed = frozenset(c for side in (mine, theirs) for cards in side.values() for c in cards)
    names = [c["commander"] for c in design["position"]["commander_casts"]]
    return Draft(replace(kind, name=design["name"], mine=(("hand", 0, 0, tuple(own)), *kind.mine)), pattern or "W", names[0], mine, [theirs],
                 [design["me"].get("life", 20), design["them"].get("life", 20)], len(pattern), names, 6, poison=design["them"].get("poison", 0), fixed=fixed)


def sharpen(designed: Path, journal: Path, *, minutes: float = 8.0, times: int = 2, workers: int = 1, hours: float | None = None, only: Iterable[str] = (), echo: Callable[[str], None] = _say) -> None:
    """Makes the designs harder that were won, or not won as they stood: decoys, answers, a land or some life more or less."""
    _end_if_it_grows()
    (kind,), junk, colors = themes.stocked(CardDatabase(), forge_dir(), [themes.DESIGNED])
    rows = [r | {"key": key} for key, r in verdicts(designed).items() if "no such card" not in r["result"] and r.get("design") and (not only or any(o in key for o in only))]

    def work(worker: ForgeWorker, job: tuple[dict, str]) -> dict:
        design, seed = job
        draft = as_draft(design, kind, colors)
        made, why = compose(worker, draft.theme, seed, colors, junk, minutes=minutes, design=draft)
        said = f"{made['measure']['score']:.0f}, {why}" if made else f"no: {why}"
        return {"theme": design["name"], "seed": seed, "why": why, "result": f"{design['name']} {seed}: {said}"} | ({"puzzle": made} if made else {})

    _in_parallel([(f"{r['key']} s{n}", (r["design"], f"s{n}")) for n in range(times) for r in rows], journal, work, workers=workers, echo=echo, hours=hours)


# --- Gathering ------------------------------------------------------------------------------------


def proved_again(worker: ForgeWorker, row: Mapping, seconds: float = 150) -> tuple[dict | None, str]:
    """The proof of a position proved before, perhaps on an older build: tried first as it is, then found again along its lines,
    then from the beginning."""
    position = row["position"]
    sure, *checked = check_book(worker, position, 0, row["book"])
    if sure:
        return {"book": row["book"], "measure": row.get("measure") or {}, "checked": checked}, ""
    try:
        search, why = along(worker, position, row["book"], seconds)
        if search is None:
            return None, why
        search.deadline = time.monotonic() + 60
        found = measure(search, None)
    except (TooWide, OutOfBudget) as exc:
        return None, f"{type(exc).__name__} {exc}"
    sure, *checked = check_book(worker, position, 0, found.book)
    return ({"book": found.book, "measure": found.told(), "checked": checked}, "") if sure else (None, f"the strategy fails: {checked[0]}")


def commander_of(position: Mapping) -> str:
    """The solver's commander: one that was cast, or one that has not left the command zone."""
    return next((c["commander"] for c in position["commander_casts"] if c["owner"] == 0), None) \
        or next(line for line in position["board"] if line.startswith("p0command=")).split("=")[1].split("|")[0]


def gather(candidates: Iterable[Mapping], out: Path, *, workers: int = 3, echo: Callable[[str], None] = _say) -> list[dict]:
    """The suite, out of {"key", "name", "position", "book", "source"}, with "other_draws" where there are any: each proved again
    on the build of today and with other shuffles (`out`/admitted.jsonl). Whatever people published stays. A generated one stays
    if what it plays is not mostly what one already there plays, so they are to come in order, the best first."""
    _end_if_it_grows()
    build = pinned_build().name

    def look(worker: ForgeWorker, row: Mapping) -> dict:
        proof, why = proved_again(worker, row)
        puzzle = None
        if proof:
            puzzle, why = admit(worker, {"theme": row["name"], "commander": commander_of(row["position"]), "position": row["position"], "source": row["source"], "other_draws": row.get("other_draws")} | proof)
        return {"result": f"{row['key']}: {why}"} | ({"puzzle": puzzle} if puzzle else {})

    rows = {f"{row['key']} {hashlib.sha1(json.dumps([row['position'], row['book']]).encode()).hexdigest()[:6]} on {build}": row for row in candidates}
    _in_parallel(list(rows.items()), out / "admitted.jsonl", look, workers=workers, echo=echo)
    held = {row["key"]: row["puzzle"] for row in read_journal(out / "admitted.jsonl") if "puzzle" in row}
    puzzles = [held[key] for key in rows if key in held]
    chosen = [p for p in puzzles if "published" in p["source"]]
    for puzzle in puzzles:
        if "published" not in puzzle["source"] and all(alike(puzzle, other) <= ALIKE for other in chosen):
            chosen.append(puzzle)
    return chosen


def write_suite(chosen: list[dict], library: Path) -> None:
    """Puts these puzzles into the library in the place of those there."""
    library.mkdir(exist_ok=True)
    for path in library.glob("*.json"):
        path.unlink()
    for puzzle in chosen:
        (library / f"{puzzle['id']}.json").write_text(json.dumps(puzzle, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
