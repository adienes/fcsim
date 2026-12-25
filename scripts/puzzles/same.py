"""Holds each retold position against the published text: cards that only one of the two has, life
totals, and what Neon says it changed. What is otherwise than printed is then written into columns/changed.json by hand."""
import json, re, unicodedata
from collections import Counter

from common import DATA, rows as read
from fcsim.cards import CardDatabase

H = DATA / "columns"
plain = lambda s: re.sub(r"[^a-z0-9 ]", "", unicodedata.normalize("NFKD", s.replace("’", "'").replace("-", " ").replace("'", "")).encode("ascii", "ignore").decode().lower())
BASIC = {"plains", "island", "swamp", "mountain", "forest"}
names = {plain(f.name): f.name for c in CardDatabase().all_cards() for f in c.faces}
told = json.loads((H / "columns.json").read_text())
proved = {r["key"]: r for r in read("tested.jsonl") if r["by"] == "column"}
for out in sorted(H.glob("*-[0-9][0-9].json")):
    said, key = json.loads(out.read_text()), out.stem
    if not said.get("won"):
        print(f"{key}: not won. {str(said.get('problem'))[:200]}")
        continue
    d = proved[said["key"]]["design"]
    text = " " + plain(told[key]["puzzle"].replace("\n", " ")) + " "
    cards = Counter(plain(c.split("|")[0]) for side in (d["me"], *(d["them"] if isinstance(d["them"], list) else [d["them"]])) for z in ("battlefield", "hand", "graveyard", "library", "exile") for c in side.get(z) or [] if not c.lower().startswith("t:"))
    extra = [c for c in cards if c not in BASIC and c not in text and c.rstrip("s") not in text]
    rest = text
    for c in sorted(cards, key=len, reverse=True):
        rest = rest.replace(c, " # ")
    lost = [n for p, n in names.items() if len(p) > 6 and " " in p and f" {p} " in rest]
    print(f"{key}: life {d['me'].get('life')}/{[t.get('life') for t in (d['them'] if isinstance(d['them'], list) else [d['them']])]} turns={d.get('turns', 1)}", "| not in the text:", extra, "| missing:", lost, "| changed:", str(said.get("changed"))[:160])
