"""Find triggers that make a token kind again when that kind (or what it gives) is used.

usage: uv run python combos/cost-reducers/scripts/refill.py KIND
KIND is Clue, Food, Lander, Blood, Map, Incubator, Equipment or Treasure. Prints Commander-legal cards
whose text has a trigger ("whenever"/"when") and also makes KIND (create/investigate/forage),
with the trigger sentence, so a free activation of KIND's ability can be checked for a loop.
"""
import gzip, json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
kind = sys.argv[1]
make = {"Clue": r"investigate|create[^.]*\bclue", "Food": r"create[^.]*\bfood|forage", "Lander": r"create[^.]*lander",
        "Blood": r"create[^.]*blood token", "Map": r"create[^.]*\bmap token", "Incubator": r"incubate|incubator",
        "Treasure": r"create[^.]*treasure", "Equipment": r"create[^.]*equipment"}[kind]
for l in gzip.open(ROOT / "data/scryfall/oracle-cards.jsonl.gz", "rt"):
    c = json.loads(l)
    if c.get("legalities", {}).get("commander") != "legal":
        continue
    t = c.get("oracle_text") or " // ".join((f.get("oracle_text") or "") for f in c.get("card_faces", []))
    t2 = re.sub(r"\([^)]*\)", "", t)
    for sent in re.split(r"\n", t2):
        if re.search(r"\b(whenever|when|at the beginning)\b", sent, re.I) and re.search(make, sent, re.I):
            if re.search(r"at the beginning|enters\b(?! or)", sent, re.I) and not re.search(r"draw|sacrific|gain|life|landfall|land you control enters|leaves|dies|put into", sent, re.I):
                continue
            print(f"{c['name'][:34]:<34} [{''.join(c['color_identity']) or 'C'}] ${(c.get('prices') or {}).get('usd')} | {sent.strip()[:190]}")
