"""Static effects that grant a quoted activated ability to a class of permanents, with the ability's cost.

usage: uv run python combos/cost-reducers/scripts/grants.py [--max-generic N] [--allow-tap]
Lists "<class> you control have/has "<cost>: <effect>"" and "Equipped/Enchanted creature has ..." where
the cost's mana is generic only and at most N (default 3). These widen a reducer's scope: a reducer
for artifact tokens applies to every ability a token gains.
"""
import gzip, json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
a = sys.argv
maxg = int(a[a.index("--max-generic") + 1]) if "--max-generic" in a else 3
rx = re.compile(r'([A-Z][^.\n"]*?\b(?:have|has|gains?|get)\b[^"\n]*?)"([^"]+)"')
for l in gzip.open(ROOT / "data/scryfall/oracle-cards.jsonl.gz", "rt"):
    c = json.loads(l)
    if c.get("legalities", {}).get("commander") != "legal":
        continue
    t = c.get("oracle_text") or " // ".join((f.get("oracle_text") or "") for f in c.get("card_faces", []))
    for m in rx.finditer(t):
        who, q = m.group(1), m.group(2)
        for ab in re.finditer(r'^((?:\{[^}]+\}|[^:{]){0,60}?):\s(.+)$', q):
            cost = ab.group(1)
            syms = re.findall(r'\{([^}]+)\}', cost)
            if not syms:
                continue
            if any(s in ("T", "Q") for s in syms) and "--allow-tap" not in a:
                continue
            if any(not s.isdigit() and s not in ("X", "T", "Q") for s in syms):
                continue
            g = sum(int(s) for s in syms if s.isdigit())
            if g > maxg or (g == 0 and "X" not in syms):
                continue
            print(f"{c['name'][:34]:<34} [{''.join(c['color_identity']) or 'C'}] {who.strip()[-60:]:<60} | {cost} : {ab.group(2)[:100]}")
