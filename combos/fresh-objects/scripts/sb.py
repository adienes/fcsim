"""Query Commander Spellbook one request at a time (3 s apart, 60 s wait on HTTP 429), with a cache.

usage:
  python3 sb.py v 'card:"A" card:"B"' ...              # variants matching each query (up to 3 pages)
  python3 sb.py v --top 'ci:wu result:"Infinite colored mana"' ...   # 10 most popular, one page
  python3 sb.py c "Card A" "Card B" ...                # per-card variantCount and features
  add --full to print each variant's requires and steps.
Cache: $SB_CACHE or ./.sb_cache.json next to this script (raw responses keyed by URL).
A stamp file ($SB_STAMP, outside the repo) keeps requests 3.2 s apart across separate runs.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.environ.get("SB_CACHE", os.path.join(HERE, ".sb_cache.json"))
BASE = "https://backend.commanderspellbook.com/"
STAMP = os.environ.get("SB_STAMP", "/private/tmp/claude-501/s/956531501500/scratchpad/fresh_sb.last")


def _last_time():
    try:
        return float(open(STAMP).read())
    except (OSError, ValueError):
        return 0.0


def load_cache():
    try:
        with open(CACHE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def get(url, cache):
    if url in cache:
        return cache[url]
    while True:
        wait = 3.2 - (time.time() - _last_time())
        if wait > 0:
            time.sleep(wait)
        with open(STAMP, "w") as f:
            f.write(str(time.time()))
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print("  (429, waiting 60s)", file=sys.stderr)
            time.sleep(60)
    cache[url] = d
    with open(CACHE, "w") as f:
        json.dump(cache, f)
    return d


def variants(q, cache, top=False, pages=3):
    params = {"q": q}
    if top:
        params.update({"ordering": "-popularity", "limit": "10"})
    url = BASE + "variants/?" + urllib.parse.urlencode(params)
    out, n = [], 0
    while url and n < (1 if top else pages):
        d = get(url, cache)
        out += d.get("results", [])
        url = d.get("next")
        n += 1
    return out, (d.get("count"), url)


def show_variant(v, full):
    cards = [u["card"]["name"] for u in v["uses"]]
    req = [r["template"]["name"] for r in v.get("requires", [])]
    prod = [p["feature"]["name"] for p in v["produces"]]
    print(f"  {v['id']} pop={v.get('popularity')} ci={v.get('identity')} mv={v.get('manaValueNeeded')}: {' + '.join(cards)}"
          + (f"  REQ {req}" if req else "") + f"  -> {prod if full else prod[:5]}")
    if full:
        print("     prereq:", (v.get("easyPrerequisites") or "") + " | " + (v.get("notablePrerequisites") or ""))
        print("     steps:", (v.get("description") or "").replace("\n", " | ")[:1500])


def main():
    args = sys.argv[1:]
    full = "--full" in args
    top = "--top" in args
    args = [a for a in args if a not in ("--full", "--top")]
    mode, qs = args[0], args[1:]
    cache = load_cache()
    if mode == "v":
        for q in qs:
            res, (count, more) = variants(q, cache, top=top)
            print(f"=== {q}: {len(res)} shown of {count}{' (more not fetched)' if more else ''}")
            for v in res:
                show_variant(v, full)
    elif mode == "c":
        for name in qs:
            d = get(BASE + "cards/?" + urllib.parse.urlencode({"q": name}), cache)
            hits = [c for c in d.get("results", []) if c["name"].lower() == name.lower()]
            if not hits:
                print(f"{name}: NOT IN SPELLBOOK")
            for c in hits[:1]:
                feats = [f["feature"]["name"] if isinstance(f.get("feature"), dict) else str(f) for f in c.get("features", [])]
                print(f"{c['name']}: {c['variantCount']} variants; features: {feats}")


if __name__ == "__main__":
    main()
