"""Look up Commander Spellbook's variantCount for each card name on stdin, one request at a time.

Usage: python3 variant_counts.py < names.txt > counts.tsv
"""
import json
import sys
import time
import urllib.parse
import urllib.request

for line in sys.stdin:
    name = line.strip()
    if not name:
        continue
    url = "https://backend.commanderspellbook.com/cards/?" + urllib.parse.urlencode({"q": name})
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            d = json.load(r)
        hit = [c for c in d.get("results", []) if c["name"] == name]
        n = hit[0]["variantCount"] if hit else "missing"
    except Exception as e:  # noqa: BLE001
        n = f"error {e}"
    print(f"{n}\t{name}", flush=True)
    time.sleep(0.4)
