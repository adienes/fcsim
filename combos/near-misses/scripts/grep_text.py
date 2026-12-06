"""Print Commander-legal cards whose joined oracle text matches a regex, with context.

usage: python3 -I grep_text.py REGEX [EXCLUDE_REGEX] [--full]
"""
import re, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cards import load

args = [a for a in sys.argv[1:] if not a.startswith("--")]
full = "--full" in sys.argv
pat = re.compile(args[0], re.I | re.S)
exc = re.compile(args[1], re.I | re.S) if len(args) > 1 else None
for c in sorted(load(), key=lambda c: c.get("edhrec_rank") or 99999):
    t = c["_text"]
    if exc and exc.search(t):
        continue
    m = pat.search(t)
    if not m:
        continue
    s = t if full else t[max(0, m.start() - 150):m.end() + 100]
    print(f"{c.get('edhrec_rank') or 99999:>6} {c['name']} [{''.join(c['color_identity'])}] {c.get('mana_cost','')} :: {s.replace(chr(10), ' / ')}")
