# Findings: ambush combos, round 3 (round 9, 2026-12-06)

Seed: mana and damage that come from other players' combats. Round 8 found that opponent-cast,
opponent-draw, upkeep and end-step triggers give one token or card and no mana, so mana closes these
loops. This round looked for every source of mana or damage-to-mana that another player's combat can
set off, every forcer that makes opponents attack or block, and every ability usable only on an
opponent's turn or in combat.

**No combo passed.** Two cards give you mana from another player's combat: Avatar Roku (any declared
attack, already used in round 8) and Raphael, Ninja Destroyer (damage dealt to him, so a block works).
Every Raphael loop is beaten outright by Spellbook's Raphael + Blazing Sunsteel.

## What the seed holds

| Source | Fires on others' combats | Gives you mana | Notes |
| --- | --- | --- | --- |
| Avatar Roku, Firebender (13) | any player attacks | 6 {R} | round 8's finds |
| Raphael, Ninja Destroyer (26) | dealt damage, e.g. blocking | that much {R}, kept until end of turn | needs a copier or a doubler; see below |
| Sonic the Hedgehog (18) | creature with flash or haste dealt damage | a *tapped* Treasure | a tapped Treasure can't pay this turn ({T} is in its cost) |
| Curse of Opulence (0) | enchanted player attacked | one Gold | an enchantment source, once per combat |
| Shiny Impetus (0), on an opponent's creature | that creature attacks | one Treasure | an enchantment source, once per combat; also goads for good |
| Jolene, the Plunder Queen (173) | a player attacks your opponents | the *attacking* player gets the Treasure | gives you Treasure only on your own attacks |
| Smaug the Impenetrable (172) | dealt noncombat damage | that many Treasures | not combat; generic |

Untappers that fire on others' combats: Reveille Squad (attacks you; round 7), Curse of Bounty
(enchantment), Merfolk Skyscout (blocks, one target), Cacophodon (dealt damage, one target),
Deep-Slumber Titan (dealt damage, itself), Sting, the Glinting Dagger (each combat, the creature it
equips). Of the 16 Spellbook carriers of "Creature that adds mana each combat", only Roku fires outside
your own combat; the other 15 and about 90 untagged lookalikes say "~ attacks", "you attack" or "combat
damage to a player".

## Best candidate: Raphael + Echo + Aura of Dominion + Torchling (beaten outright)

| Piece | Cost | Price | Spellbook variantCount | Features |
| --- | --- | --- | --- | --- |
| Raphael, Ninja Destroyer | {2}{R}{R}, legendary creature 4/4 | $0.93 | 26 | none |
| Echo, Perceptive Prodigy | {2}{U}, legendary creature 1/4 | $0.20 | 0 | none |
| Aura of Dominion | {U}{U}, Aura | $2.20 | 70 | none |
| Torchling | {3}{R}{R}, creature 3/3 | $0.31 | 33 | Creature with "Pay Mana: Untap this creature" |

Colour identity UR. Total mana value 14. Price $3.64. No Game Changers. Highest variantCount 70.
Speed: instant, in the step the damage happens (an opponent's combat damage step when Raphael blocks);
T+1 (Echo taps).

**Text that matters**
- Raphael: "Raphael must be blocked if able. Enrage — Whenever Raphael is dealt damage, add that much
  {R}. Until end of turn, you don't lose this mana as steps and phases end."
  Rulings (2026-01-27): the trigger happens even if the damage is lethal; damage from several
  sources at once triggers it only once.
- Echo: "{1}, {T}: Copy target activated or triggered ability you control from a creature source."
- Aura of Dominion: "{1}, Tap an untapped creature you control: Untap enchanted creature."
- Torchling: "{R}: Untap this creature." (also "{1}: +1/-1", "{R}: target creature blocks this creature")

**Start.** All four on the battlefield, Aura on Echo, Echo under your control since your most recent
turn began; one untapped land.

**Spark.** Raphael is dealt N ≥ 4 damage in one event: he blocks an attacker with power 4 or more, or
defenders with 4+ total power block him ("must be blocked"), or a burn spell.

**Loop**
1. Raphael's trigger T (add N {R}) goes on the stack.
2. Land for {1}: Echo copies T. The copy resolves: +N. Pool N.
3. Aura: {1}, tap Torchling: Echo untaps. Pool N − 1.
4. Torchling: {R}, untap. Pool N − 2.
5. Echo: {1}, copy T: +N. Net N − 3 a pass; +1 at N = 4. Let T resolve last.

The copies also carry "you don't lose this mana until end of turn", so on an opponent's turn the
mana survives into their second main phase and end step (Roku's ends at end of combat). If Raphael
dies to the hit, the trigger still resolves. A copy's source is the original's source (Gogo, Abstruse
and Dynamo rulings), and the Dynamo ruling counts a source "in any zone", so the dead Raphael is still a
creature source. Confidence on that point is medium-high. Variants: Gogo works from N = 3 (X = 3, pass
cost 2X + 2, so it needs 6 mana before the first copy); The Peregrine Dynamo + Voltaic Construct (R, N
≥ 4) or + Sword of the Paruns (N ≥ 5) is mono-red but generic (1,162; 180).

**Novelty.** None of Raphael's 26 Spellbook combos uses Echo, Gogo, Aura of Dominion, Torchling,
Strionic, Lithoform or the Dynamo. EDHREC's Raphael combo page (109 listed) and Draftsim's March 2026
Raphael article have no copier line.

**Beaten outright by Raphael + Blazing Sunsteel** (2723-7283, popularity 854; prerequisites "Raphael is
indestructible" and "a way to deal damage to Raphael"). Blazing Sunsteel: "Whenever equipped creature is
dealt damage, it deals that much damage to any target. Equip {4}". The Sunsteel deals the damage back
to Raphael each time. It wins on cards (2 plus an indestructible effect such as Mithril Coat, which
flashes onto a legendary creature, against 4), colours (R against UR), spark (any damage at all,
including the same block, against 4+ in one event) and output (unlimited damage as well as mana).
The copier line wins only on not needing indestructible and on price when Mithril Coat ($21.87) is the
enabler; Darksteel Plate or Heroic Intervention removes that. It is also beaten by round 8's own Roku +
Echo + Aura + Torchling on spark reliability.

## Near misses

1. **Raphael + Gogo + Aura of Dominion + Torchling** (UR, MV 14): N ≥ 3 with X ≥ 3 and 6 mana up front.
   Beaten by Raphael + Sunsteel.
2. **Raphael + The Peregrine Dynamo + Voltaic Construct or Sword of the Paruns** (R, 3 cards, MV 11 or
   10): N ≥ 4 or ≥ 5; generic pieces (1,162; 180); Raphael can't be the commander.
3. **Raphael wearing Pariah's Shield (59) + Echo + Aura + Torchling** (UR, 5 cards): all damage an
   opponent's attack deals to you becomes one event on Raphael, so most attacks on you reach 4.
   Missing: a single card that does Pariah's Shield's redirect and Echo's copy.
4. **Raphael + Pyrohemia + Pariah's Shield** (R, + indestructible): each {R} deals 1 to Raphael and 1
   redirected from you in one event, so +1 {R}, 1 damage to each opponent and none to you; an
   asymmetric version of the known Raphael + Pyrohemia (4629-7283). Beaten by Raphael + Sunsteel.
   Damage or trigger doublers (Furnace of Rath 43, Dictate of the Twin Gods 42, Roaming Throne 116
   naming Ninja, Turtle or Mutant, Annie Joins Up 5, Bitter Feud 1) make the same 1-for-1 pingers
   profitable and lose the same way.
5. **Smaug the Impenetrable + Echo + Aura + Torchling** (BRU): N ≥ 4 noncombat damage gives N Treasures
   a copy; Smaug is in 172 combos and Smaug + Sunsteel is the obvious pair.
6. **Hornet Nest (or Saber Ants, Broodhatch Nantuko) + Echo + Aura**: copies make Insects that pay the
   Aura's tap, but nothing pays the two {1}s; with Raphael blocking beside it, it breaks even at N = 3.
7. **Merfolk Skyscout or Cacophodon + Gogo**: X copies of "untap target permanent" untap Gogo and X − 1
   permanents for 2X; needs permanents that tap for 3+.
8. **Sonic the Hedgehog**: the Treasures enter tapped. Missing: an untapper for Treasures.

## Off-seed: Karolina Dean, Runaway + Echo + Aura of Dominion + Torchling (beaten outright)

Karolina ({3}{R}, legendary creature, colour identity WUBRG): "At the beginning of your first main
phase, add {W}{U}{B}{R}{G}. This mana can't be spent to cast spells from your hand." The trigger uses
the stack and comes from a creature, so Echo copies it: +5 against 3 a pass (Echo {1}, Aura {1},
Torchling {R}). Unlimited mana for abilities and for spells cast from other zones, including the
command zone. MV 14; your precombat main phase, T+1; $6.14. Karolina 0, Echo 0, Aura 70, Torchling 33.
Not in Spellbook; a web search found no write-up.

Checked in review: beaten outright by Echo + Fleet Captain Christopher Pike + a creature that taps for
2 (round 3, U, MV 7 to 9). Pike's line has three cards against four, one colour against five, instant
speed against your first main phase, and unrestricted mana; either line's Echo can be the commander.

## Best five (all fail)

1. **Raphael + Echo + Aura of Dominion + Torchling** (UR): unlimited red mana until end of turn when
   Raphael blocks a 4-power attacker. Beaten by Raphael + Blazing Sunsteel.
2. **Raphael + Gogo + Aura + Torchling** (UR): the same from 3 damage. Beaten the same way.
3. **Karolina Dean + Echo + Aura + Torchling** (WUBRG, off-seed): +2 a pass in your main phase. Beaten
   by Echo + Pike.
4. **Raphael + Dynamo + Voltaic Construct** (R): mono-red version; generic untapper.
5. **Raphael + Pyrohemia + Pariah's Shield** (R): asymmetric Pyrohemia loop; beaten by Sunsteel.

Sources: https://commanderspellbook.com/combo/2723-7283/ ; https://commanderspellbook.com/combo/4629-7283/ ;
https://draftsim.com/raphael-infinite-mana-combo/ ; https://edhrec.com/combos/raphael-ninja-destroyer ;
https://edhrec.com/combos/karolina-dean-runaway
