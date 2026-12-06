#!/bin/sh
# One Commander Spellbook variants query, summarised. Usage: spellbook.sh 'card:"A" card:"B"'
curl -sG https://backend.commanderspellbook.com/variants/ --data-urlencode "q=$1" --data-urlencode "limit=100" |
python3 -c '
import json,sys
d=json.load(sys.stdin)
print("count", d.get("count"))
for v in d.get("results",[]):
    cards=[u["card"]["name"] for u in v.get("uses",[])]
    req=[r["template"]["name"] for r in v.get("requires",[])]
    prod=[p["feature"]["name"] for p in v.get("produces",[])][:4]
    print("-", v["id"], "|", " + ".join(cards), "| req:", req, "|", prod)
'
