"""Whether the permanents a player taps can pay a mana cost, and what a player could afford.

The table is told each card's mana cost, the colors of mana it can make and how much (from the
card data, not from reading the card). With that it can refuse {G}{G} paid with one green source,
which an auditor otherwise finds a turn later, and it can tell a player what is castable so that
no model counts lands. Cost reducers, extra costs and mana from anything but a tapped permanent
are beyond it: a payment with a `note` is left to the auditor, as before.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable

from . import ledger, rules
from .model import Game, Obj, TableError

COLORS = "WUBRG"
_SYMBOL = re.compile(r"\{([^}]+)\}")


def parse_cost(cost: str, x: int = 0) -> tuple[int, list[set[str]]] | None:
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


def source(game: Game, obj: Obj, lookup: Callable[[str], dict | None] | None) -> dict | None:
    """What tapping this permanent for mana gives at the most: {"colors", "amount"}, or None if it makes none the
    table knows of. Where the card data says some of that mana may be spent only on some things, "restriction" is
    what it says, as data (`mana_restriction` in what the lookup tells of the card): {"text", "free", "free_colors",
    "spells"}. `spendable` is what the source gives toward a particular spell."""
    if obj.token is not None:
        text = str(obj.token.get("text", "")).lower()
        if "any color" in text or obj.name == "Treasure":
            return {"colors": set(COLORS), "amount": 1}
        return None
    told = (lookup(obj.name) if lookup and not obj.face_down else None) or {}
    if not told.get("produces"):
        return None
    return {"colors": set(told["produces"]), "amount": int(told.get("mana_amount") or 1),
            **({"restriction": told["mana_restriction"]} if told.get("mana_restriction") else {})}


def of_a_kind(type_line: str, kinds: list[list[str]] | None) -> bool:
    """Whether a type line is of one of these kinds, each kind the words the line must have: [["artifact"], ["Elf",
    "creature"]] is an artifact or an Elf creature. No kinds at all is any card. It is how the card data tells the table
    what a sentence of a card is about, so that the table matches words and reads no sentence."""
    line = set(re.findall(r"[a-z'-]+", str(type_line or "").lower()))
    return not kinds or any(all(str(word).lower() in line for word in kind) for kind in kinds)


def fits(restriction: dict, told: dict | None) -> bool:
    """Whether mana with this restriction is known to pay for this card: the card data gives the kinds of spell the
    mana is certain to cast (`spells`), and the card is of one of them (`of_a_kind`). A restriction about anything
    else (a chosen type, a mana value, where the spell is cast from) names no kind, and is never known to fit."""
    kinds = [kind for kind in restriction.get("spells") or [] if kind]
    return bool(kinds) and of_a_kind((told or {}).get("type_line"), kinds)


def spendable(made: dict, paying: list[dict | None] | tuple = ()) -> dict | None:
    """What a source (from `source`) gives toward paying for these cards together: all of it when nothing restricts
    its mana, or the restriction is known to fit every one of them; otherwise only what it gives that pays for
    anything, and None if that is nothing (Myr Reservoir beside a spell that is no Myr)."""
    restriction = made.get("restriction")
    if restriction is None:
        return {"colors": set(made["colors"]), "amount": made["amount"]}
    if paying and all(fits(restriction, told) for told in paying):
        return {"colors": set(made["colors"]), "amount": made["amount"], "restricted": True}  # `plan` spends it first
    free = int(restriction.get("free") or 0)
    return {"colors": set(restriction.get("free_colors") or []), "amount": free} if free else None


def pays(cost: tuple[int, list[set[str]]], sources: list[dict]) -> bool:
    """Can these sources, all of them tapped, produce the cost? Small enough to try every assignment."""
    generic, colored = cost
    pool = [set(s["colors"]) for s in sources for _ in range(s["amount"])]
    if len(pool) < generic + len(colored):
        return False  # every symbol takes at least one mana, however it is paid

    def place(index: int, free: list[set[str]], owed: int) -> bool:
        if index == len(colored):
            return len(free) >= owed
        return any(place(index + 1, free[:i] + free[i + 1:], owed) for i, colors in enumerate(free) if colors & colored[index]) \
            or any(place(index + 1, free, owed + int(way)) for way in colored[index] if way.isdigit())
    return place(0, sorted(pool, key=len), generic)


def plan(cost: tuple[int, list[set[str]]], sources: list[dict]) -> list[dict] | None:
    """Which of `sources` to tap for the cost, or None if they cannot pay it. The least flexible
    sources go first, so that a land that makes any color is kept for later; and before them mana that
    can be spent on little else ("restricted": see `spendable`), so that mana for anything is kept too."""
    generic, colored = cost
    if sum(s["amount"] for s in sources) < generic + len(colored):
        return None  # every symbol takes at least one mana, however it is paid
    order = sorted(sources, key=lambda s: (not s.get("restricted"), len(s["colors"]), s["amount"]))

    def place(index: int, free: list[dict], used: list[dict], spare: int) -> list[dict] | None:
        if index == len(colored):
            owed = generic - spare
            for source in free:
                if owed <= 0:
                    break
                used, owed = [*used, source], owed - source["amount"]
            return used if owed <= 0 else None
        tried = set()  # one Island is as good as another: a kind of source that failed here is not tried again
        for i, source in enumerate(free):
            kind = (frozenset(source["colors"]), source["amount"])
            if source["colors"] & colored[index] and kind not in tried:
                tried.add(kind)
                found = place(index + 1, free[:i] + free[i + 1:], [*used, source], spare + source["amount"] - 1)
                if found is not None:
                    return found
        for way in sorted(w for w in colored[index] if w.isdigit()):  # {2/W} with no white to be had: two of anything
            found = place(index + 1, free, used, spare - int(way))
            if found is not None:
                return found
        return None
    return place(0, order, [], 0)


def payment_problem(game: Game, seat: int, told: dict | None, tapped: list[int], *, x: int = 0, tax: int = 0,
                    lookup: Callable[[str], dict | None] | None = None, floating: list[str] | None = None) -> str | None:
    """Why the permanents tapped cannot pay this card's cost, as far as the table can tell; None if
    they can, or if the table does not know enough to say."""
    cost = parse_cost((told or {}).get("mana_cost") or "", x) if told else None
    if cost is None or not told.get("mana_cost"):
        return None
    sources = [source(game, game.objects[i], lookup) for i in tapped if i in game.objects]
    if any(s is None for s in sources):
        return None  # something tapped makes mana in a way the table was not told about
    sources += [{"colors": {color}, "amount": 1} for color in floating or []]
    cost = (cost[0] + tax, cost[1])
    if pays(cost, sources):
        return None
    made = ", ".join("/".join(sorted(s["colors"], key=(COLORS + "C").index)) + (f" x{s['amount']}" if s["amount"] > 1 else "") for s in sources)
    return (f"{told['mana_cost']}" + (f" plus {{{tax}}} commander tax" if tax else "") + f" cannot be paid with what you tapped ({made or 'nothing'}).")


def untapped(game: Game, seat: int, lookup) -> list[dict]:
    """Each untapped permanent of a seat's own that it could tap for mana now, as `source` gives it with its "id". A
    creature that came under its control this turn without haste is not one, and a token is left out: a Treasure is
    sacrificed, not tapped, and that is its player's to decide."""
    found = []
    for obj in (game.objects[i] for i in game.battlefield):
        if obj.controller != seat or obj.tapped or obj.token is not None:
            continue
        made = source(game, obj, lookup)
        told = (lookup(obj.name) if lookup else None) or {}
        sick = "Creature" in told.get("types", []) and obj.entered_turn == game.turn.number and "Haste" not in told.get("keywords", [])
        if made and not sick:
            found.append({**made, "id": obj.id})
    return found


def _floating(game: Game, seat: int) -> list[dict]:
    return [{"colors": {m[0]}, "amount": 1, "id": None, "floating": m[0]} for m in game.seats[seat].pool]


def ready(game: Game, seat: int, lookup, *, paying: list[dict | None] | tuple = ()) -> list[dict]:
    """The mana a seat could spend right now, as sources for `plan`: each untapped permanent that taps for mana
    ({"colors", "amount", "id"}; see `untapped`), and each mana floating in its pool ({"colors", "amount": 1, "id":
    None, "floating": color}).

    Mana that may be spent only on some things (Myr Reservoir, Smokebraider) is counted only toward cards it is known
    to pay for: `paying` is what the table was told of each card the mana is to pay for together, and without it
    only mana that pays for anything is counted (`spendable`). So nothing is called affordable on mana that cannot
    be spent on it; what a player then taps is a payment, and a payment is not refused on a restriction."""
    return [{**given, "id": made["id"]} for made in untapped(game, seat, lookup) if (given := spendable(made, paying))] + _floating(game, seat)


def _cost_of(told: dict | None, tax: int) -> tuple[int, list[set[str]]] | None:
    cost = parse_cost((told or {}).get("mana_cost") or "") if told and "Land" not in told.get("types", []) else None
    return (cost[0] + tax, cost[1]) if cost is not None else None


def affordable(game: Game, seat: int, cards: list[tuple[str, dict | None, int]], lookup) -> list[tuple[str, list[int], str]]:
    """Of `cards` (name, what the table was told, commander tax), those the seat's ready mana could pay for right
    now, before any cost changes, each with the permanents to tap for it and the floating mana to spend."""
    found = []
    for name, told, tax in cards:
        cost = _cost_of(told, tax)
        tapped = plan(cost, ready(game, seat, lookup, paying=[told])) if cost is not None else None
        if tapped is not None:
            found.append((name, [s["id"] for s in tapped if s["id"] is not None], "".join(s["floating"] for s in tapped if s.get("floating"))))
    return found


def payable_together(game: Game, seat: int, cards: list[tuple[str, dict | None, int]], lookup, *, among: int = 10) -> list[list[str]]:
    """The largest sets of `cards` (as for `affordable`) that the seat's ready mana could pay for together, each a list
    of names: every set that can be paid for and is part of no larger one that can. A card that cannot be paid for
    alone is in none, and a set of one is a card that fits with nothing else.

    Exact for what the payment solver knows (`plan`, on the costs added together), which is costs as printed. The
    search is every subset of the cards that can be paid for alone, largest first, so it is bounded by `among`: only
    the first that many such cards are considered, 2**among plans at the very worst. With ten cards that is a few
    milliseconds, since a set too large for the mana is dismissed by counting and `plan` tries one source of each
    kind; it can return as many as 252 sets, of which a caller shows a few.

    With mana that may be spent only on some things among the sources, the costs cannot be added together: such mana
    pays only for the cards it is known to fit. A set is then paid for one card at a time, the cards restricted mana
    fits first, each from what the ones before it left. That never counts mana toward a card it cannot be spent on;
    it can miss a set that only a cleverer division of the mana would pay for."""
    sources, floating = untapped(game, seat, lookup), _floating(game, seat)
    limited = [made["restriction"] for made in sources if "restriction" in made]

    def one(cost, told, left: list[dict]) -> list[dict] | None:
        """The sources among `left` that pay for one card, or None."""
        given = [(made, mana) for made in left if (mana := spendable(made, [told]))]
        used = plan(cost, [mana for _, mana in given])
        return None if used is None else [made for made, mana in given if any(mana is spent for spent in used)]

    def pays(chosen: tuple[int, ...]) -> bool:
        if not limited:
            return plan((sum(costs[i][1][0] for i in chosen), [pip for i in chosen for pip in costs[i][1][1]]), anything) is not None
        left = [*sources, *floating]
        for i in sorted(chosen, key=lambda i: not any(fits(restriction, costs[i][2]) for restriction in limited)):
            used = one(costs[i][1], costs[i][2], left)
            if used is None:
                return False
            left = [made for made in left if not any(made is spent for spent in used)]
        return True

    anything = [*sources, *floating]
    costs = [(name, cost, told) for name, told, tax in cards if (cost := _cost_of(told, tax)) is not None and one(cost, told, anything) is not None][:among]
    found: list[frozenset[int]] = []
    for size in range(len(costs), 0, -1):
        for chosen in itertools.combinations(range(len(costs)), size):
            if not any(set(chosen) <= larger for larger in found) and pays(chosen):
                found.append(frozenset(chosen))
    return [[costs[i][0] for i in sorted(chosen)] for chosen in found]
