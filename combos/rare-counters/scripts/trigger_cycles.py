"""Find two-card trigger cycles in which at least one link is a counter being put.

Each triggered ability ("Whenever X, Y") is split into its condition X and its effect Y. Both are
tagged with event classes by regex: counters put, damage to an opponent, life gained, a creature
token or creature entering, a card drawn, and so on. A pair of cards A, B is a candidate when
A's effect makes an event B's condition listens for and B's effect makes an event A's condition
listens for. Tagging is generous; every candidate is read by hand afterwards.

Usage: python3 trigger_cycles.py [--all]   (default: only cycles with a counter link)
"""
import gzip
import json
import re
import sys
from collections import defaultdict

DATA = "data/scryfall/oracle-cards.jsonl.gz"

# condition regexes: what the trigger listens for
COND = {
    "ctr": r"(counters? (is|are) put|you put [^,]*counters?|put [^,]*counters? on|you proliferate|counters? (is|are) placed)",
    "dmg_opp": r"(deals? (combat )?damage to (an opponent|another player|a player|one or more players|that player|each opponent)|opponent is dealt damage|player is dealt damage)",
    "lose_opp": r"(opponent loses life|opponents? lose life|player loses life)",
    "gain": r"you gain life",
    "etb_crt": r"(creature (you control )?enters|creatures? (you control )?enter|you create [^,]*token|tokens? (you control )?enters?)",
    "draw": r"you draw",
    "dies": r"(creature (you control )?dies|creatures? (you control )?die|is put into (a|your) graveyard from the battlefield)",
    "cast": r"you cast",
    "land": r"land (you control )?enters",
    "sac": r"you sacrifice",
    "tap": r"becomes? tapped",
    "untap": r"becomes? untapped",
    "discard": r"you discard",
    "lose_you": r"you lose life",
}
# effect regexes: what the effect makes happen
EFF = {
    "ctr": r"(put [^.]*counters?|proliferate|enters? with [^.]*counters?|support|adapt|bolster|amass|endure|incubate|monstrosity|outlast|blight|gets? (a|an|one|two|three) [^.]*counters?)",
    "dmg_opp": r"(deals? [^.]*damage to (any target|target opponent|each opponent|target player|each player|that player|any other target|target opponent or planeswalker|each of up to)|deals that much damage)",
    "lose_opp": r"(each opponent loses|target opponent loses|target player loses|that player loses|loses that much life|deals? [^.]*damage to (any target|target opponent|each opponent|target player|each player))",
    "gain": r"you gain [^.]*life",
    "etb_crt": r"(create [^.]*creature token|creates? (a|an|one|two|x|that many) [^.]*(token)|return [^.]*to the battlefield|put [^.]*onto the battlefield)",
    "draw": r"draws? (a|an|one|two|three|x|that many) cards?|draw a card",
    "dies": r"(sacrifice (a|an|another|it|that) |destroy)",
    "cast": r"(you may cast|cast it|cast that)",
    "land": r"(put [^.]*land[^.]*onto the battlefield|play (it|that card|lands))",
    "tap": r"\btap (target|it|that|this|up to)",
    "untap": r"\buntap (target|it|that|this|all|up to)",
    "discard": r"discards? ",
    "lose_you": r"(you lose [^.]*life|pay [^.]*life)",
}
CONDX = {k: re.compile(v, re.I) for k, v in COND.items()}
EFFX = {k: re.compile(v, re.I) for k, v in EFF.items()}
ONCE = re.compile(r"(only once each turn|first time each turn|for the first time|this ability triggers only)", re.I)


def card_text(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def abilities(text):
    t = re.sub(r"\([^)]*\)", "", text)
    for line in t.split("\n"):
        line = line.strip()
        m = re.match(r"^(?:[^—]*— )?(whenever|when) ([^,]+), (.*)$", line, re.I)
        if m:
            yield m.group(2), m.group(3), bool(ONCE.search(line))


def main():
    only_ctr = "--all" not in sys.argv
    trig = []  # (name, cond set, eff set, once, line)
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            for cond, eff, once in abilities(card_text(c)):
                cs = {k for k, rx in CONDX.items() if rx.search(cond)}
                es = {k for k, rx in EFFX.items() if rx.search(eff)}
                if cs and es:
                    trig.append((c["name"], cs, es, once, f"Whenever {cond}, {eff}"))
    by_cond = defaultdict(list)
    for t in trig:
        for k in t[1]:
            by_cond[k].append(t)
    seen = set()
    for a in trig:
        for k in a[2]:
            for b in by_cond[k]:
                if b[0] == a[0]:
                    continue
                back = a[1] & b[2]
                if not back:
                    continue
                if only_ctr and "ctr" not in (k, *back):
                    continue
                key = tuple(sorted((a[0], b[0])))
                if key in seen:
                    continue
                seen.add(key)
                flag = " ONCE" if (a[3] or b[3]) else ""
                print(f"{a[0]} [{k}->] {b[0]} [{'/'.join(sorted(back))}->]{flag}")
                print(f"    A: {a[4][:200]}")
                print(f"    B: {b[4][:200]}")


if __name__ == "__main__":
    main()
