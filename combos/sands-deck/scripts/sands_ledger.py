"""Ledger checks for Sands of Time loops: tap state through an upkeep, pass by pass.

usage: python3 -I sands_ledger.py

Models only what the claims need: each Sands toggle (the original trigger, an extra trigger from Echoes of
Eternity or Paradox Haze, or a copy) flips every artifact, creature and land the active player controls.
Prints:
  1. where the copier (Abstruse Archaic) ends after the upkeep, for each way of finishing the loop, and so
     whether the loop can run again next upkeep;
  2. the parity rule for a permanent with no {T} ability (it only flips), with one Sands trigger and with two;
  3. Halo Fountain: tapped creatures after each toggle when every pass makes a Citizen (Fountain's win
     needs fifteen tapped creatures you control);
  4. Doctor Doom's life ledger: library size against life, with and without Pristine Talisman.
"""


def toggle(state):
    return {k: (not v) for k, v in state.items()}  # True = tapped


def copier_end_state(extra_final_toggles, final_copy_elsewhere):
    """Run k copy passes, then let the remaining triggers resolve. Return the copier's final tapped state."""
    s = {"abstruse": False, "land": False}
    for _ in range(5):            # five passes of the loop
        s["land"] = True          # tap for mana
        s["abstruse"] = True      # {1}, {T}: copy the Sands trigger
        s = toggle(s)             # the copy resolves: both untap
    s["land"] = True              # last mana before letting the triggers go
    if final_copy_elsewhere:
        s["abstruse"] = True      # Abstruse copies some other colourless ability, leaving itself tapped
    for _ in range(1 + extra_final_toggles):   # the original trigger, plus any extra triggers below it
        s = toggle(s)
    return s["abstruse"]


print("1. Copier after the upkeep (True = tapped all turn, so no loop next upkeep):")
for label, extra, elsewhere in [("Sands alone, last copy on Sands", 0, False),
                                ("Sands alone, last activation copies another colourless ability", 0, True),
                                ("Sands + Echoes of Eternity (two triggers), loop off the top one", 1, False),
                                ("Sands + Paradox Haze on you (second upkeep toggles again)", 1, False)]:
    print(f"   {label}: tapped={copier_end_state(extra, elsewhere)}")

print("\n2. A permanent with no {T} ability (only flips) after n toggles in one upkeep:")
for n, label in [(1, "one Sands trigger"), (2, "two triggers (Echoes, Haze or a copy) and nothing else"),
                 (3, "two triggers + one copy (Scientist Supreme or Abstruse)")]:
    for start in (True, False):
        s = {"x": start}
        for _ in range(n):
            s = toggle(s)
        print(f"   {label}: starts {'tapped' if start else 'untapped'} -> ends {'tapped' if s['x'] else 'untapped'}")

print("\n3. Halo Fountain, one Citizen a pass ({W}, {T}, untap a tapped creature), no {T} creatures otherwise:")
creatures = []          # tapped flags; Abstruse is left out (it is tapped by its own cost each pass)
best = []
for p in range(1, 41):
    creatures = [not c for c in creatures]          # the copy resolves; Fountain untaps too
    tapped_now = sum(creatures)
    best.append(tapped_now)
    if tapped_now >= 15:
        print(f"   pass {p}: {tapped_now} tapped creatures after the toggle, {len(creatures)} in all -> "
              "Fountain's {W}{W}{W}{W}{W} win is live (mana pools across passes in one step)")
        break
    if any(creatures):                              # cost: untap a tapped creature
        creatures[creatures.index(True)] = False
    creatures.append(False)                         # the Citizen enters untapped
else:
    print("   never reached 15 in 40 passes:", best)

print("\n4. Doctor Doom loop: each pass draws 1 and loses 1 life; you win when the library is empty.")
for library, life in [(80, 30), (80, 85), (60, 40)]:
    for talisman in (False, True):
        lf, lib, won = life, library, False
        while lf > 0:
            lib -= 1 if lib else 0
            lf -= 1
            if talisman:
                lf += 1       # Pristine Talisman: {T}: add {C}, gain 1 life (it untaps with the rest)
            if lib == 0:
                won = True    # Doom: "Then if your library has no cards in it, you win the game"
                break
        print(f"   library {library}, life {life}, Talisman {talisman}: {'win' if won else 'dead at 0 life'}")
