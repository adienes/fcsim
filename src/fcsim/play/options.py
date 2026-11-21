"""What a seat could do at instant speed right now, as far as the table and the card data can tell.

Another player's chance to act is a question to a model, some three seconds each, and most have one answer. In the first
whole game on round three 146 were asked and 138 answered "pass", fifteen of them by a seat that had nothing it could
have done. Whether a seat would act is its own to judge; whether it could is mostly arithmetic the table already does.
`options` reads what a seat holds and controls and says what it could cast or activate now:

- the cards in its hand and command zone that are instants or have flash, and that its mana pays for (`Table.payability`);
- the activated abilities of its permanents, of the cards in its hand and of its cards in a graveyard or in exile, as
  the table was told them (`Card.table_facts`: each ability with its cost read as facts, the zone it functions in and
  whether it is a sorcery's in its timing), whose cost it could pay: the mana by the table's count, the tap, the
  life, the counters to be removed. Every other part of a cost is taken to be payable, and a condition on activating
  it to be met;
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
from ..table.told import known, text_of

# Keywords that let a card be cast or used from a graveyard or from exile, and what a card's own text says when it can be.
FROM_ELSEWHERE = frozenset("flashback escape unearth disturb embalm eternalize jump-start retrace encore aftermath foretell plot suspend dredge "
                           "scavenge harmonize warp".split())
FROM_ITS_ZONE = re.compile(r"\bthis card\b[^.]*\b(?:graveyard|exile)\b|\bcast (?:this card|this spell|it) from (?:your|a) graveyard", re.I)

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

    def abilities(self, obj) -> list[dict]:
        """The activated abilities of this permanent or card that add no mana, as the table was told them: a permanent's at
        the level the table counts it to be at, a token's from its definition (`told.known`). A mana ability is no response."""
        return known(obj, self.lookup).get("abilities") or []

    def pays(self, cost: str, but: int | None = None) -> bool | None:
        """Whether the seat's ready mana pays this mana, with X at 0; None where the table cannot read it or its count of
        the mana may be short. `but` is a permanent the cost itself taps."""
        wanted = mana.parse_cost(cost, 0)
        if wanted is None:
            return None
        if wanted == (0, []) or mana.plan([wanted], [use for use in self.uses if use.slot != but]) is not None:
            return True
        return None if self.short else False

    def usable(self, obj, ability: dict) -> bool | None:
        """Whether this ability of `obj` could be activated now, by what the card data read of its cost (`cost_facts`) and of
        when it can be activated; None where the table cannot tell. A loyalty ability and one used as a sorcery are for
        one's own main phase with the stack empty, which a moment to respond at never is."""
        game, price = self.game, ability["price"]
        if ability["timing"] == "sorcery" or (ability["timing"] == "own_turn" and game.turn.active != self.seat) or ability["zone"] != obj.zone:
            return False
        if obj.zone == "battlefield" and ((price["taps"] and (obj.tapped or mechanics.summoning_sick(game, obj, self.lookup))) or (price["untaps"] and not obj.tapped)):
            return False
        if isinstance(price["life"], int) and price["life"] > game.seats[self.seat].life:
            return False
        if any(isinstance(part["delta"], int) and obj.counters.get(part["kind"], 0) < -part["delta"] for part in price["counters"]):
            return False
        return self.pays(price["mana"], obj.id if price["taps"] else None)


def options(table: Table, database: CardDatabase, seat: int) -> Options:
    """What `seat` could cast or activate now at instant speed (see the module). It is asked only at a moment that is
    one: with something on the stack, or on another player's turn."""
    game, lookup, found, me = table.game, table.card_lookup or (lambda _: None), Options(), _Seat(table, database, seat)
    any_time = any(_FLASH_FOR_OTHERS.search(text) for text in me.effects)

    def fast(obj) -> bool:
        facts = lookup(obj.name) or {}
        return "Instant" in facts.get("types", []) or "Flash" in facts.get("keywords", []) or any_time or bool(_FLASH_FOR_OTHERS.search(me.text(obj)))
    for obj_id in [*game.seats[seat].hand, *game.seats[seat].command, *game.seats[seat].graveyard]:
        obj = game.objects[obj_id]
        facts = lookup(obj.name) or {}
        faces = [(face, f"half={face['name']}") for face in facts.get("halves", []) if rules.split_spells(game)
                 and ("Aftermath" in face["keywords"]) == (obj.zone == "graveyard")]
        if obj.zone != "graveyard" and rules.adventures(game) and (adventure := facts.get("adventure")):
            faces.append((adventure, "adventure=true"))
        tax = 2 * game.seats[seat].commander_casts.get(obj.name, 0) if obj.zone == "command" else 0
        for face, selection in faces:
            if "Instant" not in face["types"] and not any_time:
                continue
            cost = mana.cost_of(face, tax, x=0)
            if mana.reach(game, seat, cost, face, lookup) == "payable" and not face["additional_cost"]:
                found.cast.append(f"{face['name']} (cast with {selection})")
            elif cost is None or me.short or face["additional_cost"] or _PAID_OTHERWISE.search(me.text(obj)):
                found.unsure.append(f"{face['name']} (what it costs here)")
    for held in table.payability(seat):
        obj = game.objects[table.handles[seat].resolve("c", held["card"])]
        if (rules.split_spells(game) and (lookup(obj.name) or {}).get("halves")) or not fast(obj):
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
        for ability in me.abilities(obj):
            could = me.usable(obj, ability)
            if could is not False:
                (found.use if could else found.unsure).append(f"{obj.name} ({ability['cost']}" + ("" if obj.zone == "battlefield" else f", from its {obj.zone}") + ")")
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
