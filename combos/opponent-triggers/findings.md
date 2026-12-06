# Opponent triggers, round 4: findings

Seed: loops where you force an opponent's action over and over and their action pays you back. The
model was round 2's Kitten + Emeritus of Ideation + Smothering Tithe, which rests on Displacer
Kitten. The card data is current to 2026-11-19, and Spellbook was queried on 2026-12-06. Spellbook
counts are `variantCount` from its cards endpoint. Prices are the card data's USD.

Brackets: under Wizards' October 21, 2025 update, the lower brackets allow no game-ending combos, and
bracket 3 expects "at least six turns before you win or lose". The February 9, 2026 update didn't
restate the combo rules. The Game Changer limit for bracket 3 isn't on either page; round 2 recorded
it as up to three.

## 1. Troi, Winging It + Dire Undercurrents (new)

- **Pieces:**
  - Troi, Winging It {3}{W}, legendary creature 3/2, $3.30. Spellbook: 0 combos.
  - Dire Undercurrents {3}{U/B}{U/B}, enchantment, $4.68. Spellbook: 8 combos.
  - Colour identity WUB (the hybrid counts both colours). Total mana value 9. Price $7.98. No Game
    Changers.
- **Text that matters:**
  - Troi: "Whenever an opponent draws a card during your turn, create a 1/1 blue Faerie creature
    token with flying."
  - Dire Undercurrents: "Whenever a blue creature you control enters, you may have target player
    draw a card. / Whenever a black creature you control enters, you may have target player discard
    a card."
- **Start:** both permanents on the battlefield, during your turn. No mana is needed. The loop needs
  one kick-start, either of:
  - a blue creature entering under your control (cast any blue creature);
  - an opponent drawing during your turn: Scrawling Crawler's upkeep "each player draws a card",
    Faerie Mastermind's {3}{U}, Temple Bell, Loran of the Third Path.
- **Loop, one pass:**
  1. A blue Faerie enters. Dire Undercurrents triggers, and you have opponent A draw a card. Mana: 0.
  2. A draws during your turn. Troi triggers and creates a 1/1 blue Faerie with flying. Mana: 0.
  3. The Faerie enters. Go to step 1.
  - Net per pass: +1 blue 1/1 flying Faerie, and A draws 1. No mana, no tapping, no sacrifice. Only
    A's library is used up.
- **Ending it:**
  - Target A until A's library is empty, then switch to B, then to C.
  - A draw from an empty library draws no card, so Troi doesn't trigger and that chain ends. Spend
    the last draw of a chain on an opponent with an empty library: they lose at the next
    state-based check (CR 704.5b).
  - One chain therefore kills one opponent at once. The others are left with empty libraries and
    lose at their next draw.
  - A symmetrical kick-start makes one chain per opponent: Scrawling Crawler, Temple Bell or Faerie
    Mastermind makes each opponent draw, which makes one Faerie each. End each chain on a different
    empty library, and every opponent loses inside the loop.
- **Output:**
  - Near-infinite blue 1/1 flyers: one for each card in the opponents' libraries.
  - Near-infinite draw triggers for each opponent, and near-infinite creature ETB triggers.
  - It wins by decking, with no outlet needed.
  - A draw punisher kills inside the loop and needs far fewer draws: Scrawling Crawler (1 life a
    card), Sheoldred, the Apocalypse (2), Underworld Dreams, Fate Unraveler, Orcish Bowmasters.
  - The loop is optional: Dire's draw is "you may". It runs only on your turn.
- **Novelty: new.** Queries run:
  - `card:"Troi, Winging It"`: 0 combos.
  - `card:"Dire Undercurrents"`: 8 combos. All of them draw your own deck: The Watcher in the Water
    + Dire (1679-2351, pop 81), where you draw during an opponent's turn and make a Tentacle; The
    Locust God + Dire; Nadir Kraken + Dire + Ashnod's Altar, Phyrexian Altar or Thermopod; Words of
    Wilding + Dire + Painter's Servant + an altar.
  - Troi is the mirror of The Watcher in the Water. It points the draws at opponents, so the loop
    wins instead of drawing your library. It is not a lookalike: the trigger condition is reversed.
  - Web searches for "Troi, Winging It" "Dire Undercurrents" and for Troi combos: no hits.
- **Competes with:**
  - Mind Over Matter + Temple Bell (U, pop 3112, 4067-4857). It runs at instant speed, but every
    player draws, so you deck at the same rate, and each pass costs a discard. $54.60.
  - Mind Over Matter + Kwain, Itinerant Meddler (WU, pop 2210). Opponents may decline Kwain's draw.
  - Thassa's Oracle + Demonic Consultation (UB, pop 153713). An instant win for 3 mana, but Thassa's
    Oracle is a Game Changer, and an early game-ending two-card win is bracket 4 territory.
  - Krav + Orcish Bowmasters + Pitiless Plunderer (B, pop 298). Three cards, and Bowmasters is a
    Game Changer.
- **Wins on:** only opponents draw, so it decks them by itself (Mind Over Matter + Bell decks you
  too); it is free to run, with no discards and no mana; it leaves a flying army; $7.98 and no Game
  Changer, so it is bracket 3.
- **Loses on:** three colours, against mono-U; it runs only on your turn; Troi is a 3/2 and Dire an
  enchantment, so each piece is easy to remove; both pieces are weak alone (Troi pays off symmetrical
  draw; Dire draws you a card per blue creature).
- **Not beaten outright.**
- **Limits checked and rulings:**
  - Troi: "during your turn" is a timing condition, not a once-per-turn limit. It triggers once per
    card. The local data has no rulings for Troi.
  - Dire: the Faeries are blue creatures you control. The ability targets, so a player with hexproof
    (Leyline of Sanctity) can't be chosen; target another opponent. Ruling: an object that's both
    blue and black triggers both abilities.
  - No opponent choice anywhere. The only "may" is yours.
- **What stops it:** instant-speed removal on Troi or Dire (opponents get priority between triggers
  with their whole library in hand, so begin with the opponent who has the least open mana); Torpor
  Orb and Hushbringer; Spirit of the Labyrinth; an opponent's Narset, Parter of Veils (aim at the
  Narset player); Laboratory Maniac or Jace, Wielder of Mysteries on an opponent's battlefield.
- **Commander candidates:** neither piece fits as commander of an Esper deck. Candidates: Y'shtola,
  Night's Blessed; Queza, Augur of Agonies; Oloro, Ageless Ascetic; Raffine.
- **Deck:** Esper "gift, then punish". Symmetrical draw that only pays you (Scrawling Crawler, Temple
  Bell, Faerie Mastermind, Kwain), with Troi as the payoff and Sheoldred or Underworld Dreams as
  finishers.
- **Confidence:** high on the loop. Medium on how often it ends a four-player game the turn it
  starts.

## 2. Troi, Winging It + Krav, the Unredeemed + Smothering Tithe (variant, weak sidegrade)

- **Pieces:** Troi ($3.30, Spellbook 0); Krav, the Unredeemed {4}{B} ($2.45, Spellbook 4; partners
  with Regna, the Redeemer); Smothering Tithe {3}{W} ($61.45, a Game Changer, Spellbook 146). Colour
  identity WB. Total mana value 13. Price $67.20.
- **Text that matters:**
  - Krav: "{B}, Sacrifice X creatures: Target player draws X cards and gains X life. Put X +1/+1
    counters on Krav."
  - Tithe: "Whenever an opponent draws a card, that player may pay {2}. If the player doesn't, you
    create a Treasure token."
- **Start:** Krav, Troi and Tithe on the battlefield; X ≥ 2 creatures besides Krav and Troi; {B};
  your turn.
- **Loop, one pass:**
  1. Pay {B} and sacrifice X creatures. Opponent A draws X and gains X life, and Krav gets X +1/+1
     counters. Mana: −1.
  2. A draws X cards during your turn. Troi triggers X times and makes X Faeries. Tithe triggers X
     times, and A draws all X before deciding which to pay for (Tithe ruling). Each trigger A doesn't
     pay {2} for makes a Treasure.
  - Net per pass: −1 mana, + (X − p) Treasures, where A paid for p of them at a cost of 2p. Creatures
    stay at X; Krav gets +X/+X; A loses X cards from the library. If A doesn't pay: +X−1 Treasures a
    pass.
- **When the opponent pays:** each Treasure costs them {2}. If they pay for all X, the pass costs you
  {B} and them 2X, and they still draw X. Their mana runs out first, so use X ≥ 2.
- **Output:** near-infinite Treasures, bounded by the opponents' libraries; an arbitrarily large Krav
  (lethal commander damage if Krav is your commander); X flying Faeries; the opponents are decked.
  Optional.
- **Novelty: variant** of Krav + Orcish Bowmasters + Pitiless Plunderer (2354-3862-4871). Troi takes
  Bowmasters' role and Tithe takes Plunderer's. `card:"Krav, the Unredeemed"`: 4 combos, none with
  Troi or Tithe. `card:"Smothering Tithe"`: 146 combos, none with Krav or Troi. Web search: no source.
- **Competes with:** Krav + Bowmasters + Plunderer (B, pop 298; nets no mana); Gleaming Splendor +
  Smothering Tithe + Anointed Procession (W, pop 8470; needs two opponents to net mana); Mikaeus, the
  Unhallowed + Phyrexian Altar + a persist creature (B, pop 43944).
- **Wins on:** +X−1 mana a pass, one-on-one; Krav from the command zone (Krav and Regna together have
  identity WB, which covers Troi and Tithe); it wins by itself.
- **Loses on:** colours against the mono-B and mono-W lines; Tithe is a punisher, a Game Changer and
  costs $61; mana value 13. Not beaten outright, but weak.
- **Limits checked:** Krav's cost is a sacrifice, not a tap, so summoning-sick Faeries work. Krav can
  sacrifice itself to its own ability (ruling); don't. Krav's ability works at instant speed, but
  Troi limits the loop to your turn.
- **Generic alternative:** Pitiless Plunderer in place of Tithe gives +X−1 a pass with no punisher,
  no Game Changer and $3.98, but Plunderer is in 3,282 combos.
- **Commander:** Krav and Regna, in an Orzhov sacrifice deck that punishes opponents' draws. Bracket 3
  (one Game Changer). **Confidence:** high on the loop; low on its value next to the mono-black
  lines.

## Near misses

- **Troi + Krav + Pitiless Plunderer** (WB). Works and beats the Tithe version, but its work is done
  by Plunderer (3,282 combos).
- **Questing Phelddagrif + Revel in Riches + Illness in the Ranks** (or Virulent Plague) (WUBG). {G}
  gives an opponent a 1/1 Hippo; Illness kills it; Revel makes a Treasure that pays the next {G}.
  Breaks even: unlimited +1/+1 and unlimited deaths of opponents' creatures but no mana. Missing: a
  second Treasure per death, or a free Hippo. Beaten by Questing Phelddagrif + Intruder Alarm (GWU,
  pop 1447).
- **Red Death, Shipwrecker + Smothering Tithe + Freed from the Real or Pemmin's Aura** (WUR). Net
  +{R} a pass, and the opponent is decked. Red Death + Tithe is not in Spellbook, but the untappers
  are in 899 and 860 combos, and the loop needs a creature an opponent controls to goad.
- **Troi + Earthcraft, Supportive Parents or Phyrexian Altar + Faerie Mastermind or Gleaming
  Splendor.** One mana short a pass. Missing: a no-tap forcer that costs at most {1} for each card an
  opponent draws.
- **Lwaxana Troi on Troi, Winging It.** Two Faeries per card drawn. With Gleaming Splendor and
  Phyrexian Altar it nets +1 a pass, but that's four pieces and needs red.
- **Commander William Riker + Smothering Tithe.** Riker has 0 combos. {1},{T} makes two Treasures,
  but the untap needs a generic untapper, and Riker draws you two each time.

## Beaten outright or known

- **Zidane, Tantalus Thief + Confusion in the Ranks** (RW): known (782-5540-7512 and six more).
- **Kefka, Court Mage + Psychosis Crawler** (UBR): known (2384-6574, pop 15772).
- **Temple Bell + Clock of Omens + Smothering Tithe**: known (pop 305).
- **Gideon the Oathless + Questing Phelddagrif + Intruder Alarm**: Gideon is a Suture Priest
  lookalike in the known 261-476-1636.

## Best combos

1. Troi, Winging It + Dire Undercurrents (WUB, new). Two cards, free, decks opponents and makes
   fliers; competes with Mind Over Matter + Temple Bell, and wins because only opponents draw.
2. Troi + Krav, the Unredeemed + Smothering Tithe (WB, variant). +X−1 Treasures a pass, one-on-one,
   with Krav as commander; weaker than the mono-black Krav line on colours and price.

No third combo passed. The bottleneck is forcing the opponent to act: nothing forces an opponent to
cast, gifts are one-shot, and most effects that hand opponents draws or searches say "may".

Sources: playgroup.gg Troi (https://playgroup.gg/cards/troi-winging-it); EDHREC Krav combos
(https://edhrec.com/combos/krav-the-unredeemed); Wizards bracket updates of October 2025 and February
2026.
