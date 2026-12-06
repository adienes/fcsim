# Combos from making break-even loops pay (round 3)

Seed: loops that run without gaining anything, or that lose one mana a pass, and the scaling piece
that makes them pay. Seed log and dead ends are in `seeds.md`. Scripts are in
`combos/break-even/scripts/`: `sb.py` (Spellbook variants, ordering and back-off), `counts.py`
(variantCount per card), `scalers.py` (tags trigger doublers, multipliers and reducers),
`trig_mana_creatures.py` (creatures whose own trigger makes mana or untaps), `grep_text.py` and
`cards.py` (oracle-text search).

Card text comes from `uv run fcsim cards show` (data 2026-11-19); rulings from
`data/scryfall/rulings.jsonl.gz`. Spellbook was queried on 2026-12-06.

**Read this first: Spellbook and break-even loops.** Every combo below is a known Spellbook pair plus
one card. Spellbook appears not to store such supersets when the extra card only pays off the pair's
output. Three cases point that way:

- It lists Gravecrawler + Phyrexian Altar (pop 83,079) but no triple with Pitiless Plunderer, though
  that triple is famous.
- EDHREC still links Birgi + Ignus triples (392-411-1594 with Helm of Awakening, 392-411-4833 with
  Ruby Medallion, 392-411-2076). The API now answers "No Variant matches" for all three.
- It does keep Goldspan + Crown + Korvold (1645-3284-3809), where the extra card changes the loop's
  output.

So "not in Spellbook" is weak evidence for this seed, and novelty below rests on web searches.

**Bracket rules (looked up 2026-12-06).** The official text (October 2025, unchanged in the February
9, 2026 update): Brackets 1–2 bar intentional two-card infinite combos; Bracket 3 bars cheap
two-card infinites in roughly the first six turns. All four combos are three cards, so they fit
Bracket 3, and arguably Bracket 2 if not tutored for. No piece is a Game Changer. All are legal in
Commander.

## 1. Runaway Steam-Kin + Grinning Ignus + Lwaxana Troi, Charming Guest (variant; new doubler)

| Piece | Cost | Price | variantCount |
| --- | --- | --- | --- |
| Runaway Steam-Kin | {1}{R} | $1.61 | 76 |
| Grinning Ignus | {2}{R} | $0.29 | 95 |
| Lwaxana Troi, Charming Guest | {1}{R} | $0.63 | 0 |

Colour identity R, total mana value 7, about $2.53. Highest count among the pieces: 95. The
commander search found the same combo independently; see `combos/commanders/findings.md`.

- **Text that matters.**
  - Steam-Kin: "Whenever you cast a red spell, if this creature has fewer than three +1/+1 counters
    on it, put a +1/+1 counter on this creature. Remove three +1/+1 counters from this creature: Add
    {R}{R}{R}."
  - Ignus: "{R}, Return this creature to its owner's hand: Add {C}{C}{R}. Activate only as a
    sorcery."
  - Lwaxana: "You may choose not to untap Lwaxana Troi during your untap step. {2}, {T}: Choose
    another target creature you control. For as long as Lwaxana Troi remains tapped, if a triggered
    ability of that creature triggers, that ability triggers an additional time."
- **Start:** Lwaxana has been under your control since the turn began. Pay {2} once to activate her,
  targeting Steam-Kin, and keep her tapped from then on. Ignus is on the battlefield (if it is in
  hand, casting it for {2}{R} is the first pass). Your main phase, empty stack, {R} available.
  Steam-Kin needs at least one counter; with none, start with {R}{R}.

| Step | Action | Mana |
| --- | --- | --- |
| 1 | Pay {R} and return Ignus to hand (mana ability). | −R, +CCR |
| 2 | Cast Ignus with {C}{C}{R}. Steam-Kin's trigger triggers twice. | −CCR |
| 3 | The first trigger resolves: +1 counter. If Steam-Kin now has 3, remove them for {R}{R}{R} before the second resolves. | (+R per counter, paid in threes) |
| 4 | The second trigger resolves: +1 counter. | |
| 5 | Ignus resolves; the stack is empty in your main phase. Go to 1. | |

Net per pass: −1 R and +2 counters, so +1 red mana a pass. Without Lwaxana the pair only breaks even
(Spellbook 411-3101).

- **Produces:** unlimited red mana, unlimited Ignus enters and leaves, unlimited creature-spell
  casts, and unlimited storm count. Optional.
- **Outlets:** any red X spell (Fireball, Crackle with Power); an enter payoff (Impact Tremors,
  Purphoros, Terror of the Peaks at 2 damage per Ignus); Aetherflux Reservoir.
- **Limits checked:**
  - Ignus's ability is a mana ability but sorcery-speed (rulings 2021-03-19 and 2021-04-16), so
    every pass starts in a main phase with an empty stack. That holds, because the triggers and
    Ignus resolve before the next activation.
  - Steam-Kin's "if" is checked both when it triggers and when it resolves (ruling 2018-10-05).
    Removing counters is a mana ability, so empty it at 3 between the two triggers.
  - Steam-Kin's trigger resolves even if Ignus is countered (ruling), but a countered Ignus ends the
    loop.
  - Lwaxana: if she becomes untapped, the doubling stops (ruling 2026-10-07). Each extra trigger is
    a separate instance, not a copy.
  - Nothing in the loop taps a creature, so summoning sickness matters only for Lwaxana's one
    activation.
- **Other doublers for Steam-Kin's trigger:**

  | Doubler | Colours | Price | variantCount | Trade-off |
  | --- | --- | --- | --- | --- |
  | Twinflame Travelers ({2}{U}{R}, "another Elemental") | UR | $0.30 | 1 | Static, so it works the turn it lands; a 3/3 flyer for Elemental decks |
  | Wizard's Staff (Equipment) | UR | $3.13 | 0 | Equip {3} at sorcery speed, as Steam-Kin isn't a Wizard; the better card alone in a spells deck |
  | Roaming Throne (naming Elemental) | colourless | $47.56 | 116 | Static, and fits any red deck |

  None of these beats another outright: Lwaxana wins on price and mana value, Travelers and Throne
  on setup.
- **Novelty: variant.**
  - Spellbook has only the pair: `card:"Grinning Ignus" card:"Runaway Steam-Kin"` gives 411-3101
    alone. `card:"Runaway Steam-Kin" card:"Roaming Throne"` gives 0. Lwaxana and Wizard's Staff
    have no variants, and Twinflame Travelers has one (Mass of Mysteries + Prismabasher).
  - On the web, an MTG Arena Zone Explorer guide for Temur Ignus Elementals says two of Birgi,
    Steam-Kin or Hazoret's Monument make Ignus infinite. In Commander, Lwaxana or Travelers plays
    the second Steam-Kin.
  - EDHREC's page for the Ignus + Steam-Kin pair lists Twinflame Travelers as a synergy card (17% of
    13 decks). Some players likely know the Travelers line.
  - Searches for Lwaxana combos found nothing.
- **Competes with:**
  - **Birgi + Steam-Kin + Ignus** (known on the web, not stored in Spellbook). Ours wins on price
    ($2.53 against $27.29), mana value (7 against 8), and specificity (Birgi is in 476 combos).
    Birgi's version needs no activation, and Birgi is the better card alone.
  - **Storm-Kiln Artist + Haze of Rage** (3940-5195, pop 28,144). It wins on pieces (2) and mana
    value (6). Ours wins on start-up: Haze with buyback costs 4 a cast and returns only as many
    Treasures as the storm count allows, so the first casts lose mana. Ours needs 2 + R and no
    instant or sorcery in hand.
  - **Treasonous Ogre + Aetherflux Reservoir + Grinning Ignus** (411-4740-5313, pop 881). Its win is
    built in. Ours wins on mana value (7 against 11) and price.
  - **Reiterate + Jeska's Will or Mana Geyser** (9–11 mana) and **Neheb / Reaver Cleaver +
    Aggravated Assault** (they need combat). Ours needs neither.
  - Verdict: a sidegrade on start-up cost, price and specificity.
- **Commanders:** Lwaxana herself; Ashling, Rekindled (UR Elemental) suits the Travelers line. Deck:
  mono-red or Izzet Elementals that cast and recast cheap red creatures.
- **Each piece alone:** Steam-Kin is an aggressive 2-drop and ritual. Ignus is weak alone. Lwaxana is
  weak alone but doubles any one creature's triggers.
- **Confidence:** high on the loop. Unsettled: how widely the Travelers line is already played.

## 2. The Vision and Scarlet Witch + Grinning Ignus + Lwaxana Troi (variant)

| Piece | Cost | Price | variantCount |
| --- | --- | --- | --- |
| The Vision and Scarlet Witch | {2}{R}{R} | $34.99 | 104 |
| Grinning Ignus | {2}{R} | $0.29 | 95 |
| Lwaxana Troi, Charming Guest | {1}{R} | $0.63 | 0 |

Colour identity R, total mana value 9, about $35.91. Highest count: 104.

- **Text that matters.** The Vision and Scarlet Witch, a legendary artifact creature: "Flying.
  Whenever you cast a spell, add {R} and put a +1/+1 counter on The Vision and Scarlet Witch."
- **Start:** Lwaxana is activated and tapped, targeting Vision. Ignus is on the battlefield. Your
  main phase, {R} available.
- **Loop:**
  1. Pay {R} and return Ignus for {C}{C}{R}.
  2. Cast Ignus with {C}{C}{R}; Vision's trigger triggers twice.
  3. Both resolve: +{R}{R} and two counters.
  4. Ignus resolves. Go to 1.
  - Net +R and +2 counters a pass. Without Lwaxana it breaks even (Spellbook 411-7729).
- **Produces:** unlimited red mana and an arbitrarily large flying Vision, which wins in combat after
  the loop runs in the first main phase, plus unlimited Ignus enters, leaves and storm count.
  Optional.
- **Limits:** as in combo 1. Lwaxana targets "another target creature you control", and Vision is a
  creature.
- **Novelty: variant.** Spellbook lists only 411-7729 for Vision + Ignus. No web result pairs
  Lwaxana with either card.
- **Competes with:** the same mono-R list as combo 1, and combo 1 itself, which is cheaper. Vision's
  line adds a built-in win, the giant flyer, and Vision can be the commander. Not beaten outright.
- **Confidence:** high.

## 3. Gemstone Array + Lt. Cmdr. Geordi La Forge + Optimization Annex (variant; new pieces)

| Piece | Cost | Price | variantCount |
| --- | --- | --- | --- |
| Gemstone Array | {4} | $2.02 | 142 |
| Lt. Cmdr. Geordi La Forge | {2}{U} | $1.20 | 0 |
| Optimization Annex | {1}{U} | $0.44 | 0 |

Colour identity U, total mana value 9, about $3.66. Highest count: 142.

- **Text that matters.**
  - Array: "{2}: Put a charge counter on this artifact. Remove a charge counter from this artifact: Add
    one mana of any color."
  - Geordi, a legendary creature: "If you would put one or more charge counters on an artifact you
    control, put twice that many charge counters on that artifact instead."
  - Annex: "If one or more charge counters would be put on an artifact you control, that many plus
    one charge counters are put on it instead."
- **Start:** all three on the battlefield and {2} available, at any time you have priority.
- **Loop:**
  1. Pay {2} to activate Array (−2).
  2. It resolves. You choose the order of the replacement effects: Annex makes 1 into 2, then Geordi
     makes 2 into 4.
  3. Remove four counters for four mana of any colours (+4).
  - Net +2 a pass, at instant speed. With either Geordi or Annex alone, Array only breaks even.
- **Produces:** unlimited mana of any colour, and unlimited "charge counters put" events. Optional.
- **Outlet:** a blue X spell (Blue Sun's Zenith, Stroke of Genius), then Thassa's Oracle.
- **Limits checked:**
  - Rulings for both Annex and Geordi (2026-10-07): "If two or more effects attempt to modify how
    many counters would be put onto a permanent you control, you choose the order."
  - No tap symbol anywhere, so summoning sickness doesn't matter.
  - Array's {2} ability uses the stack; removing a counter is a mana ability.
- **Alternatives:** Doubling Season in Geordi's place (G); Power Artifact on Array (its {2} becomes
  {1}) with Annex, at +1 a pass.
- **Novelty: variant** of Pir, Imaginative Rascal + Doubling Season + Gemstone Array
  (3062-4772-5115), with Geordi for Doubling Season and Annex for Pir. Spellbook lists Array with
  Doubling Season, Vorinclex or Power Artifact, but never with Geordi or Annex. A web search for
  Array with either card found nothing.
- **Competes with:**
  - **Hullbreaker Horror + Mox Amber** (513-3682, pop 69,676). It wins on pieces (2), mana value (7)
    and start-up cost (0). Ours wins on instant speed (casting Mox Amber is sorcery speed), on
    needing no legendary creature or planeswalker, and on any colour.
  - **Filigree Sages + Chromatic Orrery** (1283-2544). Ours wins on mana value (9 against 11) and
    start-up cost (2 against 3).
  - **Filigree Sages + Empowered Autogenerator** (198-2544). Ours needs no build-up of counters.
  - Verdict: a narrow sidegrade.
- **Commander:** Geordi is legendary. Deck: mono-blue artifacts and Spacecraft, where station already
  puts charge counters and Geordi and Annex both double them.
- **Each piece alone:** Array is slow ramp. Geordi and Annex are good only in a charge-counter deck.
- **Confidence:** high on the loop; modest value.

## 4. Goldspan Dragon + Crown of Flames + Lwaxana Troi, or Runaway Steam-Kin (generic payoff)

| Piece | Cost | Price | variantCount |
| --- | --- | --- | --- |
| Goldspan Dragon | {3}{R}{R} | $11.33 | 374 |
| Crown of Flames | {R} | $0.36 | 98 |
| Lwaxana Troi, Charming Guest | {1}{R} | $0.63 | 0 |
| (or) Runaway Steam-Kin | {1}{R} | $1.61 | 76 |

Colour identity R, total mana value 8, about $12.32 with Lwaxana. Highest count: 374, so this ranks
below the others.

- **Text that matters.**
  - Goldspan: "Whenever this creature attacks or becomes the target of a spell, create a Treasure
    token. Treasures you control have '{T}, Sacrifice this artifact: Add two mana of any one
    color.'"
  - Crown of Flames, an Aura: "{R}: Enchanted creature gets +1/+0 until end of turn. {R}: Return
    this Aura to its owner's hand."
- **Start:** Goldspan is on the battlefield, Lwaxana is activated and tapped targeting Goldspan,
  Crown is in hand, {R} is available, in your main phase.
- **Loop:**
  1. Cast Crown targeting Goldspan (−R). Goldspan triggers twice: two Treasures.
  2. Crown resolves and attaches.
  3. Pay {R} to return Crown to hand (−R).
  4. Sacrifice both Treasures (+4).
  - Net +2 a pass. With Steam-Kin instead of Lwaxana, Crown is a red spell, so +1 a pass. Spellbook
    lists the pair (1645-3809) as infinite storm count only, i.e. break-even.
- **Produces:** unlimited mana of any colour, unlimited Treasure enters, leaves and sacrifices,
  unlimited Aura casts and enchantment enters, and storm count. Optional.
- **Limits:** casting an Aura is sorcery speed. Goldspan's trigger resolves before the spell, even
  if the spell is countered (ruling 2021-02-05). A spell targeting Goldspan more than once still
  triggers it only once (ruling).
- **Novelty: not in Spellbook, and not found on the web.** `card:"Goldspan Dragon" card:"Crown of
  Flames"` gives only the pair and the Korvold triple. `card:"Crown of Flames"` (98 variants) has
  Howling Abomination + Steam-Kin + Crown + Birgi and Kykar + Crown + Birgi, but no mana-making
  Goldspan triple.
- **Competes with:** Storm-Kiln Artist + Haze of Rage, and Reaver Cleaver + Aggravated Assault. Ours
  wins on start-up cost and on needing no combat. Goldspan is strong alone. A sidegrade, but the
  loop's work is done by Goldspan, which is in 374 combos.
- **Confidence:** high.

## Near misses

- **Spiritcall Enthusiast + Storm-Kiln Artist with Wizard's Staff or Lwaxana on Storm-Kiln.** Two
  Treasures pay Scrollboost's {1}{W}, so it still only breaks even. Missing: a third mana each cast.
  Birgi as a fourth card gives it.
- **Berta, Wise Extrapolator + Wizard's Staff (2 mana per counter event).** Every untapped "+1/+1
  counter on target creature" ability costs 2 or more (Kenrith's {1}{G} is the cheapest), so it only
  breaks even. Missing: a 1-mana repeatable counter-putter. None exists in the data.
- **Dr. Beverly Crusher + Prize Pig.** Crusher doubles the Pig's untap trigger, giving two untaps for
  each gain of 3+ life. Missing: a repeatable, no-sacrifice ability that gains 3+ life for 1 mana.
  None was found.
- **Kykar + Crown of Flames with a doubler on Kykar.** Two Spirits pay Crown's {R}{R}, so it breaks
  even; it needs Birgi too (4 cards).
- **Pitiless Plunderer + Spawnsire of Ulamog + Wizard's Staff on Plunderer.** +2 a pass, but
  Spawnsire costs 12.
- **Free cast loops + Birgi** (Tidespout Tyrant + Mox Amber + Birgi; Aluren + Cloudstone Curio +
  Birgi). Infinite red mana, not stored in Spellbook, but the work is done by Birgi (476), Aluren
  (134) and Tyrant (51), and these are payoff-only supersets. Low priority under the specificity
  rule.
- **Birgi + Grinning Ignus + Lwaxana, Roaming Throne (God), Annie Joins Up or Wizard's Staff.**
  Works, but Birgi is in 476 combos; prefer combo 1.

## Beaten outright or low value

- **Birgi + Runaway Steam-Kin + Ignus.** Works, but already known on the web (MTG Arena Zone Temur
  Ignus guide).
- **Geordi + Annex with Jeweled Amulet or Empowered Autogenerator.** These need a tap per
  activation, so there is no loop without an untapper. Filigree Sages + Empowered Autogenerator
  already exists.

## Five best

1. **Runaway Steam-Kin + Grinning Ignus + Lwaxana Troi.** A variant (new-card doubler on a known
   break-even pair). Mono-R infinite red mana for $2.53; counts 76/95/0.
2. **Runaway Steam-Kin + Grinning Ignus + Twinflame Travelers.** A variant. Izzet, with no
   activation or setup turn; counts 76/95/1. Likely played by a few Elemental players already.
3. **The Vision and Scarlet Witch + Grinning Ignus + Lwaxana Troi.** A variant. Mono-R infinite red
   mana plus an arbitrarily large flyer; counts 104/95/0.
4. **Gemstone Array + Lt. Cmdr. Geordi La Forge + Optimization Annex.** A variant of Pir + Doubling
   Season + Array. Mono-U, instant speed, +2 any colour a pass; Geordi can be the commander; counts
   142/0/0.
5. **Goldspan Dragon + Crown of Flames + Lwaxana Troi (or Steam-Kin).** Not in Spellbook and not
   found on the web. Mono-R infinite any-colour mana; ranked last because Goldspan is in 374 combos.

Sources for the web checks:

- MTG Arena Zone, Temur Ignus Elementals:
  https://mtgazone.com/explorer-temur-ignus-elementals-combo-deck-guide/
- EDHREC, Ignus + Steam-Kin: https://edhrec.com/combos/mono-red/411-3101
- Card Kingdom, Birgi + Ignus: https://blog.cardkingdom.com/combo-crash-course-birgi-grinning-ignus/
- Wizards, Commander Brackets Beta Update, February 9, 2026:
  https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-february-9-2026
- Wizards, Commander Brackets Beta Update, October 21, 2025:
  https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-october-21-2025
