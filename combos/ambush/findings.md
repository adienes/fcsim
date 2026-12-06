# Findings: ambush combos (round 7, 2026-12-06)

Seed: combos that sit on the board and go off only when an opponent does something; the opponent's
action is the spark and the loop then sustains itself. The owner asked for "something that sits on the
board and can only be activated by an opponent playing a spell or attacking". One combo passed. It is
beaten on reliability by plainer combos and is reported for its trigger condition.

## 1. Reveille Squad + Echo, Perceptive Prodigy + Lavinia, Foil to Conspiracy (+ Prodigal Sorcerer)

| Piece | Cost | Price | Spellbook variantCount |
| --- | --- | --- | --- |
| Reveille Squad | {2}{W}{W}, creature 3/3 | $0.37 | 0 |
| Echo, Perceptive Prodigy | {2}{U}, legendary creature 1/4 | $0.20 | 0 |
| Lavinia, Foil to Conspiracy | {1}{W/U}{W/U}, legendary creature 2/3 | $1.52 | 0 |
| Prodigal Sorcerer (outlet) | {2}{U}, creature 1/1 | $0.27 | 2 |

Colour identity WU. Total mana value 13 with the outlet. Price $2.36. No Game Changers. None of the
pieces carries a Spellbook feature tag. Highest variantCount 2.

**Text that matters** (rechecked)

- Reveille Squad: "Whenever one or more creatures attack you, if this creature is untapped, you may
  untap all creatures you control."
- Echo: "Vigilance. {1}, {T}: Copy target activated or triggered ability you control from a creature
  source. You may choose new targets for the copy."
- Lavinia: "{T}: Add {C}{C}. Activate only during an opponent's turn."
- Prodigal Sorcerer: "{T}: This creature deals 1 damage to any target."

Lavinia can be swapped for any creature that taps for 2 or more and can pay Echo's {1}: Omen Hawker
({U}, "{T}: Add {C}{U}. Spend this mana only to activate abilities.", 16 combos), Kozilek's Channeler
(11), Pit Automaton (0), Palladium Myr (65).

**Start.** All four on the battlefield; Echo, Lavinia and the Sorcerer under your control since your
most recent turn began; Reveille Squad untapped. No mana needed.

**Spark.** On an opponent's turn, they declare attackers with at least one creature attacking you.
Attacking only your planeswalker or battle doesn't trigger it.

**Loop**

1. The Squad's trigger T goes on the stack in the declare attackers step. Pool 0.
2. Tap Lavinia: +{C}{C} (legal: it's an opponent's turn).
3. Pay {1} and tap Echo: copy T. The original T stays on the stack underneath.
4. The copy resolves. "If this creature is untapped" is checked again (CR 603.4), and the Squad is
   still untapped. Untap all creatures you control: Echo, Lavinia and the Sorcerer untap.
5. Tap the Sorcerer: 1 damage to any target.
6. Repeat 2–5. Per pass: +1 colourless mana, +1 damage, every creature you control untapped once. The
   Squad is never tapped.
7. Stop and let the original T resolve: one more untap, so every creature can block.

**Output.** Unlimited damage at instant speed in the attacker's declare attackers step, enough to kill
every opponent. Also unlimited colourless mana (it empties at the end of the step) and untaps. With no
outlet, your whole board is untapped to block.

**Forcing the spark**

- Alluring Siren ({1}{U}, $0.14, 0 combos): "{T}: Target creature an opponent controls attacks you this
  turn if able." Activate it on their turn before attackers are declared. It fails if that creature
  is tapped, summoning-sick, can't attack, or has an attack cost.
- Trove of Temptation ({3}{R}, 1 combo): "Each opponent must attack you or a planeswalker you control
  with at least one creature each combat if able." With no planeswalker of yours, every opponent with
  an able creature sets it off each combat. It adds red.
- Without a forcer the spark is voluntary: an opponent who never attacks you never sets it off. One
  spark is enough to win.

**Counterplay.** Tapping Reveille Squad in response stops every copy and the original. Removal on any
piece, or a Stifle on Echo's activation, also stops it.

**Novelty: new.**
- Spellbook variantCount 0 for Reveille Squad, Echo and Lavinia, rechecked; none has a feature tag.
  Echo lacks "Card that Copies Abilities" (carried by Gogo and Weaver of Harmony), so Spellbook
  generates no Echo variants. Lavinia lacks "Creature That Taps for 2+ Mana".
- Prerequisite searches (`prerequisites:opponent prerequisites:attack`, 259 combos;
  `prerequisites:opponent's prerequisites:turn`, 516): none uses Reveille Squad or Echo.
- Web searches for "Reveille Squad" combo infinite, and with Echo, Gogo or Strionic Resonator: nothing
  relevant.

**Competes with**
- WU unlimited colourless mana: Basalt Monolith + Forsaken Monument (4131-4547, popularity 69,202).
- WU unlimited damage: Heliod, Sun-Crowned + Walking Ballista (1274-3693, popularity 54,843).
- Round 3's Echo + Fleet Captain Christopher Pike + a creature tapping for 2+ (U), which works at any
  time.

All three beat it on reliability, since they need no opponent action, and on colours or card count.
It wins on the trigger condition: an opponent's attack on you sets it off, it kills in their combat,
and it leaves your board untapped. Secondary: specificity (highest count 2) and price ($2.36).

**Confidence.** High on the rules: plain copy and intervening-if rules. Not settled: whether Spellbook
would accept "an opponent attacks you" as a prerequisite (it accepts "It is an opponent's turn", 474
combos).

## Near misses

1. **White Plume Adventurer + Echo + Lavinia (or Omen Hawker) + Prodigal Sorcerer** (WU). White Plume:
   "At the beginning of each opponent's upkeep, untap a creature you control. If you've completed a
   dungeon, untap all creatures you control instead." The spark is every opponent's upkeep and can't
   be avoided, but it needs a completed dungeon; without one each pass loses 1. Beaten by Echo + Pike.
2. **Avatar Roku, Firebender + Echo + Sword of the Paruns (180) or Umbral Mantle (308)** (UR). Roku:
   "Whenever a player attacks, add six {R}. Until end of combat, you don't lose this mana as steps
   end." Echo copies Roku's trigger ({1}, +6 R); the Sword or Mantle untaps Echo for {3}. Net +2 R a
   pass, sparked by any player's attack, including opponents attacking each other. Fails specificity:
   no untapper under 150 combos costs red or colourless mana without tapping.
3. **Curse of Bounty on yourself + Strionic Resonator or Lithoform Engine**: every copy also untaps the
   attacker's nonland permanents. A variant of Weaver of Harmony + Curse of Bounty.
4. **Reveille Squad + Gogo, Master of Mimicry + Lavinia + Prodigal Sorcerer** (corrected after review).
   Gogo ({X}{X}, {T}, X can't be 0) copies the Squad's trigger for {2}, which Lavinia's {C}{C} pays
   exactly. The mana breaks even, but the Sorcerer's ping costs nothing, so the kill still works;
   only the surplus mana is lost. A creature tapping for 3 or more restores the surplus. Gogo copies
   from any source, costs $3.24 against Echo's $0.20, and is in 80 Spellbook combos against Echo's 0.

## Best combos

1. **Reveille Squad + Echo + Lavinia + Prodigal Sorcerer** (WU, $2.36): kills everyone during an
   opponent's attack on you; Alluring Siren or Trove of Temptation forces the attack.
2. **Avatar Roku + Echo + Sword of the Paruns** (UR, near miss): unlimited red whenever any player
   attacks.
3. **White Plume Adventurer + Echo + Lavinia** (WU, near miss): every opponent's upkeep, with a
   completed dungeon.

Sources: https://mtgassist.com/cards/Wizards-Play-Network-2026/Echo-Perceptive-Prodigy/ ;
https://draftsim.com/mtg-infinite-combats/
