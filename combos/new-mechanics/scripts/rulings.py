"""Print the rulings for cards by exact (front-face or full) name, or rulings matching a regex.

usage: python3 rulings.py "Card A" "Card B"      # rulings for these cards
       python3 rulings.py --grep 'prepared'       # every ruling whose text matches, with card names
"""
import gzip, json, re, sys

CARDS = "data/scryfall/oracle-cards.jsonl.gz"
RULINGS = "data/scryfall/rulings.jsonl.gz"


def names():
    by_id = {}
    for l in gzip.open(CARDS, "rt"):
        c = json.loads(l)
        by_id[c["oracle_id"]] = c["name"]
    return by_id


def main():
    by_id = names()
    if sys.argv[1] == "--grep":
        pat = re.compile(sys.argv[2], re.I)
        seen = set()
        for l in gzip.open(RULINGS, "rt"):
            r = json.loads(l)
            if pat.search(r["comment"]) and r["comment"] not in seen:
                seen.add(r["comment"])
                print(f"[{by_id.get(r['oracle_id'])}] {r['published_at']}: {r['comment']}\n")
        return
    want = {}
    for oid, n in by_id.items():
        for a in sys.argv[1:]:
            if n.lower() == a.lower() or n.lower().split(" // ")[0] == a.lower():
                want[oid] = n
    for l in gzip.open(RULINGS, "rt"):
        r = json.loads(l)
        if r["oracle_id"] in want:
            print(f"[{want[r['oracle_id']]}] {r['published_at']}: {r['comment']}\n")


if __name__ == "__main__":
    main()
