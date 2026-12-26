"""Fetch every Spellbook variant of each ability copier and save them for comparison.

usage: python3 -I combos/copier-gaps/scripts/fetch_copier_combos.py OUT.json "Copier A" "Copier B" ...
Uses sb.py's cached, spaced client (3 s apart, 60 s on 429). Writes {copier: [variant, ...]} to OUT.json,
merging with what OUT.json already holds.
"""
import json, sys
from pathlib import Path
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from sb import get  # noqa: E402


def fetch_all(q):
    off, rows = 0, []
    while True:
        d = get("variants/", {"q": q, "limit": 100, "offset": off, "ordering": "id"})
        rows += d["results"]
        if not d.get("next") or not d["results"]:
            break
        off += 100
    return rows


def main():
    out = Path(sys.argv[1])
    data = json.loads(out.read_text()) if out.exists() else {}
    for name in sys.argv[2:]:
        if name in data:
            continue
        rows = fetch_all(f'card:"{name}"')
        keep = []
        for v in rows:
            keep.append({
                "id": v["id"], "pop": v.get("popularity"), "identity": v.get("identity"),
                "cards": [u["card"]["name"] for u in v["uses"]],
                "requires": [r["template"]["name"] for r in v.get("requires", [])],
                "produces": [p["feature"]["name"] for p in v["produces"]],
                "prereq": (v.get("easyPrerequisites") or "") + " | " + (v.get("notablePrerequisites") or ""),
                "steps": v.get("description") or "",
                "manaNeeded": v.get("manaNeeded"),
            })
        data[name] = keep
        print(f"{name}: {len(keep)}", flush=True)
        out.write_text(json.dumps(data))


if __name__ == "__main__":
    main()
