"""Engines that refill Skullclamp fodder: a creature token made on each draw, or on each (token) death.

usage: uv run python combos/cost-reducers/scripts/clamp_engines.py
With Skullclamp's equip at {0}, each pass kills one X/1 token and draws two; the loop runs if the two
draws, or the death itself, make at least one new token of toughness 1. Prints Commander-legal cards
whose "Whenever you draw ..." or "Whenever ... dies" trigger creates creature tokens, with the text,
so the toughness, the once-each-turn clauses and nontoken restrictions can be read.
"""
import gzip, json, re
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
draw = re.compile(r"[^.\n]*whenever you draw (?:a|one or more|your)[^.\n]*create[^.\n]*", re.I)
death = re.compile(r"[^.\n]*whenever (?:a|another|one or more|enchanted|equipped)[^.\n]*(?:creature|token)[^.\n]*dies[^.\n]*create[^.\n]*", re.I)
for l in gzip.open(ROOT / "data/scryfall/oracle-cards.jsonl.gz", "rt"):
    c = json.loads(l)
    if c.get("legalities", {}).get("commander") != "legal":
        continue
    t = c.get("oracle_text") or " // ".join((f.get("oracle_text") or "") for f in c.get("card_faces", []))
    t = re.sub(r"\([^)]*\)", "", t)
    for rx, kind in ((draw, "DRAW"), (death, "DEATH")):
        for m in rx.finditer(t):
            s = m.group(0).strip()
            if kind == "DEATH" and re.search(r"nontoken|opponent controls|an opponent|you don't control|if it was a|legendary", s, re.I):
                continue
            if re.search(r"once each turn|first time|second card|during an opponent", s, re.I):
                continue
            print(f"{kind:<5} {c['name'][:32]:<32} [{''.join(c['color_identity']) or 'C'}] ${(c.get('prices') or {}).get('usd')} | {s[:180]}")
            break
