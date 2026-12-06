"""Count counter kinds over Commander-legal cards: which cards put each kind, which use it.

"Put" = the card puts that counter somewhere, or something enters with it.
"Use" = the card removes it, counts it, checks for it, or triggers on it.
A card can be both. Output: kind, n_put, n_use, then card names per side.

Usage: python3 count_counters.py [--max N] [--show KIND ...]
"""
import gzip
import json
import re
import sys
from collections import defaultdict

DATA = "data/scryfall/oracle-cards.jsonl.gz"

STOP = {
    "a", "an", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "x", "that", "those", "the", "its", "their", "each", "all", "any", "many", "more", "of",
    "additional", "kind", "kinds", "type", "different", "same", "and", "or", "with", "no",
    "those", "these", "twice", "number", "half", "his", "her", "your", "this", "other",
    "such", "for", "on", "put", "remove", "removed", "has", "had", "have", "much", "less",
    "fewer", "most", "least", "greatest", "total", "single", "chosen", "another", "extra",
    "named", "counter", "counters", "in", "as", "is", "was", "be", "it", "from", "to",
    "amount", "equal", "number", "twice", "plus", "times", "n", "y",
}

KIND = r"([+-]\d+/[+-]\d+|[a-z][a-z'\-]*)"
CTR = re.compile(r"\b" + KIND + r" counters?\b")
QTY = r"(?:a|an|one|two|three|four|five|six|seven|eight|nine|ten|x|that many|\d+|twice that many|those|an additional|another|half that many|a number of)"
PUT = [
    re.compile(r"\bput(?:s|ting)? " + QTY + r" " + KIND + r" counters?"),
    re.compile(r"\benters?(?: the battlefield)?(?: tapped)?(?: and)? with " + QTY + r"(?: additional)? " + KIND + r" counters?"),
    re.compile(r"\bgets? " + QTY + r" " + KIND + r" counters?"),
    re.compile(r"\bput " + QTY + r" " + KIND + r" counters? on"),
    re.compile(r"\bescapes? with " + QTY + r" " + KIND + r" counters?"),
    re.compile(r"\bwith " + QTY + r" " + KIND + r" counters? on (?:it|them)\b"),
]


def card_text(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def strip_reminder(t):
    return re.sub(r"\([^)]*\)", "", t)


def main():
    args = sys.argv[1:]
    maxn = 6
    show = []
    if "--max" in args:
        maxn = int(args[args.index("--max") + 1])
    if "--show" in args:
        show = args[args.index("--show") + 1:]
    put = defaultdict(set)
    use = defaultdict(set)
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            name = c["name"]
            t = strip_reminder(card_text(c)).lower()
            # self-reference by name would make "name counter" junk; replace card name
            t = t.replace(name.lower(), "~")
            puts_here = set()
            for rx in PUT:
                for m in rx.finditer(t):
                    k = m.group(1)
                    if k not in STOP:
                        puts_here.add(k)
            refs = set()
            for m in CTR.finditer(t):
                k = m.group(1)
                if k not in STOP:
                    refs.add(k)
            for k in puts_here:
                put[k].add(name)
            # "use": any reference other than the put phrases themselves
            for k in refs:
                # remove put phrases, then see if kind still referenced
                t2 = t
                for rx in PUT:
                    t2 = rx.sub(lambda m: "" if m.group(1) == k else m.group(0), t2)
                if re.search(r"\b" + re.escape(k) + r" counters?\b", t2):
                    use[k].add(name)
                elif k not in puts_here:
                    use[k].add(name)
    kinds = set(put) | set(use)
    rows = sorted(kinds, key=lambda k: (len(put[k]) + len(use[k]), k))
    if show:
        for k in show:
            print(f"== {k}: put {len(put[k])}, use {len(use[k])}")
            for n in sorted(put[k]):
                print("  PUT", n)
            for n in sorted(use[k]):
                print("  USE", n)
        return
    for k in rows:
        if len(put[k]) <= maxn and len(use[k]) <= maxn and (put[k] or use[k]):
            print(f"{k:20s} put {len(put[k]):3d} use {len(use[k]):3d}   both: {len(put[k] & use[k])}")


if __name__ == "__main__":
    main()
