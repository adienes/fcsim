"""Print the oracle text of the named cards compactly (exact names, or a regex with --re).

usage: python3 txt.py "Name A" "Name B" ...      python3 txt.py --re 'pattern-on-name'
Prints name, cost, type, colour identity, price, EDHREC rank, released_at, legality, oracle text.
Run from the repo root. For rulings use `uv run fcsim cards show`.
"""
import gzip
import json
import re
import sys

DATA = "data/scryfall/oracle-cards.jsonl.gz"


def text_of(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n//\n".join(f"{f.get('name')} {f.get('mana_cost','')}: " + f.get("oracle_text", "") for f in c.get("card_faces", []))


def main():
    args = sys.argv[1:]
    rx = None
    if args and args[0] == "--re":
        rx = re.compile(args[1], re.I)
        names = set()
    else:
        names = {a.lower() for a in args}
    found = {}
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            n = c["name"]
            key = n.lower()
            front = key.split(" // ")[0]
            if (rx and rx.search(n)) or key in names or front in names:
                found[n] = c
    for n, c in found.items():
        pr = c.get("prices", {}).get("usd")
        print(f"== {n} {c.get('mana_cost','')} | {c.get('type_line')} | id={''.join(c.get('color_identity',[]))} | ${pr} | edh{c.get('edhrec_rank')} | {c.get('released_at')} | {c.get('legalities',{}).get('commander')}{' | GC' if c.get('game_changer') else ''}")
        print("   " + text_of(c).replace("\n", "\n   "))
    missing = names - {n.lower() for n in found} - {n.lower().split(' // ')[0] for n in found}
    if missing:
        print("MISSING:", missing)


if __name__ == "__main__":
    main()
