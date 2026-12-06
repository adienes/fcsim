# Seeds tried: ambush combos, round 2 (round 8, 2026-12-06)

Scripts are in `combos/ambush-2/scripts/`. The response cache stayed in the session scratchpad. One
request at a time, 3 s apart, 60 s wait on HTTP 429; none occurred.

- Copied from round 7: `ambush.py`, `cards.py`, `copyjoin.py`, `sb.py`, `show.py`, `pre_scan.py`.
- `a2scan.py`: `attack [--src creature] [--eff …] [--vcmax N]` lists triggers an opponent's or any
  player's attack can set off; `opp ACTION` covers cast, draw, dies, upkeep, endstep, enter, land,
  discard, target, activate, combat, tap; `window` lists abilities usable only in combat or on an
  opponent's turn. Rows are flagged LIMIT, MAY, IF or PUN.
- `untappers.py`: untappers (target, enchanted, equipped, self) with no {T} or {Q} and no coloured
  cost other than {R}; `--tokens [--maxcost N]` lists red or colourless creature-token makers.
  Exhaust and boast reminder text is stripped, so check those rows by hand.

## Step 1: payoffs collected

| Scan | Rows |
| --- | --- |
| Opponent-attack triggers | 83 |
| Any-player attack triggers | 80 |
| "Attacks you" cards | 101 |
| Loop-shaped opponent-action triggers | 150: cast 36, draw 6, dies 7, upkeep 37, end step 35, enter 3, land 1, discard 6, target 2, activate 1, combat 4, tap 12 |
| Combat or opponent-turn activation windows | 22 |
| "Not your turn" abilities | 86 |

Untappers with no {T}, payable in red or colourless, under 400 combos: Torchling 33, Aura of Dominion
70 and Sword of the Paruns 180 do the job. Retrofitter Foundry, Honor-Worn Shaku, Grim Monolith and
Basalt Monolith untap only themselves; Nature's Chosen and Instill Energy only on your turn. Voltaic
Construct (1,162) and Umbral Mantle (308) are over the cutoff.

## Step 2: candidates checked (27)

1. Roku + Echo + Aura of Dominion + Torchling: passes, +3 a pass.
2. Roku + Gogo + Aura + Fire Nation Archers: passes, +2 a pass at X = 2, kills.
3. Roku + Gogo + Aura + Torchling: worse variant of 1.
4. Roku + Peregrine Dynamo + Aura + Torchling: variant of 1.
5. Roku + Echo + Aura + Archers: loses 1 a pass.
6. Roku + Dynamo + Voltaic Construct: near miss (1,162).
7. Roku + Dynamo, Echo or Gogo + Sword of the Paruns or Umbral Mantle: near miss (180, 308).
8. Roku + Echo + Hellkite Charger: a variant of the known Charger + doubler line, your turn only.
9. Raphael + Echo + Aura + Torchling, or + Sword: needs 4+ (or 5+) damage at once.
10. Camera Launcher, Draconautics Engineer, Fearless Liberator: once only.
11. Mage-Ring Responder, Spawnsire of Ulamog: work, worse than Torchling.
12. Kazuul: the opponent may pay {3}.
13. Search the Premises: Clues only.
14. Curse of Opulence, Curse of Disturbance: one token per attack.
15. Block triggers (Merfolk Skyscout, Brimaz, Gargaroth, Jedit, Savvy Hunter): no loop.
16. Isperia, Mangara, Everett: they only draw.
17. Tahngarth, First Mate + Zidane: one Treasure per attack.
18. Opponent-cast and opponent-draw token makers (Dragonlair Spider, Arasta, Mona Lisa, April O'Neil,
    Cabbage Merchant, Xyris, Troi, Kamber, Moonstone Eulogist) + Echo or Gogo + Aura: lose 2+ a pass.
19. Upkeep token makers (Quark, Koma, Wolverine Riders): no mana.
20. Talismans: {3} for each untap.
21. Chakram Retriever (once a turn), Mirran Spy (163), Tolarian Kraken (105): single untaps.
22. White Plume Adventurer + Echo: needs a completed dungeon.
23. Lavinia is the only mana ability usable only on an opponent's turn; Najeela needs WUBRG.
24. Illusionist's Gambit, Take the Bait: one extra combat.
25. Weaver of Harmony + Mist of Stagnation: on an opponent's upkeep only that player untaps.
26. Forcers (Siren's Call, Maddening Imp, Nettling Imp, Goblin Spymaster, Assault Suit, Red Death,
    Trove, Alluring Siren): all feed Roku's any-player trigger.
27. "Attacks you" cards beyond Reveille Squad (Combat Calligrapher, Faramir, Willie Lumpkin, Queen
    Mother Ramonda and others): deterrents or attacker-side tokens.

## Dead ends, with reasons

- "Attacks you" payoffs are exhausted: beyond Reveille Squad they are taxes, deterrents, or one token,
  Clue or card per attack.
- Opponent-cast, opponent-draw, upkeep and end-step triggers give one token or card and no mana, so
  with a copier and an untapper they lose mana each pass.
- No mono-red untapper of a creature under 150 combos costs red or colourless mana without {T}.
- Echo can't pay for Fire Nation Archers: 6 gained against 7 spent.

## Next seeds

- Spellbook gaps: Echo lacks "Card that Copies Abilities"; Aura of Dominion has no untap feature;
  no template joins "Card that Copies Abilities" with "Creature that adds mana each combat".
- Every card with the feature "Creature that adds mana each combat": which fire on opponents' combats.
- "Dealt damage → add that much mana" triggers (Raphael-style) with Echo + Aura + Torchling.
- Goad as the forcer for any-player triggers, with Red Death as commander.

## Counts (Spellbook variantCount, 2026-12-06)

Echo 0; Lavinia 0; Reveille Squad 0; Kazuul 0; Camera Launcher 0; Comet Storm 3; Fire Nation Archers
5; Avatar Roku 13; White Plume Adventurer 22; Raphael 26; Torchling 33; Red Death 67; Aura of Dominion
70; Gogo 80; The Peregrine Dynamo 98; Tolarian Kraken 105; Mirran Spy 163; Sword of the Paruns 180;
Umbral Mantle 308; Earthcraft 671; Voltaic Construct 1,162. Dominance references: Niv-Mizzet, Parun +
Curiosity (70,253); Reiterate + Jeska's Will (39,765); Neheb, the Eternal + Aggravated Assault
(24,492).
