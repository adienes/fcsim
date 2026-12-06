"""Spellbook variantCount per card name (one per argument), one request every 3 s, 60 s+ back-off on 429."""
import json, sys, time, urllib.error, urllib.parse, urllib.request

for i, name in enumerate(sys.argv[1:]):
    url = "https://backend.commanderspellbook.com/cards/?" + urllib.parse.urlencode({"q": name})
    for wait in (60, 90, 120, 0):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "combo-research-script"})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.load(r)
            hit = [c for c in d.get("results", []) if c["name"] == name or c["name"].split(" // ")[0] == name]
            n = hit[0]["variantCount"] if hit else "missing"
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or not wait:
                n = f"error {e}"
                break
            time.sleep(wait)
    print(f"{n}\t{name}", flush=True)
    time.sleep(3)
