"""Page through Spellbook combos whose prerequisites match a query, for the ambush search.

usage:
  python3 -I pre_scan.py count '<query>' ...         count of combos per query
  python3 -I pre_scan.py fetch [--max N] '<query>' ...
      every combo matching each query (up to N, default 600, most popular first), appended to
      data/spellbook/amb_pre.jsonl as {query, id, popularity, identity, cards, requires, produces,
      prereq, steps}. Already-fetched (query, id) pairs are skipped.
  python3 -I pre_scan.py show [--rx REGEX] [--min-pop N]
      the fetched rows whose prerequisites match REGEX (default: an opponent acting)

Spellbook's prerequisite search takes single words (prerequisites:casts); quoted phrases return
nothing, so combine words: 'prerequisites:opponent prerequisites:casts'. Requests go through sb.get
(cached, 3 s apart, 60 s wait on 429).
"""
import json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from sb import get  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "data/spellbook/amb_pre.jsonl"
OPP_ACT = (r"opponent[^.|]{0,40}(casts?|attacks?|draws?|plays?|activates?|gains?|loses?|controls? a creature that"
           r"|sacrifices?|discards?|searches|taps?)|an opponent's turn|each opponent's|goad|attacks? you|"
           r"is attacked|defending player")


def count(qs):
    for q in qs:
        d = get("variants/", {"q": q, "limit": 1, "count": "true"})
        print(f"{d.get('count')}\t{q}")


def fetch(qs, maxn):
    seen = set()
    if OUT.exists():
        for line in OUT.open():
            x = json.loads(line)
            seen.add((x["query"], x["id"]))
    with OUT.open("a") as f:
        for q in qs:
            off, n = 0, 0
            while off < maxn:
                d = get("variants/", {"q": q, "limit": 100, "offset": off, "ordering": "-popularity",
                                      "count": "true"})
                rows = d.get("results", [])
                for v in rows:
                    n += 1
                    if (q, v["id"]) in seen:
                        continue
                    seen.add((q, v["id"]))
                    f.write(json.dumps({
                        "query": q, "id": v["id"], "popularity": v.get("popularity"),
                        "identity": v.get("identity"),
                        "cards": [u["card"]["name"] for u in v["uses"]],
                        "requires": [t["template"]["name"] for t in v.get("requires", [])],
                        "produces": [x["feature"]["name"] for x in v["produces"]],
                        "prereq": (v.get("easyPrerequisites") or "") + " | " + (v.get("notablePrerequisites") or ""),
                        "steps": v.get("description") or "",
                    }) + "\n")
                print(f"{q}: {n} of {d.get('count')}", file=sys.stderr, flush=True)
                if not d.get("next") or not rows:
                    break
                off += 100


def show(rx, minpop):
    r = re.compile(rx, re.I)
    seen = set()
    for line in OUT.open():
        x = json.loads(line)
        if x["id"] in seen or (x["popularity"] or 0) < minpop:
            continue
        m = r.search(x["prereq"])
        if not m:
            continue
        seen.add(x["id"])
        pre = x["prereq"].replace("\n", " ")
        print(f"- {x['id']} [pop {x['popularity']}] [{x['identity']}] {' + '.join(x['cards'])}"
              + (f" | REQ {'; '.join(x['requires'])}" if x["requires"] else "")
              + f"\n    PRE: {pre[:400]}\n    -> {', '.join(x['produces'][:5])}")
    print(len(seen), "combos", file=sys.stderr)


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    maxn, rx, minpop = 600, OPP_ACT, 0
    if "--max" in args:
        i = args.index("--max"); maxn = int(args[i + 1]); del args[i:i + 2]
    if "--rx" in args:
        i = args.index("--rx"); rx = args[i + 1]; del args[i:i + 2]
    if "--min-pop" in args:
        i = args.index("--min-pop"); minpop = int(args[i + 1]); del args[i:i + 2]
    if mode == "count":
        count(args)
    elif mode == "fetch":
        fetch(args, maxn)
    elif mode == "show":
        show(rx, minpop)


if __name__ == "__main__":
    main()
