"""Print the rulings, release date and price for each named card.

usage: uv run python combos/token-kinds/scripts/rulings.py "Name" ["Name" ...]
"""
import gzip, json, sys

names = set(sys.argv[1:])
ids = {}
with gzip.open("data/scryfall/oracle-cards.jsonl.gz", "rt") as f:
    for l in f:
        c = json.loads(l)
        if c["name"] in names or c["name"].split(" // ")[0] in names:
            ids[c["oracle_id"]] = c["name"]
            print(f"{c['name']}: released {c.get('released_at')} reprint={c.get('reprint')} set={c.get('set')} "
                  f"usd={c.get('prices', {}).get('usd')} edhrec={c.get('edhrec_rank')} gc={c.get('game_changer')}")
with gzip.open("data/scryfall/rulings.jsonl.gz", "rt") as f:
    for l in f:
        r = json.loads(l)
        if r.get("oracle_id") in ids:
            print(" ", ids[r["oracle_id"]], "::", r.get("comment"))
