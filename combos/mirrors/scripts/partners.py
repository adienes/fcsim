"""For each self-watcher, list its known Spellbook combos with the partner pieces' text.

usage: python3 -I partners.py [--key NAME] [--top N] > out.txt
Reads scratchpad/mir_cardloops.jsonl (sb_cardloops.py) and the local card data.
"""
import json, re, sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from cards import load, abilities  # noqa: E402
from mirror import sbcounts  # noqa: E402

SRC = Path("data/spellbook/mir_cardloops.jsonl")


def main():
    args = sys.argv[1:]
    top = int(args[args.index("--top") + 1]) if "--top" in args else 15
    only = args[args.index("--key") + 1] if "--key" in args else None
    cards = load()
    by = {}
    for c in cards:
        by[c["name"]] = c
        for nm in c["name"].split(" // "):
            by.setdefault(nm, c)
    sb = sbcounts()
    rows = defaultdict(list)
    for l in SRC.open():
        r = json.loads(l)
        if r.get("id"):
            rows[r["key"]].append(r)
    for key, rs in rows.items():
        if only and key != only:
            continue
        print(f"######## {key} (sb {sb.get(key, '?')}): {len(rs)} fetched")
        kc = by.get(key)
        if kc:
            print("   KEY:", kc["_text"].replace("\n", " | ")[:500])
        seen = set()
        partners_text = {}
        for r in sorted(rs, key=lambda r: -(r.get("popularity") or 0)):
            others = tuple(sorted(x for x in r["cards"] if x != key))
            if others in seen:
                continue
            seen.add(others)
            if len(seen) > top:
                break
            print(f"  {r['id']} pop={r.get('popularity')} [{r.get('identity')}] + " +
                  " + ".join(f"{o} ({sb.get(o, sb.get(o.split(' // ')[0], 0))})" for o in others) +
                  (f" REQ {r['requires']}" if r["requires"] else "") + f" -> {r['produces'][:4]}")
            for o in others:
                partners_text[o] = by.get(o) or by.get(o.split(" // ")[0])
        for o, c in partners_text.items():
            if c:
                print(f"     ~ {o}: {c['_text'].replace(chr(10), ' | ')[:260]}")


if __name__ == "__main__":
    main()
