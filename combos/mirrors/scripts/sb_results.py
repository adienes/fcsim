"""Collect Spellbook combos by result, compactly, for the mirror-loop search.

usage:
  python3 -I sb_results.py count 'Near-infinite self-mill' ...      count of combos per result
  python3 -I sb_results.py fetch [--max N] [--extra 'q terms'] 'Result A' 'Result B' ...
      every combo producing each result (up to N per result, default 1000), appended to
      scratchpad/mir_loops.jsonl as {result, id, popularity, identity, cards, requires, produces,
      prereq, steps}. Already-fetched (result, id) pairs are skipped.

One request at a time, 3 s apart (shared stamp file with sb.py), 60 s wait on HTTP 429. Pages are
cached in $SB_CACHE like sb.py.
"""
import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sb import get  # noqa: E402

OUT = Path("/private/tmp/claude-501/s/956531501500/scratchpad/mir_loops.jsonl")


def q_for(result, extra=""):
    return f'result="{result}" {extra}'.strip()


def count(results):
    for r in results:
        d = get("variants/", {"q": q_for(r), "limit": 1, "count": "true"})
        print(f"{d.get('count')}\t{r}")


def fetch(results, maxn=1000, extra=""):
    seen = set()
    if OUT.exists():
        for line in OUT.open():
            x = json.loads(line)
            seen.add((x["result"], x["id"]))
    with OUT.open("a") as f:
        for r in results:
            off, n = 0, 0
            while off < maxn:
                d = get("variants/", {"q": q_for(r, extra), "limit": 100, "offset": off,
                                      "ordering": "-popularity", "count": "true"})
                rows = d.get("results", [])
                for v in rows:
                    n += 1
                    if (r, v["id"]) in seen:
                        continue
                    seen.add((r, v["id"]))
                    f.write(json.dumps({
                        "result": r, "id": v["id"], "popularity": v.get("popularity"),
                        "identity": v.get("identity"),
                        "cards": [u["card"]["name"] for u in v["uses"]],
                        "requires": [t["template"]["name"] for t in v.get("requires", [])],
                        "produces": [x["feature"]["name"] for x in v["produces"]],
                        "prereq": (v.get("easyPrerequisites") or "") + " | " + (v.get("notablePrerequisites") or ""),
                        "steps": v.get("description") or "",
                    }) + "\n")
                print(f"{r}: {n} of {d.get('count')}", file=sys.stderr, flush=True)
                if not d.get("next") or not rows:
                    break
                off += 100


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    maxn, extra = 1000, ""
    if "--max" in args:
        i = args.index("--max"); maxn = int(args[i + 1]); del args[i:i + 2]
    if "--extra" in args:
        i = args.index("--extra"); extra = args[i + 1]; del args[i:i + 2]
    if mode == "count":
        count(args)
    elif mode == "fetch":
        fetch(args, maxn, extra)


if __name__ == "__main__":
    main()
