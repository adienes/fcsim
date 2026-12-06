"""Print a card's text, P/T, colour identity, price and rulings from the local data.

usage: python3 -I card.py "Exact Name" ["Another Name" ...]
"""
import gzip, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "data/scryfall"


def main(names):
    want = {n.lower(): n for n in names}
    cards = {}
    for line in gzip.open(ROOT / "oracle-cards.jsonl.gz", "rt"):
        c = json.loads(line)
        if c["name"].lower() in want or c["name"].split(" // ")[0].lower() in want:
            cards[c["oracle_id"]] = c
    rulings = {}
    for line in gzip.open(ROOT / "rulings.jsonl.gz", "rt"):
        r = json.loads(line)
        if r["oracle_id"] in cards:
            rulings.setdefault(r["oracle_id"], []).append(r["comment"])
    for oid, c in cards.items():
        faces = c.get("card_faces") or [c]
        print(f"## {c['name']}  [{''.join(c.get('color_identity', [])) or 'C'}]  {c.get('type_line')}"
              f"  edhrec={c.get('edhrec_rank')} ${(c.get('prices') or {}).get('usd')}"
              f"  GC={c.get('game_changer')} released={c.get('released_at')} cmd={c['legalities'].get('commander')}")
        for f in faces:
            pt = f"{f.get('power')}/{f.get('toughness')}" if f.get("power") is not None else (f"loyalty {f.get('loyalty')}" if f.get("loyalty") else "")
            print(f"  {f.get('name')} {f.get('mana_cost', '')} {pt}")
            print("  " + (f.get("oracle_text") or "").replace("\n", "\n  "))
        for r in rulings.get(oid, []):
            print("  - R:", r)
        print()
    missing = set(want) - {c["name"].lower() for c in cards.values()} - {c["name"].split(" // ")[0].lower() for c in cards.values()}
    for m in missing:
        print("NOT FOUND:", want[m])


if __name__ == "__main__":
    main(sys.argv[1:])
