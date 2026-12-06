"""Print Commander-legal cards whose oracle text matches a regex (case-insensitive), sorted by EDHREC rank.
usage: python3 -I grep_text.py '<regex>' [--not '<regex>'] [--id wubrg]"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cards import load
rx = re.compile(sys.argv[1], re.I | re.S)
neg = re.compile(sys.argv[sys.argv.index("--not") + 1], re.I | re.S) if "--not" in sys.argv else None
ident = set(sys.argv[sys.argv.index("--id") + 1].upper()) if "--id" in sys.argv else None
for c in sorted(load(), key=lambda c: c.get("edhrec_rank") or 10**6):
    t = c["_text"]
    if rx.search(t) and not (neg and neg.search(t)) and (ident is None or set(c["color_identity"]) <= ident):
        print(f"- {c['name']} [{''.join(c['color_identity']) or 'C'}] {c.get('mana_cost','')} edh{c.get('edhrec_rank')} ${(c.get('prices') or {}).get('usd')}: {t.replace(chr(10),' / ')[:300]}")
