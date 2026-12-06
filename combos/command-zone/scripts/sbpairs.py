"""For every card that can be half of a legal commander pair, fetch its Spellbook combos (one request per card,
spaced, cached via combos/commanders/scripts/sb.py) and list combos that contain two cards which are legal together
as commanders. Also writes each card's count of combos seen (capped at the page size).

usage: python3 -I sbpairs.py [--limit 100]
"""
import sys, json, time
sys.path.insert(0, __file__.rsplit('/', 1)[0])
sys.path.insert(0, __file__.rsplit('/', 3)[0] + "/commanders/scripts")
from pairs import load, legal
import sb

limit = 100
cards = load()
by = {c["name"]: c for c in cards}
seen = {}
hits = {}
for i, c in enumerate(sorted(cards, key=lambda c: c["name"])):
    time.sleep(0.6)  # keeps requests about 3 s apart on top of sb.py's 2.5 s
    d = sb.get("variants/", {"q": f'card:"{c["name"]}"', "limit": limit})
    res = d.get("results", [])
    seen[c["name"]] = (len(res), bool(d.get("next")))
    for v in res:
        names = [u["card"]["name"] for u in v["uses"]]
        cz = [n for n in names if n in by]
        for a in cz:
            for b in cz:
                if a < b and legal(by[a], by[b]):
                    hits[v["id"]] = (v.get("popularity"), names, [r["template"]["name"] for r in v.get("requires", [])],
                                     [p["feature"]["name"] for p in v["produces"]][:4])
    print(f"{i+1}/{len(cards)} {c['name']}: {len(res)}{'+' if d.get('next') else ''}", file=sys.stderr, flush=True)
json.dump({"seen": seen, "hits": hits}, open("/private/tmp/claude-501/s/956531501500/scratchpad/sbpairs.json", "w"), indent=1)
for k, (pop, names, req, prod) in sorted(hits.items(), key=lambda x: -(x[1][0] or 0)):
    print(f"{k} [pop {pop}] {' + '.join(names)} | REQ {'; '.join(req)} | -> {', '.join(prod)}")
