# Findings: ability copiers' partner gaps (round 8, 2026-12-06)

Seed: Spellbook builds combos from feature tags, and the ability copiers are tagged unevenly. Echo,
Perceptive Prodigy has no tag and no combos. Each tap copier was tried in every other copier's known
combos (4,187 swaps its source restriction allows; Spellbook lists 539 of them), and creature-source
loops only Echo can close were searched for. Spellbook counts are from 2026-12-06.

**Rules used throughout**

- A copy of an activated ability isn't activated (CR 707.10), so "only once each turn" binds only the
  original.
- The source of a copy is the source of the original ability (Abstruse Archaic and The Peregrine
  Dynamo rulings), so the copier's source restriction applies to the copied card.
- The source of a delayed trigger made by a triggered ability is that ability's source (CR 603.7e).
- A creature copier's {T} needs it under your control since your turn began; The Peregrine Dynamo has
  haste.

Every entry is two dedicated cards plus setup, with no Game Changer: bracket 3.

## 1. Echo, Perceptive Prodigy + Xolatoyac, the Smiling Flood (new)

| Piece | Cost | Price | Spellbook variantCount |
| --- | --- | --- | --- |
| Echo, Perceptive Prodigy | {2}{U}, legendary creature 1/4, vigilance | $0.20 | 0 |
| Xolatoyac, the Smiling Flood | {4}{G}{U}, legendary creature 6/6 | $1.27 | 0 |
| Setup: any counter on Echo (Snakeskin Veil, Battlegrowth) | {G} | $0.28 / $0.06 | generic |

Colour identity GU. Total mana value 9. Price $1.47 for the two cards. Highest variantCount 0.

**Text** (rechecked)

- Xolatoyac: "Whenever Xolatoyac enters or attacks, put a flood counter on target land. That land is
  an Island in addition to its other types for as long as it has a flood counter on it. At the
  beginning of your end step, untap each permanent you control with a counter on it."
- Echo: "Vigilance. {1}, {T}: Copy target activated or triggered ability you control from a creature
  source. You may choose new targets for the copy."

**Start.** Your end step; Xolatoyac on the battlefield; Echo untapped, under your control since the
turn began, with a counter of any kind (vigilance lets it attack earlier and stay untapped); at least
two flooded lands. Xolatoyac's enters trigger floods one; Echo can copy it for {1} with a new target to
flood a second; each attack floods another.

**Loop** (two flooded lands)

| Step | Action | Pool |
| --- | --- | --- |
| 1 | Xolatoyac's end-step trigger goes on the stack. | 0 |
| 2 | Holding priority, tap both flooded lands. | 2 |
| 3 | Echo: pay {1}, tap it, targeting the trigger. | 1 |
| 4 | The copy resolves: Echo and both lands untap. | 1 |
| 5 | Repeat 2–4: +1 a pass (M − 1 with M mana from countered permanents). | n |

Let the original resolve to stop; it untaps everything once more.

**Produces.** Unlimited mana in the end step, blue or whatever the flooded lands make, and unlimited
untaps of every permanent you control with a counter. Outlet: an instant-speed mana sink, or a
countered creature with a tap ability (a pinger with a +1/+1 counter pings once a pass).

**Novelty: new.** Spellbook: Xolatoyac 0 (rechecked), Echo 0; `card:"Gogo, Master of Mimicry"
card:"Xolatoyac, the Smiling Flood"` 0, so the Gogo version is unlisted too. EDHREC's combos in
Xolatoyac decks list only Gogo + Magistrate's Scepter; its commander page lists neither Echo nor Gogo.
A web search found nothing. Round 3 logged this as a near miss ("the copier needs a counter on
itself"), but Spellbook's own The Thirteenth Doctor + Gogo (296-6657) lists "Gogo has a counter on
it" as a prerequisite, so the counter is setup.

**Competes with**

- The Thirteenth Doctor + Gogo (296-6657, popularity 360, GU, highest 80). Echo + Xolatoyac wins on
  cost per pass ({1} against {2}), on its mana (lands Xolatoyac floods, against creatures with
  counters), on specificity (0 against 80) and on price ($1.47 against about $5.45). It loses on mana
  value (Xolatoyac 6 against the Doctor's 3).
- Echo + Fleet Captain Christopher Pike (round 3, U): Pike wins on colours and instant speed;
  Xolatoyac needs no creature that taps for 2 and untaps every countered permanent at once.
- GU's most popular unlimited mana: Staff of Domination + Priest of Titania (1376-2645, popularity
  38,606); Umbral Mantle + Priest (23,031). Their pieces are in 686 and 308 combos.

Not beaten outright. **Counterplay:** removal on Echo or Xolatoyac, removing Echo's counter, Stifle.
**Commander:** Xolatoyac (the face of the Explorers of the Deep precon). **Confidence:** high.

## 2. Echo + Jorn, God of Winter + Thermal Flux or Rimefeather Owl (variant)

| Piece | Cost | Price | variantCount |
| --- | --- | --- | --- |
| Echo, Perceptive Prodigy | {2}{U} | $0.20 | 0 |
| Jorn, God of Winter // Kaldring, the Rimestaff | {2}{G} // {1}{U}{B} | $0.33 | 7 |
| Thermal Flux | {U} instant | $0.33 | 4 |
| or Rimefeather Owl | {5}{U}{U} | $1.97 | 8 |

Colour identity BGU. Mana value 7 with Flux. Price $0.86 with Flux.

- Jorn: "Whenever Jorn attacks, untap each snow permanent you control." (Ruling 2021-02-05: it untaps
  Jorn too.)
- Thermal Flux: "Target nonsnow permanent becomes snow until end of turn" (or the reverse), and draw
  a card at the next upkeep.
- Rimefeather Owl: "{1}{S}: Put an ice counter on target permanent. Permanents with ice counters on
  them are snow."

**Loop.** Echo is snow (Flux this turn, or an ice counter). Attack with Jorn; holding priority, tap
snow lands for 2 or more; Echo pays {1} and copies Jorn's trigger; the copy untaps every snow
permanent, Echo included. +1 a pass with two snow lands.

**Novelty: variant** of Strionic Resonator + Jorn + Thermal Flux (2010-2217-2751, popularity 203),
+ Rimefeather Owl (363), and the Lithoform Engine versions. Jorn's 7 combos have no Echo, Gogo, Adric
or Dynamo; EDHREC and a web search show none.

**Competes with** Strionic + Jorn + Flux: Echo wins on cost per pass ({1} against {2}), specificity (7
against Strionic's 163) and price ($0.20 against $7.10); it loses on being a creature. Jorn can be the
commander. Not beaten outright.

## 3. Abstruse Archaic + Sands of Time (variant)

| Piece | Cost | Price | variantCount |
| --- | --- | --- | --- |
| Abstruse Archaic | {4}, creature 3/4, vigilance | $2.85 | 9 |
| Sands of Time | {4} artifact | $4.27 | 4 |

Colourless. Mana value 8. Price $7.12.

- Sands: "Each player skips their untap step. At the beginning of each player's upkeep, that player
  simultaneously untaps each tapped artifact, creature, and land they control and taps each untapped
  artifact, creature, and land they control." Ruling 2009-10-01: you can tap lands for mana before
  the toggle, and the mana is available in your upkeep.
- Abstruse: "{1}, {T}: Copy target activated or triggered ability you control from a colorless
  source."

**Loop.** In your upkeep, with the Sands trigger on the stack: tap every untapped mana permanent
(M), pay {1} and tap Abstruse to copy the trigger; the copy untaps everything, Abstruse included.
M − 1 a pass. Tap everything again before letting the original resolve, so it untaps everything for
your turn. Abstruse must be untapped at the start: under Sands nobody untaps, so don't tap it between
your upkeeps.

**Correction (2026-12-07, `combos/sands-deck/`).** Abstruse can't be tapped "again" except by
activating it, and each copy of the Sands trigger untaps it. So it is untapped when the original
resolves, the original taps it, and it is still tapped at your next upkeep: the loop runs only every
other turn. The same holds for Strionic + Sands and Lithoform + Sands. Fixes:
- The last activation copies a different colourless ability: Coalition Relic's charge counter,
  Temple Bell, Tezzeret's Simulacrum, Scrawling Crawler's upkeep trigger, Lux Cannon.
- Paradox Haze on yourself: the first upkeep's toggle untaps the copier, and the loop runs in the
  second.

**Novelty: variant** of Strionic Resonator + Sands (2751-3737, popularity 211), Lithoform Engine +
Sands (153) and Tawnos + Sands (39). `card:"Abstruse Archaic" card:"Sands of Time"`: 0 (rechecked).
Web: nothing.

**Competes with** Strionic + Sands: Abstruse wins on cost per pass ({1} against {2}) and specificity
(9 against 163); it loses on mana value and on being a creature. Against Tawnos + Sands (UR) it wins
on colours. Rings of Brighthearth + Basalt Monolith (popularity 55,541) is cheaper and instant speed;
Abstruse + Sands gives coloured mana. A sidegrade for stax decks, since Sands is a lock piece.

## 4. Echo + The Thirteenth Doctor (variant; Echo in Gogo's place)

The Thirteenth Doctor ({1}{G}{U}, 57 combos): "Paradox — Whenever you cast a spell from anywhere other
than your hand, put a +1/+1 counter on target creature. Team TARDIS — At the beginning of your end
step, untap each creature you control with a counter on it." The loop is entry 1's with countered
creatures as the mana: Echo pays {1}, so it gains with a creature tapping for 2. Incubation Druid with
a counter alone nets +2 a pass (Gogo +1, Adric 0). Variant of The Thirteenth Doctor + Gogo
(296-6657, popularity 360); the Doctor's 57 combos have no Echo. Wins on cost per pass and specificity
(57 against 80). Commander: The Thirteenth Doctor.

## 5. Gogo (or Adric) + Virtue of Loyalty (variant)

Virtue of Loyalty: "At the beginning of your end step, put a +1/+1 counter on each creature you
control. Untap those creatures." Gogo (X = 1, {2}) copies it; each copy untaps every creature, Gogo
included. Gains with creatures tapping for 3 or more (Adric, 4 or more). WU, mana value 8, $9.26,
highest 80. Variant of Weaver of Harmony + Virtue (1300-5855, popularity 799, GW), Virtue's only
Spellbook combo. Against Gogo or Adric + The Fifth Doctor, Virtue includes attackers and creatures
that entered this turn; it loses on cost and specificity. Low value.

## Weak passes

- **Echo + Moraug, Fury of Akoum (UR); The Peregrine Dynamo + Moraug (R).** Moraug's landfall makes the
  delayed trigger "At the beginning of that combat, untap all creatures you control"; its source is
  Moraug (CR 603.7e), so Echo can copy it. Works only at the start of an extra combat after a
  main-phase land drop. Moraug has 0 combos.
- **Echo + Unswerving Sloth (WU).** Its saddled attack trigger untaps all creatures you control. Echo +
  Pike beats it except with several 1-mana dorks.
- **Echo or Dynamo + Caetus, Sea Tyrant of Segovia (U).** "At the beginning of your end step, untap up
  to four target creatures." The Siege must be defeated first.

## Beaten outright

| Unlisted swap | Beaten by |
| --- | --- |
| Echo + Etrata family | Gogo + Etrata (listed) |
| Echo + Bear Umbra + Maze of Ith | Weaver + Bear Umbra |
| Echo + Shriekwood Devourer or Magus of the Candelabra + Maze or Minamo | Argothian Elder + Maze of Ith |
| Echo + Zethi + Dramatic Reversal | Isochron Scepter + Dramatic Reversal |
| Echo + Agrus Kos + Conscripts; Echo + Augusta | Dynamo's RW versions |
| Echo + Dire Fleet Ravager + Wound Reflection | Strionic's mono-B version |
| Gogo or Adric + Awakening; Gogo + Curse of Bounty | the Weaver versions |
| Gogo + Sands of Time | Strionic + Sands |
| Gogo + Xolatoyac | Echo + Xolatoyac |
| Dynamo + Aurelia | Aurelia + Gilraen, Neutrinos or Helm |
| Echo + Port Razer; Echo + Akki Battle Squad | the Kiki-Jiki, Helm and Twin lines |
| Every Adric-for-Gogo or Camera-for-Strionic swap | the listed original |

## Near misses

- Echo + Vhal + Ioreth (U): works in Gogo's 1432-3784-6657 place, but Ioreth is in 197 combos.
- Strionic Resonator + Curse of Bounty: works with colourless rocks; Strionic is in 163 combos.
- Moritte copying Echo for Jorn: the copy is summoning-sick; Moritte is in 177 combos.
