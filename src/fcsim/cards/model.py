"""The card fields the simulator uses, trimmed from Scryfall card objects."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

COLORS = "WUBRG"
_SYMBOL = re.compile(r"\{([^}]+)\}")
_CARD_TYPES = frozenset("Artifact Battle Creature Enchantment Instant Kindred Land Planeswalker Sorcery".split())
_BASIC_LAND_TYPES = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
# An activated ability, "cost: effect", after an ability word if there is one ("Metalcraft — {T}: Add ...").
_ACTIVATED = re.compile(r"^(?:[^—:{]{1,40} — )?(?P<cost>[^:]+): (?P<effect>.+)$")
# The first thing an effect adds: symbols ("{W}{U}", and the first of "{B}{B}, {B}{R}, or {R}{R}"), or mana counted in words.
_ADDS = re.compile(r"\b[Aa]dds? (?:(?:an amount of |that much |X )?(?P<symbols>(?:\{[^}]+\})+)|(?:an additional )?(?P<count>an amount of|\w+) mana\b)")
_VARIES = re.compile(r"for each|equal to|that much|\bX\b", re.IGNORECASE)
_PAID_IN_MANA_OR_LIFE = re.compile(r"(?:\{[^}]+\})+|Pay \d+ life", re.IGNORECASE)
# What an ability says of where its mana may go: 191 cards say the first and some 50 the second (Jegantha, the Powerstones).
_RESTRICTS = re.compile(r"(?:Spend this mana only|This mana can't be spent)[^.]*\.")
# The kinds of spell a "Spend this mana only to cast ..." sentence names, and whether something no type line shows narrows them.
_CASTS_ONLY = re.compile(r"\b(?:to cast|or cast|or) (?:an? )?(?P<what>[A-Za-z][\w, /'-]*?) spells?\b(?P<narrowed> (?:of|with|from|you)\b)?")
_TYPE_WORDS = frozenset(word.lower() for word in _CARD_TYPES) | {"legendary", "snow", "basic"}
# What a spell costs beside its mana, and the ways of paying it that begin a new alternative after an "or".
_ADDITIONAL = re.compile(r"As an additional cost to cast this spell, ([^.]*)\.")
_COST_VERB = re.compile(r"(?:sacrifice|discard|pay|exile|reveal|tap|return|put|behold|blight|collect|choose|waterbend)\b")
_HOW_MANY = {"a": 1, "an": 1, "x": 0, "all": 0, "any number of": 0, **_NUMBER_WORDS}  # X, "all" and "any number" can be none at all
_COUNT = r"(?P<n>any number of|\w+)"


@dataclass(frozen=True)
class Face:
    name: str
    mana_cost: str = ""
    type_line: str = ""
    oracle_text: str = ""
    power: str | None = None
    toughness: str | None = None
    loyalty: str | None = None


@dataclass(frozen=True)
class Card:
    oracle_id: str
    name: str
    layout: str
    mana_cost: str
    mana_value: float
    type_line: str
    color_identity: tuple[str, ...]
    keywords: tuple[str, ...]
    produced_mana: tuple[str, ...]
    legality: str  # Commander legality: legal, banned, not_legal or restricted
    game_changer: bool
    faces: tuple[Face, ...]
    edhrec_rank: int | None = None
    price_usd: float | None = None
    scryfall_uri: str = ""

    @classmethod
    def from_scryfall(cls, obj: dict) -> Card:
        """Build from a Scryfall card object; multi-faced cards keep each face's text."""
        raw_faces = obj.get("card_faces") or [obj]
        faces = tuple(Face(name=f.get("name", obj["name"]), mana_cost=f.get("mana_cost") or "",
                           type_line=f.get("type_line") or "", oracle_text=f.get("oracle_text") or "",
                           power=f.get("power"), toughness=f.get("toughness"), loyalty=f.get("loyalty"))
                      for f in raw_faces)
        price = (obj.get("prices") or {}).get("usd")
        return cls(oracle_id=obj["oracle_id"], name=obj["name"], layout=obj.get("layout", "normal"),
                   mana_cost=obj.get("mana_cost") or faces[0].mana_cost,
                   mana_value=float(obj.get("cmc") or 0),
                   type_line=obj.get("type_line") or " // ".join(f.type_line for f in faces),
                   color_identity=tuple(obj.get("color_identity") or ()),
                   keywords=tuple(obj.get("keywords") or ()),
                   produced_mana=tuple(obj.get("produced_mana") or ()),
                   legality=(obj.get("legalities") or {}).get("commander", "not_legal"),
                   game_changer=bool(obj.get("game_changer")), faces=faces,
                   edhrec_rank=obj.get("edhrec_rank"), price_usd=float(price) if price else None,
                   scryfall_uri=(obj.get("scryfall_uri") or "").split("?")[0])

    @classmethod
    def from_dict(cls, data: dict) -> Card:
        fields = dict(data)
        fields["faces"] = tuple(Face(**face) for face in fields["faces"])
        for key in ("color_identity", "keywords", "produced_mana"):
            fields[key] = tuple(fields[key])
        return cls(**fields)

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def front(self) -> Face:
        return self.faces[0]

    def table_facts(self) -> dict:
        """What the table is handed about a card: numbers and words it carries and does sums with,
        and never the text of what the card does. `produces` and `mana_amount` are what tapping it
        for mana gives (`tap_source`): nothing for a card that makes mana some other way.
        `additional_cost` is what casting it costs beside its mana, as ways a board can be checked for."""
        source = self.tap_source or {"colors": [], "amount": 1}
        # Mana that may be spent only on some things, as data: what the card says, how much of the mana pays for anything
        # and in which colors, and the kinds of spell the rest is certain to pay for (alternatives of type-line words).
        limited = {"text": source["restriction"], "free": source["unrestricted"], "free_colors": source["unrestricted_colors"],
                   "spells": source["restricted_to"]} if source.get("restriction") else None
        return {"mana_value": self.mana_value, "types": sorted(self.types), "type_line": self.front.type_line,
                "keywords": sorted(self.keywords), "power": self.front.power, "toughness": self.front.toughness,
                "mana_cost": self.front.mana_cost, "produces": source["colors"], "mana_amount": source["amount"],
                "mana_restriction": limited, "additional_cost": additional_cost(self.front.oracle_text)}

    @property
    def mana_abilities(self) -> list[dict]:
        """The activated abilities of this card that add mana, read from its oracle text (`mana_abilities`):
        those of the front face, and of the land on the back of a modal card, which is played as itself."""
        faces = self.faces if self.layout == "modal_dfc" else self.faces[:1]
        return [ability for face in faces for ability in mana_abilities(face.oracle_text, face.type_line, self.produced_mana)]

    @property
    def tap_source(self) -> dict | None:
        """What this card gives when it is simply tapped for mana: {"colors", "amount", "unrestricted", "restriction"}, or None.

        Computed from the abilities whose whole cost is {T} with at most mana or life beside it. `amount`
        is the best of them net of the mana its own cost takes, so a Signet or a filter land ({1}, {T}:
        Add {W}{U}) is one mana and Sol Ring two; `colors` is every color any of them makes. Mana from a
        trigger (firebending, "whenever this attacks, add"), from a sacrifice, or from tapping something
        else is not this: it is no source to count on turn after turn. An ability with a condition on
        activating it gives its colors but is never counted for more than one mana, and mana that may be
        spent only on some things is counted in `amount` like any other: both read a little generously, so
        that a payment the rules allow is not refused.

        Whoever must not overcount reads the rest. `unrestricted` is the most the card gives that can
        pay for anything, in `unrestricted_colors`: 0 for Myr Reservoir and Jegantha, 1 for Hermitic Herbalist,
        whose second ability adds two for Lessons alone, and one colorless for Unclaimed Territory, whose
        colors are for one creature type. `restriction` is what the card says of the rest ("Spend this mana
        only to cast Myr spells or activate abilities of Myr."), or None when all of `amount` and `colors` is
        unrestricted; `restricted_to` is the kinds of spell that sentence is certain to let it cast
        (`restricted_to`).

        A land with no mana ability of its own that Scryfall says makes mana has it from a static effect
        (Urborg, Yavimaya: "each land is a Swamp"), and is one mana of those colors."""
        abilities = self.mana_abilities
        steady = [a for a in abilities if a["steady"] and a["net"] >= 1]
        if not steady:
            return {"colors": sorted(self.produced_mana), "amount": 1, "unrestricted": 1, "unrestricted_colors": sorted(self.produced_mana),
                    "restriction": None, "restricted_to": []} if self.is_land and self.produced_mana and not abilities else None

        def gives(ability: dict) -> int:
            return min(ability["net"], 1) if ability["conditional"] else ability["net"]
        amount, free = max(map(gives, steady)), max((gives(a) for a in steady if not a["restricted"]), default=0)
        colors, anything = sorted({color for a in steady for color in a["colors"]}), sorted({color for a in steady if not a["restricted"] for color in a["colors"]})
        said = list(dict.fromkeys(a["restriction"] for a in steady if a["restricted"]))
        limited = bool(said) and (free < amount or anything != colors)
        return {"colors": colors, "amount": amount, "unrestricted": free, "unrestricted_colors": anything,
                "restriction": " ".join(said) if limited else None,
                "restricted_to": restricted_to(said[0]) if limited and len(said) == 1 else []}  # two sentences are two abilities: nothing is certain of both

    @property
    def text(self) -> str:
        """Oracle text of every face, which is what role heuristics should read."""
        return "\n".join(face.oracle_text for face in self.faces if face.oracle_text)

    @property
    def types(self) -> frozenset[str]:
        """Card types of the front face, the one the card is while in a library or hand."""
        return frozenset(self.front.type_line.split("—")[0].split()) & _CARD_TYPES

    @property
    def is_land(self) -> bool:
        return "Land" in self.types

    @property
    def land_face(self) -> Face | None:
        """The face that can be played as a land from hand, including the back of a modal card.

        A transforming card with a land on the back cannot be played as a land, so it has none.
        """
        if self.is_land:
            return self.front
        if self.layout != "modal_dfc":
            return None
        return next((f for f in self.faces if "Land" in f.type_line.split("—")[0].split()), None)

    @property
    def is_basic(self) -> bool:
        return "Basic" in self.front.type_line.split("—")[0].split()

    @property
    def is_permanent(self) -> bool:
        return bool(self.types - {"Instant", "Sorcery", "Kindred"})


def symbols(mana_cost: str) -> list[str]:
    return _SYMBOL.findall(mana_cost)


def _kinds(named: str, plural: bool) -> list[list[str]] | None:
    """Kinds of card as type-line words, from "artifact or creature", "legendary creature", "Goblins": alternatives, each the
    words a type line must have. "permanent" and "card" are any; a kind told by anything but its types is None."""
    kinds = []
    for kind in named.split(" or "):
        words = [word[:-1] if plural and word.endswith("s") else word for word in kind.split()]
        words = [word for word in words if word.lower() not in ("permanent", "card")]
        if not all(word[:1].isupper() or word.lower() in _TYPE_WORDS for word in words):
            return None
        kinds.append(words)
    return [] if [] in kinds else kinds


def _way(words: str) -> dict:
    """One way of paying an additional cost, as something a table can check against a board; or {"unknown": True}."""
    def count(found) -> int | None:
        return _HOW_MANY.get(found["n"].lower(), int(found["n"]) if found["n"].isdigit() else None)
    if (found := re.fullmatch(rf"sacrifice {_COUNT} (?P<what>.+?)(?: you control)?", words)) and (n := count(found)) is not None \
            and (kinds := _kinds(found["what"], n != 1)) is not None:
        return {"sacrifice": n, "types": kinds}
    if (found := re.fullmatch(rf"discard {_COUNT} (?P<what>(?:.+ )?cards?)(?: at random)?", words)) and (n := count(found)) is not None \
            and (kinds := _kinds(found["what"], n != 1)) is not None:
        return {"discard": n, "types": kinds}
    if (found := re.fullmatch(rf"pay {_COUNT} life", words)) and (n := count(found)) is not None:
        return {"life": n}
    return {"unknown": True}


def additional_cost(oracle_text: str) -> dict | None:
    """What a spell costs beside its mana, where its text says "As an additional cost to cast this spell, ...": {"text":
    those words, "ways": the alternatives it gives, any one of which pays it}. None when there is none, or it is a "may".

    A way is something a board can be checked for, with no judgement: {"sacrifice": n, "types": kinds} (n permanents of
    one of those kinds, each kind the words its type line must have, none for any permanent), {"discard": n, "types":
    kinds} (n other cards in hand) or {"life": n}. Any other way is {"unknown": True}: mana, a graveyard, a reveal, a
    kind told by more than its types ("a creature that dealt damage this turn"). Diabolic Intent was reported castable
    on turns its player controlled no creature to sacrifice."""
    found = _ADDITIONAL.search(oracle_text)
    if not found or found[1].startswith("you may "):
        return None
    ways: list[str] = []
    for piece in found[1].split(" or "):  # "sacrifice an artifact or creature" is one way, "sacrifice a creature or pay {3}{B}" two
        if ways and not _COST_VERB.match(piece):
            ways[-1] += " or " + piece
        else:
            ways.append(piece)
    return {"text": found[1], "ways": [_way(way) for way in ways]}


def restricted_to(sentence: str) -> list[list[str]]:
    """The kinds of spell a restriction lets its mana cast, where it says so by type alone: alternatives, each the words
    a spell's type line must have. "Spend this mana only to cast Dwarf, Equipment, and Saga spells." is [["Dwarf"],
    ["Equipment"], ["Saga"]]; "... an Elf creature spell." is [["Elf", "creature"]]. A kind narrowed by anything a type
    line does not show is left out (a chosen type, a mana value, where the spell is cast from, "noncreature", "kicked"),
    so the list is what is certain, and is empty when nothing is. A sentence that forbids ("This mana can't be spent
    ...") names what the mana may not do, and gives none."""
    if not sentence.startswith("Spend this mana only"):
        return []
    found = []
    for named in _CASTS_ONLY.finditer(sentence):
        for kind in re.split(r",? and/or |,? and |,? or |, ", named["what"]) if not named["narrowed"] else ():
            words = kind.split()
            if words and all(word[0].isupper() or word.lower() in _TYPE_WORDS for word in words) and words not in found:
                found.append(words)
    return found


def mana_abilities(oracle_text: str, type_line: str = "", produced_mana: tuple[str, ...] = ()) -> list[dict]:
    """Every activated ability in a face's oracle text whose effect adds mana, as facts:

        cost     the cost as printed ("{1}, {T}")
        taps     whether {T} is part of the cost
        steady   whether the cost is {T} with nothing but mana or life beside it: usable every turn
        conditional  whether it says "Activate only if" (a Verge's second color, Temple of the False God)
        restricted  whether the mana may be spent only on some things ("Spend this mana only ...", "This mana can't be spent ...")
        restriction  the sentence that says so, or None
        adds     how much mana the effect adds (1 where it varies: "for each", X)
        net      `adds` less the mana in the cost
        varies   whether the amount depends on the board
        colors   the colors (and "C") it can add

    Only "cost: effect" is read. A triggered "add" is no ability to activate, an ability the card grants in
    quotes belongs to something else, and reminder text is skipped, except where it is the whole of a line:
    that is how a land with a basic type states its mana ability. A land's basic types give theirs whether
    stated or not. Colors the text only describes ("any color", "the chosen color") are taken from
    `produced_mana`, Scryfall's answer for the card."""
    found, stated = [], set()
    for line in oracle_text.splitlines():
        line = line.strip()
        line = line[1:-1] if line.startswith("(") and line.endswith(")") and line.count("(") == 1 else re.sub(r"\([^)]*\)", "", line)
        match = _ACTIVATED.match(re.sub(r'"[^"]*"', "", line).strip())
        adds = _ADDS.search(match["effect"]) if match else None
        if not adds:
            continue
        parts = [part.strip() for part in match["cost"].split(",")]
        mana_in = sum(int(s) if s.isdigit() else 0 if s.upper() in ("T", "Q", "X") else 1 for part in parts for s in _SYMBOL.findall(part))
        clause = match["effect"][adds.start():].split(". ")[0]
        varies = bool(_VARIES.search(clause)) or (adds["count"] or "one").lower() not in _NUMBER_WORDS
        amount = 1 if varies else len(_SYMBOL.findall(adds["symbols"])) if adds["symbols"] else _NUMBER_WORDS[adds["count"].lower()]
        colors = {s for s in _SYMBOL.findall(clause) if s in COLORS + "C"}
        if re.search(r"\b(?:color|type)", clause):
            colors |= set(produced_mana)
        stated |= colors
        limits = _RESTRICTS.search(match["effect"])
        found.append({"cost": match["cost"], "taps": "{T}" in parts, "adds": amount, "net": amount - mana_in, "varies": varies,
                      "steady": "{T}" in parts and all(part == "{T}" or _PAID_IN_MANA_OR_LIFE.fullmatch(part) for part in parts),
                      "conditional": "Activate only if" in match["effect"], "restricted": limits is not None, "restriction": limits[0] if limits else None,
                      "colors": sorted(colors)})
    for word in type_line.split("—")[-1].split() if "Land" in type_line.split("—")[0] else ():
        color = _BASIC_LAND_TYPES.get(word)
        if color and color not in stated:
            found.append({"cost": "{T}", "taps": True, "adds": 1, "net": 1, "varies": False, "steady": True, "conditional": False, "restricted": False, "restriction": None, "colors": [color]})
    return found


def color_pips(mana_cost: str) -> dict[str, float]:
    """Colored requirements of a cost. A hybrid symbol is split between its colors."""
    pips = dict.fromkeys(COLORS, 0.0)
    for symbol in symbols(mana_cost):
        colors = [part for part in symbol.split("/") if part in COLORS]
        for color in colors:
            pips[color] += 1 / len(colors)
    return pips
