"""Paired comparison: the same shuffles with and without Vohar's sacrifice. Usage: python3 paired_sac.py BASE FLAG N [allrec], e.g. vohar-list+pilot sacplan3 6000; FLAG is sac,
saclast or sacplanH; allrec makes every tutor recastable (an upper bound)."""
import os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import goldfish as G
from collections import Counter

def play(base, flag, seed, n):
    commander = G.VARIANT_COMMANDER.get(base, "irulan")
    deck = list(G.VARIANTS[base])
    blanks = G.COMMANDERS[commander].get("library", 99) - len(deck)
    deck += [f"Blank (mv {G.BLANK_MVS[i % len(G.BLANK_MVS)]})" for i in range(blanks)]
    out = []
    for i in range(n):
        rng = random.Random(seed * 100000 + i)
        g = G.Game(rng, deck, False, commander)
        g.mull, g.ramp_tutor, g.ramp_first = "speed", 2, 3
        if flag in ("sac", "saclast"):
            g.vsac = True if flag == "sac" else "last"
        if flag.startswith("sacplan"):
            g.vsac, g.horizon = "plan", int(flag[7:] or 2)
        g.mulligan(); g.pregame()
        rnd, won, sact = 1, 99, None
        for t in range(1, 40):
            if g.dead or rnd > 10: break
            g.extra = False
            before = g.sacs
            r = g.turn(t)
            if g.sacs > before and sact is None: sact = rnd
            if r:
                won = rnd
                break
            if not g.extra: rnd += 1
        out.append((won, sact))
    return out

base, flag, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
if "allrec" in sys.argv:
    # upper bound: every tutor in the list could be cast again from the graveyard
    G.NOT_RECAST = set()
    G.INSTSORC_TUTORS |= {c for c, ex in G.CARDS.items() if ex["kind"] == G.T and "find" in ex}
a = play(base, "none", 3, n)
b = play(base, flag, 3, n)
c = Counter()
for (wa, _), (wb, sb) in zip(a, b):
    if sb is not None:
        c["sac games"] += 1
        c["faster"] += wb < wa
        c["slower"] += wb > wa
cum = lambda xs, r: sum(w <= r for w, _ in xs) / len(xs)
print(base, flag, " ".join(sys.argv[4:]), dict(c))
print("  won by round  " + "  ".join(f"r{r} {cum(a, r):.1%}->{cum(b, r):.1%}" for r in (5, 6, 7, 8)))
