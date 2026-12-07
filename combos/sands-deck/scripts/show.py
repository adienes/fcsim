"""Compact card view with rulings, read straight from the pinned Scryfall data (no uv per card).

usage: python3 -I show.py "Name" ["Name" ...] [--norulings]
"""
import gzip, json, sys

ROOT = "/Users/andy/Documents/code/fcsim"
names = [a for a in sys.argv[1:] if not a.startswith("--")]
want = {n.lower(): n for n in names}
cards = {}
for line in gzip.open(f"{ROOT}/data/scryfall/oracle-cards.jsonl.gz", "rt"):
    c = json.loads(line)
    if c.get("layout") in ("art_series", "token", "double_faced_token", "emblem"):
        continue
    n = c["name"].lower()
    front = n.split(" // ")[0]
    for key in (n, front):
        if key in want and key not in cards:
            cards[key] = c
rul = {}
if "--norulings" not in sys.argv:
    ids = {c["oracle_id"] for c in cards.values()}
    for line in gzip.open(f"{ROOT}/data/scryfall/rulings.jsonl.gz", "rt"):
        r = json.loads(line)
        if r["oracle_id"] in ids:
            rul.setdefault(r["oracle_id"], []).append(r)
for n in names:
    c = cards.get(n.lower())
    if not c:
        print(f"## {n}: NOT FOUND\n")
        continue
    gc = c.get("game_changer")
    price = (c.get("prices") or {}).get("usd")
    print(f"## {c['name']}  {c.get('mana_cost', '')}  ci={''.join(c.get('color_identity', []))}  "
          f"${price}  edhrec={c.get('edhrec_rank')}  GC={gc}  commander={c.get('legalities', {}).get('commander')}")
    faces = c.get("card_faces") or [c]
    for f in faces:
        print(f"  [{f['name']}] {f.get('mana_cost', '')} — {f.get('type_line')} "
              f"{f.get('power') or ''}/{f.get('toughness') or ''}")
        for line in (f.get("oracle_text") or "").split("\n"):
            print("     " + line)
    for r in rul.get(c["oracle_id"], []):
        print(f"   R {r['published_at']}: {r['comment']}")
    print()
