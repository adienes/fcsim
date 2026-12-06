"""Tag Commander-legal cards that work on counters of any kind.

Classes: proliferate, each-kind (put/double one of each kind already there), move,
remove-any (remove a counter of unspecified kind), double, trig-put (whenever counters are put),
trig-remove (whenever counters are removed), count-any (for each counter on).

Usage: python3 generic_counters.py [CLASS ...]   (no args: counts per class)
"""
import gzip
import json
import re
import sys

DATA = "data/scryfall/oracle-cards.jsonl.gz"
KINDLESS = r"(?:a|an|one|two|three|x|any number of|all|that many|up to (?:one|two|three|x)|each)"
CLASSES = {
    "proliferate": re.compile(r"proliferate"),
    "each-kind": re.compile(r"(?:counter of each kind|each kind of counter|one of each kind|kind of counter)"),
    "move": re.compile(r"\bmove (?:a|an|one|all|x|any number of|up to \w+|one or more|those|the|that many)?\s*(?:[a-z+/\-0-9]+ )?counters?"),
    "remove-any": re.compile(r"\bremove " + KINDLESS + r" counters?\b"),
    "double": re.compile(r"(?:twice that many [^.]*counters|double the number of [^.]*counters|counters? [^.]*instead|that many plus one)"),
    "trig-put": re.compile(r"whenever (?:you put )?(?:one or more |a |an )?(?:[a-z+/\-0-9]+ )?counters? (?:is|are) put|whenever you put one or more [^.]*counters|whenever you put (?:a|an) [^.]*counters?"),
    "trig-remove": re.compile(r"whenever (?:one or more |a |an |the last )?(?:[a-z+/\-0-9]+ )?counters? (?:is|are) removed|whenever you remove"),
    "count-any": re.compile(r"for each counter on|number of counters on|total number of counters"),
}


def card_text(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def main():
    want = sys.argv[1:]
    hits = {k: [] for k in CLASSES}
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            t = re.sub(r"\([^)]*\)", "", card_text(c)).lower()
            for k, rx in CLASSES.items():
                if rx.search(t):
                    hits[k].append((c["name"], c.get("mana_cost", ""), card_text(c).replace("\n", " | ")))
    if not want:
        for k, v in hits.items():
            print(k, len(v))
        return
    for k in want:
        print(f"=== {k} ({len(hits[k])})")
        for n, mc, t in sorted(hits[k]):
            print(f"- {n} {mc}: {t}")


if __name__ == "__main__":
    main()
