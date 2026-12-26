"""Puzzles made to a theme: a position is drawn from the theme's pools, turned up until its win only just exists, solved
against every defence (`search`), and kept if most ways to play it lose.

Drawing at random and keeping what the search says is won gives positions nobody has published and no one designed a hint
into. Turning one number up (the opponent's life, say) to the last value that is still won leaves one way through, or few.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from ...cards import CardDatabase
from ..engine.install import ForgeError, forge_dir
from ..engine.worker import ForgeWorker
from . import themes
from .answers import TooWide
from .book import check_book, own_words
from .measure import Measure, measure, on_theme
from .position import COMMANDERS, FILLER, OPPONENTS, ZONES
from .runs import end_if_it_grows, in_parallel, say, verdicts
from .search import OutOfBudget, Search, Unopposed, fewest_plays
from .themes import Theme

BASICS = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}
COMBATS = 250  # ways to block; a board with more is another kind of puzzle
TIGHTER = {"life": 1, "library": 1, "poison": -1, "lands": -1, "my life": -1}  # the way a theme's number is turned to make winning harder
PATIENCE = 30  # changes without a harder puzzle, and a draft is left
WORTH_KEEPING = 30  # the score below which a composed puzzle is not written down


@dataclass
class Draft:
    """A position being made: each side's cards by zone, and the number that is turned."""

    theme: Theme
    colors: str
    commander: str
    mine: dict[str, list[str]]
    theirs: list[dict[str, list[str]]]
    life: list[int]  # mine first
    lands: int
    names: list[str]
    round: int
    poison: int = 0
    their_library: int = 12
    extra: dict = field(default_factory=dict)
    fixed: frozenset[str] = frozenset()  # what it is made of and does not lose

    def key(self) -> frozenset[str]:
        """The cards the puzzle is about."""
        return self.theme.about

    def turned(self, value: int) -> Draft:
        """This draft with its theme's number at `value`."""
        what = self.theme.tight
        value = max(1 if what != "poison" else 0, value)
        if what == "life":
            top = max(self.life[1:])
            return replace(self, life=[self.life[0], *(max(1, round(value * n / top)) for n in self.life[1:])])
        if what == "my life":
            return replace(self, life=[value, *self.life[1:]])
        return replace(self, **{{"poison": "poison", "library": "their_library", "lands": "lands"}[what]: value})

    @property
    def number(self) -> int:
        return {"life": max(self.life[1:]), "my life": self.life[0], "poison": self.poison, "library": self.their_library, "lands": self.lands}[self.theme.tight]

    def position(self) -> dict:
        survive = self.theme.goal == "survive"
        lines = [f"turn={self.round * (len(self.theirs) + 1) - 2}", f"activeplayer=p{1 if survive else 0}", "activephase=MAIN1"]
        basics = [BASICS[self.colors[i % len(self.colors)]] for i in range(self.lands)]
        for seat, side in enumerate((self.mine, *self.theirs)):
            zones = {z: list(cards) for z, cards in side.items()}
            if seat == 0:
                zones["battlefield"] = sorted(basics) + zones.get("battlefield", [])
                zones.setdefault("library", [])
                zones["library"] += ["Plains", "Island", "Swamp", "Mountain", "Forest"]
            else:
                zones["library"] = (FILLER * 12)[: self.their_library]
            lines.append(f"p{seat}life={self.life[seat]}")
            if seat and self.poison:
                lines.append(f"p{seat}counters=POISON={self.poison}")
            zones["command"] = [f"{self.names[seat]}|IsCommander"]
            lines += [f"p{seat}{zone}={';'.join(zones.get(zone, []))}" for zone in ("battlefield", "hand", "graveyard", "library", "exile", "command")]
        return {"names": [n.split(",")[0] for n in self.names], "round": self.round, "board": lines, "copies": [], "commander_damage": [],
                "commander_casts": [{"owner": seat, "commander": n, "n": 4} for seat, n in enumerate(self.names)]} | ({"goal": "survive"} if survive else {})


def draw(theme: Theme, rng: random.Random, identity: Mapping[str, frozenset[str]], junk: Sequence[str] = ()) -> Draft:
    """A position at random from a theme, its solver's cards all in one commander's colours."""
    core = rng.sample(theme.colors, 2)
    colors = "".join(c for c in "WUBRG" if c in {*core, *rng.sample("WUBRG", rng.choice((0, 1, 1, 2)))})
    mine: dict[str, list[str]] = {}
    used: set[str] = set()

    def pick(pool: Sequence[str], n: int, within: str) -> list[str]:
        got: list[str] = []
        for _ in range(400):  # thousands to choose from: drawing until one fits is quicker than sorting out all that do
            if len(got) == n:
                break
            c = rng.choice(pool)
            if c not in used and identity[c.split("|")[0]] <= set(within):
                got.append(c)
                used.add(c)
        return got

    for zone, lo, hi, pool in theme.mine:
        got = pick(pool, rng.randint(lo, hi), colors)
        if len(got) < lo:
            raise ValueError("no such cards in these colours")
        mine[zone] = mine.get(zone, []) + got
    for _ in range(rng.randint(1, 3)):  # to use, or to be misled by
        mine["hand"] = mine.get("hand", []) + pick(rng.choice([pool for zone, _, _, pool in theme.mine if zone != "battlefield"] or [junk]), 1, colors)
    foes = rng.sample(OPPONENTS, rng.randint(*theme.opponents))
    theirs = []
    for _ in foes:
        side: dict[str, list[str]] = {}
        own = "WUBRG"
        for zone, lo, hi, pool in theme.theirs:
            side[zone] = side.get(zone, []) + pick(pool, rng.randint(lo, hi), own)
        held = {c for card in side.get("hand", []) for c in identity.get(card.split("|")[0], ())} or set(theme.their_colors)
        lands = rng.randint(*theme.their_lands)
        side["battlefield"] = [BASICS[c] for c in (sorted(held) * lands)[:lands]] + side.get("battlefield", [])
        if rng.random() < 0.6:
            side["battlefield"] += [f"{c}|Tapped" for c in pick(junk, 1, own)]
        theirs.append(side)
    return Draft(theme, colors, COMMANDERS[colors], mine, theirs, [rng.randint(4, 24), *(rng.randint(5, 20) for _ in foes)], rng.randint(*theme.lands),
                 [COMMANDERS[colors], *foes], rng.randint(5, 10))


@dataclass
class Solved:
    """A draft that is won, with its solution and how hard it is."""

    draft: Draft
    position: dict
    search: Search
    measure: Measure


def shortest(worker: ForgeWorker, position: Mapping, seconds: float, book: list[dict] | None = None) -> Search:
    """A won search along the shortest win found in half the time, else along `book` or its own; raises where it is not won.

    A search's first win may be a long way round, and what there is to see on it is not what a player has to see."""
    _, quick = fewest_plays(worker, position, 0, up_to=4, max_seconds=seconds / 2, combats=COMBATS)
    search = Search(worker, position, 0, max_seconds=seconds, combats=COMBATS)
    search.try_first(own_words(quick.book() if quick else book or []))
    if not search.solve():
        raise ValueError("not won")
    return search


def won(worker: ForgeWorker, draft: Draft, seconds: float, like: Search | None = None) -> Search:
    """The won search of a draft; raises where it is not won, or not in the time. `like`: the search of a draft much like it,
    which knows what tends to win here."""
    search = Search(worker, draft.position(), 0, max_seconds=seconds, combats=COMBATS)
    if like:
        search.tree.learn_from(like.tree)
    if not search.solve():
        raise ValueError("not won")
    return search


def solved(worker: ForgeWorker, draft: Draft, seconds: float, like: Search | None = None) -> Solved:
    """The draft won, its number then turned as far as that stays so, and measured: what is left over is what makes a short
    cut. Raises where it is not won in `seconds`. The measure is a quick one."""
    if not Unopposed(worker, draft.position(), 0, max_seconds=0.7).solve():
        raise ValueError("not won")  # not even against no one
    search = won(worker, draft, seconds, like)
    way, step = TIGHTER[draft.theme.tight], 4 if like is None and draft.theme.tight in ("life", "library") else 1
    while step:
        tighter = draft.turned(draft.number + way * step)
        try:
            if tighter.number == draft.number:
                break
            draft, search = tighter, won(worker, tighter, 0.8, search)
        except (ValueError, KeyError, TooWide, OutOfBudget):
            step //= 2
    if not on_theme(search, draft.key()):
        raise ValueError("its own cards idle")
    search.allow(2.5)
    return Solved(draft, search.position, search, measure(search, draft.key(), most=10, looked=10, games=20))


def changed(draft: Draft, rng: random.Random, identity: Mapping[str, frozenset[str]]) -> Draft:
    """The draft with one thing different: a card more, less or another on either side, a land, or a point of the number."""
    theme = draft.theme
    mine = {z: list(c) for z, c in draft.mine.items()}
    theirs = [{z: list(c) for z, c in side.items()} for side in draft.theirs]
    used = {c for side in (mine, *theirs) for cards in side.values() for c in cards}
    what = rng.choice(("my card", "my card", "my card", "their card", "their card", "their card", "my land", "their land", "number"))
    lands, tapped = draft.lands, None
    if what in ("my card", "their card"):
        side, slots = (mine, theme.mine) if what == "my card" else (rng.choice(theirs), theme.theirs)
        zone, _, _, pool = rng.choice([slot for slot in slots if slot[2]])
        within = set(draft.colors) if what == "my card" else set("WUBRG")
        fits = [c for c in rng.sample(pool, min(60, len(pool))) if c not in used and identity[c.split("|")[0]] <= within]
        old = [c for c in side.get(zone, []) if c not in BASICS.values() and c not in draft.fixed]
        how = rng.choice(("add", "add", "swap", "swap", "drop"))
        if how != "add" and old:
            side[zone].remove(rng.choice(old))
        if how != "drop" and fits and len(side.get(zone, [])) < 7:
            side.setdefault(zone, []).append(rng.choice(fits))
    elif what == "my land":
        lands = max(1, min(9, lands + rng.choice((-1, 1))))
    elif what == "their land":
        side = rng.choice(theirs)
        basics = [c for c in side["battlefield"] if c in BASICS.values()]
        if basics and rng.random() < 0.4:
            side["battlefield"].remove(rng.choice(basics))
        else:
            tapped = [BASICS[c] for c in sorted({c for card in side.get("hand", []) for c in identity.get(card.split("|")[0], ())} or {theme.their_colors[0]})]
            side["battlefield"].insert(0, rng.choice(tapped))
    new = replace(draft, mine=mine, theirs=theirs, lands=lands)
    if what == "number":
        new = new.turned(draft.number + rng.choice((-2, -1, 1, 1, 2)))
    return new


def compose(worker: ForgeWorker, theme: Theme, seed: str, identity: Mapping[str, frozenset[str]], junk: Sequence[str] = (), *, seconds: float = 2.0, minutes: float = 3.0,
            enough: float = 44.0, design: Draft | None = None) -> tuple[dict | None, str]:
    """A puzzle of a theme, or why this seed gave none: a won draw, then changed for `minutes`, each change kept that leaves
    it won and no easier. With a `design` it is that one that is changed, in place of draws."""
    rng = random.Random(seed)
    end = time.monotonic() + minutes * 60
    lo, hi = theme.span
    draws = tries = kept = 0
    why = "no draw was won"
    best: Solved | None = None
    began = 0.0

    def a_draw() -> Draft | None:
        draft = draw(theme, rng, identity, junk)
        for _ in range(3):  # a number at which it is won against no one, at least
            draft = draft.turned(rng.randint(lo, hi))
            if Unopposed(worker, draft.position(), 0, max_seconds=0.5).solve():
                return draft
        return None

    def attempt(draft: Draft | None, limit: float, like: Search | None = None) -> Solved | None:
        nonlocal why
        try:
            return solved(worker, draft, limit, like) if draft else None
        except (ValueError, KeyError, TooWide, OutOfBudget) as exc:
            why = f"no draw was won: {str(exc)[:60]}"
        except ForgeError:
            worker.kill()
        return None

    if design:
        draws, seconds = 1, seconds * 3  # deeper than what is drawn
        while best is None and time.monotonic() < end:  # as designed, or against less life
            best = attempt(design, seconds * 4)
            if best is None and design.number == 1:
                return None, why.replace("no draw was won", "not won")
            design = design.turned(design.number * 2 // 3)
        began = best.measure.score if best else 0.0

    while time.monotonic() < end and (best is None or best.measure.score < enough):
        # some rough draws, then the best of them worked on until it gets no harder; then, if it is not hard, others
        for _ in range(0 if design else 12):
            if time.monotonic() > end:
                break
            draws += 1
            try:
                found = attempt(a_draw(), seconds / 2)
            except (ValueError, KeyError, TooWide, OutOfBudget):
                continue
            except ForgeError:
                worker.kill()
                continue
            if found and (best is None or found.measure.score > best.measure.score):
                best, began = found, found.measure.score
        if best is None:
            continue
        here, idle = best, 0
        while (idle < PATIENCE or design) and time.monotonic() < end and here.measure.score < enough:
            tries += 1
            draft = changed(here.draft, rng, identity)
            if rng.random() < 0.3:
                draft = changed(draft, rng, identity)
            other = attempt(draft, seconds, here.search)
            idle += 1
            if other and other.measure.score >= here.measure.score:
                if other.measure.score > here.measure.score:
                    kept, idle = kept + 1, 0
                here = other
        if here.measure.score > best.measure.score:
            best = here
        if best.measure.score >= WORTH_KEEPING:
            break
        best = None if time.monotonic() < end - minutes * 20 else best  # begin again with others while there is time to
    if best is None:
        return None, why
    if not best.measure.on_theme or best.measure.score < WORTH_KEEPING:
        return None, f"dull: {best.measure.score:.0f} after {tries} changes" + ("" if best.measure.on_theme else ", its own cards idle")
    try:  # by the shortest win there is, and with every answer looked into
        best.search = shortest(worker, best.position, 40, best.search.book())
        best.search.allow(60)
        best.measure = measure(best.search, best.draft.key())
    except (OutOfBudget, TooWide, ValueError) as exc:
        return None, f"not measured: {type(exc).__name__} {str(exc)[:60]}"
    if not best.measure.on_theme or best.measure.score < WORTH_KEEPING:
        return None, f"{best.measure.score:.0f} at a closer look, after {tries} changes"
    note = f"best of {draws} draws {began:.0f}, to {best.measure.score:.0f} in {kept} of {tries} changes"
    book = best.search.book()
    try:
        sure, how, games = check_book(worker, best.position, 0, book, most=1500, max_seconds=30)
    except OutOfBudget:
        return None, f"too deep to check ({note})"
    if not sure:
        return None, f"the book fails: {how[:160]} ({note})"
    return {"theme": theme.name, "seed": seed, "commander": best.draft.commander, "position": best.position, "book": book,
            "measure": best.measure.told(), "checked": [how, games]}, note


def compose_many(journal: Path, *, hours: float, minutes: float = 5.0, workers: int = 3, tag: str = "r", only: Iterable[str] = (),
                 echo: Callable[[str], None] = say) -> None:
    """Composes for `hours`, a theme after the other, `minutes` on each; `tag` names the seeds, so another one gives others."""
    end_if_it_grows()
    stock, junk, known = themes.stocked(CardDatabase(), forge_dir())
    wanted = [t for t in stock if not only or any(o in t.name for o in only)]

    def work(worker: ForgeWorker, job: tuple[themes.Theme, str]) -> dict:
        theme, seed = job
        made, why = compose(worker, theme, seed, known, junk, minutes=minutes)
        said = f"{made['measure']['score']:.0f}, {why}" if made else f"no: {why}"
        return {"theme": theme.name, "seed": seed, "why": why, "result": f"{theme.name} {seed}: {said}"} | ({"puzzle": made} if made else {})

    jobs = [(f"{t.name} {tag}{n}", (t, f"{tag}{n}")) for n in range(500) for t in wanted]
    in_parallel(jobs, journal, work, workers=workers, echo=echo, hours=hours)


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


def sharpen(designed: Path, journal: Path, *, minutes: float = 8.0, times: int = 2, workers: int = 1, hours: float | None = None, only: Iterable[str] = (), echo: Callable[[str], None] = say) -> None:
    """Makes the designs harder that were won, or not won as they stood: decoys, answers, a land or some life more or less."""
    end_if_it_grows()
    (kind,), junk, colors = themes.stocked(CardDatabase(), forge_dir(), [themes.DESIGNED])
    rows = [r | {"key": key} for key, r in verdicts(designed).items() if "no such card" not in r["result"] and r.get("design") and (not only or any(o in key for o in only))]

    def work(worker: ForgeWorker, job: tuple[dict, str]) -> dict:
        design, seed = job
        draft = as_draft(design, kind, colors)
        made, why = compose(worker, draft.theme, seed, colors, junk, minutes=minutes, design=draft)
        said = f"{made['measure']['score']:.0f}, {why}" if made else f"no: {why}"
        return {"theme": design["name"], "seed": seed, "why": why, "result": f"{design['name']} {seed}: {said}"} | ({"puzzle": made} if made else {})

    in_parallel([(f"{r['key']} s{n}", (r["design"], f"s{n}")) for n in range(times) for r in rows], journal, work, workers=workers, echo=echo, hours=hours)
