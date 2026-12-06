"""Collect every card that reduces (or replaces) the cost of activated abilities.

usage: uv run python combos/cost-reducers/scripts/reducers.py [--all] [--json OUT]

Tags each Commander-legal card whose text lowers an activated ability's cost:
  - "... cost(s) {N} less to activate" / "cost up to {N} less" / "cost {X} less"
  - equip/crew/loyalty/ninjutsu/cycling/boast/... reductions worded "<kind> abilities ... cost ... less"
  - cost setters that replace a cost ("have equip {0}", "rather than pay the equip cost",
    "without paying ... activation cost")
and records the sentence that does it, whether that sentence (or the card) carries a floor
("can't reduce ... to less than one mana"), the scope phrase before "cost", and whether the
card reduces only its own abilities ("this", the card's name, "this ability").
Prints a TSV-ish table sorted by scope class.
"""
import gzip, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data/scryfall/oracle-cards.jsonl.gz"

RED = re.compile(r"[^.\n]*\bcosts? (?:up to )?(?:\{[^}]+\}|x|one|two|that much|an amount of generic mana)[^.\n]*less to activate[^.\n]*", re.I)
RED2 = re.compile(r"[^.\n]*less to activate[^.\n]*", re.I)
SETTER = re.compile(r"[^.\n]*(?:have equip \{0\}|equip \{0\}|rather than pay(?:ing)? (?:the|its|that|an?) [^.\n]*?(?:equip|activation|crew|ninjutsu|cycling|loyalty)[^.\n]*cost|without paying (?:its|the|their) [^.\n]*?activation cost|activate [^.\n]*abilities? [^.\n]*without paying)[^.\n]*", re.I)
FLOOR = re.compile(r"can't reduce[^.]*(?:less than one mana|to less than \{1\}|below)", re.I)
CREW = re.compile(r"[^.\n]*crew abilities[^.\n]*", re.I)
LOYAL = re.compile(r"[^.\n]*loyalty (?:abilities|costs?)[^.\n]*(?:less|additional \[[+-]|rather than|\[\+1\])[^.\n]*", re.I)


def faces(c):
    if c.get("card_faces"):
        for f in c["card_faces"]:
            yield f.get("name", c["name"]), f.get("oracle_text") or ""
    else:
        yield c["name"], c.get("oracle_text") or ""


def classify(sentence, name):
    s = sentence.lower()
    short = name.split(",")[0].lower()
    if re.search(r"\bthis (ability|creature|artifact|equipment|land|enchantment|vehicle|card|permanent)\b", s) and not re.search(r"abilities of|abilities you activate|you control", s):
        return "self"
    if name.lower() in s and "abilities" not in s:
        return "self"
    for kw in ["equip", "crew", "loyalty", "ninjutsu", "cycling", "boast", "exhaust", "channel", "level up",
               "station", "outlast", "reconfigure", "craft", "forecast", "transmute", "unearth", "embalm",
               "eternalize", "scavenge", "encore", "bloodrush", "adapt", "monstrosity", "transfigure",
               "fortify", "saddle", "mutate", "morph", "flashback", "plot", "foretell", "suspect"]:
        if re.search(rf"\b{kw}\b", s):
            return kw
    for kw in ["artifact token", "food", "clue", "treasure", "blood", "map", "token", "artifact", "creature",
               "land", "planeswalker", "enchant", "permanent", "card in your graveyard", "graveyard"]:
        if kw in s:
            return kw
    return "other"


def main():
    show_all = "--all" in sys.argv
    rows = []
    for line in gzip.open(DATA, "rt"):
        c = json.loads(line)
        legal = c.get("legalities", {}).get("commander") == "legal"
        if not legal and not show_all:
            continue
        if c.get("layout") in ("token", "art_series", "emblem", "double_faced_token"):
            continue
        for fname, text in faces(c):
            hits = []
            for rx, kind in ((RED, "reduce"), (RED2, "reduce"), (SETTER, "set"), (CREW, "crew"), (LOYAL, "loyalty")):
                for m in rx.finditer(text):
                    sent = m.group(0).strip()
                    if kind == "crew" and not re.search(r"less|rather than|without|tap any|can't", sent, re.I):
                        continue
                    if any(sent == h[1] or sent in h[1] for h in hits):
                        continue
                    hits.append((kind, sent))
            if not hits:
                continue
            floor = bool(FLOOR.search(text))
            for kind, sent in hits:
                amt = re.search(r"costs? (up to )?(\{[^}]+\}|x|one|two|that much)", sent, re.I)
                rows.append({
                    "name": c["name"], "face": fname, "kind": kind, "scope": classify(sent, fname),
                    "amount": (amt.group(0) if amt else ""), "floor1": floor,
                    "ci": "".join(c.get("color_identity", [])) or "C", "mv": c.get("cmc"),
                    "usd": (c.get("prices") or {}).get("usd"), "legal": legal,
                    "type": c.get("type_line"), "sentence": sent,
                })
    rows.sort(key=lambda r: (r["scope"], r["name"]))
    if "--json" in sys.argv:
        out = sys.argv[sys.argv.index("--json") + 1]
        Path(out).write_text(json.dumps(rows, indent=1))
    for r in rows:
        print(f"{r['scope']:<14} {'F1' if r['floor1'] else 'F0'} {r['kind']:<7} {r['name'][:38]:<38} {r['ci']:<5} ${r['usd']}  | {r['sentence'][:170]}")
    print(len(rows), "rows,", len({r['name'] for r in rows}), "cards", file=sys.stderr)


if __name__ == "__main__":
    main()
