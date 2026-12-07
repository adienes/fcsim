"""Line-level grep over Commander-legal cards within WUB: print each oracle line that matches every
given regex (case-insensitive), with the card's cost, identity, price and Game Changer flag.

usage: python3 -I lich_lines.py 'regex1' ['regex2' ...] [--ci WUB] [--all-lines]
"""
import gzip, json, re, sys
ROOT = "/Users/andy/Documents/code/fcsim"
SKIP = ("art_series", "token", "double_faced_token", "emblem", "vanguard", "scheme", "planar")
args = sys.argv[1:]
ci = set("WUB")
if "--ci" in args:
    i = args.index("--ci"); ci = set(args[i + 1].upper().replace("C", "")); del args[i:i + 2]
show_all = "--all-lines" in args
pats = [re.compile(a, re.I) for a in args if not a.startswith("--")]
rows = []
for l in gzip.open(f"{ROOT}/data/scryfall/oracle-cards.jsonl.gz", "rt"):
    c = json.loads(l)
    if c.get("layout") in SKIP or c.get("legalities", {}).get("commander") != "legal":
        continue
    if not set(c.get("color_identity", [])) <= ci:
        continue
    faces = c.get("card_faces") or [c]
    lines = [ln for f in faces for ln in (f.get("oracle_text") or "").split("\n")]
    m = [ln for ln in lines if all(p.search(ln) for p in pats)]
    if m:
        rows.append((c.get("edhrec_rank") or 10**6, c, lines if show_all else m))
rows.sort(key=lambda r: r[0])
print(f"{len(rows)} cards")
for _, c, m in rows:
    tl = c.get("type_line", "")
    print(f"- {c['name']} {c.get('mana_cost','')} [{''.join(c.get('color_identity', [])) or 'C'}] {tl} "
          f"${(c.get('prices') or {}).get('usd')} GC={c.get('game_changer')} edh={c.get('edhrec_rank')}")
    for ln in m:
        print("     " + ln[:300])
