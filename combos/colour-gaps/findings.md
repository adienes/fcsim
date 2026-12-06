# Combo findings: gaps by colour identity (round 2)

The seed is the gaps in Commander Spellbook by colour identity. For each mono-colour and two-colour
identity, and for four results (unlimited coloured mana, unlimited damage or life loss to
opponents, unlimited creature tokens, unlimited card draw), I listed Spellbook's most popular
combos, then searched for loops inside the thin cells, with the colours as a hard limit (`id<=`).
The gap map, the verdict for each thin cell and the colour-pie counts are in `gap-map.md`. Scripts
are in `combos/colour-gaps/scripts/`.

Colourless combos (Sensei's Divining Top with Mystic Forge, Staff of Domination, Aetherflux
Reservoir) fit every identity, so no cell is empty. Of the eight thin cells, seven are closed by
the colour pie: the effect that would close the loop does not exist in those colours. That is a
finding in itself. The eighth, black card draw, gave the combo below.

**Bracket rules, as looked up in round 1.** Wizards' October 2025 update says Bracket 3 games
should last "at least six turns" and that lower brackets have "no game-ending combos". Secondary
sources say Brackets 1–2 allow no two-card infinite combos, and Bracket 3 allows none before
turn 6.

## 1. Starving Revenant + Lich's Mastery

- **Pieces:**
  - Starving Revenant {2}{B}{B}, Creature — Spirit Horror 4/4, $0.31
  - Lich's Mastery {3}{B}{B}{B}, Legendary Enchantment, $0.79
  - Colour identity B, total mana value 10, about $1.10. No Game Changers; both legal.
- **Text:**
  - Revenant: "When this creature enters, surveil 2. Then for each card you put on top of your
    library, you draw a card and you lose 3 life." "Descend 8 — Whenever you draw a card, if there
    are eight or more permanent cards in your graveyard, target opponent loses 1 life and you gain
    1 life." It is mandatory and not limited to once each turn.
  - Mastery: "Hexproof. You can't lose the game. Whenever you gain life, draw that many cards.
    Whenever you lose life, for each 1 life you lost, exile a permanent you control or a card from
    your hand or graveyard. When Lich's Mastery leaves the battlefield, you lose the game." The
    draw is mandatory.
- **Starting position:**
  - Both pieces on the battlefield.
  - Eight or more permanent cards in your graveyard.
  - An opponent you can target.
  - You are able to gain life.
  - Any one draw starts it: your draw step, any cantrip, or Revenant's own enter trigger if
    Mastery is already out. For that last route, surveil, keep one card on top, and draw it. You
    lose 3 life, so Mastery makes you exile 3 things. Exile cards from your hand, or graveyard
    cards that aren't permanents, so the descend count stays at 8 or more.
  - No mana, no tapping and no summoning-sickness issues once the pieces are out.
- **Loop:**
  1. You draw a card. The descend trigger goes on the stack, targeting an opponent.
  2. It resolves (the graveyard count is checked again): that opponent loses 1 life and you gain 1.
  3. Mastery triggers on the 1 life gained: you draw 1 card. Go back to step 1.
  - Net per loop: library −1, hand +1, your life +1, one opponent of your choice −1 life. Nothing
    runs out except the library.
  - It ends when your library is empty. A draw from an empty library draws no card, so nothing
    triggers, and Mastery stops you losing for having tried.
  - Mandatory: no step says "may". Once both pieces are out and descend 8 is met, your next draw
    fires the loop, so you can't hold it.
- **Output:** you draw your whole library (L cards), gain L life, and opponents lose L life in
  total, with each trigger's target chosen separately. Spellbook calls the same output from Horizon
  Chimera + Lich's Mastery "Infinite card draw". It does not kill a four-player table by itself
  unless L covers the opponents' life.
- **Outlets (all black or colourless):**
  - Marauding Blight-Priest {2}{B} ($0.33): "Whenever you gain life, each opponent loses 1 life."
    Starscape Cleric, Epicure of Blood and South Wind Avatar do the same. Each opponent loses L
    more.
  - Psychosis Crawler: "Whenever you draw a card, each opponent loses 1 life." Also L more for each
    opponent.
  - Vito, Thorn of the Dusk Rose, Sanguine Bond or Enduring Tenacity ("Whenever you gain life,
    target opponent loses that much life"): doubles the targeted drain.
  - Against three opponents at 40 life: with Blight-Priest each loses L + L/3, which kills when
    L ≥ 30. With Blight-Priest and Vito, each loses L + 2L/3, which kills when L ≥ 24.
- **Novelty: variant, not in Spellbook.**
  - `card:"Starving Revenant" card:"Lich's Mastery"` returned 0 results.
  - `card:"Lich's Mastery"` returned 43 combos. None uses Revenant. Its draw-to-lifegain partners
    are Sheoldred, the Apocalypse (679-2498), Queza, Augur of Agonies (679-1786, WUB), Shabraz, the
    Skyshark (679-2275, WU) and Horizon Chimera (679-2428, GU). The only template among them is
    "Hero Creature", so no template covers Revenant.
  - `card:"Starving Revenant"`: known with Drogskol Reaver (444-5796), Marina Vendrell's Grimoire
    (5796-6033), Niv-Mizzet, Ghost Counsel (WB, popularity 1164), Sensei's Divining Top lines and
    Ketramose + Necropotence. No Lich's Mastery.
  - `card:"Starving Revenant" card:"Nefarious Lich"` returned 0 results (see near misses).
  - Web search for `"Starving Revenant" "Lich's Mastery" combo`: nothing pairs the two. The hits
    were Spellbook pages for other Revenant and Mastery combos, and an MTGRocks article on Revenant
    + Grimoire (https://mtgrocks.com/grimoire-revenant-combo-mtg/).
  - It is the Horizon Chimera + Lich's Mastery loop with a mono-black draw-to-lifegain piece that
    also drains.
- **Known combos it competes with** (`ci:b result="Infinite card draw"` by popularity, plus the
  same query with `cards=2`):
  - Sensei's Divining Top + Foundry Inspector + Mystic Forge (3 pieces, colourless, $34,
    popularity 61,796): ours wins on pieces and needs no mana to run.
  - Peer into the Abyss + Alhammarret's Archive (2 pieces, $13, popularity 11,747): ours wins on
    price, total mana value (10 against 12) and drain. Peer wins on setup.
  - Sheoldred, the Apocalypse + Lich's Mastery (2 pieces, Spellbook price $83, Sheoldred alone
    $99.32, popularity 5,766): same colour and mana value. Ours wins on price and output, since
    Sheoldred drains nothing on your own draws. Ours loses on setup (descend 8) and on how good
    each piece is alone.
  - Magus of the Coffers + Staff of Domination (2 pieces, $13): ours needs no Swamps and no mana to
    run.
  - Not beaten outright. It is the cheapest two-card infinite draw in mono-black, and the only one
    that drains as it goes.
- **Limits and rulings:**
  - Descend is an intervening "if": it is checked when the trigger would trigger and again when it
    resolves (Scryfall ruling, 2023-11-10).
  - The enter trigger surveils before it draws, so cards surveilled into the graveyard count toward
    descend (ruling, 2023-11-10).
  - With Mastery out your life total still changes. "Can't lose" doesn't stop an opponent's "you
    win the game". If you must exile more than you have, you exile Mastery and lose (rulings,
    2018-04-27).
  - Empty library: Spellbook's Horizon Chimera + Lich's Mastery entry relies on the same stop ("You
    do not lose the game after drawing your last card because Lich's Mastery is on the
    battlefield"). I could not check the Comprehensive Rules locally.
  - What stops it:
    - Graveyard hate: Rest in Peace, or Bojuka Bog in response, drops the descend count.
    - Removing Revenant mid-loop stops it, and you keep what you drew.
    - "Can't gain life" effects, e.g. Sulfuric Vortex.
    - Every opponent having hexproof as a player: the trigger has no target.
    - Effects that counter triggered abilities.
  - After the loop your library is empty. If Mastery ever leaves the battlefield you lose. It has
    hexproof, but enchantment wipes and mass bounce still reach it.
- **Commander candidates:**
  - Vito, Thorn of the Dusk Rose ({2}{B}, $10.26): doubles the drain on every pass.
  - Syr Konrad, the Grim: its "{1}{B}: Each player mills a card" fills descend.
  - Liliana the Repentant: "Whenever another creature or planeswalker you control enters, mill two
    cards."
  - Deck: mono-black self-mill lifedrain, with Blight-Priest-type outlets. Sheoldred, the
    Apocalypse is a backup draw-to-lifegain piece if the budget allows.
- **Bracket:** two-card combo, so Bracket 3 late game, or Bracket 4. With 10 mana of pieces plus
  descend 8 it can hardly come together before turn 6.
- **Confidence:** high on the loop. Medium on how practical it is: it needs a self-mill shell, the
  loop is mandatory, and you are left with no library. Not playtested.

## Near misses

1. **Starving Revenant + Nefarious Lich** (or Lich), mono-black.
   - Nefarious Lich: "If you would gain life, draw that many cards instead." It has no can't-lose
     clause.
   - The same mandatory loop runs until the library is empty, then you lose for drawing from it,
     unless the drain (plus Psychosis Crawler, say) has already killed every opponent. Lifegain
     outlets don't trigger, because the gain is replaced.
   - Missing: a can't-lose piece, or a way to stop the loop at instant speed.
2. **Starving Revenant + Oloro, Ageless Ascetic / Well of Lost Dreams / Dawn of Hope.** Turning the
   gain into a draw costs {1}, {X} or {2} each time. That makes it a mana sink, not a loop.
   Missing: a free lifegain-to-draw piece. In black there is only Lich's Mastery.
3. **Lich's Mastery + Gixian Puppeteer, Raven Eagle, Kang, Temporal Tyrant, Zimone and Dina, or
   Dr. Pulaski.** Each gains life only on your second card each turn, so it fires once. Missing: an
   every-draw trigger.
4. **Vilis, Broker of Blood + Spiteful Visions** (BR).
   - Each draw deals 1 damage to you, and Vilis draws that many. It is mandatory and draws your
     library only if your life exceeds its size.
   - Visions only hurts opponents on their own draws.
   - Missing: a "lose life on draw" piece that isn't symmetric, or a drain rider. Not checked
     against Spellbook.
5. **Heroic Feast + Walking Ballista in mono-green.** It needs lifelink, and green's lifelink grants
   are colourless (Resurrection Orb, Witch's Clinic) or need a white permanent. Spellbook already
   lists it (3693-7743) with "a way to give Walking Ballista lifelink" as a prerequisite. Missing: a
   green lifelink source.
6. **Springheart Nantuko + Lotus Cobra + earthbend on Sunscorched Desert** (green). Four pieces,
   and a variant of the known Springheart Nantuko combo.
7. **Glaring Fleshraker + Hullbreaker Horror + a 0-cost colourless spell.** Only an idea, not
   checked. It would be a variant of the Hullbreaker combos.

## Not new, or beaten outright

- Pensive Professor + Wizard Class + Psychosis Crawler, for blue damage: the known draw combo
  (1017-7414) plus a generic outlet.
- Livio, Oathsworn Sentinel + Village Bell-Ringer, for white mana: known, and in the blink agent's
  area.
- The Pandorica as a white untapper: the target phases out, so it gives no mana.

## Five best

1. **Starving Revenant + Lich's Mastery** (mono-black, about $1.10): draw your library and drain
   that much. A variant of Horizon Chimera / Sheoldred + Lich's Mastery. Beats Sheoldred + Mastery
   on price and drain, but needs descend 8.
2–5. None. No other candidate in this seed passed. The near misses above are the next searches.
