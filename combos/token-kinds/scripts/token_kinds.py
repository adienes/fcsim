"""List noncreature token kinds the data holds, from all_parts token entries.

usage: uv run python combos/token-kinds/scripts/token_kinds.py
Prints each noncreature, non-Treasure token type line with how many Commander-legal cards make it.
"""
import gzip, json, collections

PATH = "data/scryfall/oracle-cards.jsonl.gz"


def cards():
    with gzip.open(PATH, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            yield c


def main():
    kinds = collections.Counter()
    for c in cards():
        seen = set()
        for p in c.get("all_parts") or []:
            if p.get("component") != "token":
                continue
            tl = p.get("type_line", "")
            if "Creature" in tl:
                continue
            key = (p["name"], tl)
            if key in seen:
                continue
            seen.add(key)
            kinds[key] += 1
    for (n, tl), k in kinds.most_common():
        print(f"{k:5d}  {n:30s} {tl}")


if __name__ == "__main__":
    main()
