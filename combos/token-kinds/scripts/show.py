"""Print name, cost, type, identity, price, EDHREC rank, Game Changer flag and oracle text for each named card,
read through `fcsim cards show` (the repo's own lookup).

usage: uv run python combos/token-kinds/scripts/show.py "Name" ["Name" ...]
"""
import json, subprocess, sys

for n in sys.argv[1:]:
    r = subprocess.run(["uv", "run", "fcsim", "cards", "show", n], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except Exception:
        print(f"## {n}: NOT FOUND {r.stdout[:200]} {r.stderr[:200]}")
        continue
    print(f"## {d['name']} {d.get('mana_cost')} mv{d.get('mana_value')} [{''.join(d.get('color_identity', []))}] "
          f"{d.get('type_line')} ${d.get('price_usd')} edh{d.get('edhrec_rank')}{' GAME CHANGER' if d.get('game_changer') else ''} {d.get('legality')}")
    for f in d.get("faces", []):
        if len(d.get("faces", [])) > 1:
            print(f"   [{f.get('name')}] {f.get('mana_cost')} {f.get('type_line')}")
        print("   " + (f.get("oracle_text") or "").replace("\n", "\n   "))
        if f.get("power"):
            print(f"   {f.get('power')}/{f.get('toughness')}")
