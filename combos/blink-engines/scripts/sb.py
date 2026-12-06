"""Commander Spellbook variants API, one request at a time, cached on disk.

usage: python3 sb.py [--full] [--all] 'card:"A" card:"B"' ...      one query per argument
       python3 sb.py --top 'ci:wu result:"Infinite colored mana"'   most popular 10 for a result
       python3 sb.py --card "Card Name" ...                          variant count and features
Results are cached in $SB_CACHE (default: the scratch dir given by env, else ./.sb_cache) so a
query is never sent twice. Requests are spaced 3 s apart and back off on HTTP 429.
"""
import hashlib, json, os, sys, time, urllib.error, urllib.parse, urllib.request

CACHE = os.environ.get("SB_CACHE", ".sb_cache")
os.makedirs(CACHE, exist_ok=True)
_last = [0.0]


def get(url):
    key = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + ".json")
    if os.path.exists(key):
        return json.load(open(key))
    for wait in (60, 60, 120, 180):
        gap = time.time() - _last[0]
        if gap < 3:
            time.sleep(3 - gap)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.load(r)
            _last[0] = time.time()
            json.dump(d, open(key, "w"))
            return d
        except urllib.error.HTTPError as e:
            _last[0] = time.time()
            if e.code != 429:
                raise
            print(f"  (429, waiting {wait}s)", file=sys.stderr)
            time.sleep(wait)
    raise SystemExit("rate limited too long")


API = "https://backend.commanderspellbook.com/variants/"


def fetch(params, max_pages=3):
    out, url, pages = [], API + "?" + urllib.parse.urlencode(params), 0
    total = None
    while url and pages < max_pages:
        d = get(url)
        total = d.get("count", total)
        out += d.get("results", [])
        url = d.get("next")
        pages += 1
    return out, total


def show(v, full=False):
    cards = [u["card"]["name"].split(" // ")[0] for u in v["uses"]]
    req = [r["template"]["name"] for r in v.get("requires", [])]
    prod = [p["feature"]["name"] for p in v["produces"]]
    ci = v.get("identity", "")
    pop = v.get("popularity")
    print(f"  {v['id']} [{ci}] pop={pop}: {' + '.join(cards)}" + (f"  REQ {req}" if req else "")
          + f"  -> {prod if full else prod[:5]}")
    if full:
        print("     needs:", (v.get("easyPrerequisites") or v.get("otherPrerequisites") or "")[:400].replace("\n", " | "))
        print("     steps:", (v.get("description") or "").replace("\n", " | ")[:1500])


def main():
    args = sys.argv[1:]
    full = "--full" in args
    allp = "--all" in args
    args = [a for a in args if a not in ("--full", "--all")]
    if args and args[0] == "--card":
        for name in args[1:]:
            d = get("https://backend.commanderspellbook.com/cards/?" + urllib.parse.urlencode({"q": name}))
            hits = [c for c in d.get("results", []) if c["name"].lower().startswith(name.lower())]
            if not hits:
                print(f"{name}: NOT IN SPELLBOOK")
            for c in hits[:1]:
                feats = [f["feature"]["name"] if isinstance(f.get("feature"), dict) else str(f) for f in c.get("features", [])]
                print(f"{c['name']}: {c['variantCount']} variants; features: {feats}")
        return
    if args and args[0] == "--top":
        for q in args[1:]:
            res, total = fetch({"q": q, "ordering": "-popularity", "limit": 10}, max_pages=1)
            print(f"=== TOP {q}: {total} total")
            for v in res:
                show(v, full)
        return
    for q in args:
        res, total = fetch({"q": q}, max_pages=20 if allp else 3)
        print(f"=== {q}: {total} variants (fetched {len(res)})")
        for v in res:
            show(v, full)


if __name__ == "__main__":
    main()
