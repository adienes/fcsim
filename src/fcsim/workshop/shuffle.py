"""Shuffle a deck thousands of times and count what the opening turns look like.

No model is involved, so these are real statistics, but only about the policy below. The
results say how a deck's mana behaves under that policy, not how a thoughtful pilot does.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from statistics import median

from ..cards.model import COLORS, Card, symbols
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
_ENTERS_TAPPED = re.compile(r"[^.\n]*\benters (?:the battlefield )?tapped\b[^.\n]*", re.IGNORECASE)
_CONDITION = re.compile(r"\b(?:unless|if)\b", re.IGNORECASE)


def always_enters_tapped(text: str) -> bool:
    """Whether some sentence says the card enters tapped with no "unless" or "if" about it. A shock land's
    "If you don't, it enters tapped" and a check land's "unless you control" are conditions; a Thriving
    land's "This land enters tapped. As it enters, choose a color" is none."""
    return any(not _CONDITION.search(sentence) for sentence in _ENTERS_TAPPED.findall(text))


@dataclass(frozen=True)
class SimCard:
    """The handful of facts the simulation needs about a card."""
    name: str
    kind: str  # land, flex (modal land face), rock, dork, ramp_spell or other
    mana_value: int
    pips: tuple[tuple[frozenset[str], int], ...]  # (the colors that pay a symbol, how many such symbols)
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
        text = face.oracle_text if face and kind in ("land", "flex") else card.text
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
                   tapped=always_enters_tapped(text) or kind in ("dork", "ramp_spell"))


def _pips(card: Card) -> tuple[tuple[frozenset[str], int], ...]:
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


def _payable(cost: int, pips: tuple[tuple[frozenset[str], int], ...], ready: list[SimCard], spent: int) -> bool:
    if sum(card.amount for card in ready) - spent < cost:
        return False
    return all(sum(card.amount for card in ready if colors & card.colors) >= needed for colors, needed in pips)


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
    wanted = frozenset(identity)

    kept_without_mulligan = 0
    mulligan_counts = [0, 0, 0, 0]
    hand_lands = [0] * 8
    lands_in_play = [0] * turns
    land_drop_made = [0] * turns
    mana_available = [0] * turns
    all_colors = [0] * turns
    first_castable: list[list[int]] = [[] for _ in commanders]
    stuck_on_two = flooded = 0

    for _ in range(trials):
        mulligans = 0
        while True:
            rng.shuffle(library)
            hand = library[:7]
            if _keeps(hand, mulligans):
                break
            mulligans += 1
        kept_without_mulligan += mulligans == 0
        mulligan_counts[min(mulligans, 3)] += 1
        hand = _bottom(hand, max(0, mulligans - 1))
        hand_lands[sum(card.kind == "land" for card in hand)] += 1

        battlefield: list[SimCard] = []
        arriving: list[SimCard] = []  # gives mana from next turn
        lands_seen = sum(card.kind == "land" for card in hand)
        lands_played = 0
        cards_seen = len(hand)
        castable_on = [0] * len(commanders)
        for turn in range(turns):
            battlefield += arriving
            arriving = []
            drawn = library[7 + turn]
            hand.append(drawn)
            cards_seen += 1
            lands_seen += drawn.kind == "land"

            have = frozenset().union(*(card.colors for card in battlefield + arriving))
            options = [card for card in hand if card.kind == "land"] or [c for c in hand if c.kind == "flex"]
            if options:
                land = max(options, key=lambda card: (len((card.colors & wanted) - have), not card.tapped,
                                                      len(card.colors)))
                hand.remove(land)
                (arriving if land.tapped else battlefield).append(land)
                lands_played += 1
                land_drop_made[turn] += 1

            castable_now = [_payable(cost, pips, battlefield, 0) for _, cost, pips in commanders]
            spent = 0
            progress = True
            while progress:
                progress = False
                for card in sorted((c for c in hand if c.kind in ("rock", "dork", "ramp_spell")),
                                   key=lambda c: c.mana_value):
                    if _payable(card.mana_value, card.pips, battlefield, spent):
                        hand.remove(card)
                        spent += card.mana_value
                        (arriving if card.tapped else battlefield).append(card)
                        progress = True
                        break

            total = sum(card.amount for card in battlefield)
            lands_in_play[turn] += lands_played
            mana_available[turn] += total
            colors_now = frozenset().union(*(card.colors for card in battlefield))
            all_colors[turn] += wanted <= colors_now
            for index, (_, cost, pips) in enumerate(commanders):
                if not castable_on[index] and (castable_now[index] or _payable(cost, pips, battlefield, spent)):
                    castable_on[index] = turn + 1
            if turn == 3:
                stuck_on_two += lands_played <= 2
        flooded += lands_seen / cards_seen >= 0.6
        for index, turn_number in enumerate(castable_on):
            first_castable[index].append(turn_number)

    def rate(count: int) -> float:
        return round(count / trials, 4)

    report_commanders = []
    for (name, cost, _), turns_castable in zip(commanders, first_castable, strict=True):
        made = sorted(t for t in turns_castable if t)
        targets = [t for t in (cost, cost + 1, cost + 2) if 1 <= t <= turns]
        report_commanders.append({
            "name": name, "mana_value": cost,
            "castable_by_turn": {str(t): rate(sum(1 for m in made if m <= t)) for t in targets},
            "median_first_castable_turn": median(made) if len(made) > trials / 2 else None,
        })
    return {
        "policy": list(POLICY), "trials": trials, "turns": turns, "seed": seed,
        "opening_hand": {
            "kept_first_seven": rate(kept_without_mulligan),
            "mulligans": {label: rate(n) for label, n in zip(("0", "1", "2", "3+"), mulligan_counts, strict=True)},
            "lands_in_kept_hand": {str(n): rate(count) for n, count in enumerate(hand_lands) if count},
        },
        "by_turn": [{"turn": t + 1, "average_lands": round(lands_in_play[t] / trials, 2),
                     "made_land_drop": rate(land_drop_made[t]),
                     "average_mana": round(mana_available[t] / trials, 2),
                     "all_colors": rate(all_colors[t])} for t in range(turns)],
        "commanders": report_commanders,
        "stuck_on_two_lands_turn_four": rate(stuck_on_two),
        "flooded": {"rate": rate(flooded), "definition": f"lands are 60% or more of the cards seen by turn {turns}"},
    }
