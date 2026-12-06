"""Commander Spellbook client: one request at a time, >= 3.2 s apart, 60 s wait on HTTP 429,
responses cached in combos/cost-reducers/.sb_cache.json (git-ignored by combos/.gitignore).

usage:
  uv run python combos/cost-reducers/scripts/sb.py c "Card" ["Card" ...]     variantCount per card
  uv run python combos/cost-reducers/scripts/sb.py v '<query>' [--limit N] [--order -popularity] [-v]
  uv run python combos/cost-reducers/scripts/sb.py combos "Card" [-v]        every variant with that card
"""
import json, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

CACHE = Path(__file__).resolve().parents[1] / ".sb_cache.json"
STAMP = Path("/private/tmp/claude-501/s/956531501500/scratchpad/.sb_last")
BASE = "https://backend.commanderspellbook.com/"
_cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}


def get(path, params):
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    if url in _cache:
        return _cache[url]
    for _ in range(6):
        last = float(STAMP.read_text()) if STAMP.exists() else 0
        wait = last + 3.2 - time.time()
        if wait > 0:
            time.sleep(wait)
        STAMP.write_text(str(time.time()))
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=90) as r:
                d = json.load(r)
            _cache[url] = d
            CACHE.write_text(json.dumps(_cache))
            return d
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print("  (429, waiting 60 s)", file=sys.stderr)
            time.sleep(60)
    raise SystemExit("rate limited too long")


def show_variant(v, verbose):
    cards = [u["card"]["name"] for u in v["uses"]]
    reqs = [r["template"]["name"] for r in v.get("requires", [])]
    prods = [p["feature"]["name"] for p in v["produces"]]
    print(f"- {v['id']} [pop {v.get('popularity')}] [{v.get('identity')}]: {' + '.join(cards)}"
          + (f" | REQ: {'; '.join(reqs)}" if reqs else "") + f" | -> {', '.join(prods[:6])}")
    if verbose:
        print("    prereq:", (v.get("easyPrerequisites") or "")[:300].replace("\n", " "), "|",
              (v.get("notablePrerequisites") or "")[:300].replace("\n", " "))
        print("    steps:", (v.get("description") or "")[:900].replace("\n", " | "))


def variants(q, limit=50, order=None, verbose=False):
    params = {"q": q, "limit": limit}
    if order:
        params["ordering"] = order
    d = get("variants/", params)
    print(f"=== {q} (order {order}): count={d.get('count')} shown={len(d['results'])}")
    for v in d["results"]:
        show_variant(v, verbose)


def card_count(name):
    d = get("cards/", {"q": name})
    hits = [c for c in d.get("results", []) if c["name"].lower() == name.lower()] or \
           [c for c in d.get("results", []) if c["name"].lower().startswith(name.lower())]
    return hits[0] if hits else None


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    verbose = "-v" in args
    args = [x for x in args if x != "-v"]
    if mode == "c":
        for n in args:
            c = card_count(n)
            print(f"{n}: {'NOT IN SPELLBOOK' if c is None else c.get('variantCount')}")
    elif mode == "v":
        limit = int(args[args.index("--limit") + 1]) if "--limit" in args else 50
        order = args[args.index("--order") + 1] if "--order" in args else None
        variants(args[0], limit, order, verbose)
    elif mode == "combos":
        for n in args:
            variants(f'card:"{n}"', 100, "-popularity", verbose)


if __name__ == "__main__":
    main()
