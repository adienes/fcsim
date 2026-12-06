"""Spellbook's card records: variant count and tagged features, one request per card, 3 s apart,
a minute's wait on HTTP 429.

usage: uv run python combos/token-kinds/scripts/sb_cards.py "Card A" ["Card B" ...]
"""
import json, sys, time, urllib.error, urllib.parse, urllib.request

API = "https://backend.commanderspellbook.com/cards/"


def get(url):
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print("  (429, waiting 60s)", file=sys.stderr)
            time.sleep(60)
    raise SystemExit("rate limited too long")


for name in sys.argv[1:]:
    d = get(API + "?" + urllib.parse.urlencode({"q": name}))
    hits = [c for c in d.get("results", []) if c["name"].lower() == name.lower()] or d.get("results", [])[:1]
    if not hits:
        print(f"{name}: NOT IN SPELLBOOK")
    for c in hits:
        feats = []
        for f in c.get("features", []):
            ff = f.get("feature")
            feats.append(ff["name"] if isinstance(ff, dict) else str(f))
        print(f"{c['name']} [id {c['id']}]: {c.get('variantCount')} variants; features: {feats}")
    time.sleep(3)
