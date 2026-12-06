# Seeds tried: closing the near misses (round 5, 2026-12-06)

**Method**

1. Collect every near miss: `scripts/collect.py` prints each findings.md "Near misses" section and the
   seeds.md lines that say "missing", "breaks even", "one short" or "next search".
2. Turn each "missing" into a text search over the local Scryfall data: `q.py` (regex search with
   CARDNAME substitution and colour-identity and type filters); `abil.py` (matches an activated
   ability's cost and effect separately: no {T}, mana at most N).
3. Check each closure on Spellbook (`sb.py`) and the web.

**Scripts** (`combos/near-misses/scripts/`): `sb.py` (from `commanders/`, 3.0 s apart, cache outside
git); `cards.py`, `grep_text.py`, `show.py` (from `states/`); new: `q.py`, `abil.py`, `collect.py`.
Spellbook: one request at a time, no 429s, no bulk export.

## Every near miss collected (83) and what became of it

Sources: BE = blink-engines, BK = break-even, CG = colour-gaps, CZ = command-zone, CM = commanders,
CA = copied-abilities, NC = new-cards, NM = new-mechanics, OT = opponent-triggers, RC = rare-counters,
ST = states, TK = token-kinds. "Logged" means carried over with the earlier reason and no new work.

| # | Src | Near miss | Missing | Outcome |
| --- | --- | --- | --- | --- |
| 1 | BE | Gandalf the Grey + Kitten + Skycoach Conductor (0 net) | a payoff that turns cast triggers into mana | Logged: Kitten 1,909; the 4-card Storm-Kiln version loses to Niv-Mizzet, Parun + Curiosity |
| 2 | BE | Kitten + Emeritus of Abundance + Lotus Petal (−1) | a free artifact making 2+ | Already fixed by LED (blink combo 4) |
| 3 | BE | Kitten + Treachery + Shimmering Wings | — | Logged: beaten by Kitten + Peregrine Drake + Aura |
| 4 | BE | Kitten + Rain of Riches / Stimulus Package + Crown (0 net) | a third Treasure | Already fixed by Heroes for Hire (blink combo 2) |
| 5 | BE | Victor Timely + Kitten | a second artifact | Logged: 4 cards |
| 6 | BE | The Mirari Conjecture + Kitten | — | Dead (the spell is still on the stack) |
| 7 | BE | Flickering Hound + Workhorse or Ancestral Statue (0 net) | more mana from each blink | **Closed:** Hound + Statue + Peregrine Drake (+1), Great Whale or Palinchron (+3). Low value (Hound 685); beaten by Deadeye + Drake (1409-3821) |
| 8 | BE | Ideation + Gleaming Splendor / Tataru Taru | — | Dead (once-per-turn text) |
| 9 | BE | Spare Kitten blink on Arcade Gannon + Hound + Ballista | — | Logged: lookalike |
| 10 | BK | Spiritcall + Storm-Kiln + Staff or Lwaxana (0 net) | a third mana each cast | Open: Roxanne in place of Staff still breaks even; Birgi (476) is the known 4th card |
| 11 | BK | Berta + Wizard's Staff | a repeatable counter-putter costing 1 | Logged: none exists |
| 12 | BK | Dr. Beverly Crusher + Prize Pig | gain 3+ life repeatably for 1 | Logged: none exists |
| 13 | BK | Kykar + Crown + doubler | Birgi | Logged: 4 cards |
| 14 | BK | Plunderer + Spawnsire + Staff | — | Logged: Plunderer is universal |
| 15 | BK | Free cast loops + Birgi | — | Logged: payoff-only supersets |
| 16 | BK | Birgi + Ignus + Lwaxana / Throne / Staff | — | Logged: Birgi 476 |
| 17 | CG | Starving Revenant + Nefarious Lich | a can't-lose piece | Logged |
| 18 | CG | Revenant + Oloro / Well of Lost Dreams / Dawn of Hope | free lifegain-to-draw | Logged: only Lich's Mastery |
| 19 | CG | Lich's Mastery + second-card lifegainers | lifegain on every draw | Logged |
| 20 | CG | Vilis + Spiteful Visions | life loss on draw for you only | Open: none exists |
| 21 | CG | Heroic Feast + Ballista, mono-G | a green lifelink source | Logged (Spellbook 3693-7743 with a prerequisite) |
| 22 | CG | Springheart Nantuko + Lotus Cobra + Sunscorched Desert | — | Logged: 4 pieces, variant |
| 23 | CG | Glaring Fleshraker + Hullbreaker + 0-cost spell | — | Logged: variant of the Hullbreaker combos |
| 24 | CZ | Adric + Thirteenth Doctor + Incubation Druid (0 net) | one more mana a pass | **Closed, passes:** Mona Lisa or Heronblade (+1), Kami or Doc Samson (+2). Finding 2 |
| 25 | CZ | Ellie, Vengeful Hunter | persist or undying lifegain creature in BRG | Open: none exists |
| 26 | CZ | Brallin + Shabraz | a free looter | Open: none exists |
| 27 | CZ | Pir + Toothy | — | Logged: library-limited |
| 28 | CZ | Halsin + Agent + Plunderer + Greaves | — | Logged: 4 pieces, Plunderer |
| 29 | CM | Lwaxana + Neheb + Aggravated Assault | — | Logged: nothing to gain |
| 30 | CM | Lwaxana + Storm-Kiln | a red self-returning instant | Logged |
| 31 | CM | Lwaxana + Goldspan | mono-red repeatable targeting spell at 3 or less | **Closed:** Crown of Flames, +2. Already found by the break-even round; low value (Goldspan 374) |
| 32 | CM | Lwaxana + Magda + Clock of Omens | an artifact Dwarf | Logged |
| 33 | CM | Lwaxana + Karlach / Scourge | — | Dead: a fixed number of combats |
| 34 | CM | Spider-Man and other lifegain-counter commanders | — | Logged: lose to Heliod + Ballista |
| 35 | CM | Auntie Blyte | a free untap + {1}{R} | Open: generic untappers only |
| 36 | CA | Echo + Karlach / Scourge | untaps in the extra combats | Logged |
| 37 | CA | Echo + Ioreth | a legendary creature tapping for 2+ | Logged: Ioreth is generic |
| 38 | CA | Echo or Gogo + Xolatoyac / Thirteenth | — | Gogo + Thirteenth is known; Adric version is finding 2 |
| 39 | CA | Weaver + Faces of the Past | — | Logged: one shot each death |
| 40 | CA | Weaver + Jeskai Ascendancy / All-Out Assault | — | Logged: 4 colours |
| 41 | CA | Echo + Village Bell-Ringer | — | Logged: beaten by Gilraen |
| 42 | CA | Unbound Flourishing + Magus of the Candelabra | an untapper | Logged: Freed 899 |
| 43 | CA | Kurkesh + Candelabra + Voltaic Key | — | Logged: known |
| 44 | CA | Berta + Unbound + Freed (0 net) | — | Logged |
| 45 | CA | Ertha Jo + Pike + Kiora's Follower + dork | — | Logged: 4 cards |
| 46 | CA | Echo + Raph & Leo | — | Logged: only Echo keeps attacking |
| 47 | NC | Echo, Perceptive Prodigy + Seeker (−{1}) | — | Logged |
| 48 | NC | Pike | an untapper + a 2-mana creature | Logged: Rok-Tahk + Pili-Pala does more |
| 49 | NC | Hugh, First of Many | — | Logged: break-even at best |
| 50 | NC | Replicator | a token that untaps it and makes 2+ | Logged |
| 51 | NC | Command Chair | a free artifact untapper | Open: none exists (see 77) |
| 52 | NC | Dwarven Mauler | a payoff for free equips | **Closed:** Crackdown Construct. Beaten by Crackdown + Lightning Greaves (876-4944) |
| 53 | NC | Tal Shiar Analyst | — | Dead: only an outlet |
| 54 | NM | Colorstorm Stallion | a free 5-mana spell that recurs, or tokens that make coloured mana | Open: Mana Echoes gives only {C} |
| 55 | NM | Kitten + Elite Interceptor + Topiary Lecturer | a {G}→{W} converter | Already fixed by Bloom Tender (new-mechanics combo 2) |
| 56 | NM | Abigale, Poet Laureate | a counter-to-creature-cast piece | Logged |
| 57 | NM | Skycoach Conductor + Biblioplex Tomekeeper | {U} each pass | **Closed** with Swarm Intelligence + Cloud of Faeries (4 pieces). Fails: Spellbook's 3-piece closers |
| 58 | NM | Codie + Interceptor + Bloom Tender (−2) | — | Logged |
| 59 | OT | Troi + Krav + Plunderer | — | Logged: Plunderer is universal |
| 60 | OT | Questing Phelddagrif + Revel in Riches + Illness (0 net) | a second Treasure each death | **Closed:** a token doubler (1,037–1,301 combos) or Thornbite Staff. Low value; beaten by 476-1636 |
| 61 | OT | Red Death + Tithe + Freed / Pemmin's Aura | — | Logged: universal untappers |
| 62 | OT | Troi + Earthcraft / Parents / Altar + Mastermind / Splendor (−1) | a no-tap opponent-draw forcer at {1} or less | Open: none exists |
| 63 | OT | Lwaxana on Troi, Winging It | — | Logged: 4 pieces |
| 64 | OT | Commander William Riker + Smothering Tithe | a generic untapper | Logged |
| 65 | RC | Myojin + Urban Daggertooth + Darksteel Plate | — | Logged: worse than Daggertooth + Ballista |
| 66 | RC | Mana rocks that put counters on themselves | a free artifact untapper | Open (see 77) |
| 67 | ST | Clive + Barbara + haste (−2) | a second chapter trigger | **Closed:** Roaming Throne (+2). Lookalike of Clive + Barbara + Evangel; Zirda only breaks even |
| 68 | ST | Clive + Barbara + Dathon (0 net) | +1 a pass | Open: Throne makes it 4 pieces |
| 69 | ST | Urabrask + Barbara + Dathon (0 net) | an artifact-enters payoff | **Closed, passes narrowly:** Crime Novelist, Fireweaver, Fateful Discovery or Roxanne. Finding 3 |
| 70 | ST | The Celestus + Component Collector (−2) | a trigger doubler + a rock that taps for 3 | **Closed** with Lwaxana + Gilded Lotus (+1, 4 pieces). Fails: no payoff, wins on nothing |
| 71 | ST | Summon: G.F. Ifrit | — | Dead |
| 72 | ST | Immovable Rod | a dungeon room that makes net mana | Logged |
| 73 | ST | Balance of Terror | — | Dead |
| 74 | TK | Hazel + Nuka-Cola + Bilbo (0 net) | one more mana or untap | **Closed, passes:** Nimbleclaw (+1); better as Hazel + Font + Nimbleclaw. Finding 1 |
| 75 | TK | Ekthi + Gemcutter + Plunderer | a free sacrifice outlet | Logged: Plunderer is universal |
| 76 | TK | Gemcutter + Mutagen Man | a payoff for activating abilities | **Closed:** Crackdown Construct. Beaten by 876-4944 |
| 77 | TK | The Cabbage Merchant + Ragost / Gourmand's Talent | a repeatable artifact untapper | Open: no no-tap colourless one exists |
| 78 | TK | Roxanne + Ninja Pizza / Jaheira | an artifact-token maker at 1 or less, no tap | None exists. Roxanne closes Goldspan + Crown instead (+1, low value) |
| 79 | TK | Bag End Banquet + Ragost / Gourmand's Talent | an untapper payable in colourless | Open (see 77) |
| 80 | TK | Splinter + Mutagen Man + persist | a sacrifice outlet that isn't universal | Logged: 4 pieces |
| 81 | TK | Senator Peacock + Ulvenwald Mysteries + Soultrader | — | Logged: life-limited |
| 82 | BE seeds | Adventurous Eater + Basking Broodscale (0 net) | — | Logged: dead |
| 83 | BK seeds | Cloud of Faeries + Deadeye + ETB doubler | — | Logged: Deadeye + Drake (1409-3821) does it in two |

The states seeds also asked for "any other legend whose back-face Saga makes mana and returns itself".
Clive and Urabrask are still the only two found.

## Searches run

- **Doublers for Clive:** "triggers an additional time" for chapter or legendary triggers in mono-R:
  none. Off-colour hits: Roaming Throne, Norn's Choirmaster, Elesh Norn, Panharmonicon, Lwaxana.
- **Haste with doubling:** The Fire Crystal, Rising of the Day and others: none.
- **UG mana creatures for Adric** ("Add X mana of any one color"): Mona Lisa, Heronblade Elite, Kami of
  Whispered Hopes, Doc Samson.
- **Activation payoffs** ("whenever you activate an ability"): Crackdown Construct is the only free
  one. Rings of Brighthearth, Kurkesh and Burning-Tree Shaman are paid or self-damaging.
- **Untappers for Hazel** (activated "untap two other target permanents" and similar): Nimbleclaw
  Adept. Food makers: Transmutation Font.
- **Cheap no-tap opponent-draw forcers** (`abil.py --nocost '\{T\}|\{Q\}' --maxmana 2`): 11 cards, none
  fit.
- **No-tap artifact untappers payable in colourless:** Clock of Omens, Voltaic Construct, Mind Over
  Matter, planeswalkers. None fit.
- **Artifact-token makers at 1 or less without tapping:** none. Spells that target creatures and make
  Treasures: Goldspan Dragon only.
- **Persist or undying lifegain in BRG:** none. Free looters: none. Asymmetric "lose life on draw":
  none.
- **Mana triggers on entering or casting**, for Skycoach and Hound: Peregrine Drake, Great Whale and
  Palinchron for Hound; Swarm Intelligence + Cloud of Faeries for Skycoach.
- **Paid self-untap abilities** (": Untap CARDNAME"): 12 cards, none useful for Auntie Blyte.
- **UB legends with Food or artifact themes:** Golbez, Crystal Collector is the best fit.

**Spellbook card counts fetched (2026-12-06)**

| Card | Combos | Card | Combos | Card | Combos |
| --- | --- | --- | --- | --- | --- |
| Kami of Whispered Hopes | 162 | Doc Samson | 199 | Mona Lisa | 73 |
| Heronblade Elite | 82 | Adric | 59 | The Thirteenth Doctor | 57 |
| Hazel's Brewmaster | 52 | Transmutation Font | 24 | Nimbleclaw Adept | 41 |
| Crackdown Construct | 80 | Gemcutter Buccaneer | 21 | Mutagen Man | 12 |
| Dwarven Mauler | 0 | Crime Novelist | 73 | Reckless Fireweaver | 23 |
| Fateful Discovery | 48 | Roxanne | 16 | Urabrask | 92 |
| Barbara Wright | 78 | Dathon | 0 | Goldspan Dragon | 374 |
| Crown of Flames | 98 | Umbral Mantle | 308 | Drogskol Reaver | 27 |
| Shabraz | 131 | Brallin | 19 | Illness in the Ranks | 0 |
| Arbor Adherent | 109 | Hullbreaker Horror | 109 | Mox Amber | 83 |
| Flickering Hound | 685 | Peregrine Drake | 369 | Ancestral Statue | 146 |

**Spellbook variant queries**

| Query | Result |
| --- | --- |
| `card:"Hazel's Brewmaster" card:"Nimbleclaw Adept"` | 0 |
| `card:"Transmutation Font" card:"Nimbleclaw Adept"` | 0 |
| `card:"Hazel's Brewmaster" card:"Transmutation Font"` | 0 |
| Font's and Nimbleclaw's full lists | Clock of Omens / Manufactor and Scepter / Ashaya templates |
| `card:"Adric, Mathematical Genius" card:"Doc Samson, Super Psychiatrist"` | 0 |
| `card:"The Thirteenth Doctor" card:"Mona Lisa, Science Geek"` | 0 |
| `card:"Goldspan Dragon" card:"Crown of Flames"` | 1645-3809, 1645-3284-3809 |
| `card:"Goldspan Dragon" card:"Roxanne, Starfall Savant"` | 0 |
| `card:"Roxanne, Starfall Savant"` | 16 combos, none with a Treasure maker |
| `card:"Gemcutter Buccaneer" card:"Crackdown Construct"` | 0 |
| `card:"Urabrask // The Great Work" card:"Barbara Wright"` | 0 |
| `card:"Flickering Hound" card:"Ancestral Statue"` | 0 |
| `card:"Deadeye Navigator" card:"Peregrine Drake"` | 1409-3821 |

Result leaders (ordering −popularity): `ci:ub result:"Infinite colored mana"`: 513-3682; UB "Infinite
tapped Food tokens": Nuka-Cola + Manufactor + KCI; rgwu "Infinite colored mana": 513-3682 and the
Breach lines.

**Web searches:** six. Hazel / Font / Nimbleclaw twice, Mona Lisa + Thirteenth + Adric, Urabrask +
Barbara, Lwaxana + Goldspan + Crown: nothing. Roxanne + Goldspan: deck lists only.

## Next searches

- A no-tap artifact untapper payable in colourless would close five near misses at once (51, 66, 77,
  79 and Command Chair). None exists; watch new sets for one.
- A no-tap opponent-draw forcer at {1} or less would close Troi.
- A persist or undying lifegain creature in B, R or G would close Ellie.
- Another legend whose back-face Saga makes mana and returns itself would extend the Clive and
  Urabrask pattern.
