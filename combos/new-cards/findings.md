# Combo findings: cards first printed in the last year

The seed is every Commander-legal card with `reprint` false and `released_at` on or after
2025-12-01: 2,540 cards in the 2026-11-19 data. I kept the ones whose text works in the usual
combo resources. Keyword mechanics new this year belong to another agent's seed and are left out.
Scripts are in `combos/new-cards/scripts/`.

**Bracket rules, as looked up.** Wizards' October 2025 update says Bracket 3 games should last "at
least six turns" and that lower brackets have "no game-ending combos". It does not define two-card
combos. Secondary sources (Draftsim; the EDHREC combo vote) say Brackets 1–2 allow no two-card
infinite combos and Bracket 3 allows none before turn 6.

## 1. Flickering Hound + Shrieking Drake + Peregrine Drake

- **Pieces:**
  - Flickering Hound {3}{W} (new), $4.72
  - Shrieking Drake {U}, $0.28
  - Peregrine Drake {4}{U}, $0.23
  - Colour identity WU, total mana value 10, about $5.23. No Game Changers; all legal.
- **Text:**
  - Hound: "Whenever you cast a creature spell, exile up to one other target creature you control,
    then return that card to the battlefield". It returns at once, and there is no once-each-turn
    limit.
  - Shrieking Drake: "When this creature enters, return a creature you control to its owner's
    hand." Ruling: it may return itself, and it doesn't target.
  - Peregrine Drake: untaps up to five lands. Ruling: the lands aren't targeted.
- **Starting position:** Hound and Peregrine Drake on the battlefield, Shrieking Drake in hand, and
  five or more lands, one of which makes {U}. No piece taps, so summoning sickness doesn't matter.
- **Loop:**
  1. Pay {U} to cast Shrieking Drake (−1 mana).
  2. The Hound's trigger goes on the stack above the spell. It targets Peregrine Drake, which
     blinks and untaps five lands (+5).
  3. Shrieking Drake resolves and its enter trigger returns it to your hand.
  - Net per loop: +4 mana, +1 creature cast, +2 enter triggers. Every step is optional, so the
    loop can't force a draw.
- **Why the order matters:** the bouncer has to be the spell you cast. If you cast the untapper
  instead, it is still on the stack when the blinked bouncer's trigger resolves, so the bouncer
  can't return it.
- **Other versions:**
  - Cloud of Faeries as the blinked creature: +1 per loop.
  - Great Whale or Palinchron as the blinked creature: +6 per loop.
  - Whitemane Lion (flash) or Kor Skyfisher as the bouncer: costs {2}, so +3 per loop with
    Peregrine Drake; works at instant speed with the Lion.
- **Outlet:** a mana sink such as Walking Ballista, or Aetherflux Reservoir for the casts.
- **Novelty: not in Spellbook, but already described on the web.**
  - These three pair queries all came back empty: Hound with Peregrine Drake, with Shrieking
    Drake, with Cloud of Faeries.
  - All of Spellbook's Hound combos were read. One family uses the same engine: Hound + Kwia
    Vigorbloom + Whitemane Lion + a lifegain-on-enter card, where blinking Kwia resets its
    once-each-turn limit.
  - The MTGRocks article (September 2026, https://mtgrocks.com/mtg-flickering-hound/) describes
    this exact line.
- **Limits:** a shroud or hexproof creature can't be blinked; Torpor Orb or Hushbringer stop it.
- **Commander candidates:** Brago, King Eternal, or Thassa, Deep-Dwelling, for an Azorius blink
  deck.
- **Bracket:** 3, as a three-card combo.
- **Confidence:** high.

## 2. Rok-Tahk, Budding Scientist + Pili-Pala

- **Pieces:** Rok-Tahk {4}{G}{G} (new, $1.54) and Pili-Pala {2} ($2.87). Mono-G, total mana value
  8.
- **Text:**
  - Rok-Tahk: creatures you control have "{T}: Add {G}{G}."
  - Pili-Pala: "{2}, {Q}: Add one mana of any color."
- **Loop:** tap Pili-Pala for {G}{G}. Pay that {G}{G} plus {Q} to untap it and add one mana of any
  colour. Net +1 any colour per loop: unlimited mana.
- **Limit:** Pili-Pala must have been under your control since your turn began (ruling on {Q}
  abilities).
- **Novelty: variant.** Spellbook lists Pili-Pala + Careful Cultivation (1247-4315), and that Aura
  grants the identical "{T}: Add {G}{G}". Spellbook has no entries for Rok-Tahk at all. All 15
  Careful Cultivation combos work with Rok-Tahk in its place, for example Farmstead Gleaner
  (unlimited counters) and Umbral Mantle + Training Grounds.
- **Commander:** Rok-Tahk itself; the deck is mono-G creatures.
- **Bracket:** two-card combo, so Bracket 3 late game, or Bracket 4.
- **Confidence:** high.

## 3. Glamdring, Foe-hammer + Sprout Swarm (+ a creature with power 4 or more)

- **Pieces:** Glamdring (new, $0.43; colour identity U because of its Adventure half) and Sprout
  Swarm ($2.54). GU.
- **Rulings that make it work:**
  - Additional costs are added to the total before reductions apply, so buyback can be reduced.
  - Glamdring reduces only generic mana.
  - Convoke applies after the total cost is set, and can tap creatures that just entered.
- **Loop:** Sprout Swarm with buyback costs {1}{G}+{3} = {4}{G}. With 4 or more power on the
  equipped creature, it costs {G}. Tap the newest Saproling for convoke; the spell makes a new
  Saproling and returns to hand. Unlimited Saprolings and casts, at instant speed.
- **Limit:** with power 3 it costs {1}{G}, which needs two taps per loop for one new Saproling, so
  the loop runs down.
- **Novelty: variant** of Witherbloom, the Balancer + Sprout Swarm (3209-7496). Spellbook's
  Glamdring entries are all Ghostly Flicker loops.
- **Commander:** a GU creature with power 4 or more, such as Zegana or Uro.
- **Bracket:** 3 or higher.

## 4. Noggle Robber + Nim Deathmantle + Ashnod's Altar

- **Pieces:** Noggle Robber (new, $0.11; makes a Treasure when it enters and when it dies), Nim
  Deathmantle ($5.61), Ashnod's Altar ($16.06). RG.
- **Loop:**
  1. Sacrifice the Robber to the Altar: +{C}{C}.
  2. It dies and makes Treasure 2.
  3. Pay Deathmantle's {4} with {C}{C} + Treasure 1 + Treasure 2. The Robber returns and makes
     Treasure 3, which starts the next loop.
  - Net: 0 mana per loop, unlimited enter, death and sacrifice triggers. Win with Blood Artist.
- **Limit:** Phyrexian Altar gives only 3 of the 4 mana needed, so it fails.
- **Novelty: variant** of Nim Deathmantle + Ashnod's Altar + Aerid Konstrari (2034-5003-8162).
  Spellbook has no entries for Noggle Robber.

## Near misses and rejected leads

**Already in Spellbook:**

- Hawkeye's Bow + Seeker of Skybreak, and + Aphetto Alchemist
- Aerid + Deathmantle + Altar
- The Vision and Scarlet Witch + Grinning Ignus
- Glamdring + Ghostly Flicker + Mnemonic Wall
- Ultron (works like Mirrorworks), Davvol, Groundchuck & Dirtbag, Lavaleaper, Badgey, Shang-Chi,
  Little Bear, Elven Raft-Steerer, Hapatra

**Variant with no Spellbook entry:** D'Vana Tendi is a legendary Kiora's Follower, so it fits all
of that card's combos except the Kiki-Jiki ones (Kiki-Jiki can't copy a legendary). Example:
D'Vana + Kiora's Follower + Hawkeye's Bow. Spellbook has no entries for D'Vana.

**Broken by card limits:**

- Kwia Vigorbloom triggers only once each turn.
- Finality counters stop recursion: Grim Repriser, Proctor of Potential, Winter Soldier,
  Thunderbolts Conspiracy.
- Tom, Bert, and William return as a noncreature artifact, once.
- Hellcat and Retched Wretch lose all abilities when they return.

**One piece short:**

- Echo, Perceptive Prodigy: a copied "another target" ability can't untap its own source; with
  Seeker the loop loses {1} each time.
- Fleet Captain Christopher Pike: needs an untapper plus a creature that taps for 2 or more mana;
  three cards, and Rok-Tahk + Pili-Pala does more with two.
- Hugh, First of Many: replicate is paid up front and breaks even at best.
- Replicator: needs a token that untaps Replicator and makes 2 or more mana when it enters.
- Command Chair: no free artifact untapper found.
- Dwarven Mauler: no payoff found for repeated free equips.
- Tal Shiar Analyst: only an outlet, not a loop.
