"""Goldfish: how often the Irulan + Sands of Time deck can win by a given turn, with no opponents interacting.

usage: python3 -I goldfish.py [--trials N] [--seed S] [--variant NAME] [--sands-first]
       (variants: see VARIANTS; --sands-first makes the pilot get Sands out before any other line)

The deck is modelled as its engine cards plus blanks (removal, stax, protection: cards that take a
slot but don't build a win). A greedy pilot each turn plays a land, casts mana that pays for itself,
then works on the win line it is closest to finishing: it casts that line's pieces from hand, or
casts a tutor for a missing piece. Irulan comes from the command zone.

Win lines (all need Irulan on the battlefield since the turn before, unless noted):
  sands   Sands of Time + a copier + a payoff, all on the battlefield since the turn before; wins in
          the upkeep. Payoffs: a bank (Coalition Relic, a storage land), Psychosis Crawler or
          Laboratory Maniac with Irulan; Tezzeret's Simulacrum or Walking Ballista without her.
  mom     Mind Over Matter: tap Irulan, discard to untap her; draw out, then Thassa's Oracle.
  kraken  Tolarian Kraken + Palladium Myr (the Myr since the turn before) and 2 more mana.
  troi    Troi, Winging It + Dire Undercurrents; Irulan's tap on your turn starts it.
  doom    Doctor Doom, Unrivaled (since the turn before) + Demonic Consultation; no Irulan needed.

Simplifications: generic mana (colours ignored); a draw every turn; Irulan digs two cards a turn from
the second turn after she is cast; the mulligan keeps 2 to 5 lands (the first mulligan is free);
Mana Vault and the Monoliths make mana once until Sands is out, then every turn.
"""
import random, sys
from collections import Counter

A, C, E, L, T, S, B = "artifact", "creature", "enchantment", "land", "tutor", "spell", "blank"
CARDS = {
    "Land": dict(kind=L, mana=1),
    "Ancient Tomb": dict(kind=L, mana=2),
    "Mishra's Workshop": dict(kind=L, workshop=3),
    "Inventors' Fair": dict(kind=L, mana=1, fair=True),
    "Dreadship Reef": dict(kind=L, mana=1, bank=True),
    "Calciform Pools": dict(kind=L, mana=1, bank=True),
    "Mage-Ring Network": dict(kind=L, mana=1, bank=True),
    "Sol Ring": dict(kind=A, cost=1, rock=2),
    "Mana Vault": dict(kind=A, cost=1, rock=3, oneshot=True),
    "Grim Monolith": dict(kind=A, cost=2, rock=3, oneshot=True),
    "Basalt Monolith": dict(kind=A, cost=3, rock=3, oneshot=True),
    "Arcane Signet": dict(kind=A, cost=2, rock=1),
    "Talisman": dict(kind=A, cost=2, rock=1),
    "Mind Stone": dict(kind=A, cost=2, rock=1),
    "Coalition Relic": dict(kind=A, cost=3, rock=1, bank=True),
    "Palladium Myr": dict(kind=A, cost=3, creature=True, sick=True),
    "Sands of Time": dict(kind=A, cost=4),
    "Abstruse Archaic": dict(kind=C, cost=4, copier=True, sick=True),
    "Gogo, Master of Mimicry": dict(kind=C, cost=3, copier=True, sick=True),
    "Strionic Resonator": dict(kind=A, cost=2, copier=True),
    "Lithoform Engine": dict(kind=A, cost=4, copier=True),
    "Tezzeret's Simulacrum": dict(kind=A, cost=3, sick=True, creature=True),
    "Walking Ballista": dict(kind=A, cost=2, lib_mv=0, no_bf_tutor=True, creature=True),
    "Psychosis Crawler": dict(kind=A, cost=5, creature=True),
    "Laboratory Maniac": dict(kind=C, cost=3),
    "Mind Over Matter": dict(kind=E, cost=6),
    "Tolarian Kraken": dict(kind=C, cost=6),
    "Troi, Winging It": dict(kind=C, cost=4),
    "Dire Undercurrents": dict(kind=E, cost=5),
    "Doctor Doom, Unrivaled": dict(kind=C, cost=4, sick=True),
    "Demonic Consultation": dict(kind=S, cost=1),
    "Demonic Tutor": dict(kind=T, cost=2, how="hand", find="any"),
    "Grim Tutor": dict(kind=T, cost=3, how="hand", find="any"),
    "Vampiric Tutor": dict(kind=T, cost=1, how="top", find="any"),
    "Imperial Seal": dict(kind=T, cost=1, how="top", find="any"),
    "Enlightened Tutor": dict(kind=T, cost=1, how="top", find="artench"),
    "Fabricate": dict(kind=T, cost=3, how="hand", find="artifact"),
    "Whir of Invention": dict(kind=T, cost=3, how="bf", find="artifact", plus_mv=True, improvise=True),
    "Transmute Artifact": dict(kind=T, cost=2, how="bf", find="artifact", sac=True, pay_diff=True),
    "Reshape": dict(kind=T, cost=2, how="bf", find="artifact", sac=True, plus_mv=True),
    "Tezzeret the Seeker": dict(kind=T, cost=5, how="bf", find="artifact", max_mv=4),
    "Perplex": dict(kind=T, cost=3, how="hand", find="mv4"),
    "Muddle the Mixture": dict(kind=T, cost=3, how="hand", find="mv2"),
    "Tribute Mage": dict(kind=T, cost=3, how="hand", find="mv2art"),
    "Trophy Mage": dict(kind=T, cost=3, how="hand", find="mv3art"),
    "Mystical Tutor": dict(kind=T, cost=1, how="top", find="instsorc"),
    "Merchant Scroll": dict(kind=T, cost=2, how="hand", find="blueinstant"),
    "Brainstorm": dict(kind=T, cost=1, dig=3),
    "Ponder": dict(kind=T, cost=1, dig=3),
    "Preordain": dict(kind=T, cost=1, dig=3),
    "Blank": dict(kind=B, cost=99),
}
COPIERS = ["Strionic Resonator", "Gogo, Master of Mimicry", "Abstruse Archaic", "Lithoform Engine"]
BANK_LANDS = ["Dreadship Reef", "Calciform Pools", "Mage-Ring Network"]
PAYOFFS = ["Walking Ballista", "Coalition Relic", "Tezzeret's Simulacrum", "Laboratory Maniac", "Psychosis Crawler"]

LANDS = ["Land"] * 24 + ["Ancient Tomb", "Mishra's Workshop", "Inventors' Fair"] + BANK_LANDS
FASTMANA = ["Sol Ring", "Mana Vault", "Grim Monolith", "Basalt Monolith"]
ROCKS = FASTMANA + ["Arcane Signet", "Talisman", "Talisman", "Talisman", "Mind Stone", "Coalition Relic"]
SANDS = ["Sands of Time"] + COPIERS + [p for p in PAYOFFS if p != "Coalition Relic"]
IRULAN_LINES = ["Mind Over Matter", "Tolarian Kraken", "Palladium Myr"]
EXTRA_LINES = ["Troi, Winging It", "Dire Undercurrents", "Doctor Doom, Unrivaled", "Demonic Consultation"]
TUTORS = ["Demonic Tutor", "Grim Tutor", "Vampiric Tutor", "Imperial Seal", "Enlightened Tutor",
          "Fabricate", "Whir of Invention", "Transmute Artifact", "Reshape", "Tezzeret the Seeker",
          "Perplex", "Muddle the Mixture", "Tribute Mage", "Trophy Mage"]

VARIANTS = {
    "sands": LANDS + ROCKS + SANDS + TUTORS,
    "irulan": LANDS + ROCKS + SANDS + IRULAN_LINES + TUTORS,
    "full": LANDS + ROCKS + SANDS + IRULAN_LINES + EXTRA_LINES + TUTORS,
    "full-no-tutors": LANDS + ROCKS + SANDS + IRULAN_LINES + EXTRA_LINES,
    "irulan-no-tutors": LANDS + ROCKS + SANDS + IRULAN_LINES,
    "irulan-no-fast": [("Land" if c in ("Ancient Tomb", "Mishra's Workshop") else c) for c in LANDS]
                      + [c for c in ROCKS if c not in FASTMANA] + SANDS + IRULAN_LINES + TUTORS,
    "sands+mom": LANDS + ROCKS + SANDS + ["Mind Over Matter"] + TUTORS,
    "sands+kraken": LANDS + ROCKS + SANDS + ["Tolarian Kraken", "Palladium Myr"] + TUTORS,
    "irulan+chain": LANDS + ROCKS + SANDS + IRULAN_LINES + TUTORS + ["Mystical Tutor", "Merchant Scroll"],
    "irulan+cantrips": LANDS + ROCKS + SANDS + IRULAN_LINES + TUTORS + ["Brainstorm", "Ponder", "Preordain"],
    "irulan+both": LANDS + ROCKS + SANDS + IRULAN_LINES + TUTORS + ["Mystical Tutor", "Merchant Scroll",
                                                                     "Brainstorm", "Ponder", "Preordain"],
    "full-no-fast": [("Land" if c in ("Ancient Tomb", "Mishra's Workshop") else c) for c in LANDS]
                    + [c for c in ROCKS if c not in FASTMANA] + SANDS + IRULAN_LINES + EXTRA_LINES + TUTORS,
}


def card(n):
    return CARDS[n]


def cost(n):
    return card(n).get("cost", 0)


def mvlib(n):
    return card(n).get("lib_mv", cost(n))


def is_art(n):
    return card(n)["kind"] == A


def finds(tut, target):
    return {
        "any": True,
        "artifact": is_art(target),
        "artench": card(target)["kind"] in (A, E),
        "mv4": mvlib(target) == 4,
        "mv2": mvlib(target) == 2,
        "mv2art": is_art(target) and mvlib(target) == 2,
        "mv3art": is_art(target) and mvlib(target) == 3,
        "instsorc": target in INSTSORC_TUTORS,
        "blueinstant": target in ("Whir of Invention", "Perplex", "Muddle the Mixture"),
    }[card(tut)["find"]]


INSTSORC_TUTORS = {"Demonic Tutor", "Grim Tutor", "Vampiric Tutor", "Imperial Seal", "Enlightened Tutor",
                   "Fabricate", "Whir of Invention", "Transmute Artifact", "Reshape", "Perplex", "Muddle the Mixture",
                   "Demonic Consultation"}


class Game:
    def __init__(self, rng, deck, sands_first=False):
        self.rng, self.lib, self.deckset, self.sands_first = rng, list(deck), set(deck), sands_first
        rng.shuffle(self.lib)
        self.hand, self.lands, self.bf, self.topset = [], [], [], set()
        self.cast_turn, self.irulan, self.sands_since, self.spent = {}, None, None, set()
        self.mana = self.wmana = 0
        out = {
            "sands": [["Sands of Time"], COPIERS, PAYOFFS + BANK_LANDS],
            "mom": [["Mind Over Matter"]],
            "kraken": [["Tolarian Kraken"], ["Palladium Myr"]],
            "troi": [["Troi, Winging It"], ["Dire Undercurrents"]],
            "doom": [["Doctor Doom, Unrivaled"], ["Demonic Consultation"]],
        }
        self.lines = {k: [[x for x in s if x in self.deckset] for s in v] for k, v in out.items()
                      if all(any(x in self.deckset for x in s) for s in v)}

    def draw(self, n=1):
        for _ in range(n):
            if self.lib:
                c = self.lib.pop()
                self.topset.discard(c)
                self.hand.append(c)

    def mulligan(self):
        for size in (7, 7, 6, 5):
            self.lib += self.hand
            self.hand = []
            self.rng.shuffle(self.lib)
            self.draw(7)
            lands = sum(card(c)["kind"] == L for c in self.hand)
            if 2 <= lands <= 5 or size == 5:
                for _ in range(7 - size):
                    pick = next((c for c in self.hand if c == "Blank"), None) or max(
                        self.hand, key=lambda c: card(c)["kind"] == L)
                    self.hand.remove(pick)
                    self.lib.insert(0, pick)
                return

    def on(self, n, t=None, since=False):
        if n not in self.bf and n not in self.lands:
            return False
        return not since or self.cast_turn.get(n, 99) < t

    def held(self, n):
        return n in self.bf or n in self.lands or n in self.hand or n in self.topset

    def missing(self, slots):
        return [s for s in slots if not any(self.held(x) for x in s)]

    def won_upkeep(self, t):
        if not (self.sands_since is not None and self.sands_since < t):
            return False
        if not any(self.on(c, t, since=True) for c in COPIERS):
            return False
        if self.on("Tezzeret's Simulacrum", t, since=True) or self.on("Walking Ballista"):
            return True
        if self.irulan is not None and self.irulan < t:
            return any(self.on(c) for c in ["Coalition Relic", "Psychosis Crawler", "Laboratory Maniac"] + BANK_LANDS)
        return False

    def won_main(self, t):
        irulan = self.irulan is not None and self.irulan < t
        if irulan and self.on("Mind Over Matter"):
            return True
        if irulan and self.on("Tolarian Kraken") and self.on("Palladium Myr", t, since=True) and self.mana >= 2:
            return True
        if irulan and self.on("Troi, Winging It") and self.on("Dire Undercurrents"):
            return True
        if self.on("Doctor Doom, Unrivaled", t, since=True) and "Demonic Consultation" in self.hand and self.mana >= 1:
            return True
        return False

    def pay(self, n, artifact):
        w = min(self.wmana, n) if artifact else 0
        if self.mana + w < n:
            return False
        self.wmana -= w
        self.mana -= n - w
        return True

    def afford(self, n, artifact):
        return self.mana + (self.wmana if artifact else 0) >= n

    def put(self, c, t):
        self.bf.append(c)
        self.cast_turn[c] = t
        r = card(c).get("rock")
        if r:
            if card(c).get("oneshot"):
                self.spent.add(c)
            self.mana += r
        if c == "Sands of Time" and self.sands_since is None:
            self.sands_since = t

    def cast(self, c, t):
        if c not in self.hand or not self.pay(cost(c), is_art(c)):
            return False
        self.hand.remove(c)
        self.put(c, t)
        return True

    def tutor_for(self, wanted, t):
        # second-order targets: a tutor in the library that would find a wanted card
        lib_tutors = [c for c in set(self.lib) if card(c)["kind"] == T and "find" in card(c)
                      and c not in self.topset and any(finds(c, w) for w in wanted if w in self.lib)]
        for tut in sorted((c for c in self.hand if card(c)["kind"] == T), key=cost):
            ex = card(tut)
            if ex.get("dig"):
                if self.afford(cost(tut), False):
                    self.pay(cost(tut), False)
                    self.hand.remove(tut)
                    top = self.lib[-ex["dig"]:]
                    hit = next((c for c in reversed(top) if c in wanted), None) or \
                          next((c for c in reversed(top) if c in lib_tutors), None) or top[-1] if top else None
                    if hit:
                        self.lib.remove(hit)
                        self.topset.discard(hit)
                        self.hand.append(hit)
                    return True
                continue
            for target in list(wanted) + lib_tutors:
                if target not in self.lib or target in self.topset or not finds(tut, target):
                    continue
                if ex.get("max_mv") and cost(target) > ex["max_mv"]:
                    continue
                if ex["how"] == "bf" and (card(target).get("no_bf_tutor") or card(target)["kind"] == L):
                    continue
                n, sac = cost(tut), None
                if ex.get("sac"):
                    rocks = [c for c in self.bf if card(c).get("rock") and c != "Coalition Relic"]
                    if not rocks:
                        continue
                    sac = min(rocks, key=lambda c: (0 if c in self.spent else card(c)["rock"], -cost(c)))
                    if ex.get("pay_diff"):
                        n += max(0, cost(target) - cost(sac))
                if ex.get("plus_mv"):
                    n += cost(target)
                if ex.get("improvise"):
                    n = max(3, n - sum(1 for c in self.bf if is_art(c) and not card(c).get("rock")))
                if not self.afford(n, False):
                    continue
                self.pay(n, False)
                self.hand.remove(tut)
                if sac:
                    self.bf.remove(sac)
                self.lib.remove(target)
                if ex["how"] == "hand":
                    self.hand.append(target)
                elif ex["how"] == "top":
                    self.lib.append(target)
                    self.topset.add(target)
                else:
                    self.put(target, t)
                return True
        if "Inventors' Fair" in self.lands and sum(is_art(c) for c in self.bf) >= 3 and self.afford(5, False):
            for target in wanted:
                if is_art(target) and target in self.lib and target not in self.topset:
                    self.pay(5, False)
                    self.lands.remove("Inventors' Fair")
                    self.lib.remove(target)
                    self.hand.append(target)
                    return True
        return False

    def sands_needed_now(self):
        return not self.held("Sands of Time")

    def best_line(self):
        best = None
        if self.sands_first and self.sands_since is None and "sands" in self.lines:
            slots = self.lines["sands"]
            return "sands", slots, self.missing(slots)
        for name, slots in self.lines.items():
            miss = self.missing(slots)
            todo = sum(min(cost(x) for x in s) for s in slots if not any(self.on(x) for x in s))
            score = (len(miss), todo)
            if best is None or score < best[0]:
                best = (score, name, slots, miss)
        return best[1:]

    def turn(self, t):
        if self.won_upkeep(t):
            return True
        self.draw()
        if self.irulan is not None and self.irulan < t - 1:
            self.draw(2)
        if self.sands_since is not None and self.sands_since < t:
            self.spent.clear()
        lands = [c for c in self.hand if card(c)["kind"] == L]
        if lands:
            name, slots, miss = self.best_line()
            def score(c):
                ex = card(c)
                s = ex.get("mana", 0) + ex.get("workshop", 0)
                if ex.get("bank") and name == "sands" and not any(self.on(x) for x in slots[2]):
                    s += 10
                if ex.get("fair") and miss:
                    s += 5
                return s
            c = max(lands, key=score)
            self.hand.remove(c)
            self.lands.append(c)
            self.cast_turn[c] = t
        self.mana = sum(card(c).get("mana", 0) for c in self.lands)
        self.wmana = sum(card(c).get("workshop", 0) for c in self.lands)
        for c in self.bf:
            ex = card(c)
            if ex.get("rock"):
                if ex.get("oneshot"):
                    if c in self.spent:
                        continue
                    self.spent.add(c)
                self.mana += ex["rock"]
            if c == "Palladium Myr" and self.cast_turn[c] < t:
                self.mana += 2
        for _ in range(40):
            if self.won_main(t):
                return True
            if not self.act(t):
                break
        return self.won_main(t)

    def act(self, t):
        h = self.hand
        for c in ("Sol Ring", "Mana Vault", "Grim Monolith"):
            if c in h and self.afford(cost(c), True):
                return self.cast(c, t)
        name, slots, miss = self.best_line()
        if self.sands_first and self.sands_since is None:
            if "Sands of Time" in h and self.afford(4, True):
                return self.cast("Sands of Time", t)
            if self.sands_needed_now() and self.tutor_for(["Sands of Time"], t):
                return True
        if name != "doom" and self.irulan is None and self.afford(4, False) and not (
                name == "sands" and "Sands of Time" in h and self.afford(4, True)):
            self.pay(4, False)
            self.irulan = t
            return True
        for s in slots:
            if any(self.on(x) for x in s):
                continue
            for x in sorted((x for x in s if x in h and card(x)["kind"] not in (S, L)), key=cost):
                if self.afford(cost(x), is_art(x)):
                    return self.cast(x, t)
        if miss and self.tutor_for([x for s in miss for x in s], t):
            return True
        if self.irulan is None and self.afford(4, False):
            self.pay(4, False)
            self.irulan = t
            return True
        for c in ("Arcane Signet", "Talisman", "Mind Stone", "Coalition Relic", "Basalt Monolith", "Palladium Myr"):
            if c in h and self.afford(cost(c), True):
                return self.cast(c, t)
        return False


def run(trials, seed, variant, sands_first=False):
    deck = list(VARIANTS[variant])
    blanks = 99 - len(deck)
    deck += ["Blank"] * blanks
    rng = random.Random(seed)
    sands_by, win_by = Counter(), Counter()
    for _ in range(trials):
        g = Game(rng, deck, sands_first)
        g.mulligan()
        for t in range(1, 11):
            if g.turn(t):
                win_by[t] += 1
                break
        if g.sands_since is not None:
            sands_by[g.sands_since] += 1
    cum = lambda c, u: sum(v for k, v in c.items() if k <= u) / trials
    print(f"variant {variant}{' (Sands first)' if sands_first else ''}: {trials} games, seed {seed}, {blanks} blank slots")
    print("turn   Sands out by end of turn   won by turn")
    for t in range(3, 11):
        print(f"{t:>4}   {cum(sands_by, t):>12.0%}             {cum(win_by, t):>6.0%}")


if __name__ == "__main__":
    a = sys.argv[1:]
    get = lambda k, d: a[a.index(k) + 1] if k in a else d
    run(int(get("--trials", 20000)), int(get("--seed", 1)), get("--variant", "full"), "--sands-first" in a)
