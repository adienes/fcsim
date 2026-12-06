"""Known combos one colour away from a gap: every piece inside the gap's colours but one.

usage: python3 one_out.py IDENT FEATURE [CACHE_DIR]
  e.g. python3 one_out.py b "Infinite card draw"

For each colour c not in IDENT, queries Spellbook (one request at a time, 2.5 s apart) for
`ci:IDENT+c result="FEATURE"`, keeps the combos with exactly one piece outside IDENT (colourless
counts as inside), and prints that piece with its oracle text. The piece's job is what the gap's
colours would need a lookalike for; search the local data for one with the colours as a hard limit.
"""
import gzip, json, os, sys, time, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DATA = os.path.join(ROOT, "data", "scryfall", "oracle-cards.jsonl.gz")
API = "https://backend.commanderspellbook.com/variants/"


def get(url):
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
    ident, feat = sys.argv[1].lower(), sys.argv[2]
    cache = sys.argv[3] if len(sys.argv) > 3 else "/private/tmp/claude-501/s/956531501500/scratchpad/oneout"
    os.makedirs(cache, exist_ok=True)
    cards = {}
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            cards[c["name"]] = c
            cards[c["name"].split(" // ")[0]] = c
    inside = set(ident.upper())
    for col in "wubrg":
        if col in ident:
            continue
        q = f'ci:{ident}{col} result="{feat}"'
        fn = os.path.join(cache, urllib.parse.quote(q, safe="") + ".json")
        if os.path.exists(fn):
            d = json.load(open(fn))
        else:
            d = get(API + "?" + urllib.parse.urlencode({"q": q, "ordering": "-popularity", "limit": 100}))
            json.dump(d, open(fn, "w"))
            time.sleep(2.5)
        print(f"\n=== {q}: {len(d.get('results', []))} fetched")
        for v in d.get("results", []):
            if v.get("requires"):
                continue
            names = [u["card"]["name"] for u in v["uses"]]
            out = [n for n in names if not set(cards.get(n, cards.get(n.split(" // ")[0], {})).get("color_identity", [])) <= inside]
            if len(out) != 1:
                continue
            o = cards.get(out[0], cards.get(out[0].split(" // ")[0], {}))
            text = o.get("oracle_text") or " // ".join(x.get("oracle_text", "") for x in o.get("card_faces", []))
            print(f"- pop {v.get('popularity')}: {' + '.join(names)}  [{v['id']}]")
            print(f"    OUT {out[0]} ({''.join(o.get('color_identity', []))}): {' '.join(text.split())[:260]}")


if __name__ == "__main__":
    main()
