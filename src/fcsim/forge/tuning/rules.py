"""What every list a tuning run plays is held to, and what it needs to know of the cards."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from ...cards import Card, CardDatabase, normalize_name
from ...cards.brackets import classify_bracket, fits_bracket, over_limit
from ...cards.validate import commander_problems, copy_limit
from ...decks.static import roles
from ..engine.worker import ForgeWorker

DECK_SIZE = 100  # a Commander deck: its commanders and its main deck together

_BASICS = frozenset(normalize_name(f"{snow}{land}") for snow in ("", "Snow-Covered ") for land in ("Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"))

# What a card is there for, in the words a swap keeps to: the first that fits
_JOBS = (("ramp", {"ramp"}), ("interaction", {"removal", "counterspell", "wipe"}), ("draw", {"draw"}), ("tutor", {"tutor"}))
_OTHER = "synergy"

# Cards that wait in hand for something to answer: interaction, and protection cast at instant speed. Held unplayed and
# seldom cast is how they look when they work, so neither counts against them.
_WAITING = {"removal", "counterspell", "wipe", "protection"}
_PROTECTION = re.compile(r"\b(?:gains?|have|has)\b[^.]*?\b(?:hexproof|indestructible|shroud|protection from)\b|\bphases? out\b", re.IGNORECASE)


def grants_protection(oracle_text: str) -> bool:
    """Whether a card's text protects permanents or a player: hexproof, indestructible, shroud, protection, phasing out."""
    return bool(_PROTECTION.search(oracle_text))


@dataclass(frozen=True)
class Fact:
    """What tuning asks of a card."""

    norm: str  # its name, as names are compared
    role: str = _OTHER  # one of `_JOBS`, "land", or none of them
    mana_value: float | None = None
    is_land: bool = False
    is_basic: bool = False
    waits: bool = False  # for something to answer
    copies: int | None = 1  # how many a deck may have; None for any number
    signals: frozenset[str] = frozenset()  # what a bracket counts: "extra_turn", "mass_land_denial"
    card: Card | None = None


class CardFacts:
    """The facts of each card, found once. A card the database does not have, or a run without a database, is taken for a
    spell of no known job; `known` gives the facts that differ, by name."""

    def __init__(self, card_db: CardDatabase | None = None, known: Mapping[str, Mapping] | None = None) -> None:
        self.card_db = card_db
        self._facts: dict[str, Fact] = {}
        for name, given in (known or {}).items():
            self._facts[name] = Fact(**{**vars(self._found(name)), **given})

    def __getitem__(self, name: str) -> Fact:
        fact = self._facts.get(name)
        if fact is None:
            fact = self._facts[name] = self._found(name)
        return fact

    def _found(self, name: str) -> Fact:
        norm = normalize_name(name)
        card = self.card_db.find(name) if self.card_db is not None else None
        if norm in _BASICS or (card is not None and card.is_basic):
            return Fact(norm, "land", 0.0, is_land=True, is_basic=True, copies=None, card=card)
        if card is None:
            return Fact(norm)
        found = roles(card)
        if ("Instant" in card.types or "Flash" in card.keywords) and grants_protection(card.text):
            found.add("protection")  # an equipment that grants hexproof is not held for a response
        job = "land" if card.is_land else next((job for job, of in _JOBS if found & of), _OTHER)
        return Fact(norm, job, 0.0 if card.is_land else float(card.mana_value), is_land=card.is_land, waits=bool(found & _WAITING),
                    copies=copy_limit(card.text), signals=frozenset(found & {"extra_turn", "mass_land_denial"}), card=card)


@dataclass(frozen=True, kw_only=True)
class DeckRules:
    """What a list for these commanders must be, besides a hundred cards: legal, within the bracket and the land bounds, and
    with its locked cards. `combos` are the ones the deck declares (deck.toml); None leaves two-card combos unchecked."""

    commanders: Sequence[str]
    facts: CardFacts = field(default_factory=CardFacts)
    target_bracket: int | None = 3
    locked: Collection[str] = frozenset()
    land_bounds: tuple[int, int] | None = None
    combos: Sequence[Sequence[str]] | None = None

    @cached_property
    def locked_norms(self) -> frozenset[str]:
        return frozenset(self.facts[name].norm for name in self.locked)

    @cached_property
    def identity(self) -> frozenset[str] | None:
        """The colours the commanders allow; None where no commander is known."""
        known = [card for name in self.commanders if (card := self.facts[name].card) is not None]
        return frozenset(color for card in known for color in card.color_identity) if known else None

    def lands(self, main: Iterable[str]) -> int:
        return sum(self.facts[name].is_land for name in main)

    def _signals(self, names: Sequence[str]) -> dict:
        """What a bracket depends on besides its lists of cards. A combo is in the deck when all of it is."""
        facts = [self.facts[name] for name in names]
        norms = {fact.norm for fact in facts}
        combo = None if self.combos is None else any(len(c) == 2 and all(self.facts[card].norm in norms for card in c) for c in self.combos)
        return {"has_two_card_combo": combo, "has_mld": any("mass_land_denial" in fact.signals for fact in facts),
                "extra_turn_count": sum("extra_turn" in fact.signals for fact in facts)}

    def bracket(self, main: Sequence[str]) -> dict:
        """The lowest bracket the list belongs to, and why."""
        names = [*self.commanders, *main]
        return classify_bracket(names, **self._signals(names))

    def too_many(self, main: Sequence[str]) -> frozenset[str]:
        """The normalized names of the Game Changers of which the bracket allows fewer: some of them must go."""
        if self.target_bracket is None:
            return frozenset()
        return frozenset(self.facts[name].norm for name in over_limit([*self.commanders, *main], self.target_bracket))

    def problems(self, main: Sequence[str]) -> list[str]:
        """Everything the list breaks; none, and it may be played."""
        found: list[str] = []
        if not self.commanders:
            found.append("Deck must have at least 1 commander.")
        elif len(self.commanders) > 2:
            found.append(f"Deck has {len(self.commanders)} commanders; maximum is 2.")
        leaders = [self.facts[name].card for name in self.commanders]
        if None not in leaders:
            found += [message for _, message in commander_problems(leaders)]
        names = [*self.commanders, *main]
        if len(names) != DECK_SIZE:
            found.append(f"Deck has {len(names)} cards including commanders; expected exactly {DECK_SIZE}.")

        counts = Counter(self.facts[name].norm for name in names)
        shown = {self.facts[name].norm: name for name in reversed(names)}
        for norm, count in counts.items():
            limit = self.facts[shown[norm]].copies
            if count > 1 and limit is not None and count > limit:
                found.append(f"Singleton violation: {count} copies of {shown[norm]}" + (f" (its text allows {limit})" if limit > 1 else "") + ".")
        found += [f"Locked card missing: {name}." for name in sorted(self.locked) if self.facts[name].norm not in counts]
        if self.land_bounds is not None:
            low, high = self.land_bounds
            if not low <= (lands := self.lands(main)) <= high:
                found.append(f"Land count {lands} outside allowed bounds [{low}, {high}].")
        for name in main:
            if (card := self.facts[name].card) is None:
                continue
            if card.legality != "legal":
                found.append(f"{card.name} is not legal in Commander ({card.legality}).")
            if self.identity is not None and (extra := set(card.color_identity) - self.identity):
                found.append(f"{card.name} color identity ({'/'.join(sorted(extra))}) outside commander identity.")
        if self.target_bracket is not None:
            found += fits_bracket(names, self.target_bracket, **self._signals(names))[1]
        return found


def combo_locks(combos: Sequence[Sequence[str]] | None, main: Sequence[str]) -> frozenset[str]:
    """The pieces of the declared combos that the deck runs. Locked, so no mutation or crossover splits a combo: a combo
    piece is judged by its combo, which a per-card cut cannot see."""
    in_deck = {normalize_name(card): card for card in main}
    return frozenset(in_deck[norm] for combo in combos or () for card in combo if (norm := normalize_name(card)) in in_deck)


def playable(pool: Sequence[str], rules: DeckRules, *, forge_root: str | Path | None = None, check_forge: bool = False) -> tuple[list[str], list[str]]:
    """The cards of a pool that a deck of these commanders may run, under their own names, and why each other may not."""
    leading = {normalize_name(name) for name in rules.commanders}
    card_db = rules.facts.card_db
    valid: list[str] = []
    rejected: list[str] = []
    seen: set[str] = set()
    for name in filter(None, map(str.strip, pool)):
        norm = normalize_name(name)
        if norm in seen:
            rejected.append(f"{name}: duplicate in pool")
            continue
        if norm in leading:
            rejected.append(f"{name}: already in command zone")
            continue
        seen.add(norm)
        if card_db is not None:
            card = card_db.find(name) or card_db.alias(name, online=False)
            if card is None:
                rejected.append(f"{name}: unknown card in CardDatabase")
                continue
            if card.legality != "legal":
                rejected.append(f"{card.name}: not legal in Commander ({card.legality})")
                continue
            if rules.commanders and (extra := set(card.color_identity) - (rules.identity or frozenset())):
                rejected.append(f"{card.name}: color identity {'/'.join(sorted(extra))} outside commander identity")
                continue
            if normalize_name(card.name) in leading:
                rejected.append(f"{card.name}: already in command zone")
                continue
            name = card.name
        valid.append(name)
    if check_forge and valid:
        with ForgeWorker(forge_root) as worker:
            missing = {normalize_name(name) for name in worker.check_cards(valid).get("missing") or []}
        rejected += [f"{name}: missing in MTG Forge card database" for name in valid if normalize_name(name) in missing]
        valid = [name for name in valid if normalize_name(name) not in missing]
    return valid, rejected
