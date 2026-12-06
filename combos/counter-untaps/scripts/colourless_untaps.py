"""Colourless sources with an untap ability (round 9, item 5): candidates for Abstruse Archaic ("{1}, {T}:
Copy target activated or triggered ability you control from a colorless source"), which needs the copy
to untap Abstruse itself and at least two mana.

Prints each Commander-legal card whose colour (not colour identity) is colourless, with each ability
that untaps something other than "this" alone. Tags: TRIG (triggered: When/Whenever/At), ACT (cost:
effect), STATIC. Group words (all/each/creatures/permanents) are flagged GROUP.

usage: python3 -I combos/counter-untaps/scripts/colourless_untaps.py   (run from the repo root)
"""
import gzip, json, re

DATA = "data/scryfall/oracle-cards.jsonl.gz"

for line in gzip.open(DATA, "rt"):
    c = json.loads(line)
    if c.get("legalities", {}).get("commander") != "legal":
        continue
    cols = c.get("colors")
    if cols is None and c.get("card_faces"):
        cols = c["card_faces"][0].get("colors", [])
    if cols:
        continue
    t = c.get("oracle_text") or "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))
    t = re.sub(r"\([^)]*\)", "", t)
    for para in t.split("\n"):
        p = para.lower()
        if not re.search(r"\buntap (all|each|target|up to|two|another|those|that|it\b)", p):
            continue
        if re.search(r"(doesn't|don't|can't) untap", p) and "untap target" not in p:
            continue
        kind = "TRIG" if re.match(r"(when|whenever|at the beginning)", p) else ("ACT" if ":" in para.split(".")[0] else "STATIC")
        grp = "GROUP" if re.search(r"untap (all|each|those|up to (two|three|four))", p) else ""
        print(f"{kind:6} {grp:5} | {c['name']} | {c.get('mana_cost','')} | {c.get('type_line')} | {para[:200]}")
