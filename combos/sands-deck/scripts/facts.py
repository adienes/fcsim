"""One line per card: cost, colour identity, type, price, Game Changer flag, Commander legality.

usage: python3 -I facts.py "Name" ["Name" ...] [--text]
"""
import gzip, json, sys

ROOT = "/Users/andy/Documents/code/fcsim"
names = [a for a in sys.argv[1:] if not a.startswith("--")]
want = {n.lower() for n in names}
found = {}
for line in gzip.open(f"{ROOT}/data/scryfall/oracle-cards.jsonl.gz", "rt"):
    c = json.loads(line)
    if c.get("layout") in ("art_series", "token", "double_faced_token", "emblem"):
        continue
    n = c["name"].lower()
    for key in (n, n.split(" // ")[0]):
        if key in want and key not in found:
            found[key] = c
for n in names:
    c = found.get(n.lower())
    if not c:
        print(f"{n}: NOT FOUND")
        continue
    faces = c.get("card_faces") or [c]
    cost = c.get("mana_cost") or faces[0].get("mana_cost", "")
    ci = "".join(c.get("color_identity", [])) or "C"
    price = (c.get("prices") or {}).get("usd")
    gc = "GC" if c.get("game_changer") else "-"
    legal = c.get("legalities", {}).get("commander")
    print(f"{c['name']} | {cost} | mv {c.get('cmc')} | {ci} | {faces[0].get('type_line')} | ${price} | {gc} | {legal}")
    if "--text" in sys.argv:
        for f in faces:
            print("    " + (f.get("oracle_text") or "").replace("\n", " / "))
