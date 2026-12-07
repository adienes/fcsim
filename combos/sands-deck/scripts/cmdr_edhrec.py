"""EDHREC deck counts for commanders, one request at a time.

usage:
  python3 -I cmdr_edhrec.py CACHE_DIR "Card Name" ["Card Name" ...]

Fetches json.edhrec.com/pages/commanders/<slug>.json, 2.5 s apart, caching each page in CACHE_DIR
(keep it out of the repo). Prints the deck count EDHREC gives for the commander (card.num_decks)
and its bracket counts. A missing page prints "no page".
"""
import json, re, sys, time, unicodedata, urllib.error, urllib.request
from pathlib import Path


def slug(name):
    name = name.split(" // ")[0]
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = name.lower().replace("'", "").replace(".", "")
    return re.sub(r"[^a-z0-9]+", "-", name).strip("-")


def main():
    cache = Path(sys.argv[1])
    cache.mkdir(parents=True, exist_ok=True)
    last = 0.0
    for name in sys.argv[2:]:
        s = slug(name)
        f = cache / f"edh_{s}.json"
        if not f.exists():
            wait = last + 2.5 - time.time()
            if wait > 0:
                time.sleep(wait)
            last = time.time()
            url = f"https://json.edhrec.com/pages/commanders/{s}.json"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "card-research-script/1.0"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    f.write_bytes(r.read())
            except urllib.error.HTTPError as e:
                print(f"{name} ({s}): no page (HTTP {e.code})")
                continue
            except (urllib.error.URLError, ConnectionError) as e:
                print(f"{name} ({s}): fetch failed ({e}); run again later")
                continue
        try:
            d = json.loads(f.read_text())
            card = d["container"]["json_dict"]["card"]
            print(f"{name} ({s}): {card.get('num_decks')} decks; brackets {d.get('bracket_counts')}")
        except (KeyError, json.JSONDecodeError):
            print(f"{name} ({s}): page without a deck count (maybe a redirect)")


if __name__ == "__main__":
    main()
