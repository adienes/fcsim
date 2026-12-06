# Seeds tried: opponents' actions that trigger your cards (round 4)

Session 2026-12-06. Scripts are in `combos/opponent-triggers/scripts/`:

- `cards.py`: loads Commander-legal cards and replaces each card's name with CARDNAME.
- `tag.py`: `counts` (the tables below); `payoffs ACTION [-v] [--nolimit] [--pays treasure,mana]`
  (triggers on an opponent's or any player's action, with what they give back, any turn limit and
  any punisher choice); `forcers ACTION [--rep] [-v]` (abilities that make a target player or
  opponent act, with their kind).
- `sb.py`: Spellbook client, 3 s between requests. Its cache was kept in the session scratchpad. No
  429s occurred.

The regexes tag generously, so the counts are approximate. Every candidate named below was read.

## The count

Payoffs: action, who acts, then all / with no turn limit / with no limit and giving mana, Treasure or
an untap.

| Action | Opponent | Any player |
| --- | --- | --- |
| casts a spell | 132 / 106 / 1 | 119 / 111 / 6 |
| creature dies | 52 / 50 / 3 | 70 / 65 / 5 |
| attacks | 38 / 37 / 2 | 28 / 28 / 3 |
| becomes a target | 35 / 35 / 0 | |
| discards | 28 / 28 / 1 | 4 |
| draws | 24 / 16 / 1 | 6 / 2 / 0 |
| creature or land enters under their control | 18 / 17 / 0 | |
| activates an ability | 10 | 3 |
| sacrifices | 6 / 6 / 1 | 27 / 25 / 0 |
| loses life | 11 with plural wordings (Exquisite Blood, Bloodthirsty Conqueror, Mindcrank, Master of Lake-town, Kefka, Valgavoth, Ob Nixilis Captive Kingpin, Emet-Selch) | |
| taps a land for mana | 4 | 12 (8 are Mana Flare lookalikes) |
| gains life | 3 (Kavu Predator, Punishing Fire, Wedding Ring) | |
| searches | 3 (Archivist of Oghma, Wan Shi Tong, Ob Nixilis Unshackled) | |
| creates tokens | 3 (Kambal, once each turn) | 4 |
| gains control from you | 1 (Zidane) | |
| creature becomes tapped | about 5 (Rhoda, Gideon's Avenger, Verity Circle, Palliation Accord) | |

The unlimited payoffs that return mana: Smothering Tithe (draws; the opponent may pay {2}); Waste Not
(a land discarded gives {B}{B}; the discarder chooses); Revel in Riches (an opponent's creature
dies); Malik, Grim Manipulator (an opponent sacrifices a creature); Zidane, Tantalus Thief (an
opponent gains control of a permanent from you); Vraska, the Silencer (pay {1}).

The second-card and once-each-turn ones are dead for loops: Gleaming Splendor, Tataru Taru,
Monologue Tax, Spiteful Banditry, Grand Nagus Zek. Village Pillagers makes a tapped Treasure.

Forcers, by kind:

| Action | Total | By kind |
| --- | --- | --- |
| loses life | 589 | ubiquitous; not joined |
| discards | 467 | spell 188, triggered 109, ETB 66 |
| sacrifices | 304 | spell 127, triggered 83 |
| draws | 292 | spell 106, triggered 89, activated with tap 27, activated 18, loyalty 8 |
| mills | 244 | |
| gets a token | 183 | spell 84, triggered 44; activated only Phelddagrif ×2 and Pharika; tap: Kibo, Vazi, Acorn Catapult, Cybernetica Datasmith; Forbidden Orchard on tapping for mana |
| casts a spell | 147 | every one says "may" or is a payoff; none forces a cast |
| gains life | 84 | spell 48; repeatable: Phelddagrif ×2 {W}, Kenrith, Orzhov Guildmage, Armistice, Grove of the Burnwillows |
| donate | 79 | repeatable: Zedruu, Bazaar Trader, Stiltzkin, Discerning Financier, Jinxed Idol and Ring, Avarice Totem, Djinn of Infinite Deceits, Phyrexian Infiltrator, Confusion in the Ranks |
| searches | 39 | nearly all one-shot or "may"; Fertilid is limited by its counters |

Repeatable draw forcers:

- No tap: Faerie Mastermind {3}{U}, Gleaming Splendor {2}{W}, Kenrith {3}{U}, Sky Crier {3}{W},
  Super-Skrull {5}{U}, Krav {B} plus sacrificing X creatures; and the "may" ones: Questing
  Phelddagrif {U}, Phelddagrif {U}, Soldevi Sentry {1}.
- Tap: Temple Bell, Loran of the Third Path, Commander William Riker, Red Death, Mikokoro, Lore
  Broker, Cephalid Looter and Cephalid Broker, Reckless Scholar, Lumengrid Augur, Folio of Fancies,
  Otherworld Atlas, and Kwain ("may").
- Triggered on something you get: Dire Undercurrents (a blue creature enters), Ms. Bumbleflower (you
  cast a spell), Alania (first instant or sorcery), Kavu Lair (a creature with power 4 or more
  enters).

## Join

- Payoff (opponent's action gives you R) against forcer (R makes the opponent act again).
- Two-card cycles: only one closes, Troi + Dire Undercurrents (finding 1). The same shape with you
  drawing is known: The Watcher in the Water, The Locust God.
- One-card links: Tithe's Treasures, Troi's Faeries and Revel's Treasures paying for a forcer gave
  finding 2 and the near misses.

## Opponent choices (punishers) and what the loop does when they choose against you

- **Smothering Tithe:** pay {2} a card. The loop keeps making them draw, but you get no Treasures.
  They run out of mana at 2 per card.
- **Kwain; Questing Phelddagrif {U}; Phelddagrif {U}; Soldevi Sentry; Kuroki:** "may draw". They
  decline, and the loop never starts.
- **Charismatic Conqueror:** they tap the new permanent for free, and you get nothing.
- **Zidane + Confusion:** they sacrifice the targeted Treasure for mana and end the loop for free.
- **Rhystic Study, Mystic Remora, Wandering Archaic, Kazuul:** casting and attacking are their
  choice, and nothing forces it.
- **Tempting Contract, Master of Ceremonies:** upkeep choices, once each turn.

## Dead ends

- **Opponent casts:** no card forces a cast. Cmdr. Troi, Outgoing Empath is "may" and a tap.
- **Gift:** the only gift payoff is Jolly Gerbils, and every gift is a one-shot.
- **Opponent gains life:** three payoffs, none returns a resource. Punishing Fire + Grove needs mana
  each pass.
- **Opponent searches:** Archivist of Oghma and Wan Shi Tong with Fertilid. Fertilid's counters run
  out, and other search effects let the opponent decline.
- **Opponent sacrifices:** Malik, Tergrid or It That Betrays with Ruthless Deathfang, Savra,
  Shattergang or Martyr's Bond. Each opponent chooses what to sacrifice, and the loop stops when they
  run out of creatures.
- **Opponent discards:** Waste Not with Dire's black half or with loot effects aimed at an opponent.
  The discarder chooses which card, and the hand runs out.
- **Opponent's tokens:** Kambal (once each turn).
- **Opponent's lands:** Sire of Stagnation, Polluted Bonds, Archaeomancer's Map. No repeatable way to
  give them lands.
- **Opponent's creatures becoming tapped:** nothing untaps them on demand.
- **Saltwater Stalwart:** its draw triggers only when the Stalwart itself deals damage.
- **Flumph + Orcish Bowmasters:** Flumph dies after four damage.
- **Mindcrank or Master of Lake-town + Syr Konrad:** only creature cards trigger, so it's
  probabilistic. The Bloodchief Ascension lines are known.
- **Kavu Lair:** the 4-power token givers tap or only work on entering.
- **Second-card-each-turn payoffs:** Black Widow, King T'Challa, Krang, Defacing Duskmage, Mangara,
  The Unagi of Kyoshi Island. Once each turn.
- **Riker, Loran, Red Death + Tithe:** these need a generic untapper (Freed 899, Pemmin's 860). Riker
  and Loran also draw you cards.

## Counts (Spellbook variantCount, 2026-12-06)

Troi, Winging It 0; Commander William Riker 0; Loran of the Third Path 3; Krav, the Unredeemed 4;
Questing Phelddagrif 5; Zidane, Tantalus Thief 7; Dire Undercurrents 8; Kefka, Court Mage 9;
Confusion in the Ranks 11; Revel in Riches 36; Red Death, Shipwrecker 67; Smothering Tithe 146;
Orcish Bowmasters 170; Pemmin's Aura 860; Freed from the Real 899; Pitiless Plunderer 3,282.

## Crossovers (not chased)

- Krav and Regna as a partner pair: the command-zone seed.
- Lwaxana Troi doubling Troi's trigger: the copied-abilities seed.
- Troi's Faeries as a token kind: the token-kinds seed.
