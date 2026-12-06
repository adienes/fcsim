"""Dump the oracle text of every Commander-legal card that mentions a rare counter kind.

Rare = at most MAX cards put or use it (from count_counters' tagging). Keyword counters
(flying, etc.) and P/T counters are skipped. One line per card: kinds | name | cost | text.

Usage: python3 dump_rare.py [MAX] > out.txt
"""
import gzip
import json
import re
import sys
from collections import defaultdict

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from count_counters import CTR, STOP, card_text, strip_reminder  # noqa: E402

DATA = "data/scryfall/oracle-cards.jsonl.gz"
KEYWORDS = {"flying", "first", "double", "deathtouch", "hexproof", "indestructible", "lifelink",
            "menace", "reach", "trample", "vigilance", "haste", "strike", "shield", "stun", "finality",
            "loyalty", "poison", "time", "charge", "oil", "lore", "energy", "experience", "rad",
            "quest", "ki", "spore", "storage", "verse", "depletion", "fade", "age"}


def main():
    mx = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    kinds_of = {}
    by_kind = defaultdict(set)
    cards = {}
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            t = strip_reminder(card_text(c)).lower().replace(c["name"].lower(), "~")
            ks = {m.group(1) for m in CTR.finditer(t)} - STOP
            ks = {k for k in ks if "/" not in k and k not in KEYWORDS}
            if ks:
                kinds_of[c["name"]] = ks
                cards[c["name"]] = c
                for k in ks:
                    by_kind[k].add(c["name"])
    for name, ks in sorted(kinds_of.items()):
        rare = sorted(k for k in ks if len(by_kind[k]) <= mx)
        if not rare:
            continue
        c = cards[name]
        print(f"{','.join(rare)} | {name} | {c.get('mana_cost','')} | {card_text(c).replace(chr(10), ' / ')}")


if __name__ == "__main__":
    main()
