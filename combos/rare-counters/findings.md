# Combo findings: rare counter types

Seed: counter kinds that only a few Commander-legal cards put or use, and the cards that work on
counters of any kind (proliferate, moving, doubling, removing as a cost, triggers on a counter being
put or removed). Scripts are in `combos/rare-counters/scripts/`; dead ends are in `seeds.md`.

## 1. Foreboding Statue + Freed from the Real + All Will Be One

- **Pieces:** Foreboding Statue {3}, Freed from the Real {2}{U}, All Will Be One {3}{R}{R}. Blue-red,
  total mana value 11, $23.45. No Game Changers.
- **Doll line:** Twitching Doll {1}{G} in place of the Statue, its nest counter in place of the omen
  counter. Temur, total mana value 10, $25.24. Pemmin's Aura can replace Freed from the Real.
- **Start:** the Statue is untapped and not summoning sick, with Freed from the Real attached.
- **Loop** (optional, instant speed):
  1. Tap the Statue for {U}. It gets an omen counter, and All Will Be One triggers.
  2. Pay that {U} to Freed from the Real: the Statue untaps.
  3. The trigger resolves: 1 damage to any target.
  - Net: mana-neutral, 1 damage a pass, so unlimited damage.
- **Rulings and limits:**
  - All Will Be One triggers on counters that a mana ability puts.
  - At your end step, a Statue with 3 or more omen counters transforms, so run the loop before
    then or on an opponent's turn.
- **Novelty: variant.** Spellbook has the Doll loop itself (4222-6037 and 3525-6037), listed as
  making tokens only, but not with All Will Be One as the payoff, and has no combo with Foreboding
  Statue at all. These queries were all empty: Freed + All Will Be One, All Will Be One + Twitching
  Doll, All Will Be One + Pemmin's Aura, Foreboding Statue alone. All 118 All Will Be One variants
  were read. A web search found nothing either.
- **Commander:** Jhoira, Ageless Innovator puts the Statue onto the battlefield from hand, and Freed
  on Jhoira gives 2 damage per {U}. Jhoira + Freed is not in Spellbook either.
- **Bracket:** 3, as a three-card combo (the 2025-10-21 bracket text, unchanged in February 2026,
  gives only turn estimates and "no game-ending combos" at the lower brackets).
- **Confidence:** high.

## Near misses

- **Myojin of Roaring Blades + Urban Daggertooth + Darksteel Plate** (not in Spellbook). Myojin
  removes a counter to deal 7 damage, including to the indestructible Daggertooth, whose enrage
  proliferates the counter back: free damage with no cap. It needs Myojin to have 2 counters first,
  and it is a worse version of the known Daggertooth + Walking Ballista line.
- **Mana rocks that put a counter on themselves when tapped** (Strixhaven Stadium, Hourglass of the
  Lost and four others) could replace the Statue given a repeatable artifact untapper. Not explored.

## Checked and rejected

About 25 candidates, all already in Spellbook, among them Athreos/Denry, all three Myojins, Kate
Stewart + Soultether Golem, All Will Be One with four counter-placing partners, Brad Boimler,
Gemstone Array/Iceberg, Magnanimous Magistrate, Out of the Tombs and Triad of Fates. Two scripted
searches for trigger cycles (2-card: 165 cycles; 3-card: 1,615) found nothing that closed.
