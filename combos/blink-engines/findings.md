# Blink engines, round 2: findings

Seed: engines that blink, untap or re-prepare a permanent on a repeatable action (mainly Displacer
Kitten), and permanents whose resource refreshes when they enter. Card data is current to
2026-11-19; Spellbook was queried on 2026-12-06. Prices are the card data's USD; "no price" means
the data has none.

Kitten's text: "Whenever you cast a noncreature spell, exile up to one target nonland permanent you
control, then return that card to the battlefield under its owner's control." It has no turn limit,
but it blinks only one permanent per cast. So in every loop below, the blink goes to the permanent
that makes the next spell or mana available again.

Brackets: under Wizards' Commander Brackets beta (introduced Feb 2025, last updated Feb 9, 2026),
bracket 3 allows up to three Game Changers and rules out intentional early two-card infinite combos.
Bracket 2's combo wording was not re-checked. All five combos below have three cards.

## 1. Displacer Kitten + Emeritus of Ideation + Smothering Tithe (new)

- **Pieces:**
  - Displacer Kitten {3}{U}, $35.02.
  - Emeritus of Ideation // Ancestral Recall {3}{U}{U} // {U}, $5.78.
  - Smothering Tithe {3}{W}, $61.45, a Game Changer.
  - Colour identity WU. Total mana value 13. Price $102.25.
- **Text that matters:**
  - Emeritus of Ideation: "This creature enters prepared."
  - Ancestral Recall (an instant): "Target player draws three cards."
  - Smothering Tithe: "Whenever an opponent draws a card, that player may pay {2}. If the player
    doesn't, you create a Treasure token."
- **Start:** Kitten, a prepared Ideation and Tithe on the battlefield; {U} from any source; an
  opponent with cards in their library.
- **Loop, one pass:**
  1. Cast the Ancestral Recall copy for {U}, targeting opponent X. Ideation becomes unprepared.
     Mana: −1.
  2. Kitten triggers. Exile Ideation and return it. The new Ideation enters prepared, with a fresh
     Ancestral Recall copy available.
  3. Ancestral resolves and X draws three. Tithe triggers three times, and you get a Treasure for
     each trigger X doesn't pay {2} for. Mana: +3.
  - Net per pass: +2 Treasures of any colour, +1 storm, one Ideation ETB and LTB, and three cards
    off X's library.
  - To deny a whole pass, X pays {6} against your {1}.
- **Output:**
  - Near-infinite Treasures, bounded only by the size of the opponents' libraries.
  - An outright win. Once X has fewer than three cards left, the next Ancestral makes X draw from
    an empty library, and X loses at the next state-based check (CR 704.5b). Then target the next
    opponent.
  - No outlet is needed.
  - The loop is optional, and it runs at instant speed: Ancestral is an instant, and Kitten
    triggers on any noncreature cast. So it can run at an opponent's end step.
- **Novelty: new.** Queries run:
  - `card:"Emeritus of Ideation"`: 5 variants. They are Kitten + Intruder Alarm (U, pop 164),
    Kitten + Mind Over Matter (U, pop 117) and Dovescape lines. All of them draw for you, and none
    uses Tithe.
  - `card:"Smothering Tithe" card:"Displacer Kitten"`: 0.
  - `card:"Ancestral Recall" card:"Smothering Tithe"`: 0.
  - `card:"Smothering Tithe"`, all 146 variants: the partners are Kenrith, Faerie Mastermind with a
    copy effect, Gleaming Splendor with token doublers, Super-Skrull, Xorn, Underworld Breach and
    others. None uses Ideation, Kitten or a blink.
  - Web search for "Emeritus of Ideation" "Smothering Tithe": no relevant hits.
- **Competes with:**
  - Faerie Mastermind + Smothering Tithe + Mirrormade (WU, pop 18689), and the same with Copy
    Enchantment (14304) or Clever Impersonator (11025).
  - Gleaming Splendor + Smothering Tithe + Anointed Procession (W, pop 8470).
- **Wins on:**
  - It works 1v1: +2 a pass against one opponent who can't pay.
    - Mastermind's "{3}{U}: Each player draws a card", with two Tithes, nets 2 per opponent minus
      4. It loses mana 1v1 and only breaks even against two opponents.
    - Splendor's "{2}{W}: Two target players each draw a card", with Procession, needs two
      opponents to net +1.
  - You never draw, while Mastermind's line draws you a card for each card each opponent draws.
  - It wins by itself, three cards from one library per pass.
- **Loses on:**
  - Mana value: 13, against 9 for Mastermind + Tithe + Mirrormade and 10 for Splendor + Tithe +
    Procession.
  - Colours, against Splendor's mono-W.
  - Two of its pieces are creatures.
- **Not beaten outright.**
- **Limits checked and rulings:**
  - Kitten's blink is spent on Ideation every pass. Nothing else needs it.
  - "Enters prepared" has no condition.
  - Prepare rulings: the copy is created as the creature becomes prepared, and casting it is a
    cast, so Kitten triggers. Spellbook's own Ideation + Kitten steps rely on the same thing.
  - Ward {2} only triggers on spells and abilities an opponent controls. Kitten's trigger is yours.
  - Tithe ruling: "If an opponent is instructed to draw multiple cards, that player draws all of
    them before deciding how many times to pay."
  - Treasures enter untapped, so they pay the {U} for the next pass.
- **Commander candidates:** a WU noncreature-spells commander, such as Lyse Hext (prowess;
  noncreature spells cost {1} less) or Kykar, Zephyr Awakener.
- **Deck:** a WU Kitten spellslinger deck where Tithe is ramp that also closes the combo.
- **Confidence:** high on the loop. How much mana it makes depends on what the opponents can pay;
  the decking win does not.
- **Game Changers:** Smothering Tithe. Bracket 3.

## 2. Displacer Kitten + Heroes for Hire + Crown of Flames (variant)

- **Pieces:**
  - Displacer Kitten, $35.02.
  - Heroes for Hire {3}{R}{R}, $0.35.
  - Crown of Flames {R}, $0.36.
  - Colour identity UR. Total mana value 10. Price $35.73. No Game Changers.
- **Text that matters:**
  - Heroes for Hire: "When this enchantment enters, create three Treasure tokens. / Sacrifice a
    Treasure: Exile the top card of your library. You may play it this turn."
  - Crown of Flames: "Enchant creature / ... / {R}: Return this Aura to its owner's hand."
- **Start:** Kitten and Heroes on the battlefield, Crown in hand, {R}{R} available, your main phase.
- **Loop, one pass:**
  1. Cast Crown targeting Kitten. Mana: −1.
  2. Kitten triggers and blinks Heroes, which creates three Treasures. Mana: +3.
  3. Crown resolves. Pay {R} to return it to your hand. Mana: −1.
  - Net per pass: +1 Treasure of any colour, +1 storm, one artifact ETB, one Heroes ETB.
- **Output:**
  - Infinite mana of any colour, and infinite Treasure ETB and sacrifice triggers.
  - Spare Treasures go to Heroes' second ability, which exiles your whole library so you can play
    it this turn.
  - Outlet: whatever the library holds, or an artifact-enters payoff.
  - Sorcery speed, because Crown is an Aura.
- **Swap:** Shimmering Wings ({U}; {U}: return to hand) works the same in these colours.
- **Novelty: variant** of Displacer Kitten + Priest of Urabrask + Crown of Flames (UR, pop 1), with
  Heroes in place of Priest's "add {R}{R}{R}". Queries run:
  - `card:"Heroes for Hire"`: 0 variants.
  - None of the 1909 Kitten variants contains Heroes.
  - Web search: nothing.
- **Competes with:**
  - Blazing Firesinger + Kitten (UR, 2 cards, red mana only).
  - Kitten + Priest + Crown (red mana only, mana value 8).
  - Reiterate + Jeska's Will (R, pop 39765). It needs an opponent with a big hand, and Jeska's Will
    is a Game Changer.
- **Wins on:** mana of any colour, access to the whole library, no Game Changer, and no condition
  on what opponents hold.
- **Loses on:** pieces against Firesinger, and mana value.
- **Not beaten outright.**
- **Limits checked:**
  - Crown needs a creature to target; Kitten will do.
  - Nothing in Heroes' text limits its enters trigger or its sacrifice ability.
- **Commander candidates:** Vivi Ornitier, or Galazeth Prismari, under which artifacts tap for mana
  for instants and sorceries.
- **Deck:** UR Kitten with artifacts and Treasures.
- **Confidence:** high. **Game Changers:** none.

## 3. Displacer Kitten + Arcade Gannon + Lotus Petal (variant)

- **Pieces:**
  - Displacer Kitten, $35.02.
  - Arcade Gannon {2}{W}{U}, $0.23.
  - Lotus Petal, no price in the data.
  - Colour identity WU. Total mana value 8. Price $35.25 plus the Petal. No Game Changers.
- **Text that matters:**
  - Arcade Gannon: "For Auld Lang Syne — Once during each of your turns, you may cast an artifact
    or Human spell from your graveyard with mana value less than or equal to the number of quest
    counters on Arcade Gannon."
  - Lotus Petal: "{T}, Sacrifice this artifact: Add one mana of any color."
- **Start:** Kitten and Arcade on the battlefield, Petal in your graveyard, your main phase.
- **Loop, one pass:**
  1. Use Arcade's permission to cast Petal from the graveyard. Petal has mana value 0, and the
     count of quest counters is at least 0.
  2. Kitten triggers and blinks Arcade. The new Arcade has no counters, which is still enough for a
     mana value 0 spell, and its permission is unused.
  3. Petal resolves. Tap and sacrifice it for 1 mana of any colour.
  - Net per pass: +1 mana of any colour, +1 storm, artifact ETB and LTB.
- **Output:** infinite mana of any colour and infinite storm count. It needs an outlet.
- **Novelty: variant** of Lurrus + Kitten + Lotus Petal (WUB, pop 1576). Queries run:
  - `card:"Arcade Gannon"`: 3 variants, none with Kitten.
  - `card:"Arcade Gannon" card:"Displacer Kitten"`: 0.
  - Web search: nothing.
- **Competes with:**
  - Teferi, Time Raveler + Kitten + Sol Ring (WU, pop 47118). Same mana value of 8, but colourless
    mana.
  - Teferi + Kitten + Mox Amber (coloured mana, but Amber costs $81.70).
- **Wins on:** coloured mana without Mox Amber or Mox Opal's metalcraft, price, and Arcade can be
  the commander. Against Lurrus, it uses two colours instead of three.
- **Loses on:** Teferi draws a card each pass, and his static ability keeps opponents to sorcery
  speed.
- **Not beaten outright.**
- **Limits checked and rulings:**
  - Arcade's rulings confirm that a new Arcade object can use the permission again.
  - The cast follows normal timing, so this runs at sorcery speed.
  - Lion's Eye Diamond also works in place of the Petal (+3 a pass, but you must start with an
    empty hand).
- **Commander candidates:** Arcade Gannon itself, which leaves only two cards in the 99. Otherwise
  Lyse Hext.
- **Deck:** WU artifact recursion with Kitten.
- **Confidence:** high. **Game Changers:** none.

## 4. Displacer Kitten + Emeritus of Abundance + Lion's Eye Diamond (variant)

- **Pieces:**
  - Displacer Kitten, $35.02.
  - Emeritus of Abundance // Regrowth {2}{G} // {1}{G}, $3.07.
  - Lion's Eye Diamond, a Game Changer, no price in the data.
  - Colour identity GU. Total mana value 7. Price $38.09 plus LED.
- **Text that matters:**
  - Emeritus of Abundance: "This creature enters prepared."
  - Regrowth: "Return target card from your graveyard to your hand."
  - Lion's Eye Diamond: "Discard your hand, Sacrifice this artifact: Add three mana of any one
    color. Activate only as an instant."
- **Start:** Kitten and a prepared Abundance on the battlefield, LED in your graveyard, an empty
  hand (or a hand you are willing to discard), {1}{G} available, your main phase.
- **Loop, one pass:**
  1. Cast the Regrowth copy for {1}{G}, targeting LED. Mana: −2.
  2. Kitten triggers and blinks Abundance, which enters prepared again.
  3. Regrowth resolves, and LED goes to your hand.
  4. Cast LED for {0}. Kitten triggers a second time. This blink is spare: it can target any other
     nonland permanent you control.
  5. LED resolves. Activate it with an empty hand. Mana: +3.
  - Net per pass: +1 mana, +2 storm, and one free blink of any permanent.
- **Output:**
  - Infinite mana: take green until you have a bank, then any colour.
  - Infinite storm.
  - Infinite ETB and LTB of one permanent you choose, such as a creature that drains or makes tokens
    when it enters. A creature that draws on entering won't do: LED discards your hand.
  - Sorcery speed, because Regrowth is a sorcery.
- **Novelty: variant** of Tamiyo, Collector of Tales + Kitten + LED (GU, pop 105) and of Tamiyo +
  Kitten + Lotus Petal (GU, pop 664). Queries run:
  - `card:"Emeritus of Abundance"`: 74 variants, none with LED. The only Kitten lines are with
    Intruder Alarm + Party Thrasher or Invasion of Segovia, and with Dovescape + Phyrexian Altar.
  - Web search: nothing.
- **Wins on:** the spare blink each pass. Tamiyo's loop spends its only blink on Tamiyo, so it gives
  mana and storm but no other ETB.
- **Loses on:** needs LED (a Game Changer) and an empty hand; nets +1 a pass where Tamiyo + LED nets
  +3; price.
- **Not beaten outright.**
- **Limits checked:** a Regrowth copy needs a target in the graveyard when cast, and LED is there.
- **Deck:** GU Kitten with ETB creatures. **Confidence:** high. **Game Changers:** Lion's Eye
  Diamond. Bracket 3.

## 5. Displacer Kitten + The Holodeck + Lotus Petal (variant)

- **Pieces:**
  - Displacer Kitten, $35.02.
  - The Holodeck {7}, a legendary artifact, $0.45.
  - Lotus Petal, no price in the data.
  - Colour identity U. Total mana value 11. Price $35.47 plus the Petal. No Game Changers.
- **Text that matters:** The Holodeck: "Once during each of your turns, you may play a permanent
  card you own from outside the game or from your graveyard."
- **Start:** Kitten and The Holodeck on the battlefield, Petal in your graveyard, your main phase.
- **Loop, one pass:**
  1. Play (cast) Petal from your graveyard.
  2. Kitten triggers and blinks The Holodeck. The new object's once-per-turn use is fresh.
  3. Sacrifice Petal for 1 mana of any colour.
  - Net per pass: +1 mana of any colour, +1 storm.
- **Output:** infinite mana of any colour and infinite storm. It needs an outlet. Sorcery speed.
- **Novelty: variant** of Lurrus + Kitten + Lotus Petal. Queries run: `card:"The Holodeck"`: 0;
  `card:"The Holodeck" card:"Lotus Petal"`: 0; web search: nothing.
- **Competes with** these mono-U infinite coloured mana combos:
  - Hullbreaker Horror + Mox Amber (pop 69676). It costs $89 and needs a cheap legendary.
  - Emry, Lurker of the Loch + Mirran Spy + Petal (pop 5416). Emry has a {T} ability, so it can't
    combo the turn it lands.
  - Kitten + Great Whale + Shimmering Wings (mana value 12; makes land mana).
- **Wins on:**
  - Price and needing no legendary, against Hullbreaker + Amber.
  - No tap ability, so it works the turn it is assembled, against Emry.
  - Any-colour mana with no lands needed, at lower mana value, against Great Whale.
- **Loses on:** mana value and pieces, against Hullbreaker and Emry.
- **Not beaten outright.**
- **Limits checked and rulings:**
  - Holodeck ruling: "You pay all costs and follow all timing rules for cards played this way."
  - No Holodeck ruling covers a blink. The reset relies on rule 400.7 and the matching Lurrus and
    Arcade Gannon rulings.
  - Holodeck ruling, 2026-10-07: "In a casual game, a card you play from outside the game comes from
    your personal collection." If that holds in Commander, the Petal never has to be in the deck,
    which makes this Kitten + Holodeck, a two-card combo. Commander's long-standing default made
    cards from outside the game not work without the playgroup's agreement; the current wording was
    not checked. Unsettled.
- **Commander candidates:** Sai, Master Thopterist (each Petal cast makes a 1/1 flying Thopter, so
  the loop wins by itself), or Urza, Lord High Artificer.
- **Deck:** mono-U artifacts with Kitten.
- **Confidence:** high on the loop as written with the Petal in the graveyard; the two-card reading
  is unsettled. **Game Changers:** none.

## Near misses

- **Gandalf the Grey + Displacer Kitten + Skycoach Conductor (UR, 3 cards): breaks even.**
  - Per pass: cast the All Aboard copy for {U}. Kitten re-prepares Conductor. All Aboard ("Exile
    target non-Pilot creature you control...") blinks Gandalf, which resets its chosen modes.
    Gandalf's trigger untaps the land.
  - That gives infinite magecraft, storm and ETB of Gandalf and Conductor at 0 net mana.
  - With Storm-Kiln Artist as a fourth card, each pass nets +1 mana or deals 3 damage to each
    opponent. That four-card version is beaten on pieces by Niv-Mizzet, Parun + Curiosity (UR, pop
    70253).
  - Missing: a payoff that turns cast triggers into mana, so that three cards are enough.
  - Relevant to decks/gandalf, which cut Gandalf the Grey in v12.
- **Displacer Kitten + Emeritus of Abundance + Lotus Petal: loses 1 mana a pass.** Regrowth costs 2
  and the Petal makes 1. Missing: a free artifact that makes 2 or more. LED fixes it; see combo 4.
- **Displacer Kitten + Treachery + Shimmering Wings (U): +3 a pass, but beaten.** Kitten + Peregrine
  Drake + an Aura that returns itself does the same with the same untap-five text, the same mana
  value, and a $0.23 piece in place of a $45.48 one.
- **Kitten + Rain of Riches or Stimulus Package + Crown of Flames: breaks even.** They make two
  Treasures, and the Aura costs two per pass. Heroes for Hire (three Treasures) is the fix; see
  combo 2.
- **Victor Timely, Wily Tycoon with Kitten:** its return can't target the spell still on the stack,
  so the loop needs two artifacts, four cards in all.
- **The Mirari Conjecture with Kitten:** same problem. The spell that triggered the blink is on the
  stack, so the chapter can't return it.
- **Flickering Hound + Workhorse, and Flickering Hound + Ancestral Statue:** both break even.
- **Ideation + Gleaming Splendor or Tataru Taru in place of Tithe:** "second card each turn" and
  "only once each turn" make them one-shots.
- **Spare Kitten blink on Arcade Gannon + Flickering Hound + Walking Ballista (WU):** a lookalike of
  Lurrus + Hound + Ballista (WB, pop 12) and wins on no count except colours.

## Unsettled

- The Holodeck's casual-game ruling (see combo 5).
- Spellbook's Edgar, Master Machinist + Kitten + Lotus Petal looks wrong: Edgar makes the artifact
  enter tapped, so the Petal can't tap for mana.

## Five best

1. Displacer Kitten + Emeritus of Ideation + Smothering Tithe (WU, new). Opponent-targeted
   Ancestral copies re-prepared by Kitten turn Tithe into +2 a pass and deck each opponent, so it
   works 1v1 and wins with no outlet.
2. Displacer Kitten + Heroes for Hire + Crown of Flames (UR, variant of Kitten + Priest of Urabrask
   + Crown). +1 Treasure of any colour a pass, the Treasures dig the whole library, no Game Changer,
   $36.
3. Displacer Kitten + Arcade Gannon + Lotus Petal (WU, variant of the Lurrus line). Any-colour mana
   in two colours with no Mox Amber, and Arcade can be the commander.
4. Displacer Kitten + Emeritus of Abundance + Lion's Eye Diamond (GU, variant of Tamiyo + Kitten +
   LED). Infinite mana plus one spare blink each pass, for infinite ETBs of a permanent you choose.
5. Displacer Kitten + The Holodeck + Lotus Petal (U, variant of the Lurrus line). Mono-U any-colour
   mana with no tap and no legendary; possibly two cards if the outside-the-game ruling holds in
   Commander.
