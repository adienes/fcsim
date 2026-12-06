"""Three-card trigger cycles A -> B -> C -> A in which at least one link is a counter of a rare kind.

Same tagging as trigger_cycles.py, plus: a counter link names its kinds (from the condition, or
from the effect when the condition takes any kind; proliferate counts as every kind). Each cycle
starts at an effect that names a rare kind outright and whose next link carries that kind. Drops
once-per-turn triggers and combat-damage conditions.

Usage: python3 trigger_cycles3.py > cycles3.txt
"""
import gzip
import json
import re
import sys
from collections import defaultdict

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import trigger_cycles as T  # noqa: E402

KIND = re.compile(r"([+-]\d+/[+-]\d+|[a-z]+) counters?", re.I)
COMMON = {"+1/+1", "-1/-1", "loyalty", "any"}
STOP = {"a", "an", "one", "two", "three", "that", "those", "more", "the", "x", "of", "many",
        "additional", "each", "another", "its", "their", "no", "or", "and", "four", "five"}


def kinds(s):
    return {m.group(1).lower() for m in KIND.finditer(s)} - STOP


def main():
    trig = []
    with gzip.open(T.DATA, "rt") as f:
        for line in f:
            c = json.loads(line)
            if c.get("legalities", {}).get("commander") != "legal":
                continue
            for cond, eff, once in T.abilities(T.card_text(c)):
                if once or re.search("combat damage", cond, re.I):
                    continue
                cs = {k for k, rx in T.CONDX.items() if rx.search(cond)}
                es = {k for k, rx in T.EFFX.items() if rx.search(eff)}
                if not (cs and es):
                    continue
                ck = kinds(cond) if "ctr" in cs else set()
                ek = kinds(eff) if "ctr" in es else set()
                if "ctr" in es and re.search("proliferate", eff, re.I):
                    ek.add("*")
                trig.append((c["name"], cs, es, cond, eff, ck, ek))

    def links(a, b):
        out = []
        for k in a[2] & b[1]:
            if k != "ctr":
                out.append(k)
                continue
            if b[5] and a[6] and not (b[5] & a[6]) and "*" not in a[6]:
                continue
            ks = (b[5] - {"*"}) or (a[6] - {"*"}) or {"any"}
            out.append("ctr:" + ",".join(sorted(ks)))
        return out

    idx = defaultdict(list)
    for t in trig:
        for k in t[1]:
            idx[k].append(t)
    nxt = {}
    for i, a in enumerate(trig):
        cand = {}
        for k in a[2]:
            for b in idx[k]:
                if b[0] == a[0]:
                    continue
                ls = links(a, b)
                if ls:
                    cand[id(b)] = (b, ls)
        nxt[id(a)] = list(cand.values())
    def rare_link(l):
        return l.startswith("ctr:") and not set(l[4:].split(",")) <= COMMON

    seen = set()
    for a in trig:
        # start each cycle at an effect that names a rare kind outright (not via proliferate)
        if not (a[6] - COMMON - {"*"}):
            continue
        for b, lab in nxt[id(a)]:
            if not any(rare_link(l) for l in lab):
                continue
            for c, lbc in nxt[id(b)]:
                if c[0] in (a[0], b[0]):
                    continue
                lca = links(c, a)
                if not lca:
                    continue
                key = frozenset((a[0], b[0], c[0]))
                if key in seen:
                    continue
                seen.add(key)
                print(f"{a[0]} -[{'|'.join(lab)}]-> {b[0]} -[{'|'.join(lbc)}]-> {c[0]} -[{'|'.join(lca)}]->")
                for t in (a, b, c):
                    print(f"    {t[0]}: When {t[3][:80]}, {t[4][:140]}")


if __name__ == "__main__":
    main()
