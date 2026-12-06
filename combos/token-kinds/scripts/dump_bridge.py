"""Print every Commander-legal card matching a bridge regex class from count_tokens.BRIDGES, with oracle text.

usage: uv run python combos/token-kinds/scripts/dump_bridge.py CLASS [CLASS...]
       uv run python combos/token-kinds/scripts/dump_bridge.py --re 'REGEX'
"""
import re, sys
sys.path.insert(0, "combos/token-kinds/scripts")
from count_tokens import cards, text, BRIDGES

pats = [sys.argv[2]] if sys.argv[1] == "--re" else [BRIDGES[b] for b in sys.argv[1:]]
for c in cards():
    t = text(c)
    if any(re.search(p, t, re.I) for p in pats):
        print(f"## {c['name']} [{''.join(c['color_identity'])}] {c.get('mana_cost','')} mv{c.get('cmc')} edh{c.get('edhrec_rank')} {c.get('type_line')}\n   {t.replace(chr(10), ' / ')}")
