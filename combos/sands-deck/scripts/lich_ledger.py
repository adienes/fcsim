"""Drain arithmetic for Starving Revenant + Lich's Mastery: how big must the library be for the
loop alone (or with one outlet) to kill three opponents?

Model: the loop draws L cards (the whole library). Each draw gives one Revenant trigger ("target
opponent loses 1 life and you gain 1 life"), so T = L life is lost by opponents of your choice and
you gain L. Outlets add per-opponent loss E or targeted loss. All opponents die iff
3*E + T >= 3*H (targeted loss is split freely; E hits each opponent).

usage: python3 -I lich_ledger.py
"""

def cfg(L):
    base = dict(T=L, E=0)
    return {
        "Revenant + Mastery": base,
        "+ Psychosis Crawler (each opp -1 per draw)": dict(T=L, E=L),
        "+ Marauding Blight-Priest family (each opp -1 per gain)": dict(T=L, E=L),
        "+ Vito / Sanguine Bond / Enduring Tenacity (target -1 per gain)": dict(T=2 * L, E=0),
        "+ Krang (Revenant triggers twice per draw)": dict(T=2 * L, E=0),
        "+ Gul Dukat, loop on your turn (end step repeats each opp's loss)": dict(T=2 * L, E=0),
        "+ Bloodletter of Aclazotz, loop on your turn (loss doubled)": dict(T=2 * L, E=0),
        "+ Bloodletter + Gul Dukat (your turn)": dict(T=2 * L + 4 * L, E=0),
        "+ Krang + Psychosis Crawler": dict(T=2 * L, E=2 * L),
    }


def min_L(name, H):
    for L in range(0, 400):
        c = cfg(L)[name]
        if 3 * c["E"] + c["T"] >= 3 * H:
            return L
    return None


names = list(cfg(1))
print("Library a commander deck has left (99 cards, 7 in the opening hand, one draw a turn,")
print("no first-turn skip in multiplayer), before extra draws, mills and tutors:")
for turn in (5, 6, 7, 8, 10):
    print(f"  your turn {turn}: {99 - 7 - turn} cards; with 15 milled/surveilled/drawn extra: {99 - 7 - turn - 15}")
print()
print(f"{'configuration':70s} {'min L, opps at 40':>18s} {'at 30':>6s} {'at 20':>6s}")
for n in names:
    print(f"{n:70s} {str(min_L(n, 40)):>18s} {str(min_L(n, 30)):>6s} {str(min_L(n, 20)):>6s}")
