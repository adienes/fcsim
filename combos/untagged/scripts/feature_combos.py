"""The combos a Spellbook feature generates, found from its carriers' variant lists.

usage: python3 -I feature_combos.py 'Feature name' [--carriers N] [--limit N] [--min-shared K] [--show N]

Spellbook generates a combo's variants from feature tags, so a combo needing feature F has variants
with several different F-carriers, all sharing the combo id in the variant's `of` field. This takes
the N carriers with the most variants (from role-swaps' sb_allcards.jsonl), fetches each one's most
popular variants (`card:"X"`, ordering -popularity, via sb.py's cached and spaced client), and prints
the combo ids that appear for at least K carriers: the other cards, templates required, results,
best popularity and how many variants the combo has.
"""
import json, sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sb  # noqa: E402

S = Path("/private/tmp/claude-501/s/956531501500/scratchpad")


def arg(name, default, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def main():
    feat = sys.argv[1]
    n, limit = arg("--carriers", 4, int), arg("--limit", 100, int)
    k, show = arg("--min-shared", 2, int), arg("--show", 25, int)
    carriers = [json.loads(l) for l in (S / "sb_allcards.jsonl").open()]
    carriers = [c for c in carriers if feat in c["features"]]
    carriers.sort(key=lambda c: -c["variantCount"])
    names = {c["name"] for c in carriers}
    combos = defaultdict(lambda: {"carriers": set(), "pop": 0, "ex": None, "vc": 0})
    for c in carriers[:n]:
        d = sb.get("variants/", {"q": f'card:"{c["name"]}"', "limit": limit, "ordering": "-popularity"})
        for v in d["results"]:
            cards = [u["card"]["name"] for u in v["uses"]]
            for o in v["of"]:
                e = combos[o["id"]]
                e["carriers"].add(c["name"])
                e["vc"] = max(e["vc"], v.get("variantCount") or 0)
                if (v.get("popularity") or 0) >= e["pop"]:
                    e["pop"] = v.get("popularity") or 0
                    e["ex"] = (cards, [r["template"]["name"] for r in v.get("requires", [])],
                               [p["feature"]["name"] for p in v["produces"]][:4], v["id"], v.get("identity"))
    rows = [(e["pop"], cid, e) for cid, e in combos.items() if len(e["carriers"]) >= k]
    rows.sort(key=lambda r: -r[0])
    print(f"=== {feat}: {len(carriers)} carriers; top {n}: {', '.join(c['name'] for c in carriers[:n])}")
    print(f"    {len(rows)} combos shared by >= {k} of them")
    for pop, cid, e in rows[:show]:
        cards, reqs, prods, vid, ident = e["ex"]
        others = [x for x in cards if x not in names]
        print(f"- combo {cid} (variants {e['vc']}, best pop {pop}, via {len(e['carriers'])}): F + {' + '.join(others) or '-'}"
              + (f" | REQ {'; '.join(reqs)}" if reqs else "") + f" | -> {', '.join(prods)}  [e.g. {vid} {ident}]")


if __name__ == "__main__":
    main()
