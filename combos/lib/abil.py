"""List activated abilities (cost: effect) whose cost and effect match regexes.

usage: python3 -I abil.py EFFECT_REGEX [--cost REGEX] [--nocost REGEX] [--ci WUBRG] [--maxmana N]

Each oracle-text line with a colon outside reminder text is split into cost and effect.
  --cost     the cost must match this regex
  --nocost   the cost must not match this regex (e.g. '\\{T\\}' for no tap)
  --maxmana  the cost's mana symbols must total at most N (X counts 0)
Sorted by EDHREC rank.
"""
import argparse, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cards import load_as_printed as load

ap = argparse.ArgumentParser()
ap.add_argument("effect")
ap.add_argument("--cost")
ap.add_argument("--nocost")
ap.add_argument("--ci")
ap.add_argument("--maxmana", type=int)
ap.add_argument("--max", type=int, default=300)
a = ap.parse_args()
eff = re.compile(a.effect, re.I)
cost_re = re.compile(a.cost, re.I) if a.cost else None
nocost = re.compile(a.nocost, re.I) if a.nocost else None
allowed = None if a.ci is None else set(a.ci.upper().replace("C", ""))


def mana(cost):
    n = 0
    for s in re.findall(r"\{([^}]+)\}", cost):
        if s.isdigit():
            n += int(s)
        elif s in "WUBRGC" or "/" in s:
            n += 1
    return n


n = 0
for c in sorted(load(), key=lambda c: c.get("edhrec_rank") or 99999):
    if allowed is not None and not set(c["color_identity"]) <= allowed:
        continue
    text = re.sub(r"\([^)]*\)", "", c["_text"])
    for line in text.split("\n"):
        if ":" not in line or line.startswith("//"):
            continue
        cost, _, effect = line.partition(":")
        if len(cost) > 160 or cost.lower().startswith(("whenever", "when ", "at the")):
            continue
        if cost_re and not cost_re.search(cost):
            continue
        if nocost and nocost.search(cost):
            continue
        if a.maxmana is not None and mana(cost) > a.maxmana:
            continue
        if not eff.search(effect):
            continue
        print(f"{c.get('edhrec_rank') or 99999:>6} {c['name']} [{''.join(c['color_identity']) or 'C'}] {c.get('mana_cost','')} {c.get('type_line','')} ${c.get('prices',{}).get('usd')} :: {cost.strip()}: {effect.strip()[:220]}")
        n += 1
        break
    if n >= a.max:
        break
print(f"-- {n} cards", file=sys.stderr)
