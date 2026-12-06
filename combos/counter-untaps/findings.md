# Findings: untaps keyed on counters (round 9, 2026-12-06)

Seed: every untap that checks for counters, and the mana permanents that carry counters, joined with
everything that can repeat the untap. Round 8 worked outward from the copiers; this round works outward
from the untaps. Spellbook counts are from 2026-12-06.

The seed is thin: six cards untap by counters, and the finds are copier swaps of round 8's Echo +
Xolatoyac. They are folded into existing README rows rather than given rows of their own.

**Rules used throughout**
- A copy of an ability isn't activated (Gogo ruling 2025-06-06), so "only once each turn" binds only
  the original.
- A copy's source is the original ability's source (Dynamo, Strionic and Gogo rulings).
- Xolatoyac untaps "each permanent you control with a counter on it": artifacts and lands as well as
  creatures, and any kind of counter.
- The Thirteenth Doctor's untap applies to creatures only, with any kind of counter (ruling
  2023-10-13).

No piece below is a Game Changer; each two-card infinite is bracket 3.

## 1. The Peregrine Dynamo + Xolatoyac, the Smiling Flood (variant of round 8's Echo + Xolatoyac)

| Piece | Cost | Price | variantCount |
| --- | --- | --- | --- |
| The Peregrine Dynamo | {3}, legendary artifact creature 1/5, haste | $2.23 | 98 |
| Xolatoyac, the Smiling Flood | {4}{G}{U}, legendary creature 6/6 | $1.27 | 0 |
| Setup: any counter on Dynamo (Snakeskin Veil, an oil counter, Rishkar's ETB) | | $0.28 for Veil | generic |

Colour identity GU. Total mana value 9 (10 with Snakeskin Veil). Price $3.50. Highest variantCount 98.
Speed: your end step, same turn (Dynamo has haste).

**Text** (rechecked)
- Dynamo: "Haste. {1}, {T}: Copy target activated or triggered ability you control from another
  legendary source that's not a commander. You may choose new targets for the copy."
- Xolatoyac: "Whenever Xolatoyac enters or attacks, put a flood counter on target land. … At the
  beginning of your end step, untap each permanent you control with a counter on it."

**Start.** Your end step. Xolatoyac on the battlefield and not your commander. Dynamo untapped, with a
counter. Countered mana permanents making M ≥ 2: two flooded lands, or one flooded land plus a vivid
land, an Everflowing Chalice, a storage land, or a depletion land that has already tapped.

**Loop** (two flooded lands)

| Step | Action | Pool |
| --- | --- | --- |
| 1 | Xolatoyac's end-step trigger goes on the stack. | 0 |
| 2 | Holding priority, tap both flooded lands. | 2 |
| 3 | Dynamo: pay {1}, tap it, target the trigger. | 1 |
| 4 | The copy resolves and untaps Dynamo and both lands. | 1 |
| 5 | Repeat 2–4: +1 a pass, M − 1 in general. | n |

Let the original resolve to stop. **Produces:** unlimited mana in the end step and unlimited untaps
of every permanent you control with a counter; optional.

**Novelty.** `card:"The Peregrine Dynamo" card:"Xolatoyac, the Smiling Flood"`: no results
(rechecked). Web: nothing. Dynamo carries "Card that Copies Abilities", but Spellbook has no feature
for "untaps permanents with counters"; the only combo producing "Infinite untap of creatures you
control with counters on them" is 296-6657.

**Competes with**
- Echo + Xolatoyac (round 8, unlisted) beats it on almost every count: Xolatoyac can be the commander,
  Echo is in 0 combos against 98, and costs $0.20 against $2.23. Dynamo wins only on haste.
- Strionic Resonator + Unstoppable Plan (2751-6286, U, popularity 2,989): Dynamo wins on cost per copy
  ({1} against {2}) and on flooded basics as the mana; loses on colours and mana value (9 against 5).
- The Thirteenth Doctor + Gogo (296-6657, GU, popularity 360): Dynamo wins on cost per copy, lands
  rather than mana creatures, and haste.

**Verdict:** a narrow variant, noted in the Echo + Xolatoyac row of the README.

## 2. Strionic Resonator + Xolatoyac (generic: Strionic is in 163 combos)

| Piece | Cost | Price | variantCount |
| --- | --- | --- | --- |
| Strionic Resonator | {2} artifact | $7.10 | 163 |
| Xolatoyac | {4}{G}{U} | $1.27 | 0 |
| Setup: a counter on Strionic (Surge Node; Coretapper; Energy Chamber; Power Conduit; Ozolith) | | $0.27 for Surge Node | |

Colour identity GU. Mana value 8 (9 with Surge Node). Your end step, same turn.

**Loop.** As entry 1, but Strionic pays {2}; the copy untaps Strionic (it has a counter) with the
countered lands. Net M − 2 a pass, so it gains with three flooded lands. Lithoform Engine works the
same way (315 combos).

**Novelty:** `card:"Strionic Resonator" card:"Xolatoyac, the Smiling Flood"` returns 0. The land-based
analogue of Strionic + Unstoppable Plan (2751-6286). Round 8's seeds log ruled it out ("the untap misses
the artifact"); that holds for The Thirteenth Doctor, Moraug and Unswerving Sloth, not Xolatoyac.
Low value: Strionic is above 150.

## 3. Weak passes

- **Echo + The Thirteenth Doctor + Rishkar, Peema Renegade** (GU, mana value 9; your end step, T+1).
  Rishkar: "When Rishkar enters, put a +1/+1 counter on each of up to two target creatures. Each
  creature you control with a counter on it has '{T}: Add {G}.'" Any counter kind counts, and Rishkar
  may target itself. With counters on all three, the Doctor and Rishkar tap for {G}{G}, Echo pays {1},
  and the copy untaps all three: +1 a pass, +1 more for every other countered creature. Rishkar's ETB
  places two of the counters; the third comes from Paradox or a creature that enters with a counter.
  Rishkar 46 (no features); `card:"Rishkar, Peema Renegade" card:"The Thirteenth Doctor"` 0. An
  instance of round 8's Echo + Thirteenth row, noted there: no mana creature needed.
- **The Peregrine Dynamo + The Thirteenth Doctor + creatures with counters making 2+** (GU): a variant
  of Gogo + 13th; the Doctor can't be the commander, and Echo + 13th beats it apart from haste.
- **Mister Fantastic + Xolatoyac** (WURG, mana value 9; your end step, T+1). "{R}{G}{W}{U}, {T}: Copy
  target triggered ability you control twice." 2M − 4 an activation, a gain with M ≥ 3 if the flooded
  lands cover R, G and W. Variant of Mister Fantastic + Unstoppable Plan (6286-7163). Four colours.

## Payoffs for the Xolatoyac loops

Outlets, not new combos; each is untapped every pass because it carries a counter.

- **Storage lands** (Saprazzan Cove, Sand Silos, Rushwood Grove, Hollow Trees, Mage-Ring Network):
  bank one storage counter a pass in the end step, then remove them all for unlimited mana in your
  next main phase. This turns end-step-only mana into sorcery-speed mana.
- **Karn's Bastion, flooded** ({4}, {T}: proliferate): unlimited proliferate.
- **Twitching Doll:** a nest counter each tap, then that many 2/2 Spiders.
- **Y'shtola Rhul:** each copy of its end-step trigger blinks a creature (extra end step only in the
  first).
- **Mana sinks and damage:** a pinger with any counter, Walking Ballista, instant X spells.

## Beaten outright

| Unlisted combo | Beaten by |
| --- | --- |
| Gogo or Adric + Xolatoyac | Echo + Xolatoyac; Dynamo + Xolatoyac |
| Lithoform Engine + Xolatoyac | Strionic + Xolatoyac; Lithoform + Plan (listed) |
| Echo + 13th + Twitching Doll (break-even) | Twitching Doll + Freed from the Real (4222-6037) |
| Echo + 13th + Badgermole Cub; Vigean Graftmage + Badgermole Cub + a land tapping for 2 | Badgermole Cub + Freed from the Real (4222-7008) |
| Vigean Graftmage + an earthbend source + Lotus Field | Vigean + Incubation Druid (3990-4019) |
| Elite Arcanist + Unity of Purpose (X = 4) | Elite Arcanist + Dramatic Reversal (2825-4821) |
| Gogo, Adric or Mister Fantastic + Akki Battle Squad | Kiki-Jiki + Akki (618-4367); Helm of the Host + Akki |
| Xolatoyac + Abstruse or Tawnos via Mycosynth Lattice; Weaver via Enchanted Evening; Agatha's Soul Cauldron + Echo + Xolatoyac | Echo + Xolatoyac: 3–4 pieces against 2 |

## Near misses

- **Peter Parker's Camera + Xolatoyac:** only three copies; needs a free film counter a pass.
- **A missing card:** a colourless, artifact or enchantment "untap each permanent with a counter" would
  loop with Abstruse ({1}), Tawnos or Weaver ({G}). None exists.
- **Vigean Graftmage + any copier:** one target per copy, so it can't untap both the copier and a mana
  source.
