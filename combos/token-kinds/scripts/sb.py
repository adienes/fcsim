"""Query Commander Spellbook's variants API, one request at a time, 3 seconds apart, waiting a
minute on HTTP 429 (the API is shared with other sessions).

usage: uv run python combos/token-kinds/scripts/sb.py [--full] [--order] [--limit N] 'QUERY' ['QUERY' ...]
  --order   order by popularity (most popular first)
  --full    print the steps and the full produces list
Prints per variant: id, popularity, cards, templates required, what it produces.
"""
import json, sys, time, urllib.error, urllib.parse, urllib.request

API = "https://backend.commanderspellbook.com/variants/"


def get(url):
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print("  (429, waiting 60s)", file=sys.stderr)
            time.sleep(60)
    raise SystemExit("rate limited too long")


def main():
    args = sys.argv[1:]
    full = "--full" in args
    order = "--order" in args
    limit = 50
    if "--limit" in args:
        limit = int(args[args.index("--limit") + 1])
        args = [a for i, a in enumerate(args) if a != "--limit" and (i == 0 or args[i - 1] != "--limit")]
    qs = [a for a in args if not a.startswith("--")]
    for q in qs:
        params = {"q": q, "limit": limit}
        if order:
            params["ordering"] = "-popularity"
        d = get(API + "?" + urllib.parse.urlencode(params))
        res = d.get("results", [])
        print(f"=== {q}: {d.get('count', len(res))} variants (showing {len(res)})")
        for v in res:
            cards = [u["card"]["name"] for u in v["uses"]]
            req = [r["template"]["name"] for r in v.get("requires", [])]
            prod = [p["feature"]["name"] for p in v["produces"]]
            print(f"  {v['id']} pop={v.get('popularity')} ci={v.get('identity')}: {' + '.join(cards)}"
                  + (f"  REQ {req}" if req else "") + f"  -> {prod if full else prod[:5]}")
            if full:
                print("     prereq:", (v.get("easyPrerequisites") or "") + " " + (v.get("notablePrerequisites") or ""))
                print("     steps:", (v.get("description") or "").replace("\n", " | ")[:1500])
        time.sleep(3)


if __name__ == "__main__":
    main()
