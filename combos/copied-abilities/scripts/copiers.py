"""List the cards that copy abilities, reduce what abilities cost, or let you pay for them otherwise.

usage: python3 copiers.py [CLASS ...] [--since YYYY-MM-DD] [--count]
Classes (default all): copy_act, copy_trig, copy_any, trig_double, act_reduce, act_alt,
act_extra, act_free, loyalty, untap_free.
Prints, per card: class, name, mana cost, released_at, and the matching sentence(s).
Run from the repo root.
"""
import gzip
import json
import re
import sys
from collections import Counter

DATA = "data/scryfall/oracle-cards.jsonl.gz"

CLASSES = {
    # copy an activated ability (or "an ability" generally)
    "copy_act": r"copy (?:target|that|it|the|this|each|those)?\s*(?:activated |loyalty )?abilit|copy target activated|copy (?:that|the) (?:activated )?ability|copies? of (?:that|the|those) abilit|copy it\b(?=[^.]*abilit)",
    # copy a triggered ability
    "copy_trig": r"copy (?:target|that|each|the)? ?(?:activated or )?triggered abilit",
    # "an ability" copied in other words: "that ability resolves twice", "activate it again"
    "copy_any": r"abilit[^.]*(?:an additional time|twice|resolves? again)|activate (?:that|it|the) ability again|repeat (?:that|this) process",
    # static trigger doublers
    "trig_double": r"triggers? an additional time|trigger (?:an additional|twice)",
    # abilities cost less
    "act_reduce": r"abilit[^.]*cost[^.]*less to activate|less to activate|abilit[^.]*costs? \{[^}]+\} (?:less|more)|reduce[^.]*cost[^.]*abilit|abilit[^.]*cost[^.]*reduc",
    # pay for abilities in other ways
    "act_alt": r"(?:rather than pay|instead of paying|may pay)[^.]*(?:activat|abilit)|(?:activat|abilit)[^.]*(?:rather than pay|instead of paying)|abilit[^.]*as though it had|convoke[^.]*abilit|abilit[^.]*convoke|improvise[^.]*abilit|spend [^.]*(?:to activate|activat)",
    # activate more times than allowed
    "act_extra": r"activate[^.]*(?:an additional time|additional times|any number of times|twice each turn|more than once)|(?:once each turn|only once)[^.]*(?:doesn't|don't|no longer) apply",
    # activate for free / without paying
    "act_free": r"without paying[^.]*abilit|abilit[^.]*without paying|abilit[^.]*cost \{0\}|abilit[^.]*costs? nothing|equip \{0\}|ignore[^.]*cost[^.]*abilit|abilit[^.]*ignor[^.]*cost|activate[^.]*without (?:tapping|paying)|\{T\} in (?:its|their|the) cost",
    # loyalty abilities
    "loyalty": r"loyalty abilit",
    # untap without paying, or {Q} etc. (abilities with tap symbol made free)
    "untap_free": r"abilit[^.]*\{T\}[^.]*(?:rather|instead|without)|tap symbol",
}


def text_of(c):
    if c.get("oracle_text"):
        return c["oracle_text"]
    return "\n".join(f.get("oracle_text", "") for f in c.get("card_faces", []))


def sentences(t):
    return [s.strip() for s in re.split(r"(?<=[.!])\s+|\n", t) if s.strip()]


def main():
    args = sys.argv[1:]
    since = None
    if "--since" in args:
        since = args[args.index("--since") + 1]
        args = [a for a in args if a not in ("--since", since)]
    count = "--count" in args
    args = [a for a in args if a != "--count"]
    want = args or list(CLASSES)
    pats = {k: re.compile(CLASSES[k], re.I) for k in want}
    tally = Counter()
    with gzip.open(DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            if since and (c.get("reprint") or c.get("released_at", "") < since):
                continue
            t = re.sub(r"\([^)]*\)", "", text_of(c)).replace(c["name"], "~")
            for k, p in pats.items():
                hits = [s for s in sentences(t) if p.search(s)]
                if hits:
                    tally[k] += 1
                    if not count:
                        print(f"[{k}] {c['name']} {c.get('mana_cost','')} {c.get('released_at','')} edh{c.get('edhrec_rank')}")
                        for s in hits:
                            print("    " + s[:300])
    if count:
        for k in want:
            print(k, tally[k])


if __name__ == "__main__":
    main()
