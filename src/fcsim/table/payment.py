"""A payment: what a player taps and spends for a cost, whether that makes the cost, and what it costs besides.

A payment is `{"tap": [permanents], "pool": "RR", "note": "..."}`, or the word "auto" (or `"auto": true` in place of
`tap` and `pool`), for which the table chooses the permanents itself (`mana.plan`) and writes the payment it made into
the call, so that the journal holds what was tapped and not how it was chosen. With `sacrifice` and `discard` it names
what is given up beside mana, which the table carries out and, for a spell whose additional cost the card data gives,
holds to that cost. The table checks that what is tapped makes the cost, where it knows the cost
and no note says something else pays or changes it. And since a mana ability can cost more than a tap, the table
works out which ability each permanent was used for (`mana.settle`) and pays what it can verify as part of the same
act: a Treasure is sacrificed, life is paid, a Talisman tapped for a color deals its damage. What it cannot verify it
leaves, and says in the result what the player still owes. What it charged and said is written into the call as well
(`paid`, `owed`, `later`), and a replay charges that again without working it out.

What a spell costs beside its mana reaches the table as data (`additional_cost` in what the lookup says of a card:
the ways of paying it, each something a board can be checked for), and the table reads no sentence. `additional`
says of a card in hand what counting mana cannot, that its player has no creature to sacrifice for it: one pilot
record said a seat "could still have cast Diabolic Intent" on every turn it controlled no creature.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import ledger, mana, mechanics, mutations, ops, rules, triggers
from .model import Game, Obj, TableError
from .told import Lookup


_SYMBOLS = re.compile(r"(?:\{[^}]+\})+")
# What a player writes in a payment, the last two since the table carries them out (`rules.sources_pay`); `paid`, `owed` and `later` are the
# table's own record of the payment as it was made.
WRITTEN = ("tap", "pool", "note", "auto", "sacrifice", "discard")


@dataclass
class Paid:
    words: str = ""                                    # for the line of the log that tells the cast: "tapping Island, Treasure"
    told: list[str] = field(default_factory=list)      # what the table did besides, and what the mana made carries with it, a sentence each
    owed: list[str] = field(default_factory=list)      # what the payment's player still has to pay or do, for the result and the auditor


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


MET, UNMET, UNCHECKED = "met", "unmet", "unchecked"


def _way_open(game: Game, seat: int, card: Obj, way: dict) -> bool | None:
    """Whether the seat could pay an additional cost this way now; None where the table cannot tell."""
    if "sacrifice" in way:
        mine = [obj for obj in (game.objects[i] for i in game.battlefield) if obj.controller == seat and not obj.phased_out]
        return sum(1 for obj in mine if mana.of_a_kind("Creature" if obj.face_down else obj.type_line, way.get("types"))) >= way["sacrifice"]
    if "discard" in way:
        others = [game.objects[i] for i in game.seats[seat].hand if i != card.id]
        return sum(1 for obj in others if mana.of_a_kind(obj.type_line, way.get("types"))) >= way["discard"]
    if "life" in way:
        return game.seats[seat].life >= way["life"]
    return None


def additional(game: Game, seat: int, card: Obj, told: dict | None) -> tuple[str, str] | None:
    """How the additional cost of casting `card` stands for `seat`, with the cost in the card's words: MET (some way
    of paying it is there on the board), UNMET (every way can be checked, and none is there) or UNCHECKED (no way that
    can be checked is there, and one cannot be checked). None for a card with no additional cost."""
    cost = (told or {}).get("additional_cost")
    if not cost:
        return None
    met = [_way_open(game, seat, card, way) for way in cost["ways"]]
    return (MET if any(met) else UNCHECKED if None in met else UNMET), str(cost.get("text", ""))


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


def automatic(args: dict) -> bool:
    """Whether a call asks the table to choose what is tapped: its payment is the word "auto", or has `auto` true."""
    written = args.get("payment")
    return written == "auto" or (isinstance(written, dict) and bool(written.get("auto")))


def choice(game: Game, seat: int, cost: mana.Cost, card: dict | None, lookup: Lookup | None, others: list[mana.Cost | None], *, source: Obj | None = None,
           spent: frozenset[int] | set[int] = frozenset()) -> list[mana.Use] | None:
    """The payment the table makes by itself for "auto", or None where the seat's untapped mana and pool cannot pay: see
    `mana.plan` for what it spends first. `others` are the costs of the cards its player holds beside this one, whose
    colors it leaves where it can; `source` is the permanent whose ability is being paid for, never tapped for its own
    cost; `spent` are the uses (`mana.Use.slot`) an earlier choice has taken, for whoever asks about several in a row."""
    available = [use for use in mana.uses(game, seat, lookup, paying=[card]) if (source is None or use.id != source.id) and use.slot not in spent]
    found = mana.plan([cost], available, need=mana.need_of(others))
    return found[0] if found is not None else None


def _chosen(game: Game, seat: int, name: str, cost: mana.Cost | None, shown: str, card: dict | None, lookup: Lookup | None, others: list[mana.Cost | None],
            source: Obj | None) -> list[mana.Use]:
    """`choice`, for a call: refused in words where the table cannot make one."""
    if cost is None:
        raise TableError("cannot_pay", f"The table does not know what {name} costs in mana, so it cannot choose the payment: give `tap` and `pool` yourself.")
    found = choice(game, seat, cost, card, lookup, others, source=source)
    if found is None:
        raise TableError("cannot_pay", f"{name}: your untapped mana and your pool cannot pay {shown}, as far as the table can tell. If something else pays or "
                                       "changes the cost, give the payment yourself, with a `note` saying what.")
    return found


def pay(game: Game, seat: int, args: dict, *, name: str, cost: mana.Cost | None, shown: str = "", card: dict | None = None, spell: Obj | None = None,
        lookup: Lookup | None, replaying: bool = False, others: list[mana.Cost | None] | tuple = (), source: Obj | None = None, ability: dict | None = None) -> Paid:
    """Make the payment of a cast or an activation, `args["payment"]`, for `cost` (None where the table does not know
    it; `shown` is how the cost is written, for a refusal). `card` is what the table was told of a card being cast,
    `spell` that card and `others` the costs of the cards its player holds beside it. `source` is the permanent whose
    ability is activated, which an automatic payment does not tap for mana; with `ability`, the mana ability of it that
    is being activated (`ability_of`), the table pays what that costs beside mana too, the tap included. The payment
    as it was made is left in `args`, for the journal."""
    payment = {"auto": True} if args.get("payment") == "auto" else dict(args.get("payment") or {})
    carries_out = rules.sources_pay(game)
    stray = [key for key in payment if key not in WRITTEN[:None if carries_out else 4]] if not replaying else []
    if stray:
        raise TableError("bad_arguments", "A payment has `tap`, `pool` and `note`" + (", and `sacrifice` and `discard` for what is given up beside mana" if carries_out else "")
                         + f", or is the word \"auto\": it has no {', '.join(f'`{key}`' for key in stray)}. Whatever else is paid, say in `note` and carry out yourself. "
                         "Nothing was done.")
    used: dict[int, dict] | None = None
    if payment.get("auto") and not replaying:
        if payment.get("tap") or payment.get("pool"):
            raise TableError("bad_arguments", "A payment is \"auto\", for the table to choose what is tapped, or it names `tap` and `pool` itself: not both. Nothing was done.")
        chosen = _chosen(game, seat, name, cost, shown, card, lookup, list(others), source)
        used = {use.slot: use.way for use in chosen if use.way is not None}
        pool = "".join(use.floating for use in chosen if use.floating)
        payment |= {"tap": list(used), **({"pool": pool} if pool else {})}
    tapped = [mutations.controlled(game, seat, i, "pay") for i in payment.get("tap", [])]
    for index, obj in enumerate(tapped):
        if obj.tapped or obj in tapped[:index]:
            raise TableError("already_tapped", f"{obj.name} is already tapped.")
        if not replaying and not payment.get("note") and mechanics.summoning_sick(game, obj, lookup) and all(way["taps"] for way in mana.ways(game, obj, lookup)):
            raise TableError("summoning_sick", f"{obj.name} has not been under your control since your most recent turn began, and the table knows of no haste: "
                                               "it cannot be tapped for mana (rule 302.6). If an effect lets it, say which in the payment's `note`.")
    floating = mana.parse_mana(payment["pool"]) if payment.get("pool") else []
    if floating is None:
        raise TableError("bad_mana", "`pool` is the floating mana you spend, such as \"RR\" or \"{R}{R}\".")
    given, thrown = (_given_up(game, seat, payment, spell) if carries_out else ([], []))
    result = Paid()
    if replaying and not (carries_out and "paid" not in payment):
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
        if carries_out:
            own = ability is not None and source is not None and source not in tapped
            if own and ability["taps"] and source.tapped and not replaying:
                raise TableError("already_tapped", f"{source.name} is already tapped, and this ability taps it.")
            ways = settled.used | ({source.id: ability} if own else {})
            charges, result.owed = _charges(game, seat, [*tapped, *([source] if own else [])], ways, settled.unsure, lookup)
            beside, unpaid = _given_for(game, seat, name, (card or {}).get("additional_cost"), given, thrown, x=int(args.get("x") or 0),
                                         refuse=not payment.get("note") and not replaying)
            charges = [*([{"obj": source.id, "tap": True}] if own and ability["taps"] else []), *charges, *beside]
            result.owed += unpaid
            later = [f"{ops.public_name(obj)}'s mana: {' '.join(ways[obj.id]['later'])}" for obj in [*tapped, *([source] if own else [])] if ways.get(obj.id, {}).get("later")]
            payment |= {"paid": charges, "owed": list(result.owed), **({"later": later} if later else {})} if charges or result.owed or later else {}
    if payment:
        args["payment"] = payment
    for obj in tapped:
        obj.tapped = True
    mana.spend(game, seat, floating)
    result.words = "; ".join(([f"tapping {', '.join(ops.public_name(o) for o in tapped)}"] if tapped else [])
                             + ([f"spending {_mana(floating)} from their mana pool"] if floating else [])
                             + ([f"sacrificing {', '.join(ops.public_name(o) for o in given)}"] if given else [])
                             + ([f"discarding {len(thrown)} card(s)"] if thrown else [])
                             + ([str(payment["note"])] if payment.get("note") else []))
    result.told = _charge(game, seat, charges) + later
    return result


def _given_up(game: Game, seat: int, payment: dict, spell: Obj | None) -> tuple[list[Obj], list[Obj]]:
    """The permanents a payment says are sacrificed and the cards it says are discarded, each one its player's to give up."""
    given, thrown = [mutations.controlled(game, seat, i, "pay") for i in payment.get("sacrifice", [])], [mutations.get(game, i) for i in payment.get("discard", [])]
    for obj in thrown:
        if obj.zone != "hand" or obj.owner != seat or obj is spell:
            raise TableError("not_yours", f"A card discarded for a cost is another card in your own hand, and {obj.name if obj.face_known_to(seat) else 'that'} is not.")
    if len({obj.id for obj in [*given, *thrown]}) != len(given) + len(thrown):
        raise TableError("bad_arguments", "A payment names each thing it gives up once.")
    return given, thrown


def _given_for(game: Game, seat: int, name: str, cost: dict | None, given: list[Obj], thrown: list[Obj], *, x: int, refuse: bool) -> tuple[list[dict], list[str]]:
    """What a payment gives up beside mana, as charges, and where the card data gives the additional cost of the spell
    (`additional_cost`: the ways of paying it), whether that pays it. A cost that is life and nothing else is charged
    unasked. A cost that what is named does not pay is refused where a kind or a number is wrong (with `refuse`: a note
    may have changed it), and otherwise left to the player and said."""
    owed, charges = [], [{"obj": obj.id, "discard": True} for obj in thrown]
    kept = ledger.reason(game, "death")
    for obj in given:
        if kept and obj.token is None:  # where it goes is an effect's to say: see `_charges`
            owed.append(f"{ops.public_name(obj)} is sacrificed for this, and the table has not moved it ({kept}): put it where it goes.")
        else:
            charges.append({"obj": obj.id, "sacrifice": True, "cost": True})
    ways = (cost or {}).get("ways") or []

    def met(way: dict) -> bool:
        for key, objs in (("sacrifice", given), ("discard", thrown)):
            if key in way:  # X, "all" and "any number of" are 0: whatever was named
                return (way[key] == 0 or len(objs) == way[key]) and all(mana.of_a_kind("Creature" if obj.face_down else obj.type_line, way.get("types")) for obj in objs)
        return False
    if not ways or any(met(way) for way in ways):
        return charges, owed
    life = (ways[0]["life"] or x) if len(ways) == 1 and "life" in ways[0] else 0  # "pay X life" is the X its player declared
    if life:
        lost = ledger.adjusted(game, ledger.would(game, "life", seat=seat, amount=life, delta=-life))
        if not lost.unsure:
            return [*charges, {"life": lost.amount}], owed
        return charges, [*owed, f"{name} also costs {life} life, which the table has not taken ({lost.unsure}): it is yours to pay."]
    if refuse and ((given and any("sacrifice" in way for way in ways)) or (thrown and any("discard" in way for way in ways))):
        raise TableError("cannot_pay", f"{name} costs \"{cost.get('text', '')}\" beside its mana, and what the payment gives up is not that: check how many and of "
                                       "what kind. If something changes the cost, say what in the payment's `note`. Nothing was done.")
    return charges, [*owed, f"{name} also costs \"{cost.get('text', '')}\", and the payment names nothing that pays it: name what you sacrifice or discard in the "
                            "payment (`sacrifice`, `discard`), or carry the cost out yourself."]


def _charges(game: Game, seat: int, used_up: list[Obj], used: dict[int, dict], unsure: dict[int, list[dict]], lookup: Lookup | None) -> tuple[list[dict], list[str]]:
    """What the abilities a payment used cost beside the tap, as the charges the table makes ({"obj", and one of
    "life", "damage" with the life it "loses", "sacrifice"}) and the sentences for what it leaves to the player."""
    charges, owed = [], []
    for obj in used_up:
        way = used.get(obj.id)
        if obj.id in unsure:
            could = "; or ".join(f"\"{w['cost']}\" for {_mana(w['colors'])}" + (f" ({', '.join(mana.price(w))})" if mana.price(w) else "") for w in unsure[obj.id])
            owed.append(f"{ops.public_name(obj)} has more than one mana ability, and the table cannot tell from this payment which was used: {could}. "
                        "What the one you used costs beside the tap is yours to pay.")
        if way is None:
            continue
        several = len(mana.ways(game, obj, lookup)) > 1
        if way["life"]:
            lost = ledger.adjusted(game, ledger.would(game, "life", seat=seat, amount=way["life"], delta=-way["life"]))
            if lost.unsure:
                owed.append(f"{ops.public_name(obj)}'s mana costs {way['life']} life, which the table has not taken ({lost.unsure}): it is yours to pay.")
            else:
                charges.append({"obj": obj.id, "life": lost.amount})
        if way["damage"]:
            dealt = ledger.adjusted(game, ledger.would(game, "damage", seat=seat, obj=obj, amount=way["damage"], combat=False, to="player", to_player=seat, target_id=None))
            lost = ledger.adjusted(game, ledger.would(game, "life", seat=seat, amount=dealt.amount, delta=-dealt.amount)) if not dealt.unsure else dealt
            if lost.unsure:
                owed.append(f"{ops.public_name(obj)} deals {way['damage']} damage to you as it makes this mana, which the table has not dealt ({lost.unsure}): it is yours to apply.")
            elif dealt.amount > 0:
                charges.append({"obj": obj.id, "damage": dealt.amount, "loses": lost.amount, **({"needed": True} if several else {})})
        if way["sacrifice"]:
            kept = ledger.reason(game, "death") if obj.token is None else None  # a token ceases to exist wherever it would go
            if kept:
                owed.append(f"{ops.public_name(obj)} is sacrificed for its mana, and the table has not moved it ({kept}): put it where it goes.")
            else:
                charges.append({"obj": obj.id, "sacrifice": True})
        if way["owed"]:
            owed.append(f"{ops.public_name(obj)}: the ability also costs \"{', '.join(way['owed'])}\", which the table has not paid: it is yours to pay.")
        if way["riders"]:
            owed.append(f"{ops.public_name(obj)}: the ability also says \"{' '.join(way['riders'])}\" That is yours to carry out.")
    return charges, owed


def _charge(game: Game, seat: int, charges: list[dict]) -> list[str]:
    """Make the charges of a payment (`_charges`), life and damage before any sacrifice, and say each in a sentence."""
    player, said = game.seats[seat], []
    for charge in sorted(charges, key=lambda charge: bool(charge.get("sacrifice") or charge.get("discard"))):
        obj = mutations.get(game, charge["obj"]) if "obj" in charge else None
        name = ops.public_name(obj) if obj is not None else ""
        if charge.get("tap"):
            obj.tapped = True
            said.append(f"{name} is tapped for it.")
        if "life" in charge:
            player.life -= charge["life"]
            game.facts.append(triggers.fact(game, "life", name=player.name, controller=seat, delta=-charge["life"]))
            said.append(f"{player.name} pays {charge['life']} life" + (f" for {name}'s mana" if obj is not None else "") + f" ({player.life} life).")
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
            said.append(f"{name} is sacrificed" + ("." if charge.get("cost") else " for its mana."))
        if charge.get("discard"):
            mutations.move(game, obj, "graveyard")
            said.append(f"{player.name} discards {obj.name}.")
    return said
