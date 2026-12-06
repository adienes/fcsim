# Seeds tried: ambush combos (round 7, 2026-12-06)

Scripts are in `combos/ambush/scripts/`. The response cache stayed in the session scratchpad. One
request at a time, 3 s apart, 60 s wait on HTTP 429; no 429s occurred.

- `cards.py` (from opponent-triggers), `sb.py` (from trigger-points, with `all`), `show.py` (from
  states).
- `pre_scan.py`: `count`, `fetch [--max N]` and `show [--rx] [--min-pop]` over Spellbook prerequisite
  searches (single words only; quoted phrases return 0).
- `ambush.py`: classifies every triggered ability by who acts (opponent only, or any player), the
  action, the effect (untap, copy, blink, return, mana, Treasure, token, counter, draw, extra combat,
  haste, cast, goad, steal), and limit and punisher flags. Modes: `counts`; `list ACTION [EFFECT...]
  [--any] [--nolimit] [--vcmax N] [--ci]`; `loopy`.
- `copyjoin.py`: joins "untap all … you control" and 3+-mana triggers with copiers (Echo {1}, creature
  sources; Gogo {X}{X}; Adric {2}{U}; Mister Fantastic; Weaver of Harmony, enchantment sources;
  Abstruse Archaic, colourless sources; The Peregrine Dynamo, legendary sources; Tawnos, artifact
  sources; Strionic Resonator and Lithoform Engine, {2}).

## Step 1: opponent-action triggers

698 opponent-only triggers on 677 cards; 1,143 any-player triggers. Opponent-only, by action:

| Action | Triggers | Action | Triggers |
| --- | --- | --- | --- |
| casts | 142 | discards | 29 |
| step (their upkeep, draw step, end step) | 97 | taps | 16 |
| attacks | 83 | loses life | 9 |
| damage | 73 | activates | 8 |
| creature dies | 58 | plays a land | 6 |
| other | 52 | sacrifices | 5 |
| creature enters | 43 | mills, searches, gains life | 3 each |
| becomes a target | 34 | token, block, untap | 1 each |
| draws | 31 | | |

Only four opponent-only triggers untap all your creatures or permanents, or make 3+ mana: Reveille
Squad (attacks you), Curse of Bounty (the enchanted player is attacked), White Plume Adventurer (each
opponent's upkeep, with a completed dungeon), Famished Foragers (enters, once). Any-player ones:
Avatar Roku (a player attacks), Awakening (each upkeep), Intruder Alarm (a creature enters). 108
abilities are usable only on an opponent's turn or in combat (for example Lavinia).

Spellbook prerequisite scan: `prerequisites:opponent prerequisites:cast` 200 combos;
`… attack` 259; `prerequisites:opponent's prerequisites:turn` 516 ("It is an opponent's turn" 474);
`prerequisites:attacking prerequisites:opponent` 1; `prerequisites:opponent prerequisites:draw` 242.
Known families: Mindslaver + Mages' Contest; Chancellor of the Spires + Displacer Kitten; Switcheroo;
Flamecache Gecko; Retreat to Coralhelm + Ghost Town; Sacred Ground + Price of Glory + a donor.

## Step 2: candidates checked (30)

1. Reveille Squad + Echo + Lavinia: passes.
2. Reveille Squad + Gogo + a creature tapping for 3+: worse variant.
3. Reveille Squad + Echo + Avatar Roku, no mana creature: no loop (Echo copies one trigger per tap).
4. Reveille Squad + Najeela: extra combats are on your turn; the Squad needs attacks on you.
5. Avatar Roku + Echo or Gogo + Sword of the Paruns or Umbral Mantle: near miss on specificity.
6. White Plume Adventurer + Echo + a mana creature: near miss, needs a completed dungeon.
7. Curse of Bounty on yourself + Strionic Resonator or Lithoform Engine: the attacker untaps too.
8. Curse of Bounty, Awakening, Intruder Alarm + Weaver: known; Echo can't copy noncreature sources.
9. Xyris + Dire Undercurrents + Painter's Servant: self-startable, four colours.
10. Watcher in the Water + Dire: known.
11. Forced Fruition: the opponent chooses whether to cast.
12. Perplexing Chimera + Zidane: one Treasure per exchange.
13. Sacred Ground + Price of Glory + donation: known.
14. Defacing Duskmage, Kambal, Tataru Taru: once each turn.
15. Charismatic Conqueror: the opponent chooses.
16. Opal enchantments: turn into creatures once.
17. Wandering Archaic + Abstruse Archaic: the opponent may pay {2}.
18. Coveted Jewel: the attacker takes it once.
19. Burgeoning, Archaeomancer's Map: bounded by hand and lands.
20. Lighthouse Chronologist: known.
21. Faerie Artisans, Theoretical Duplication, Aboleth Spawn: depend on what the opponent plays.
22. Phelddagrif + Illness in the Ranks + Revel in Riches: breaks even.
23. Take the Bait, Illusionist's Gambit: one extra combat.
24. Mage Hunter, Curse of Shaken Faith: copies aren't cast.
25. Goad + "attacks you" payoffs: goaded creatures must attack someone else.
26. "Whenever a creature an opponent controls attacks" payoffs: finite each combat.
27. Surrak, Altanak, Old Fat Spider and other target-draw cards: the Bowmasters donation lines are
    known.
28. Fury Storm, Twincast + Fork on opponents' spells: known.
29. Mindslaver + Mages' Contest: known.
30. Echo + Freed, Pemmin's or Hapatra paid with Roku's red: those untappers need blue.

## Dead ends, with reasons

- Forced casts: none exist; every "opponent casts" forcer says "may".
- Goad sends attackers elsewhere; only Alluring Siren, Trove of Temptation and Taunt force attacks at
  you.
- Step triggers fire once a turn, so they only kick-start a loop.
- Extra combats on an opponent's turn: only Najeela repeats one.
- Opponent-only mana payoffs: Smothering Tithe and Waste Not let the opponent choose; Famished Foragers
  fires once.
- Gift-and-kill loops break even.

## Next seeds

- An untapper under 150 combos that costs red or colourless mana without tapping would complete Roku +
  Echo, which fires on any player's attack.
- Echo, Perceptive Prodigy has no feature tag; rounds 3 and 7 both found new Echo lines, so
  creature-source abilities copied by Echo are still an uncatalogued pool.
- "Whenever one or more creatures attack you" payoffs from creature sources that give tokens or mana,
  paired with Trove of Temptation.

## Counts (Spellbook variantCount, 2026-12-06)

Alluring Siren 0; Echo 0; Fleet Captain Christopher Pike 0; Lavinia 0; Pit Automaton 0; Reveille
Squad 0; Taunt 0; Curse of Bounty 1; Trove of Temptation 1; Prodigal Sorcerer 2; Comet Storm 3; Sacred
Ground 8; Kozilek's Channeler 11; Avatar Roku 13; Omen Hawker 16; White Plume Adventurer 22; Weaver of
Harmony 24; Xyris 26; Adric 59; Palladium Myr 65; Gogo 80; Najeela 163; Strionic Resonator 163;
Coveted Jewel 166; Sword of the Paruns 180; Umbral Mantle 308; Lithoform Engine 315; Walking Ballista
413.
