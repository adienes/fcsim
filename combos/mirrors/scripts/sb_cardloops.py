"""Fetch each named card's Spellbook combos (most popular first) for the mirror search.

usage: python3 -I sb_cardloops.py [--max N] NAME ...   (or names one per line on stdin with -)
Appends {key, id, popularity, identity, cards, requires, produces, prereq, steps} rows to
scratchpad/mir_cardloops.jsonl; names already fetched are skipped. One request at a time, 3 s
apart, via sb.get (cached, 60 s wait on HTTP 429).
"""
import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sb import get  # noqa: E402

OUT = Path("/private/tmp/claude-501/s/956531501500/scratchpad/mir_cardloops.jsonl")


def main():
    args = sys.argv[1:]
    maxn = 100
    if "--max" in args:
        i = args.index("--max"); maxn = int(args[i + 1]); del args[i:i + 2]
    if args == ["-"]:
        args = [l.strip() for l in sys.stdin if l.strip()]
    done = set()
    if OUT.exists():
        done = {json.loads(l)["key"] for l in OUT.open()}
    with OUT.open("a") as f:
        for name in args:
            if name in done:
                continue
            off, n = 0, 0
            while off < maxn:
                d = get("variants/", {"q": f'card="{name}"', "limit": 100, "offset": off,
                                      "ordering": "-popularity", "count": "true"})
                for v in d.get("results", []):
                    n += 1
                    f.write(json.dumps({
                        "key": name, "id": v["id"], "popularity": v.get("popularity"),
                        "identity": v.get("identity"),
                        "cards": [u["card"]["name"] for u in v["uses"]],
                        "requires": [t["template"]["name"] for t in v.get("requires", [])],
                        "produces": [x["feature"]["name"] for x in v["produces"]],
                        "prereq": (v.get("easyPrerequisites") or "") + " | " + (v.get("notablePrerequisites") or ""),
                        "steps": v.get("description") or "",
                    }) + "\n")
                if n == 0:
                    f.write(json.dumps({"key": name, "id": None, "cards": [], "requires": [], "produces": []}) + "\n")
                print(f"{name}: {n} of {d.get('count')}", file=sys.stderr, flush=True)
                if not d.get("next"):
                    break
                off += 100


if __name__ == "__main__":
    main()
