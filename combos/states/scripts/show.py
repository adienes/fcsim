"""Compact card view with rulings: python3 -I show.py "Name" ["Name" ...]
Uses `uv run fcsim cards show` for the card and data/scryfall/rulings.jsonl.gz for rulings."""
import gzip, json, subprocess, sys
ROOT = "/Users/andy/Documents/code/fcsim"
rul = {}
for l in gzip.open(f"{ROOT}/data/scryfall/rulings.jsonl.gz", "rt"):
    r = json.loads(l)
    rul.setdefault(r["oracle_id"], []).append(r)
for n in sys.argv[1:]:
    out = subprocess.run(["uv", "run", "fcsim", "cards", "show", n], capture_output=True, text=True, cwd=ROOT).stdout
    try:
        d = json.loads(out)
    except Exception:
        print(out[:2000]); continue
    print(f"## {d['name']}  {d.get('mana_cost')}  ci={''.join(d.get('color_identity', []))}  ${d.get('price_usd')}  edhrec={d.get('edhrec_rank')}  GC={d.get('game_changer')}  legal={d.get('legality')}")
    for f in d.get("faces", []):
        print(f"  [{f['name']}] {f.get('mana_cost')} — {f['type_line']} {f.get('power') or ''}/{f.get('toughness') or ''}")
        for line in (f.get("oracle_text") or "").split("\n"):
            print("     " + line)
    if "--norulings" not in sys.argv:
        for r in rul.get(d["oracle_id"], []):
            print(f"   R {r['published_at']}: {r['comment']}")
    print()
