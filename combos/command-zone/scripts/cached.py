"""Print the Spellbook combos already fetched by sbpairs.py (cached, no new requests unless missing) for given cards.

usage: python3 -I cached.py "Card" ["Card" ...]
"""
import sys
sys.path.insert(0, __file__.rsplit('/', 3)[0] + "/commanders/scripts")
import sb
for name in sys.argv[1:]:
    d = sb.get("variants/", {"q": f'card:"{name}"', "limit": 100})
    print(f"=== {name}: {len(d['results'])}{'+' if d.get('next') else ''}")
    for v in d["results"]:
        names = [u["card"]["name"] for u in v["uses"]]
        req = [r["template"]["name"] for r in v.get("requires", [])]
        prod = [p["feature"]["name"] for p in v["produces"]][:3]
        print(f"- {v['id']} [pop {v.get('popularity')}] {' + '.join(names)}" + (f" | REQ {'; '.join(req)}" if req else "") + f" -> {', '.join(prod)}")
