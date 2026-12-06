"""Query Commander Spellbook's variants API, one request at a time.

usage: python3 spellbook.py 'card:"A" card:"B"' ['card:"C"' ...]   # one query per argument
       python3 spellbook.py --full 'card:"A"'                        # also print requires/produces in full
Prints, per variant: id, cards, templates required, first features produced.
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

API = "https://backend.commanderspellbook.com/variants/"


def fetch(q):
    out, url = [], API + "?" + urllib.parse.urlencode({"q": q})
    pages = 0
    while url and pages < 5:
        d = get(url)
        out += d.get("results", [])
        url = d.get("next")
        pages += 1
        time.sleep(3)
    return out, url


def main():
    full = "--full" in sys.argv
    for q in [a for a in sys.argv[1:] if a != "--full"]:
        res, more = fetch(q)
        print(f"=== {q}: {len(res)} variants{' (more pages not fetched)' if more else ''}")
        for v in res:
            cards = [u["card"]["name"].split(" // ")[0] for u in v["uses"]]
            req = [r["template"]["name"] for r in v.get("requires", [])]
            prod = [p["feature"]["name"] for p in v["produces"]]
            print(f"  {v['id']}: {' + '.join(cards)}" + (f"  REQ {req}" if req else "") + f"  -> {prod if full else prod[:4]}")
            if full:
                print("     steps:", (v.get("description") or "").replace("\n", " | ")[:1200])
        time.sleep(4)


if __name__ == "__main__":
    main()
