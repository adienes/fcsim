"""A payment: what a player taps and spends for a cost, whether that makes the cost, and what it costs besides.

A payment is `{"tap": [permanents], "pool": "RR", "note": "..."}`, or the word "auto", for which the table chooses
the permanents itself (`mana.plan`) and writes the payment it made into the call, so that the journal holds what
was tapped and not how it was chosen. The table checks that what is tapped makes the cost, where it knows the cost
and no note says something else pays or changes it. And since a mana ability can cost more than a tap, the table
works out which ability each permanent was used for (`mana.settle`) and pays what it can verify as part of the same
act: a Treasure is sacrificed, life is paid, a Talisman tapped for a color deals its damage. What it cannot verify it
leaves, and says in the result what the player still owes. What it charged and said is written into the call as well
(`paid`, `owed`, `later`), and a replay charges that again without working it out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import ledger, mana, mutations, rules, triggers
from .model import Game, Obj, TableError
from .told import Lookup


_SYMBOLS = re.compile(r"(?:\{[^}]+\})+")
_WRITTEN = ("tap", "pool", "note")  # what a player writes in a payment; `auto`, `paid` and `owed` are the table's own record of one it made


@dataclass
class Paid:
    words: str = ""                                    # for the line of the log that tells the cast: "tapping Island, Treasure"
    told: list[str] = field(default_factory=list)      # what the table did besides, and what the mana made carries with it, a sentence each
    owed: list[str] = field(default_factory=list)      # what the payment's player still has to pay or do, for the result and the auditor


def bill(card: dict | None, *, x: int = 0, tax: int = 0) -> mana.Cost | None:
    """What casting a card costs in mana, as far as the table was told: None for a card it knows nothing of, one whose
    cost it cannot read, and one with no mana cost printed."""
    cost = mana.parse_cost(card.get("mana_cost") or "", x) if card and card.get("mana_cost") else None
    return (cost[0] + tax, cost[1]) if cost is not None else None


def stated(ability: str, x: int = 0) -> mana.Cost | None:
    """The mana in the cost an ability's own text states ("{2}{U}, {T}: Draw a card."), or None where the text does not
    begin with a cost the table can read ("Equip {2}", "Cycling {2} ({2}, Discard this card: Draw a card.)"). The text
    is its player's word for the ability; the auditor reads it against the card."""
    cost, colon, _ = ability.partition(":")
    if not colon or "(" in cost or not cost.lstrip().startswith("{"):
        return None
    return mana.parse_cost("".join(part for part in cost.split(",") if _SYMBOLS.fullmatch(part.strip())).replace("{T}", "").replace("{Q}", ""), x)


def _squeezed(text: str) -> str:
    return re.sub(r"[\s.]+", "", text).casefold()


def ability_of(game: Game, source: Obj, text: str, lookup: Lookup | None) -> dict | None:
    """The mana ability of `source` that the text of an activation names, where the table can tell: the one printed
    that way, or the only one with that cost, or the only one it has."""
    found = mana.ways(game, source, lookup)
    for same in ([way for way in found if _squeezed(way["text"]) == _squeezed(text)], [way for way in found if _squeezed(way["cost"]) == _squeezed(text.partition(":")[0])], found):
        if len(same) == 1:
            return same[0]
    return None


def _own(game: Game, seat: int, obj_id: int) -> Obj:
    obj = mutations.get(game, obj_id)
    if obj.zone != "battlefield" or obj.controller != seat:
        raise TableError("not_yours", "You can only pay with a permanent you control.")
    return obj


def _mana(colors) -> str:
    return "".join(f"{{{color}}}" for color in colors)


def _shortfall(game: Game, name: str, shown: str, tapped: list[Obj], floating: list[str], lookup: Lookup | None) -> TableError:
    # In the third pod {2}{G}{G} was paid with Swamp, Swamp, Rogue's Passage and a Forest, and the auditor found it a turn later.
    def gives(obj: Obj) -> str:
        most = max((mana.made(game, obj, way) for way in mana.ways(game, obj, lookup)), key=len)
        colors = sorted({color for way in mana.ways(game, obj, lookup) for color in way["colors"]}, key=(mana.COLORS + "C").index)
        return "/".join(colors) + (f" x{len(most)}" if len(most) > 1 else "")
    had = ", ".join([*map(gives, tapped), *floating]) or "nothing"
    return TableError("cannot_pay", f"{name}: {shown} cannot be paid with what you tapped ({had}). Tap sources that can make it; or if something else pays "
                                    "or changes the cost (a cost reducer, mana an effect gives), say what in the payment's `note`.")


def _chosen(game: Game, seat: int, name: str, cost: mana.Cost | None, shown: str, card: dict | None, lookup: Lookup | None, others: list[mana.Cost | None],
            source: Obj | None) -> list[mana.Use]:
    """The payment the table makes by itself for "auto": see `mana.plan` for what it spends first."""
    if cost is None:
        raise TableError("cannot_pay", f"The table does not know what {name} costs in mana, so it cannot choose the payment: give `tap` and `pool` yourself.")
    available = [use for use in mana.uses(game, seat, lookup, paying=[card]) if source is None or use.id != source.id]
    found = mana.plan([cost], available, need=mana.need_of(others))
    if found is None:
        raise TableError("cannot_pay", f"{name}: your untapped mana and your pool cannot pay {shown}, as far as the table can tell. If something else pays or "
                                       "changes the cost, give the payment yourself, with a `note` saying what.")
    return found[0]


def pay(game: Game, seat: int, args: dict, *, name: str, cost: mana.Cost | None, shown: str = "", card: dict | None = None, lookup: Lookup | None,
        replaying: bool = False, others: list[mana.Cost | None] | tuple = (), source: Obj | None = None, ability: dict | None = None) -> Paid:
    """Make the payment of a cast or an activation, `args["payment"]`, for `cost` (None where the table does not know
    it; `shown` is how the cost is written, for a refusal). `card` is what the table was told of a card being cast and
    `others` the costs of the cards its player holds beside it. `source` is the permanent whose ability is activated,
    which an automatic payment does not tap for mana; with `ability`, the mana ability of it that is being activated
    (`ability_of`), the table pays what that costs beside mana too, the tap included. The payment as it was made is
    left in `args`, for the journal."""
    payment = args.get("payment") or {}
    used: dict[int, dict] | None = None
    stray = [key for key in payment if key not in _WRITTEN] if isinstance(payment, dict) and not replaying else []
    if stray:
        raise TableError("bad_arguments", f"A payment has `tap`, `pool` and `note`, or is the word \"auto\": it has no {', '.join(f'`{key}`' for key in stray)}. "
                                          "Whatever else is paid, say in `note` and carry out yourself. Nothing was done.")
    if payment == "auto":
        chosen = _chosen(game, seat, name, cost, shown, card, lookup, list(others), source)
        used = {use.slot: use.way for use in chosen if use.way is not None}
        pool = "".join(use.floating for use in chosen if use.floating)
        payment = {"tap": list(used), **({"pool": pool} if pool else {}), "auto": True}
    tapped = [_own(game, seat, i) for i in payment.get("tap", [])]
    for index, obj in enumerate(tapped):
        if obj.tapped or obj in tapped[:index]:
            raise TableError("already_tapped", f"{obj.name} is already tapped.")
    floating = mana.parse_mana(payment["pool"]) if payment.get("pool") else []
    if floating is None:
        raise TableError("bad_mana", "`pool` is the floating mana you spend, such as \"RR\" or \"{R}{R}\".")
    result = Paid()
    if replaying and not (rules.sources_pay(game) and "paid" not in payment):
        charges, result.owed, later = payment.get("paid", []), list(payment.get("owed", [])), list(payment.get("later", []))  # a journal holds what was charged
    else:
        settled = mana.Settled(used=used) if used is not None else mana.settle(game, cost if tapped or floating else None, tapped, floating, lookup)
        if settled.short and not payment.get("note") and not replaying:
            raise _shortfall(game, name, shown, tapped, floating, lookup)
        if settled.short:
            # A note says something else pays or changes the cost, and the sums are the auditor's. Where what was tapped makes
            # the cost as printed all the same, the note changed nothing the table counts, and the abilities used are settled
            # as for any payment; where it does not, the table cannot tell what each permanent was tapped for.
            settled = mana.settle(game, None, tapped, floating, lookup)
        charges, later = [], []
        if rules.sources_pay(game):
            own = ability is not None and source is not None and source not in tapped
            if own and ability["taps"] and source.tapped and not replaying:
                raise TableError("already_tapped", f"{source.name} is already tapped, and this ability taps it.")
            ways = settled.used | ({source.id: ability} if own else {})
            charges, result.owed = _charges(game, seat, [*tapped, *([source] if own else [])], ways, settled.unsure, lookup)
            charges = [*([{"obj": source.id, "tap": True}] if own and ability["taps"] else []), *charges]
            later = [f"{_name(obj)}'s mana: {' '.join(ways[obj.id]['later'])}" for obj in [*tapped, *([source] if own else [])] if ways.get(obj.id, {}).get("later")]
            payment |= {"paid": charges, "owed": list(result.owed), **({"later": later} if later else {})} if charges or result.owed or later else {}
    if payment:
        args["payment"] = payment
    for obj in tapped:
        obj.tapped = True
    mana.spend(game, seat, floating)
    result.words = "; ".join(([f"tapping {', '.join(_name(o) for o in tapped)}"] if tapped else [])
                             + ([f"spending {_mana(floating)} from their mana pool"] if floating else [])
                             + ([str(payment["note"])] if payment.get("note") else []))
    result.told = _charge(game, seat, charges) + later
    return result


def _name(obj: Obj) -> str:
    return obj.name if obj.public else "a face-down card" if obj.face_down else "a card"


def _charges(game: Game, seat: int, used_up: list[Obj], used: dict[int, dict], unsure: dict[int, list[dict]], lookup: Lookup | None) -> tuple[list[dict], list[str]]:
    """What the abilities a payment used cost beside the tap, as the charges the table makes ({"obj", and one of
    "life", "damage" with the life it "loses", "sacrifice"}) and the sentences for what it leaves to the player."""
    charges, owed = [], []
    for obj in used_up:
        way = used.get(obj.id)
        if obj.id in unsure:
            could = "; or ".join(f"\"{w['cost']}\" for {_mana(w['colors'])}" + (f" ({', '.join(mana.price(w))})" if mana.price(w) else "") for w in unsure[obj.id])
            owed.append(f"{_name(obj)} has more than one mana ability, and the table cannot tell from this payment which was used: {could}. "
                        "What the one you used costs beside the tap is yours to pay.")
        if way is None:
            continue
        several = len(mana.ways(game, obj, lookup)) > 1
        if way["life"]:
            lost = ledger.adjusted(game, ledger.would(game, "life", seat=seat, amount=way["life"], delta=-way["life"]))
            if lost.unsure:
                owed.append(f"{_name(obj)}'s mana costs {way['life']} life, which the table has not taken ({lost.unsure}): it is yours to pay.")
            else:
                charges.append({"obj": obj.id, "life": lost.amount})
        if way["damage"]:
            dealt = ledger.adjusted(game, ledger.would(game, "damage", seat=seat, obj=obj, amount=way["damage"], combat=False, to="player", to_player=seat, target_id=None))
            lost = ledger.adjusted(game, ledger.would(game, "life", seat=seat, amount=dealt.amount, delta=-dealt.amount)) if not dealt.unsure else dealt
            if lost.unsure:
                owed.append(f"{_name(obj)} deals {way['damage']} damage to you as it makes this mana, which the table has not dealt ({lost.unsure}): it is yours to apply.")
            elif dealt.amount > 0:
                charges.append({"obj": obj.id, "damage": dealt.amount, "loses": lost.amount, **({"needed": True} if several else {})})
        if way["sacrifice"]:
            kept = ledger.reason(game, "death") if obj.token is None else None  # a token ceases to exist wherever it would go
            if kept:
                owed.append(f"{_name(obj)} is sacrificed for its mana, and the table has not moved it ({kept}): put it where it goes.")
            else:
                charges.append({"obj": obj.id, "sacrifice": True})
        if way["owed"]:
            owed.append(f"{_name(obj)}: the ability also costs \"{', '.join(way['owed'])}\", which the table has not paid: it is yours to pay.")
        if way["riders"]:
            owed.append(f"{_name(obj)}: the ability also says \"{' '.join(way['riders'])}\" That is yours to carry out.")
    return charges, owed


def _charge(game: Game, seat: int, charges: list[dict]) -> list[str]:
    """Make the charges of a payment (`_charges`), life and damage before any sacrifice, and say each in a sentence."""
    player, said = game.seats[seat], []
    for charge in sorted(charges, key=lambda charge: bool(charge.get("sacrifice"))):
        obj = mutations.get(game, charge["obj"])
        name = _name(obj)
        if charge.get("tap"):
            obj.tapped = True
            said.append(f"{name} is tapped for it.")
        if "life" in charge:
            player.life -= charge["life"]
            game.facts.append(triggers.fact(game, "life", name=player.name, controller=seat, delta=-charge["life"]))
            said.append(f"{player.name} pays {charge['life']} life for {name}'s mana ({player.life} life).")
        if "damage" in charge:
            player.life -= charge["loses"]
            game.facts.append(triggers.fact(game, "damage", name=obj.name, controller=obj.controller, obj=obj, amount=charge["damage"], combat=False,
                                            to="player", to_player=seat))
            if charge["loses"]:
                game.facts.append(triggers.fact(game, "life", name=player.name, controller=seat, delta=-charge["loses"]))
            said.append(f"{name} deals {charge['damage']} damage to {player.name} ({player.life} life)"
                        + (": the payment needed the mana of the ability that says so." if charge.get("needed") else "."))
        if charge.get("sacrifice"):
            mutations.move(game, obj, "graveyard")
            said.append(f"{name} is sacrificed for its mana.")
    return said
