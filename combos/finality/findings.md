# Findings: finality counters undone (round 9, 2026-12-06)

Seed: every card that returns a card or puts one onto the battlefield with a finality counter, the
other one-time markers kept by counters, ways to stop or remove those counters, and payoffs. Round 8's
leftover seeds were folded in: the Venser pattern against persist creatures, and a white or blue free
sacrifice outlet with a low Spellbook count.

**Lesson.** A finality counter is undone most cheaply by the returning creature removing it itself,
not by a stopper such as Solemnity (513 combos). A self-cleaning *flier* matters most, because
Luminous Broodmoth returns only creatures without flying, so Meathook Massacre II is the only engine
for those.

**Rules that matter**
- CR 122.1h: one or more finality counters make a single replacement effect: "If this permanent would
  be put into a graveyard from the battlefield, exile it instead."
- Meathook Massacre II rulings: several finality counters are redundant; the counter doesn't stop moves
  to other zones (bounce to hand); it still applies if the permanent loses its abilities; a token
  doesn't return; a card that has left the graveyard doesn't return.
- Every finality return enters with the counter (an enters-with replacement), so Solemnity stops it,
  and so does any effect that removes the counter after the creature enters.
- CR 119.4: you can pay life only if your life total is at least the amount; "can't lose" effects
  don't extend MMII loops.
- CR 704.5q: +1/+1 and −1/−1 counters are removed in pairs (Venser's line).

| # | Combo | Colours | Total MV | Speed | Price | Highest variantCount |
|---|---|---|---|---|---|---|
| 1 | MMII + Sanctuary Warden + Righteous Valkyrie + Cartel Aristocrat / Martyr's Cause / Fanatical Devotion | WB | 15–16 | instant, same turn | about $10 | 12 (Valkyrie) |
| 2 | MMII + Purging Stormbrood + Sultai Flayer + a free outlet | WBG | 15–16 | instant, same turn | about $5 | 22 (Flayer) |
| 3 | Venser, Visionary Traveler + River Kelpie or Kithkin Spellduster + Martyr's Cause or Fanatical Devotion | WU | 13 | instant, same turn | about $5.50–6.60 | 19 (Kelpie) or 3 (Spellduster) |
| 4 | Mikaeus, the Unhallowed + Sanctuary Warden + a free outlet | WB | 14–15 | instant, same turn | about $25+ | 1,038 (Mikaeus) |

Entries 1 and 3 are README rows (entry 2 is noted in entry 1's row). Entry 4 is generic.

## 1. Meathook Massacre II + Sanctuary Warden + Righteous Valkyrie + a free outlet (new)

| Piece | Cost | Price | variantCount |
| --- | --- | --- | --- |
| Meathook Massacre II | {X}{X}{B}{B}{B}{B}, legendary enchantment (MV 4) | $2.72 | 0 |
| Sanctuary Warden | {4}{W}{W}, creature 5/5 flier | $1.67 | 0 |
| Righteous Valkyrie | {2}{W}, creature 2/4 flier | $4.00 | 12 |
| Cartel Aristocrat / Martyr's Cause / Fanatical Devotion | {W}{B} / {2}{W} / {2}{W} | — / $1.58 / $0.98 | 1 / 2 / 3 |

Colour identity WB. Total MV 15 with Cartel Aristocrat, 16 with an enchantment. No Game Changers.

**Text** (rechecked)
- MMII: "Whenever a creature you control dies, you may pay 3 life. If you do, return that card under your
  control with a finality counter on it." (It also has an ETB edict for X and a clause for opponents'
  creatures.)
- Warden: "Flying. This creature enters with two shield counters on it. Whenever this creature enters
  or attacks, you may remove a counter from a creature or planeswalker you control. If you do, draw a
  card and create a 1/1 green and white Citizen creature token." Ruling (2022-04-29): any kind of
  counter; shield counters don't stop sacrifice.
- Valkyrie: "Whenever another Angel or Cleric you control enters, you gain life equal to that
  creature's toughness. As long as you have at least 7 life more than your starting life total,
  creatures you control get +2/+2."
- Martyr's Cause: "Sacrifice a creature: The next time a source of your choice would deal damage to
  any target this turn, prevent that damage." Fanatical Devotion targets a creature: target the one
  being sacrificed (targets are chosen before costs are paid), so it fizzles but the sacrifice stands.

**Start.** All four on the battlefield, at least 3 life. Nothing taps.

**Loop**
1. Sacrifice Warden to the outlet: +1 death, sacrifice and LTB. MMII triggers.
2. Pay 3 life. Warden returns as a new object with a finality counter and two shield counters.
3. Valkyrie: gain 5 (Warden's toughness); 7 once your life is 47 or more and the anthem is on.
4. Warden's ETB: remove the finality counter from Warden; draw 1, create a Citizen.
5. Optionally sacrifice the Citizen too: +1 death (tokens don't return).

**Net per pass:** +2 life (+4 under the anthem), +1 card, +1 Citizen or an extra death, +1 Warden ETB
and death. No mana. Let Warden's trigger resolve before the next sacrifice, or Warden is exiled.

**Bounded by your library:** the draw is tied to the removal. Every step is optional, so stop before
decking. With Zulaport Cutthroat, two deaths a pass for about 60 passes drains about 120 from each
opponent; without a payoff, about 60 Citizens that are 3/3 under Valkyrie's anthem.

Bishop of Wings ({W}{W}, 217 combos) in Valkyrie's place: +4 life when an Angel enters (net +1) and a
1/1 flier when an Angel dies.

**Novelty: new.** MMII and Warden have 0 Spellbook combos; `card:"Meathook Massacre II"
card:"Sanctuary Warden"` and `card:"Sanctuary Warden" card:"Righteous Valkyrie"` return nothing
(rechecked). Web searches found nothing. It is the self-cleaner template of Mikaeus + Medicine Runner +
Phyrexian Altar (628-3826-4050), with MMII plus a lifegain payoff in Mikaeus's role and Warden in
Runner's.

**Competes with** Mikaeus + Solemnity + Ashnod's Altar (628-2034-4053, popularity 1,573, WB, 3 cards)
for death triggers; Mikaeus + Warden + outlet (entry 4); Luminous Broodmoth + Suncleanser + Viscera
Seer (2018-2292-3216) for death triggers. Broodmoth can't return Warden, which flies. Wins on
specificity (12 against 1,038 and 420), price, and producing life, cards, tokens and deaths at once.
Loses on pieces (4), mana value, and being bounded by the library. A sidegrade, not beaten outright.
**Confidence:** high on the loop, medium on its value.

## 2. MMII + Purging Stormbrood + Sultai Flayer + a free outlet (weak sidegrade)

- Purging Stormbrood ({4}{B} Dragon 4/4 flier, ward—pay 2 life; Omen Absorb Essence {1}{W}; 0
  combos): "When this creature enters, remove all counters from up to one target creature." It can
  target itself; ward triggers only on opponents' spells and abilities.
- Sultai Flayer ({3}{G}, 22 combos): "Whenever a creature you control with toughness 4 or greater
  dies, you gain 4 life."

Sacrifice Stormbrood (+4), pay 3, it returns and cleans itself: +1 life a pass, unbounded, no draw.
Colour identity WBG (the Omen side is white). Broodmoth + Suncleanser + an outlet + Flayer gives +4 a
pass without paying life, so this wins only on specificity (Broodmoth 420). Noted in entry 1's README
row.

## 3. Venser, Visionary Traveler + River Kelpie or Kithkin Spellduster + Martyr's Cause or Fanatical Devotion (variant)

Round 8's Venser + persist line with round 8's seed 3 answered: a white free outlet with a low count.

| Piece | Cost | Price | variantCount |
| --- | --- | --- | --- |
| Venser, Visionary Traveler | {3}{W}{U} planeswalker, can be your commander | $4.35 | 0 |
| River Kelpie / Kithkin Spellduster | {3}{U}{U} / {4}{W} | $0.64 / $0.20 | 19 / 3 |
| Martyr's Cause / Fanatical Devotion | {2}{W} | $1.58 / $0.98 | 2 / 3 |

**Loop.** Sacrifice the persist creature; it returns with a −1/−1 counter and Venser's two +1/+1
counters; state-based actions leave one +1/+1 and no −1/−1, so persist works again. Kelpie draws 1 a
pass (mandatory, so bounded by your library); Spellduster is unbounded.

**Novelty: variant** of round 8's Venser + persist + Ashnod's Altar, itself Denry Klin's role in Denry
+ River Kelpie + Ashnod's Altar (251-2034-3607). Venser still has 0 combos (rechecked). Web: nothing.
**Competes with** Spark Double + Kelpie + Ashnod's Altar (popularity 1,879): the enchantment outlets
give no mana, but win on specificity (2–3 against 6,724), price ($1–1.60 against $16) and dodge artifact
removal; Venser is a planeswalker commander. **Confidence:** high.

## 4. Mikaeus, the Unhallowed + Sanctuary Warden + a free outlet (unlisted, generic)

Warden is non-Human, so Mikaeus gives it undying. It returns with a +1/+1 counter, removes it, draws 1
and makes a Citizen. Bounded by your library. Medicine Runner's role in 628-3826-4050, with a card and
a token each pass. Mikaeus is in 1,038 combos.

## Checked in review

**MMII + Suncleanser + Righteous Valkyrie + outlet** (WB): Suncleanser ({1}{W} Human Cleric 1/4)
removes all counters from itself on entering, and Valkyrie gains 4 for a Cleric: +1 life a pass,
unbounded. Beaten: Luminous Broodmoth + Suncleanser + an outlet (listed) does the same loop without
the 3 life, since Suncleanser doesn't fly.

## Near misses

- **Slinza, the Spiked Stampede (0) + River Kelpie or Trapjaw Kelpie (0) + outlet** (GRU): Slinza's
  extra +1/+1 counter on Beasts cancels persist (Tromell's role for Beasts). Missing: a free outlet in
  G, R or U with a low count; Thermopod has 3,117.
- **Antler Skulkin (38) + Sanctuary Warden + Ashnod's Altar** (W): +2 colourless and +1 card a pass,
  bounded; Ashnod's Altar does the work, and Phyrexian Altar only breaks even.
- **Grim Reaper's Scythe (0) + Gravecrawler (454) + Phyrexian Altar (5,781)**, plus a starting Zombie
  (B, MV 7): Scythe is an untagged lookalike of Desecrated Tomb whose Zombie tokens keep Gravecrawler's
  condition true. +1 black mana and +1 Zombie a pass; generic.
- **Slippery Bogbonder (1) + Luminous Broodmoth + outlet:** Suncleanser's role; Broodmoth (420) does
  the work.
- **MMII + Warden alone:** −3 life a pass; needs a payoff gaining 3 or more per Angel entering or dying.
- **Kokusho + MMII + Solemnity + outlet:** four cards including Solemnity (513).
- **Cemetery Desecrator:** each removal uses up a graveyard card.

## Beaten outright

- Thornmantle Striker + Mikaeus + outlet: Mikaeus + Medicine Runner + Phyrexian Altar.
- Thornmantle Striker + Broodmoth + outlet: Suncleanser + Broodmoth + Ashnod's Altar (2018-2034-3216).
- Storied Veteran + Solemnity + Phyrexian Altar: Gravecrawler + Phyrexian Altar.
- Leonardo, Noctis and Osteomancer Adept + Solemnity: already listed (Leonardo + Solemnity + Phyrexian
  Altar, popularity 103).
- Melira's Keepers + Broodmoth + Ashnod's Altar: already listed (1150-2018-2034).
- Thunderbolts Conspiracy: Spellbook's template covers it (TC + Solemnity + a Villain + outlet).
