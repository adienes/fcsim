# Findings: values that collapse when a permanent isn't cast (round 8, 2026-12-06)

Seed: round 7's Toph lesson. A number that is 0 (or a mode that is lost) when a permanent enters
without being cast turns a value card into a self-killing or self-returning piece. Also the reverse:
values that are higher when not cast. Spellbook was queried on 2026-12-06.

Spellbook is thorough here: every tagged 0/0 X creature is already paired with Luminous Broodmoth +
Solemnity, Isilu, Mikaeus and the other engines. No combo with all-new pieces passed. One variant did,
from the reverse corner.

## 1. Venser, Visionary Traveler + a persist creature + a free sacrifice outlet (variant)

| Version | Colours | Total MV | Price | Produces |
| --- | --- | --- | --- | --- |
| Venser + Kithkin Spellduster + Blasting Station | WU | 13 | $16.98 | Unlimited damage: wins outright |
| Venser + Kithkin Spellduster (or Twilight Shepherd, Lesser Masticore) + Ashnod's Altar | WU | 13–14 | about $21 | Unlimited colourless mana; ETB, LTB, death and sacrifice triggers |
| Venser + River Kelpie + Ashnod's Altar | WU | 13 | $21.05 | Mana and card draw, bounded by your library |
| Venser + River Kelpie + Altar of Dementia | WU | 12 | $20.79 | Mills 4 and draws 1 a pass, bounded by your library |

**Text** (rechecked)

- Venser, Visionary Traveler ({3}{W}{U} planeswalker, 2026): "Each nontoken creature you control that
  wasn't cast from your hand enters with two additional +1/+1 counters on it." "Venser, Visionary
  Traveler can be your commander."
- Kithkin Spellduster ({4}{W}, 2/3 flier): persist.
- River Kelpie ({3}{U}{U}, 3/3): "Whenever this creature or another permanent enters from a
  graveyard, draw a card." Persist.

**Loop** (Spellduster + Blasting Station)

1. Tap Blasting Station and sacrifice Spellduster: 1 damage. It had no −1/−1 counter, so persist
   triggers.
2. It returns with a −1/−1 counter. It wasn't cast, so Venser adds two +1/+1 counters as it enters,
   and Blasting Station's untap trigger goes on the stack.
3. State-based actions remove one +1/+1 and one −1/−1 counter: one +1/+1 counter remains, no −1/−1.
4. Untap Blasting Station; repeat.

Per pass: +1 damage and one ETB, LTB, death and sacrifice trigger; free; optional. With Ashnod's Altar,
+{C}{C} a pass. River Kelpie's draw is mandatory, so its versions are bounded by your library.

**Rules.** Venser has no rulings yet; this follows Isilu's ruling (2025-11-17: state-based actions
remove +1/+1 and −1/−1 counters in pairs, and persist can return the creature again) and Grumgully's
(2019-10-04: additional counters apply to a creature that would enter with none). You must own the
persist creature (persist returns it under its owner's control). An undying creature breaks it (it
returns with three +1/+1 counters), and so do graveyard hate and Solemnity.

**Novelty: variant.** Venser has 0 Spellbook combos (rechecked). Venser does Denry Klin's job in
Spellbook's Denry Klin + River Kelpie, Glen Elendra, Lesser Masticore, Twilight Shepherd or Kithkin
Spellduster + Ashnod's Altar lines (Denry has 22 combos), and Grumgully's in Grumgully + Kitchen Finks
+ Ashnod's Altar. EDHREC's Venser pages list no combo using Venser; a web search for Venser with
persist cards found nothing.

**Competes with.** Denry Klin + Kelpie or Spellduster + Ashnod's Altar (WU): Denry is cheaper (MV 4,
$1.82). Venser wins on card type (a planeswalker, so creature removal and wipes don't stop it) and has
no "if Denry has counters" condition. Spark Double + Kelpie + Ashnod's Altar (U, popularity 1,879):
Venser wins on being the commander. Heliod + Walking Ballista beats the damage version outright.

**Highest variantCount.** The working pieces: Venser 0, Spellduster 3, Kelpie 19, Twilight Shepherd 24.
The outlet slot is generic: Blasting Station 1,823, Altar of Dementia 2,429, Ashnod's Altar 6,724.

## Near misses

1. **Meathook Massacre II + Solemnity + Azorius Herald** (WUB). MMII: "Whenever a creature you control
   dies, you may pay 3 life. If you do, return that card under your control with a finality counter
   on it." Solemnity stops the finality counter. Azorius Herald: "When this creature enters, you gain
   4 life. When this creature enters, sacrifice it unless {U} was spent to cast it." Returned, it
   gains 4 and sacrifices itself: +1 life and one ETB, LTB and death trigger a pass, optional, no
   outlet. MMII has 0 Spellbook combos and no web write-up. Beaten: Sanguine Bond + Exquisite Blood for
   life, Boromir + Luminous Broodmoth + Solemnity for death triggers. **MMII + Solemnity is an
   uncatalogued engine: every creature you control comes back for 3 life.** It needs a payoff that
   gains 3 or more life per death or ETB.
2. **Court Hussar, Azorius Herald or Patagia Viper + Luminous Broodmoth + Solemnity.** These
   "sacrifice it unless {C} was spent" creatures are untagged lookalikes of Spellbook's "Elder Titans"
   feature (only Uro, Kroxa and Phlage carry it), so the pairings return nothing. Hussar puts your
   whole library in hand without drawing; Herald gains unlimited life; Viper makes unlimited Snakes.
   All mandatory, so they draw the game unless an instant breaks them. Broodmoth (420) and Solemnity
   (513) are generic.
3. **Isilu + Venser + Walking Ballista** (WUB): unlimited damage with no outlet; beaten by Heliod +
   Walking Ballista.
4. **Venser + Aerie Ouphes** (GWU): beaten by Ivy Lane Denizen + Aerie Ouphes.
5. **Toph, Greatest Earthbender + Ashaya + River Kelpie or Flayer of the Hatebound**: round 7's loop
   plus a payoff. Venser breaks the Toph loop (the returning Toph keeps two counters).

## Beaten outright

- Beifong's Bounty Hunters + Emeria Shepherd + a 0/0: beaten by Beifong's Bounty Hunters + Pawn of
  Ulamog.
- Phlage + MMII + Solemnity: beaten by Phlage + Broodmoth + Solemnity.
- Astelli Reclaimer lines: beaten by Sun Titan.
- Coloured X hydras, sunburst and converge 0/0s with Broodmoth + Solemnity, Isilu + Vizier or
  Mikaeus: beaten by the artifact 0/0s Spellbook lists.
- Isilu + Venser + any creature + outlet: beaten by Isilu + Vizier of Remedies.
- MMII + Solemnity + Uro: four colours.

Sources: https://edhrec.com/combos/venser-visionary-traveler ;
https://edhrec.com/commanders/venser-visionary-traveler ; https://edhrec.com/combos/kitchen-finks
