"""Fetch Spellbook's most popular combos for a query, compactly, one page at a time.

usage: python3 -I sb_top.py '<variants query>' [--pages N] [--out PATH]
  e.g. python3 -I sb_top.py 'cards<=3 legal:commander' --pages 6

Writes one JSON object per combo ({id, popularity, identity, cards, requires, produces}) to --out
(default: scratchpad/sb_top.jsonl). 100 combos a request, 3 s apart, 60 s wait on HTTP 429.
"""
import json, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

OUT = Path("/private/tmp/claude-501/s/956531501500/scratchpad/sb_top.jsonl")
BASE = "https://backend.commanderspellbook.com/variants/"


def fetch(q, offset):
    params = {"q": q, "ordering": "-popularity", "limit": 100, "offset": offset}
    url = BASE + "?" + urllib.parse.urlencode(params)
    for _ in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print("  429, waiting 60 s", file=sys.stderr)
            time.sleep(60)
    raise SystemExit("rate limited too long")


def main():
    q = sys.argv[1]
    pages = int(sys.argv[sys.argv.index("--pages") + 1]) if "--pages" in sys.argv else 5
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else OUT
    n = 0
    with out.open("w") as f:
        for p in range(pages):
            d = fetch(q, p * 100)
            for v in d.get("results", []):
                f.write(json.dumps({
                    "id": v["id"], "popularity": v.get("popularity"), "identity": v.get("identity"),
                    "cards": [u["card"]["name"] for u in v["uses"]],
                    "requires": [r["template"]["name"] for r in v.get("requires", [])],
                    "produces": [x["feature"]["name"] for x in v["produces"]],
                    "prereq": (v.get("easyPrerequisites") or "") + " | " + (v.get("notablePrerequisites") or ""),
                    "steps": v.get("description") or "",
                }) + "\n")
                n += 1
            print(f"page {p}: {n} combos", file=sys.stderr, flush=True)
            if not d.get("next"):
                break
            time.sleep(3)
    print(f"wrote {n} combos to {out}")


if __name__ == "__main__":
    main()
