"""Regex search over Commander-legal cards with colour-identity and type filters.

usage: python3 -I q.py REGEX [--ci WUBRG] [--type REGEX] [--not REGEX] [--full] [--max N]

  --ci      keep cards whose colour identity is within these colours ("" or C = colourless only)
  --type    regex the type line must match
  --not     drop cards whose text matches this regex
  --full    print the whole text instead of a window around the match
Sorted by EDHREC rank. The text is the card's oracle text, faces joined with " // ",
and the card's own name replaced by CARDNAME so self-references are easy to match.
"""
import argparse, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cards import load

ap = argparse.ArgumentParser()
ap.add_argument("regex")
ap.add_argument("--ci")
ap.add_argument("--type")
ap.add_argument("--not", dest="exc")
ap.add_argument("--full", action="store_true")
ap.add_argument("--max", type=int, default=400)
a = ap.parse_args()

pat = re.compile(a.regex, re.I | re.S)
exc = re.compile(a.exc, re.I | re.S) if a.exc else None
typ = re.compile(a.type, re.I) if a.type else None
allowed = None if a.ci is None else set(a.ci.upper().replace("C", ""))
n = 0
for c in sorted(load(), key=lambda c: c.get("edhrec_rank") or 99999):
    if allowed is not None and not set(c["color_identity"]) <= allowed:
        continue
    tl = c.get("type_line", "")
    if typ and not typ.search(tl):
        continue
    t = c["_text"]
    for nm in [c["name"]] + c["name"].split(" // ") + [c["name"].split(",")[0]]:
        if nm:
            t = t.replace(nm, "CARDNAME")
    t = t.replace("this creature", "CARDNAME").replace("this artifact", "CARDNAME")
    if exc and exc.search(t):
        continue
    m = pat.search(t)
    if not m:
        continue
    s = t if a.full else t[max(0, m.start() - 160):m.end() + 120]
    print(f"{c.get('edhrec_rank') or 99999:>6} {c['name']} [{''.join(c['color_identity']) or 'C'}] {c.get('mana_cost','')} {tl} ${c.get('prices',{}).get('usd')} :: {s.replace(chr(10), ' / ')}")
    n += 1
    if n >= a.max:
        break
print(f"-- {n} cards", file=sys.stderr)
