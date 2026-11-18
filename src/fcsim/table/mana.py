"""Mana: what a player's permanents make and at what price, whether what is tapped pays a cost, and what a player could afford.

The table is told each card's mana cost and its mana abilities: what each makes, and everything it costs to use
(from the card data, not from reading the card; a token's from its definition). With that it can refuse {G}{G} paid
with one green source, which an auditor otherwise finds a turn later; it can tell which ability a tapped permanent
must have been used for, and so what else the payment cost (a Treasure is sacrificed, a Talisman tapped for a color
deals a damage); and it can tell a player what is castable, and pay for it, so that no model counts lands. Cost
reducers, alternative costs and mana from an effect are beyond it: a payment with a `note` is left to the auditor.

The pieces: a cost (`parse_cost`); a pool of floating mana; a permanent's `ways` of making mana; a `Use`, one way
of one source as a payment could use it; `pays` and `plan`, which check and find a payment; `settle`, which works
out how a payment a player wrote was made; and `affordable` and `payable_together` over a hand.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

from ..cards.model import tapped_for
from . import ledger, mechanics, rules, told
from .model import Game, Obj, TableError
from .told import Lookup

COLORS = "WUBRG"
_SYMBOL = re.compile(r"\{([^}]+)\}")
Cost = tuple[int, list[set[str]]]   # generic mana, and for every other symbol the ways of paying it (`parse_cost`)
FIXED_COST = r"(?:\{(?:[0-9]+|[WUBRGC])\})+"


def parse_cost(cost: str, x: int = 0) -> Cost | None:
    """(generic mana, one set of ways to pay per other symbol), or None for a cost the table does not
    understand. A way to pay is a kind of mana ("W", "C"), or a number: that much generic mana instead, as
    in {2/W}. Hybrid accepts any of its parts; Phyrexian mana may be life, so it asks nothing. Snow mana is
    one mana from a snow source, and the table is not told which sources are snow: it asks for one mana of
    any kind, since a payment wrongly let by is the auditor's to find and one wrongly refused cannot be made."""
    generic, colored = 0, []
    for symbol in _SYMBOL.findall(cost or ""):
        parts = symbol.upper().split("/")
        if "P" in parts:
            continue
        if parts in (["X"], ["S"]) or (len(parts) == 1 and parts[0].isdigit()):
            generic += x if parts == ["X"] else 1 if parts == ["S"] else int(parts[0])
        elif all(part in (*COLORS, "C") or part.isdigit() for part in parts):
            colored.append(set(parts))
        else:
            return None
    return generic, colored


LIFETIMES = ("step", "end_of_combat", "end_of_turn", "kept")
_SOONEST = ("step", "end_of_combat", "end_of_turn", "held", "kept")  # "held" is the table's own: see `empty_pools`


def outlasts(lifetime: str, other: str) -> bool:
    """Whether mana kept for `lifetime` stays longer than mana kept for `other`, the table's own "held" included."""
    return _SOONEST.index(lifetime) > _SOONEST.index(other)


def parse_mana(text) -> list[str] | None:
    """Mana written as "RRG", "{R}{R}{G}" or "2" (that much colorless): one symbol each, or None if it is not mana."""
    found = []
    for symbol in (_SYMBOL.findall(str(text)) or list(str(text).replace(" ", ""))):
        if symbol.isdigit():
            found += ["C"] * int(symbol)
        elif symbol.upper() in COLORS + "C":
            found.append(symbol.upper())
        else:
            return None
    return found or None


def _keeper(game: Game, seat: int) -> str | None:
    """The name of a permanent of this player whose continuous effect, as the ledger has it, speaks of unspent mana."""
    keeping = ledger.bearing(game, "unspent_mana", controller=seat)
    return game.objects[keeping[0]["source"]].name if keeping else None


def empty_pools(game: Game, *, entering: str | None) -> None:
    """Rule 500.4: unspent mana empties as each step ends. What an effect keeps longer goes when it says:
    as combat ends, or with the turn (`entering` is None when a new turn begins). Mana an effect says is
    never lost ("kept") stays.

    The table reads no card. As with the deaths it is sure of only while nothing on the ledger speaks of
    prevention, it empties a pool only while nothing of that player's speaks of unspent mana: with Ozai, the
    Phoenix King out ("if you would lose unspent mana, that mana becomes red instead") it twice emptied eight
    firebending mana. Such mana is "held": left alone, said so once, and gone with the first step that ends
    after the effect has."""
    for seat in game.seats:
        keeper = _keeper(game, seat.index) if rules.keeper_holds_mana(game) else None

        def goes(floating: list, keeper=keeper) -> bool:
            if floating[1] == "kept" and not rules.kept_mana_needs_keeper(game):
                return False
            if floating[1] in ("kept", "held"):
                # No mana is kept for ever: it is always some permanent's doing (Kruphix, Omnath, Leyline Tyrant, Ozai), and it
                # goes with the first step that ends after that permanent has. A pilot who said "kept" with Ozai out kept
                # four red through the phase Ozai died in, and the auditor had it removed a turn later.
                return keeper is None
            return entering is None or floating[1] == "step" or (floating[1] == "end_of_combat" and entering in ("main2", "end", "cleanup"))
        gone = [m for m in seat.pool if goes(m)]
        shown = "".join(f"{{{m[0]}}}" for m in gone)
        if gone and keeper:
            for floating in gone:
                floating[1] = "held"
            game.announcements.append(f"{seat.name}'s unspent {shown} would empty now, but {keeper} speaks of unspent mana, so the table leaves it: "
                                      "its controller removes or changes what that effect does not keep.")
        elif gone:
            seat.pool = [m for m in seat.pool if not goes(m)]
            game.announcements.append(f"{seat.name}'s unspent {shown} empties from their mana pool.")


def spend(game: Game, seat: int, wanted: list[str]) -> None:
    """Take this mana out of the seat's pool, the soonest to empty first."""
    pool = game.seats[seat].pool
    for color in wanted:
        held = sorted((m for m in pool if m[0] == color), key=lambda m: _SOONEST.index(m[1]))
        if not held:
            floating = "".join(f"{{{m[0]}}}" for m in pool) or "nothing"
            raise TableError("not_in_pool", f"You have no {{{color}}} floating: your mana pool holds {floating}.")
        pool.remove(held[0])




# ---- a permanent's ways of making mana -------------------------------------------------------------------------------

def of_a_kind(type_line: str, kinds: list[list[str]] | None) -> bool:
    """Whether a type line is of one of these kinds, each kind the words the line must have: [["artifact"], ["Elf",
    "creature"]] is an artifact or an Elf creature. No kinds at all is any card. It is how the card data tells the table
    what a sentence of a card is about, so that the table matches words and reads no sentence. A kind the card named in
    the plural reaches here less its last letter, whatever its plural is ("Elve", "Mercenarie"): it is the word of
    the line whose plural it was."""
    line = set(re.findall(r"[a-z'-]+", str(type_line or "").lower()))

    def named(word: str) -> bool:
        return word in line or any(word + "s" in (has + "es", has[:-1] + "ies" if has.endswith("y") else "", has[:-1] + "ves" if has.endswith("f") else "",
                                                  has[:-2] + "ves" if has.endswith("fe") else "") for has in line)
    return not kinds or any(all(named(str(word).lower()) for word in kind) for kind in kinds)


def ways(game: Game, obj: Obj, lookup: Lookup | None) -> list[dict]:
    """The mana abilities of a permanent as the table was told them (`mana` in what is known of it; what each says is
    described at `cards.model.mana_abilities`). Where it was told only what tapping the card gives (`produces` and
    `mana_amount`), that is one ability with no cost but the tap."""
    known = told.known(obj, lookup)
    if rules.modal_lands(game) and "front_mana" in known:
        return known["front_mana"]
    if known.get("mana") is not None:
        return known["mana"]
    return [tapped_for(list(known["produces"]), int(known.get("mana_amount") or 1))] if known.get("produces") else []


def made(game: Game, obj: Obj, way: dict) -> tuple[frozenset[str], ...]:
    """The mana one ability gives on this board, one entry a mana, each the colors it can be. An amount "for each Swamp
    you control" is counted from the type lines of its controller's permanents, which is the least it is (an effect that
    makes other lands Swamps is beyond the table); any other amount that varies is one; and an ability with a condition on
    activating it is never counted for more than one mana over what it takes."""
    units = [frozenset(unit) for unit in way["makes"]]
    if way.get("per") is not None:
        mine = (game.objects[i] for i in game.battlefield if game.objects[i].controller == obj.controller)
        units = units[:1] * sum(1 for other in mine if not other.phased_out and not other.face_down and of_a_kind(other.type_line, way["per"]))
    return tuple(units[:way["mana_in"] + 1] if way.get("conditional") else units)


def fits(way: dict, card: dict | None) -> bool:
    """Whether mana from this ability, which may be spent only on some things, is known to pay for this card: the card
    data gives the kinds of spell the mana is certain to cast (`spells`), and the card is of one of them (`of_a_kind`).
    A restriction about anything else (a chosen type, a mana value, where the spell is cast from) names no kind, and is
    never known to fit."""
    kinds = [kind for kind in way.get("spells") or [] if kind]
    return bool(kinds) and of_a_kind((card or {}).get("type_line"), kinds)


def price(way: dict) -> list[str]:
    """What using an ability costs beside the tap and the mana it takes, in words: the costs the table pays itself."""
    return [*(["it is sacrificed"] if way["sacrifice"] else []), *([f"{way['life']} life is paid"] if way["life"] else []),
            *([f"it deals {way['damage']} damage to its controller"] if way["damage"] else [])]


def _burden(way: dict | None) -> tuple[int, int, int]:
    """How dear an ability is to use, for choosing between them: a permanent lost, then life, then anything left to do by hand."""
    return (int(way["sacrifice"]), way["life"] + way["damage"], len(way["riders"])) if way else (0, 0, 0)


def source(game: Game, obj: Obj, lookup: Lookup | None) -> dict | None:
    """What this permanent gives when it is used for mana, at the most and net of the mana its own ability takes:
    {"colors", "amount"}; None if it makes none the table knows of, or none without a cost only its player can pay
    ("Tap an untapped creature you control"). A token is read from its definition, and a Treasure defined by nothing
    but its name is the one rule 111.10a defines."""
    found = [way for way in ways(game, obj, lookup) if not way["owed"]]
    if not found:
        return None
    return {"colors": {color for way in found for color in way["colors"]}, "amount": max(0, *(len(made(game, obj, way)) - way["mana_in"] for way in found))}


@dataclass(frozen=True, eq=False)
class Use:
    """One way of getting mana for a payment: one ability of one permanent, or one mana floating in a pool."""
    slot: int                           # what is used up: the permanent's id, or a number below zero for a floating mana
    units: tuple[frozenset[str], ...]   # the mana it gives, each as the colors it can be
    way: dict | None = None             # the ability, as the card data has it; None for floating mana
    floating: str | None = None         # the color of a floating mana
    fits: frozenset[int] | None = None  # where its mana may be spent only on some things: the bills it may pay toward

    @classmethod
    def plain(cls, slot: int, colors, amount: int = 1) -> Use:
        """A use with no cost that gives this much mana, each of any of these colors: a land tapped, as a planner sees it."""
        return cls(slot, (frozenset(colors),) * amount)

    @property
    def id(self) -> int | None:
        return self.slot if self.slot > 0 else None

    @property
    def mana_in(self) -> int:
        return self.way["mana_in"] if self.way else 0

    @property
    def net(self) -> int:
        return len(self.units) - self.mana_in

    @property
    def colors(self) -> frozenset[str]:
        return frozenset().union(*self.units)

    @property
    def kind(self) -> tuple:
        """What a planner needs to tell two uses apart: one Island is as good as another."""
        return self.units, self.mana_in, _burden(self.way), self.fits


def _floating(pool: list) -> list[Use]:
    return [Use(-(n + 1), (frozenset({m[0]}),), floating=m[0]) for n, m in enumerate(pool)]


def usable(game: Game, seat: int, lookup: Lookup | None) -> list[tuple[Obj, dict, tuple[frozenset[str], ...]]]:
    """Every mana ability a seat could use now and the table could pay for whole, as (permanent, ability, the mana it
    gives): its cost is the tap, mana, life or the permanent itself, and nothing only its player can pay. An ability
    that taps needs its permanent untapped, and on a creature not there since its controller's turn began, haste
    (`mechanics.summoning_sick`). One that
    sacrifices its permanent is counted only where the table carries the sacrifice out (`rules.sources_pay`): before
    that a Treasure was its player's to sacrifice, and no mana the table offered. An ability that neither taps nor
    sacrifices could be used any number of times, which is a judgement, and is left out."""
    found = []
    for obj in (game.objects[i] for i in game.battlefield):
        if obj.controller != seat or obj.phased_out:
            continue
        sick = mechanics.summoning_sick(game, obj, lookup)
        for way in ways(game, obj, lookup):
            if way["owed"] or not (way["taps"] or way["sacrifice"]) or (way["taps"] and (obj.tapped or sick)) or (way["sacrifice"] and not rules.sources_pay(game)):
                continue
            units = made(game, obj, way)
            if units:
                found.append((obj, way, units))
    return found


def uses(game: Game, seat: int, lookup: Lookup | None, *, paying: list[dict | None] | tuple = (), ready: list | None = None) -> list[Use]:
    """The mana a seat could spend right now, as the uses a `plan` chooses among: every usable ability of its
    permanents (`usable`, or `ready` where a caller has that already), and each mana floating in its pool.

    Mana that may be spent only on some things (Myr Reservoir, Smokebraider) is offered only toward cards it is known to
    pay for: `paying` is what the table was told of each card to be paid for, one bill each, and such a use `fits` the
    bills of the cards its mana is certain to cast; without `paying` it is no use at all. So nothing is called
    affordable on mana that cannot be spent on it; what a player then taps is a payment, and a payment is not refused
    on a restriction."""
    found = []
    for obj, way, units in usable(game, seat, lookup) if ready is None else ready:
        allowed = frozenset(bill for bill, card in enumerate(paying) if fits(way, card)) if way["restricted"] else None
        if allowed is None or allowed:
            found.append(Use(obj.id, units, way, fits=allowed))
    return found + _floating(game.seats[seat].pool)


# ---- paying a cost ---------------------------------------------------------------------------------------------------

def pays(cost: Cost, used: list[Use]) -> bool:
    """Can these uses, all of them made, produce the cost and the mana their own abilities take? Small enough to try
    every assignment."""
    generic, colored = cost[0] + sum(use.mana_in for use in used), cost[1]
    pool = [unit for use in used for unit in use.units]
    if len(pool) < generic + len(colored):
        return False  # every symbol takes at least one mana, however it is paid

    def place(index: int, free: list[frozenset[str]], owed: int) -> bool:
        if index == len(colored):
            return len(free) >= owed
        return any(place(index + 1, free[:i] + free[i + 1:], owed) for i, colors in enumerate(free) if colors & colored[index]) \
            or any(place(index + 1, free, owed + int(way)) for way in colored[index] if way.isdigit())
    return place(0, sorted(pool, key=len), generic)


def need_of(costs: list[Cost | None]) -> dict[str, int]:
    """How many symbols of each color these costs have: what the cards a payment is not for would want kept."""
    need: dict[str, int] = {}
    for cost in costs:
        for color in (way for pip in (cost[1] if cost else []) for way in pip if not way.isdigit()):
            need[color] = need.get(color, 0) + 1
    return need


def _put(row: tuple, index: int, value) -> tuple:
    return row[:index] + (value,) + row[index + 1:]


def plan(bills: list[Cost], available: list[Use], *, need: dict[str, int] | None = None) -> list[list[Use]] | None:
    """Which of the uses pay these costs, one list of uses for each: a source pays toward one cost only, since a payment
    taps it for one spell, and is used in one way. None if they cannot all be paid.

    What is spent first is what will be missed least, in this order: mana already floating; an ability that costs
    nothing over one that costs life, and that over one that costs its permanent; mana that may be spent on little
    else; then the colors the cards not being paid for want least (`need`: symbols of each color among them), so that
    generic mana is not paid with the one Forest another card in hand is waiting for; then a source of one color over
    one of several, and a small one over a large. Nothing is tapped that the cost is paid as well without (`_needed`).
    The same board and the same costs give the same payment."""
    need = need or {}

    def rank(use: Use) -> tuple:
        return (*_burden(use.way), use.floating is None, use.fits is None, sum(need.get(color, 0) for color in use.colors), len(use.colors), len(use.units))
    order = sorted(available, key=rank)
    most: dict[int, int] = {}
    for use in order:
        most[use.slot] = max(most.get(use.slot, 0), use.net)
    if sum(most.values()) < sum(generic + len(colored) for generic, colored in bills):
        return None  # every symbol takes at least one mana, however it is paid
    pips = [(bill, pip) for bill, (_, colored) in enumerate(bills) for pip in colored]
    for color in {next(iter(pip)) for _, pip in pips if len(pip) == 1}:  # nor are there more symbols of one color than mana of it
        if sum(1 for _, pip in pips if pip == {color}) > sum(max((sum(1 for unit in use.units if color in unit) for use in order if use.slot == slot), default=0) for slot in most):
            return None

    def generic(free: list[Use], taken: tuple, spare: tuple, debt: tuple) -> list[list[Use]] | None:
        paid = [list(chosen) for chosen in taken]
        for bill, (owed, _) in enumerate(bills):
            owed, index = owed + debt[bill] - len(spare[bill]), 0
            while owed > 0 and index < len(free):
                use = free[index]
                if use.net > 0 and (use.fits is None or bill in use.fits):
                    paid[bill].append(use)
                    owed, free = owed - use.net, [other for other in free if other.slot != use.slot]
                else:
                    index += 1
            if owed > 0:
                return None
        return paid

    def place(index: int, free: list[Use], taken: tuple, spare: tuple, debt: tuple) -> list[list[Use]] | None:
        if index == len(pips):
            return generic(free, taken, spare, debt)
        bill, pip = pips[index]
        for i, unit in enumerate(spare[bill]):  # mana a source already tapped for this cost has over
            if unit & pip and unit not in spare[bill][:i]:
                found = place(index + 1, free, taken, _put(spare, bill, spare[bill][:i] + spare[bill][i + 1:]), debt)
                if found is not None:
                    return found
        tried = set()  # one Island is as good as another: a kind of use that failed here is not tried again
        for use in free:
            matching = list(dict.fromkeys(unit for unit in use.units if unit & pip)) if use.fits is None or bill in use.fits else []
            if not matching or use.kind in tried:
                continue
            tried.add(use.kind)
            for unit in matching:
                over = list(use.units)
                over.remove(unit)
                found = place(index + 1, [other for other in free if other.slot != use.slot], _put(taken, bill, (*taken[bill], use)),
                              _put(spare, bill, (*spare[bill], *over)), _put(debt, bill, debt[bill] + use.mana_in))
                if found is not None:
                    return found
        for way in sorted(w for w in pip if w.isdigit()):  # {2/W} with no white to be had: two of anything
            found = place(index + 1, free, taken, spare, _put(debt, bill, debt[bill] + int(way)))
            if found is not None:
                return found
        return None
    found = place(0, order, ((),) * len(bills), ((),) * len(bills), (0,) * len(bills))
    return None if found is None else [_needed(bill, used) for bill, used in zip(bills, found, strict=True)]


def _needed(cost: Cost, used: list[Use]) -> list[Use]:
    """A payment without the uses the cost is paid as well without. Sources are taken smallest first, so {2} was paid
    with a Forest and then a Sol Ring, three mana for two, and the mana over was lost."""
    kept = list(used)
    for use in used:
        rest = [other for other in kept if other is not use]
        if pays(cost, rest):
            kept = rest
    return kept


def fixed_payment(cost: Cost, available: list[Use]) -> tuple[list[Use], str] | None:
    """Plan an unrestricted, fixed resolution cost and return the mana left over. A filter needs mana up front."""
    proposed = plan([cost], available)
    if proposed is None:
        return None
    chosen = proposed[0]
    need = need_of([cost])

    def settle_fixed(uses: list[Use]) -> tuple[list[Use], str] | None:
        units = []
        for use in sorted(uses, key=lambda u: u.mana_in):
            if use.mana_in:
                if len(units) < use.mana_in:
                    return None
                units.sort(key=lambda colors: (sum(need.get(c, 0) for c in colors), len(colors)))
                del units[:use.mana_in]
            units.extend(use.units)
        # Each unit already produced can now pay just one symbol. Use the usual colour assignment.
        spent = plan([cost], [Use.plain(i, colors) for i, colors in enumerate(units, 1)])
        if spent is None:
            return None
        slots = {use.slot for use in spent[0]}
        change = "".join(min(colors, key=(COLORS + "C").index) for i, colors in enumerate(units, 1) if i not in slots)
        return uses, change

    if settled := settle_fixed(chosen):
        return settled
    # The net-mana estimate may have counted a Signet without the mana to start it. Try direct sources first,
    # then fund the proposed filters from additional sources. Keep only the ones actually needed.
    direct = [u for u in available if not u.mana_in]
    alternative = plan([cost], direct)
    if alternative is not None:
        return settle_fixed(alternative[0])
    slots = {use.slot for use in chosen}
    for use in sorted(direct, key=lambda u: (_burden(u.way), u.floating is None, len(u.units))):
        if use.slot in slots:
            continue
        slots.add(use.slot)
        chosen.append(use)
        if settled := settle_fixed(chosen):
            for used in list(reversed(chosen)):
                if smaller := settle_fixed([u for u in settled[0] if u is not used]):
                    settled = smaller
            return settled
    return None


@dataclass
class Settled:
    """How a payment a player wrote was made, as far as the table can tell (`settle`)."""
    short: bool = False                                           # no way of using what was tapped makes the cost
    used: dict[int, dict] = field(default_factory=dict)           # by permanent: the ability it was used for
    unsure: dict[int, list[dict]] = field(default_factory=dict)   # by permanent: the abilities it may have been, where their costs differ


_ASSIGNMENTS = 4096  # more ways than this of having used what was tapped are not tried: the table then says it cannot tell


def settle(game: Game, cost: Cost | None, tapped: list[Obj], floating: list[str], lookup: Lookup | None) -> Settled:
    """Which of its mana abilities each permanent tapped in a payment was used for, and so what the payment cost besides.

    A permanent with one mana ability was used for that one. Among several (a Talisman's colorless and its color with a
    damage) the cost decides, where the table knows it (`cost`: None for a payment with a note, or for a cost it was
    not told): the payment is taken to have been made in the way that costs least, if one way costs least in permanents,
    life and damage at once. What a player may have meant beyond that is theirs to say. Where no way of using what was
    tapped makes the cost, the payment is `short`. Where the table cannot tell (it lacks the cost, an amount varies with
    the board, the ways that pay cost differently and none is least), an ability is settled only for a permanent whose
    abilities all cost the same, and the others are `unsure`."""
    result = Settled()
    possible = {obj.id: [way for way in known if way["taps"]] or known for obj in tapped for known in [ways(game, obj, lookup)]}
    count = 1
    for found in possible.values():
        count *= len(found)
    if cost is not None and 0 < count <= _ASSIGNMENTS and not any(way["varies"] for found in possible.values() for way in found):
        objs = {obj.id: obj for obj in tapped}
        pool = _floating([[color] for color in floating])
        valid = [dict(zip(possible, chosen, strict=True)) for chosen in itertools.product(*possible.values())
                 if pays(cost, [*(Use(i, made(game, objs[i], way), way) for i, way in zip(possible, chosen, strict=True)), *pool])]
        if not valid:
            result.short = True
            return result

        def spent(chosen: dict[int, dict]) -> tuple[int, int, int]:
            return (sum(way["sacrifice"] for way in chosen.values()), sum(way["life"] for way in chosen.values()), sum(way["damage"] for way in chosen.values()))
        least = tuple(min(spent(chosen)[part] for chosen in valid) for part in range(3))
        cheapest = [chosen for chosen in valid if spent(chosen) == least]
        if cheapest and len({frozenset(i for i, way in chosen.items() if way["sacrifice"]) for chosen in cheapest}) == 1:
            result.used = cheapest[0]
            return result
        possible = {i: [way for way in found if any(chosen[i] is way for chosen in valid)] for i, found in possible.items()}
    for i, found in possible.items():
        if len({(way["sacrifice"], way["life"], way["damage"], *way["owed"]) for way in found}) == 1:
            result.used[i] = found[0]
        elif found:
            result.unsure[i] = found
    return result


# ---- what a hand's cards cost, and what the mana ready pays for ------------------------------------------------------

def cost_of(card: dict | None, tax: int = 0, *, x: int | None = None) -> Cost | None:
    """What casting a card costs in mana, as far as the table was told, with its commander tax: None for a card it knows
    nothing of, one whose cost it cannot read, and one with no mana cost printed, which is a cost nobody can pay (rule
    202.1b: a land, a card that can only be suspended). `x` is the X its player declared. Asked without one, a spell
    with {X} in its cost is costed at X = 1, the least worth asking about: at X = 0 every such spell was affordable,
    and a card with no mana cost was castable for nothing."""
    printed = str((card or {}).get("mana_cost") or "")
    cost = parse_cost(printed, (1 if "{X}" in printed.upper() else 0) if x is None else x) if printed else None
    return (cost[0] + tax, cost[1]) if cost is not None else None


def beside(game: Game, seat: int, cost: Cost, card: dict | None, cards: list[tuple[str, dict | None, int]], lookup: Lookup | None, *,
           spent: frozenset[int] | set[int] = frozenset()) -> list[Cost | None]:
    """The costs a payment for one card (`cost`, and what the table was told of it) should leave the colors for: of
    `cards` (as for `affordable`), those that could be paid for beside it, since mana left untapped is of use to no
    other; all of them where none could. A card too dear to cast this turn used to count: with six green symbols held
    and unpayable, {1} was paid with the Plains that the white card beside it needed. `spent` are the uses
    (`Use.slot`) already taken."""
    costs = [(cost_of(other, tax), other) for _, other, tax in cards]
    ready = usable(game, seat, lookup)

    def fits_beside(other_cost: Cost | None, other: dict | None) -> bool:
        available = [use for use in uses(game, seat, lookup, paying=[card, other], ready=ready) if use.slot not in spent]
        return other_cost is not None and plan([cost, other_cost], available) is not None
    return [other_cost for other_cost, other in costs if fits_beside(other_cost, other)] or [other_cost for other_cost, _ in costs]


def affordable(game: Game, seat: int, cards: list[tuple[str, dict | None, int]], lookup: Lookup | None) -> list[tuple[str, list[Use]]]:
    """Of `cards` (name, what the table was told, commander tax), those the seat's ready mana could pay for right now,
    before any cost changes, each with the payment the table would make (`plan`): one that leaves the other cards of
    `cards` the colors they want."""
    ready, costs = usable(game, seat, lookup), [cost_of(card, tax) for _, card, tax in cards]
    found = []
    for index, (name, card, _) in enumerate(cards):
        paid = plan([costs[index]], uses(game, seat, lookup, paying=[card], ready=ready), need=need_of(costs[:index] + costs[index + 1:])) \
            if costs[index] is not None else None
        if paid is not None:
            found.append((name, paid[0]))
    return found


def reach(game: Game, seat: int, cost: Cost | None, card: dict | None, lookup: Lookup | None, *, ready: list | None = None) -> str | None:
    """How a seat's ready mana stands to one card's cost: "payable" (`plan` finds a payment), "colours" (there is as much
    mana as the cost has symbols, and no payment: the colours are not there) or "short" (too little mana). None for a
    card with no cost that can be paid (`cost_of`). The mana counted is what could go toward this card: mana that may
    be spent only on some things counts where the card is one of them."""
    if cost is None:
        return None
    available = uses(game, seat, lookup, paying=[card], ready=ready)
    if plan([cost], available) is not None:
        return "payable"
    most: dict[int, int] = {}
    for use in available:
        most[use.slot] = max(most.get(use.slot, 0), use.net)
    return "colours" if sum(most.values()) >= cost[0] + len(cost[1]) else "short"


def together(game: Game, seat: int, cards: list[tuple[str, dict | None, int]], lookup: Lookup | None, *, others: list[tuple[str, dict | None, int]] | tuple = (),
             ready: list | None = None) -> list[list[Use]] | None:
    """The payments that pay for all of `cards` (as for `affordable`) at once, one for each in the order given and no
    source in two of them; None if the seat's ready mana cannot. `others` are the cards not being paid for, whose colors
    the payments leave where they can."""
    costs = [cost_of(card, tax) for _, card, tax in cards]
    if None in costs:
        return None
    return plan(costs, uses(game, seat, lookup, paying=[card for _, card, _ in cards], ready=ready), need=need_of([cost_of(card, tax) for _, card, tax in others]))


def payable_together(game: Game, seat: int, cards: list[tuple[str, dict | None, int]], lookup: Lookup | None, *, among: int = 10) -> list[list[str]]:
    """The largest sets of `cards` (as for `affordable`) that the seat's ready mana could pay for together, each a list
    of names: every set that can be paid for and is part of no larger one that can. A card that cannot be paid for
    alone is in none, and a set of one is a card that fits with nothing else.

    Paid for together means a payment for each and no source in two of them (`together`), which is how a player will
    have to pay: a land tapped for one spell gives nothing to the next. Mana that may be spent only on some things goes
    only toward the cards it is known to fit. The search is every subset of the cards that can be paid for alone,
    largest first, so it is bounded by `among`: only the first that many such cards are considered, 2**among plans at
    the very worst. With ten cards that is a few milliseconds, since a set too large for the mana is dismissed by
    counting and `plan` tries one source of each kind; it can return as many as 252 sets, of which a caller shows a few."""
    ready = usable(game, seat, lookup)
    alone = [card for card in cards if together(game, seat, [card], lookup, ready=ready) is not None][:among]
    found: list[frozenset[int]] = []
    for size in range(len(alone), 0, -1):
        for chosen in itertools.combinations(range(len(alone)), size):
            if not any(set(chosen) <= larger for larger in found) and together(game, seat, [alone[i] for i in chosen], lookup, ready=ready) is not None:
                found.append(frozenset(chosen))
    return [[alone[i][0] for i in sorted(chosen)] for chosen in found]
