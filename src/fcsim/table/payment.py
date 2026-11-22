"""A payment: what a player taps and spends for a cost, whether that makes the cost, and what it costs besides.

A payment is `{"tap": [permanents], "pool": "RR", "note": "..."}`, or the word "auto" (or `"auto": true` in place of
`tap` and `pool`), for which the table chooses the permanents itself (`mana.plan`) and writes the payment it made into
the call, so that the journal holds what was tapped and not how it was chosen. With `sacrifice` and `discard` it names
what is given up beside mana, which the table carries out and, for a spell whose additional cost the card data gives,
holds to that cost. A spell's `delve` payment names cards in its caster's graveyard to exile for generic mana.
The table checks that what is tapped makes the cost, where it knows the cost
and no note says something else pays or changes it. And since a mana ability can cost more than a tap, the table
works out which ability each permanent was used for (`mana.settle`) and pays what it can verify as part of the same
act: a Treasure is sacrificed, life is paid, a Talisman tapped for a color deals its damage. What it cannot verify it
leaves, and says in the result what the player still owes. What it charged and said is written into the call as well
(`paid`, `owed`, `later`), and a replay charges that again without working it out.

What a spell costs beside its mana reaches the table as data (`additional_cost` in what the lookup says of a card:
the ways of paying it, each something a board can be checked for), and the table reads no sentence. `additional`
says of a card in hand what counting mana cannot, that its player has no creature to sacrifice for it: one pilot
record said a seat "could still have cast Diabolic Intent" on every turn it controlled no creature.

An activated ability's own cost is data too (`abilities` and `mana`, each ability with its `price`:
`cards.model.cost_facts`). Where the text of an activation names an ability the card data has (`activated`), the
table pays that cost as the ability is activated (`_priced`): it taps or untaps the permanent, sacrifices or exiles
it, discards the card, pays the life, takes counters off it or puts them on, and holds what the payment gives up to
what the cost asks for. It refuses where it can see the cost cannot be paid (rule 118.3: a permanent already tapped,
a creature that came this turn, too few counters), and what it does not read it names as still owed. In game 0211 a
fetch land was activated and stayed on the battlefield untapped, and a land was tapped for mana after its own
"{W}, {T}" ability had been used without tapping it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..cards.model import cost_facts
from . import ledger, mana, mechanics, mutations, ops, rules, told, triggers
from .model import Game, Obj, TableError, refuse
from .told import Lookup


_SYMBOLS = re.compile(r"(?:\{[^}]+\})+")
# Newer rules also move the cards a player gives up. The table records its own charges separately in `paid`, `owed` and `later`.
WRITTEN = ("tap", "pool", "note", "auto", "sacrifice", "discard", "delve")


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


def _mana_ability(game: Game, source: Obj, text: str, lookup: Lookup | None) -> dict | None:
    """The mana ability of `source` that the text of an activation names, where the table can tell: the one printed
    that way, or the only one with that cost, or the only one it has."""
    found = mana.ways(game, source, lookup)
    for same in ([way for way in found if _squeezed(way["text"]) == _squeezed(text)], [way for way in found if _squeezed(way["cost"]) == _squeezed(text.partition(":")[0])], found):
        if len(same) == 1:
            return same[0]
    return None


def _as_said(text: str) -> str:
    """The text a player gives for an ability, as it is compared with the card's: less reminder text, the mark of the
    level it is printed under ("2+ | {1}, {T}, Sacrifice a land: ...") and the ability word before it ("Channel — ")."""
    return re.sub(r"^\s*(?:\d+\+\s*\|\s*|[^—:{]{1,40} — (?=[^:]+:))", "", re.sub(r"\([^)]*\)", "", text)).strip()


def _named(abilities: list[dict], text: str) -> list[dict]:
    """Those of `abilities` (as the card data gives them: "text", "cost", "price") that a player's text for an ability
    names: the one printed that way; or those printed with the cost the text states before its colon, which is all the
    table pays by; or a keyword's ("Equip {1}", "Cycling {2}") that the text begins with."""
    said, colon = _squeezed(_as_said(text)), ":" in _as_said(text)
    stated = _squeezed(_as_said(text).partition(":")[0])

    def begins(printed: str) -> bool:
        return said.startswith(printed) and not said[len(printed):len(printed) + 1].isalnum()
    for same in ([a for a in abilities if _squeezed(_as_said(a["text"])) == said], [a for a in abilities if colon and ":" in a["text"] and _squeezed(a["cost"]) == stated],
                 [a for a in abilities if ":" not in a["text"] and begins(_squeezed(a["text"]))]):
        if same:
            return same
    return []


def activated(game: Game, seat: int, source: Obj, text: str, lookup: Lookup | None, *, makes_mana: bool, replaying: bool = False) -> dict | None:
    """The ability of `source` that the text of an activation names and whose own cost the table pays, as the card data
    has it ("text", "cost", "price", and for a mana ability all `cards.model.mana_abilities` says): an ability of a card
    of the seat's own, printed on it or had by a token, at the level the table counts it to be at. Where the text fits
    several by their cost alone, only that cost is given, with their texts as `among`. None where the text names no
    such ability (one an effect gave it, a paraphrase): its cost is then its player's to pay, as it always was.
    Before `rules.activations_pay` only a mana ability's cost was the table's. An ability the card has only at a level
    its counters do not reach is refused."""
    if not rules.sources_pay(game) or source.controller != seat or source.zone in ("stack", "library"):
        return None
    if not rules.activations_pay(game):
        return _mana_ability(game, source, text, lookup) if makes_mana and source.zone == "battlefield" else None
    known = told.known(source, lookup)
    ways, others = mana.ways(game, source, lookup), known.get("abilities") or []
    found = _named([*ways, *others] if makes_mana else [*others, *ways], text)
    if not found:
        card = (lookup(source.name) if lookup and source.token is None and not source.face_down else None) or {}
        for level in card.get("levels") or ():  # it has none of them now, or the text would have named one it has
            if level["counter"] is not None and _named([*level["mana"], *level.get("abilities", [])], text) and source.zone == "battlefield":
                wanted = f"{level['min']} or more" if level["max"] is None else f"{level['min']} to {level['max']}"
                refuse(replaying, "not_at_level", f"{source.name} has that ability only with {wanted} {level['counter']} counters on it, and it has "
                                                  f"{source.counters.get(level['counter'], 0)}. If the count is wrong, correct it first. Nothing was done.")
        return _mana_ability(game, source, text, lookup) if makes_mana and source.zone == "battlefield" else None
    # Several printed with the one cost the text states: that cost is certain and is paid, and nothing else about the ability is.
    return found[0] if len(found) == 1 else {"text": found[0]["text"], "cost": found[0]["cost"], "price": found[0]["price"], "among": [a["text"] for a in found]}


def unread(source: Obj, text: str) -> list[str]:
    """What the table says of an activation whose ability it does not find on the card (`activated`), where the text
    given states a cost with more to it than mana: that none of it was paid."""
    stated, colon, _ = _as_said(text).partition(":")
    price = cost_facts(stated) if colon else None
    if price is None or (price["loyalty"] is None and not any(price[key] for key in ("taps", "untaps", "life", "counters", "sacrifice", "exile", "discard", "gives"))):
        return []  # words the table would not know for a cost on a card either
    beside = [part.strip() for part in stated.split(",") if not (_SYMBOLS.fullmatch(part.strip()) and "{T}" not in part and "{Q}" not in part)]
    return [f"The table does not find this ability on {ops.public_name(source)} as the card data has it, and has paid none of its cost but the mana: "
            f"\"{', '.join(beside)}\" is yours to pay."]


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


def after_delve(game: Game, seat: int, spell: Obj, card: dict | None, cost: mana.Cost | None, chosen: list[int]) -> mana.Cost:
    """Check the cards chosen for delve and return the mana still due (rule 702.66a)."""
    if "Delve" not in (card or {}).get("keywords", []):
        raise TableError("cannot_pay", "Only a spell with delve can use payment.delve.")
    if len(set(chosen)) != len(chosen):
        raise TableError("cannot_pay", "Choose each card for delve only once.")
    if any(i == spell.id or i not in game.seats[seat].graveyard for i in chosen):
        raise TableError("cannot_pay", "Choose other cards in your own graveyard for delve.")
    if cost is None or len(chosen) > cost[0]:
        raise TableError("cannot_pay", "Delve can only pay generic mana in the spell's cost. Choose fewer cards.")
    return cost[0] - len(chosen), cost[1]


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


def pay_choice(game: Game, seat: int, args: dict, shown: str, lookup: Lookup | None, *, replaying: bool) -> list[str]:
    """Settle an answer from the payer's own sources. Record both the charges and the unspent mana for replay."""
    cost, planned = mana.parse_cost(shown), None
    if not replaying:
        if "payment" in args:
            raise TableError("bad_answer", "To choose which permanents may pay, name them in mana_sources.")
        available = mana.uses(game, seat, lookup)
        # A binding answer needs a source the table can actually activate. The ordinary estimate also includes
        # conditional sources and treats an unread variable output as one mana.
        available = [u for u in available if u.way is None or
                     (not u.way["conditional"] and (not u.way["varies"] or u.way["per"] is not None)
                      and u.way["life"] <= game.seats[seat].life and (not u.mana_in or re.fullmatch(r"(?:\{\d+\})+", u.way.get("price", {}).get("mana", ""))))]
        if args.get("mana_sources") is not None:
            allowed = {mutations.controlled(game, seat, i, "pay").id for i in args["mana_sources"]}
            available = [use for use in available if use.id is None or use.id in allowed]
        found = mana.fixed_payment(cost, available)
        if found is None:
            raise TableError("cannot_pay", f"The table cannot make {shown} with the available sources. Choose other sources or answer decline.")
        planned, change = found
        if sum(u.way["life"] for u in planned if u.way) > game.seats[seat].life:
            raise TableError("cannot_pay", "Those mana abilities cost more life than you have. Choose other sources or decline.")
        args["payment"] = "auto"
    cause = triggers.of_item(game.resolution["item"]) if game.resolution else None
    made = pay(game, seat, args, name="the payment", cost=cost, shown=shown, lookup=lookup, replaying=replaying, planned=planned, paid_for=cause)
    if made.owed and not replaying:
        raise TableError("cannot_pay", "The table cannot settle that mana source fully. Choose other sources or decline. " + " ".join(made.owed))
    lines = [f"{game.seats[seat].name} pays {shown}" + (f" by {made.words}" if made.words else "") + ".", *made.told]
    if replaying:
        change = args["payment"].get("unspent", "")
    else:
        args["payment"].setdefault("paid", [])
        if change:
            args["payment"]["unspent"] = change
    if change:
        game.seats[seat].pool.extend([color, "step"] for color in change)
        lines.append(f"{_mana(change)} remains in {game.seats[seat].name}'s mana pool.")
    return lines


def pay(game: Game, seat: int, args: dict, *, name: str, cost: mana.Cost | None, shown: str = "", card: dict | None = None, spell: Obj | None = None,
        lookup: Lookup | None, replaying: bool = False, others: list[mana.Cost | None] | tuple = (), source: Obj | None = None, ability: dict | None = None,
        at_once: bool = False, paid_for: dict | None, planned: list[mana.Use] | None = None) -> Paid:
    """Make the payment of a cast or an activation, `args["payment"]`, for `cost` (None where the table does not know
    it; `shown` is how the cost is written, for a refusal). `card` is what the table was told of a card being cast,
    `spell` that card and `others` the costs of the cards its player holds beside it. `source` is the permanent whose
    ability is activated, which an automatic payment does not tap for mana; with `ability`, the ability of it that is
    being activated as the card data has it (`activated`), the table pays what that costs beside mana too. `at_once`
    says the ability is a mana ability, resolved as it is activated: what it then does to its player (a Talisman's
    damage) is done with the payment. `paid_for` is what the journal says everything given up here was the doing of
    (`triggers.cost_of`). The payment as it was made is left in `args`, for the journal."""
    payment = {"auto": True} if args.get("payment") == "auto" else dict(args.get("payment") or {})
    carries_out = rules.sources_pay(game)
    allowed = WRITTEN[:-1] if carries_out else WRITTEN[:4]
    if spell is not None and rules.delve_pays(game):
        allowed = WRITTEN
    stray = [key for key in payment if key not in allowed] if not replaying else []
    if stray:
        raise TableError("bad_arguments", "A payment has `tap`, `pool` and `note`" + (", and `sacrifice` and `discard` for what is given up beside mana" if carries_out else "")
                         + f", or is the word \"auto\": it has no {', '.join(f'`{key}`' for key in stray)}. Whatever else is paid, say in `note` and carry out yourself. "
                         "Nothing was done.")
    used: dict[int, dict] | None = None
    if payment.get("auto") and not replaying:
        if payment.get("tap") or payment.get("pool"):
            raise TableError("bad_arguments", "A payment is \"auto\", for the table to choose what is tapped, or it names `tap` and `pool` itself: not both. Nothing was done.")
        chosen = planned if planned is not None else _chosen(game, seat, name, cost, shown, card, lookup, list(others), source)
        used = {use.slot: use.way for use in chosen if use.way is not None}
        pool = "".join(use.floating for use in chosen if use.floating)
        payment |= {"tap": list(used), **({"pool": pool} if pool else {})}
    tapped = [mutations.controlled(game, seat, i, "pay") for i in payment.get("tap", [])]
    priced = ability is not None and source is not None and rules.activations_pay(game)
    for_it, untapped = [], []
    if priced and not replaying:
        # What a payment taps that the cost itself asks for, as players have always written it: the permanent whose ability
        # it is ("{3}, {T}": three lands and this) and what the cost has its player tap besides ("Tap three untapped
        # Zombies you control"). Those are tapped as the cost says, by the table, and make no mana toward it.
        for_it, untapped = _tapped_as_asked(game, name, source, ability, tapped if used is None else [], lookup, refuse=not payment.get("note"))  # "auto" chose mana alone
        tapped = [obj for obj in tapped if obj not in for_it and not (obj is source and ability["price"]["taps"])]
        if cost is not None and (cost[0] or cost[1]) and not (tapped or payment.get("pool") or payment.get("note")):
            # No activation in 25 recorded games paid mana with nothing and said nothing; one tapped the permanent itself toward its own cost.
            raise TableError("cannot_pay", f"{name} costs {shown}, and the payment taps and spends nothing toward its mana" + (
                f": {ops.public_name(source)} is tapped for the ability itself" if len(payment.get("tap", [])) > len(for_it) else "") + ". Name what pays in `tap` or `pool`, "
                "or use \"auto\"; if something else pays or changes the cost, say what in the payment's `note`. Nothing was done.")
        payment["tap"] = [obj.id for obj in tapped]
    for index, obj in enumerate(tapped):
        if obj.tapped or obj in tapped[:index]:
            raise TableError("already_tapped", f"{obj.name} is already tapped.")
        ways = mana.ways(game, obj, lookup)  # a creature with no mana ability is tapped for something else the payment's player knows of: rule 302.6 is about its own {T}
        if not ways and rules.modal_lands(game) and not replaying and not payment.get("note") and "front_mana" in told.known(obj, lookup):
            raise TableError("cannot_pay", f"{obj.name} is on its spell face and has no printed mana ability. If another effect lets it pay, name that effect in payment.note.")
        if not replaying and not payment.get("note") and ways and all(way["taps"] for way in ways) and mechanics.summoning_sick(game, obj, lookup):
            raise TableError("summoning_sick", f"{obj.name} has not been under your control since your most recent turn began, and the table knows of no haste: "
                                               "it cannot be tapped for mana (rule 302.6). If an effect lets it, say which in the payment's `note`.")
    floating = mana.parse_mana(payment["pool"]) if payment.get("pool") else []
    if floating is None:
        raise TableError("bad_mana", "`pool` is the floating mana you spend, such as \"RR\" or \"{R}{R}\".")
    given, thrown = (_given_up(game, seat, payment, spell) if carries_out else ([], []))
    if priced:  # the permanent or card itself, named for a cost that sacrifices or discards it: the same giving up, which the price charges
        given, thrown = [obj for obj in given if not (obj is source and ability["price"]["sacrifice"])], [obj for obj in thrown if not (obj is source and ability["price"]["discard"])]
    result = Paid()
    if replaying and not (carries_out and "paid" not in payment):
        charges, result.owed, later = payment.get("paid", []), list(payment.get("owed", [])), list(payment.get("later", []))  # a journal holds what was charged
    else:
        claimed_delve = (rules.delve_pays(game) and "Delve" in (card or {}).get("keywords", []) and not payment.get("delve")
                         and re.search(r"\bdelv(?:e[ds]?|ing)\b", str(payment.get("note", "")), re.I))
        check_cost = cost if tapped or floating or payment.get("delve") or claimed_delve else None
        settled = mana.Settled(used=used) if used is not None else mana.settle(game, check_cost, tapped, floating, lookup)
        if settled.short and claimed_delve and not replaying:
            raise TableError("cannot_pay", "Choose the graveyard cards in payment.delve so the table exiles them as you cast. Name any other cost change in payment.note.")
        if settled.short and not payment.get("note") and not replaying:
            raise _shortfall(game, name, shown, tapped, floating, lookup)
        if settled.short:
            # A note says something else pays or changes the cost, and the sums are the auditor's. Where what was tapped makes
            # the cost as printed all the same, the note changed nothing the table counts, and the abilities used are settled
            # as for any payment; where it does not, the table cannot tell what each permanent was tapped for.
            settled = mana.settle(game, None, tapped, floating, lookup)
        charges, later = [], []
        if carries_out:
            lenient = bool(payment.get("note")) or replaying
            # A mana ability activated by itself is used as one in a payment is: what it does as it resolves is done with it.
            as_way = ability is not None and source is not None and source not in tapped and "makes" in ability and (at_once or not priced)
            if as_way and not priced and ability["taps"] and source.tapped and not replaying:
                raise TableError("already_tapped", f"{source.name} is already tapped, and this ability taps it.")
            ways, used_up = settled.used | ({source.id: ability} if as_way else {}), [*tapped, *([source] if as_way else [])]
            its_own, owed_by_it = _priced(game, seat, source, ability, x=args.get("x"), lenient=lenient, replaying=replaying, lookup=lookup) if priced else \
                ([{"obj": source.id, "tap": True}] if as_way and ability["taps"] else [], [])
            charges, result.owed = _charges(game, seat, used_up, ways, settled.unsure, lookup, priced=ability if priced else None)
            beside, unpaid = _given_as_asked(game, name, source, ability, given, thrown, refuse=not lenient) if priced else \
                _given_for(game, seat, name, (card or {}).get("additional_cost"), given, thrown, x=int(args.get("x") or 0), refuse=not lenient)
            charges = [*its_own, *({"obj": obj.id, "tap": True, "cost": True} for obj in for_it), *charges, *beside]
            charges.extend({"obj": i, "exile": True} for i in payment.get("delve") or [])
            result.owed = [*owed_by_it, *untapped, *result.owed, *unpaid]
            later = [f"{ops.public_name(obj)}'s mana: {' '.join(ways[obj.id]['later'])}" for obj in used_up if ways.get(obj.id, {}).get("later")]
            # What was charged for an activation is always written down, so that no replay reads the card for it again, whatever a later reader finds there.
            written = charges or result.owed or later or (source is not None and rules.activations_pay(game))
            payment |= {"paid": charges, "owed": list(result.owed), **({"later": later} if later else {})} if written else {}
    if payment:
        args["payment"] = payment
    for obj in tapped:
        obj.tapped = True
    mana.spend(game, seat, floating)
    result.words = "; ".join(([f"tapping {', '.join(ops.public_name(o) for o in tapped)}"] if tapped else [])
                             + ([f"spending {_mana(floating)} from their mana pool"] if floating else [])
                             + ([f"sacrificing {', '.join(ops.public_name(o) for o in given)}"] if given else [])
                             + ([f"discarding {len(thrown)} card(s)"] if thrown else [])
                             + ([f"delving {len(payment['delve'])} card(s)"] if payment.get("delve") else [])
                             + ([str(payment["note"])] if payment.get("note") else []))
    with triggers.doing(game, paid_for):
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


def _given(game: Game, given: list[Obj], thrown: list[Obj]) -> tuple[list[dict], list[str]]:
    """What a payment gives up beside mana, as charges: each card it discards and each permanent it sacrifices, unless an
    effect the table cannot apply speaks of where a permanent that is sacrificed goes."""
    owed, charges = [], [{"obj": obj.id, "discard": True} for obj in thrown]
    kept = ledger.sacrifice_reason(game)
    for obj in given:
        if kept and obj.token is None:  # where it goes is an effect's to say: see `_charges`
            owed.append(f"{ops.public_name(obj)} is sacrificed for this, and the table has not moved it ({kept}): put it where it goes.")
        else:
            charges.append({"obj": obj.id, "sacrifice": True, "cost": True})
    return charges, owed


def _of_kind(obj: Obj, way: dict) -> bool:
    return mana.of_a_kind("Creature" if obj.face_down else obj.type_line, way.get("types"))


def _given_as_asked(game: Game, name: str, source: Obj, ability: dict, given: list[Obj], thrown: list[Obj], *, refuse: bool) -> tuple[list[dict], list[str]]:
    """What a payment gives up beside mana, as charges, held to what the cost of the ability asks its player to give up
    (`gives` in its price: "Sacrifice a creature", "Discard two cards"). Every such part must be paid, each thing named
    paying one of them, and a part that says "another" not with the permanent itself. Where a kind or a number is wrong
    the activation is refused (with `refuse`: a note may have changed the cost); a part the payment names nothing for
    is left to the player and said."""
    charges, owed = _given(game, given, thrown)
    for key, objs in (("sacrifice", given), ("discard", thrown)):
        asked = [part for part in ability["price"]["gives"] if key in part]

        def placed(left: list[Obj], open_: tuple[int, ...], asked=asked) -> bool:
            if not left:
                return not any(open_)
            return any(open_[i] and _of_kind(left[0], part) and not (part.get("other") and left[0] is source) and placed(left[1:], (*open_[:i], open_[i] - 1, *open_[i + 1:]))
                       for i, part in enumerate(asked))
        if asked and not objs:
            owed.append(f"{name} also costs \"{ability['cost']}\", and the payment names nothing to {key}: name it in the payment (`{key}`), or carry that part "
                        "of the cost out yourself.")
        elif asked and refuse and not placed(objs, tuple(part[key] for part in asked)):
            raise TableError("cannot_pay", f"{name} costs \"{ability['cost']}\", and what the payment gives up to {key} is not that: check how many, of what kind, and "
                                           "whether it may be the permanent itself. If something changes the cost, say what in the payment's `note`. Nothing was done.")
    return charges, owed


def _tapped_as_asked(game: Game, name: str, source: Obj, ability: dict, tapped: list[Obj], lookup: Lookup | None, *, refuse: bool) -> tuple[list[Obj], list[str]]:
    """Which of the permanents a payment taps are tapped because the ability's cost asks its player to tap them ("Tap
    another untapped creature you control", `gives` in its price), with a sentence for each such part the payment taps
    nothing for. Of those that fit, the ones that make no mana are taken first: a mana source named in a payment is
    there for its mana. No rule keeps a creature that came this turn from being tapped this way (302.6 speaks of its
    own {T}). Refused, with `refuse`, where the payment taps some of what a part asks for and not all of it."""
    chosen, owed = [], []
    for part in (part for part in ability["price"]["gives"] if "tap" in part):
        could = [obj for obj in tapped if obj not in chosen and not obj.tapped and _of_kind(obj, part)
                 and not (obj is source and (part.get("other") or ability["price"]["taps"]))]  # the permanent itself is not tapped twice over, for {T} and for this
        fit = sorted(could, key=lambda obj: bool(mana.ways(game, obj, lookup)))[:part["tap"]]
        if len(fit) == part["tap"]:
            chosen += fit
        elif fit and refuse:
            raise TableError("cannot_pay", f"{name} costs \"{ability['cost']}\", and the payment taps {len(fit)} of the {part['tap']} it asks for: name each of them in "
                                           "the payment's `tap`. If something changes the cost, say what in the payment's `note`. Nothing was done.")
        else:
            owed.append(f"{name} also costs \"{ability['cost']}\", and the payment taps nothing for that part: name what you tap for it in the payment's `tap`, "
                        "or tap it yourself.")
    return chosen, owed


def _given_for(game: Game, seat: int, name: str, cost: dict | None, given: list[Obj], thrown: list[Obj], *, x: int, refuse: bool) -> tuple[list[dict], list[str]]:
    """What a payment gives up beside mana, as charges, and where the card data gives the additional cost of the spell
    (`additional_cost`: the ways of paying it), whether that pays it. A cost that is life and nothing else is charged
    unasked. A cost that what is named does not pay is refused where a kind or a number is wrong (with `refuse`: a note
    may have changed it), and otherwise left to the player and said."""
    charges, owed = _given(game, given, thrown)
    ways = (cost or {}).get("ways") or []

    def met(way: dict) -> bool:
        for key, objs in (("sacrifice", given), ("discard", thrown)):
            if key in way:  # X, "all" and "any number of" are 0: whatever was named
                return (way[key] == 0 or len(objs) == way[key]) and all(_of_kind(obj, way) for obj in objs)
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


def _priced(game: Game, seat: int, source: Obj, ability: dict, *, x, lenient: bool, replaying: bool, lookup: Lookup | None) -> tuple[list[dict], list[str]]:
    """An activated ability's own cost beside its mana (its `price`: `cards.model.cost_facts`), as the charges the table
    makes on the permanent or card it is an ability of, each marked "cost", and the sentences for what it leaves to
    the player: a part of the cost nobody reads, and what an effect the table cannot apply speaks of.

    A cost the table can see is not payable refuses the activation (rule 118.3): {T} on a permanent already tapped
    and {Q} on one untapped (107.5, 107.6); either on a creature that has not been its controller's since their turn
    began (302.6), unless the payment's note names what allows it (`lenient`); more life than the player has; more
    counters than are on it (606.6 for loyalty). X is the X its player declared."""
    price, name, player, on_table = ability["price"], ops.public_name(source), game.seats[seat], source.zone == "battlefield"
    charges, owed = [], [part for part in price["owed"]]

    def amount(value) -> int | None:
        """A number of the cost; "X" and "-X" are as declared, and None where no X was."""
        if not isinstance(value, str):
            return value
        return None if x is None else int(x) * (-1 if value.startswith("-") else 1)

    def cannot(code: str, why: str) -> None:
        refuse(replaying, code, f"{why} Nothing was done.")
    for key, symbol, wrong, state in (("taps", "{T}", "already tapped, and this ability taps it.", True), ("untaps", "{Q}", "not tapped, and this ability untaps it.", False)):
        if not price[key]:
            continue
        if not on_table:
            owed.append(symbol)
            continue
        if source.tapped == state:
            cannot("already_tapped" if state else "not_tapped", f"{name} is {wrong}")
        if not lenient and mechanics.summoning_sick(game, source, lookup):
            cannot("summoning_sick", f"{name} has not been under your control since your most recent turn began, and the table knows of no haste: no ability of it "
                                     f"with {symbol} in its cost can be activated (rule 302.6). If an effect lets it, say which in the payment's `note`.")
        charges.append({"obj": source.id, "tap" if state else "untap": True, "cost": True})
    life = amount(price["life"])
    if life is None:
        owed.append("Pay X life (say X with `x`)")
    elif life:
        lost = ledger.adjusted(game, ledger.would(game, "life", seat=seat, amount=life, delta=-life))
        if player.life < life:
            cannot("cannot_pay", f"{name}'s ability costs {life} life, and you are at {player.life} (rule 118.3).")
        if lost.unsure:
            owed.append(f"Pay {life} life ({lost.unsure})")
        else:
            charges.append({"obj": source.id, "life": lost.amount, "cost": True})
    for kind, delta in [*((part["kind"], amount(part["delta"])) for part in price["counters"]), *([("loyalty", amount(price["loyalty"]))] if price["loyalty"] is not None else [])]:
        had = source.counters.get(kind, 0)
        if delta is None or not on_table:
            owed.append(f"{kind} counters: X is not said (`x`)" if on_table else f"{kind} counters on a card that is not on the battlefield")
        elif delta < 0:
            if had < -delta:
                cannot("cannot_pay", f"{name}'s ability costs \"{ability['cost']}\", and {name} has {had} {kind} counter(s) (rule {'606.6' if kind == 'loyalty' else '118.3'}). "
                                     "If the count is wrong, correct it first.")
            charges.append({"obj": source.id, "counters": kind, "delta": delta, "cost": True})
        elif delta > 0:
            # Counters put on it as a cost are no effect, and whether what the ledger says of counters applies to a cost is not
            # the table's to say (Doubling Season does not double a loyalty cost; Vorinclex does): it then leaves them to the player.
            changed = ledger.adjusted(game, ledger.would(game, "counters", seat=seat, obj=source, amount=delta, kind=kind, delta=delta))
            if changed.unsure or changed.why:
                owed.append(f"put {delta} {kind} counter(s) on {name} ({changed.unsure or changed.why}: whether that applies to a cost is yours to say)")
            else:
                charges.append({"obj": source.id, "counters": kind, "delta": delta, "cost": True})
    if price["sacrifice"]:
        kept = ledger.sacrifice_reason(game) if source.token is None else None  # a token ceases to exist wherever it would go
        if kept or not on_table:
            owed.append(f"sacrifice {name}" + (f": the table has not moved it ({kept}), put it where it goes" if kept else ""))
        else:
            charges.append({"obj": source.id, "sacrifice": True, "cost": True})
    if price["exile"]:
        charges.append({"obj": source.id, "exile": True, "cost": True})
    if price["discard"]:
        if source.zone == "hand":
            charges.append({"obj": source.id, "discard": True, "cost": True})
        else:
            owed.append("Discard this card")
    return charges, [f"{name}'s ability costs \"{ability['cost']}\", and the table has not paid this part of it, which is yours to pay: {'; '.join(owed)}."] if owed else []


def _charges(game: Game, seat: int, used_up: list[Obj], used: dict[int, dict], unsure: dict[int, list[dict]], lookup: Lookup | None, *,
             priced: dict | None = None) -> tuple[list[dict], list[str]]:
    """What the abilities a payment used cost beside the tap, as the charges the table makes ({"obj", and one of
    "life", "damage" with the life it "loses", "sacrifice"}) and the sentences for what it leaves to the player.
    `priced` is an ability whose own cost is charged by its price (`_priced`): of that one only what it does as it
    resolves is charged here."""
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
        if way is priced:
            way = {**way, "life": 0, "sacrifice": False, "owed": []}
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
            kept = ledger.sacrifice_reason(game) if obj.token is None else None  # a token ceases to exist wherever it would go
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
    """Make the charges of a payment (`_charges`, `_priced`, `_given`), whatever moves a card last, and say each in a
    sentence. A charge marked "cost" is part of an activated ability's own cost or something given up for one: its
    tap is a fact a trigger can wait on, as a tap made by hand was."""
    player, said = game.seats[seat], []
    for charge in sorted(charges, key=lambda charge: bool(charge.get("sacrifice") or charge.get("discard") or charge.get("exile"))):
        obj = mutations.get(game, charge["obj"]) if "obj" in charge else None
        name, own = ops.public_name(obj) if obj is not None else "", bool(charge.get("cost"))
        for key, tapped in (("tap", True), ("untap", False)):
            if charge.get(key):
                obj.tapped = tapped
                said.append(f"{name} is {key}ped for it.")
                if own:
                    triggers.saw(game, f"{key}ped", name=obj.name, controller=obj.controller, obj=obj)
        if "life" in charge:
            player.life -= charge["life"]
            triggers.saw(game, "life", name=player.name, controller=seat, delta=-charge["life"])
            said.append(f"{player.name} pays {charge['life']} life" + (f" for {name}'s {'ability' if own else 'mana'}" if obj is not None else "") + f" ({player.life} life).")
        if "counters" in charge:
            kind, now = charge["counters"], max(0, obj.counters.get(charge["counters"], 0) + charge["delta"])
            triggers.saw(game, "counters", name=name, controller=obj.controller, obj=obj, kind=kind, delta=now - obj.counters.get(kind, 0))
            obj.counters[kind] = now
            if not now:
                del obj.counters[kind]
            said.append(f"{name} now has {now} {kind} counter(s): {abs(charge['delta'])} {'taken off' if charge['delta'] < 0 else 'put on'} for it.")
        if "damage" in charge:
            player.life -= charge["loses"]
            triggers.saw(game, "damage", name=obj.name, controller=obj.controller, obj=obj, amount=charge["damage"], combat=False, to="player", to_player=seat)
            if charge["loses"]:
                triggers.saw(game, "life", name=player.name, controller=seat, delta=-charge["loses"])
            said.append(f"{name} deals {charge['damage']} damage to {player.name} ({player.life} life)"
                        + (": the payment needed the mana of the ability that says so." if charge.get("needed") else "."))
        if charge.get("sacrifice"):
            mutations.move(game, obj, "graveyard")
            said.append(f"{name} is sacrificed" + ("." if charge.get("cost") else " for its mana."))
        if charge.get("exile"):
            mutations.move(game, obj, "exile")
            said.append(f"{name} is exiled for it.")
        if charge.get("discard"):
            mutations.move(game, obj, "graveyard")
            said.append(f"{player.name} discards {obj.name}.")
    return said
