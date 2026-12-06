# Command-zone combos: findings (round 4)

**Seed:** combos whose pieces all start in the command zone (Partner, Partner with, Friends forever
and the other Partner variants, Choose a Background + Background, Doctor's companion + Doctor), or
that need the two commanders plus one deck card.

**Bracket rules used:** the copied-abilities round's lookup (WotC updates of 21 October 2025 and 9
February 2026): brackets 1–2 have no two-card infinite combos and no Game Changers; bracket 3 has no
two-card combos before turn 6; brackets 4–5 are unrestricted.

## 1. Adric, Mathematical Genius + The Thirteenth Doctor (both commanders) + mana creatures with counters (variant)

**Pieces:** Adric, Mathematical Genius ({1}{U}, $0.38) and The Thirteenth Doctor ({1}{G}{U}, no USD
price in the local data). Adric's Doctor's companion and the Thirteenth's "Time Lord Doctor" type make
them a legal pair. Colour identity UG. Total mana value 5. No Game Changers. The rest of the setup is
creatures with counters that together tap for at least {2}{U} plus one more mana, for example
Incubation Druid ($2.82) with a +1/+1 counter (three mana of one type a land you control could
produce) plus any other mana creature with a counter.

**Card text**

- Adric: "{2}{U}, {T}: Copy target activated or triggered ability you control. You may choose new
  targets for the copy."
- The Thirteenth Doctor: "Paradox — Whenever you cast a spell from anywhere other than your hand, put
  a +1/+1 counter on target creature. / Team TARDIS — At the beginning of your end step, untap each
  creature you control with a counter on it."

**Spellbook counts:** Adric 59, The Thirteenth Doctor 57 (Incubation Druid 80, if it is the mana
creature).

**Starting conditions:** the beginning of your end step. The Thirteenth Doctor is on the battlefield.
Adric has been under your control since your turn began, is untapped, and has a counter on him.
Creatures you control with counters tap for M mana including {U}.

Ways to put counters on Adric and the mana creatures: Paradox (any spell cast from somewhere other
than your hand: flashback, foretell, adventure, cascade, a commander recast); Forge of Heroes ("{T}:
Choose target commander that entered this turn. Put a +1/+1 counter on it…"); Incubation Druid's
adapt. The two commanders can't give each other a counter: a commander's cast is a Paradox trigger
only if the Thirteenth is already on the battlefield, and the trigger resolves before the spell does,
so it can't target the commander being cast.

**Loop**

1. Team TARDIS triggers. Pool 0.
2. Holding priority, tap the mana creatures with counters. Pool M.
3. Pay {2}{U} and tap Adric: copy the Team TARDIS trigger. Pool M−3.
4. The copy resolves first: Adric and every mana creature with a counter untap.
5. Repeat from 2. Each pass nets M−3 mana. The original trigger resolves when you stop.

With M = 3 (Incubation Druid alone) it breaks even: unlimited untaps, no mana. With M ≥ 4 it gives
unlimited mana. The loop is optional and runs only in your end step; the mana empties when the step
ends.

**Produces:** infinite untaps of creatures you control with counters, and infinite mana from them.
**Outlet:** an instant-speed mana sink, such as Walking Ballista ("{4}: Put a +1/+1 counter on this
creature"; "Remove a +1/+1 counter from this creature: It deals 1 damage to any target").

**Novelty: variant** of The Thirteenth Doctor + Gogo, Master of Mimicry (296-6657, popularity 360),
with Adric in Gogo's role.

- `card:"Adric, Mathematical Genius" card:"The Thirteenth Doctor"`: 0 results. Neither card's full
  list of combos (59 and 57) pairs them.
- The same copier with another Doctor is known: The Fifth Doctor + Adric (5904-6078, popularity
  3402, WU).
- Spellbook tags Adric "Card that Copies Abilities", like Gogo, but 296-6657 names Gogo, so Adric
  isn't generated from it.
- Two web searches found only deck lists holding both cards, and no page describing the loop.

**Competes with**

- **The Thirteenth Doctor + Gogo** (UG, Gogo 80 combos, $3.24). Gogo wins on cost per pass: {2}
  against {2}{U}, so it breaks even at M = 2. Adric wins on availability: both pieces start in the
  command zone, so nothing has to be drawn or tutored; he costs less to cast ({1}{U} against {2}{U});
  and if he is killed he returns to the command zone.
- **The Fifth Doctor + Adric** is WU, so it isn't a same-colours competitor.
- **Simic's top infinite-mana combos.** `ci:ug result:"Infinite untap of creatures you control with
  counters on them"` returns only 296-6657. `ci:ug result:"Infinite mana creatures you control can
  produce"` is led by Staff of Domination + Priest of Titania (1376-2645, popularity 38606, G) and
  Staff of Domination + Selvala (527-2645). These run at instant speed and in one colour, but at least
  one piece is a deck card. The pair scan found no other UG combo where two commanders make infinite
  mana without a named deck card.

**Verdict:** a sidegrade on availability. It still needs counters on Adric and on mana creatures
worth 4 or more, so in practice it is the two commanders plus two deck cards and some setup.

**Limits and rulings:** Adric's copy resolves before the original, and he can copy any triggered
ability. Team TARDIS untaps creatures with any kind of counter. Adric taps as a cost, so he needs a
counter himself and can't have entered this turn. Each pass needs {U}; Incubation Druid gives three
mana of a type your lands could produce, checking only the lands' effects (ruling). Paradox doesn't
trigger for the Thirteenth's own cast, but does for casts from the command zone (rulings).

**Deck:** the pair as commanders, with Simic +1/+1-counter mana creatures and spells cast from outside
the hand to feed Paradox, Gogo and Forge of Heroes as backups, and Walking Ballista as the finisher.

**Bracket:** bracket 4, or bracket 3 if held back until turn 6.

**Confidence:** high on the rules (the same template as two Spellbook combos); fairly high on
novelty. The Thirteenth's price is unsettled.

## Known, and missing from or only partly in Spellbook

### Dargo, the Shipwrecker + Jeska, Thrice Reborn (both commanders) + Phyrexian Altar or Thermopod

**Pieces:** mono-R, a plain Partner pair. Dargo $0.25 ({6}{R}), Jeska $3.90 ({2}{R}), Phyrexian Altar
$57.08 or Thermopod $0.49. Spellbook counts: Dargo 225, Jeska 0, Phyrexian Altar 5,781, Thermopod
3,117.

**Starting conditions** (Spellbook 3327-4050): you have sacrificed at least three artifacts or
creatures this turn, plus one more for each time you've cast Dargo from the command zone this game.

**Loop**

1. Sacrifice Dargo to the Altar for {R}. Put him in the command zone.
2. Cast Dargo for {R}: the tax rose {2}, and his "{2} less for each other artifact or creature you've
   sacrificed this turn" rose {2}. His cost can't go below {R} (ruling).
3. Repeat: break-even on mana, +1 commander cast each pass.
4. Cast Jeska from the command zone for {2}{R} from lands. She enters with a loyalty counter for each
   commander cast this game, her own included (ruling).
5. Use −X with X ≥ 40: X damage to each of up to three targets.

**Novelty: known.** Spellbook has Dargo + Phyrexian Altar (3327-4050) and Dargo + Thermopod
(3327-5231) as "Infinite commander casts", but nothing with Jeska (0 combos). The web search index
lists edh-combos.com/combo/7363 as Dargo + Thermopod + Jeska (the page now returns a 404), and
Dargo/Jeska deck lists on tappedout and deckcheck describe Jeska as the payoff. EDHREC's Dargo/Jeska
combo page lists about 97 combos, none containing Jeska. Worth submitting to Spellbook.

### Abdel Adrian, Gorion's Ward + Agent of the Iron Throne (both commanders) + Animate Dead

WB. Spellbook counts: Abdel 904, Animate Dead 119, Agent of the Iron Throne 0. Abdel + Animate Dead
(372-4812, popularity 17323) sacrifices and returns Abdel forever; Agent gives commander creatures
"Whenever an artifact or creature you control is put into a graveyard from the battlefield, each
opponent loses 1 life", so each of Abdel's deaths drains everyone. **Known:** EDHREC has Combo,
Sacrifice and cEDH average decks for the pair, with Animate Dead in most of them. Abdel's 904 combos
make the loop generic.

## Beaten outright or known

- **Romana II + The Sixth Doctor + Kiora, Master of the Depths, or + Estrid.** Beaten by Romana II +
  The Sixth Doctor + Teferi, Who Slows the Sunset (2157-2598-2696, popularity 284) or + Nissa,
  Genesis Mage (2157-2598-3013), in the same colours or fewer. Kiora breaks even with basic lands and
  gains only with a karoo.
- **Malcolm + Glint-Horn Buccaneer.** Known (Spellbook 4508-4869).

## Near misses

1. **Adric + The Thirteenth Doctor + Incubation Druid only.** The Druid with a counter makes exactly
   Adric's {2}{U}, so it breaks even: unlimited untaps, no mana. Missing: one more mana from a
   creature with a counter, or a UG creature that taps for 4+ including {U} on its own.
2. **Ellie, Vengeful Hunter (Survivors).** Her sacrifice outlet costs 2 life, so a loop must gain at
   least 2 life per pass. Missing: a persist or undying lifegain creature in the Survivors' colours
   (Kitchen Finks is outside them).
3. **Brallin, Skyshark Rider + Shabraz, the Skyshark.** Missing: a free looter.
4. **Pir, Imaginative Rascal + Toothy, Imaginary Friend.** Limited by library size.
5. **Halsin, Emerald Archdruid + Agent of the Iron Throne + Pitiless Plunderer + Lightning Greaves.**
   Agent would be the payoff for the known 876-3808-4871 loop, but it needs two deck cards, outside
   this seed.

## Best combos

1. **Adric + The Thirteenth Doctor + mana creatures with counters** (UG, variant of 296-6657). Both
   dedicated pieces start in the command zone; the end-step loop gives infinite mana.
2. **Dargo + Jeska + Phyrexian Altar or Thermopod** (R, known, Jeska missing from Spellbook).
3. **Abdel + Agent of the Iron Throne + Animate Dead** (WB, known; Abdel is generic at 904).
4. **Romana II + The Sixth Doctor + Teferi, Who Slows the Sunset** (known, 2157-2598-2696).

No fifth combo passed. The seed's other two-commander combos are all in Spellbook: Krark + Sakashima,
Kodama + Sakashima + a karoo, Kodama + Toggo + a karoo, and Dargo + Silas Renn.

Sources: https://commanderspellbook.com/combo/5904-6078 ;
https://edhrec.com/combos/dargo-the-shipwrecker-jeska-thrice-reborn ; https://edh-combos.com/combo/7363/
(now 404) ; https://tappedout.net/mtg-decks/dargo-silas-cedh-v40/ ; https://edhrec.com/combos/r/3327-4050 ;
https://edhrec.com/average-decks/abdel-adrian-gorions-ward-agent-of-the-iron-throne/combo ;
https://edhrec.com/combos/orzhov/372-4812
