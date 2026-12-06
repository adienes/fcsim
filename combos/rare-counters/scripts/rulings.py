"""Print the rulings for each named card. Usage: python3 rulings.py "Name" ["Name" ...]"""
import gzip, json, sys
names = set(sys.argv[1:])
ids = {}
with gzip.open("data/scryfall/oracle-cards.jsonl.gz", "rt") as f:
    for l in f:
        c = json.loads(l)
        if c["name"] in names:
            ids[c["oracle_id"]] = c["name"]
with gzip.open("data/scryfall/rulings.jsonl.gz", "rt") as f:
    for l in f:
        r = json.loads(l)
        if r.get("oracle_id") in ids:
            print(ids[r["oracle_id"]], "::", r.get("comment"))
