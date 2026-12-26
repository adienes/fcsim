"""Proving positions that somebody made: the puzzles that come with Forge, and designs written down for it."""

from __future__ import annotations

import hashlib
import json
import random
import time
from collections.abc import Callable, Iterable, Mapping
from functools import partial
from pathlib import Path

from ...cards import CardDatabase
from ..engine.install import forge_dir
from ..engine.worker import ForgeWorker
from . import themes
from .answers import TooWide
from .book import check_book
from .compose import shortest
from .measure import measure
from .position import ZONES, hinted, read_designs, read_published, unknown_cards
from .runs import end_if_it_grows, in_parallel, say, settled, verdicts
from .script import Line, Rehearsal, rehearsed
from .search import OutOfBudget, Search, scouted


def prove_published(journal: Path, names: Iterable[str] = (), *, max_seconds: float = 240.0, workers: int = 3, echo: Callable[[str], None] = say) -> None:
    """Solves the one-turn wins among the puzzles that come with Forge, which are published without their solutions: by search
    alone, one in five in four minutes. `names`: these, in this order."""
    end_if_it_grows()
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

    in_parallel([(path.stem, path) for path in files], journal, work, workers=workers, echo=echo)


def proved(worker: ForgeWorker, design: Mapping, seconds: float) -> tuple[Search | None, str]:
    """A won search of a design, or why there is none. First with few plays, as many as its line has and one or two more: that
    leaves most of what there is to try out, and a win is a win."""
    end = time.monotonic() + seconds
    hints = hinted(design)
    own = {c.split("|")[0] for zone in ZONES for c in design["me"].get(zone) or ()}
    few = max(2, len(hints & own))
    why = ""
    lines: list[Rehearsal] = []
    known = [partial(Line, line, design["position"]["names"]) for line in (design, *(design.get("answers") or [])) if line.get("play")]
    if design.get("play"):
        lines = [rehearsed(worker, design), *(rehearsed(worker, design, line) for line in design.get("answers") or [])]
        if not lines[0].won and not design.get("loose"):
            return None, "the line given does not win even if the opponent does nothing" + (f" (never offered: {lines[0].missed!r})" if lines[0].missed else "") + ": " + " | ".join(lines[0].told[-6:])
        few = max(sum(word.startswith(("Cast", "Activate", "Play")) for word in line.words) for line in lines)
    for plays, share in ((few, 0.35), (few + 2, 0.6), (None, 1.0)):
        search = Search(worker, design["position"], 0, max_seconds=(end - time.monotonic()) * share, hints=hints, plays=plays, lines=known)
        search.try_first(word for line in lines for word in line.words)
        try:
            for line in lines:
                if line.won:
                    search.shown(line.way)
            if plays == few and not lines and scouted(search, seconds / 8) is False:
                return None, "not won even if the opponent does nothing"
            if search.solve():
                return search, ""
            if plays is None:
                doubt = ", as far as they were followed" if search.tree.nodes[search.tree.root].doubt else ""
                return None, f"the opponent can stop every line{doubt}: {' > '.join(search.tree.refuted())}"
        except (TooWide, OutOfBudget) as exc:
            why = f"not settled, {type(exc).__name__} {exc}"
        finally:
            if search.strays:
                design["strays"] = design.get("strays", 0) + len(search.strays)  # goes into the journal
    return None, why


def prove_designed(files: list[Path], journal: Path, *, max_seconds: float = 60.0, workers: int = 1, hours: float | None = None, echo: Callable[[str], None] = say) -> None:
    """Says of each design whether it is won against every defence, by which strategy and how hard it is, or what is wrong.
    One that was not settled is tried again where there is more time than there was."""
    end_if_it_grows()
    database, known = CardDatabase(), themes.playable(forge_dir())
    jobs = []
    before = verdicts(journal)
    for path in files:
        for design in read_designs(path):
            design["by"] = path.stem
            key = f"{path.stem}/{design['name']} {hashlib.sha1(json.dumps(design['position']).encode()).hexdigest()[:6]}"
            if (row := before.get(key)) and not settled(row) and row.get("allowed", 0) < max_seconds:  # an error, or too little time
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
            search = shortest(worker, design["position"], max_seconds, search.book())
            search.allow(max_seconds)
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

    in_parallel(jobs, journal, work, workers=workers, echo=echo, hours=hours)
