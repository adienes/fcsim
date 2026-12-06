"""Legal commander pairs linked in both directions: A makes something B uses, and B makes something A uses.

usage: python3 -I twoway.py
"""
import sys
sys.path.insert(0, __file__.rsplit('/', 1)[0])
from pairs import load, pairs, ci_union

# producer tag -> consumer tags it can feed
LINKS = {
    "untap+": ["tap-cost"], "mana+": ["mana-x", "tap-cost", "costred+"], "token+": ["sac+", "etb-trig", "food-clue"],
    "sac+": ["dies-trig"], "draw+": ["draw-trig", "discard"], "discard": ["draw+"], "counter+": ["counter-"],
    "life+": ["lifegain-trig", "lifeloss"], "damage+": ["damage-trig", "lifeloss-trig"], "lifeloss": ["lifeloss-trig"],
    "spell-copy+": ["cast-trig"], "costred+": ["cast-trig"], "blink+": ["etb-trig"], "bounce": ["cast-trig", "etb-trig"],
    "gy-return": ["etb-trig", "cast-trig"], "food-clue": ["sac+"], "mill": ["gy-return"], "abil-copy": ["tap-cost"],
}

def feeds(a, b):
    out = []
    for p, cs in LINKS.items():
        if p in a["tags"]:
            out += [f"{p}>{c}" for c in cs if c in b["tags"]]
    return out

cards = load()
rows = []
for a, b in pairs(cards):
    f1, f2 = feeds(a, b), feeds(b, a)
    if f1 and f2:
        rows.append((ci_union(a, b), a["name"], b["name"], f1, f2))
for r in sorted(rows):
    print(f"{r[0]:5} {r[1]} <-> {r[2]} | {','.join(r[3])} | {','.join(r[4])}")
print(len(rows))
