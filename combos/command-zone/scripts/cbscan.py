"""Cached Spellbook combos of each Choose-a-Background commander that a Background could finish.

Lists combos of at most MAXN cards (the commander counted) whose results include death, LTB,
sacrifice, ETB, token or mana loops, so a Background payoff (Agent of the Iron Throne, Street
Urchin, Clan Crafter, Candlekeep Sage) might turn them into a win from the command zone.
usage: python3 -I cbscan.py [MAXN]
"""
import sys
sys.path.insert(0, __file__.rsplit('/', 1)[0])
sys.path.insert(0, __file__.rsplit('/', 3)[0] + "/commanders/scripts")
import sb
from pairs import load

MAXN = int(sys.argv[1]) if len(sys.argv) > 1 else 2
KEYS = ("death", "LTB", "sacrifice", "ETB", "tokens", "mana")
cards = load()
for c in sorted((c for c in cards if "CB" in c["groups"]), key=lambda c: c["name"]):
    d = sb.get("variants/", {"q": f'card:"{c["name"]}"', "limit": 100})
    for v in d["results"]:
        names = [u["card"]["name"] for u in v["uses"]]
        n = len(names) + len(v.get("requires", []))
        if n > MAXN:
            continue
        prod = [p["feature"]["name"] for p in v["produces"]]
        if not any(k in p for p in prod for k in KEYS):
            continue
        print(f"{c['name']} [{c['ci']}] {v['id']} pop {v.get('popularity')} id={v['identity']}: "
              f"{' + '.join(names)} | REQ {[r['template']['name'] for r in v.get('requires', [])]} -> {', '.join(prod[:5])}"
              + (" (more)" if d.get("next") else ""))
