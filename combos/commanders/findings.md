# Commanders as combo pieces: round 2 findings

Seed: legal commanders with few or no Spellbook entries whose own ability is half of a loop. Card
data is from 2026-11-19, and Spellbook was queried 2026-12-06.

Bracket rules are as round 1 recorded them in `combos/new-cards/findings.md`: Bracket 3 games should
last at least six turns, and lower brackets have no game-ending combos. Secondary sources say
Brackets 1–2 allow no two-card infinite combos, and Bracket 3 allows none before turn 6.

Game Changer flags and prices come from the local card data.

## 1. Doctor Doom, Unrivaled + Demonic Consultation

**Pieces** (mono-black, total mana value 5, no Game Changers):

| Card | Cost | MV | Price | Notes |
|---|---|---|---|---|
| Doctor Doom, Unrivaled | {2}{B}{B} | 4 | $43.22 | Legendary Creature, EDHREC #9855, Marvel Super Heroes Commander 2026-06-26 |
| Demonic Consultation | {B} | 1 | not in local data | Instant, EDHREC #930 |

**Text, from local data.**

- Doom: "Lifelink. {T}: You draw a card and lose 1 life. Then if your library has no cards in it,
  you win the game. (You win even if you have 0 life or didn't draw a card.)"
- Consultation: "Choose a card name. Exile the top six cards of your library, then reveal cards
  from the top of your library until you reveal a card with the chosen name. Put that card into
  your hand and exile all other cards revealed this way."

**Starting conditions.** Doom has been under your control since your most recent turn began ({T}
cost) and is untapped. Consultation is in hand and {B} is available.

**Walkthrough** (instant speed, any turn):

1. Activate Doom: tap it. The ability goes on the stack. Hold priority.
2. Cast Demonic Consultation for {B}, naming a card that isn't in your library, such as Doom
   himself, who is on the battlefield.
3. Consultation resolves. It exiles six cards, then reveals the rest and finds no match, so your
   whole library is exiled.
4. Doom's ability resolves. You draw from an empty library and lose 1 life, then the library has no
   cards, so you win.

Ledger: {B}, Doom's tap and 1 life. This is a one-shot win, not a loop. It is optional, so it can't
draw the game.

**Produces:** win the game. No outlet is needed.

**Sequencing matters.** Activate Doom first, then cast Consultation in response.

- If Consultation is countered, Doom's ability just draws a card, so the attempt fails safely.
- Removing Doom in response doesn't stop an ability already on the stack.
- The risk is the same as with Thassa's Oracle: a Stifle-type counter on Doom's ability after
  Consultation resolves leaves you with no library.

**Alternative: Doom + Tainted Pact** (UB, $41.98). Decline every card. It stops when two exiled
cards share a name, so the library may hold at most one of each basic land name.

**Novelty: variant, not in Spellbook.** Queries run:

- `cards/?q=Doctor Doom, Unrivaled` → 1 variant. The feature "Cards That Win the Game with an Empty
  Library" is tagged, but no Consultation or Pact variants were generated.
- `card:"Doctor Doom, Unrivaled"` → only 1068-8031 (Doom + Leveler, pop 1547).
- `card:"Demonic Consultation"` → Thassa's Oracle (742-1295, pop 153713), Laboratory Maniac
  (742-2836), Jace, Wielder of Mysteries (742-3096), Fblthp, Impossibly Lost (742-8266, pop 1048).
  None includes Doom.
- `card:"Demonic Consultation" ci:b` → 0.
- `ci:b result:"Win the game"` → Doom + Leveler leads, then Iname + Mortal Combat (pop 967).
- Web search for the two names together found nothing. Players likely know it informally.

**Competes with Doom + Leveler** (1068-8031), the most popular mono-black win. Consultation wins on
mana (1 against 5), on timing (an instant against a sorcery-speed creature), and on usefulness alone
(a 1-mana tutor against a 10/10 that exiles your library). It is no worse on what stops it.

**Against Thassa's Oracle + Consultation** (UB, pop 153713).

- Doom wins on colours (mono-black), on having no Game Changer (Thassa's Oracle is one), on being
  the commander, and on a strong body alone: a 4/4 lifelink that draws every turn.
- Doom loses on mana value (4 against 2), on exposure (Doom must survive a turn cycle before he can
  tap), and on price.

**Limits checked.** {T} means summoning sickness applies. Consultation must name a card absent from
the library. Doom's reminder text says the win happens even after a failed draw or at 0 life. There
are no local rulings for Doom. Neither card is banned.

**Commander:** Doom himself. Deck: mono-black tutor-control (Demonic, Vampiric, Imperial Seal) with
Doom as an always-available Thassa's Oracle. This one combo is also the deck's main win.

**Bracket:** a two-card win. Bracket 4, or Bracket 3 if the deck doesn't tutor for it before turn 6.

**Confidence:** high on the rules. Medium-high that it is uncatalogued. Doom's Spellbook feature tag
suggests Spellbook may generate these variants later.

## 2. Lwaxana Troi, Charming Guest + Runaway Steam-Kin + Grinning Ignus (or Birgi)

**Pieces** (mono-red, no Game Changers):

| Card | Cost | MV | Price | Notes |
|---|---|---|---|---|
| Lwaxana Troi, Charming Guest | {1}{R} | 2 | $0.63 | Legendary Creature, EDHREC #20107, Star Trek 2026-11-13, can be the commander |
| Runaway Steam-Kin | {1}{R} | 2 | $1.61 | |
| Grinning Ignus | {2}{R} | 3 | $0.29 | |

Total mana value 7, $2.53. Alternative: Birgi, God of Storytelling ({2}{R}, $25.39) in place of
Steam-Kin, total mana value 8, $26.31.

**Text, from local data.**

- Lwaxana: "You may choose not to untap Lwaxana Troi during your untap step. {2}, {T}: Choose
  another target creature you control. For as long as Lwaxana Troi remains tapped, if a triggered
  ability of that creature triggers, that ability triggers an additional time."
- Steam-Kin: "Whenever you cast a red spell, if this creature has fewer than three +1/+1 counters
  on it, put a +1/+1 counter on this creature. Remove three +1/+1 counters from this creature: Add
  {R}{R}{R}."
- Ignus: "{R}, Return this creature to its owner's hand: Add {C}{C}{R}. Activate only as a
  sorcery."
- Birgi: "Whenever you cast a spell, add {R}. Until end of turn, you don't lose this mana as steps
  and phases end."

**Starting conditions.** Lwaxana has been under your control since the turn began. Steam-Kin is on
the battlefield with 0–2 counters. Ignus is on the battlefield, or in hand with {2}{R} available.
{R} is floating, and it is your main phase with an empty stack.

**Setup:** pay {2} and tap Lwaxana, choosing Steam-Kin. Choose not to untap Lwaxana in later untap
steps.

**Loop, Steam-Kin version:**

1. Activate Ignus: pay {R} and return it to hand. Add {C}{C}{R}.
2. Cast Ignus with {C}{C}{R}. It's a red spell, so Steam-Kin triggers twice (counters below 3 when
   it triggers).
3. Resolve the triggers. Each adds a counter if Steam-Kin has fewer than three. Whenever it reaches
   3, remove them for {R}{R}{R}. This is a mana ability, so you can use it between the two triggers.
4. Ignus resolves and the stack is empty, so step 1 is legal again.

Ledger per pass: Ignus −{R} +{C}{C}{R} −{2}{R} = −1 mana; Steam-Kin +2 counters = +{R}{R}. Net +1
red per pass. Traced: Steam-Kin starts with 2 counters and {R} floating; three passes later
Steam-Kin is back at 2 counters with {R}{R}{R}{R} floating, so +3 red per three passes.

**Birgi version:** Lwaxana chooses Birgi. Steps 1–2 are the same. Birgi triggers twice for {R}{R}.
Per pass: −{R} +{C}{C}{R} −{C}{C}{R} +{R}{R} = +1 red.

**Produces:** infinite red mana, infinite storm count, infinite Ignus ETB and LTB, infinite
creature-spell cast triggers. Outlets: Grapeshot, any X burn spell (Banefire), Aetherflux Reservoir,
or Impact Tremors. It is optional and sorcery speed.

**Novelty: new.** Queries run:

- Lwaxana: 0 variants, no features.
- `card:"Birgi…" card:"Grinning Ignus"` → only 392-411 (pop 7757), which gives ETB, LTB and storm
  but no mana.
- `card:"Grinning Ignus" ci:r` and `card:"Grinning Ignus" result:"Infinite red mana"` → only
  Treasonous Ogre + Aetherflux and Endrek + Thermopod.
- `card:"Runaway Steam-Kin" result:"Infinite red mana"` → only Reiterate + Seething Song +
  Steam-Kin + Ruby Medallion.
- `card:"Roaming Throne" card:"Grinning Ignus"` → 0. The Throne is the trigger doubler Lwaxana
  imitates, and even its version is missing.
- Spellbook combo 392-411-4833 (Birgi + Ignus + Ruby Medallion) appears in search engines but
  returns 404 now.
- Web search: nothing.

**Competes with** `ci:r result:"Infinite red mana"` by popularity:

| Known combo | Pop | Condition |
|---|---|---|
| Reiterate + Jeska's Will | 39765 | An opponent with 6+ cards in hand; 9 mana in one turn |
| Krenko + Skirk Prospector + Goblin Warchief | 36479 | Krenko as commander plus 6+tax Goblins |
| Reiterate + Mana Geyser | 31963 | Opponents' tapped lands |
| Neheb + Aggravated Assault | 24492 | 5+ life loss in combat |

Lwaxana wins on setup (no condition on opponents or the board), on price ($2.53), and on the
commander as a piece, so only 2 deck cards. It loses on speed (sorcery only) and on creature removal
(three creatures, and the effect ends if Lwaxana untaps or leaves).

**Limits and rulings.**

- Lwaxana's rulings: her ability makes the trigger happen an additional time; it doesn't copy it.
  If she untaps before her ability resolves, it does nothing.
- Steam-Kin's intervening "if" is checked on trigger and on resolution. Keep it below 3 counters by
  cashing in at 3.
- Ignus's ability is a mana ability with sorcery timing.
- The target is "another target creature you control", so Lwaxana can't double herself.
- A doubled creature that leaves and returns is a new object, so ETB loops on the doubled creature
  fail.

**Deck:** a mono-red Lwaxana storm or "trigger" deck. Doubling also helps value creatures such as
Storm-Kiln Artist and Goldspan Dragon.

**Bracket:** three pieces counting the commander, so Bracket 3 by the letter. It is a commander +
two-card combo, so assemble late or play Bracket 4.

**Confidence:** high on the ledger. High that it is uncatalogued.

## 3. Lwaxana Troi + Hellkite Charger + Fire Nation Palace (or Avatar Roku, Firebender)

**Pieces** (mono-red, no Game Changers):

| Card | Cost | MV | Price |
|---|---|---|---|
| Lwaxana Troi, Charming Guest | {1}{R} | 2 | $0.63 |
| Hellkite Charger | {4}{R}{R} | 6 | $3.20 |
| Fire Nation Palace | land | 0 | $2.10 |

Total mana value 8, $5.93. Alternative: Avatar Roku, Firebender ({3}{R}{R}{R}, $11.21) in place of
the Palace.

**Text, from local data.**

- Charger: "Whenever this creature attacks, you may pay {5}{R}{R}. If you do, untap all attacking
  creatures and after this phase, there is an additional combat phase."
- Palace: "{1}{R}, {T}: Target creature you control gains firebending 4 until end of turn. (Whenever
  it attacks, add {R}{R}{R}{R}. This mana lasts until end of combat.)"
- Roku: "Whenever a player attacks, add six {R}. Until end of combat, you don't lose this mana as
  steps end."

**Loop, Palace version:**

1. Setup: Lwaxana ({2}, {T}) chooses Charger. Activate the Palace ({1}{R}) on Charger.
2. Attack with Charger. The attack trigger and the firebending trigger each trigger twice, so
   firebending adds {R}×8.
3. Pay {5}{R}{R} for one Charger trigger: untap attackers and take an extra combat. Decline the
   other trigger.
4. In the next combat, repeat step 2. Net +1 red per combat.

**Roku version:** Lwaxana chooses Roku. Roku triggers twice per attack, adding 12 red against a cost
of 7, so +5 per combat.

**Produces:** infinite combat phases and Charger combat damage (5 flying per combat); red mana that
lasts only until the end of combat.

**Novelty: variant, not in Spellbook.** Lwaxana replaces Roaming Throne ($47.56) in two known combos:
3398-5334-7121 (Charger + Palace + Throne, pop 861) and 3398-5334-7025 (Roku + Charger + Throne, pop
754). Lwaxana has no 'Doubler - Triggers' feature, so neither variant is generated.

**Competes with Hellkite Charger + Sozin's Comet** (3398-6999, pop 9462). Comet is a one-turn
sorcery and needs a second attacker for 10 ≥ 7 mana. Lwaxana wins on being a reusable engine, on the
Palace version's only spell being Charger with a land as the second piece, and on the commander as a
piece. It loses on mana (about 12 against 9–11) and on needing Charger unblocked and alive, which
Spellbook lists as a prerequisite. Neheb + Aggravated Assault is the other mono-red infinite-combat
combo: only Neheb as commander plus one card, but it needs 5+ life loss.

**Limits.** Lwaxana must stay tapped; Charger untaps only attacking creatures, so she does.
Firebending mana empties at end of combat.

**Deck:** mono-red Lwaxana dragons. **Bracket:** 3, as a three-card combo. **Confidence:** high on
the rules. It is a weak sidegrade.

## Beaten outright or known

**D'Vana Tendi, Optimistic Ensign** ({1}{G/U}{G/U}, GU, $0.22).

- A legal commander, and a legendary Kiora's Follower: "{T}: Untap another target permanent. {3}:
  Surveil 1."
- Spellbook gives it 0 variants and no features. Every Follower template applies to it unrecorded,
  except Kiki-Jiki and token-copy lines (the legend rule stops them) and Deeproot Pilgrimage (D'Vana
  isn't a Merfolk).
- As commander it saves a deck card in each of: Freed from the Real + Gilded Lotus (Follower version
  116-4222-5116, pop 361), High Tide + Freed (116-1846-4222), Isochron Scepter + Vitalize
  (6-116-5261), Illusionist's Bracers + Spark Double (116-283-3908), Unctus + a looter.
- No one-card partner exists: two untappers only ping-pong, and Bracers' copy can't untap D'Vana,
  because the target must be "another".
- Verdict: these lines tie on deck slots with `ci:gu result:"Infinite colored mana"` leaders such as
  Hullbreaker Horror + Mox Amber (pop 69676) and Staff of Domination + Selvala (pop 25039). They lose
  on resilience and on the use of each piece alone. A D'Vana deck runs those instead.

**D'Vana + Ioreth of the Healing House.** Infinite untaps of one other legendary creature without a
"Ring tempts you" card (cf. 116-1432--80, pop 13531). Marvin, Murderous Mimic + Ioreth (1432-5963,
pop 26531) beats it outright: mono-U, Marvin costs {2} (against D'Vana's 3), and it gives two untaps
per pass.

**Already known:** Ertha Jo + Palladium Myr + Voltaic Key (617-890-5640); The Master of Lake-town
with Bloodchief Ascension (1290-7848, pop 6106) and with Duskmantle Guildmage (5069-7848); Fblthp,
Impossibly Lost + Demonic Consultation (742-8266), which Thassa's Oracle beats in mono-U anyway.

## Near misses

- **Lwaxana + Neheb, the Eternal + Aggravated Assault.** Doubling halves the life loss Neheb needs,
  but the known two-card combo already works. Missing: nothing to gain.
- **Lwaxana + Storm-Kiln Artist.** Two Treasures per instant or sorcery, but mono-red has no cheap
  self-returning instant. Missing: a red Ghostly Flicker or Archaeomancer.
- **Lwaxana + Goldspan Dragon.** Two Treasures (4 mana) per targeting spell. Missing: a mono-red
  repeatable spell that targets a creature and costs ≤3. Searing Touch with buyback costs 5.
- **Lwaxana + Magda, Brazen Outlaw + Clock of Omens.** Missing: an artifact Dwarf to tap. The Throne
  plays that role in the known combo.
- **Lwaxana + Karlach or Scourge of the Throne.** They trigger only in the first combat or on the
  first attack, so doubling gives a fixed two extra combats.
- **Spider-Man, Peter Parker and other "whenever you gain life, +1/+1 counter on target creature"
  commanders.** They need Walking Ballista plus a lifelink grant (3 cards) and lose to Heliod +
  Ballista. Spider-Man's count wasn't queried.
- **Auntie Blyte.** Damage to herself breaks even on counters but costs {1}{R} and an untap each
  pass.

## Unsettled

- Doom has no rulings in the local data.
- Consultation's price is missing from the local data.
- Whether Bracket 3 tables treat "commander + 2 cards" as a two-card combo.

## Top five

1. **Doctor Doom + Demonic Consultation** (B). The first instant two-card win in mono-black, and the
   commander is the win piece. Uncatalogued variant of Thassa's Oracle + Consultation; it beats Doom
   + Leveler on mana and timing.
2. **Lwaxana + Runaway Steam-Kin + Grinning Ignus** (R, $2.53). The commander doubles Steam-Kin,
   turning a known storm loop into infinite red mana. New. Its edge over Reiterate + Jeska's Will is
   that it needs no opponent's hand.
3. **Lwaxana + Birgi + Grinning Ignus** (R, $26). The same idea with Birgi's cast trigger doubled.
   New. Pricier than (2), but Birgi is stronger on its own.
4. **Doctor Doom + Tainted Pact** (UB). The same win, needing at most one of each basic land name in
   the library. Variant of Thoracle + Pact; it wins only on having no Game Changer and on the
   commander as a piece.
5. **Lwaxana + Hellkite Charger + Fire Nation Palace or Avatar Roku** (R). Infinite combats, with
   Lwaxana standing in for a $47 Roaming Throne. Variant. A weak sidegrade to Charger + Sozin's
   Comet.
