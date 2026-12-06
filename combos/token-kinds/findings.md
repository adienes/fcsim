# Token kinds other than creatures and Treasure: findings (round 3, 2026-12-06)

Seed: Food, Clue, Blood, Map, Junk, Powerstone, Incubator, Lander, Gold, Shard, Mutagen, Role,
Heartwood, Vibranium, and the bridge cards that treat several kinds alike. Card data is current to
2026-11-19. Spellbook was queried on 2026-12-06.

**Brackets (looked up 2026-12-06).** Wizards' Commander Brackets beta (updates of October 21, 2025
and February 9, 2026): Bracket 2 bars intentional two-card infinite combos; Bracket 3 bars two-card
infinites that can happen cheaply in about the first six turns. A three-card combo therefore fits
Bracket 3, and arguably Bracket 2.

## 1. Hazel's Brewmaster + Mutagen Man, Living Ooze + Bog Initiate (variant)

**Pieces**

- Hazel's Brewmaster {3}{B}: $3.54, in 52 Spellbook variants.
- Mutagen Man, Living Ooze {X}{G}{G}: cast with X = 0, so mana value 2; $2.35, in 12 variants.
- Bog Initiate {1}{B}: never cast, it only has to reach a graveyard; $0.25, in 27 variants.

Colour identity BG. Total mana value 8, of which 6 is cast. Price about $6.14. No Game Changers.
Bracket 3, arguably 2.

**Card text**

- Hazel's Brewmaster: "Whenever this creature enters or attacks, exile up to one target card from a
  graveyard and create a Food token. Foods you control have all activated abilities of all creature
  cards exiled with this creature."
- Mutagen Man: "Activated abilities of artifact tokens you control cost {1} less to activate."
- Bog Initiate: "{1}: Add {B}."

**Starting conditions.** Hazel's Brewmaster is on the battlefield, having exiled Bog Initiate from
any graveyard (yours or an opponent's) with its enter or attack trigger. The same trigger made a Food
token. Mutagen Man is on the battlefield. No mana is needed.

**Loop**

1. Activate the Food token's granted ability "{1}: Add {B}". Mutagen Man reduces it to {0}. Ledger:
   pay nothing, gain {B}.
2. Repeat.

Net per pass: +{B}. Nothing runs out. It is a mana ability, so it doesn't use the stack, works at
instant speed and is optional. No "once each turn" limit, no tap symbol, no target.

**Produces:** infinite black mana. Outlets: Exsanguinate, Torment of Hailfire, any X spell or mana
sink.

**Novelty: variant.** `card:"Hazel's Brewmaster" card:"Mutagen Man, Living Ooze"`: 0 results.
`card:"Mutagen Man, Living Ooze"`: 12 combos, none with Hazel. `card:"Bog Initiate"`: 27 combos,
including Hazel's Brewmaster + Sam, Loyal Attendant + Bog Initiate (342-3537-5856, WBG, popularity
35) and Ygra + Sam + Bog Initiate. All 52 of Hazel's combos were read; none has Mutagen Man. A web
search for the two names together found nothing. It is the known Sam line with Sam ("Activated
abilities of Foods you control cost {1} less") swapped for Mutagen Man (artifact tokens), which
removes white.

**Competing combos** (`ci:bg result:"Infinite black mana"`, plus the obvious Hazel line):

- **Magus of the Coffers + Staff of Domination** (mono-B, 2 pieces, mana value 8). Each loop costs
  {2} for Magus, {3} for Staff's "untap target creature" and {1} for "Untap this artifact", so it
  needs at least 7 Swamps to gain mana. Ours wins on setup (no land count) and on assembly mana (6
  against 8).
- **Hazel's Brewmaster + Devoted Druid** (BG, 2 pieces, popularity 18,869). It wins on pieces but
  produces green, not black.
- **Hazel's Brewmaster + Sam + Bog Initiate** (WBG). Ours wins on colours.

Result: a sidegrade, not beaten outright.

**Limits and rulings**

- Hazel's ruling: "The granted abilities effectively use 'this permanent' rather than '[that card's
  name]'… treat the abilities as though they were printed on the permanent". It grants only
  activated abilities.
- Mutagen Man's ruling: "can cause the mana component of the cost to activate an ability of an
  artifact token to be {0}."
- The Food must be a token, since Mutagen Man affects artifact tokens. Hazel's own Food is one.
- If Hazel leaves the battlefield, the link to the exiled card is lost.
- Bog Initiate has to be in a graveyard when Hazel enters or attacks, which is the setup cost.

**Lookalikes for Bog Initiate:** Initiates of the Ebon Hand ({B}; on the Food, its "sacrifice this …
at the beginning of the next end step" clause only costs that Food). Skyshroud Elf ({1}: Add {R} or
{W}) and Farrelite Priest (W) give other colours outside BG.

**Commander candidates** (BG legends that already make Foods): Camellia, the Seedmiser; Gyome, Master
Chef; Greta, Sweettooth Scourge; Pippin, Warden of Isengard. The deck is BG Food tokens, where
Mutagen Man also makes every Food, Clue and Map ability {1} cheaper.

**Confidence:** high on the rules, which both rulings state directly. Medium on how much it is worth
over Hazel + Devoted Druid. Unsettled: Spellbook may treat Mutagen Man as a stand-in for Sam, which
would make this a template variant rather than an unlisted one.

## Beaten outright

- **Hazel's Brewmaster (exiling Vizier of Tumbling Sands, Kiora's Follower, Ioreth of the Healing
  House, Forensic Researcher or Aphetto Alchemist) + Transmutation Font: infinite tapped Food
  tokens, UB.** Font "{T}: Create … a Food token"; the new Food (noncreature, so no summoning
  sickness) has "{T}: Untap another target permanent" and untaps Font. It costs no mana. Spellbook
  has no Hazel combo with an untapper, so the engine is new, but for this result it loses to
  Nuka-Cola Vending Machine + Academy Manufactor + Krark-Clan Ironworks (colourless, 3 pieces, also
  infinite mana), and to Transmutation Font + Clock of Omens + Stridehangar Automaton or Grinding
  Station. Counts: Hazel 52, Font 24, untappers 188–262.
- **The same plus Bilbo, Fellow Conspirator: infinite coloured mana, UBG, 4 pieces.** Bilbo turns each
  Food into Food + Treasure. Beaten by two-card Sultai lines such as Chatterfang + Pitiless Plunderer
  and Hullbreaker Horror + Mox Amber.

## Near misses

1. **Hazel (untapper exiled) + Nuka-Cola Vending Machine + Bilbo.** Breaks even: infinite tapped
   Foods and Treasure triggers, but no mana, in 4 pieces. Missing: one more mana or untap per pass.
2. **Ekthi, Contaminator Priest + Gemcutter Buccaneer + Pitiless Plunderer.** Treasures are
   Equipment, so living weapon makes a Germ for each; a Germ dying makes a Treasure. Ekthi's
   "Other Phyrexians you control get +1/+1" keeps the Germ alive. Missing: a free sacrifice outlet,
   and Plunderer is universal (3,282).
3. **Gemcutter Buccaneer + Mutagen Man.** Treasures' "equip Pirate {1}" costs {0}: unlimited free
   equips at sorcery speed. Missing: a payoff for activating abilities.
4. **The Cabbage Merchant (0 variants) + Ragost or Gourmand's Talent.** "Tap two untapped Foods you
   control: Add one mana" applies to every artifact. Missing: a repeatable artifact untapper.
5. **Roxanne, Starfall Savant (16) + Ninja Pizza or Jaheira.** Each artifact token tapped for mana
   gives 2. Missing: an artifact-token maker costing at most 1 with no tap.
6. **Bag End Banquet + Ragost or Gourmand's Talent.** "{T}: Add {C} for each Food" counts every
   artifact. Missing: an untapper payable in colourless.
7. **Splinter, the Mentor (0) + Mutagen Man + a persist creature.** A free Mutagen resets persist.
   Missing: a sacrifice outlet that isn't universal, making 4 pieces.
8. **Senator Peacock (3) + Ulvenwald Mysteries + Warren Soultrader.** Works but is limited by life,
   and Soultrader is universal (759).

## Why the seed is thin

Spellbook already covers Food, Clue and Treasure loops, mostly through universal pieces (Academy
Manufactor 791, Krark-Clan Ironworks 2,049, Pitiless Plunderer 3,282, Peregrin Took 537, Animation
Module 2,239, Clock of Omens 974). The rare kinds (Junk, Map, Lander, Gold, Shard, Role, Incubator,
Heartwood, Vibranium, Powerstone, Blood) have no repeatable loop.

Sources: EDHREC combos using Hazel's Brewmaster (https://edhrec.com/combos/hazels-brewmaster; no
Mutagen Man combo); Spellbook's Hazel + Sam + Bog Initiate (https://edhrec.com/combos/wbg/342-3537-5856);
Wizards' bracket updates of October 21, 2025 and February 9, 2026.
