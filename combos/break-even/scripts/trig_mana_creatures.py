"""Creatures with a triggered ability (Whenever/When/At) whose effect makes mana, a Treasure, or untaps.
Those are what a one-creature trigger doubler (Wizard's Staff, Lwaxana Troi) can double."""
import os, re, sys
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from cards import load_as_printed as load
eff = re.compile(r"(add \{|add (one|two|three|x|that much) mana|create (a|one|two|x) treasure|untap (target|another|up to|all|each|it|that))", re.I)
for c in sorted(load(), key=lambda c: c.get("edhrec_rank") or 10**6):
    if "Creature" not in c.get("type_line", ""):
        continue
    hits = []
    for sent in re.split(r"\n", c["_text"]):
        s = sent.strip()
        if re.match(r"(whenever|when|at the beginning)", re.sub(r"^[^—]*— ", "", s), re.I) and eff.search(s):
            if re.search(r"^when (this creature|[^,]*) enters", re.sub(r"^[^—]*— ", "", s), re.I):
                continue  # ETB triggers can't be doubled by an Equipment or Lwaxana (not yet attached)
            hits.append(s)
    if hits:
        print(f"- {c['name']} [{''.join(c['color_identity']) or 'C'}] {c.get('mana_cost','')} {c['type_line']} edh{c.get('edhrec_rank')}: {' / '.join(hits)[:260]}")
