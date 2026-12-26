"""Positions: what the bridge deals one from, and the forms in which people hand them in."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path

from ...cards import CardDatabase, CardsError, card_database
from ..engine.install import forge_dir

COMMANDERS = {  # by colour identity: someone the solver's cards could belong to, too dear to cast from the command zone and nothing to anyone there
    "UR": "Mizzix of the Izmagnus", "UB": "Lazav, Dimir Mastermind", "BR": "Rakdos, Lord of Riots", "WU": "Brago, King Eternal", "RG": "Xenagos, God of Revels",
    "WB": "Teysa Karlov", "BG": "Meren of Clan Nel Toth", "WG": "Trostani, Selesnya's Voice", "WR": "Winota, Joiner of Forces", "UG": "Kinnan, Bonder Prodigy",
    "UBR": "Kess, Dissident Mage", "WUR": "Narset, Enlightened Master", "WUB": "Alela, Artful Provocateur", "BRG": "Korvold, Fae-Cursed King", "WBR": "Kaalia of the Vast",
    "WUG": "Rafiq of the Many", "UBG": "Muldrotha, the Gravetide", "WRG": "Marath, Will of the Wild", "URG": "Riku of Two Reflections", "WBG": "Karador, Ghost Chieftain",
    "UBRG": "Yidris, Maelstrom Wielder", "WUBR": "Breya, Etherium Shaper", "WUBG": "Atraxa, Praetors' Voice", "WURG": "Kynaios and Tiro of Meletis", "WBRG": "Saskia the Unyielding",
    "WUBRG": "Kenrith, the Returned King"}
OPPONENTS = ["Talrand, Sky Summoner", "Heliod, Sun-Crowned", "Krenko, Mob Boss", "Azusa, Lost but Seeking", "Urza, Lord High Artificer", "Wrexial, the Risen Deep",
             "Olivia Voldaren", "Lathril, Blade of the Elves", "Sisay, Weatherlight Captain", "Tymna the Weaver", "Zur the Enchanter", "Prosper, Tome-Bound", "Chulane, Teller of Tales"]
FILLER = ["Plains", "Island", "Swamp", "Mountain", "Forest"]
BOARD = ("names", "round", "board", "copies", "commander_damage", "commander_casts", "turns", "goal", "opening", "starting_life",
         "tap_by_hand")  # what the bridge deals a position from, and that its win needs lands tapped by hand


def board_of(position: Mapping) -> dict:
    """What the bridge deals; a board saved before it said its round has it in its views."""
    return {"round": (position.get("views") or [{"round": 0}])[0]["round"]} | {k: position[k] for k in BOARD if k in position}


def read_published(path: Path) -> tuple[dict, dict]:
    """One of the puzzles that come with Forge: what its file says about it, and its position."""
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r", "")
    head, state = text.split("[state]", 1)
    about = {k: v.strip() for k, v in re.findall(r"^(\w+):(.*)$", head, re.MULTILINE)}
    board: list[str] = []
    for line in map(str.strip, state.splitlines()):
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = re.sub(r"^ai", "p1", re.sub(r"^human", "p0", key.lower()))
        if key == "activeplayer":
            value = {"human": "p0", "ai": "p1"}.get(value.strip().lower(), value)
        board.append(f"{key}={value}")
    for key, value in (("activephase", "MAIN1"), ("activeplayer", "p0")):
        if not any(line.startswith(key) for line in board):
            board.insert(0, f"{key}={value}")
    for seat in (0, 1):  # "assume any card you could draw is irrelevant": with too few there, whoever draws would lose (six of five for PS_HOB2)
        library = f"p{seat}library"
        empty = not any(line.startswith(library) and line.split("=", 1)[1] for line in board)
        if empty and not (seat == 0 and re.search(r"(zero|no) (more )?cards (left )?in your library", about.get("Description", ""), re.IGNORECASE)):
            board = [line for line in board if not line.startswith(library)] + [f"{library}=" + ";".join(FILLER * 4)]
    return about, seated(board)


def published_design(name: str) -> dict:
    """One of the puzzles that come with Forge, in the form `read_designs` gives."""
    about, position = read_published(forge_dir() / "forge-gui/res/puzzle" / f"{name}.pzl")
    zones = {key: value for key, value in (line.split("=", 1) for line in position["board"])}
    me, them = ({zone: value.split(";") for zone in ZONES if (value := zones.get(f"p{seat}{zone}"))} | {"life": int(zones.get(f"p{seat}life", 20))} for seat in (0, 1))
    return {"name": name, "idea": about.get("Description", ""), "url": about.get("URL", ""), "me": me, "them": them, "position": position}


def identities(database: CardDatabase, names: list[str]) -> dict[str, frozenset[str]]:
    """The colour identity of each name that is a card's; a token's is not."""
    found = {}
    for name in names:
        try:
            found[name] = frozenset(database.get(name).color_identity)
        except CardsError:
            pass
    return found


def seated(board: list[str], names: list[str] | None = None) -> dict:
    """A published board as a table of ours: each side with a commander's name, and that commander in the command zone, too dear
    to cast, as in composed puzzles. The players were "You" and "Opponent", which reads oddly in a prompt. `names`: the commanders
    of the table this one is made from, or else a strategy for it says nothing that is said here. A table of ours starts at 40
    life and what was published at 20, which is said where a card counts from it (Torgaar, Famine Incarnate)."""
    database = card_database()
    named = {card.split("|")[0] for line in board if re.match(rf"p\d({'|'.join(ZONES)})=", line) for card in line.split("=", 1)[1].split(";")}
    from_twenty = any((card := database.find(name)) and "starting life total" in card.text for name in named)
    cards = [card.split("|")[0] for line in board if re.match(r"p0(hand|battlefield|graveyard|library|exile)=", line) for card in line.split("=", 1)[1].split(";")]
    colors = frozenset().union(*identities(database, sorted(set(cards) - set(FILLER))).values())
    mine = COMMANDERS[min((c for c in COMMANDERS if colors <= set(c)), key=len)]
    others = max(int(m[1]) for line in board if (m := re.match(r"p(\d)life=", line)))
    first = sum(map(ord, "".join(board)))
    names = names or [mine, *(OPPONENTS[(first + n) % len(OPPONENTS)] for n in range(others))]
    copies = []
    for n, (seat, inplay) in ((n, m.groups()) for n, line in enumerate(board) if (m := re.match(r"p(\d)battlefield=(.+)", line))):
        each = [(card[:2].lower() == "t:", card, re.search(r"\|CopyOf:([^|]+)", card)) for card in inplay.split(";")]
        copies += [{"player": int(seat), "token": token, "place": sum(t == token for t, _, _ in each[:i]), "of": of[1]} for i, (token, _, of) in enumerate(each) if of]
        board = [*board[:n], f"p{seat}battlefield=" + ";".join(card.replace(of[0], "") if of else card for _, card, of in each), *board[n + 1:]]
    return {"names": [n.split(",")[0] for n in names], "round": 6, "board": board + [f"p{seat}command={n}|IsCommander" for seat, n in enumerate(names)], "copies": copies,
            "commander_damage": [], "commander_casts": [{"owner": seat, "commander": n, "n": 4} for seat, n in enumerate(names)]} | ({"starting_life": 20} if from_twenty else {})


ZONES = ("battlefield", "hand", "graveyard", "library", "exile")


def sides(design: Mapping) -> list[dict]:
    """The player to move, and the opponents: "them" is a list where there is more than one."""
    return [design["me"], *(design["them"] if isinstance(design["them"], list) else [design["them"]])]


def read_designs(path: Path) -> list[dict]:
    """Positions thought up by a person or a model: a JSON list of {"name", "idea", "me", "them"}, "them" a list where there is
    more than one opponent. Each side has its "life", its zones as lists of cards (as in Forge's state files: "Bear Cub|Tapped",
    "Walking Ballista|Counters:P1P1=2"; "Clone|CopyOf:Bear Cub", or any token with it, is a copy), "poison", "mana" that floats as it begins ("G G G"),
    "stack", what of its own is on the stack as it begins: a card that is cast, or "Grimoire of the Dead:2" for its second ability,
    and "empty_library": true where it has no card to draw: a library that is not given is filled.

    "play": the winning line, and "answers": what wins against other defences, as `rehearsed` reads them. "loose": "play" is
    only where to look first. "tap_by_hand": the win needs lands tapped for mana that floats, which a search otherwise does
    not try. "phase": "MAIN2" where combat is over, "UPKEEP" where that step only begins, "COMBAT_DECLARE_ATTACKERS" where the
    cards with "|Attacking" have just been declared to attack. "turns": how many of its own turns the player to move has, where
    that is more than this one. "goal": "survive" where it has to live to its next turn instead. "turn": "theirs" where it is
    the opponent's: "opening" is what the opponent does before it passes, each a part of the label to choose ("Cast Distress",
    then its target; "me" is the player to move). "starting_life": where a card counts from it and it was not 20.
    "commanders": those of the position it is made from, where a strategy for that one is to be followed."""
    designs = json.loads(path.read_text(encoding="utf-8"))
    for design in designs:
        theirs = design.get("turn") == "theirs"
        phase = design.get("phase", "MAIN1")
        begins = ["turn=2", "activephase=UNTAP", "activephaseadvance=UPKEEP"] if phase == "UPKEEP" else [f"activephase={phase}"]  # turn 1 has no draw
        board = [f"activeplayer=p{int(theirs)}", *begins]
        for seat, side in enumerate(sides(design)):
            board.append(f"p{seat}life={side.get('life', 20)}")
            if side.get("poison"):
                board.append(f"p{seat}counters=POISON={side['poison']}")
            if side.get("mana"):
                board.append(f"p{seat}manapool={side['mana']}")
            if side.get("stack"):
                board.append(f"p{seat}putonstack={';'.join(side['stack'])}")
            for zone in ZONES:
                cards = side.get(zone) or (FILLER * (seat + 1) if zone == "library" and not side.get("empty_library") else [])
                board.append(f"p{seat}{zone}={';'.join(cards)}")
        design["position"] = seated(board, design.get("commanders")) | {key: design[key] for key in ("tap_by_hand", "turns", "goal", "starting_life") if design.get(key)}
        if theirs:
            players = dict(zip(("me", "opponent", "opponent 2", "opponent 3"), design["position"]["names"], strict=False))
            design["position"]["opening"] = [" + ".join(players.get(part, part) for part in item.split(" + ")) for item in design.get("opening", ())]
    return designs


def unknown_cards(design: Mapping, database: CardDatabase, known: frozenset[str]) -> list[str]:
    """What it names that is no card legal in Commander, or none that Forge can play."""
    wrong = []
    for side in sides(design):
        for name in dict.fromkeys(name for zone in ZONES for c in side.get(zone) or [] for name in (c.split("|")[0], *re.findall(r"\|CopyOf:([^|]+)", c))):
            card = None if name.startswith(("t:", "T:")) else database.find(name)
            if not name.startswith(("t:", "T:")) and (card is None or card.legality != "legal" or card.front.name not in known):
                wrong.append(name)
    return wrong


def hinted(design: Mapping) -> frozenset[str]:
    """The cards its designer says win it: its "line", or those of the position named after the words "winning line"."""
    if design.get("line"):
        return frozenset(design["line"])
    told = re.split(r"winning line", design.get("idea") or "", flags=re.IGNORECASE)[-1]
    return frozenset(name for side in sides(design) for zone in ZONES for c in side.get(zone) or () if (name := c.split("|")[0]) in told and name not in FILLER)


def commander_of(position: Mapping) -> str:
    """The solver's commander: one that was cast, or one that has not left the command zone."""
    return next((c["commander"] for c in position["commander_casts"] if c["owner"] == 0), None) \
        or next(line for line in position["board"] if line.startswith("p0command=")).split("=")[1].split("|")[0]
