"""Per-feature statistics from Spellbook's cards and features endpoints.

usage: python3 -I feature_stats.py [--min-cards N] [--max-cards N] [--grep REGEX] [--status S,S] [--top N]

Reads the scratchpad outputs of mirrors' sb_features.py (mir_sb_features.jsonl: every feature) and
role-swaps' sb_allcards.py (sb_allcards.jsonl: every card with >=1 combo and its features), plus
role-swaps' sb_top.py (sb_top.jsonl: the 1,000 most popular combos). For each feature it prints the
number of carrier cards, the sum and max of their variant counts, how many of the 1,000 most popular
combos contain a carrier (and their summed popularity), and the top carriers.
"""
import json, re, sys
from collections import defaultdict
from pathlib import Path

S = Path("/private/tmp/claude-501/s/956531501500/scratchpad")


def arg(name, default=None, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def load():
    feats = {}
    for l in (S / "mir_sb_features.jsonl").open():
        d = json.loads(l)
        feats[d["name"]] = d
    cards = [json.loads(l) for l in (S / "sb_allcards.jsonl").open()]
    top = [json.loads(l) for l in (S / "sb_top.jsonl").open()]
    return feats, cards, top


def main():
    feats, cards, top = load()
    carriers = defaultdict(list)
    for c in cards:
        for f in c["features"]:
            carriers[f].append(c)
    bycard = {c["name"]: c for c in cards}
    toppop = defaultdict(lambda: [0, 0, set()])
    for v in top:
        for n in v["cards"]:
            c = bycard.get(n)
            if not c:
                continue
            for f in c["features"]:
                t = toppop[f]
                t[0] += 1
                t[1] += v["popularity"] or 0
                t[2].add(n)
    lo, hi = arg("--min-cards", 1, int), arg("--max-cards", 10**9, int)
    g = arg("--grep")
    st = arg("--status")
    rows = []
    for name, cs in carriers.items():
        if not (lo <= len(cs) <= hi):
            continue
        if g and not re.search(g, name, re.I):
            continue
        status = feats.get(name, {}).get("status", "?")
        if st and status not in st.split(","):
            continue
        vcs = sorted((c["variantCount"] for c in cs), reverse=True)
        tp = toppop.get(name, [0, 0, set()])
        rows.append((tp[1], name, status, len(cs), sum(vcs), vcs[0], tp[0], len(tp[2]),
                     sorted(cs, key=lambda c: -c["variantCount"])[:5]))
    rows.sort(key=lambda r: (-r[0], -r[4]))
    for r in rows[: arg("--top", 10**9, int)]:
        tops = ", ".join(f"{c['name']}({c['variantCount']})" for c in r[8])
        print(f"{r[1]} [{r[2]}] cards={r[3]} sumvc={r[4]} maxvc={r[5]} top1000={r[6]} via {r[7]} carriers pop={r[0]} :: {tops}")
    print(f"({len(rows)} features; {len(carriers)} carried by some card; {len(feats)} in all)")


if __name__ == "__main__":
    main()
