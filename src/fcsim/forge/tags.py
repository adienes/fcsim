"""Multi-label archetype tags for Commander decks: taxonomy, deck.toml I/O, heuristic inference, and registry lookup."""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

CANONICAL_TAGS: tuple[str, ...] = (
    "aggro",
    "aristocrats",
    "artifacts",
    "battlecruiser",
    "big-mana",
    "blink",
    "burn",
    "combo",
    "control",
    "counters",
    "enchantress",
    "extra-turns",
    "go-wide",
    "graveyard",
    "group-hug",
    "lands",
    "lifegain",
    "midrange",
    "mill",
    "poison",
    "reanimator",
    "spellslinger",
    "stax",
    "superfriends",
    "theft",
    "tokens",
    "tribal",
    "voltron",
)

_CANONICAL_SET: frozenset[str] = frozenset(CANONICAL_TAGS)

_TAGS_ASSIGN_RE = re.compile(r"(?m)^tags\s*=\s*\[[^\]]*\][ \t]*(?:\r?\n)?")


def normalize_tags(tags: Iterable[str]) -> list[str]:
    """Normalize tags to sorted, deduplicated lowercase kebab-case strings."""
    cleaned: set[str] = set()
    for raw in tags:
        if not isinstance(raw, str):
            raw = str(raw)
        tag = re.sub(r"[\s_]+", "-", raw.strip().lower())
        tag = re.sub(r"-{2,}", "-", tag).strip("-")
        if tag:
            cleaned.add(tag)
    return sorted(cleaned)


def _resolve_toml_path(deck_path: str | Path) -> Path:
    p = Path(deck_path)
    if p.name == "deck.toml":
        return p
    if p.is_dir():
        return p / "deck.toml"
    # e.g. decks/gandalf/current.txt -> decks/gandalf/deck.toml
    return p.parent / "deck.toml"


def read_deck_tags(deck_path: str | Path) -> list[str]:
    """Read and normalize `tags = [...]` from the deck's `deck.toml`. Returns `[]` if missing."""
    toml_path = _resolve_toml_path(deck_path)
    if not toml_path.is_file():
        return []
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    raw = data.get("tags")
    if isinstance(raw, list):
        return normalize_tags(str(item) for item in raw)
    return []


def read_deck_combos(deck_path: str | Path) -> list[list[str]] | None:
    """The deck's declared combos, `combos = [["Card A", "Card B"], ...]` in its `deck.toml`; None when it declares none.

    Combos are the owner's to name: nothing here finds them from card text, so an undeclared deck stays unchecked."""
    toml_path = _resolve_toml_path(deck_path)
    try:
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    raw = data.get("combos")
    if not isinstance(raw, list):
        return None
    return [[str(card) for card in combo] for combo in raw if isinstance(combo, list)]


def write_deck_tags(project_dir: str | Path, tags: Iterable[str]) -> list[str]:
    """Add or update `tags = [...]` in `deck.toml` while preserving all other fields.

    Returns the normalized tag list written.
    """
    p = Path(project_dir)
    toml_path = p if p.name == "deck.toml" else p / "deck.toml"
    normalized = normalize_tags(tags)
    tag_line = f"tags = {json.dumps(normalized)}\n"

    if toml_path.is_file():
        original = toml_path.read_text(encoding="utf-8")
        if _TAGS_ASSIGN_RE.search(original):
            updated = _TAGS_ASSIGN_RE.sub(tag_line, original, count=1)
        else:
            sep = "" if (not original or original.endswith("\n")) else "\n"
            updated = original + sep + tag_line
    else:
        toml_path.parent.mkdir(parents=True, exist_ok=True)
        updated = tag_line

    # Validate TOML before committing to disk
    tomllib.loads(updated)
    toml_path.write_text(updated, encoding="utf-8")
    return normalized


# ---------------------------------------------------------------------------
# Heuristic commander + card-signature + primer multi-label tagger
# ---------------------------------------------------------------------------

# Commander-specific archetype profiles (lowercase front-face or full name -> baseline weights)
_COMMANDER_PROFILES: dict[str, dict[str, float]] = {
    "alela, cunning conqueror": {"control": 3.5, "spellslinger": 3.0, "tokens": 2.5, "tribal": 3.5},
    "anhelo, the painter": {"spellslinger": 4.0, "aristocrats": 2.5, "control": 2.0, "combo": 2.0},
    "animar, soul of elements": {"battlecruiser": 3.5, "counters": 3.0, "combo": 2.5, "big-mana": 2.0},
    "arabella, abandoned doll": {"aggro": 4.0, "go-wide": 3.5, "burn": 3.5, "tokens": 3.0},
    "aragorn, the uniter": {"midrange": 3.5, "spellslinger": 2.5, "go-wide": 2.5, "tribal": 2.0},
    "arcades, the strategist": {"aggro": 3.0, "go-wide": 3.0, "tribal": 3.5, "midrange": 2.5},
    "ashling, the limitless": {"tribal": 4.0, "battlecruiser": 3.5, "big-mana": 2.5},
    "atla palani, nest tender": {"battlecruiser": 4.0, "tribal": 3.0, "big-mana": 2.5},
    "atraxa, praetors' voice": {"counters": 4.0, "poison": 3.5, "superfriends": 3.5, "midrange": 3.0},
    "auntie ool, cursewretch": {"counters": 4.0, "control": 2.5, "midrange": 3.0},
    "avatar aang": {"tribal": 3.5, "midrange": 3.5, "spellslinger": 2.5},
    "baylen, the haymaker": {"tokens": 4.0, "go-wide": 3.5, "combo": 2.5, "big-mana": 2.0},
    "bello, bard of the brambles": {"aggro": 3.5, "artifacts": 3.0, "enchantress": 3.5, "battlecruiser": 2.5},
    "betor, ancestor's voice": {"lifegain": 4.0, "counters": 3.5, "reanimator": 3.0, "midrange": 2.5},
    "breya, etherium shaper": {"artifacts": 4.5, "combo": 4.0, "aristocrats": 3.5},
    "caesar, legion's emperor": {"tokens": 4.0, "aristocrats": 3.5, "go-wide": 3.5, "aggro": 2.5},
    "chatterfang, squirrel general": {"tokens": 4.5, "aristocrats": 3.5, "go-wide": 3.0, "combo": 2.5},
    "choco, seeker of paradise": {"tribal": 4.0, "aggro": 3.5, "lands": 3.0, "go-wide": 2.5},
    "cloud, ex-soldier": {"voltron": 4.5, "artifacts": 3.5, "aggro": 3.5},
    "edgar markov": {"tribal": 4.5, "aggro": 4.0, "go-wide": 4.0},
    "eriette of the charmed apple": {"enchantress": 4.5, "lifegain": 3.0, "control": 3.0, "stax": 2.5},
    "esika, god of the tree": {"battlecruiser": 3.5, "superfriends": 3.5, "big-mana": 3.0, "midrange": 2.5},
    "ezio auditore da firenze": {"tribal": 4.5, "aggro": 3.5, "midrange": 2.5},
    "felothar the steadfast": {"midrange": 3.5, "go-wide": 3.0, "aggro": 3.0},
    "fire lord azula": {"spellslinger": 4.5, "aggro": 3.5, "burn": 3.0, "combo": 2.0},
    "fire lord zuko": {"aggro": 3.5, "counters": 3.5, "spellslinger": 2.5, "midrange": 2.5},
    "flubs, the fool": {"lands": 4.0, "combo": 3.5, "spellslinger": 2.5},
    "frodo, adventurous hobbit": {"lifegain": 3.5, "tokens": 3.5, "tribal": 3.0, "midrange": 3.0},
    "gandalf, party guest": {"spellslinger": 4.5, "extra-turns": 4.5, "combo": 4.0},
    "ghyrson starn, kelermorph": {"spellslinger": 4.0, "burn": 4.5, "aggro": 4.0},
    "giada, font of hope": {"tribal": 4.5, "lifegain": 3.0, "battlecruiser": 3.5, "aggro": 2.5},
    "gishath, sun's avatar": {"battlecruiser": 4.5, "tribal": 4.5, "big-mana": 3.0},
    "grand arbiter augustin iv": {"stax": 4.5, "control": 4.5},
    "hashaton, scarab's fist": {"reanimator": 4.5, "graveyard": 4.0, "control": 2.5, "tokens": 2.5},
    "hearthhull, the worldseed": {"lands": 4.5, "graveyard": 4.0, "burn": 2.5, "midrange": 2.5},
    "helga, skittish seer": {"battlecruiser": 4.0, "big-mana": 3.5, "counters": 3.0, "midrange": 2.5},
    "henzie \"toolbox\" torre": {"battlecruiser": 4.0, "graveyard": 3.5, "aristocrats": 2.5, "midrange": 3.0},
    "hope estheim": {"lifegain": 4.5, "mill": 4.5, "control": 3.0},
    "isshin, two heavens as one": {"aggro": 4.5, "go-wide": 4.0, "midrange": 3.5},
    "kaalia of the vast": {"battlecruiser": 4.5, "aggro": 4.0, "tribal": 3.0},
    "kefka, court mage": {"control": 4.0, "combo": 3.5, "spellslinger": 3.0},
    "kilo, apogee mind": {"artifacts": 4.5, "counters": 4.0, "combo": 3.0},
    "korvold, fae-cursed king": {"aristocrats": 4.5, "combo": 3.5, "midrange": 3.0, "tokens": 2.5},
    "kotis, the fangkeeper": {"theft": 4.5, "voltron": 4.0, "control": 2.5},
    "krenko, mob boss": {"tribal": 4.5, "go-wide": 4.5, "tokens": 4.0, "aggro": 3.5},
    "kuja, genome sorcerer": {"spellslinger": 4.5, "burn": 4.5, "tokens": 3.0},
    "lathril, blade of the elves": {"tribal": 4.5, "go-wide": 4.0, "tokens": 4.0, "aggro": 3.5},
    "magda, brazen outlaw": {"artifacts": 4.0, "combo": 4.0, "tribal": 3.5, "big-mana": 2.5},
    "maralen, fae ascendant": {"tribal": 4.0, "theft": 4.0, "midrange": 3.0},
    "meren of clan nel toth": {"reanimator": 4.5, "graveyard": 4.5, "aristocrats": 3.5, "midrange": 3.0},
    "miirym, sentinel wyrm": {"battlecruiser": 4.5, "tribal": 4.5, "big-mana": 3.5, "tokens": 2.5},
    "mr. foxglove": {"battlecruiser": 4.0, "big-mana": 3.0, "midrange": 3.0},
    "mr. house, president and ceo": {"tokens": 4.0, "artifacts": 3.5, "go-wide": 3.0, "midrange": 2.5},
    "ms. bumbleflower": {"group-hug": 4.5, "counters": 3.5, "control": 3.0, "midrange": 2.5},
    "muldrotha, the gravetide": {"graveyard": 4.5, "reanimator": 3.5, "midrange": 3.5, "control": 2.5},
    "nekusar, the mindrazer": {"burn": 4.5, "group-hug": 3.5, "control": 3.0, "spellslinger": 2.5},
    "norman osborn": {"graveyard": 3.5, "spellslinger": 3.0, "control": 3.0, "midrange": 2.5},
    "obeka, splitter of seconds": {"voltron": 3.5, "midrange": 3.5, "burn": 2.5, "control": 2.5},
    "oloro, ageless ascetic": {"lifegain": 4.5, "control": 4.0, "stax": 3.5, "combo": 3.0},
    "omnath, locus of creation": {"lands": 4.5, "midrange": 3.5, "big-mana": 3.0, "blink": 2.5},
    "pantlaza, sun-favored": {"battlecruiser": 4.5, "tribal": 4.5, "blink": 2.5, "big-mana": 2.5},
    "queen marchesa": {"control": 3.5, "stax": 3.0, "midrange": 3.5, "burn": 2.5},
    "rin and seri, inseparable": {"tribal": 4.5, "tokens": 4.0, "go-wide": 3.5, "aggro": 3.0},
    "sam, loyal attendant": {"lifegain": 3.5, "tokens": 3.5, "midrange": 3.0},
    "sauron, the dark lord": {"graveyard": 3.5, "reanimator": 3.5, "control": 3.0, "midrange": 3.0},
    "sephiroth, fabled soldier": {"aristocrats": 4.5, "graveyard": 3.0, "midrange": 3.0, "tokens": 2.5},
    "shorikai, genesis engine": {"artifacts": 4.5, "control": 4.5, "combo": 4.0},
    "sisay, weatherlight captain": {"combo": 4.0, "midrange": 3.5, "superfriends": 3.0, "control": 2.5},
    "terra, herald of hope": {"reanimator": 4.5, "graveyard": 4.0, "aggro": 3.0, "midrange": 2.5},
    "terra, magical adept": {"enchantress": 4.5, "graveyard": 3.5, "midrange": 3.0},
    "teval, the balanced scale": {"graveyard": 4.5, "lands": 4.0, "tokens": 3.5, "midrange": 3.0},
    "teysa karlov": {"aristocrats": 4.5, "tokens": 4.0, "midrange": 3.5},
    "the first sliver": {"tribal": 4.5, "aggro": 4.0, "go-wide": 3.5},
    "the necrobloom": {"lands": 4.5, "graveyard": 4.0, "tokens": 4.0, "midrange": 3.5},
    "the ur-dragon": {"battlecruiser": 4.5, "tribal": 4.5, "big-mana": 3.5},
    "the wandering minstrel": {"lands": 4.5, "big-mana": 3.5, "combo": 3.0, "midrange": 2.5},
    "the wise mothman": {"mill": 4.5, "counters": 4.0, "graveyard": 3.5, "midrange": 2.5},
    "tidus, yuna's guardian": {"counters": 4.5, "aggro": 3.5, "midrange": 3.5},
    "tom bombadil": {"enchantress": 4.5, "midrange": 3.5, "control": 2.5},
    "toph, the first metalbender": {"artifacts": 4.0, "lands": 4.0, "midrange": 3.0},
    "ureni of the unwritten": {"battlecruiser": 4.5, "tribal": 4.5, "big-mana": 4.0},
    "urtet, remnant of memnarch": {"artifacts": 4.5, "tribal": 4.5, "go-wide": 3.5, "counters": 2.5},
    "urza, lord high artificer": {"artifacts": 4.5, "combo": 4.5, "control": 4.0, "stax": 4.0},
    "valgavoth, harrower of souls": {"burn": 4.5, "stax": 3.0, "control": 3.0, "midrange": 2.5},
    "vivi ornitier": {"spellslinger": 4.5, "burn": 4.0, "combo": 3.5, "big-mana": 2.5},
    "voja, jaws of the conclave": {"tribal": 4.5, "go-wide": 4.0, "counters": 4.0, "aggro": 3.5},
    "wilhelt, the rotcleaver": {"tribal": 4.5, "aristocrats": 4.0, "tokens": 3.5, "graveyard": 3.0},
    "ygra, eater of all": {"aristocrats": 4.0, "tokens": 3.5, "counters": 3.5, "midrange": 3.0},
    "y'shtola, night's blessed": {"control": 4.0, "burn": 3.5, "lifegain": 3.5, "stax": 3.5},
    "yuriko, the tiger's shadow": {"aggro": 4.0, "tribal": 4.0, "burn": 3.5, "control": 3.0},
    "zaxara, the exemplary": {"big-mana": 4.5, "combo": 4.0, "counters": 3.5, "tribal": 3.0},
    "zhulodok, void gorger": {"battlecruiser": 4.5, "big-mana": 4.5, "tribal": 4.0, "artifacts": 3.0},
}

# Signature card sets (all lowercase) for decklist-driven inference. A card belongs to a set when its own text does that
# archetype's work, not when the archetype's decks happen to run it: Rhystic Study and Esper Sentinel draw cards rather
# than restrict anyone (not stax), Teferi's Protection and Heroic Intervention protect (not go-wide), and a tutor finds a
# combo without being one.
_SIGNATURE_CARDS: dict[str, frozenset[str]] = {
    "combo": frozenset({
        "thassa's oracle", "demonic consultation", "tainted pact", "isochron scepter",
        "dramatic reversal", "underworld breach", "hullbreaker horror", "time sieve",
        "nim deathmantle", "clock of omens", "freed from the real", "pemmin's aura",
        "food chain", "displacer kitten", "deadeye navigator", "intruder alarm",
        "kiki-jiki, mirror breaker", "splinter twin", "dualcaster mage", "twinflame",
        "heliod, sun-crowned", "walking ballista", "basalt monolith", "rings of brighthearth",
        "exquisite blood", "sanguine bond", "aetherflux reservoir", "bolas's citadel",
        "sensei's divining top", "karmic guide", "reveilark", "reveillark", "protean hulk",
        "worldgorger dragon", "narset's reversal", "dockside extortionist",
        "mindcrank", "bloodchief ascension",
    }),
    "extra-turns": frozenset({
        "time warp", "temporal manipulation", "capture of jingzhou", "nexus of fate",
        "expropriate", "time stretch", "alrund's epiphany", "karn's temporal sundering",
        "part the waterveil", "temporal mastery", "temporal trespass", "walk the aeons",
        "beacon of tomorrows", "ichormoon gauntlet", "time sieve", "savor the moment",
    }),
    "stax": frozenset({
        "winter orb", "static orb", "stasis", "drannith magistrate", "rule of law",
        "grand arbiter augustin iv", "back to basics", "trinisphere", "collector ouphe",
        "ghostly prison", "propaganda", "sphere of safety", "blind obedience",
        "authority of the consuls", "rest in peace", "torpor orb", "cursed totem",
        "narset, parter of veils", "notion thief",
        "deafening silence", "archon of emeria", "aven mindcensor", "thalia, guardian of thraben",
        "grafdigger's cage", "blood moon", "magus of the moon",
        "humility", "tangle wire", "smokestack", "norn's annex", "windborn muse", "strict proctor",
    }),
    "hard-stax": frozenset({
        "winter orb", "static orb", "stasis", "drannith magistrate", "rule of law",
        "grand arbiter augustin iv", "back to basics", "trinisphere", "collector ouphe",
        "deafening silence", "archon of emeria", "blood moon", "humility", "tangle wire",
        "smokestack", "torpor orb", "cursed totem",
    }),
    "spellslinger": frozenset({
        "ponder", "preordain", "brainstorm", "opt", "consider", "frantic search",
        "expressive iteration", "jeska's will", "mana geyser", "gitaxian probe",
        "archmage emeritus", "storm-kiln artist", "young pyromancer", "talrand, sky summoner",
        "third path iconoclast", "guttersnipe", "electrostatic field", "fiery inscription",
        "thousand-year storm", "swarm intelligence", "arcane bombardment", "veyran, voice of duality",
        "goblin electromancer", "baral, chief of compliance", "birgi, god of storytelling",
        "urabrask", "past in flames", "mizzix's mastery", "underworld breach",
        "twincast", "reverberate", "fork", "increasing vengeance", "narset's reversal",
        "whirlwind of thought", "shark typhoon", "metallurgic summonings", "gale, waterdeep prodigy",
        "alania, divergent storm", "kess, dissident mage", "niv-mizzet, parun",
    }),
    "tokens": frozenset({
        "anointed procession", "doubling season", "parallel lives", "mondrak, glory dominus",
        "ojer taq, deepest foundation", "chatterfang, squirrel general", "adeline, resplendent cathar",
        "avenger of zendikar", "scute swarm", "field of the dead", "bitterblossom",
        "dreadhorde invasion", "skrelv's hive", "smothering tithe", "academy manufactor",
        "tireless provisioner", "krenko, mob boss", "lathril, blade of the elves",
        "elspeth, sun's champion", "secure the wastes", "grand crescendo", "call the coppercoats",
        "white sun's twilight", "horn of gondor", "rabble rousing", "intangible virtue",
        "divine visitation", "caretaker's talent", "kambal, profiteering mayor",
        "mirkwood bats", "nadier's nightblade", "warleader's call", "impact tremors",
    }),
    "go-wide": frozenset({
        "craterhoof behemoth", "overwhelming stampede", "triumph of the hordes",
        "beastmaster ascension", "coat of arms", "shared animosity",
        "moonshaker cavalry", "cathars' crusade", "impact tremors", "purphoros, god of the forge",
        "warleader's call", "jetmir, nexus of revels", "return of the wildspeaker",
        "eldrazi monument", "banner of kinship", "elvish archdruid", "ezuri, renegade leader",
        "goblin chieftain", "goblin king", "goblin trashmaster", "captivating vampire",
    }),
    "aristocrats": frozenset({
        "blood artist", "zulaport cutthroat", "cruel celebrant", "bastion of remembrance",
        "the meathook massacre", "mirkwood bats", "marionette apprentice", "mayhem devil",
        "pitiless plunderer", "grave pact", "dictate of erebos", "butcher of malakir",
        "ashnod's altar", "phyrexian altar", "viscera seer", "carrion feeder",
        "woe strider", "yawgmoth, thran physician", "warren soultrader", "goblin bombardment",
        "altar of dementia", "teysa karlov", "black market", "elenda, the dusk rose",
        "grim haruspex", "midnight reaper", "morbid opportunist", "plumb the forbidden",
        "deadly dispute", "village rites", "corrupted conviction", "braids, arisen nightmare",
        "syr konrad, the grim", "falkenrath noble", "corpse knight", "elias il-kor, sadistic pilgrim",
        "elas il-kor, sadistic pilgrim", "vengeful bloodwitch", "sepulchral primordial",
    }),
    "reanimator": frozenset({
        "reanimate", "animate dead", "necromancy", "dance of the dead", "entomb",
        "buried alive", "victimize", "dread return", "living death", "exhume",
        "persist", "unburial rites", "karmic guide", "sun titan", "breach the multiverse",
        "rise of the dark realms", "patriarch's bidding", "agadeem's awakening",
        "incarnation technique", "zombify", "stitch together", "archon of cruelty",
        "sheoldred, whispering one", "chainer, nightmare adept", "feldon of the third path",
    }),
    "graveyard": frozenset({
        "life from the loam", "crucible of worlds", "ramunap excavator", "conduit of worlds",
        "eternal witness", "timeless witness", "stitcher's supplier", "satyr wayfinder",
        "hermit druid", "mesmeric orb", "ripples of undeath", "hedge shredder",
        "aftermath analyst", "splendid reclamation", "world shaper", "underworld breach",
        "yawgmoth's will", "syr konrad, the grim", "living death", "buried alive", "entomb",
        "golgari grave-troll", "stinkweed imp", "dakmor salvage", "six", "muldrotha, the gravetide",
        "meren of clan nel toth", "tortured existence", "phyrexian reclamation",
    }),
    "artifacts": frozenset({
        "unwinding clock", "mystic forge", "foundry inspector", "etherium sculptor",
        "jhoira's familiar", "sai, master thopterist", "emry, lurker of the loch",
        "goblin engineer", "goblin welder", "krark-clan ironworks", "sculpting steel",
        "darksteel forge", "mycosynth lattice", "academy manufactor", "thoughtcast",
        "thought monitor", "fabricate", "whir of invention", "tezzeret, master of the bridge",
        "mox opal", "cranial plating", "nettlecyst", "simulacrum synthesizer",
        "urza, lord high artificer", "shimmer myr", "liberator, urza's battlethopter",
        "cyberdrive awakener", "kappa cannoneer", "steel overseer", "master of etherium",
        "efficient construction", "research thief", "the reality chip", "manifold key",
        "voltaic key", "forsaken monument", "urza's saga", "seat of the synod",
        "vault of whispers", "great furnace", "ancient den", "darksteel citadel",
    }),
    "enchantress": frozenset({
        "sythis, harvest's hand", "enchantress's presence", "eidolon of blossoms",
        "setessan champion", "mesa enchantress", "argothian enchantress", "verduran enchantress",
        "satyr enchanter", "sanctum weaver", "destiny spinner", "sterling grove",
        "sphere of safety", "hall of heliod's generosity", "calix, guided by fate",
        "sigil of the empty throne", "all that glitters", "ethereal armor",
        "jukai naturalist", "herald of the pantheon", "weaver of harmony",
        "resurgent belief", "replenish", "open the vaults", "brilliant restoration",
        "starfield of nyx", "zur, eternal schemer", "femeref enchantress", "tuvasa the sunlit",
        "calix, destiny's hand", "barbara wright", "goldberry, river-daughter",
    }),
    "voltron": frozenset({
        "hammer of nazahn", "sigarda's aid", "puresteel paladin", "sram, senior edificer",
        "stoneforge mystic", "open the armory", "steelshaper's gift", "colossus hammer",
        "blackblade reforged", "shadowspear", "commander's plate", "mithril coat",
        "whispersilk cloak", "rogue's passage", "rancor", "ethereal armor",
        "all that glitters", "mantle of the ancients", "sunforger", "kaldra compleat",
        "embercleave", "sword of feast and famine", "sword of fire and ice",
        "sword of hearth and home", "sword of the animist", "fighter class",
        "forge anew", "inventory management", "ardenn, intrepid archaeologist",
        "helm of the host", "trailblazer's boots", "buster sword",
    }),
    "lands": frozenset({
        "field of the dead", "scute swarm", "avenger of zendikar", "tireless provisioner",
        "lotus cobra", "azusa, lost but seeking", "exploration", "dryad of the ilysian grove",
        "oracle of mul daya", "crucible of worlds", "ramunap excavator", "conduit of worlds",
        "life from the loam", "crop rotation", "scapeshift", "splendid reclamation",
        "the gitrog monster", "titania, protector of argoth", "ancient greenwarden",
        "tatyova, benthic druid", "aesi, tyrant of gyre strait", "moraug, fury of akoum",
        "felidar retreat", "valakut, the molten pinnacle", "strip mine", "zuran orb",
        "squandered resources", "aftermath analyst", "icetill explorer", "lumra, bellow of the woods",
        "springheart nantuko", "spitfire lagac", "retreat to hagra", "ob nixilis, the fallen",
        "rampaging baloths", "zendikar's roil", "tireless tracker", "burgeoning",
        "wayward swordtooth", "case of the locked hothouse", "spelunking", "amulet of vigor",
    }),
    "counters": frozenset({
        "hardened scales", "branching evolution", "doubling season", "the ozolith",
        "ozolith, the shattered spire", "innkeeper's talent", "kami of whispered hopes",
        "vorinclex, monstrous raider", "evolution sage", "flux channeler", "thrummingbird",
        "inexorable tide", "tekkuthal, inquiry dominus", "deepglow skate", "cathars' crusade",
        "kalonian hydra", "forgotten ancient", "managorger hydra", "walking ballista",
        "simic ascendancy", "all will be one", "lae'zel, vlaakith's champion",
        "conclave mentor", "winding constrictor", "corpsejack menace", "hapatra, vizier of poisons",
        "nest of scarabs", "blowfly infestation", "black sun's zenith", "karn's bastion",
        "contentious plan", "experimental augury", "ripples of potential", "mutational advantage",
        "inspiring call", "damning verdict", "herald of secret streams",
    }),
    "poison": frozenset({
        "blighted agent", "glistener elf", "ichor rats", "skithiryx, the blight dragon",
        "triumph of the hordes", "tainted strike", "glistening oil", "grafted exoskeleton",
        "phyresis", "venerated rotpriest", "bloated contaminator", "skrelv, defector mite",
        "skrelv's hive", "prologue to phyresis", "infectious inquiry", "vraska's fall",
        "ixhel, scion of atraxa", "vishgraz, the doomhive", "phyrexian swarmlord",
        "vraska, betrayal's sting", "white sun's twilight", "infectious bite",
        "plague stinger", "plague myr", "blightsteel colossus", "phyrexian crusader",
        "tainted observer", "voidwing hybrid", "bilious skulldweller",
    }),
    "lifegain": frozenset({
        "aetherflux reservoir", "sanguine bond", "exquisite blood", "vito, thorn of the dusk rose",
        "soul warden", "soul's attendant", "guide of souls", "ajani's pridemate",
        "heliod, sun-crowned", "bolas's citadel", "karlov of the ghost council",
        "well of lost dreams", "alhammarret's archive", "rhox faithmender", "cleric class",
        "felidar sovereign", "test of endurance", "serra ascendant", "voice of the blessed",
        "celestine, the living saint", "the gaffer", "gwaihir, greatest of the eagles",
        "treebeard, gracious host", "drogskol reaver", "dina, soul steeper",
        "marauding blight-priest", "enduring tenacity", "bloodthirsty conqueror",
        "boon reflection", "beacon of immortality", "speaker of the heavens",
    }),
    "burn": frozenset({
        "impact tremors", "purphoros, god of the forge", "guttersnipe", "electrostatic field",
        "firebrand archer", "kessig flamebreather", "fiery emancipation", "city on fire",
        "ojer axonil, deepest might", "solphim, mayhem dominus", "torbran, thane of red fell",
        "underworld dreams", "spiteful visions", "fate unraveler", "kederekt parasite",
        "razorkin needlehead", "scrawling crawler", "roiling vortex", "sulfuric vortex",
        "mogis, god of slaughter", "manabarbs", "zo-zu the punisher", "goblin sharpshooter",
        "fiery inscription", "black mage's rod", "chandra's incinerator", "thermo-alchemist",
        "erebor flamesmith", "coruscation mage", "end the festivities", "tectonic hazard",
        "blazing volley", "electrickery", "grapeshot", "wheel of fortune", "windfall",
        "whispering madness", "dark deal", "kambal, consul of allocation", "polluted bonds",
        "painful quandary", "descent into avernus", "harsh mentor", "rug of smothering",
    }),
    "blink": frozenset({
        "ephemerate", "cloudshift", "ghostly flicker", "teleportation circle",
        "conjurer's closet", "thassa, deep-dwelling", "soulherder", "brago, king eternal",
        "yorion, sky nomad", "panharmonicon", "elesh norn, mother of machines",
        "displacer kitten", "deadeye navigator", "eerie interlude", "lae'zel's acrobatics",
        "flickerwisp", "restoration angel", "abdel adrian, gorion's ward",
        "preston, the vanisher", "virtue of knowledge", "emiel the blessed",
        "essence flux", "siren's ruse", "splash portal", "touch the spirit realm",
    }),
    "big-mana": frozenset({
        "nyxbloom ancient", "zendikar resurgent", "mana reflection", "caged sun",
        "extraplanar lens", "cabal coffers", "urborg, tomb of yawgmoth", "nykthos, shrine to nyx",
        "gaea's cradle", "forsaken monument", "thran dynamo", "gilded lotus",
        "selvala, heart of the wilds", "mirari's wake", "vorinclex, voice of hunger",
        "unbound flourishing", "torment of hailfire", "exsanguinate", "finale of devastation",
        "villainous wealth", "genesis wave", "tooth and nail", "omniscience",
        "last march of the ents", "eldrazi temple", "eye of ugin", "urza's incubator",
        "urza's tower", "urza's mine", "urza's power plant", "hedron archive",
        "dreamstone hedron", "basalt monolith", "mana geyser", "jeska's will",
        "old gnawbone", "klauth, unrivaled ancient", "ancient copper dragon",
        "the great henge", "smothering tithe", "chromatic orrery", "everflowing chalice",
        "astral cornucopia", "doubling cube", "elvish archdruid", "priest of titania",
        "circle of dreams druid", "marwyn, the nurturer",
    }),
    "battlecruiser": frozenset({
        "sneak attack", "monster manual", "elvish piper", "quicksilver amulet",
        "lurking predators", "majestic genesis", "selvala's stampede", "risen reef",
        "goreclaw, terror of qal sisma", "garruk's uprising", "the great henge",
        "temur ascendancy", "rhythm of the wild", "dragon tempest", "scourge of valkas",
        "terror of the peaks", "utvara hellkite", "ancient copper dragon", "old gnawbone",
        "balefire dragon", "miirym, sentinel wyrm", "ghalta, primal hunger", "ghalta, stampede tyrant",
        "etali, primal conqueror", "etali, primal storm", "zacama, primal calamity",
        "emrakul, the promised end", "ulamog, the ceaseless hunger", "kozilek, butcher of truth",
        "it that betrays", "void winnower", "blightsteel colossus", "avacyn, angel of hope",
        "gisela, blade of goldnight", "vilis, broker of blood", "razaketh, the foulblooded",
        "last march of the ents", "apex devastator", "maelstrom wanderer", "craterhoof behemoth",
        "koma, cosmos serpent", "jin-gitaxias, core augur", "portal to phyrexia",
    }),
    "tribal": frozenset({
        "kindred discovery", "kindred dominance", "herald's horn", "vanquisher's banner",
        "coat of arms", "door of destinies", "roaming throne", "cavern of souls",
        "secluded courtyard", "unclaimed territory", "path of ancestry", "three tree city",
        "arcane adaptation", "maskwood nexus", "patriarch's bidding", "banner of kinship",
        "urza's incubator", "patchwork banner", "reflections of littjara", "metallic mimic",
        "adaptive automaton", "taurean mauler", "realmwalker", "shared animosity",
        "haunting voyage", "crib swap", "distant melody", "icon of ancestry",
    }),
    "control": frozenset({
        "counterspell", "swan song", "fierce guardianship", "force of will", "force of negation",
        "mana drain", "arcane denial", "an offer you can't refuse", "negate", "dovin's veto",
        "cyclonic rift", "farewell", "toxic deluge", "wrath of god", "supreme verdict",
        "damn", "blasphemous act", "austere command", "swords to plowshares", "path to exile",
        "pongify", "rapid hybridization", "anguished unmaking", "generous gift", "beast within",
        "vanquish the horde", "deadly rollick", "teferi's protection", "propaganda",
        "ghostly prison", "mana leak", "flusterstorm",
        "mental misstep", "pact of negation", "dispel", "spell pierce", "force of vigor",
        "assassin's trophy", "abrupt decay", "void rend", "despark", "chaos warp",
        "aetherize", "evacuation", "damnation", "merciless eviction", "sunfall",
    }),
    "superfriends": frozenset({
        "the chain veil", "ichormoon gauntlet", "oath of teferi", "oath of nissa",
        "oath of ajani", "carth the lion", "deepglow skate", "flux channeler",
        "teferi, temporal archmage", "teferi, hero of dominaria", "teferi, time raveler",
        "teferi, master of time", "narset, parter of veils", "tamiyo, field researcher",
        "vraska, betrayal's sting", "ugin, the spirit dragon", "nicol bolas, dragon-god",
        "elspeth, sun's champion", "liliana, dreadhorde general", "jace, the mind sculptor",
        "karn liberated", "oko, thief of crowns", "commodore guff", "spark double",
        "deification", "onakke oathkeeper", "arena rector", "call the gatewatch",
        "deploy the gatewatch", "primevals' glorious rebirth", "urza's ruinous blast",
    }),
    "theft": frozenset({
        "etali, primal storm", "etali, primal conqueror", "gonti, lord of luxury",
        "gonti, canny acquisitor", "opposition agent", "dauthi voidwalker",
        "tergrid, god of fright", "bribery", "expropriate", "blatant thievery",
        "thief of sanity", "xanathar, guild kingpin", "tasha, the witch queen",
        "ragavan, nimble pilferer", "laughing jasper flint", "rev, tithe extractor",
        "brainstealer dragon", "elder brain", "siphon insight", "cunning rhetoric",
        "mnemonic betrayal", "praetor's grasp", "villainous wealth", "hostage taker",
        "fallen shinobi", "nashi, moon sage's scion", "gix, yawgmoth praetor",
        "tasha's hideous laughter", "valki, god of lies", "treachery", "agent of treachery",
    }),
    "group-hug": frozenset({
        "howling mine", "font of mythos", "rites of flourishing", "heartbeat of spring",
        "dictate of kruphix", "kami of the crescent moon", "kwain, itinerant meddler",
        "gluntch, the bestower", "selvala, explorer returned", "minds aglow",
        "tempt with discovery", "collective voyage", "folio of fancies", "temple bell",
        "mikokoro, center of the sea", "geier reach sanitarium", "secret rendezvous",
        "loran of the third path", "master of ceremonies", "wedding ring", "flumph",
        "faerie mastermind", "otherworld atlas", "ghirapur orrery", "prosperity",
        "skyscribing", "vision skeins", "words of wisdom", "heliod, the radiant dawn",
        "tataru taru", "kynaios and tiro of meletis", "braids, conjurer adept",
    }),
    "mill": frozenset({
        "bruvac the grandiloquent", "maddening cacophony", "fractured sanity",
        "ruin crab", "hedron crab", "mesmeric orb", "altar of the brood", "mindcrank",
        "mind grind", "traumatize", "cut your losses", "psychic corrosion",
        "sphinx's tutelage", "terisian mindbreaker", "phenax, god of deception",
        "zelix, sanity flayer", "court of cunning", "memory erosion", "fleet swallower",
        "consuming aberration", "drown in the loch", "mind funeral", "glimpse the unthinkable",
        "tasha's hideous laughter", "archive trap", "keening stone", "fathom feeder",
        "the water crystal", "singularity rupture", "riverchurn monument",
    }),
    "aggro": frozenset({
        "aggravated assault", "relentless assault", "combat celebrant", "savage beating",
        "full throttle", "fervor", "rising of the day", "anger", "hammer of purphoros",
        "shared animosity", "goblin bushwhacker", "reckless bushwhacker", "winota, joiner of forces",
        "najeela, the blade-blossom", "adeline, resplendent cathar", "anim pakal, thousandth moon",
        "dolmen gate", "iroas, god of victory", "reconnaissance", "hellrider",
        "brutal hordechief", "commissar severina raine", "embercleave", "aurelia, the warleader",
        "karlach, fury of avernus", "professional face-breaker", "ragavan, nimble pilferer",
        "fervent champion", "gingerbrute", "ornithopter",
    }),
}

# Tribe name fragments in card names for offline tribal detection (without needing a CardDatabase)
_TRIBAL_WORD_RE: dict[str, re.Pattern[str]] = {
    "elf": re.compile(r"\b(elf|elves|elvish|llanowar|fyndhorn|marwyn|ezuri|lathril)\b"),
    "goblin": re.compile(r"\b(goblin|krenko|skirk|muxus|boggart|pashalik)\b"),
    "zombie": re.compile(r"\b(zombie|undead|diregraf|gravecrawler|ghoul|rotcleaver|wilhelt|necromancer|lich)\b"),
    "dragon": re.compile(r"\b(dragon|draconic|wyrm|hellkite|klauth|miirym|ureni|tiamat|nicol bolas|scourge of)\b"),
    "vampire": re.compile(r"\b(vampire|vampiric|markov|bloodline|falkenrath|stromkirk|olivia|sorin|drana)\b"),
    "sliver": re.compile(r"\bsliver\b"),
    "dinosaur": re.compile(r"\b(dinosaur|dino|raptor|rex|ghalta|etali|gishath|pantlaza|zacama|regisaur|ceratops|brontodon|stegodon|poly)\b"),
    "angel": re.compile(r"\b(angel|seraph|valkyrie|avacyn|giada|lyra|sephara|shalai|archangel)\b"),
    "faerie": re.compile(r"\b(faerie|fae|bitterblossom|oona|alela|maralen|tegwyll|talion|scryb)\b"),
    "ninja": re.compile(r"\b(ninja|shinobi|yuriko|satoru|kaito|mistblade|sakashima|ingenious infiltrator)\b"),
    "assassin": re.compile(r"\b(assassin|ezio|altair|basim|edward kenway|ramses|etrata)\b"),
    "myr": re.compile(r"\b(myr|urtet)\b"),
    "squirrel": re.compile(r"\b(squirrel|chatterfang|toski|acorn|hazel|camellia)\b"),
    "cat": re.compile(r"\b(cat|feline|leonin|qasali|kaheera|arahbo|rin and seri|sovereign okinec)\b"),
    "bird": re.compile(r"\b(bird|chocobo|aven|falcon|owl|hawk|kangee|choco|derevi)\b"),
    "elemental": re.compile(r"\b(elemental|ashling|omnath|risen reef|mulldrifter|animar|horde of notions)\b"),
    "eldrazi": re.compile(r"\b(eldrazi|ulamog|kozilek|emrakul|zhulodok|ulalek|it that|void winnower)\b"),
    "wizard": re.compile(r"\b(wizard|archmage|arcanis|azami|inalla|naru meha|harmonic prodigy)\b"),
    "wall": re.compile(r"\b(wall of|defender|arcades|axebane|overgrown battlement|high alert)\b"),
    "hydra": re.compile(r"\b(hydra|zaxara|gargos|kalonian|unbound flourishing)\b"),
    "dwarf": re.compile(r"\b(dwarf|dwarven|magda|depala|seven dwarves)\b"),
    "mutant": re.compile(r"\b(mutant|mothman|radstorm|mirelurk|deathclaw)\b"),
    "ally": re.compile(r"\b(ally|aang|katara|sokka|toph|zuko|iroh)\b"),
}

_PRIMER_KEYWORDS: dict[str, tuple[str, ...]] = {
    "combo": ("infinite", "combo", "win on the spot", "loop", "lock out"),
    "extra-turns": ("extra turn", "extra turns", "time warp", "chain turns"),
    "stax": ("stax", "pillowfort", "lock", "taxing", "rule of law", "winter orb"),
    "spellslinger": ("spellslinger", "storm", "cantrip", "magecraft", "instant and sorcery", "instants and sorceries"),
    "aristocrats": ("aristocrats", "sac outlet", "sacrifice outlet", "death trigger", "drain"),
    "reanimator": ("reanimate", "reanimator", "cheat from graveyard", "entomb"),
    "graveyard": ("graveyard", "self-mill", "dredge", "recur", "recursion"),
    "tokens": ("token", "tokens", "populate", "treasure tokens", "squirrel tokens"),
    "go-wide": ("go-wide", "go wide", "craterhoof", "overrun", "swarm"),
    "voltron": ("voltron", "commander damage", "equip", "equipment", "aura"),
    "artifacts": ("artifact", "artifacts", "affinity", "metalcraft"),
    "enchantress": ("enchantress", "enchantment", "sagas", "constellation"),
    "lands": ("landfall", "lands matter", "extra land", "land sacrifice"),
    "counters": ("+1/+1 counter", "-1/-1 counter", "proliferate", "counters matter"),
    "poison": ("poison", "infect", "toxic"),
    "lifegain": ("lifegain", "life gain", "gain life", "aetherflux"),
    "burn": ("group slug", "ping", "burn", "direct damage", "noncombat damage"),
    "blink": ("blink", "flicker", "etb"),
    "big-mana": ("big mana", "big-mana", "ramp hard", "x-spell", "x spell"),
    "battlecruiser": ("battlecruiser", "big creatures", "stompy", "cheat big"),
    "tribal": ("tribal", "typal", "kindred", "lords"),
    "control": ("control", "board wipe", "counterspell", "reactive"),
    "superfriends": ("superfriends", "planeswalker"),
    "theft": ("theft", "steal", "opponents' libraries", "opponent's library"),
    "group-hug": ("group hug", "group-hug", "everyone draws", "symmetrical draw"),
    "mill": ("mill", "milling", "rad counter"),
    "aggro": ("aggro", "aggressive", "attack trigger", "extra combat", "fast clock"),
    "midrange": ("midrange", "grindy", "value engine"),
}


def _commander_keys(cmd: str) -> list[str]:
    low = cmd.strip().lower()
    keys = [low]
    if " // " in low:
        front = low.split(" // ", 1)[0].strip()
        if front and front not in keys:
            keys.append(front)
    return keys


def infer_deck_tags(
    commanders: list[str],
    card_names: list[str],
    primer: str = "",
) -> list[str]:
    """Infer 2 to 4 accurate non-disjoint canonical archetype tags from commanders, card list, and primer."""
    scores: dict[str, float] = {}

    def bump(tag: str, weight: float) -> None:
        if tag in _CANONICAL_SET and weight > 0:
            scores[tag] = scores.get(tag, 0.0) + weight

    # 1. Commander-aware baseline
    matched_commander = False
    for cmd in commanders:
        for key in _commander_keys(cmd):
            profile = _COMMANDER_PROFILES.get(key)
            if profile:
                matched_commander = True
                for tag, weight in profile.items():
                    bump(tag, weight)
                break

    # 2. Decklist card signatures
    lower_cards = {c.strip().lower() for c in card_names if c and c.strip()}
    lower_all = lower_cards | {c.strip().lower() for c in commanders if c and c.strip()}

    # Count hits per signature bucket
    hits: dict[str, int] = {
        tag: len(lower_all & sigs) for tag, sigs in _SIGNATURE_CARDS.items()
    }

    # Combo: strong evidence if >= 3 combo/tutor cards (or >= 2 for known combo commanders)
    if hits["combo"] >= 5:
        bump("combo", 3.5)
    elif hits["combo"] >= 3:
        bump("combo", 2.5)
    elif hits["combo"] >= 2 and scores.get("combo", 0.0) > 0:
        bump("combo", 1.2)

    # Extra turns
    if hits["extra-turns"] >= 3:
        bump("extra-turns", 4.5)
    elif hits["extra-turns"] >= 2:
        bump("extra-turns", 2.8)

    # Stax: avoid tagging every blue deck with just Rhystic + Remora
    if hits["hard-stax"] >= 2 or hits["stax"] >= 5:
        bump("stax", 3.8)
    elif hits["stax"] >= 4 or (hits["stax"] >= 3 and hits["hard-stax"] >= 1):
        bump("stax", 2.8)

    # Spellslinger
    if hits["spellslinger"] >= 6:
        bump("spellslinger", 3.8)
    elif hits["spellslinger"] >= 3:
        bump("spellslinger", 2.4)

    # Tokens & go-wide
    if hits["tokens"] >= 5:
        bump("tokens", 3.5)
    elif hits["tokens"] >= 3:
        bump("tokens", 2.2)

    if hits["go-wide"] >= 4:
        bump("go-wide", 3.4)
    elif hits["go-wide"] >= 2:
        bump("go-wide", 2.0)

    # Aristocrats
    if hits["aristocrats"] >= 8:
        bump("aristocrats", 4.0)
    elif hits["aristocrats"] >= 5:
        bump("aristocrats", 2.4)

    # Reanimator & Graveyard
    if hits["reanimator"] >= 4:
        bump("reanimator", 3.8)
    elif hits["reanimator"] >= 3:
        bump("reanimator", 2.5)

    if hits["graveyard"] >= 5:
        bump("graveyard", 3.5)
    elif hits["graveyard"] >= 3:
        bump("graveyard", 2.3)

    # Artifacts
    if hits["artifacts"] >= 6:
        bump("artifacts", 4.0)
    elif hits["artifacts"] >= 4:
        bump("artifacts", 2.8)

    # Enchantress
    if hits["enchantress"] >= 5:
        bump("enchantress", 4.0)
    elif hits["enchantress"] >= 3:
        bump("enchantress", 2.6)

    # Voltron
    if hits["voltron"] >= 6:
        bump("voltron", 4.0)
    elif hits["voltron"] >= 4:
        bump("voltron", 2.7)

    # Lands
    if hits["lands"] >= 6:
        bump("lands", 4.0)
    elif hits["lands"] >= 4:
        bump("lands", 2.7)

    # Counters & Poison
    if hits["counters"] >= 5:
        bump("counters", 3.8)
    elif hits["counters"] >= 3:
        bump("counters", 2.5)

    if hits["poison"] >= 5:
        bump("poison", 4.2)
    elif hits["poison"] >= 3:
        bump("poison", 2.8)

    # Lifegain
    if hits["lifegain"] >= 5:
        bump("lifegain", 3.8)
    elif hits["lifegain"] >= 3:
        bump("lifegain", 2.5)

    # Burn
    if hits["burn"] >= 5:
        bump("burn", 3.8)
    elif hits["burn"] >= 3:
        bump("burn", 2.5)

    # Blink
    if hits["blink"] >= 5:
        bump("blink", 3.8)
    elif hits["blink"] >= 3:
        bump("blink", 2.5)

    # Big-mana & Battlecruiser
    if hits["big-mana"] >= 5:
        bump("big-mana", 3.4)
    elif hits["big-mana"] >= 3:
        bump("big-mana", 2.2)

    if hits["battlecruiser"] >= 5:
        bump("battlecruiser", 3.8)
    elif hits["battlecruiser"] >= 3:
        bump("battlecruiser", 2.5)

    # Control: every EDH deck runs ~6-8 staples of removal/protection, so require true control density
    if hits["control"] >= 14:
        bump("control", 3.5)
    elif hits["control"] >= 11:
        bump("control", 2.4)

    # Superfriends
    if hits["superfriends"] >= 4:
        bump("superfriends", 4.0)
    elif hits["superfriends"] >= 3:
        bump("superfriends", 2.7)

    # Theft / Group-hug / Mill / Aggro
    if hits["theft"] >= 4:
        bump("theft", 3.8)
    elif hits["theft"] >= 3:
        bump("theft", 2.5)

    if hits["group-hug"] >= 4:
        bump("group-hug", 3.8)
    elif hits["group-hug"] >= 3:
        bump("group-hug", 2.5)

    if hits["mill"] >= 4:
        bump("mill", 4.0)
    elif hits["mill"] >= 3:
        bump("mill", 2.6)

    if hits["aggro"] >= 4:
        bump("aggro", 3.4)
    elif hits["aggro"] >= 3:
        bump("aggro", 2.2)

    # Tribal: kindred staples + name-pattern density
    max_tribe_hits = 0
    for pat in _TRIBAL_WORD_RE.values():
        cnt = sum(1 for c in lower_all if pat.search(c))
        if cnt > max_tribe_hits:
            max_tribe_hits = cnt
    if hits["tribal"] >= 4 or max_tribe_hits >= 10:
        bump("tribal", 3.8)
    elif hits["tribal"] >= 2 and max_tribe_hits >= 5:
        bump("tribal", 2.6)

    # 3. Primer keyword hints
    if primer:
        low_primer = primer.lower()
        for tag, kws in _PRIMER_KEYWORDS.items():
            kw_hits = sum(1 for kw in kws if kw in low_primer)
            if kw_hits >= 2:
                bump(tag, 1.5)
            elif kw_hits == 1:
                bump(tag, 0.7)

    # 4. Select top 2 to 4 tags above threshold
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    if matched_commander:
        # Keep tags with strong combined support (>= 2.5), capped at 4
        chosen = [tag for tag, sc in ranked if sc >= 2.5][:4]
        if len(chosen) < 2:
            chosen = [tag for tag, _ in ranked[:2]]
    else:
        chosen = [tag for tag, sc in ranked if sc >= 2.2][:4]
        if len(chosen) < 2:
            for tag, _ in ranked:
                if tag not in chosen:
                    chosen.append(tag)
                if len(chosen) >= 2:
                    break

    # Ensure every deck gets at least 2 tags (macro fallback if decklist is tiny/unusual)
    if len(chosen) < 2:
        for fallback in ("midrange", "control"):
            if fallback not in chosen:
                chosen.append(fallback)
            if len(chosen) >= 2:
                break

    return normalize_tags(chosen[:4])


# ---------------------------------------------------------------------------
# Tag registry for resolving historical game logs without embedded seat tags
# ---------------------------------------------------------------------------


def _default_search_dirs() -> list[Path]:
    candidates: list[Path] = []
    seen: set[Path] = set()
    repo_root = Path(__file__).resolve().parents[3]
    for raw in (
        Path.cwd() / "decks",
        repo_root / "decks",
        repo_root.parent / "fcsim" / "decks",
    ):
        if raw.is_dir():
            rp = raw.resolve()
            if rp not in seen:
                seen.add(rp)
                candidates.append(rp)
    return candidates


def _commander_short_name(cmd: str) -> str:
    """Match the short seat-name convention used by `pod._deck_names`."""
    return cmd.split(",")[0].split(" the ")[0].strip()


def build_tag_registry(search_dirs: Sequence[Path] | None = None) -> dict[str, list[str]]:
    """Build a case-insensitive mapping from deck names / slugs / commander names and short names to tags.

    Scans `*/deck.toml` in `search_dirs` (or default workspace `decks/` directories when `None`)
    so `report.py` can also tag historical game logs that predate embedded `tags` in `result.json`.
    A name that decks with different tags answer to is left out: "Terra" is both Terra, Herald of Hope and Terra,
    Magical Adept, and whichever deck was read first would have tagged the other's games. A deck found again in a later
    search directory (the same slug) is the first one's copy, and only the first counts.
    """
    dirs = _default_search_dirs() if search_dirs is None else [Path(d) for d in search_dirs if Path(d).is_dir()]
    exact: dict[str, set[tuple[str, ...]]] = {}
    short: dict[str, set[tuple[str, ...]]] = {}
    slugs: set[str] = set()

    for root in dirs:
        for toml_path in sorted(root.glob("*/deck.toml")):
            if toml_path.parent.name in slugs:
                continue
            try:
                data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
            except (OSError, tomllib.TOMLDecodeError):
                continue
            raw_tags = data.get("tags")
            if not isinstance(raw_tags, list) or not raw_tags:
                continue
            tags = tuple(normalize_tags(str(t) for t in raw_tags))
            if not tags:
                continue
            slugs.add(toml_path.parent.name)

            # Exact identifiers (dir slug, deck id, display name, full commander names)
            exact_keys = [toml_path.parent.name]
            for field in ("id", "name"):
                val = data.get(field)
                if isinstance(val, str) and val.strip():
                    exact_keys.append(val.strip())
            commanders = [cmd.strip() for cmd in data.get("commanders") or [] if isinstance(cmd, str) and cmd.strip()]
            for cmd in commanders:
                exact_keys.append(cmd)
                if " // " in cmd:
                    exact_keys.append(cmd.split(" // ", 1)[0].strip())
            for key in exact_keys:
                exact.setdefault(key.casefold(), set()).add(tags)

            # Derived short names (matching `pod._deck_names`)
            for cmd in commanders:
                short_names = [_commander_short_name(cmd)]
                if " // " in cmd:
                    short_names.append(_commander_short_name(cmd.split(" // ", 1)[0]))
                for name in short_names:
                    if name:
                        short.setdefault(name.casefold(), set()).add(tags)

    registry = {key: list(next(iter(found))) for key, found in short.items() if len(found) == 1}
    for key, found in exact.items():  # exact keys take precedence over derived short names, ambiguous ones included
        if len(found) == 1:
            registry[key] = list(next(iter(found)))
        else:
            registry.pop(key, None)
    return registry


def lookup_deck_tags(
    name: str,
    registry: Mapping[str, list[str]],
    commanders: Sequence[str] | None = None,
) -> list[str]:
    """Look up a deck/seat name (or its commanders) in a tag registry built by `build_tag_registry`."""
    if not registry:
        return []
    if commanders:
        for cmd in commanders:
            ck = cmd.strip().casefold()
            if ck in registry:
                return list(registry[ck])
            sk = _commander_short_name(cmd).casefold()
            if sk in registry:
                return list(registry[sk])
    raw = name.strip()
    if not raw:
        return []
    candidates = [raw.casefold()]
    # Strip trailing disambiguation suffix like "Gandalf 1"
    stripped = re.sub(r"\s+\d+$", "", raw).strip()
    if stripped and stripped.casefold() not in candidates:
        candidates.append(stripped.casefold())
    short = _commander_short_name(stripped or raw)
    if short and short.casefold() not in candidates:
        candidates.append(short.casefold())
    for key in candidates:
        if key in registry:
            return list(registry[key])
    return []
