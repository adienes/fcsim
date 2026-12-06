"""Run Spellbook variant queries one at a time, politely, and save each result.

Usage: python3 -I sb_batch.py <out_dir> '<query 1>' '<query 2>' ...
Waits a few seconds between requests and honours Retry-After on HTTP 429 (up to 5 tries).
Writes <out_dir>/q<N>.txt with one line per combo: id, cards, requires, produces.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

out_dir = sys.argv[1]
os.makedirs(out_dir, exist_ok=True)
for n, q in enumerate(sys.argv[2:], 1):
    url = "https://backend.commanderspellbook.com/variants/?" + urllib.parse.urlencode({"q": q, "limit": 100})
    req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            wait = int(e.headers.get("Retry-After") or 30 * (attempt + 1))
            print(f"429 on {q!r}, waiting {wait}s", flush=True)
            time.sleep(min(wait, 180))
    else:
        print(f"gave up on {q!r}", flush=True)
        continue
    lines = [f"query {q!r}: {len(d['results'])} shown"]
    for v in d["results"]:
        cards = " + ".join(u["card"]["name"] for u in v["uses"])
        reqs = "; ".join(r["template"]["name"] for r in v.get("requires", []))
        prods = ", ".join(p["feature"]["name"] for p in v["produces"][:5])
        lines.append(f"- {v['id']}: {cards}" + (f" | requires: {reqs}" if reqs else "") + f" | produces: {prods}")
    with open(os.path.join(out_dir, f"q{n}.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print(lines[0], flush=True)
    time.sleep(4)
