"""List cards tagged with a token kind (any role) whose first printing is on or after a date.

usage: uv run python combos/token-kinds/scripts/recent.py 2025-06-01 [ROLE,ROLE]
"""
import sys
sys.path.insert(0, "combos/token-kinds/scripts")
from count_tokens import cards, tag, text

since = sys.argv[1]
roles = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else {"make", "sac", "trig", "other"}
for c in cards():
    if c.get("reprint") or (c.get("released_at") or "") < since:
        continue
    tg = {k: r for k, r in tag(c).items() if r & roles}
    if not tg:
        continue
    print(f"{c['released_at']} {c['name']} [{''.join(c['color_identity'])}] edh{c.get('edhrec_rank')} {dict((k, sorted(v)) for k, v in tg.items())}")
