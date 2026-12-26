"""Shuffle a deck thousands of times and count what the opening turns look like.

No model is involved, so these are real statistics, but only about the policy below. The
results say how a deck's mana behaves under that policy, not how a thoughtful pilot does.
"""

from __future__ import annotations

import random
from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median

from ..cards.model import COLORS, Card, always_enters_tapped, symbols
from ..cards.validate import Deck
from .static import is_mana_source, produced_colors, puts_land_into_play

_KEEP_ANYTHING_AFTER = 3  # mulligans: the first is free, so the hand kept whatever it holds is of five cards
POLICY = (
    "London mulligan with the first one free. Keep seven cards with 3-5 lands, or with 2 lands and "
    f"a mana source costing two or less; after a mulligan keep 2-5 lands; always keep at {8 - _KEEP_ANYTHING_AFTER} cards. "
    "Bottom surplus lands beyond four, then the most expensive spells.",
    "A modal card with a land face is played as a land only when no other land is in hand.",
    "Each turn: draw (every player draws on turn one), play a land that adds a missing color if "
    "possible, then cast the cheapest mana rocks, mana creatures and land-ramp spells that are "
    "affordable. Nothing else is cast, so mana is what the deck could have, not what it would spend.",
    "Lands that always enter tapped give mana from the next turn, as do mana creatures and ramped "
    "lands. Conditionally tapped lands (shock lands, check lands) are treated as untapped.",
    "A source gives what tapping it nets: a Signet or a filter land one mana, Sol Ring two. A cost is "
    "payable when total mana covers it and, for each color, enough sources make that color (either "
    "color of a hybrid symbol). Sources are not matched to costs exactly, so multicolor costs read slightly easy.",
)

_Pips = tuple[tuple[frozenset[str], int], ...]  # (the colors that pay a symbol, how many such symbols)


@dataclass(frozen=True)
class SimCard:
    """The handful of facts the simulation needs about a card."""
    name: str
    kind: str  # land, flex (modal land face), rock, dork, ramp_spell or other
    mana_value: int
    pips: _Pips
    colors: frozenset[str]
    amount: int
    tapped: bool

    @classmethod
    def of(cls, card: Card, identity: frozenset[str]) -> SimCard:
        face = card.land_face
        if card.is_land:
            kind = "land"
        elif puts_land_into_play(card) and not card.is_permanent:
            kind = "ramp_spell"  # a land fetched into play for its caster; a Treasure or a ritual is no lasting mana
        elif is_mana_source(card):
            kind = "dork" if "Creature" in card.types else "rock"
        else:
            kind = "flex" if face else "other"
        played = face if face and kind in ("land", "flex") else card.front
        colors = produced_colors(card, identity) if kind != "ramp_spell" else frozenset(identity or {"C"})
        if kind in ("land", "flex") and not colors:
            colors = frozenset({"C"})
        source = card.tap_source if kind in ("land", "flex", "rock", "dork") else None  # the one reading of what a card taps for
        amount = source["amount"] if source else 1
        if source and kind in ("rock", "dork") and source["restriction"]:
            # A rock whose mana pays only for some spells is counted for what it gives to any: nothing, for Myr Reservoir, and
            # then it is no source in a shuffle that asks whether the deck's cards can be cast. A land is left at what it taps for.
            kind, amount = (kind, source["unrestricted"]) if source["unrestricted"] else ("other", 1)
        return cls(card.name, kind, int(card.mana_value), _pips(card), colors, amount=amount,
                   tapped=always_enters_tapped(played.oracle_text, played.name) or kind in ("dork", "ramp_spell"))


def _pips(card: Card) -> _Pips:
    """The colored symbols of the front face's cost, grouped by which colors pay them: {G/W} is paid by either.
    A symbol with a way round its color ({2/W}, Phyrexian {W/P}) asks for none."""
    needs: dict[frozenset[str], int] = {}
    for symbol in symbols(card.front.mana_cost):
        parts = symbol.split("/")
        if all(part in COLORS for part in parts):
            needs[frozenset(parts)] = needs.get(frozenset(parts), 0) + 1
    return tuple(needs.items())


def _lands(hand: list[SimCard]) -> int:
    pure = sum(card.kind == "land" for card in hand)
    return pure + (sum(card.kind == "flex" for card in hand) if pure < 3 else 0)


def _keeps(hand: list[SimCard], mulligans: int) -> bool:
    lands = _lands(hand)
    if mulligans >= _KEEP_ANYTHING_AFTER:
        return True
    if mulligans:
        return 2 <= lands <= 5
    cheap_source = any(card.kind in ("rock", "dork") and card.mana_value <= 2 for card in hand)
    return 3 <= lands <= 5 or (lands == 2 and cheap_source)


def _bottom(hand: list[SimCard], count: int) -> list[SimCard]:
    hand = list(hand)
    for _ in range(count):
        lands = [card for card in hand if card.kind == "land"]
        spells = [card for card in hand if card.kind != "land"]
        if len(lands) > 4 or not spells:
            hand.remove(min(lands, key=lambda card: (len(card.colors), not card.tapped)))
        else:
            hand.remove(max(spells, key=lambda card: card.mana_value))
    return hand


def _payable(cost: int, pips: _Pips, ready: list[SimCard], spent: int) -> bool:
    if sum(card.amount for card in ready) - spent < cost:
        return False
    return all(sum(card.amount for card in ready if colors & card.colors) >= needed for colors, needed in pips)


def _opening(library: list[SimCard], rng: random.Random) -> tuple[list[SimCard], int]:
    """The hand a player keeps, and after how many mulligans; the first is free."""
    mulligans = 0
    while True:
        rng.shuffle(library)
        if _keeps(library[:7], mulligans):
            return _bottom(library[:7], max(0, mulligans - 1)), mulligans
        mulligans += 1


def _colors(cards: Iterable[SimCard]) -> frozenset[str]:
    return frozenset().union(*(card.colors for card in cards))


class _Trial:
    """One hand played out alone: a land each turn if there is one, then every piece of ramp the mana allows."""

    def __init__(self, hand: list[SimCard], mulligans: int, commanders: list[tuple[str, int, _Pips]], wanted: frozenset[str]) -> None:
        self.mulligans, self.commanders, self.wanted = mulligans, commanders, wanted
        self.hand = hand
        self.hand_lands = self.lands_seen = sum(card.kind == "land" for card in hand)
        self.cards_seen = len(hand)
        self.battlefield: list[SimCard] = []
        self.arriving: list[SimCard] = []  # gives mana from next turn
        self.lands: list[int] = []  # in play, turn by turn; so are the next three
        self.dropped: list[bool] = []
        self.mana: list[int] = []
        self.all_colors: list[bool] = []
        self.castable_on: list[int | None] = [None] * len(commanders)  # the first turn each commander could be cast

    def turn(self, drawn: SimCard) -> None:
        self.battlefield += self.arriving
        self.arriving = []
        self.hand.append(drawn)
        self.cards_seen += 1
        self.lands_seen += drawn.kind == "land"
        self.dropped.append(self._plays_a_land())
        self.lands.append(sum(self.dropped))
        castable = [_payable(cost, pips, self.battlefield, 0) for _, cost, pips in self.commanders]
        spent = 0
        while (card := self._ramp(spent)) is not None:
            spent += card.mana_value
            self._enters(card)
        self.mana.append(sum(card.amount for card in self.battlefield))
        self.all_colors.append(self.wanted <= _colors(self.battlefield))
        for index, (_, cost, pips) in enumerate(self.commanders):
            if self.castable_on[index] is None and (castable[index] or _payable(cost, pips, self.battlefield, spent)):
                self.castable_on[index] = len(self.lands)

    def _enters(self, card: SimCard) -> None:
        self.hand.remove(card)
        (self.arriving if card.tapped else self.battlefield).append(card)

    def _plays_a_land(self) -> bool:
        options = [card for card in self.hand if card.kind == "land"] or [card for card in self.hand if card.kind == "flex"]
        if options:
            have = _colors(self.battlefield)
            self._enters(max(options, key=lambda card: (len((card.colors & self.wanted) - have), not card.tapped, len(card.colors))))
        return bool(options)

    def _ramp(self, spent: int) -> SimCard | None:
        ramp = sorted((card for card in self.hand if card.kind in ("rock", "dork", "ramp_spell")), key=lambda card: card.mana_value)
        return next((card for card in ramp if _payable(card.mana_value, card.pips, self.battlefield, spent)), None)


def simulate(deck: Deck, *, trials: int = 5000, turns: int = 10, seed: int | None = None) -> dict:
    """Opening hands, land drops, mana and colors by turn, and when each commander is castable."""
    if trials < 1 or not 1 <= turns <= 20:
        raise ValueError("trials must be positive and turns between 1 and 20.")
    rng = random.Random(seed)
    identity = deck.identity
    library = [SimCard.of(card, identity) for card in deck.library()]
    if len(library) < 7 + turns:
        raise ValueError(f"The library has only {len(library)} cards; too few to simulate {turns} turns.")
    commanders = [(card.name, int(card.mana_value), _pips(card)) for card in deck.commanders]
    played = []
    for _ in range(trials):
        hand, mulligans = _opening(library, rng)
        trial = _Trial(hand, mulligans, commanders, frozenset(identity))
        for drawn in library[7:7 + turns]:
            trial.turn(drawn)
        played.append(trial)

    def rate(those: Iterable[object]) -> float:
        return round(sum(map(bool, those)) / trials, 4)

    def by_turn(turn: int) -> dict:
        return {"turn": turn + 1, "average_lands": round(sum(t.lands[turn] for t in played) / trials, 2), "made_land_drop": rate(t.dropped[turn] for t in played),
                "average_mana": round(sum(t.mana[turn] for t in played) / trials, 2), "all_colors": rate(t.all_colors[turn] for t in played)}

    def castable(index: int, name: str, cost: int) -> dict:
        made = [t.castable_on[index] for t in played if t.castable_on[index] is not None]
        return {"name": name, "mana_value": cost,
                "castable_by_turn": {str(turn): rate(m <= turn for m in made) for turn in (cost, cost + 1, cost + 2) if 1 <= turn <= turns},
                "median_first_castable_turn": median(made) if len(made) > trials / 2 else None}

    return {
        "policy": list(POLICY), "trials": trials, "turns": turns, "seed": seed,
        "opening_hand": {
            "kept_first_seven": rate(t.mulligans == 0 for t in played),
            "mulligans": {label: rate(min(t.mulligans, 3) == n for t in played) for n, label in enumerate(("0", "1", "2", "3+"))},
            "lands_in_kept_hand": {str(n): rate(t.hand_lands == n for t in played) for n in sorted({t.hand_lands for t in played})},
        },
        "by_turn": [by_turn(turn) for turn in range(turns)],
        "commanders": [castable(index, name, cost) for index, (name, cost, _) in enumerate(commanders)],
        "stuck_on_two_lands_turn_four": rate(t.lands[3] <= 2 for t in played) if turns > 3 else 0.0,
        "flooded": {"rate": rate(t.lands_seen / t.cards_seen >= 0.6 for t in played), "definition": f"lands are 60% or more of the cards seen by turn {turns}"},
    }
