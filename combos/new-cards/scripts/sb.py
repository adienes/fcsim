"""Query Commander Spellbook's variants endpoint once and print each combo compactly.

Usage: python3 -I sb.py '<query>' [max_results]
Example: python3 -I sb.py 'card:"Pili-Pala"' 50
One request per call (paged up to max_results); run calls one at a time.
"""
import json
import sys
import urllib.parse
import urllib.request

q = sys.argv[1]
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 40
url = "https://backend.commanderspellbook.com/variants/?" + urllib.parse.urlencode({"q": q, "limit": limit})
req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
with urllib.request.urlopen(req, timeout=60) as r:
    d = json.load(r)
print(f"query {q!r}: count={d.get('count')} shown={len(d['results'])}")
for v in d["results"]:
    cards = [u["card"]["name"] for u in v["uses"]]
    reqs = [r["template"]["name"] for r in v.get("requires", [])]
    prods = [p["feature"]["name"] for p in v["produces"]]
    print(f"- {v['id']}: {' + '.join(cards)}" + (f" | requires: {'; '.join(reqs)}" if reqs else "")
          + f" | produces: {', '.join(prods[:5])}")
    if "-v" in sys.argv:
        print("    prereq:", (v.get("otherPrerequisites") or "")[:300].replace("\n", " "))
        print("    steps:", (v.get("description") or "")[:600].replace("\n", " "))
