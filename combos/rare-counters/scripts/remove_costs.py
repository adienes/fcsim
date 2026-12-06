"""List activated abilities whose cost removes counters, split by whether the cost also needs {T} or mana.

Usage: python3 remove_costs.py [free|tap|mana|all] [--kind KIND]
free = cost is only counter removal (and maybe life/sacrifice of nothing else)
"""
import gzip
import json
import re
import sys

DATA = "data/scryfall/oracle-cards.jsonl.gz"
LINE = re.compile(r"^([^:\n]*\bremove[^:\n]*counters?[^:\n]*):\s*(.*)$", re.I | re.M)


def card_text(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "free"
    kind = None
    if "--kind" in sys.argv:
        kind = sys.argv[sys.argv.index("--kind") + 1].lower()
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            t = re.sub(r"\([^)]*\)", "", card_text(c))
            for m in LINE.finditer(t):
                cost, eff = m.group(1), m.group(2)
                if cost.lower().startswith(("whenever", "when ", "at the", "if ", "as ")):
                    continue
                low = cost.lower()
                if kind and kind not in low:
                    continue
                has_tap = "{T}" in cost or "{Q}" in cost
                has_mana = bool(re.search(r"\{[0-9XWUBRGC]\}|\{[WUBRG]/[WUBRGP]\}", cost))
                cat = "tap" if has_tap else ("mana" if has_mana else "free")
                if mode == "all" or mode == cat:
                    print(f"[{cat}] {c['name']} ({c.get('mana_cost','')}) :: {cost} : {eff[:200]}")


if __name__ == "__main__":
    main()
