"""The card fields the simulator uses, trimmed from Scryfall card objects."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from .brackets import is_game_changer

COLORS = "WUBRG"
_SYMBOL = re.compile(r"\{([^}]+)\}")
_CARD_TYPES = frozenset("Artifact Battle Creature Enchantment Instant Kindred Land Planeswalker Sorcery".split())
_BASIC_LAND_TYPES = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
                 "thirteen": 13, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
# An activated ability, "cost: effect", after an ability word if there is one ("Metalcraft — {T}: Add ...").
_ACTIVATED = re.compile(r"^(?:[^—:{]{1,40} — )?(?P<cost>[^:]+): (?P<effect>.+)$")
# The first thing an effect adds: symbols ("{W}{U}", and the first of "{B}{B}, {B}{R}, or {R}{R}"), or mana counted in words.
_ADDS = re.compile(r"\b[Aa]dds? (?:(?:an amount of |that much |X )?(?P<symbols>(?:\{[^}]+\})+)|(?:an additional )?(?P<count>an amount of|\w+) mana\b)")
_VARIES = re.compile(r"for each|equal to|that much|\bX\b", re.IGNORECASE)
_MANA_PAID = re.compile(r"(?:\{[^}]+\})+")
_LIFE_PAID = re.compile(r"Pay (\d+) life", re.IGNORECASE)


def _itself(name: str, *, it: bool = False) -> str:
    """A pattern for the permanent or card an ability is on, as its own text names it: "this artifact", "this token", its
    name whole or up to its comma ("Sacrifice Boromir"), and with `it`, where an effect goes on speaking of it, "it"."""
    return "(?:this [A-Za-z]+" + ("|it" if it else "") + "".join("|" + re.escape(n) for n in dict.fromkeys((name, name.split(",")[0])) if n) + ")"


# A loyalty cost (rule 606.4), as the card data writes the symbol: "+1", "−2" with a minus sign, "0", "−X".
_LOYALTY = re.compile(r"(?P<sign>[+−-]?)(?P<n>\d+|X)")
# The keyword abilities that are activated abilities with a cost of their own, each as its rule gives it (702.6a, 702.67a,
# 702.87a, 702.151a, 702.84a, 702.29a and e, 702.53a, 702.107a, 702.97a, 702.128a, 702.129a, 702.141a, 702.122a, 702.171a,
# 702.184a): the cost, where the card is while the ability functions, and whether it says "Activate only as a sorcery".
# "Cycling [cost]" means "[Cost], Discard this card: Draw a card", and functions only in a hand. A rule's list, not cards.
_FROM_GRAVEYARD = "{cost}, Exile this card from your graveyard"
_CREW = "Tap any number of other untapped creatures you control with total power {cost} or greater"
_KEYWORDS = {
    "equip": ("{cost}", "battlefield", True), "fortify": ("{cost}", "battlefield", True), "level up": ("{cost}", "battlefield", True),
    "reconfigure": ("{cost}", "battlefield", True), "unearth": ("{cost}", "graveyard", True),
    "cycling": ("{cost}, Discard this card", "hand", False), "transmute": ("{cost}, Discard this card", "hand", True), "outlast": ("{cost}, {{T}}", "battlefield", True),
    "scavenge": (_FROM_GRAVEYARD, "graveyard", True), "embalm": (_FROM_GRAVEYARD, "graveyard", True), "eternalize": (_FROM_GRAVEYARD, "graveyard", True),
    "encore": (_FROM_GRAVEYARD, "graveyard", True), "crew": (_CREW, "battlefield", False), "saddle": (_CREW, "battlefield", True),
    "station": ("Tap another untapped creature you control", "battlefield", True),
}
# What an activated ability's own text says of when it can be activated (rule 602.5d), and of the turn it can be activated in.
_AS_A_SORCERY = re.compile(r"\bonly as a sorcery\b", re.IGNORECASE)
_ON_ONES_OWN_TURN = re.compile(r"\bonly during your (?:own )?(?:turn|upkeep|main phase)", re.IGNORECASE)
# Such a keyword as a line of text: "Equip {2}", "Basic landcycling {1}{G}", "Crew 3", "Station", "Equip—Pay 3 life.", "Equip legendary creature {1}".
_KEYWORD_ABILITY = re.compile(r"(?P<keyword>(?:[A-Z][a-z]+ )?[A-Za-z]*?(?P<cycling>[Cc]ycling)|" + "|".join(k.capitalize() for k in _KEYWORDS if k != "cycling")
                              + r")(?:(?: [a-z][a-z ]*?)? (?P<cost>(?:\{[^}]+\})+|\d+)|—(?P<words>[^.]+)\.?)?")
_OF_THE_MANA = re.compile(r"\b(?:that|this) mana\b|\bnext cast\b")  # a sentence about the mana being spent, not about it being made
_FOR_EACH = re.compile(r"\bfor each (?P<what>[A-Za-z][\w '-]*?) you control(?P<narrowed>[^.]*)")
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
# The three kinds of card whose text box is striated (rules 711, 716 and 721): everything printed from one level's marker to the next
# is part of that level's static ability, and the card has it only at that level. Each marker is a whole line of the text
# as the card data gives it, or begins one: "LEVEL 2-6" and "LEVEL 7+", then the level's power/toughness box on a line of
# its own; "{3}{U}: Level 2"; "8+ | Flying". A d20 table has lines that begin like a station symbol, so a station card is
# told by its keyword.
_LEVEL_MARKERS = {"leveler": re.compile(r"LEVEL (?P<low>\d+)(?:-(?P<high>\d+)|\+)"), "class": re.compile(r"(?P<bar>.+: Level (?P<low>\d+))"),
                  "station": re.compile(r"(?P<low>\d+)\+ \| (?P<first>.+)")}
_LEVEL_COUNTERS = {"leveler": "level", "station": "charge"}   # a Class's level is a designation (rule 716.2b), not a counter
_BOX = re.compile(r"(?P<power>[\d*+-]+)/(?P<toughness>[\d*+-]+)")
_TAPPED_ENTRY = re.compile(r"^([^\n]+?) enters (?:the battlefield )?tapped"
                           r"(?:(?: and)? with [^.\n]+ counters? on it| and doesn't untap during your untap step)?\.(?:\s|$)", re.M | re.I)
_SELF_SUBJECTS = {"this " + kind.lower() for kind in _CARD_TYPES} | {"this permanent", "this token"}


def always_enters_tapped(text: str, name: str | None = None) -> bool:
    """A face's own unconditional entry instruction. Without a name, retain the workshop's text-only estimate."""
    if name is None:
        return any(not re.search(r"\b(?:unless|if)\b", sentence, re.I)
                   for sentence in re.findall(r"[^.\n]*\benters (?:the battlefield )?tapped\b[^.\n]*", text, re.I))
    for match in _TAPPED_ENTRY.finditer(text):
        subject = match[1].strip().casefold()
        if subject in _SELF_SUBJECTS or subject in (name.casefold(), name.partition(",")[0].casefold()):
            return True
    return False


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
                   game_changer=is_game_changer(obj["name"]), faces=faces,
                   edhrec_rank=obj.get("edhrec_rank"), price_usd=float(price) if price else None,
                   scryfall_uri=(obj.get("scryfall_uri") or "").split("?")[0])

    @classmethod
    def from_dict(cls, data: dict) -> Card:
        fields = dict(data)
        fields["game_changer"] = is_game_changer(fields["name"])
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
        and never the text of what the card does. `mana` is the one description of the card as a source
        of mana: its mana abilities (`mana_abilities`), each with what it makes and everything it costs,
        which is what the table plans and checks payments with and pays the costs of. `produces` and
        `mana_amount` are the short answer for whoever only asks what tapping it gives turn after turn
        (`tap_source`): nothing for a card that makes mana some other way. `additional_cost` is what
        casting it costs beside its mana, as ways a board can be checked for. `combat` is what a
        permanent's text says of combat beyond its keywords (`combat_facts`). `abilities` is its other
        activated abilities, those that add no mana, each with its text and what it costs
        (`activated_abilities`): a Class's level bars are among them, each with the `level` it gives.

        All of that is what the card has at all times. What a leveler, a Class or a station card has
        only at a level (`striations`) is in `levels`, each {"counter", "min", "max", "lines", "keywords",
        "mana", "abilities", "combat", and for a leveler's level its "power" and "toughness"}: `lines`
        are the level's abilities as printed, by which a table tells that a trigger someone speaks of
        is one the card has only there; `counter` is the
        kind of counter that is counted ("level", "charge"), or None for a Class's level, which is a
        designation and no counter (rule 716.2b).

        Read from the card's text once: a table asks for it at every payment and every count of mana, a game through,
        and reading it again each time was a quarter of the time a scripted game took. Whoever is handed it reads it
        and changes nothing in it."""
        read = self.__dict__.get("_table_facts")   # beside the fields of a frozen card, and no part of what it is
        if read is None:
            read = self._read()
            if self.layout == "adventure" and "Adventure" in self.faces[-1].type_line.split():
                face = self.faces[-1]
                read["adventure"] = {"name": face.name, "mana_cost": face.mana_cost, "type_line": face.type_line,
                                     "types": sorted(_CARD_TYPES.intersection(face.type_line.split("—")[0].split())),
                                     "additional_cost": additional_cost(face.oracle_text)}
            if self.layout == "split" and all({"Instant", "Sorcery"}.intersection(f.type_line.split()) for f in self.faces):
                read["halves"] = []
                for face in self.faces:
                    symbols = re.findall(r"\{([^}]+)\}", face.mana_cost)
                    value = sum(int(part) if part.isdigit() else int(part != "X") for part in (s.partition("/")[0] for s in symbols))
                    read["halves"].append({"name": face.name, "mana_cost": face.mana_cost, "mana_value": value, "type_line": face.type_line,
                                           "types": sorted(_CARD_TYPES.intersection(face.type_line.partition("—")[0].split())),
                                           "keywords": _keywords_listed(face.oracle_text.splitlines()), "additional_cost": additional_cost(face.oracle_text)})
            if self.layout == "modal_dfc" and not self.is_land and (land := self.land_face):
                land_mana = mana_abilities(land.oracle_text, land.type_line, self.produced_mana, name=land.name)
                mana_lines = {way["text"] for way in land_mana}
                read["land_back"] = {"name": land.name, "type_line": land.type_line, "types": sorted(_CARD_TYPES.intersection(land.type_line.split("—")[0].split())), "mana": land_mana,
                                     **({"enters_tapped": True} if always_enters_tapped(land.oracle_text, land.name) else {}),
                                     "abilities": [a for a in activated_abilities(land.oracle_text, land.name)
                                                   if a["text"] not in mana_lines]}
                read["front_mana"] = mana_abilities(self.front.oracle_text, self.front.type_line, self.produced_mana, name=self.front.name)
            self.__dict__["_table_facts"] = read
        return read

    def _read(self) -> dict:
        source = self.tap_source or {"colors": [], "amount": 1}
        plain, levels = self.striations(self.front)
        always, inside = "\n".join(plain), "\n".join(line for level in levels for line in level["lines"])

        def only_at_a_level(keyword: str) -> bool:
            named = re.compile(rf"\b{re.escape(keyword)}\b", re.IGNORECASE)
            return bool(named.search(inside)) and not named.search(always)

        def abilities(lines: list[str], mana: list[dict], face: Face = self.front) -> list[dict]:
            return [ability for ability in activated_abilities("\n".join(lines), face.name) if not any(ability["text"] == way["text"] for way in mana)]
        # Every face's, since a permanent may be either and an activation names its ability by its text; a Class's level bars with them.
        printed = [ability for face in self.faces for before, steps in [self.striations(face)]
                   for ability in abilities([*before, *(step["bar"] for step in steps if step["bar"])], self.mana_abilities, face)]
        return {"mana_value": self.mana_value, "types": sorted(self.types), "type_line": self.front.type_line,
                **({"enters_tapped": True} if always_enters_tapped(always, self.front.name) else {}),
                "keywords": sorted(keyword for keyword in self.keywords if not only_at_a_level(keyword)),
                "power": self.front.power, "toughness": self.front.toughness, "loyalty": self.front.loyalty,
                "mana_cost": self.front.mana_cost, "produces": source["colors"], "mana_amount": source["amount"],
                "mana": self.mana_abilities, "additional_cost": additional_cost(self.front.oracle_text),
                "abilities": printed, "combat": combat_facts(always, self.front.name) if self.is_permanent else None,
                **({"levels": [{"counter": level["counter"], "min": level["min"], "max": level["max"], "lines": list(level["lines"]), "keywords": _keywords_listed(level["lines"]),
                                "mana": (mana := mana_abilities("\n".join(level["lines"]), produced_mana=self.produced_mana, name=self.front.name)),
                                "abilities": abilities(level["lines"], mana), "combat": combat_facts("\n".join(level["lines"]), self.front.name),
                                **({"power": level["box"][0], "toughness": level["box"][1]} if level["box"] else {})} for level in levels]} if levels else {})}

    def striations(self, face: Face) -> tuple[list[str], list[dict]]:
        """A face's oracle text as the rules read a striated text box: the lines that are treated normally (rules 711.4,
        716.3, 721.4: whatever is printed before the first level marker), and its levels in order, each {"counter",
        "min", "max", "box", "bar", "lines"}. A level's `lines` are the abilities the card has only at that level;
        `box` is a leveler's (power, toughness) there; `bar` a Class's level bar as printed. A card of no such
        kind has every line and no levels. Hearthhull's last line, read as an ability it always has, decided a game."""
        lines = face.oracle_text.splitlines()
        kind = "station" if "Station" in self.keywords else "class" if "Class" in face.type_line.partition("—")[2].split() else "leveler"
        marker = _LEVEL_MARKERS[kind]
        plain, levels = [], []
        for line in lines:
            found = marker.fullmatch(line)
            if found:
                at = found.groupdict()
                levels.append({"counter": _LEVEL_COUNTERS.get(kind), "min": int(at["low"]), "max": int(at["high"]) if at.get("high") else None,
                               "box": None, "bar": at.get("bar"), "lines": [at["first"]] if at.get("first") else []})
            elif levels and kind == "leveler" and not levels[-1]["lines"] and levels[-1]["box"] is None and (box := _BOX.fullmatch(line)):
                levels[-1]["box"] = (box["power"], box["toughness"])
            else:
                (levels[-1]["lines"] if levels else plain).append(line)
        return plain, levels

    def reading(self, face: Face | None = None) -> list[str]:
        """A face's oracle text (every face's, without one) as lines for a reader, a model above all: the text as
        printed, except that each level of a striated card is one line that holds everything the level gives, so that
        no ability of a level can be read as one the card always has. "With 8 or more charge counters on it, it has:
        \"Flying, vigilance, haste\" and \"Whenever you sacrifice a land, each opponent loses 2 life.\"" Code that
        parses a card reads `oracle_text`, which is left as the card data has it."""
        if face is None:
            return [line for each in self.faces for line in self.reading(each)]
        plain, levels = self.striations(face)
        return plain + [_level_said(level) for level in levels]

    @property
    def read(self) -> str:
        """`reading`, every face, as one line: what a list of cards gives beside each name."""
        return " ".join(" ".join(self.reading()).split())

    @property
    def mana_abilities(self) -> list[dict]:
        """The activated abilities of this card that add mana, read from its oracle text (`mana_abilities`):
        those of the front face, and of the land on the back of a modal card, which is played as itself.
        One it has only at a level is not among them (`striations`; `table_facts` gives those by level).

        A land with no mana ability of its own that Scryfall says makes mana has it from a static effect
        (Urborg, Yavimaya: "each land is a Swamp"), and is tapped for one mana of those colors."""
        faces = self.faces if self.layout == "modal_dfc" else self.faces[:1]
        found = [ability for face in faces for ability in mana_abilities("\n".join(self.striations(face)[0]), face.type_line, self.produced_mana, name=face.name)]
        levelled = any(level["lines"] for face in faces for level in self.striations(face)[1])
        return found or ([tapped_for(sorted(self.produced_mana))] if self.is_land and self.produced_mana and not levelled else [])

    @property
    def tap_source(self) -> dict | None:
        """What this card gives when it is simply tapped for mana: {"colors", "amount", "unrestricted", "restriction"}, or None.
        The short answer, for whoever asks what a card adds to a deck's mana turn after turn; the whole of it is
        `mana_abilities`, which the table is given.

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
        (`restricted_to`)."""
        steady = [a for a in self.mana_abilities if a["steady"] and a["net"] >= 1]
        if not steady:
            return None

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


def _level_said(level: dict) -> str:
    """One level of a striated card as a sentence that holds all it gives (rules 711.2, 716.2a and 721.2a)."""
    low, high = level["min"], level["max"]
    has = [f'"{line}"' for line in level["lines"]]
    gives = (" and ".join([", ".join(has[:-1]), has[-1]]) if len(has) > 1 else has[0]) if has else ""
    gives += "" if not has or level["lines"][-1].endswith((".", '"', ")")) else "."
    if level["bar"]:
        return f"{level['bar']}. At level {low} or greater, it has: {gives}" if gives else f"{level['bar']}."
    count = f"{low} or more" if high is None else f"exactly {low}" if high == low else f"{low} to {high}"
    said = f"With {count} {level['counter']} counters on it, it "
    if level["box"]:
        return said + f"is {level['box'][0]}/{level['box'][1]}" + (f" and has: {gives}" if gives else ".")
    return said + f"has: {gives}"


def _keywords_listed(lines: list[str]) -> list[str]:
    """The keywords a level's lines list by themselves ("Flying, vigilance, haste"): Scryfall names a leveler's among the
    card's keywords and a station card's not at all, so they are read where they are printed."""
    found = []
    for line in (re.sub(r"\([^)]*\)", "", line).strip() for line in lines):
        parts = [part.strip() for part in re.split(r"[,;]", line)]
        if line and "." not in line and ":" not in line and all(0 < len(part.split()) <= 3 for part in parts):
            found += [part.capitalize() for part in parts]
    return found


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
    """One way of paying an additional cost, as something a table can check against a board; or {"unknown": True}. A
    sacrifice that may not be the permanent whose cost it is ("sacrifice another creature") says so with `other`."""
    def count(found) -> int | None:
        return _HOW_MANY.get(found["n"].lower(), int(found["n"]) if found["n"].isdigit() else None)
    if (found := re.fullmatch(rf"sacrifice (?:(?P<another>another)|{_COUNT}(?P<others> other)?) (?P<what>.+?)(?: you control)?", words)) \
            and (n := 1 if found["another"] else count(found)) is not None and (kinds := _kinds(found["what"].replace(" and/or ", " or "), n != 1)) is not None:
        return {"sacrifice": n, "types": kinds, **({"other": True} if found["another"] or found["others"] else {})}
    if (found := re.fullmatch(rf"discard {_COUNT} (?P<what>(?:.+ )?cards?)(?: at random)?", words)) and (n := count(found)) is not None \
            and (kinds := _kinds(found["what"], n != 1)) is not None:
        return {"discard": n, "types": kinds}
    if (found := re.fullmatch(rf"pay {_COUNT} life", words)) and (n := count(found)) is not None:
        return {"life": n}
    return {"unknown": True}


# The keyword abilities that say who may block a creature or what its combat damage does (rule 702: fear, intimidate, shadow,
# skulk, horsemanship, landwalk, protection, wither, banding), beside the ones a table works out itself. A rule's list, not cards.
_COMBAT_KEYWORD = re.compile(r"(?:fear|intimidate|shadow|skulk|horsemanship|wither|banding|protection from\b.*|[a-z]+walk|trample over planeswalkers)", re.IGNORECASE)
_SPEAKS_OF_COMBAT = re.compile(r"\bblock(?:s|ed|ing|er|ers)?\b|\battack(?:s|ed|ing|er|ers)?\b|\bcombat damage\b|\bprevent\b[^.]*\bdamage\b|\bdouble\b[^.]*\bdamage\b"
                               r"|\bprotection from\b|\b(?:infect|toxic|wither|fear|intimidate|shadow|skulk|horsemanship|banding)\b", re.IGNORECASE)
# Lines that are no static ability of a permanent: a trigger (with its ability word, its modes and its table of results), a chapter, what a card says of itself as a spell.
_NOT_STATIC = re.compile(r"(?:[^—]{1,40} — )?(?:When|Whenever|At)\b|[IVX]+(?:, [IVX]+)* — |•|\d+(?:—\d+)? \||This spell\b|You may cast\b|As an additional cost\b")
_ONLY_NONCOMBAT = re.compile(r"^(?=.*\bnoncombat damage\b)(?!.*\b(?:block|attack|combat damage\b))", re.IGNORECASE)
_CONDITION = re.compile(r"\b(?:as long as|unless|if|while|during|except|only)\b", re.IGNORECASE)
_ATTACHED_TO = re.compile(r"(?:Enchanted|Equipped) (?:creature|permanent)\b")
_GIVES_HASTE = re.compile(r"\bha(?:s|ve)\b[^.]*\bhaste\b", re.IGNORECASE)
# What a sentence about one permanent says flatly, each with the fact it is: the rest of what the table applies to a creature in combat.
_FLATLY = (("unblockable", re.compile(r"\bcan't be blocked\b(?! by\b)", re.IGNORECASE)),
           ("cant_block", re.compile(r"\bcan't (?:attack or )?block\b(?! (?:creatures|more|alone)\b)", re.IGNORECASE)),
           ("as_counters", re.compile(r"\bha(?:s|ve)\b[^.]*\binfect\b", re.IGNORECASE)))
_POISONS = re.compile(r"\binfect\b|\btoxic \d+", re.IGNORECASE)
# What a sentence the table cannot apply bears on: whether a block is legal, whether an attack is, what combat damage comes to.
_BEARS_ON = (("block", re.compile(r"\bcan(?:'t)? (?:attack or )?block\b|\bcan(?:'t)? be blocked\b|\bmust be blocked\b|\bblocks? each\b|\bable to block\b|\bprotection from\b"
                                  r"|\b(?:fear|intimidate|shadow|skulk|horsemanship|banding)\b|walk\b", re.IGNORECASE)),
             ("attack", re.compile(r"\bcan(?:'t)? attack\b|\battacks? each \w+ if able\b|\bmust attack\b", re.IGNORECASE)),
             ("damage", re.compile(r"damage|\bprevent|\bprotection from\b|(?<!you )\bha(?:s|ve)\b|\bgets?\b|\bgains?\b|\b(?:infect|toxic|wither|banding)\b|\bdouble\b", re.IGNORECASE)))


def _no_facts() -> dict:
    return {"cant_block": False, "unblockable": False, "as_counters": False, "haste": False, "toxic": 0, "says": []}


def combat_facts(oracle_text: str, name: str = "") -> dict:
    """What a permanent's text says of combat beyond the keywords Scryfall lists, as facts a table can use. Of the permanent itself:

        cant_block    it can't block ("This creature can't block.", and decayed, which rule 702.147a defines as that)
        unblockable   it can't be blocked, said flatly
        as_counters   it has infect: its damage is poison counters to a player and -1/-1 counters on a creature (rule 702.90)
        modifies_own_toughness   its static text gives itself a toughness modifier the table cannot calculate
        toxic         the poison counters its combat damage gives a player besides (rule 702.164c), all its toxic added up
        says          whatever else it says of itself in combat that is always true while it is in play: a keyword that limits
                      blocking or changes damage (fear, shadow, protection from red), and each sentence that speaks of its
                      attacking, its blocking or its combat damage, as {"text", "on"}. `text` is the card's words, for a
                      player to read; `on` says what it bears on, of "block", "attack" and "damage".

    `host` is the same facts for the permanent it is attached to, from its sentences about "enchanted creature" and "equipped
    creature" (Aqueous Form, Whispersilk Cloak, Grafted Exoskeleton), and with them `haste`, where it says flatly that the
    creature has it: nothing of combat, and what rule 302.6 asks of a creature that came this turn. `others` is what it says, as `says` has it, of anything
    else: "Creatures you control ...", "Each creature assigns combat damage equal to its toughness ...".

    Nothing under a `says` or in `others` is something a table can apply: each is there so that a table knows not to trust its
    own sums or its own check of a block, and can say which card is why. Triggered and activated abilities are left out (a
    trigger is offered when it happens, and an activated ability does nothing until its player uses it), and so is what a card
    grants in quotes, and its reminder text. A sentence with a condition ("as long as", "unless") is never a flat fact."""
    itself = _itself(name)
    facts: dict = {**_no_facts(), "host": _no_facts(), "others": []}

    def said(text: str) -> dict:
        return {"text": text, "on": [what for what, words in _BEARS_ON if words.search(text)]}
    for line in (re.sub(r'"[^"]*"', "", re.sub(r"\([^)]*\)", "", line)).strip() for line in oracle_text.splitlines()):
        if not line or _NOT_STATIC.match(line) or (":" in line and _ACTIVATED.match(line)):
            continue
        parts = [part.strip() for part in re.split(r"[,;]", line)]
        if "." not in line and all(len(part.split()) <= 4 or part.lower().startswith("protection from") for part in parts):  # a line of keywords
            for part in parts:
                if part.lower() == "infect":
                    facts["as_counters"] = True
                elif found := re.fullmatch(r"toxic (\d+)", part, re.IGNORECASE):
                    facts["toxic"] += int(found[1])
                elif part.lower() == "decayed":
                    facts["cant_block"] = True
                elif _COMBAT_KEYWORD.fullmatch(part):
                    facts["says"].append(said(part))
            continue
        for sentence in (sentence.strip() for sentence in re.split(r"(?<=\.) ", line)):
            if re.search(rf"(?:^|, | — ){itself} gets [+-](?:\d+|X)/[+-](?:[1-9]\d*|X)\b", sentence, re.I):
                facts["modifies_own_toughness"] = True
            if _ATTACHED_TO.match(sentence) and _GIVES_HASTE.search(sentence) and not _CONDITION.search(sentence):
                facts["host"]["haste"] = True  # no word of combat, and one a table needs for rule 302.6: "Equipped creature has haste and shroud."
            if not _SPEAKS_OF_COMBAT.search(sentence) or _ONLY_NONCOMBAT.search(sentence):
                continue
            about = facts if re.match(rf"{itself}\b", sentence, re.IGNORECASE) else facts["host"] if _ATTACHED_TO.match(sentence) else None
            if not said(sentence)["on"]:
                continue
            if about is None:
                facts["others"].append(said(sentence))
                continue
            rest = sentence
            if not _CONDITION.search(sentence):  # what it says flatly is a fact; anything it says besides is still said
                for fact, words in _FLATLY:
                    about[fact] = about[fact] or bool(words.search(sentence))
                    rest = words.sub(lambda found: "can't attack" if "attack" in found[0] else "", rest) if fact != "as_counters" else rest
                about["toxic"] += sum(int(n) for n in re.findall(r"\btoxic (\d+)", sentence, re.IGNORECASE))
                rest = _POISONS.sub("", rest)
            if _SPEAKS_OF_COMBAT.search(rest) and said(rest)["on"]:
                about["says"].append(said(sentence))
    return facts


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


def _is_mana(symbol: str) -> bool:
    """Whether a symbol in braces is mana to be paid: a number, X, a color, colorless, snow, or a hybrid or Phyrexian of those."""
    return all(part in (*COLORS, "C", "S", "P", "X") or part.isdigit() for part in symbol.upper().split("/"))


def _cost_parts(cost: str, name: str = "") -> list[str]:
    """The parts of an activation cost, which commas part. A comma in the card's own name parts no cost: "Exile Wilson,
    Ardent Bear from your graveyard" is one part."""
    kept = name.replace(",", "\0")
    return [part.strip().replace("\0", ",") for part in (cost.replace(name, kept) if name else cost).split(",") if part.strip()]


def cost_facts(cost: str, name: str = "") -> dict:
    """An activation cost, the words before an ability's colon, as facts a table can pay it by. Every part of the cost
    is read as one of these, or is `owed`:

        taps, untaps  whether {T} and {Q} are part of it
        mana          the mana it takes, as printed ("{2}{U}", "{X}"); "" for none
        life          life paid ("Pay 2 life" is 2; "Pay X life" is "X")
        loyalty       a loyalty cost (rule 606.4), the counters put on its permanent or taken off: 1, -2, 0, "-X"; None for any other cost
        counters      counters taken off its permanent or put on it, each {"kind", "delta"}: "Remove a charge counter from
                      this artifact" is {"kind": "charge", "delta": -1}, and "Remove X ..." has "delta": "-X"
        sacrifice, exile, discard  whether the permanent or card itself is sacrificed ("Sacrifice this artifact"), exiled
                      ("Exile this card from your graveyard") or discarded ("Discard this card")
        gives         what else is given up, which only its player can choose, each as `additional_cost` gives a way:
                      {"sacrifice": n, "types": kinds, "other": True where it may not be the permanent itself},
                      {"discard": n, "types": kinds}, or {"tap": n, "types": kinds, "other"} for "Tap three untapped
                      Zombies you control" and "Tap another untapped creature you control"
        owed          every other part, in the card's words ("Exile two cards from your graveyard", "{E}{E}"): nobody
                      but its player can pay those

    `name` is the face's own, which a card uses for itself ("Sacrifice Boromir"). Nothing here says whether the cost
    can be paid: that is a board's to answer."""
    itself = "(?:this [A-Za-z]+" + "".join("|" + re.escape(n) for n in dict.fromkeys((name, name.split(",")[0])) if n) + ")"
    facts: dict = {"taps": False, "untaps": False, "mana": "", "life": 0, "loyalty": None, "counters": [], "sacrifice": False, "exile": False, "discard": False,
                   "gives": [], "owed": []}
    parts = _cost_parts(cost, name)

    def amount(word: str) -> int | str | None:
        return "X" if word.upper() == "X" else _HOW_MANY.get(word.lower()) or (int(word) if word.isdigit() and int(word) else None)
    for part in parts:
        symbols = _SYMBOL.findall(part) if _MANA_PAID.fullmatch(part) else None
        if symbols is not None and all(symbol.upper() in ("T", "Q") or _is_mana(symbol) for symbol in symbols):
            facts["taps"], facts["untaps"] = facts["taps"] or "T" in map(str.upper, symbols), facts["untaps"] or "Q" in map(str.upper, symbols)
            facts["mana"] += "".join(f"{{{symbol}}}" for symbol in symbols if symbol.upper() not in ("T", "Q"))
        elif len(parts) == 1 and (found := _LOYALTY.fullmatch(part)):
            facts["loyalty"] = "-X" if found["n"] == "X" else int(found["n"]) * (1 if found["sign"] in ("+", "") else -1)
        elif found := re.fullmatch(r"Pay (\d+|X) life", part, re.IGNORECASE):
            facts["life"] = "X" if found[1].upper() == "X" else int(found[1])
        elif re.fullmatch(rf"Sacrifice {itself}", part, re.IGNORECASE):
            facts["sacrifice"] = True
        elif re.fullmatch(rf"Exile {itself}(?: from your (?:graveyard|hand))?", part, re.IGNORECASE):
            facts["exile"] = True
        elif re.fullmatch(r"Discard this card", part, re.IGNORECASE):
            facts["discard"] = True
        elif (found := re.fullmatch(rf"(?P<verb>Remove|Put) {_COUNT} (?P<kind>\S+) counters? (?:from|on) {itself}", part, re.IGNORECASE)) and (n := amount(found["n"])):
            taken = found["verb"].lower() == "remove"
            facts["counters"].append({"kind": found["kind"], "delta": ("-X" if taken else "X") if n == "X" else -n if taken else n})
        elif "at random" not in part and (way := _way(part[:1].lower() + part[1:])) and way.get("sacrifice", way.get("discard")):
            facts["gives"].append(way)  # a number of them: X, "all" and "any number of" are nothing a table can hold a payment to
        elif (found := re.fullmatch(rf"Tap (?:(?P<another>another)|{_COUNT}) untapped (?P<what>.+?) you control", part, re.IGNORECASE)) \
                and (n := 1 if found["another"] else amount(found["n"])) not in (None, "X") and (kinds := _kinds(found["what"], n != 1)) is not None:
            facts["gives"].append({"tap": n, "types": kinds, **({"other": True} if found["another"] else {})})
        else:
            facts["owed"].append(part)
    return facts


def _functions_in(ability: str) -> str:
    """The zone a card is in while this ability of it, written "cost: effect", can be activated (rule 113.6): the
    battlefield, unless it speaks of "this card", which a card says of itself only where it is no permanent: its hand
    where it is discarded or goes from there, exile where it is there, and else its graveyard."""
    said = ability.lower()
    if "this card" not in said:
        return "battlefield"
    return "hand" if "discard this card" in said or "from your hand" in said else "exile" if "exile" in said and "graveyard" not in said else "graveyard"


def activated_abilities(oracle_text: str, name: str = "") -> list[dict]:
    """Every activated ability in a face's oracle text, mana abilities included, each as {"text": the ability as printed,
    less its reminder text; "cost": the cost as printed; "price": that cost as facts (`cost_facts`); "zone": where the
    card is while the ability can be activated; "timing": "sorcery" where it can be activated only as a sorcery could
    be cast, "own_turn" where only in its controller's own turn, else None}. An ability written "cost: effect" is read
    as written, after an ability word if it has one ("Channel — {3}{U}, Discard this card: ..."); a keyword that stands
    for an activated ability is read as its rule gives it (`_KEYWORDS`): "Cycling {2}" costs "{2}, Discard this card"
    from a hand at any time, "Equip {1}" costs "{1}" as a sorcery, "Crew 3" costs tapping creatures, which is `owed`. A
    loyalty ability is a sorcery's in its timing (rule 606.3), and so is a Class's level bar ("{1}{R}: Level 2", rule
    716.2a), which also says which level the Class becomes, as `level`.

    An ability the card grants in quotes belongs to something else and is left out. Whether it has been activated
    already this turn ("only once each turn", a second loyalty ability) is nothing a card's text can say."""
    found = []
    for line in oracle_text.splitlines():
        line = re.sub(r'"[^"]*"', "", re.sub(r"\([^)]*\)", "", line)).strip()
        keyword = _KEYWORD_ABILITY.fullmatch(line)
        if keyword:
            template, zone, sorcery = _KEYWORDS["cycling" if keyword["cycling"] else keyword["keyword"].lower()]
            given = keyword["cost"] or keyword["words"]
            if given or "{cost}" not in template:
                cost = template.format(cost=given)
                found.append({"text": line, "cost": cost, "price": cost_facts(cost, name), "zone": zone, "timing": "sorcery" if sorcery else None})
            continue
        match = _ACTIVATED.match(line)
        if match:
            level, price = re.fullmatch(r"Level (\d+)", match["effect"]), cost_facts(match["cost"], name)
            timing = "sorcery" if level or price["loyalty"] is not None or _AS_A_SORCERY.search(match["effect"]) else "own_turn" if _ON_ONES_OWN_TURN.search(match["effect"]) else None
            found.append({"text": match[0], "cost": match["cost"], "price": price, "zone": _functions_in(match[0]), "timing": timing, **({"level": int(level[1])} if level else {})})
    return found


def tapped_for(colors: list[str], amount: int = 1) -> dict:
    """The plainest mana ability there is, "{T}: Add" that much mana of any of these colors, as `mana_abilities` gives one."""
    return {"text": "{T}: Add " + (" or ".join(f"{{{color}}}" for color in colors) or "mana") + ".", "cost": "{T}", "price": cost_facts("{T}"), "taps": True, "mana_in": 0,
            "life": 0, "sacrifice": False, "owed": [], "steady": True, "conditional": False, "restricted": False, "restriction": None, "spells": [],
            "makes": [list(colors)] * amount, "adds": amount, "net": amount, "varies": False, "per": None, "colors": list(colors), "damage": 0, "riders": [], "later": []}


def mana_abilities(oracle_text: str, type_line: str = "", produced_mana: tuple[str, ...] = (), *, name: str = "") -> list[dict]:
    """Every activated ability in a face's oracle text whose effect adds mana, as facts. This is the one description
    of a source of mana: `Card.tap_source` sums it up, and the table is given it whole.

        text     the ability as printed, less its reminder text
    What it costs:
        cost     the cost as printed ("{1}, {T}")
        taps     whether {T} is part of the cost
        mana_in  how much mana the cost takes
        life     life paid ("Pay 1 life")
        sacrifice  whether the permanent itself is sacrificed ("Sacrifice this artifact", a Treasure's "Sacrifice this token")
        owed     every other part of the cost, in the card's words ("Tap an untapped creature you control"): nobody but its
                 player can pay those
        steady   whether the cost is {T} with nothing but mana or life beside it: usable every turn
        conditional  whether it says "Activate only if" (a Verge's second color, Temple of the False God)
    What it makes:
        makes    the mana it adds, one entry a mana, each the colors (and "C") that mana can be: [["W"], ["U"]] for a
                 Signet, [["B", "R"]] for "Add {B} or {R}", three times all five for "three mana of any one color"
        adds     how much that is (1 where it varies: "for each", X)
        net      `adds` less `mana_in`
        varies   whether the amount depends on the board
        per      where it varies as "for each Swamp you control": those kinds, as type-line words, to be counted among
                 its controller's permanents ([["Swamp"]]); None for any other way of varying
        colors   every color it can add
    What comes with the mana:
        restricted  whether the mana may be spent only on some things ("Spend this mana only ...", "This mana can't be spent ...")
        restriction  the sentence that says so, or None
        spells   the kinds of spell that sentence is certain to let the mana cast (`restricted_to`)
        damage   damage the permanent deals to its controller as the ability resolves (a Talisman, a pain land)
        riders   what else the ability does as it resolves, in the card's words ("You gain 2 life.")
        later    what it says of the mana once it is spent, in the card's words ("When that mana is spent to cast a creature
                 spell that shares a creature type with your commander, scry 1."): nothing to do as the mana is made

    Only "cost: effect" is read. A triggered "add" is no ability to activate, an ability the card grants in
    quotes belongs to something else, and reminder text is skipped, except where it is the whole of a line:
    that is how a land with a basic type states its mana ability. A land's basic types give theirs whether
    stated or not. Colors the text only describes ("any color", "the chosen color") are taken from
    `produced_mana`, Scryfall's answer for the card; text with no such answer (a token's) is taken at its word, and
    "any color" is all five. `name` is the face's own, which older text uses for "this permanent"."""
    found, stated = [], set()
    itself = _itself(name, it=True)
    for line in oracle_text.splitlines():
        line = line.strip()
        line = line[1:-1] if line.startswith("(") and line.endswith(")") and line.count("(") == 1 else re.sub(r"\([^)]*\)", "", line)
        match = _ACTIVATED.match(re.sub(r'"[^"]*"', "", line).strip())
        adds = _ADDS.search(match["effect"]) if match else None
        if not adds:
            continue
        parts = _cost_parts(match["cost"], name)

        def in_mana(part: str) -> bool:
            """A part of the cost that mana and the tap pay: symbols alone, each {T} or mana. {E} is energy and {Q} an untap, which they do not."""
            return bool(_MANA_PAID.fullmatch(part)) and all(symbol.upper() == "T" or _is_mana(symbol) for symbol in _SYMBOL.findall(part))
        mana_in = sum(int(s) if s.isdigit() else 0 if s.upper() == "X" else 1 for part in parts if in_mana(part) for s in _SYMBOL.findall(part) if s.upper() != "T")
        life = sum(int(paid[1]) for part in parts if (paid := _LIFE_PAID.fullmatch(part)))
        sacrificed = [part for part in parts if re.fullmatch("Sacrifice " + itself, part, re.IGNORECASE)]
        # What a payment that taps this permanent for its mana cannot pay with it, which is more than an activation of the ability
        # by itself leaves owed (`price`): counters taken off it, something else given up.
        owed = [part for part in parts if part not in sacrificed and not _LIFE_PAID.fullmatch(part) and not in_mana(part)]
        clause = match["effect"][adds.start():].split(". ")[0]
        varies = bool(_VARIES.search(clause)) or (adds["count"] or "one").lower() not in _NUMBER_WORDS
        amount = 1 if varies else len(_SYMBOL.findall(adds["symbols"])) if adds["symbols"] else _NUMBER_WORDS[adds["count"].lower()]
        colors = {s for s in _SYMBOL.findall(clause) if s in COLORS + "C"}
        if re.search(r"\b(?:color|type)", clause):
            colors |= set(produced_mana) or (set(COLORS) if re.search(r"\bany (?:one )?color|\bcombination of colors", clause) else set())
        stated |= colors
        # "{W}{U}" is one of each; "{B}{B}, {B}{R}, or {R}{R}" and "one mana of any color" are that many, each of any color named.
        written = [s for s in _SYMBOL.findall(adds["symbols"] or "") if s in COLORS + "C"]
        makes = [[s] for s in written] if len(written) == amount and set(written) == colors else [sorted(colors, key=(COLORS + "C").index)] * amount
        each = _FOR_EACH.search(clause) if varies else None
        limits = _RESTRICTS.search(match["effect"])
        # What follows the sentence that adds the mana: damage from the permanent itself is a number; a condition on activating
        # and a limit on spending are said elsewhere; the rest is the card's own words for its player to carry out.
        after = [sentence.strip() for sentence in re.split(r"(?<=\.) ", match["effect"][adds.end():].partition(". ")[2]) if sentence.strip()]
        hurts = [int(dealt[1]) for sentence in after if (dealt := re.fullmatch(rf"{itself} deals (\d+) damage to you\.", sentence, re.IGNORECASE))]
        rest = [sentence for sentence in after if not re.match(rf"Activate\b|Spend this mana only\b|This mana can't be spent\b|{itself} deals \d+ damage to you\.$"
                                                               r"|If\b[^.]*\badd\b", sentence, re.IGNORECASE)]
        later = [sentence for sentence in rest if _OF_THE_MANA.search(sentence)]
        found.append({"text": match[0], "cost": match["cost"], "price": cost_facts(match["cost"], name),
                      "taps": "{T}" in parts, "mana_in": mana_in, "life": life, "sacrifice": bool(sacrificed), "owed": owed,
                      "steady": "{T}" in parts and all(in_mana(part) or _LIFE_PAID.fullmatch(part) for part in parts),
                      "conditional": "Activate only if" in match["effect"], "restricted": limits is not None, "restriction": limits[0] if limits else None,
                      "spells": restricted_to(limits[0]) if limits else [], "makes": makes, "adds": amount, "net": amount - mana_in, "varies": varies,
                      "per": _kinds(each["what"], False) if each and not each["narrowed"].strip() else None,
                      "colors": sorted(colors), "damage": sum(hurts), "riders": [sentence for sentence in rest if sentence not in later], "later": later})
    for word in type_line.split("—")[-1].split() if "Land" in type_line.split("—")[0] else ():
        color = _BASIC_LAND_TYPES.get(word)
        if color and color not in stated:
            found.append(tapped_for([color]))
    return found


def color_pips(mana_cost: str) -> dict[str, float]:
    """Colored requirements of a cost. A hybrid symbol is split between its colors."""
    pips = dict.fromkeys(COLORS, 0.0)
    for symbol in symbols(mana_cost):
        colors = [part for part in symbol.split("/") if part in COLORS]
        for color in colors:
            pips[color] += 1 / len(colors)
    return pips
