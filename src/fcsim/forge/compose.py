"""Puzzles made to a theme: a position is drawn from the theme's pools, turned up until its win only just exists, solved
against every defence (`solve`), and kept if most ways to play it lose.

Drawing at random and keeping what the search says is won gives positions nobody has published and no one designed a hint
into. Turning one number up (the opponent's life, say) to the last value that is still won leaves one way through, or few.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace

from fcsim.cards import CardDatabase
from fcsim.cards.database import CardsError
from fcsim.forge.runtime import ForgeError, ForgeWorker
from fcsim.forge.solve import OutOfBudget, Search, TooWide, Unopposed, adapted, check_book, fewest_plays, played_out
from fcsim.forge.themes import Theme

BASICS = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}
COMMANDERS = {  # by colour identity: someone the solver's cards could belong to, too dear to cast from the command zone and nothing to anyone there
    "UR": "Mizzix of the Izmagnus", "UB": "Lazav, Dimir Mastermind", "BR": "Rakdos, Lord of Riots", "WU": "Brago, King Eternal", "RG": "Xenagos, God of Revels",
    "WB": "Teysa Karlov", "BG": "Meren of Clan Nel Toth", "WG": "Trostani, Selesnya's Voice", "WR": "Winota, Joiner of Forces", "UG": "Kinnan, Bonder Prodigy",
    "UBR": "Kess, Dissident Mage", "WUR": "Narset, Enlightened Master", "WUB": "Alela, Artful Provocateur", "BRG": "Korvold, Fae-Cursed King", "WBR": "Kaalia of the Vast",
    "WUG": "Rafiq of the Many", "UBG": "Muldrotha, the Gravetide", "WRG": "Marath, Will of the Wild", "URG": "Riku of Two Reflections", "WBG": "Karador, Ghost Chieftain",
    "UBRG": "Yidris, Maelstrom Wielder", "WUBR": "Breya, Etherium Shaper", "WUBG": "Atraxa, Praetors' Voice", "WURG": "Kynaios and Tiro of Meletis", "WBRG": "Saskia the Unyielding",
    "WUBRG": "Kenrith, the Returned King"}
OPPONENTS = ["Talrand, Sky Summoner", "Heliod, Sun-Crowned", "Krenko, Mob Boss", "Azusa, Lost but Seeking", "Urza, Lord High Artificer", "Wrexial, the Risen Deep",
             "Olivia Voldaren", "Lathril, Blade of the Elves", "Sisay, Weatherlight Captain", "Tymna the Weaver", "Zur the Enchanter", "Prosper, Tome-Bound", "Chulane, Teller of Tales"]
FILLER = ["Plains", "Island", "Swamp", "Mountain", "Forest"]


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
        side["battlefield"] = [BASICS[c] for c, _ in zip(sorted(held) * lands, range(lands))] + side.get("battlefield", [])
        if rng.random() < 0.6:
            side["battlefield"] += [f"{c}|Tapped" for c in pick(junk, 1, own)]
        theirs.append(side)
    return Draft(theme, colors, COMMANDERS[colors], mine, theirs, [rng.randint(4, 24), *(rng.randint(5, 20) for _ in foes)], rng.randint(*theme.lands),
                 [COMMANDERS[colors], *foes], rng.randint(5, 10))


def identities(database: CardDatabase, names: list[str]) -> dict[str, frozenset[str]]:
    """The colour identity of each name that is a card's; a token's is not."""
    found = {}
    for name in names:
        try:
            found[name] = frozenset(database.get(name).color_identity)
        except CardsError:
            pass
    return found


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
                known[at] = tuple(a + b for a, b in zip(down(page["then"]), (page["of"] > 1, lose > 0, trap > 0, play)))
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

    def told(self) -> dict:
        found = {**self.way, "first": list(self.first), "pages": len(self.book)}
        return {"score": score_of(found), **found}

    @property
    def score(self) -> float:
        return score_of(self.told()) - (0 if self.on_theme else 20)


_PLAYED = re.compile(r"(?:Cast|Activate|Play) (.+?)(?= [{]| with | from | [(]|: |$)")


def on_theme(search: Search, key: Collection[str]) -> bool:
    """Whether the strategy plays one of these cards."""
    nodes = [search.nodes[k] for k in search.pages()]
    return any(n.mine and n.frame["decision"] == "choose_action" and (m := _PLAYED.match(n.word(n.best))) and m[1] in key for n in nodes)


def measure(search: Search, key: Collection[str] | None, most: int = 40, looked: int = 8, games: int = 120) -> Measure:
    """Looks into every answer on the way of a won search's strategy. `key`: cards one of which the solver has to play for the
    puzzle to be on its theme."""
    book = search.book()
    pages = search.pages()
    mine = [k for k in pages if search.nodes[k].mine]
    seen: dict[int, tuple[int, int, int]] = {}
    for n, at in enumerate([k for k in mine if len(search.nodes[k].replies) > 1][:most]):
        node = search.nodes[at]
        try:
            values = search.settle_all(at, games)
        except (OutOfBudget, TooWide):
            break  # what has been looked at stands
        losing = [i for i, v in enumerate(values) if v is False]
        traps = 0
        if n < looked and losing:
            free = Unopposed(search.worker, search.position, search.solver, max_runs=len(losing) * 25)
            free.deadline = search.deadline
            try:
                for i in losing:
                    traps += free.wins_after((*node.way, node.replies[i]), 24)
            except (OutOfBudget, TooWide):
                pass
        seen[search.places[at]] = (len(values), len(losing), traps)
    root = search.nodes[search.root]
    first = [search.known(root, i) is not False for i in range(len(root.then))] if root.mine else []
    return Measure(hardest_way(book, seen), (sum(first), len(first)), key is None or on_theme(search, key), book, seen)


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
    search = Search(worker, position, 0, max_seconds=seconds)
    search.combats = COMBATS
    if quick or book:
        search.steered(quick.book() if quick else book)
    if not search.solve():
        raise ValueError("not won")
    return search


def won(worker: ForgeWorker, draft: Draft, seconds: float, like: Search | None = None) -> Search:
    """The won search of a draft; raises where it is not won, or not in the time. `like`: the search of a draft much like it,
    which knows what tends to win here."""
    search = Search(worker, draft.position(), 0, max_seconds=seconds)
    search.combats = COMBATS
    if like:
        search.luck = {k: list(v) for k, v in like.luck.items()}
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
    search.deadline = time.monotonic() + 2.5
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
        best.search.deadline = time.monotonic() + 60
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


# --- Into the library -----------------------------------------------------------------------------


def played_cards(book: list[dict]) -> set[str]:
    """The cards a strategy plays, on either side: what a puzzle is made of, for telling two apart."""
    words = [p["say"] for p in book if "say" in p and p["ask"][0] == "choose_action"] + [w for p in book if p["ask"][0] == "choose_action" for w in p.get("if", ())]
    return {m[1] for w in words if (m := _PLAYED.match(w))}


def alike(one: Mapping, other: Mapping) -> float:
    """How much two puzzles have in common, 0 to 1: the cards their solutions play."""
    a, b = set(one["proof"]["cards"]), set(other["proof"]["cards"])
    return len(a & b) / len(a | b) if a | b else 1.0


def admit(worker: ForgeWorker, made: Mapping) -> tuple[dict | None, str]:
    """A composed position as a puzzle of the library, or why it is not one: it has to be won after other shuffles too, by its
    strategy or, where that depends on what is drawn after one, by another ("other_draws", by the seed of the shuffle)."""
    position, book = made["position"], made["book"]
    known, others = made.get("other_draws") or {}, {}
    survive = position.get("goal") == "survive"
    games = 0
    for seed, most in ((1, 1500), (2, 80), (3, 80)):
        try:
            sure, why, n = check_book(worker, position, 0, book, most=most, seed=seed)
            if not sure and seed > 1:
                sure, why, n, others[str(seed)] = adapted(worker, position, book, seed, most=most, known=known.get(str(seed)))
        except (TooWide, OutOfBudget):
            return None, "too deep to check"
        games += n
        if not sure:
            return None, ("needs luck: " if seed > 1 else "") + why[:160]
    from fcsim.forge.puzzles import how_won, naive_wins

    plan: list[int] = []  # the opponents do something wherever they can
    while (game := played_out(Search(worker, position, 0), book, plan)).void:  # their last play was none: the next they have then
        at = max(n for n, ways in enumerate(game.ways) if game.given[n] + 1 < ways)
        plan = [*game.given[:at], game.given[at] + 1]
    lean, line = game.result, [words for decision, _, words in game.told if decision in ("choose_action", "declare_attackers")]
    shown = worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "show_hands": True, "show_library": True}, lambda _: {"end_game": True})
    if not lean["won"] or "views" not in shown:
        return None, f"does not play through: {lean.get('error') or shown.get('error') or game.lost_its_place}"
    names = position["names"]
    view = shown["views"][0]
    naive = naive_wins(worker, position, 0)
    cards = sorted(played_cards(book))
    slug = re.sub(r"[^a-z]+", "-", made["theme"].lower()).strip("-")
    return {
        "id": f"{slug}-{hashlib.sha1(json.dumps(position).encode()).hexdigest()[:5]}",
        "scored": "won if the player to move is alive when its next turn begins" if survive else
                  "won if the game is won before an opponent takes a turn, or by its draw from an empty library" if position.get("turns", 1) == 1 else f"won if the game is won within {position['turns']} turns of the player to move",
        "to_move": names[0], "commander": [made["commander"]], "theme": made["theme"], "shown": {"hands": True, "library": True}, "view": view,
        "kind": {"opponents": len(names) - 1, "their_life": {p["name"]: p["life"] for p in view["players"] if p["name"] != names[0]},
                 "won_by": ["living through their turn"] if survive else how_won(lean, names[0]),
                 "plays": sum(not w.startswith("Pass") for w in line), "questions": len(line), "extra_turns": lean["extra_turns"], "shuffles": lean["shuffles"],
                 "attack_wins": "unopposed" if naive["attack_with_everything"] else "no", "forge_ai_wins_unopposed": naive["forge_ai"], "random_wins_unopposed": naive["random"]},
        "measure": made.get("measure") or {},
        "proof": {"book": book, "cards": cards, "library": "shown", "runs": games, "opponents_questions": sum(len(p.get("if", ())) > 1 for p in book), "whole": made["checked"][0] == "every defence loses"} | ({"other_draws": others} if others else {}),
        "source": made.get("source") or {"composed": made["theme"], "seed": made["seed"]}, "position": position}, "admitted"
