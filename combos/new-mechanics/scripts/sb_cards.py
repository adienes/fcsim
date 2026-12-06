"""Look up cards on Commander Spellbook: how many combo variants each is in, and its tagged features.

usage: python3 sb_cards.py "Card A" "Card B" ...   (one request per card, sequential)
"""
import json, sys, time, urllib.error, urllib.parse, urllib.request


def get(url):
    """GET with backoff on HTTP 429 (the API is shared with other sessions)."""
    for wait in (20, 40, 80, 160):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print(f"  (429, waiting {wait}s)", file=sys.stderr)
            time.sleep(wait)
    raise SystemExit("rate limited too long")

API = "https://backend.commanderspellbook.com/cards/"


def main():
    for name in sys.argv[1:]:
        url = API + "?" + urllib.parse.urlencode({"q": name})
        d = get(url)
        hits = [c for c in d.get("results", []) if c["name"].lower().startswith(name.lower())]
        if not hits:
            print(f"{name}: NOT IN SPELLBOOK")
        for c in hits[:1]:
            feats = [f["feature"]["name"] if isinstance(f.get("feature"), dict) else str(f) for f in c.get("features", [])]
            print(f"{c['name']} [id {c['id']}]: {c['variantCount']} variants; features: {feats}")
        time.sleep(4)


if __name__ == "__main__":
    main()
