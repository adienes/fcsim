# Findings: ambush combos, round 2 (round 8, 2026-12-06)

Seed: combos that sit on the board and go off when an opponent acts. Round 7's open lead was Avatar
Roku + Echo, which lacked an untapper payable with red or colourless mana and under 150 combos. Aura
of Dominion is that untapper: it costs {1} plus tapping a creature you control, so the loop also needs
a creature that untaps itself or a fresh creature each pass.

Both passes fire on **any** player's attack, including an opponent attacking another opponent. That
makes them weaker as pure ambushes than Reveille Squad (you can start them yourself on your turn), but
harder to dodge, and goad forces the spark. Every combo below has four cards and no Game Changer.

## 1. Avatar Roku, Firebender + Echo, Perceptive Prodigy + Aura of Dominion + Torchling (outlet: Comet Storm)

| Piece | Cost | Price | Spellbook variantCount |
| --- | --- | --- | --- |
| Avatar Roku, Firebender | {3}{R}{R}{R}, legendary creature 6/6 | $11.21 | 13 |
| Echo, Perceptive Prodigy | {2}{U}, legendary creature 1/4 | $0.20 | 0 |
| Aura of Dominion | {U}{U}, Aura | $2.20 | 70 |
| Torchling | {3}{R}{R}, creature 3/3 | $0.31 | 33 |
| Comet Storm (outlet) | {X}{R}{R}, instant | $2.81 | 3 |

Colour identity UR. Total mana value 16, or 18 with Comet Storm. Price $13.92, or $16.73. Highest
variantCount 70.

**Text that matters** (rechecked)

- Roku: "Whenever a player attacks, add six {R}. Until end of combat, you don't lose this mana as steps
  end."
- Echo: "{1}, {T}: Copy target activated or triggered ability you control from a creature source."
- Aura of Dominion: "Enchant creature. {1}, Tap an untapped creature you control: Untap enchanted
  creature."
- Torchling: "{R}: Untap this creature."
- Comet Storm: "Multikicker {1}. Choose any target, then choose another target for each time this
  spell was kicked. Comet Storm deals X damage to each of them."

**Rules.** "Whenever a player attacks" triggers when that player declares one or more attackers (CR
508.3d). Roku's trigger isn't a mana ability (it doesn't trigger from a mana ability, CR 605.1b), so it
uses the stack and Echo can target it; you control it whatever player attacked. A copy resolves before
the original, and its text includes "you don't lose this mana until end of combat". The Aura's "tap
an untapped creature" isn't {T}, so a summoning-sick creature can pay it.

**Start.** Roku and Torchling on the battlefield; Echo, wearing Aura of Dominion, untapped and under
your control since your most recent turn began; one untapped land.

**Spark.** Any player declares attackers.

**Loop**

1. Roku's trigger T goes on the stack.
2. Tap a land for {1}; activate Echo to copy T. The copy resolves: +6 {R}.
3. Aura of Dominion: pay {1} and tap Torchling to untap Echo. Pool −1.
4. Torchling: pay {R} to untap itself. Pool −1.
5. Echo: pay {1} and copy T. Pool −1; the copy resolves: +6.
6. Repeat 3–5: +3 red mana a pass. Let the original T resolve last for 6 more.

**Output.** Unlimited red mana until end of combat, and unlimited untaps of Echo and Torchling. Comet
Storm with X = 40, kicked once for each extra opponent, kills every opponent before blockers, on their
turn or yours. Fire Nation Archers ({5}: 2 damage to each opponent) also works as the outlet.

**What the opponents must do.** Anyone declares attackers against anyone; they avoid it only if
nobody at the table attacks. Goad forces it: a goaded creature attacks someone other than you, which
still fires Roku. Red Death, Shipwrecker goads at instant speed on their turn and its {R} pays Echo's
first {1}. Trove of Temptation and Alluring Siren also force it. No "may" in the loop.

**Counterplay.** Stifle on T; removal on Roku, Echo or the Aura; Cursed Totem or Linvala, Keeper of
Silence. Tapping Echo in response doesn't help: the Aura untaps it.

**Novelty: new.** `card:"Avatar Roku, Firebender" card:"Aura of Dominion"`, `card:"Aura of Dominion"
card:"Torchling"` and `card:"Echo, Perceptive Prodigy" card:"Aura of Dominion"`: 0 each (the first two
rechecked). None of Torchling's 33 combos uses Roku, Echo or the Aura. Web searches for Roku with Gogo,
Echo, Aura of Dominion, Strionic Resonator or Sword of the Paruns found nothing relevant (EDHREC lists
Strionic Resonator in a third of Roku decks, one copy per combat).

**Competes with.** Mono-red unlimited red mana: Reiterate + Jeska's Will (1878-3368, popularity
39,765). Combat-based: Neheb, the Eternal + Aggravated Assault (3750-4945, 24,492). All 13 known Roku
combos are extra-combat lines on your own turn. Those beat it on card count. It wins on **trigger
condition**: it goes off in every combat on every player's turn, at instant speed, before blockers. In
Spellbook, the only combos that need an opponent's attack are three Medomai or Roalesk lines.
Secondary: specificity (70) and price.

**Variants.** Gogo in Echo's place: X = 1 costs {2}, +2 a pass. The Peregrine Dynamo in Echo's place:
+3 a pass (98 combos; Roku must not be the commander).

**Commander candidates.** Roku can't be the commander (the deck needs blue), nor Echo or Gogo (it
needs red). Red Death, Shipwrecker (UR, goads at instant speed and adds {R}); Firkraag, Cunning
Instigator; any Grixis, Temur or Jeskai attack commander.

**Confidence.** High on the rules; medium-high on novelty.

## 2. Avatar Roku, Firebender + Gogo, Master of Mimicry + Aura of Dominion + Fire Nation Archers

| Piece | Cost | Price | Spellbook variantCount |
| --- | --- | --- | --- |
| Avatar Roku, Firebender | {3}{R}{R}{R} | $11.21 | 13 |
| Gogo, Master of Mimicry | {2}{U}, legendary creature 2/4 | $3.24 | 80 |
| Aura of Dominion | {U}{U} | $2.20 | 70 |
| Fire Nation Archers | {3}{R}, creature 3/4, reach | $0.29 | 5 |

Colour identity UR. Total mana value 15. Price $16.94. Highest variantCount 80. Kills on its own.

**Text.** Gogo: "{X}{X}, {T}: Copy target activated or triggered ability you control X times. You may
choose new targets for the copies. This ability can't be copied and X can't be 0." Fire Nation
Archers: "{5}: This creature deals 2 damage to each opponent. Create a 2/2 red Soldier creature
token." (No {T}: it can be activated any number of times.)

**Start.** Roku and the Archers on the battlefield; Gogo, wearing Aura of Dominion, untapped and under
your control since your most recent turn began; two untapped lands.

**Loop**

1. T goes on the stack. Tap two lands; Gogo X = 1 ({2}) copies T: +6. Pool 6.
2. Aura: pay {1} and tap the Archers (or Roku) to untap Gogo. Pool 5.
3. Gogo X = 2 ({4}): two copies, +12. Pool 13.
4. Archers ({5}): 2 damage to each opponent and a 2/2 Soldier. Pool 8.
5. Aura: pay {1} and tap the new Soldier to untap Gogo. Pool 7.
6. Gogo X = 2 ({4}): +12. Pool 15.
7. Repeat 4–6: +2 red and 2 damage to each opponent a pass. Twenty passes kill opponents at 40 life,
   before blockers.

The Echo version doesn't close: Archers, Echo and the Aura cost 7 a pass against 6 gained.

**Novelty: new.** `card:"Gogo, Master of Mimicry" card:"Avatar Roku, Firebender"` and
`card:"Avatar Roku, Firebender" card:"Fire Nation Archers"`: 0 (rechecked). All 80 Gogo combos were
read; none uses Roku or the Aura. Spellbook tags Gogo "Card that Copies Abilities" and Roku "Creature
that adds mana each combat" but has no template joining them.

**Competes with.** UR unlimited damage: Niv-Mizzet, Parun + Curiosity (1089-2353, popularity 70,253);
your-turn Roku lines (Roku + Hellkite Charger + a trigger doubler). They beat it on cards and
reliability. It wins on trigger condition: a self-contained kill in any player's combat, and the only
Roku kill that needs no extra combat.

## Near misses

1. **Roku + The Peregrine Dynamo + Voltaic Construct or Sword of the Paruns** (R, 3 cards). The Dynamo
   ({3}, 98 combos): "{1}, {T}: Copy target activated or triggered ability you control from another
   legendary source that's not a commander." With Voltaic Construct (1,162 combos), +3 a pass; with the
   Sword (180), +2. The only mono-red version; fails specificity on the untapper. Roku must be in the
   99.
2. **Raphael, Ninja Destroyer + Echo + Aura of Dominion + Torchling** (UR). Raphael: "Whenever Raphael
   is dealt damage, add that much {R}. Until end of turn, you don't lose this mana." A pass nets N − 3,
   so it needs 4 or more damage to Raphael in one event.
3. **Token makers as the creature the Aura taps.** Camera Launcher, Draconautics Engineer (exhaust)
   and Fearless Liberator (boast) work once. Spawnsire of Ulamog works but costs 10.
4. **Kazuul, Tyrant of the Cliffs**: the attacker may pay {3}, and it makes tokens, not mana.
5. **Search the Premises, Curse of Opulence, Curse of Disturbance**: one token per attack.

## Best combos

1. **Roku + Echo + Aura of Dominion + Torchling, with Comet Storm** (UR, $16.73, highest 70).
2. **Roku + Gogo + Aura of Dominion + Fire Nation Archers** (UR, $16.94, highest 80): self-contained.
3. **Roku + The Peregrine Dynamo + Sword of the Paruns** (R, near miss at 180).

Sources: https://edhrec.com/combos/r/3750-7019-7025 ; https://commanderspellbook.com/combo/3398-5921-7025/ ;
https://edhrec.com/combos/r/2440-6873 ;
https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-february-9-2026
