"""Page through Spellbook's features endpoint (the names used in `result:` and in card features).

usage: python3 -I sb_features.py [--out PATH]

Writes one JSON object per feature ({id, name, uncountable, status}) to --out
(default: scratchpad/mir_sb_features.jsonl). 100 a request, one request at a time, 3 s apart,
60 s wait on HTTP 429.
"""
import json, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

OUT = Path("/private/tmp/claude-501/s/956531501500/scratchpad/mir_sb_features.jsonl")
BASE = "https://backend.commanderspellbook.com/features/"


def fetch(url):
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
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else OUT
    url = BASE + "?" + urllib.parse.urlencode({"limit": 100, "offset": 0})
    n = 0
    with out.open("w") as f:
        while url:
            d = fetch(url)
            for x in d.get("results", []):
                f.write(json.dumps(x) + "\n")
                n += 1
            print(f"{n} features", file=sys.stderr, flush=True)
            url = d.get("next")
            if not d.get("results"):
                break
            time.sleep(3)
    print(f"wrote {n} features to {out}")


if __name__ == "__main__":
    main()
