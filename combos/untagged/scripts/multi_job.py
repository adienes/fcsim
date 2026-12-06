"""Cards whose text matches two or more feature jobs in untagged.py's FEATURES, missing at least one tag.

usage: python3 -I multi_job.py [--max-vc N] [--min-jobs K] [--skip REGEX]

Such a card can stand in for two pieces of a known combo that needs both features. Prints each card
with the jobs it matches, marking the ones Spellbook tags it with (+) and the ones it lacks (-).
--skip drops broad features (by regex on the feature name) before counting.
"""
import json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import untagged as U  # noqa: E402


def main():
    a = sys.argv
    maxvc = int(a[a.index("--max-vc") + 1]) if "--max-vc" in a else 10**9
    k = int(a[a.index("--min-jobs") + 1]) if "--min-jobs" in a else 2
    skip = re.compile(a[a.index("--skip") + 1], re.I) if "--skip" in a else None
    sb = {}
    for l in (U.S / "sb_allcards.jsonl").open():
        d = json.loads(l)
        sb[d["name"]] = d
    feats = {f: v for f, v in U.FEATURES.items() if not (skip and skip.search(f))}
    comp = {f: (re.compile(rx, re.I | re.S), typ, re.compile(neg, re.I | re.S) if neg else None)
            for f, (rx, typ, neg) in feats.items()}
    rows = []
    for c in U.load_cards():
        t, tl = U.text(c), U.type_line(c)
        hit = []
        for f, (pat, typ, npat) in comp.items():
            if typ and not re.search(typ, tl, re.I):
                continue
            if pat.search(t) and not (npat and npat.search(t)):
                hit.append(f)
        # collapse broad/narrow duplicates of one feature
        base = {re.sub(r" \((?:broad|paragraph|free outlet)\)$", "", f) for f in hit}
        if len(base) < k:
            continue
        d = sb.get(c["name"])
        tags = set(d["features"]) if d else set()
        vc = d["variantCount"] if d else 0
        if vc > maxvc or all(b in tags for b in base):
            continue
        rows.append((c.get("edhrec_rank") or 99999, c, vc, base, tags, t))
    rows.sort(key=lambda r: r[0])
    for rank, c, vc, base, tags, t in rows:
        marks = "; ".join(("+" if b in tags else "-") + b for b in sorted(base))
        print(f"{rank:>6} {c['name']} [{''.join(c.get('color_identity', []))} {c.get('mana_cost') or ''} vc={vc} "
              f"${(c.get('prices') or {}).get('usd')}] {marks}\n        :: {t.replace(chr(10), ' / ')[:400]}")
    print(f"({len(rows)} cards)")


if __name__ == "__main__":
    main()
