"""Cost of an activated ability under several generic-mana reducers, best order first.

usage: uv run python combos/cost-reducers/scripts/stack.py GENERIC REDUCER [REDUCER ...]
  REDUCER is AMOUNT or AMOUNTf (f = floor: "can't reduce the mana in that cost to less than one
  mana", as on Training Grounds, Heartstone, Biomancer's Familiar, Zirda, Agatha, Forensic
  Gadgeteer, Power Artifact, Convergence of Dominion).
example: stack.py 2 1f 1      -> Forensic Gadgeteer then Mutagen Man on a {2} ability: {0}
         stack.py 2 1 1f      -> same reducers; the order doesn't matter to the answer

CR 601.2f (via 602.2b for abilities): "If multiple cost reductions apply, the player may apply them
in any order." A floor reducer only stops itself at one mana, so the cheapest order applies every
floor reducer first and every unfloored one last. The script tries all orders to show that.
Only generic mana is reduced (CR 118.7a); coloured symbols stay.
"""
import itertools, sys


def apply(generic, order):
    g = generic
    for amt, floor in order:
        if floor:
            g = g if g <= 1 else max(1, g - amt)
        else:
            g = max(0, g - amt)
    return g


def main():
    generic = int(sys.argv[1])
    reds = [(int(r.rstrip("f")), r.endswith("f")) for r in sys.argv[2:]]
    results = {}
    for order in itertools.permutations(reds):
        results[order] = apply(generic, order)
    best = min(results.values())
    for order, g in sorted(results.items(), key=lambda x: x[1]):
        print(" -> ".join(f"-{a}{'f' if f else ''}" for a, f in order), "=", "{%d}" % g)
    print("cheapest:", "{%d}" % best)


if __name__ == "__main__":
    main()
