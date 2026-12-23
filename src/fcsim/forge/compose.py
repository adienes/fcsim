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
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from fcsim.cards import CardDatabase
from fcsim.forge.runtime import ForgeError, ForgeWorker
from fcsim.forge.solve import Follower, OutOfBudget, Search, TooWide, Unopposed, answers, check_book, said
from fcsim.forge.themes import JUNK, Theme

BASICS = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}
COMMANDERS = {  # by colour identity: someone the solver's cards could belong to, too dear to cast from the command zone
    "UR": "Mizzix of the Izmagnus", "UB": "Lazav, Dimir Mastermind", "BR": "Rakdos, Lord of Riots", "WU": "Brago, King Eternal", "RG": "Xenagos, God of Revels",
    "WB": "Teysa Karlov", "BG": "Meren of Clan Nel Toth", "WG": "Trostani, Selesnya's Voice", "WR": "Winota, Joiner of Forces", "UG": "Kinnan, Bonder Prodigy",
    "UBR": "Kess, Dissident Mage", "WUR": "Narset, Enlightened Master", "WUB": "Oloro, Ageless Ascetic", "BRG": "Korvold, Fae-Cursed King", "WBR": "Kaalia of the Vast",
    "WUG": "Derevi, Empyrial Tactician", "UBG": "Muldrotha, the Gravetide", "WRG": "Marath, Will of the Wild", "URG": "Riku of Two Reflections", "WBG": "Karador, Ghost Chieftain",
    "UBRG": "Yidris, Maelstrom Wielder", "WUBR": "Breya, Etherium Shaper", "WUBG": "Atraxa, Praetors' Voice", "WURG": "Kynaios and Tiro of Meletis", "WBRG": "Saskia the Unyielding",
    "WUBRG": "Kenrith, the Returned King"}
OPPONENTS = ["Talrand, Sky Summoner", "Heliod, Sun-Crowned", "Krenko, Mob Boss", "Azusa, Lost but Seeking", "Urza, Lord High Artificer", "Yuriko, the Tiger's Shadow",
             "Edgar Markov", "Lathril, Blade of the Elves", "Sisay, Weatherlight Captain", "Tymna the Weaver", "Zur the Enchanter", "Prosper, Tome-Bound", "Chulane, Teller of Tales"]
FILLER = ["Plains", "Island", "Swamp", "Mountain", "Forest"]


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

    def key(self) -> list[str]:
        """The cards the puzzle is about."""
        return [c.split("|")[0] for c in self.theme.mine[self.theme.key][3]]

    def turned(self, value: int) -> Draft:
        """This draft with its theme's number at `value`."""
        what = self.theme.tight
        if what == "life":
            top = max(self.life[1:])
            return replace(self, life=[self.life[0], *(max(1, round(value * n / top)) for n in self.life[1:])])
        if what == "my life":
            return replace(self, life=[value, *self.life[1:]])
        return replace(self, **{{"poison": "poison", "library": "their_library", "lands": "lands"}[what]: value})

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
                "commander_casts": [{"owner": seat, "commander": n, "n": 4} for seat, n in enumerate(self.names)]}


def draw(theme: Theme, rng: random.Random, identity: Mapping[str, frozenset[str]]) -> Draft:
    """A position at random from a theme, its solver's cards all in one commander's colours."""
    core = rng.sample(theme.colors, 2)
    colors = "".join(c for c in "WUBRG" if c in {*core, *rng.sample("WUBRG", rng.choice((0, 1, 1, 2)))})
    mine: dict[str, list[str]] = {}
    used: set[str] = set()

    def pick(pool: list[str], n: int, within: str | None) -> list[str]:
        fits = [c for c in dict.fromkeys(pool) if c not in used and (within is None or identity.get(c.split("|")[0], frozenset("?")) <= set(within))]
        got = rng.sample(fits, min(n, len(fits)))
        used.update(got)
        return got

    for zone, lo, hi, pool in theme.mine:
        got = pick(pool, rng.randint(lo, hi), colors)
        if len(got) < lo:
            raise ValueError("no such cards in these colours")
        mine[zone] = mine.get(zone, []) + got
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
            side["battlefield"] += pick(JUNK, 1, None)
        theirs.append(side)
    return Draft(theme, colors, COMMANDERS[colors], mine, theirs, [rng.randint(4, 24), *(rng.randint(5, 20) for _ in foes)], rng.randint(*theme.lands),
                 [COMMANDERS[colors], *foes], rng.randint(5, 10))


def identities(database: CardDatabase, names: list[str]) -> dict[str, frozenset[str]]:
    found = {}
    for name in names:
        card = database.get(name)
        if card is not None:
            found[name] = frozenset(card.color_identity)
    return found


@dataclass
class Measure:
    """How hard a solved position is, before anyone has tried it."""

    chance: float  # that legal plays drawn at random win, against the best defence
    only: int  # positions of the solution where one answer of three or more wins
    decisions: int  # the solver's questions with more than one answer, on the longest way through
    first: tuple[int, int]  # first moves that win, of how many
    traps: int  # answers on the way that would win against opponents who do nothing more, and lose to these
    pages: int
    their_choices: int
    used: int  # different cards of the solver's that the solution plays
    on_theme: bool

    @property
    def bits(self) -> float:
        return -math.log2(max(self.chance, 1e-9))

    @property
    def score(self) -> float:
        return min(self.bits, 24) + 2.5 * min(self.traps, 8) + 2 * min(self.only, 6) + min(self.decisions, 14) + min(self.their_choices, 16) / 2 \
            + 2 * min(self.used, 6) - (0 if self.on_theme else 20)


_PLAYED = re.compile(r"(?:Cast|Activate|Play) (.+?)(?= [{]| with | from | [(]|: |$)")


def measure(search: Search, key: list[str], most: int = 40, looked: int = 8, games: int = 120) -> Measure:
    pages = search.pages()
    says = [search.nodes[k].words[search._best(search.nodes[k])] for k in pages if search.nodes[k].mine and search.nodes[k].frame["decision"] == "choose_action"]
    played = {m[1] for w in says if (m := _PLAYED.match(w))}
    order = [k for k in pages if search.nodes[k].mine and len(search.nodes[k].replies) > 1]
    share: dict[str, float] = {}
    traps = 0
    for n, at in enumerate(order[:most]):
        node = search.nodes[at]
        try:
            values = search.settle_all(at, games)
        except (OutOfBudget, TooWide):
            break  # what has been looked at stands
        share[at] = sum(bool(v) for v in values) / len(values)
        losing = [i for i, v in enumerate(values) if not v]
        if n < looked and losing:
            free = Unopposed(search.worker, search.position, search.solver, goal=search.goal, max_runs=len(losing) * 25)
            free.deadline = search.deadline
            try:
                for i in losing:
                    traps += free.wins_after((*node.way, node.replies[i]), 24)
            except (OutOfBudget, TooWide):
                pass
    worst: dict[str, float] = {}
    longest: dict[str, int] = {}

    def down(key: str | bool | None) -> tuple[float, int]:
        if not isinstance(key, str):
            return 1.0, 0
        if key in worst:
            return worst[key], longest[key]
        worst[key], longest[key] = 1.0, 0  # a circle adds nothing
        node = search.nodes[key]
        if node.mine:
            c, n = down(node.then[search._best(node)])
            choice = len(node.replies) > 1
            worst[key], longest[key] = c * share.get(key, 1.0 if not choice else 0.5), n + choice
        else:
            ends = [down(t) for t in node.then]
            worst[key], longest[key] = min(c for c, _ in ends), max(n for _, n in ends)
        return worst[key], longest[key]

    chance, decisions = down(search.root)
    root = search.nodes[search.root]
    first = [t is True or isinstance(t, str) and search.nodes[t].value is True for t in root.then] if root.mine else []
    only = sum(1 for k, s in share.items() if len(search.nodes[k].replies) >= 3 and s <= 1.001 / len(search.nodes[k].replies))
    return Measure(chance, only, decisions, (sum(first), len(first)), traps, len(pages), sum(1 for k in pages if not search.nodes[k].mine and len(search.nodes[k].replies) > 1),
                   len(played), any(p in set(key) for p in played))


@dataclass
class Solved:
    """A draft that is won, with its solution and how hard it is."""

    draft: Draft
    position: dict
    search: Search
    measure: Measure


def solved(worker: ForgeWorker, draft: Draft, seconds: float) -> Solved:
    """The draft solved and measured; raises `OutOfBudget`, `TooWide` or `ValueError` where it is not."""
    position = draft.position()
    search = Search(worker, position, 0, goal=draft.theme.goal, max_seconds=seconds)
    if not search.solve():
        raise ValueError("not won")
    search.deadline = time.monotonic() + seconds
    return Solved(draft, position, search, measure(search, draft.key(), most=12, looked=4, games=40))


def tightened(worker: ForgeWorker, draft: Draft, seconds: float) -> Draft | None:
    """The draft with its theme's number as hard as a win is still found at, or None if it is won at none, or at all."""
    theme = draft.theme
    lo, hi = theme.span

    def won(value: int, limit: float, kind: type[Search] = Search) -> bool:
        try:
            return kind(worker, draft.turned(value).position(), 0, goal=theme.goal, max_seconds=limit).solve()
        except OutOfBudget:
            return False  # one may be there, and the puzzle a little less tight

    easiest, hardest = (lo, hi) if theme.tight in ("life", "library") else (hi, lo)
    if not won(easiest, seconds / 6, Unopposed):
        return None
    a, b = easiest, hardest
    while abs(a - b) > 1:  # as far as it goes with no one resisting: against them it goes no further
        mid = (a + b) // 2
        a, b = (mid, b) if won(mid, seconds / 6, Unopposed) else (a, mid)
    if not won(easiest, seconds / 3):
        return None
    a, b = easiest, b
    while abs(a - b) > 1:
        mid = (a + b) // 2
        a, b = (mid, b) if won(mid, seconds / 2) else (a, mid)
    return draft.turned(a)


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
        zone, _, _, pool = rng.choice(slots)
        within = set(draft.colors) if what == "my card" else set("WUBRG")
        fits = [c for c in dict.fromkeys(pool) if c not in used and identity.get(c.split("|")[0], frozenset("?")) <= within]
        old = [c for c in side.get(zone, []) if c in pool or c in JUNK]
        how = rng.choice(("add", "add", "swap", "swap", "drop"))
        if how != "add" and old:
            side[zone].remove(rng.choice(old))
        if how != "drop" and fits:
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
        now = {"life": max(draft.life[1:]), "my life": draft.life[0], "poison": draft.poison, "library": draft.their_library, "lands": draft.lands}[theme.tight]
        new = new.turned(max(theme.span[0], min(theme.span[1], now + rng.choice((-2, -1, 1, 1, 2)))))
    return new


def compose(worker: ForgeWorker, theme: Theme, seed: str, identity: Mapping[str, frozenset[str]], *, seconds: float = 12.0, minutes: float = 3.0,
            enough: float = 55.0) -> tuple[dict | None, str]:
    """A puzzle of a theme, or why this seed gave none: a won draw, then changed for `minutes`, each change kept that leaves
    it won and no easier."""
    rng = random.Random(seed)
    end = time.monotonic() + minutes * 60
    best: Solved | None = None
    why = "no draw was won"
    draws = 0
    while time.monotonic() < end - minutes * (40 if best is None else 48):  # the best of the draws there is time for
        try:
            draft = tightened(worker, draw(theme, rng, identity), seconds / 2)
            if draft is not None:
                found = solved(worker, draft, seconds / 2)
                draws += 1
                if best is None or found.measure.score > best.measure.score:
                    best = found
        except (ValueError, TooWide, OutOfBudget) as exc:
            why = f"no draw was won: {str(exc)[:60]}"
        except ForgeError:
            worker.kill()
    if best is None:
        return None, why
    began, tries, kept = best.measure.score, 0, 0
    while time.monotonic() < end and best.measure.score < enough:
        tries += 1
        try:
            draft = changed(best.draft, rng, identity)
            if rng.random() < 0.3:
                draft = changed(draft, rng, identity)
            if not Unopposed(worker, draft.position(), 0, goal=theme.goal, max_seconds=1.0).solve():
                continue  # not to be won even against no one
            other = solved(worker, draft, seconds)
        except (ValueError, TooWide, OutOfBudget, KeyError):
            continue
        except ForgeError:
            worker.kill()
            continue
        if other.measure.score >= best.measure.score:
            kept += other.measure.score > best.measure.score
            best = other
    if not best.measure.on_theme or best.measure.score < 30:
        return None, f"dull: {best.measure.score:.0f} after {tries} changes" + ("" if best.measure.on_theme else ", its own cards idle")
    best.search.deadline = time.monotonic() + 60
    try:
        best.measure = measure(best.search, best.draft.key())
    except OutOfBudget:
        pass  # the quicker measure stands
    m = best.measure
    note = f"best of {draws} draws {began:.0f}, to {m.score:.0f} in {kept} of {tries} changes"
    book = best.search.book()
    try:
        sure, how, games = check_book(worker, best.position, 0, book, goal=theme.goal, most=1500, max_seconds=30)
    except OutOfBudget:
        return None, f"too deep to check ({note})"
    if not sure:
        return None, f"the book fails: {how[:160]} ({note})"
    return {"theme": theme.name, "seed": seed, "commander": best.draft.commander, "goal": theme.goal, "position": best.position, "book": book,
            "measure": {"score": round(m.score, 1), "bits": round(m.bits, 1), "only": m.only, "decisions": m.decisions, "first": list(m.first), "traps": m.traps,
                        "pages": m.pages, "their_choices": m.their_choices, "used": m.used}, "checked": [how, games]}, note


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
    """A composed position as a puzzle of the library, or why it is not one: its strategy has to win every game with other
    shuffles too, and to have something in it."""
    position, book, goal = made["position"], made["book"], made["goal"]
    games = 0
    for seed, most in ((1, 1500), (2, 80), (3, 80)):
        try:
            sure, why, n = check_book(worker, position, 0, book, goal=goal, most=most, max_seconds=60, seed=seed)
        except OutOfBudget:
            return None, "too deep to check"
        games += n
        if not sure:
            return None, ("needs luck: " if seed > 1 else "") + why[:160]
    from fcsim.forge.puzzles import how_won, naive_wins

    follow = Follower(book)
    line: list[tuple[str, str]] = []

    def mine(frame: dict) -> dict:
        reply = follow.solver(frame)
        if frame["decision"] in ("choose_action", "declare_attackers"):
            line.append((frame["phase"], said(frame, reply)))
        return reply

    def theirs(frame: dict) -> dict:
        reply = answers(frame, mine=False)[0]  # they do something wherever they can
        follow.heard(frame, reply)
        return reply

    lean = Search(worker, position, 0, goal=goal).play(mine, theirs)
    shown = worker.run_puzzle({"state": position, "solver": 0, "goal": goal, "seed": 1, "show_hands": True, "show_library": True}, lambda _: {"end_game": True})
    if not lean["won"] or "views" not in shown:
        return None, f"does not play through: {lean.get('error') or shown.get('error') or follow.lost_its_place}"
    names = position["names"]
    view = shown["views"][0]
    naive = naive_wins(worker, position, 0, goal=goal)
    cards = sorted(played_cards(book))
    slug = re.sub(r"[^a-z]+", "-", made["theme"].lower()).strip("-")
    return {
        "id": f"{slug}-{hashlib.sha1(json.dumps(position).encode()).hexdigest()[:5]}",
        "scored": "won if the game is won before an opponent takes a turn" if goal == "win" else "won if the player to move is alive when its next turn begins",
        "goal": goal, "to_move": names[0], "commander": [made["commander"]], "theme": made["theme"], "shown": {"hands": True, "library": True}, "view": view,
        "kind": {"opponents": len(names) - 1, "their_life": {p["name"]: p["life"] for p in view["players"] if p["name"] != names[0]},
                 "won_by": ["living through their turn"] if goal == "survive" else how_won(lean, names[0]),
                 "plays": sum(not w.startswith("Pass") for _, w in line), "questions": len(line), "extra_turns": lean["extra_turns"], "shuffles": lean["shuffles"],
                 "attack_wins": "unopposed" if naive["attack_with_everything"] else "no", "forge_ai_wins_unopposed": naive["forge_ai"], "random_wins_unopposed": naive["random"]},
        "measure": made["measure"],
        "proof": {"book": book, "cards": cards, "library": "shown", "runs": games, "opponents_questions": made["measure"]["their_choices"], "whole": made["checked"][0] == "every defence loses"},
        "source": {"composed": made["theme"], "seed": made["seed"]}, "position": position}, "admitted"
