"""(lich_ copy of sb.py with SB_FRESH=1 to bypass the cache.) Query Commander Spellbook, one request at a time, with a cache and spacing.

usage:
  python3 -I sb.py v '<variants query>' [--limit N] [--order -popularity] [-v]
      variants matching a query, e.g. 'card:"Kiora\\'s Follower"' or 'ci:gu result:"Infinite colored mana"'
  python3 -I sb.py c "Card Name" ["Card Name" ...]
      per-card variant count and Spellbook features, one request per card
  python3 -I sb.py all '<variants query>' [-v]
      every variant matching a query, 100 a request (paged by offset, ordered by id)

Requests are spaced 3 s apart (a stamp file holds the last request time), wait 60 s on HTTP 429,
and responses are cached under $SB_CACHE (default: the scratch dir given below) so a repeat costs nothing.
"""
import hashlib, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

CACHE = Path(os.environ.get("SB_CACHE", "/private/tmp/claude-501/s/956531501500/scratchpad/sbcache"))
CACHE.mkdir(parents=True, exist_ok=True)
STAMP = CACHE / ".last"
FRESH = os.environ.get("SB_FRESH") == "1"  # re-fetch even if cached (the spacing stamp is still shared)
BASE = "https://backend.commanderspellbook.com/"


def get(path, params):
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    key = CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".json")
    if key.exists() and not FRESH:
        return json.loads(key.read_text())
    for attempt in range(6):
        last = float(STAMP.read_text()) if STAMP.exists() else 0
        wait = last + 3.0 - time.time()
        if wait > 0:
            time.sleep(wait)
        STAMP.write_text(str(time.time()))
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=90) as r:
                d = json.load(r)
            key.write_text(json.dumps(d))
            return d
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print("  (429, waiting 60 s)", file=sys.stderr)
            time.sleep(60)
    raise SystemExit("rate limited too long")


def variants(q, limit=50, order=None, verbose=False):
    params = {"q": q, "limit": limit}
    if order:
        params["ordering"] = order
    d = get("variants/", params)
    print(f"=== {q} (order {order}): count={d.get('count')} shown={len(d['results'])}")
    for v in d["results"]:
        cards = [u["card"]["name"] for u in v["uses"]]
        reqs = [r["template"]["name"] for r in v.get("requires", [])]
        prods = [p["feature"]["name"] for p in v["produces"]]
        pop = v.get("popularity")
        print(f"- {v['id']} [pop {pop}] [{v.get('identity')}]: {' + '.join(cards)}"
              + (f" | REQ: {'; '.join(reqs)}" if reqs else "") + f" | -> {', '.join(prods[:6])}")
        if verbose:
            print("    prereq:", (v.get("easyPrerequisites") or "")[:300].replace("\n", " "),
                  "|", (v.get("notablePrerequisites") or "")[:300].replace("\n", " "))
            print("    steps:", (v.get("description") or "")[:900].replace("\n", " | "))


def all_variants(q, verbose=False):
    off, rows = 0, []
    while True:
        d = get("variants/", {"q": q, "limit": 100, "offset": off, "ordering": "id"})
        rows += d["results"]
        if not d.get("next") or not d["results"]:
            break
        off += 100
    print(f"=== {q}: count={len(rows)}")
    for v in rows:
        cards = [u["card"]["name"] for u in v["uses"]]
        reqs = [r["template"]["name"] for r in v.get("requires", [])]
        prods = [p["feature"]["name"] for p in v["produces"]]
        print(f"- {v['id']} [pop {v.get('popularity')}] [{v.get('identity')}]: {' + '.join(cards)}"
              + (f" | REQ: {'; '.join(reqs)}" if reqs else "") + f" | -> {', '.join(prods[:5])}")
        if verbose:
            print("    steps:", (v.get("description") or "")[:700].replace("\n", " | "))


def cards(names):
    for name in names:
        d = get("cards/", {"q": name})
        hits = [c for c in d.get("results", []) if c["name"].lower() == name.lower()] or \
               [c for c in d.get("results", []) if c["name"].lower().startswith(name.lower())]
        if not hits:
            print(f"{name}: NOT IN SPELLBOOK")
            continue
        c = hits[0]
        feats = []
        for f in c.get("features", []):
            ft = f.get("feature")
            feats.append(ft["name"] if isinstance(ft, dict) else str(f))
        print(f"{c['name']}: {c.get('variantCount')} variants; features: {feats}")


def main():
    mode = sys.argv[1]
    args = [a for a in sys.argv[2:]]
    if mode == "v":
        limit, order, verbose = 50, None, "-v" in args
        if "--limit" in args:
            limit = int(args[args.index("--limit") + 1])
        if "--order" in args:
            order = args[args.index("--order") + 1]
        q = args[0]
        variants(q, limit, order, verbose)
    elif mode == "c":
        cards(args)
    elif mode == "all":
        all_variants(args[0], "-v" in args)


if __name__ == "__main__":
    main()
