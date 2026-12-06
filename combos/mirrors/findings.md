# Findings: mirror loops (round 6, 2026-12-06)

The seed: take known loops whose result points at yourself (you draw or mill your own library, lose
life, discard, lose your own permanents) or is held back by doing so. For the key piece of each, find
its mirror: the same trigger watching opponents, or the reverse. Then close the loop with a piece that
targets a player of your choice and gives the opponent no "may". The model is round 4's Troi, Winging
It + Dire Undercurrents, the mirror of the known The Watcher in the Water + Dire Undercurrents.
Spellbook was queried on 2026-12-06.

**Brackets** (Wizards' updates of October 21, 2025 and February 9, 2026): bracket 2 bars intentional
two-card infinite combos; bracket 3 bars cheap early two-card infinites. Every combo below has three
pieces and no Game Changer.

No new two-card mirror closed: Troi + Dire Undercurrents is still the only one. One variant passed.

## 1. Troi, Winging It + Aura of Dominion + Red Death, Shipwrecker (variant)

| Piece | Cost | Price | Spellbook variantCount |
| --- | --- | --- | --- |
| Troi, Winging It | {3}{W}, legendary creature 3/2 | $3.30 | 0 |
| Aura of Dominion | {U}{U}, Aura | $2.20 | 70 |
| Red Death, Shipwrecker | {U}{R}, legendary creature 1/3 | $0.33 | 67 |

Colour identity WUR. Total mana value 8. Price $5.83. No Game Changers. Highest variantCount 70.

**Text that matters**

- Troi: "Whenever an opponent draws a card during your turn, create a 1/1 blue Faerie creature token
  with flying."
- Aura of Dominion: "Enchant creature / {1}, Tap an untapped creature you control: Untap enchanted
  creature."
- Red Death: "Alluring Eyes — {T}: Goad target creature an opponent controls. That player draws a
  card. You add {R}."

**Start.** Troi and Red Death on the battlefield; Red Death free of summoning sickness and wearing
Aura of Dominion; your turn; at least one opponent controls a creature. No mana needed.

**Loop, one pass**

1. Tap Red Death targeting a creature opponent A controls. It resolves: the creature is goaded, A
   draws 1, and you add {R}. Mana: +{R}.
2. A drew during your turn, so Troi creates a 1/1 blue flying Faerie. The {R} stays in the pool until
   the step ends.
3. Activate Aura of Dominion: pay {1} with the {R} and tap the new Faerie. Red Death untaps. Mana: 0.
4. Go to step 1.

Net per pass: +1 tapped 1/1 flying Faerie; A has one card fewer in the library; no mana spent; Red
Death untapped again.

**Ending it.** When A's library is empty, switch to another opponent's creature. A draw from an empty
library draws no card, so Troi makes no Faerie: pay that pass's {1} by tapping Troi or any other
untapped creature you control. The opponent who drew from the empty library loses at the next
state-based check (CR 704.5b). One chain kills one opponent at once; the others are left with empty
libraries and lose at their next draw. Each extra untapped creature pays for one more kill inside the
turn.

**Output.** Near-infinite 1/1 blue flying Faeries (one for each card in the opponents' libraries;
tapped, but they untap in your next untap step), draw triggers for any number of opponents, creature
ETBs, goaded opposing creatures. It wins by decking with no outlet; a draw punisher (Underworld
Dreams, Nekusar) or an ETB pinger (Impact Tremors) kills inside the loop.

**Novelty: variant** of 608-725-5516, Xyris, the Writhing Storm + Aura of Dominion + Red Death (GUR,
popularity 6), with Troi in Xyris's place. Both make a 1/1 token when an opponent draws; Troi works
only on your turn but has no draw-step exception. `card:"Troi, Winging It"`: 0. Red Death's 67 combos
include Aura of Dominion or Intruder Alarm only in the two Xyris lines (608-725-5516, 608-1636-5516).
Web search for Troi with Red Death, Aura of Dominion or Intruder Alarm: only card pages.

**Competes with** (`ci:wur result:"Infinite card draw for any number of opponents"`, by popularity):
Red Death + Chromatic Orrery + Freed from the Real (UR, popularity 279, 1283-4222-5516); Red Death +
Chromatic Orrery + Pemmin's Aura (UR, 237); Red Death + Mycosynth Lattice + Freed or Pemmin's (UR, 94
and 80); Xyris + Aura of Dominion + Red Death (GUR, 6).

- **Wins on:** price ($5.83 against about $42 for the Orrery lines); mana value (8 against 12); output
  (a flying army, where the Orrery and Lattice lines leave nothing); specificity (every piece under
  150, against Freed 899 and Pemmin's 860); colours against the Xyris line (Jeskai, not Temur).
- **Loses on:** colours (adds white to the UR lines); timing (your turn only; the Orrery lines run at
  instant speed); Aura of Dominion is weak alone, while Chromatic Orrery is a strong rock; it needs a
  creature on an opponent's side, as every Red Death line does.
- **Not beaten outright.**

**Limits checked and rulings.** Red Death's ability is not a mana ability and uses the stack (ruling
2024-03-08); if the targeted creature becomes illegal, the ability does nothing (no mana, no draw).
Aura of Dominion taps a creature as a cost, not with {T}, so a summoning-sick Faerie can pay it (CR
302.6 restricts only a creature's own {T} abilities); Spellbook's Xyris version taps the new Snake the
same way. Troi's "during your turn" is a timing condition, not a once-a-turn limit. Red Death targets a
creature, so Leyline of Sanctity doesn't stop it; a hexproof or shroud creature does. No opponent
choice anywhere.

**What stops it.** Instant-speed removal on Troi, Red Death or the Aura; an opponent sacrificing or
flickering their only targeted creature in response (start with an opponent who has several creatures
or no sacrifice outlet); Spirit of the Labyrinth; an opponent's Narset, Parter of Veils; Laboratory
Maniac or Jace, Wielder of Mysteries on an opponent's side; Stifle effects.

**Commander candidates** (identity RUW): Kykar, Wind's Fury; Elsha of the Infinite; Narset,
Enlightened Master.

**Confidence:** high on the loop (Spellbook's Xyris pass step for step); medium on its value next to
the instant-speed UR Orrery lines.

## Near misses

- **Troi + Intruder Alarm + Cephalid Looter** (WU). Looter's {T} makes opponent A draw and then
  discard; Troi makes a Faerie; the Faerie's entering untaps all creatures, so the Looter goes again.
  Free; only opponents draw. A variant of 608-1636-2053 (Xyris, GUR) and the Bowmasters version (UB).
  Misses because Intruder Alarm (1,543 combos) does the untapping, and it stops your own creatures
  untapping too. Troi + Intruder Alarm + Red Death (WUR) works the same way.
- **Troi + Flumph + Pandemonium** (RW; or Terror of the Peaks or Warstorm Surge). A Faerie enters,
  Pandemonium has it deal 1 damage to Flumph, you and a target opponent each draw, Troi makes another
  Faerie. A variant of 608-2584-2677 (Xyris + Flumph + Pandemonium) in two colours instead of four.
  Misses: Flumph (0/4) dies after four passes without indestructible, and you draw a card for every
  card an opponent draws, so you deck first. Orcish Bowmasters + Flumph (2677-3862) already exists.
- **Troi + Krav, the Unredeemed + Pitiless Plunderer** (WB): round 4's near miss (Plunderer 3,282); the
  mirror of the known Krav + The Locust God + Plunderer (1339-2354-4871).
- **Harmless Offering + Vilis, Broker of Blood + Curse of Fool's Wisdom** (BR): mirrors the known
  self-loop Vilis + Curse (3965-4691). Give Vilis to opponent A and curse A; A draws, loses 2 and draws
  2 until dead. A lookalike of Harmless Offering + Vilis + Underworld Dreams (2720-3090-4691); the Curse
  costs 6 against Dreams' 3.
- **Leela, Sevateem Warrior and other counter-on-opponent-draw pieces** (mirrors of Lyla, Iron Man,
  Wizard Class, Stark's Ingenuity, Kianne, Toothy, Data): counters only on themselves, and no
  targetable closer.

## Beaten outright or known

- Xyris or Orcish Bowmasters + Intruder Alarm + Cephalid Looter, Lumengrid Augur or Lore Broker: known.
- Flumph + Orcish Bowmasters (2677-3862); Xyris + Flumph + Pandemonium, Terror of the Peaks or
  Warstorm Surge: known.
- Kefka, Court Mage + Psychosis Crawler (the mirror of Vilis's self draw): known (2384-6574).
- Mindcrank or The Master of Lake-town + Bloodchief Ascension or Duskmantle Guildmage: known.
- Krav + Orcish Bowmasters + Pitiless Plunderer; Red Death + Chromatic Orrery or Mycosynth Lattice +
  an untapper; Super-Skrull + Smothering Tithe + Training Grounds: known targeted-draw lines.
- Troi + Dire + an altar (Nadir Kraken-style): beaten by Troi + Dire alone.

## Best combos

1. **Troi + Aura of Dominion + Red Death** (WUR, variant of 608-725-5516). Free, decks opponents and
   leaves fliers; $5.83, every piece under 150; beats the UR Orrery lines on price and mana value,
   loses on colours and timing.
2. **Troi + Intruder Alarm + Cephalid Looter** (WU, near miss; Intruder Alarm 1,543).
3. **Troi + Flumph + Pandemonium** (RW, near miss).
4. **Harmless Offering + Vilis + Curse of Fool's Wisdom** (BR, weak variant).

The bottleneck: almost every self-watcher's mirror either doesn't exist (nothing makes an opponent
draw when they lose life, gain counters or discard) or pays only for its own source (Saltwater
Stalwart, Molten Lavamancer). The targetable closers that ask nothing of the opponent are few: Dire
Undercurrents, Krav, Red Death, Cephalid Looter, Kenrith, Faerie Mastermind, Super-Skrull.

Sources: https://playgroup.gg/cards/troi-winging-it ; https://aetherhub.com/Card/TRC/Troi-Winging-It/191
