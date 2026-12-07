"""Compact card view with rulings, straight from the local Scryfall data (one process, many cards).

usage: python3 -I lich_show.py [--norulings] "Name" ["Name" ...]
"""
import gzip, json, sys
ROOT = "/Users/andy/Documents/code/fcsim"
names = [a for a in sys.argv[1:] if not a.startswith("--")]
want = {n.lower() for n in names}
cards = {}
for l in gzip.open(f"{ROOT}/data/scryfall/oracle-cards.jsonl.gz", "rt"):
    c = json.loads(l)
    if c.get("layout") in ("art_series", "token", "double_faced_token", "emblem", "vanguard", "scheme", "planar"):
        continue
    keys = {c["name"].lower()} | {f["name"].lower() for f in c.get("card_faces", [])}
    for k in keys & want:
        cards[k] = c
rul = {}
if "--norulings" not in sys.argv:
    ids = {c["oracle_id"] for c in cards.values() if "oracle_id" in c}
    for l in gzip.open(f"{ROOT}/data/scryfall/rulings.jsonl.gz", "rt"):
        r = json.loads(l)
        if r["oracle_id"] in ids:
            rul.setdefault(r["oracle_id"], []).append(r)
for n in names:
    c = cards.get(n.lower())
    if not c:
        print(f"## {n}: NOT FOUND\n"); continue
    leg = c.get("legalities", {}).get("commander")
    print(f"## {c['name']}  {c.get('mana_cost','')}  mv={c.get('cmc')}  ci={''.join(c.get('color_identity', []))}  "
          f"${(c.get('prices') or {}).get('usd')}  edhrec={c.get('edhrec_rank')}  GC={c.get('game_changer')}  commander={leg}  set={c.get('set')} {c.get('released_at')}")
    faces = c.get("card_faces") or [c]
    for f in faces:
        print(f"  [{f['name']}] {f.get('mana_cost','')} — {f.get('type_line')} {f.get('power') or ''}/{f.get('toughness') or ''}{(' loyalty '+f['loyalty']) if f.get('loyalty') else ''}")
        for line in (f.get("oracle_text") or "").split("\n"):
            print("     " + line)
    for r in rul.get(c.get("oracle_id"), []):
        print(f"   R {r['published_at']}: {r['comment']}")
    print()
