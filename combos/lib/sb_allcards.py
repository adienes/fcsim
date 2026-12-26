"""Page through Spellbook's cards endpoint ordered by variant count, down to a floor.

usage: python3 -I sb_allcards.py [--floor N] [--out PATH]

Writes one JSON object per card ({name, variantCount, identity, gameChanger, features}) to
--out (default: data/spellbook/sb_allcards.jsonl). Cards absent from the file have fewer than --floor
combos. 100 cards a request, one request at a time, 3 s apart, 60 s wait on HTTP 429.
"""
import json, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "data/spellbook/sb_allcards.jsonl"
BASE = "https://backend.commanderspellbook.com/cards/"


def fetch(offset):
    params = {"ordering": "-variant_count,name", "limit": 100, "offset": offset}
    url = BASE + "?" + urllib.parse.urlencode(params)
    for _ in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print("  429, waiting 60 s", file=sys.stderr)
            time.sleep(60)
    raise SystemExit("rate limited too long")


def main():
    floor = 1
    out = OUT
    if "--floor" in sys.argv:
        floor = int(sys.argv[sys.argv.index("--floor") + 1])
    if "--out" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--out") + 1])
    out.parent.mkdir(parents=True, exist_ok=True)
    offset, n = 0, 0
    with out.open("w") as f:
        while True:
            d = fetch(offset)
            rows = d.get("results", [])
            if not rows:
                break
            low = None
            for c in rows:
                low = c["variantCount"]
                if low < floor:
                    break
                feats = []
                for x in c.get("features", []):
                    ft = x.get("feature")
                    feats.append(ft["name"] if isinstance(ft, dict) else str(x))
                f.write(json.dumps({"name": c["name"], "variantCount": c["variantCount"],
                                    "identity": c.get("identity"), "gameChanger": c.get("gameChanger"),
                                    "features": feats}) + "\n")
                n += 1
            print(f"offset {offset}: {n} cards, last count {low}", file=sys.stderr, flush=True)
            if low is not None and low < floor:
                break
            offset += 100
            time.sleep(3)
    print(f"wrote {n} cards to {out}")


if __name__ == "__main__":
    main()
