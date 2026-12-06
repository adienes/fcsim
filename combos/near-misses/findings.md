# Closing the near misses: findings (round 5, 2026-12-06)

**Seed:** every near miss logged in earlier rounds (the "Near misses" sections of combos/*/findings.md
and the near-miss notes in combos/*/seeds.md), searched for the missing piece. 83 collected, 12
closed, 3 pass. The full table is in seeds.md.

**Specificity rule:** rank by the highest Spellbook variantCount among the pieces; prefer every piece
under 150. References: Displacer Kitten 1,909, Pitiless Plunderer 3,282, Phyrexian Altar 5,781, Freed
from the Real 899, KCI 2,049.

## 1. Hazel's Brewmaster + Transmutation Font + Nimbleclaw Adept (new)

**Pieces**

| Card | Cost | Price | Spellbook combos | Role |
| --- | --- | --- | --- | --- |
| Hazel's Brewmaster | {3}{B} | $3.54 | 52 | the creature on the battlefield |
| Transmutation Font | {5} | $2.36 | 24 | the artifact that makes Foods |
| Nimbleclaw Adept | {3}{U} | $0.27 | 41 | exiled by Hazel; never cast |

Colour identity UB. Total mana value 13; 9 mana to put Hazel and the Font on the battlefield. About
$6.17. No Game Changers.

**Card text**

- Hazel's Brewmaster: "Whenever this creature enters or attacks, exile up to one target card from a
  graveyard and create a Food token. / Foods you control have all activated abilities of all creature
  cards exiled with this creature."
- Transmutation Font: "{T}: Create your choice of a Blood token, a Clue token, or a Food token."
- Nimbleclaw Adept: "Bigby's Hand — {T}: Untap two other target permanents. Activate only as a
  sorcery and only once each turn."

**Starting conditions.** Your main phase, stack empty. Hazel is on the battlefield with Nimbleclaw
Adept exiled by her enter or attack trigger (Nimbleclaw reaches a graveyard by discard, mill or dying;
Hazel can take it from any graveyard). Transmutation Font is untapped. You control a land you have
already tapped for mana.

**Loop** (mana in your pool)

1. Tap Transmutation Font and create a Food token. Pool +0.
2. The new Food has Bigby's Hand through Hazel. It is a noncreature artifact, so summoning sickness
   doesn't stop its {T} ability. Activate it, targeting the Font and the tapped land; both untap.
3. Tap the land for mana. Pool +1.
4. Go back to step 1. Each Food is a new object, so "only once each turn" never blocks the next one.

Net per pass: **+1 mana** of the land's colour, one tapped Food token and one artifact entering. If the
Food untaps a rock that taps for 2, such as Sol Ring, each pass gives +2.

**Produces:** infinite mana at sorcery speed (it stays in the pool through the main phase), infinite
tapped Food tokens and infinite artifacts entering. Stop on a Blood or Clue if you want one.

**Outlets:** an X spell for the mana, such as Exsanguinate with Swamps; Fateful Discovery ("Whenever
an artifact you control enters, draw a card", 48 combos); Golbez, Crystal Collector (surveil 1 for
each artifact that enters).

**Novelty: new.** Spellbook pair queries all returned 0: `card:"Hazel's Brewmaster" card:"Nimbleclaw
Adept"`, `card:"Transmutation Font" card:"Nimbleclaw Adept"`, `card:"Hazel's Brewmaster"
card:"Transmutation Font"`. The Font's 24 combos are Clock of Omens and Academy Manufactor templates;
Nimbleclaw's 41 are Isochron Scepter and Ashaya lines. Two web searches found nothing.

**Competes with**

- **Infinite colored mana in UB:** Hullbreaker Horror + Mox Amber (513-3682, popularity 69,676,
  mono-U) wins on pieces (2 against 3) and speed (instant). Ours wins on price ($6.17 against $89.25)
  and specificity (highest count 52 against 109).
- **Infinite tapped Food tokens:** Nuka-Cola Vending Machine + Academy Manufactor + KCI (popularity
  22,776, colourless; KCI 2,049, Manufactor 791). Ours wins on specificity and also gives mana.
- **Transmutation Font + Academy Manufactor + Clock of Omens** (1651-4231-5469, popularity 7,562,
  colourless, instant speed, $14.62, Manufactor 791). Ours wins on assembly mana (9 against 13), price
  and specificity; it loses on colours and timing.

It closes token-kinds near miss 1 (Hazel + an untapper + Nuka-Cola + Bilbo, 4 pieces, break-even) and
improves token-kinds' beaten line (Hazel + a one-target untapper + Font, which gave Foods but no mana).

**Highest variantCount among the pieces:** 52 (Hazel). All three pieces are under 150.

**Limits and rulings:** Hazel grants only activated abilities, treated as printed on the Food (ruling
2024-07-26). The grant is linked to cards exiled with this Hazel; if she leaves and returns, she is a
new object with no linked cards. If her target leaves the graveyard before her trigger resolves, the
trigger does nothing, so graveyard hate in response stops the setup. "Only once each turn" applies to
each object separately. Everything happens at sorcery speed. Mono-black is possible only by exiling an
opponent's Nimbleclaw.

**Commander candidates:** Golbez, Crystal Collector (UB), or any UB commander.

**Confidence:** high on the rules; fairly high on novelty.

## 2. Adric + The Thirteenth Doctor (both commanders) + Mona Lisa, Science Geek or Heronblade Elite (variant)

**Pieces**

| Card | Cost | Price | Spellbook combos | Where it starts |
| --- | --- | --- | --- | --- |
| Adric, Mathematical Genius | {1}{U} | $0.38 | 59 | command zone |
| The Thirteenth Doctor | {1}{G}{U} | no local price | 57 | command zone |
| Mona Lisa, Science Geek (1/3) | {2}{G} | $0.23 | 73 | deck |
| or Heronblade Elite (1/1) | {2}{G} | $2.46 | 82 | deck |

Colour identity UG. Total mana value 8. No Game Changers. Both mana creatures have "{T}: Add X mana of
any one color, where X is this creature's power." Kami of Whispered Hopes (162 combos) or Doc Samson,
Super Psychiatrist (199) need less setup but break the 150 preference.

**Starting conditions.** The beginning of your end step, The Thirteenth Doctor on the battlefield,
Adric untapped with a counter and under your control since the turn began, and the mana creature at
power 4 or more with a counter (Mona Lisa or Heronblade needs 3 counters). Counters come from Paradox
(casting Adric from the command zone while the Thirteenth is out; the trigger can't target Adric
himself), Forge of Heroes (commanders only), or Heronblade's own trigger for Humans entering (Adric is
a Human).

**Loop** (Mona Lisa at power 4)

1. Team TARDIS triggers. Pool 0.
2. Holding priority, tap Mona Lisa for {U}{U}{U}{U}. Pool 4.
3. Pay {2}{U} and tap Adric: copy the Team TARDIS trigger. Pool 1.
4. The copy resolves: Adric and Mona Lisa untap.
5. Repeat. Each pass nets +1 (power − 3). Kami or Samson at power 5 nets +2.

**Produces:** infinite mana of any one colour per tap during your end step; infinite untaps of
creatures you control with counters. **Outlet:** an instant-speed mana sink such as Walking Ballista.

**Novelty: variant.** It refines round 4's command-zone finding 1, itself a variant of The Thirteenth
Doctor + Gogo (296-6657, popularity 360). `card:"Adric, Mathematical Genius" card:"Doc Samson, Super
Psychiatrist"` and `card:"The Thirteenth Doctor" card:"Mona Lisa, Science Geek"`: 0. One web search
found nothing. It closes the round-4 near miss with one named deck card.

**Competes with:** The Thirteenth Doctor + Gogo (Gogo's copy costs {2}, so Mona Lisa needs only 2
counters, but Gogo is a deck card: two deck cards against one); Staff of Domination + Priest of Titania
(1376-2645, popularity 38,606; two deck cards, instant speed). Ours wins on the number of deck cards.

**Highest variantCount:** 73 with Mona Lisa, 82 with Heronblade.

## 3. Urabrask // The Great Work + Barbara Wright + Dathon, His Heart Open + Crime Novelist (new, 4 pieces)

**Pieces**

| Card | Cost | Price | Spellbook combos |
| --- | --- | --- | --- |
| Urabrask // The Great Work | {2}{R}{R} | $16.27 | 92 |
| Barbara Wright | {1}{W} | $0.57 | 78 |
| Dathon, His Heart Open | {G}{U}{R} | $0.33 | 0 |
| Crime Novelist | {2}{R} | $1.56 | 73 |

Colour identity WURG. Total mana value 12. $18.73. No Game Changers. Other fourth pieces: Reckless
Fireweaver (3 damage to each opponent a pass), Fateful Discovery (3 cards a pass), Roxanne, Starfall
Savant (+3 mana a pass).

**Card text**

- Urabrask: "{R}: Exile Urabrask, then return it to the battlefield transformed under its owner's
  control. Activate only as a sorcery and only if you've cast three or more instant and/or sorcery
  spells this turn."
- The Great Work: "II — Create three Treasure tokens. / III — … Exile this Saga, then return it to the
  battlefield (front face up)."
- Barbara Wright: "Sagas you control have read ahead."
- Dathon: "{2}: Choose a counter on target enchantment you control. Put another counter of that kind
  on it. Activate only as a sorcery."
- Crime Novelist: "Whenever you sacrifice an artifact, put a +1/+1 counter on this creature and add
  {R}."

**Starting conditions.** Your main phase, stack empty; three or more instant or sorcery spells cast
this turn; Urabrask, Barbara, Dathon and Crime Novelist on the battlefield.

**Loop**

1. Pay {R}: Urabrask returns transformed as The Great Work. Read ahead: choose chapter II (2 lore
   counters; chapter I is skipped). Pool −1.
2. Chapter II resolves: three Treasures.
3. Pay {2} for Dathon: a third lore counter, and chapter III triggers. Pool −3.
4. Sacrifice the three Treasures for three mana; Crime Novelist adds {R}{R}{R}. Pool +3.
5. Chapter III resolves: the Saga returns as Urabrask, a new object. The three spells still count.
6. Repeat. Each pass nets **+3**.

**Produces:** infinite red mana and mana of any colour, infinite Treasures entering and being
sacrificed, an arbitrarily large Crime Novelist. With Reckless Fireweaver the loop deals the damage
itself.

**Novelty: new.** Dathon has 0 Spellbook combos; `card:"Urabrask // The Great Work" card:"Barbara
Wright"`: 0; one web search found nothing. It closes the states round's near miss (3 for 3,
break-even; missing an artifact-enters payoff).

**Competes with:** Hullbreaker Horror + Mox Amber (513-3682), which wins on pieces, speed, assembly
mana and setup. This loop wins only on price and, barely, specificity (92 against 109). A narrow pass.

**Commander candidates:** Barbara Wright + The Fourteenth Doctor (GRUW); Kynaios and Tiro; Omnath,
Locus of Creation.

**Confidence:** fairly high on the rules (read ahead on a transformed Saga was checked for Clive);
high on novelty; low on value.

## Closed, but beaten or low value

- **Lwaxana Troi + Goldspan Dragon + Crown of Flames** (R, +2 a pass). Already in the README from the
  break-even round. Goldspan is in 374 combos.
- **Roxanne, Starfall Savant + Goldspan Dragon + Crown of Flames** (RG, +1 a pass, $13.40). Each
  Treasure tapped for mana makes 2 and Roxanne adds 1; Crown costs 2 a pass. `card:"Goldspan Dragon"
  card:"Roxanne, Starfall Savant"`: 0. Low value for the same reason.
- **Flickering Hound + Ancestral Statue + Peregrine Drake** (WU, +1 a pass; Great Whale or Palinchron
  +3). Low value (Hound 685, Drake 369); beaten by Deadeye Navigator + Peregrine Drake (1409-3821).
- **Gemcutter Buccaneer + Mutagen Man + Crackdown Construct**, and Dwarven Mauler + Crackdown
  Construct: free equips grow Crackdown without limit at sorcery speed. Beaten outright by Crackdown
  Construct + Lightning Greaves (876-4944, colourless, 2 cards).
- **Questing Phelddagrif + Revel in Riches + Illness in the Ranks + a token doubler** (WUBG, 4
  pieces): doublers are in 1,037–1,301 combos; beaten by Questing Phelddagrif + Intruder Alarm + a {G}
  creature (476-1636).
- **Clive + Barbara + Roaming Throne naming the Saga creature's type** (+2 a pass): a lookalike of
  Clive + Barbara + Metastatic Evangel at $47.56 and 116 combos; gains nothing.
- **The Celestus + Component Collector + Lwaxana + Gilded Lotus:** +1 a pass, 4 pieces, no payoff.
- **Skycoach Conductor + Biblioplex Tomekeeper + Swarm Intelligence + Cloud of Faeries:** works in 4
  pieces; Spellbook's Storm-Kiln and Earthcraft closers do it in 3.

## Still open

1. **Troi, Winging It:** no way to make an opponent draw for {1} or less without tapping exists
   (planeswalkers; Etched Oracle, Krav, Manhole Cover and Limestone Golem use counters or sacrifices;
   Soldevi Sentry needs a regeneration; the Phelddagrifs let the opponent decline).
2. **The Cabbage Merchant, Bag End Banquet, Command Chair, self-counter mana rocks:** no repeatable,
   no-tap artifact untapper payable in colourless exists (Clock of Omens taps two artifacts; Voltaic
   Construct untaps only artifact creatures; Mind Over Matter discards).
3. **Ellie, Vengeful Hunter:** no persist or undying lifegain creature in B, R or G.
4. **Brallin + Shabraz:** no free looter exists.
5. **Clive as a mono-red commander:** impossible; read ahead comes only from Barbara Wright, and no
   mono-red card doubles chapter or legendary triggers.
6. **Vilis + Spiteful Visions:** no card makes only you lose life on a draw.
7. **Colorstorm Stallion:** Mana Echoes makes only {C}, and every recurring 5-mana spell needs colour.
8. **Auntie Blyte:** needs {1}{R} and an untap each pass; only generic untappers do that.

## Best combos

1. **Hazel's Brewmaster + Transmutation Font + Nimbleclaw Adept** (UB, new, about $6, highest 52).
2. **Adric + The Thirteenth Doctor + Mona Lisa or Heronblade Elite** (UG, variant, highest 73).
3. **Urabrask // The Great Work + Barbara + Dathon + Crime Novelist or Reckless Fireweaver** (WURG,
   new, 4 pieces, a narrow pass).
4. **Roxanne + Goldspan Dragon + Crown of Flames** (RG, new, low value: Goldspan 374).

Sources: https://commanderspellbook.com/combo/296-6657 ; https://commanderspellbook.com/combo/1645-3809 ;
https://commanderspellbook.com/combo/1409-3821 ; https://commanderspellbook.com/combo/876-4944 ;
https://commanderspellbook.com/combo/476-1636 ; https://commanderspellbook.com/combo/513-3682 ;
https://edhrec.com/average-decks/roxanne-starfall-savant/treasure
