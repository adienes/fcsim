"""Tag every Commander-legal card that scales a repeated event: trigger doublers, token/counter/mana
multipliers, cost reducers, 'for each' payoffs. Prints counts per class, then the cards of the
classes named on the command line (sorted by EDHREC rank).

usage: python3 -I scalers.py [class ...] [--new]   (--new: first printed on or after 2025-12-01)
"""
import os, re, sys
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from cards import load_as_printed as load

CLASSES = {
    "trigger_double": r"triggers? an additional time|trigger(s)? twice|that ability triggers an additional",
    "token_double": r"twice that many|create (those tokens|that many) plus|instead create .* plus (an|one) additional|three times that many",
    "counter_double": r"(that many plus|twice that many|one additional) .*counter|counters? .* instead|additional \+1/\+1 counter",
    "mana_double": r"(tap|tapped) .* for mana.*add (an|one) additional|adds? an additional|produces? (twice|three times) as much|that much mana|additional mana",
    "cost_reduce": r"cost(s)? \{\d\} less|cost(s)? \{[WUBRG]\} less|costs? \{X\} less|cost(s)? \{1\} less to (cast|activate)|abilities you activate cost",
    "copy_spell": r"copy (it|that spell|target (instant|sorcery|spell))",
    "magecraft_mana": r"whenever you cast .*add \{|whenever you cast .*create a treasure",
}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    new = "--new" in sys.argv
    cards = load()
    tagged = {k: [] for k in CLASSES}
    for c in cards:
        if new and (c.get("reprint") or c.get("released_at", "") < "2025-12-01"):
            continue
        t = c["_text"].lower()
        for k, rx in CLASSES.items():
            if re.search(rx, t, re.S):
                tagged[k].append(c)
    for k, v in tagged.items():
        print(f"{k}: {len(v)}")
    for k in args:
        print(f"\n## {k}")
        for c in sorted(tagged[k], key=lambda c: c.get("edhrec_rank") or 10**6):
            print(f"- {c['name']} [{''.join(c['color_identity']) or 'C'}] mv{int(c.get('cmc',0))} "
                  f"edh{c.get('edhrec_rank')} {c.get('released_at')}: {c['_text'][:220].replace(chr(10),' / ')}")


if __name__ == "__main__":
    main()
