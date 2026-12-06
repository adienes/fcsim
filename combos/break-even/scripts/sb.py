"""Query Commander Spellbook's variants API, one request at a time, 3 s apart, backing off on 429.

usage: python3 -I sb.py [--full] [--order=-popularity] [--limit=N] [--pages=N] 'query' ['query' ...]
Prints per variant: id, popularity, identity, cards, templates required, features produced.
"""
import json, sys, time, urllib.error, urllib.parse, urllib.request

API = "https://backend.commanderspellbook.com/variants/"


def get(url):
    for wait in (60, 90, 120, 180):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            print(f"  (429, waiting {wait}s)", file=sys.stderr)
            time.sleep(wait)
    raise SystemExit("rate limited too long")


def main():
    args = sys.argv[1:]
    full = "--full" in args
    order = next((a.split("=", 1)[1] for a in args if a.startswith("--order=")), None)
    limit = int(next((a.split("=", 1)[1] for a in args if a.startswith("--limit=")), "50"))
    pages = int(next((a.split("=", 1)[1] for a in args if a.startswith("--pages=")), "1"))
    queries = [a for a in args if not a.startswith("--")]
    for i, q in enumerate(queries):
        params = {"q": q, "limit": limit}
        if order:
            params["ordering"] = order
        url = API + "?" + urllib.parse.urlencode(params)
        res, n, count = [], 0, None
        while url and n < pages:
            d = get(url)
            count = d.get("count")
            res += d.get("results", [])
            url = d.get("next")
            n += 1
            if url and n < pages:
                time.sleep(3)
        print(f"=== {q}: count={count} shown={len(res)}")
        for v in res:
            cards = [u["card"]["name"].split(" // ")[0] for u in v["uses"]]
            req = [r["template"]["name"] for r in v.get("requires", [])]
            prod = [p["feature"]["name"] for p in v["produces"]]
            print(f"  {v['id']} pop={v.get('popularity')} ci={v.get('identity')} mv={v.get('manaValueNeeded')}: "
                  f"{' + '.join(cards)}" + (f"  REQ {req}" if req else "") + f"  -> {prod if full else prod[:6]}")
            if full:
                print("     prereq:", (v.get("easyPrerequisites") or "") + " | " + (v.get("notablePrerequisites") or ""))
                print("     steps:", (v.get("description") or "").replace("\n", " | ")[:1500])
        if i < len(queries) - 1:
            time.sleep(3)


if __name__ == "__main__":
    main()
