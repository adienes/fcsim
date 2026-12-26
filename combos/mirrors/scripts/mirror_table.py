"""Pair each self-watcher in a known loop with its opponent-side mirrors and test its closers.

For each self-watcher W (kind K: draw, discard, mill, lose, damage, bounce) that has Spellbook
combos (scratchpad/mir_cardloops.jsonl):
  - MIRRORS: watchers of the same kind on the opponent / any-player side whose effect shares an
    effect class with W's (token, counter, damage, life, mana, untap, draw, mill, copy, return).
  - For each known combo of W: does any partner piece make a player of your choice do K (a
    closer that can aim at an opponent)? If so, mirror + partners is a direct candidate.
usage: python3 -I mirror_table.py [--kind K] > out.txt
"""
import json, re, sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, __file__.rsplit("/", 3)[0] + "/lib")
from cards import load, abilities  # noqa: E402
from mirror import watchers, FORCE, sbcounts  # noqa: E402

SRC = Path("data/spellbook/mir_cardloops.jsonl")

EFFECT = {
    "token": r"create|amass|token",
    "counter": r"\+1/\+1 counter|counters? on",
    "damage": r"deals? (?:\d+|x|that much|1) damage",
    "gain": r"gain (?:\d+|x|that much) life|you gain",
    "lose": r"loses? (?:\d+|x|that much|life)",
    "mana": r"\badd \{|treasure|\badd (?:one|two|x|that much)",
    "untap": r"\buntap",
    "draw": r"\bdraws?\b",
    "mill": r"\bmills?\b",
    "copy": r"\bcopy\b",
    "return": r"return",
    "pump": r"gets \+",
}


def eff_classes(t):
    t = t.lower()
    return {k for k, rx in EFFECT.items() if re.search(rx, t)}


def main():
    only = sys.argv[sys.argv.index("--kind") + 1] if "--kind" in sys.argv else None
    cards = load()
    by = {}
    for c in cards:
        by[c["name"]] = c
        for nm in c["name"].split(" // "):
            by.setdefault(nm, c)
    sb = sbcounts()
    W = watchers(cards)
    selfw = defaultdict(list)
    oppw = defaultdict(list)
    for w in W:
        if w["side"] == "self":
            selfw[w["card"]["name"]].append(w)
        else:
            oppw[w["kind"]].append(w)
    combos = defaultdict(list)
    for l in SRC.open():
        r = json.loads(l)
        if r.get("id"):
            combos[r["key"]].append(r)
    for key in sorted(combos, key=lambda k: -sb.get(k, 0)):
        c = by.get(key) or by.get(key.split(" // ")[0])
        if not c:
            continue
        for w in selfw.get(c["name"], []):
            k = w["kind"]
            if only and k != only:
                continue
            ec = eff_classes(w["eff"])
            mir = [m for m in oppw[k] if eff_classes(m["eff"]) & ec and m["card"]["name"] != c["name"]]
            print(f"#### {key} [{k}] sb={sb.get(key, 0)}: {w['ab'][:200]}")
            print(f"   effect {sorted(ec)}; {len(combos[key])} known combos")
            for m in sorted(mir, key=lambda m: m["limit"]):
                print(f"   MIRROR {m['side']}{' LIM' if m['limit'] else ''}: {m['card']['name']} "
                      f"[{''.join(m['card'].get('color_identity', []))}] sb={sb.get(m['card']['name'], 0)}: {m['ab'][:160]}")
            # closers among partners
            direct = defaultdict(set)
            for r in combos[key]:
                for o in r["cards"]:
                    if o == key:
                        continue
                    oc = by.get(o) or by.get(o.split(" // ")[0])
                    if not oc or k not in FORCE:
                        continue
                    for a in abilities(oc["_text"]):
                        if re.search(FORCE[k], a, re.I):
                            direct[o].add(a[:160])
            for o, abs_ in direct.items():
                print(f"   TARGETABLE PARTNER {o} sb={sb.get(o, 0)}: {' / '.join(abs_)}")


if __name__ == "__main__":
    main()
