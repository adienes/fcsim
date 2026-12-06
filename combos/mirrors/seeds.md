# Seeds tried: mirror loops (round 6, 2026-12-06)

Scripts are in `combos/mirrors/scripts/`. The response cache was kept in the session scratchpad. One
request at a time, 3 s apart, 60 s wait on HTTP 429; no 429s occurred.

- `sb.py`: Spellbook client (a copy of role-swaps'). `v '<query>' [--limit N] [--order -popularity]`
  and `c "Card" ...` (variantCount and features).
- `sb_results.py`: `count 'Result' ...`; `fetch [--max N] [--extra q] 'Result' ...` writes every combo
  with a result to `mir_loops.jsonl`.
- `sb_cardloops.py`: `[--max N] NAME ...` fetches each card's known combos by popularity.
- `sb_features.py`: pages `/features/` (1,354 features).
- `cards.py` (from opponent-triggers), `show.py` (from states).
- `mirror.py`: `counts`; `watchers KIND [self|opp|any] [-v]` (triggers on you, on opponents or on any
  player doing KIND: draw, discard, mill, lose, damage, dies, bounce, sac, gain, cast, token, land,
  counter, exile, tapped); `closers KIND [-v]` (effects that make a target player do KIND); `names
  KIND self [--min N]`.
- `partners.py --key NAME [--top N]`: a key card's known combos, with partner counts and text.
- `mirror_table.py`: for each self-watcher, its mirrors of the same kind and effect class, and the
  targetable closers among its partners.

## Step 1: self-directed loops collected

Spellbook result names and their combo counts:

| Result | Combos |
| --- | --- |
| Infinite draw triggers | 13,282 |
| Infinite card draw | 10,547 |
| Infinite self-mill | 5,656 |
| Infinite self-discard triggers | 4,039 |
| Near-infinite lifeloss for all players | 796 |
| Near-infinite self-discard triggers | 783 |
| Near-infinite card draw | 693 |
| Near-infinite draw triggers | 533 |
| Draw the game | 528 |
| Near-infinite self-mill | 145 |
| Infinite draw triggers for all players | 127 |
| Near-infinite damage to all players | 120 |
| Infinite card draw for all players | 109 |
| Near-infinite card draw for all players | 12 |
| Infinite self-discard triggers for all players | 11 |
| Near-infinite draw triggers for all players | 6 |
| Near-infinite self-discard triggers for all players | 4 |
| Infinite self-mill on your next turn | 3 |
| Infinite damage to all players | 1 |

Fetched up to the 1,000 most popular per result: 3,838 rows, about 2,000 distinct combos; 758 after
dropping the generic engines (Sensei's Top + Falco Spara, Radiant Solar, altars, Mind Over Matter
shells). Self-watchers named in those loops: 94 (draw 44, discard 33, damage 8, mill 7, lose life 6,
bounce 1). Also fetched the combos of 46 symmetric or targeted pieces (Temple Bell, Lore Broker, Kwain,
Faerie Mastermind, Spear Spewer, Syr Konrad, Otherworld Atlas, Folio of Fancies, Scrawling Crawler,
Flumph, Xyris, Orcish Bowmasters, Kenrith, Krav, Super-Skrull, Red Death, Dire Undercurrents, Ms.
Bumbleflower, Alania, Kavu Lair, Fell Stinger, Mindcrank, Master of Lake-town, Kefka and others). Total
140 keys, 4,602 rows, 6,524 distinct combos.

## Step 2: mirror pairs checked (self piece and count → mirror → outcome)

Token when someone draws:

1. The Watcher in the Water 176 → Troi 0, with Dire Undercurrents: the round-4 find; reconfirmed.
2. The Locust God 865 → Troi, Xyris 26, Bowmasters 170, Smothering Tithe 146. The Locust God's known
   closers all make you draw; the only targetable closer is Dire. The Krav + Locust God + Plunderer
   mirror is round 4's Troi + Krav near miss.
3. Nadir Kraken 176 → Troi + Dire + an altar: beaten by Troi + Dire.
4. Xyris's 26 known combos with Troi swapped in: Aura of Dominion + Red Death **passes** (finding 1);
   Intruder Alarm + Cephalid Looter or Red Death are near misses (Alarm 1,543); Intruder Alarm + Lore
   Broker loots you too; Flumph + Pandemonium, Terror of the Peaks or Warstorm Surge is a near miss;
   Breath of Fury + Fervor uses Xyris's own combat draw; Thallid Soothsayer + Wedding Ring triggers on
   the opponent's turn; Folio of Fancies + Mind Over Matter + Ashnod's Altar uses Ashnod's Altar
   (6,726).
5. Orcish Bowmasters 170: amass makes a new token only when no Army remains, so a Troi swap is the
   Krav line (round 4).

Counters when you draw:

6. Lyla 192, Iron Man 90, Wizard Class 133, Stark's Ingenuity 100, Kianne 56, Toothy 42, Data 35 →
   Leela, Sevateem Warrior (0) and similar: counters on itself only, no targetable closer.

Life gained or lost when someone draws:

7. Sheoldred, the Apocalypse 105 and Vilis 117 → Curse of Fool's Wisdom 2. No card makes an opponent
   draw when they lose life. The donated Vilis + Curse is a lookalike of Harmless Offering + Vilis +
   Underworld Dreams (known).
8. Vilis → Kefka, Court Mage (you draw); Kefka + Psychosis Crawler is known.

Discard:

9. Bone Miser, Mary Read → Waste Not, Nath, Aclazotz, Spirit Cairn: the discarder chooses, and the
   hand runs out.
10. Megrim + a damage-to-discard creature: needs both on one source; bounded by hand size.
11. Dire Undercurrents' black half → Waste Not: the discarder chooses.

Mill:

12. Narcomoeba, Grolnok, Colossal Grave-Reaver, Hedge Shredder → Undead Alchemist, Lorcan: creature
    cards only, so probabilistic. Nothing returns a resource per opponent mill.
13. Mindcrank 5, Master of Lake-town 40 → known with Bloodchief Ascension and Duskmantle Guildmage.

Damage to you:

14. Darien, King of Kjeldor 1,482 → combat-damage token makers; Molten Lavamancer (once each turn).
15. Spear Spewer + Dissipation Field: relies on damaging yourself.
16. Pyrohemia or Pestilence + Smaug or Raphael: no activated "each creature and each opponent"
    lookalike exists.
17. Auntie Blyte 2 → noncombat damage payoffs: none returns a token or counter per hit.

Dies:

18. Pitiless Plunderer 3,282 → Revel in Riches 36: the opponents' creatures run out; round 4's near
    miss.

Symmetric to targeted:

19. Temple Bell 7 → no colourless twin that targets.
20. Faerie Mastermind 40 → Kenrith (402): one Treasure per Tithe pays only a quarter.
21. Lore Broker 6 → Cephalid Looter 3 (known with Xyris and Bowmasters + Alarm).
22. Flumph 6 (you and target opponent): no opponent-only twin. Bowmasters + Flumph is known.
23. Kavu Lair 8: the creature's controller draws, so it isn't targetable.
24. Ms. Bumbleflower 31: a cast trigger; known with Shrieking Drake + Crystalline Crawler.
25. Krav 4, Super-Skrull 36, Red Death 67, Cybernetica Datasmith 1, Fell Stinger 10, Alania 13: the
    targeted-draw lines are all known.
26. Draw the game (528): mandatory symmetric loops; not relevant to mirroring.

## Dead ends, with reasons

- No card makes an opponent draw when they lose life, get a counter or discard. That closes the
  mirrors of Vilis, Sheoldred, the counter-on-draw family and Bone Miser.
- Saltwater Stalwart, Molten Lavamancer, Thought-Knot Seer, Vault Plunderer, Unscrupulous Contractor,
  Fell Stinger: their targeted draw fires only on their own damage, ETB, LTB or exploit.
- Discard and mill mirrors: the discarder chooses (Waste Not), or only creature cards count.
- The Pestilence and Pyrohemia family: every activated version hits each player, you included.
- Smothering Tithe as a mirror of a token-on-draw watcher: the opponent may pay {2}.

## Next seeds

- **Donation mirrors.** Hand the self-watcher to an opponent and aim the loop's other piece at them.
  Spellbook knows only the Vilis + Harmless Offering family. Round 4 counted 79 donate effects;
  repeatable ones include Zedruu, Bazaar Trader and Jinxed Idol.
- **Troi lookalike swaps across Orcish Bowmasters' 170 combos**, not only Xyris's 26.
- **An indestructible damage sponge with "target opponent draws"** would turn the Flumph lines into
  two-card opponent-only loops.

## Counts (Spellbook variantCount, 2026-12-06)

Troi, Winging It 0; Cybernetica Datasmith 1; Auntie Blyte 2; Curse of Fool's Wisdom 2; Cephalid Looter
3; Krav 4; Mindcrank 5; Flumph 6; Lore Broker 6; Temple Bell 7; Dire Undercurrents 8; Kefka, Court
Mage 9; Fell Stinger 10; Alania 13; Xyris 26; Ms. Bumbleflower 31; Data, New Life 35; Super-Skrull
36; Master of Lake-town 40; Faerie Mastermind 40; Toothy 42; Kianne 56; Red Death 67; Aura of Dominion
70; Pandemonium 78; Iron Man 90; Stark's Ingenuity 100; Sheoldred, the Apocalypse 105; Vilis 117;
Wizard Class 133; Smothering Tithe 146; Orcish Bowmasters 170; Nadir Kraken 176; The Watcher in the
Water 176; Lyla 192; Kenrith 402; Pemmin's Aura 860; The Locust God 865; Freed from the Real 899;
Darien 1,482; Intruder Alarm 1,543; Pitiless Plunderer 3,282; Ashnod's Altar 6,726.
