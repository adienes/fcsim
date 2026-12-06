"""Print name, identity, mana value and oracle text of every card tagged with a token kind and role.

usage: uv run python combos/token-kinds/scripts/dump_kind.py KIND ROLE[,ROLE] [--not-make]
"""
import sys
sys.path.insert(0, "combos/token-kinds/scripts")
from count_tokens import cards, tag, text

kind, roles = sys.argv[1], set(sys.argv[2].split(","))
for c in cards():
    r = tag(c).get(kind)
    if r and roles & r:
        if "--not-make" in sys.argv and r == {"make"}:
            continue
        t = text(c).replace("\n", " / ")
        print(f"## {c['name']} [{''.join(c['color_identity'])}] {c.get('mana_cost','')} mv{c.get('cmc')} edh{c.get('edhrec_rank')} {sorted(r)} {c.get('type_line')}\n   {t}")
