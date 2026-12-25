"""Draw a puzzle as a table of cards, to send to people: a picture, and the same board as a web page.

Usage: uv run --no-sync python scripts/draw_puzzle.py PUZZLE [PUZZLE ...] [--caption TEXT] [--out DIR] [--width 1600] [--png] [--html-only] [--open]
PUZZLE is a puzzle's file, or its id in puzzles/ or games/puzzles/filter/library/.

Only what the player to move may see is drawn (the puzzle's `view`), and nothing that gives the puzzle away: not its theme,
its measure or its proof. An id can name the theme ("counter-war-61a59"), so it is not in the picture, only in the file's name.

Card pictures come from Scryfall once and are kept in data/scryfall/images. A token or card without a picture that fits is drawn
as text. The picture is taken with Chrome, in a profile of its own (FCSIM_CHROME names another browser of its family).
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from fcsim.cards.database import default_data_dir, normalize_name

ROOT = Path(__file__).resolve().parent.parent
LIBRARIES = (ROOT / "puzzles", ROOT / "games/puzzles/filter/library")
OUT = ROOT / "games/puzzles/boards"
HEADERS = {"User-Agent": "puzzle-board/1.0", "Accept": "*/*"}
# Scryfall's own choice of printing may carry another name (Mutavault as "Galactic Menagerie"), which nobody would look up; and
# basic lands are easier on the eye from a core set.
OTHER_PRINTINGS = "https://api.scryfall.com/cards/search?unique=prints&order=released&q="
BASICS = {"plains", "island", "swamp", "mountain", "forest"}
BROWSERS = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "google-chrome", "chromium", "chromium-browser")
PHASES = {"MAIN1": "first main phase", "MAIN2": "second main phase", "CLEANUP": "cleanup step", "UPKEEP": "upkeep", "DRAW": "draw step",
          "COMBAT_BEGIN": "beginning of combat", "COMBAT_DECLARE_ATTACKERS": "declare attackers", "COMBAT_DECLARE_BLOCKERS": "declare blockers", "END_OF_TURN": "end step"}
CARD_TYPES = ("Artifact", "Battle", "Creature", "Enchantment", "Land", "Planeswalker")
# What a permanent may have been given and is worth a label when its card does not say it; the engine's other keywords are its own business.
KEYWORDS = frozenset("flying,first strike,double strike,deathtouch,haste,hexproof,indestructible,lifelink,menace,reach,shroud,trample,vigilance,ward,protection,"
                     "infect,defender,horsemanship,fear,intimidate,shadow,skulk,wither,toxic,prowess,annihilator,exalted,undying,persist,flash".split(","))


def keyword(title: str) -> str:
    """Of "Protection from Vampires" or "Ward {2}", the keyword."""
    return re.match(r"(double |first )?[a-z]*", title.casefold())[0]


def plain(text: str | None) -> str:
    return (text or "").replace("\\n", "\n").strip()


def words(text: str | None) -> str:
    """A text without its reminders, case and marks, to compare two wordings of one card."""
    return " ".join(re.findall(r"[a-z0-9+/{}-]+", re.sub(r"\([^)]*\)", "", plain(text)).casefold()))


def type_words(types: str | None) -> frozenset[str]:
    return frozenset(re.findall(r"[\w'-]+", types or "")) - {"Token", "-"}


class Pictures:
    """The pictures of cards by name, from the folder they are kept in or, once each, from Scryfall."""

    def __init__(self, folder: Path, bulk: Path):
        self.folder, self.bulk = folder, bulk
        self._cards: dict[str, dict] | None = None
        self._tokens: dict[str, list[dict]] = {}
        self._seen: dict[str, str] = {}
        self.missing: list[str] = []

    def _index(self) -> dict[str, dict]:
        """Every name and face name with its picture's address and what is printed on it; tokens apart, for many share a name."""
        if self._cards is None:
            self._cards = {}
            faces_later: list[tuple[str, dict]] = []
            with gzip.open(self.bulk, "rt", encoding="utf-8") as lines:
                for line in lines:
                    if not line.startswith("{"):
                        continue
                    card = json.loads(line.strip().rstrip(","))
                    layout, faces = card["layout"], card.get("card_faces") or []
                    if layout in ("art_series", "front_card", "planar", "vanguard", "scheme", "emblem"):
                        continue
                    whole = {"url": (card.get("image_uris") or {}).get("normal"), "types": card.get("type_line"), "text": card.get("oracle_text"),
                             "power": card.get("power"), "toughness": card.get("toughness"), "renamed": bool(card.get("flavor_name"))}
                    sides = [(f["name"], {**{k: f.get(k) for k in ("power", "toughness")}, "types": f.get("type_line"), "text": f.get("oracle_text"),
                                          "url": (f.get("image_uris") or {}).get("normal") or whole["url"]}) for f in faces]
                    if "token" in layout:
                        for name, entry in sides or [(card["name"], whole)]:
                            self._tokens.setdefault(normalize_name(name), []).append(entry)
                        continue
                    if sides:
                        whole = {**whole, "url": whole["url"] or sides[0][1]["url"], "text": whole["text"] or "\n".join(s["text"] or "" for _, s in sides)}
                    self._cards[normalize_name(card["name"])] = whole
                    faces_later += [(normalize_name(name), side) for name, side in sides]
            for name, side in faces_later:  # a card's own name goes before another card's face of that name
                self._cards.setdefault(name, side)
        return self._cards

    def printed(self, card: dict) -> dict | None:
        """What Scryfall has for this card; for a token, the one with its types and text, and its size if there is one."""
        cards, name = self._index(), card["name"]
        if found := cards.get(normalize_name(name)):
            return found
        given = {word for k in card.get("keywords", []) for word in (keyword(k), k.casefold())}
        named = [t for t in self._tokens.get(normalize_name(name.removesuffix(" Token")), []) if t["url"]]
        if len(named) == 1 and not name.endswith(" Token"):  # a name of its own, as "Everywhere"
            return named[0]
        fits = [t for t in named if type_words(t["types"]) == type_words(card.get("types"))
                and (words(t["text"]) == words(card.get("text")) or {w.strip() for w in re.split(r"[,\n]", plain(t["text"]).casefold()) if w.strip()} <= given)]
        size = (str(card.get("power")), str(card.get("toughness")))
        return max(fits, key=lambda t: ((str(t["power"]), str(t["toughness"])) == size, len(t["text"] or "")), default=None)

    @staticmethod
    def fetch(url: str) -> bytes:
        time.sleep(0.1)  # as Scryfall asks
        with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30) as answer:
            return answer.read()

    def of(self, card: dict) -> tuple[str, dict | None]:
        """The card's picture as a data address ("" if there is none) and what is printed on it."""
        printed = self.printed(card)
        if not printed or not printed["url"]:
            self.missing.append(card["name"])
            return "", printed
        url, name = printed["url"], normalize_name(card["name"])
        plainer = "set:m21" if name in BASICS else "-is:flavorname border:black game:paper" if printed.get("renamed") else ""
        if url not in self._seen:
            mark = "plain" if plainer else hashlib.sha256(url.split("?")[0].encode()).hexdigest()[:8]
            path = self.folder / f"{re.sub(r'[^a-z0-9]+', '-', name).strip('-')}-{mark}.jpg"
            if not path.is_file():
                self.folder.mkdir(parents=True, exist_ok=True)
                try:
                    source = url
                    if plainer:
                        prints = json.loads(self.fetch(OTHER_PRINTINGS + urllib.parse.quote(f'!"{card["name"]}" -is:token lang:en {plainer}')))["data"]
                        source = next(c["image_uris"]["normal"] for c in prints if c.get("image_uris"))
                    got = self.fetch(source)
                except (urllib.error.URLError, TimeoutError, StopIteration) as error:
                    print(f"no picture of {card['name']}: {error}", file=sys.stderr)
                    self.missing.append(card["name"])
                    return "", printed
                partial = path.with_suffix(f".{os.getpid()}.part")
                partial.write_bytes(got)
                partial.replace(path)
            self._seen[url] = "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()
        return self._seen[url], printed


class Board:
    def __init__(self, puzzle: dict, pictures: Pictures, width: int, caption: str = ""):
        self.view, self.pictures, self.widest, self.caption = puzzle["view"], pictures, width, caption
        self.width, self.wish = width, 0  # what the widest row would take with its cards at their largest
        self.scale = 1 if len(self.view["players"]) < 3 else 0.85
        self.images: dict[str, str] = {}  # each picture is in the page once, however often its card is on the table

    def picture(self, address: str) -> str:
        return self.images.setdefault(address, f"i{len(self.images)}")

    def card(self, card: dict, width: int, *, times: int = 0) -> str:
        """A card, or with `times` a pile of so many permanents, with what is true of them now."""
        address, printed = self.pictures.of(card)
        labels = self.labels(card, printed) if times else []
        if address:
            face = f'<div class="face {self.picture(address)}"></div>'
        else:
            text = html.escape(plain(card.get("text") or card.get("oracle_text")) or ", ".join(card.get("keywords", []))).replace("\n", "<br>")
            face = (f'<div class="face drawn"><b>{html.escape(card["name"])}</b> <span>{html.escape(card.get("mana_cost", ""))}</span>'
                    f'<i>{html.escape(card.get("types", ""))}</i><p>{text}</p></div>')
        marks = "".join(f'<div class="label">{html.escape(text)}</div>' for text in labels)
        size = f'<div class="size">{card["power"]}/{card["toughness"]}</div>' if times and "power" in card else ""
        count = f'<div class="times">×{times}</div>' if times > 1 else ""
        tapped = bool(card.get("tapped"))
        classes = "card" + (" tapped" if tapped else "") + (" many" if times > 1 else "")
        pile, tap = f' data-permanents="{times}"' if times else "", '<div class="tap">TAPPED</div>' if tapped else ""
        return f'<div class="{classes}"{pile} style="--w:{width}px"><div class="turn">{face}</div><div class="labels">{marks}</div>{size}{count}{tap}</div>'

    @staticmethod
    def labels(card: dict, printed: dict | None) -> list[str]:
        """What is true of this permanent and not to be read off its card."""
        said = [f"{n} × {kind}" if kind[:1] in "+-" else f"{kind.capitalize()}: {n}" for kind, n in card.get("counters", {}).items()]
        if card.get("attached_to"):
            said.append(f"on {card['attached_to']}")
        if card.get("sick") and "Creature" in card.get("types", ""):
            said.append("Summoning sick")
        for key, before in (("chosen_type", "Chosen: "), ("chosen_color", "Chosen: "), ("class_level", "Level ")):
            if card.get(key):
                said.append(f"{before}{card[key]}")
        for key, before in (("imprinted", "Imprinted: "), ("named_cards", "Named: ")):
            if card.get(key):
                said.append(before + ", ".join(card[key]))
        if card.get("is_commander"):
            said.append("Commander")
        if "Room" in card.get("types", ""):  # a Room goes by the names of its open doors
            said.append(f"Unlocked: {card['name']}")
        if printed:
            now, then = ({t for t in CARD_TYPES if t in (types or "")} for types in (card.get("types"), printed["types"]))
            if now != then:
                said.append("Now: " + " ".join(sorted(now)))
            text = f"{words(printed['text'])} {words(card.get('text'))}"
            said += [f"Has {k}" for k in dict.fromkeys(k.casefold() for k in card.get("keywords", [])) if keyword(k) in KEYWORDS and k not in text]
        return said

    def row(self, cards: list[dict], room: int, most: int) -> str:
        """Permanents side by side: alike ones in one pile, what is attached beside its bearer, smaller the more there are."""
        borne: dict[int, list[dict]] = {}
        for c in cards:
            if any(c.get("attached_to_id") == other["id"] for other in cards):
                borne.setdefault(c["attached_to_id"], []).append(c)
        beside = {c["id"] for group in borne.values() for c in group}
        piles: list[list] = []
        for c in cards:
            if c["id"] in beside:
                continue
            alike = json.dumps({k: v for k, v in c.items() if k != "id"}, sort_keys=True)
            pile = next((p for p in piles if p[0] == alike and c["id"] not in borne), None)
            if pile:
                pile[2] += 1
            else:
                piles.append([alike if c["id"] not in borne else "", c, 1])
                piles += [["", other, 1] for other in borne.get(c["id"], [])]
        if not piles:
            return ""
        needs, most = sum(1.4 if c.get("tapped") else 1 for _, c, _ in piles), most * self.scale
        self.wish = max(self.wish, needs * (most + 14))
        width = int(max(112, min(most, room / needs - 14)))
        return '<div class="row">' + "".join(self.card(c, width, times=n) for _, c, n in piles) + "</div>"

    def named(self, name: str) -> dict:
        """A card known by name only (a graveyard, exile, a hand that was seen)."""
        return {"name": name, "text": self.view.get("known_texts", {}).get(name, "")}

    def zone(self, title: str, cards: list[dict], width: int, under: list[str] | None = None, hidden: int = 0, full: int = 8) -> str:
        """Cards beside the battlefield, with pictures; as a list of names when there are more than `full`."""
        if not cards and not hidden:
            return ""
        under = under or [""] * len(cards)
        if len(cards) > full:
            names = "".join(f"<li>{html.escape(f'{said}. ' if said else '')}{html.escape(c['name'])}</li>" for c, said in zip(cards, under, strict=True))
            columns = min((self.width - 270) // 230, 1 + len(cards) // 9)
            inside = f'<ul style="column-count:{columns};width:{columns * 230}px">{names}</ul>'
        else:
            backs = f'<div class="card back" style="--w:{width}px"><div class="turn"><div class="face"></div></div>{f"<div class=times>×{hidden}</div>" if hidden > 1 else ""}</div>' if hidden else ""
            drawn = "".join(f'<div style="width:{width}px">{self.card(c, width)}<div class="under">{html.escape(said)}</div></div>' for c, said in zip(cards, under, strict=True))
            inside = f'<div class="cards">{drawn}{backs}</div>'
        return f'<section class="zone"><h3>{html.escape(title)}</h3>{inside}</section>'

    def library(self, player: dict, width: int, whose: str) -> str:
        """What is known of a library, from the top down; a card known by its place from both ends is there once."""
        known, count = player.get("known_library") or [], player["library_count"]
        places = {k["from_top"] if "from_top" in k else count + 1 - k["from_bottom"]: k["name"] for k in known}
        title = f"{whose} library, top to bottom" if len(places) == count else f"{whose} library ({count}), places known"
        return self.zone(title, [self.named(places[at]) for at in sorted(places)], width, [str(at) for at in sorted(places)] if count > 1 else None, full=6)

    def zones(self, player: dict, you: bool, room: int) -> str:
        whose, view = "Your" if you else "Their", self.view
        parts = []
        if you:
            hand, most = view.get("hand") or [], 190 * self.scale
            self.wish = max(self.wish, len(hand) * (most + 14) + 290)  # and two of the small ones beside it
            parts.append(self.zone(f"Your hand ({len(hand)})", hand, int(max(130, min(most, room / max(1, len(hand)) - 14))), full=99))
            if view.get("playable_exile"):
                parts.append(self.zone("Exiled, and you may play them", view["playable_exile"], 150))
        else:
            known = player.get("known_hand") or []
            parts.append(self.zone(f"Their hand ({player['hand_count']})" + (", which you know" if known else ""), [self.named(n) for n in known], int(150 * self.scale),
                                   hidden=max(0, player["hand_count"] - len(known)), full=12))
        for c in player.get("command_zone") or []:
            tax = 2 * c.get("times_cast", 0)
            parts.append(self.zone("Command zone", [c], 118, [f"Costs {{{tax}}} more" if tax else ""]))
        graveyard = player.get("graveyard_details") or [{"name": n} for n in player.get("graveyard") or []]
        parts.append(self.zone(f"{whose} graveyard ({player.get('graveyard_count', len(graveyard))})", [self.named(c["name"]) for c in graveyard], 118))
        parts.append(self.zone(f"{whose} exile", [self.named(n) for n in player.get("exile") or []], 118))
        parts.append(self.library(player, 118, whose))
        return f'<div class="zones">{"".join(parts)}</div>'

    def player(self, player: dict) -> str:
        view = self.view
        you = player["name"] == view["viewer"]
        name = html.escape(player["name"])
        if not player.get("alive", True):
            return f'<div class="player out"><div class="who"><h2>{name}</h2></div><div>Out of the game</div></div>'
        room = self.width - 270
        creatures = [c for c in player["battlefield"] if "Creature" in c["types"]]
        lands = [c for c in player["battlefield"] if "Land" in c["types"] and c not in creatures]
        others = [c for c in player["battlefield"] if c not in creatures and c not in lands]
        bearers = {c["id"] for c in creatures}  # an Aura or Equipment goes where its bearer is
        creatures += [c for c in others if c.get("attached_to_id") in bearers]
        others = [c for c in others if c.get("attached_to_id") not in bearers]
        back = [self.row(others + lands, room, 150)] if len(others) + len(lands) <= 14 else [self.row(others, room, 150), self.row(lands, room, 130)]
        rows = [self.row(creatures, room, 165), *back]
        facts = [f"{player['hand_count']} in hand", f"{player['library_count']} in library", f"{player['lands_untapped']} of {player['lands_total']} lands untapped"]
        if player.get("mana_pool"):
            facts.append(f"Mana floating: {player['mana_pool']}")
        if player["name"] == view["active_player"]:
            left = player["max_land_plays"] - player["lands_played_this_turn"]
            facts.append("Land for the turn: " + ("already played" if left < 1 else "not played yet" if left == 1 else f"{left} plays left"))
        facts += [f"{kind.capitalize()} counters: {n}" for kind, n in (player.get("counters") or {}).items()]
        facts += [f"{n} commander damage from {who}" for who, n in (player.get("commander_damage_taken") or {}).items()]
        if player.get("extra_turns"):
            facts.append(f"Extra turns to come: {player['extra_turns']}")
        effects = ""
        for effect in player.get("effects") or []:  # it speaks to its owner, so say who "you" is
            kind, text = "emblem" if effect.startswith("Emblem: ") else "effect", html.escape(plain(effect.removeprefix("Emblem: ")))
            effects += f'<div class="effect"><b>{f"Your {kind}" if you else f"{name}’s {kind} (“you” is {name})"}</b> {text}</div>'
        side = (f'<div class="who"><h2>{name}</h2>{"<div class=you>YOU</div>" if you else ""}<div class="life">{player["life"]}<small>life</small></div>'
                f'<ul>{"".join(f"<li>{html.escape(f)}</li>" for f in facts)}</ul>{effects}</div>')
        zones, field = self.zones(player, you, room), "".join(rows if you else reversed(rows)) or '<div class="none">Nothing on the battlefield</div>'
        return f'<div class="player{" mine" if you else ""}">{side}<div class="table">{field + zones if you else zones + field}</div></div>'

    def stack(self) -> str:
        items = ""
        for item in self.view.get("stack") or []:
            said = re.sub(r"\s*\[Phase: [^\]]*\]$", "", plain(item.get("text") or item.get("description")))
            aimed = f" → {', '.join(item['targets'])}" if item.get("targets") else ""
            items += f"<li><b>{html.escape(item.get('source') or '')}</b> ({html.escape(item.get('controller') or '')}): {html.escape(said + aimed)}</li>"
        return f'<div class="stack"><h3>On the stack, the top first</h3><ol>{items}</ol></div>' if items else ""

    def page(self) -> str:
        self.width = self.widest
        self.body()
        self.width = int(max(min(1040, self.widest), min(self.widest, self.wish + 270)))
        return self.body()

    def body(self) -> str:
        view = self.view
        mine = view["active_player"] == view["viewer"]
        phase = PHASES.get(view["phase"], view["phase"].replace("_", " ").lower())
        title = f"You are {view['viewer']}. It is {'your' if mine else view['active_player'] + '’s'}{' extra' if view.get('extra_turn') else ''} turn, {phase}."
        others = [p for p in view["players"] if p["name"] != view["viewer"]]
        me = next(p for p in view["players"] if p["name"] == view["viewer"])
        # the next to play sits nearest to you, the last one at the top
        body = "".join(self.player(p) for p in reversed(others)) + self.stack() + self.player(me)
        turns = f"<span>Turn order: {' → '.join(html.escape(p['name']) for p in view['players'])}</span>" if len(others) > 1 else ""
        caption = f'<div class="caption">{html.escape(self.caption)}</div>' if self.caption else ""
        pictures = "".join(f'.{name}{{background-image:url("{address}")}}' for address, name in self.images.items())
        return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title><style>{STYLE}body{{width:{self.width}px}}{pictures}</style></head>'
                f'<body><header><h1>{html.escape(title)}</h1>{turns}{caption}</header>{body}</body></html>')


STYLE = """
*{box-sizing:border-box;margin:0;padding:0}
html{background:#14211d}
body{font:15px/1.35 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:#eef3ef;background:#14211d;padding:18px 20px 20px}
header{display:flex;flex-wrap:wrap;gap:4px 24px;align-items:baseline;margin-bottom:12px}
h1{font-size:25px;font-weight:650}
header span{color:#b4c5bc;font-size:17px}
.caption{flex-basis:100%;font-size:20px;color:#ffd978}
.player{display:grid;grid-template-columns:200px 1fr;gap:18px;background:#1f332c;border-radius:12px;padding:14px;margin-bottom:12px}
.player.mine{background:#24443a;box-shadow:inset 0 0 0 2px #d9b65a;margin-bottom:0}
.player.out{opacity:.5}
.who h2{font-size:23px;line-height:1.15;overflow-wrap:anywhere}
.you{display:inline-block;background:#d9b65a;color:#1c1a10;font-weight:700;font-size:13px;border-radius:4px;padding:1px 8px;margin-top:5px}
.life{font-size:58px;font-weight:750;line-height:1.1;margin:4px 0 6px}
.life small{font-size:18px;font-weight:500;margin-left:7px;color:#b4c5bc}
.who ul{list-style:none;color:#d5e0da}
.who li{margin-bottom:2px}
.effect{margin-top:10px;background:#6b2430;border-radius:8px;padding:8px 10px;font-size:16px}
.effect b{display:block;color:#ffc9c9;font-size:13px}
.table{display:flex;flex-direction:column;gap:14px;min-width:0}
.row,.cards{display:flex;flex-wrap:wrap;gap:12px}
.row{align-items:center}
.zones{display:flex;flex-wrap:wrap;gap:12px 26px;align-items:flex-start}
.zone h3,.stack h3{font-size:14px;font-weight:600;color:#c3d2ca;margin-bottom:5px}
.zone ul{list-style:none;column-gap:22px;font-size:14px}
.zone li{break-inside:avoid}
.none{color:#9db0a6}
.card{--h:calc(var(--w)*1.394);position:relative;width:var(--w);height:var(--h);flex:none}
.turn,.face{width:var(--w);height:var(--h)}
.face{background-size:100% 100%;border-radius:calc(var(--w)*.05)}
.tapped{width:var(--h);height:var(--w)}
.tapped .turn{position:absolute;left:calc((var(--h) - var(--w))/2);top:calc((var(--w) - var(--h))/2);transform:rotate(90deg)}
.tap{position:absolute;left:0;bottom:0;background:#0b0f0dd9;color:#fff;font-size:12px;font-weight:700;padding:2px 7px;border-radius:4px}
.many .face{box-shadow:4px -4px 0 -1px #0c1512,5px -5px 0 -1px #8da398,9px -9px 0 -2px #0c1512,10px -10px 0 -2px #8da398}
.row .many{margin:10px 10px 0 0}
.times{position:absolute;right:-7px;top:-9px;background:#f4f1e4;color:#14211d;font-weight:800;font-size:20px;border-radius:14px;padding:1px 10px;box-shadow:0 1px 4px #000a}
.size{position:absolute;right:-4px;bottom:-4px;background:#f4f1e4;color:#14211d;font-weight:800;font-size:20px;border-radius:6px;padding:1px 9px;box-shadow:0 1px 4px #000a}
.labels{position:absolute;left:0;right:0;top:13%;display:flex;flex-direction:column;align-items:flex-start;gap:3px}
.label{max-width:100%;background:#123f6ef0;color:#fff;font-size:13px;font-weight:650;line-height:1.2;padding:2px 7px;border-radius:0 5px 5px 0}
.under{font-size:14px;text-align:center;color:#c3d2ca;padding-top:3px}
.back .face{background:radial-gradient(ellipse at center,#a06a3a 0 32%,#5a3519 34% 100%);border:5px solid #17100a}
.drawn{background:#efe9d8;color:#1b1b16;border:5px solid #17140f;padding:6px;font-size:11px;line-height:1.25;overflow:hidden}
.drawn b{font-size:13px}
.drawn i{display:block;margin:3px 0;color:#4d4a3e}
.stack{background:#3b2f52;border-radius:12px;padding:12px 16px;margin-bottom:12px}
.stack ol{padding-left:22px}
"""


def browser() -> str:
    named = os.environ.get("FCSIM_CHROME")
    return next((found for b in ([named] if named else BROWSERS) if (found := shutil.which(b))), "")


def photograph(chrome: str, page: Path, picture: Path, width: int) -> None:
    """The whole page as a picture, twice its size so that card text can be read. Chrome's picture is as high as its window, so
    the page is measured first, in a window of the same width."""
    with tempfile.TemporaryDirectory(prefix="draw-puzzle-", ignore_cleanup_errors=True) as own:
        common = [chrome, "--headless", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--hide-scrollbars", f"--user-data-dir={own}/profile"]
        measured = Path(own) / "measure.html"
        script = "<script>onload=()=>{document.documentElement.innerHTML='<p>'+Math.ceil(document.body.getBoundingClientRect().height)+'</p>'}</script>"
        measured.write_text(page.read_text(encoding="utf-8").replace("</body>", script + "</body>"), encoding="utf-8")
        dom = subprocess.run([*common, f"--window-size={width},1000", "--dump-dom", measured.as_uri()], capture_output=True, text=True, timeout=90).stdout
        found = re.search(r"<p>(\d+)</p>", dom)
        if not found:
            raise RuntimeError("Chrome did not measure the page")
        subprocess.run([*common, "--force-device-scale-factor=2", f"--window-size={width},{found[1]}", f"--screenshot={picture}", page.as_uri()], capture_output=True, timeout=120, check=True)
    if not picture.is_file():
        raise RuntimeError("Chrome took no picture")


def find(puzzle: str) -> Path:
    tried = [Path(puzzle), *(folder / f"{puzzle}.json" for folder in LIBRARIES)]
    if found := next((p for p in tried if p.is_file()), None):
        return found
    raise SystemExit(f"No puzzle {puzzle!r}: looked at {', '.join(str(p) for p in tried)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Draw puzzles as tables of cards, to send to people.")
    parser.add_argument("puzzle", nargs="+", help="a puzzle's file or id")
    parser.add_argument("--caption", default="", help="a line of your own under the title, such as 'Win this turn'")
    parser.add_argument("--out", type=Path, default=OUT, help=f"the folder for the pictures (default {OUT.relative_to(ROOT)})")
    parser.add_argument("--width", type=int, default=1600, help="the widest the page may be, a small board is narrower; the picture has twice as many pixels")
    parser.add_argument("--png", action="store_true", help="a PNG in place of a JPEG, about five times larger")
    parser.add_argument("--html-only", action="store_true", help="only the web page, no picture")
    parser.add_argument("--open", action="store_true", help="open what was made")
    args = parser.parse_args()

    data = default_data_dir() / "scryfall"
    pictures = Pictures(data / "images", data / "oracle-cards.jsonl.gz")
    chrome = "" if args.html_only else browser()
    if not chrome and not args.html_only:
        print("No Chrome found, so only the web page is made: open it and take the picture yourself, or name a browser in FCSIM_CHROME", file=sys.stderr)
    args.out.mkdir(parents=True, exist_ok=True)
    for given in args.puzzle:
        path = find(given)
        puzzle = json.loads(path.read_text(encoding="utf-8"))
        if "view" not in puzzle:
            raise SystemExit(f"{path} has no `view`, so it is not a finished puzzle (a design has to be proved first)")
        pictures.missing.clear()
        page = args.out.resolve() / f"{path.stem}.html"
        board = Board(puzzle, pictures, args.width, args.caption)
        page.write_text(board.page(), encoding="utf-8")
        made = page
        if chrome:
            made = page.with_suffix(".png" if args.png else ".jpg")
            made.unlink(missing_ok=True)
            photograph(chrome, page, made, board.width)
        print(made)
        if pictures.missing:
            print(f"  drawn as text, no picture fits: {', '.join(sorted(set(pictures.missing)))}")
        if args.open:
            subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(made)], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
