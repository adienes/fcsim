"""What a seat could do at instant speed right now, as far as the table and the card data can tell.

Another player's chance to act is a question to a model, some three seconds each, and most have one answer. In the first
whole game on round three 146 were asked and 138 answered "pass", fifteen of them by a seat that had nothing it could
have done. Whether a seat would act is its own to judge; whether it could is mostly arithmetic the table already does.
`options` reads what a seat holds and controls and says what it could cast or activate now:

- the cards in its hand and command zone that are instants or have flash, and that its mana pays for (`Table.payability`);
- the activated abilities of its permanents, of the cards in its hand and of its cards in a graveyard or in exile whose
  cost it could pay: the mana by the table's count, the tap, the counters to be removed. Every other part of a cost is
  taken to be payable, and a condition on activating it to be met;
- its cards in a graveyard or in exile that could be cast from there at instant speed.

It errs toward asking. Whatever it cannot read is `unsure`: a card whose text speaks of another way of paying for it, a
face-down permanent, an ability another permanent gives, and any card or ability the mana falls short of while the
table's count of that mana may itself be short (mana that may be spent only on some things, a mana ability with a cost
only its player can pay, an effect that makes spells cost less). A seat is passed for unasked only where all three lists
are empty. A mana ability is no option by itself, except where an effect of the seat's own keeps unspent mana.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..cards import CardDatabase
from ..table import Table, ledger, mana, mechanics, rules
from ..table.told import text_of

# Keywords that let a card be cast or used from a graveyard or from exile, and what a card's own text says when it can be.
FROM_ELSEWHERE = frozenset("flashback escape unearth disturb embalm eternalize jump-start retrace encore aftermath foretell plot suspend dredge "
                           "scavenge harmonize warp".split())
FROM_ITS_ZONE = re.compile(r"\bthis card\b[^.]*\b(?:graveyard|exile)\b|\bcast (?:this card|this spell|it) from (?:your|a) graveyard", re.I)

# An activated ability as a card's text gives it, "cost: effect", after an ability word if there is one; a keyword's is in its reminder text.
_ABILITY = re.compile(r"^(?:[^—:{\"]{1,40} — )?(?P<cost>[^:.\"]+): (?P<effect>.+)$")
_REMINDER = re.compile(r"\(([^()]*)\)")
_LOYALTY = re.compile(r"[+−–-]?(?:\d+|X)")
_SYMBOL = re.compile(r"\{[^}]+\}")
_REMOVES = re.compile(r"remove (?P<n>\w+) (?P<kind>[\w/+-]+) counters? from (?:this \w+|it)\b", re.I)
_HOW_MANY = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "x": 0, "all": 0, "any": 0}
_AS_A_SORCERY = re.compile(r"\bas a sorcery\b", re.I)
_ON_ITS_OWN_TURN = re.compile(r"\bonly during your (?:own )?(?:turn|upkeep|main phase)", re.I)
# A card's own words for being paid for otherwise, or for less: the table's count of what it costs is then no verdict.
_PAID_OTHERWISE = re.compile(r"rather than pay|without paying|\bcosts? [^.]*\bless\b|\bconvoke\b|\bdelve\b|\bimprovise\b|\baffinity\b|\bas though\b", re.I)
# What an effect in play says that makes a player's mana go further than the table counts: spells that cost less, mana added to mana.
_GOES_FURTHER = re.compile(r"\bcosts? [^.]*\bless\b|\bfor mana, [^.]*\badds?\b", re.I)
_FLASH_FOR_OTHERS = re.compile(r"as though (?:it|they) had flash", re.I)
_CAST_FROM_THERE = re.compile(r"\bcast (?:this card|this spell|it) from\b", re.I)
# A card whose text begins by countering a spell, with what it says of the spell: "Counter target noncreature spell."
_COUNTERS = re.compile(r"Counter target (?P<what>non)?(?P<type>[a-z]+ )?spell\b(?! or\b)(?!,)")
_CARD_TYPES = frozenset("artifact battle creature enchantment instant kindred land planeswalker sorcery".split())
_GIVEN = re.compile(r"\"[^\":]*: (?!Add\b)[^\"]*\"")  # an ability one permanent gives another, quoted in its text, and no mana ability


@dataclass
class Options:
    cast: list[str] = field(default_factory=list)    # cards it could cast now and pay for, by the table's count
    use: list[str] = field(default_factory=list)     # abilities it could activate now, each "Card (cost)"
    unsure: list[str] = field(default_factory=list)  # what could not be read: it is asked because of these

    def __bool__(self) -> bool:
        return bool(self.cast or self.use or self.unsure)

    def said(self) -> str:
        """In words, for a record: what the seat could do, and what the table could not tell."""
        parts = [*([f"cast {', '.join(self.cast)}"] if self.cast else []), *([f"activate {', '.join(self.use)}"] if self.use else [])]
        return "; ".join([*parts, *([f"not read by the table: {', '.join(self.unsure)}"] if self.unsure else [])]) or "nothing"


def abilities(text: str) -> list[tuple[str, str, str]]:
    """The activated abilities in a card's or a token's text, each as (cost, effect, the whole of what is said of it). A
    keyword ability's are read from its reminder text ("Cycling {2} ({2}, Discard this card: Draw a card.)")."""
    found = []
    for line in str(text).splitlines():
        for part in (_REMINDER.sub("", line).strip(), *_REMINDER.findall(line)):
            ability = _ABILITY.match(part)
            if ability:
                found.append((ability["cost"].strip(), ability["effect"].strip(), part))
    return found


def _place(cost: str, effect: str) -> str:
    """Where a card must be for this ability of its to be used: a card says "this card" of itself only outside the battlefield."""
    said = f"{cost}: {effect}".lower()
    if "this card" not in said:
        return "battlefield"
    return "hand" if "discard this card" in said or "from your hand" in said else "exile" if "exile" in said and "graveyard" not in said else "graveyard"


def nothing_to_counter(table: Table, text: str) -> bool:
    """Whether a card with this text does nothing but counter a spell, and no spell on the stack is one it could counter:
    it needs its target to be cast at all (rule 601.2c). Certain only for "Counter target spell" and for a spell of one
    card type or of none of one ("noncreature"); whatever else a card says of its target is taken to fit."""
    wanted = _COUNTERS.match(text)
    if wanted is None:
        return False
    game, kind = table.game, (wanted["type"] or "").strip()
    spells = [game.objects.get(item.obj) for item in game.stack if item.kind == "spell"]
    if not spells or not kind:
        return not spells
    if kind not in _CARD_TYPES or any(spell is None or spell.face_down for spell in spells):
        return False  # a word that is no card type ("blue"), or a spell whose type the table cannot see: it may fit
    return not any((kind in spell.type_line.lower()) != bool(wanted["what"]) for spell in spells)


class _Seat:
    """One seat's mana and what bears on it, worked out once for all the cards asked about."""

    def __init__(self, table: Table, database: CardDatabase, seat: int) -> None:
        self.table, self.database, self.seat, self.game, self.lookup = table, database, seat, table.game, table.card_lookup
        game, self.cards = table.game, {}
        self.uses = mana.uses(game, seat, self.lookup)
        self.mine = [obj for obj in (game.objects[i] for i in game.battlefield) if obj.controller == seat and not obj.phased_out]
        # Whatever is in play and speaks to this seat: its own permanents and the notes on them, the ledger's entries for
        # it, and an effect of anybody's that names no "you" ("Spells cost {1} less to cast").
        self.effects = [self.text(obj) for obj in self.mine if not obj.face_down] + [str(note.get("text", "")) for obj in self.mine for note in obj.annotations] \
            + [text for e in game.ledger if (text := str(e.get("text", ""))) and (e.get("controller") == seat or not re.search(r"\byou\b", text, re.I))]
        uncounted = any(way["owed"] or not (way["taps"] or way["sacrifice"]) or (way["sacrifice"] and not rules.sources_pay(game))
                        for obj in self.mine for way in mana.ways(game, obj, self.lookup))
        self.short = uncounted or any(source.get("restricted") for source in table.mana_ready(seat)) or any(_GOES_FURTHER.search(text) for text in self.effects)

    def card(self, obj):
        if obj.name not in self.cards:
            self.cards[obj.name] = self.database.find(obj.name)
        return self.cards[obj.name]

    def text(self, obj) -> str:
        if obj.token is not None and not obj.token.get("copy"):
            return text_of(obj)
        card = self.card(obj)
        return card.text if card is not None else ""

    def pays(self, cost: str, but: int | None = None) -> bool | None:
        """Whether the seat's ready mana pays the mana in this cost, with X at 0; None where the table cannot read the cost
        or its count of the mana may be short. `but` is a permanent the cost itself taps."""
        wanted = mana.parse_cost("".join(symbol for symbol in _SYMBOL.findall(cost) if symbol.upper() not in ("{T}", "{Q}")), 0)
        if wanted is None:
            return None
        if wanted == (0, []) or mana.plan([wanted], [use for use in self.uses if use.slot != but]) is not None:
            return True
        return None if self.short else False

    def usable(self, obj, cost: str, effect: str, said: str) -> bool | None:
        """Whether this ability of `obj` could be activated now, as far as its cost can be read; None where it cannot."""
        game = self.game
        if _LOYALTY.fullmatch(cost) or re.match(r"Add\b", effect) or _AS_A_SORCERY.search(said) or (_ON_ITS_OWN_TURN.search(said) and game.turn.active != self.seat):
            return False  # a loyalty ability and one used as a sorcery are for one's own main phase; a mana ability is no response
        taps, untaps = "{T}" in cost.upper(), "{Q}" in cost.upper()
        if obj.zone == "battlefield" and ((taps and (obj.tapped or mechanics.summoning_sick(game, obj, self.lookup))) or (untaps and not obj.tapped)):
            return False
        for removed in _REMOVES.finditer(cost):
            if obj.counters.get(removed["kind"], 0) < _HOW_MANY.get(removed["n"].lower(), 11):  # a number in a word not listed is more than ten
                return False
        return self.pays(cost, obj.id if taps else None)


def options(table: Table, database: CardDatabase, seat: int) -> Options:
    """What `seat` could cast or activate now at instant speed (see the module). It is asked only at a moment that is
    one: with something on the stack, or on another player's turn."""
    game, lookup, found, me = table.game, table.card_lookup or (lambda _: None), Options(), _Seat(table, database, seat)
    any_time = any(_FLASH_FOR_OTHERS.search(text) for text in me.effects)

    def fast(obj) -> bool:
        facts = lookup(obj.name) or {}
        return "Instant" in facts.get("types", []) or "Flash" in facts.get("keywords", []) or any_time or bool(_FLASH_FOR_OTHERS.search(me.text(obj)))
    for held in table.payability(seat):
        obj = game.objects[table.handles[seat].resolve("c", held["card"])]
        if not fast(obj):
            continue
        if len(getattr(me.card(obj), "faces", ())) == 1 and nothing_to_counter(table, me.text(obj)):
            continue  # a card of one face that only counters a spell, and no spell here that it could
        if held["can"] in ("payable", "mana_alone"):
            found.cast.append(obj.name)
        elif held["can"] != "extra_cost" and (me.short or _PAID_OTHERWISE.search(me.text(obj))):
            found.unsure.append(f"{obj.name} (what it costs here)")
    elsewhere = [obj for obj in game.objects.values() if obj.zone in ("graveyard", "exile")
                 and (obj.owner == seat or any(game.seats[seat].name in str(note.get("text", "")) for note in obj.annotations))]
    for obj in [*(obj for obj in me.mine if not obj.face_down), *(game.objects[i] for i in game.seats[seat].hand), *(obj for obj in elsewhere if obj.face_known_to(seat))]:
        for cost, effect, said in abilities(me.text(obj)):
            could = me.usable(obj, cost, effect, said) if _place(cost, effect) == obj.zone else False
            if could is not False:
                (found.use if could else found.unsure).append(f"{obj.name} ({cost}" + ("" if obj.zone == "battlefield" else f", from its {obj.zone}") + ")")
    found.unsure += ["a face-down permanent" for obj in me.mine if obj.face_down]
    found.unsure += [f"an ability {obj.name} gives" for obj in (game.objects[i] for i in game.battlefield)
                     if not obj.face_down and (obj.controller == seat or (obj.attached_to in game.objects and game.objects[obj.attached_to].controller == seat))
                     and _GIVEN.search(me.text(obj))]
    named = " ".join(str(e.get("text", "")) for e in game.ledger)
    for obj in elsewhere:
        if not obj.face_known_to(seat):
            found.unsure += ["a card in exile with a note on it"] if obj.annotations else []
        elif fast(obj) and (obj.annotations or re.search(rf"\b{re.escape(obj.name)}\b", named) or _CAST_FROM_THERE.search(me.text(obj))
                            or {keyword.lower() for keyword in (lookup(obj.name) or {}).get("keywords", [])} & FROM_ELSEWHERE):
            found.unsure.append(f"{obj.name} (from {obj.zone})")
    if me.uses and ledger.bearing(game, "unspent_mana", controller=seat):
        found.use.append("its mana (an effect of its own keeps unspent mana)")
    return found
