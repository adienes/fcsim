# Copied abilities and abilities that cost nothing (round 3)

Spellbook counts are as of 2026-12-06 and card data as of 2026-11-19.

**Bracket rules used.** WotC's update of 21 October 2025 (the 9 February 2026 update changed nothing
about combos), as summarised by Draftsim on 2026-11-06: Brackets 1–2 have no two-card infinite
combos and no Game Changers; Bracket 3 has no two-card combos before turn 6 and up to three Game
Changers; Brackets 4–5 are unrestricted. Every combo below is two dedicated cards plus a generic
third piece, and none uses a Game Changer (avoid Ancient Tomb, which is one, as a 2-mana land). By
the letter of the rules a three-card infinite fits Bracket 2. With a staple third piece it plays
like a two-card combo, so each one is called Bracket 3.

**Method.**

- `scripts/copiers.py` tags 26 activated-ability copiers, 14 triggered-ability copiers, 86 that copy
  either, 40 trigger doublers, 94 activated-cost reducers, 70 alternative-cost abilities and 31
  loyalty copiers.
- `scripts/abilities.py` splits every card into 9,752 activated and 15,290 triggered abilities,
  tagged by source type.
- Joining the cheap source-restricted tap copiers against the 102 abilities that untap several
  permanents gave every candidate below.
- **The rule that opens them up:** a copy is put on the stack, not activated. Gogo, Master of
  Mimicry's ruling of 2025-06-06: "The copy is created on the stack, so it's not 'activated.'" So
  "only as a sorcery" and "only once each turn" bind the original activation only.
- **The rule that closes others down:** "The source of the copy from Gogo's ability is the same as
  the source of the original ability" (same ruling set), so "other" in the copied ability still
  excludes the original's source.

## 1. Echo, Perceptive Prodigy + Fleet Captain Christopher Pike + a creature that taps for 2+ mana

**Pieces**

- Echo, Perceptive Prodigy: {2}{U}, $0.20.
- Fleet Captain Christopher Pike: {2}{U}, $0.59.
- A creature that taps for two or more mana: Palladium Myr ({3}, $1.14); Kozilek's Channeler ({5},
  $0.24, not an artifact); Omen Hawker ({U}, $0.36, "{T}: Add {C}{U}. Spend this mana only to
  activate abilities." Echo's and Pike's costs are abilities, so it works).
- Colour identity U. Total mana value 9 with Palladium Myr, 7 with Omen Hawker. Price $1.93 with the
  Myr ($0.79 for the two dedicated cards).
- Spellbook counts: Echo 0, Pike 0, Palladium Myr 65 (as the "Creature That Taps for 2+ Mana"
  template), Kozilek's Channeler 11, Omen Hawker 16.

**Text**

- Echo: "Vigilance. {1}, {T}: Copy target activated or triggered ability you control from a creature
  source. You may choose new targets for the copy."
- Pike: "Yes — {1}, {T}: Untap two other target creatures."

**Start.** Echo, Pike and the mana creature have been under your control since the turn began, and
all are untapped. It can be any time you have priority.

**Loop (Palladium Myr, {T}: add {C}{C})**

| Step | Action | Pool |
|---|---|---|
| 1 | Tap the Myr. | 2 |
| 2 | Activate Pike: pay {1}, tap it, targeting Echo and the Myr. | 1 |
| 3 | Holding priority, activate Echo: pay {1}, tap it, targeting Pike's ability. The copy gets new targets, Echo and the Myr. | 0 |
| 4 | The copy resolves and untaps Echo and the Myr. Pike's ability stays on the stack. | 0 |
| 5 | Tap the Myr (2). Echo pays {1} and copies Pike's ability again, targeting Echo and the Myr (1). The copy resolves. | 1 |

Repeat step 5 for +1 mana a pass. Stop by letting Pike's original resolve, which untaps both once
more.

**Produces.** Infinite mana of whatever the creature makes, and infinite untaps of Echo and that
creature. Optional, at instant speed.

**Outlet.** Once mana is banked, each copy can target Echo plus a different creature, so any creature
with a {T} ability repeats for {1} a time. Prodigal Sorcerer ({2}{U}, "{T}: This creature deals 1
damage to any target", $0.27) then gives infinite damage.

**Novelty: new.** Spellbook's cards endpoint gives Echo 0 and Pike 0; `card:"Fleet Captain
Christopher Pike"` returns 0; the "Creature That Taps for 2+ Mana" template appears in no
copier-plus-untap line. A web search for Pike with Echo found nothing, and EDHREC's Echo commander
page (34 decks) lists neither Pike nor Nimbleclaw Adept.

**Competing combos (mono-U "Infinite colorless mana")**

- Basalt Monolith + Forensic Gadgeteer (4131-5390, popularity 27,107, mana value 6, two cards,
  instant speed).
- Illusionist's Bracers + Aphetto Alchemist (283-4091, popularity 8,070): works with any 1-mana
  creature or artifact; costs 4 mana plus equip {3}.
- Hullbreaker Horror + Sol Ring (popularity 377,071, mana value 8, needs a permanent castable for
  {C}).

**Wins on:** commander (Echo and Pike are both legendary and mono-blue; no piece of Basalt +
Gadgeteer or Bracers + Alchemist is); price ($0.79 for the two dedicated cards, against $8.41 and
$13.63); no artifacts (with Kozilek's Channeler or Omen Hawker); coloured mana from the creature
(Omen Hawker gives {U}; Basalt gives colourless only). It loses on pieces and on mana to assemble.

**Limits checked**

- Pike's ability says "other". The copy's source is Pike, so a copy can't untap Pike. That is why
  Pike activates once and Echo does the repeating.
- Pike's ruling: "those targets can be tapped or untapped."
- The copy needs two different targets.
- All three pieces have {T} costs or abilities, so none can have entered this turn.
- Echo has no rulings.

**Alternatives** (all uncatalogued, all need more per pass): Gogo, Master of Mimicry (X=1, {2}) needs
a creature tapping for 3+; Adric, Mathematical Genius ({2}{U}) needs one tapping for 4+ including
{U}.

**Commander candidates:** Echo or Pike. A mono-blue deck copying creature abilities, with mana
creatures and {T}-ability creatures. **Confidence:** high on the rules, medium-high on novelty.
**Bracket:** 3. No Game Changers.

## 2. Echo, Perceptive Prodigy + The Fifth Doctor + any creature with a mana ability

**Pieces**

- Echo, Perceptive Prodigy: $0.20.
- The Fifth Doctor: {2}{W}{U}, $0.29.
- A mana creature in WU or colourless, e.g. Silver Myr ({2}, "{T}: Add {U}", $0.61) or Ornithopter
  of Paradise ({2}, any colour, $0.57).
- Colour identity WU. Total mana value 9 with Silver Myr. Price $1.10. Spellbook counts: Echo 0, The
  Fifth Doctor 2.

**Text.** The Fifth Doctor: "Peaceful Coexistence — At the beginning of your end step, put a +1/+1
counter on each creature you control that didn't attack or enter this turn. Untap those
creatures."

**Start.** It is your end step. Echo and the mana creature didn't attack and didn't enter this turn.

| Step | Action | Pool |
|---|---|---|
| 1 | The Doctor's trigger goes on the stack. Tap Silver Myr. | 1 |
| 2 | Echo: pay {1}, tap it, copy the trigger (it has no targets). | 0 |
| 3 | The copy resolves: a +1/+1 counter on each creature that didn't attack or enter (Echo, Myr, the Doctor, others), then untap them. | 0 |
| 4 | Repeat. | 0 |

Each pass nets 0 mana and +1 counter on each such creature. With creatures making 2+ mana in total,
each pass also nets +1 mana.

**Produces.** Infinite +1/+1 counters on creatures that didn't attack or enter, infinite untaps of
them, and infinite mana if they make 2+. Optional.

**Outlet.** Walking Ballista gets a counter every pass: infinite damage. Or Prodigal Sorcerer,
untapped every pass.

**Novelty: variant.** Echo swaps in for a dearer copier in two known combos: Adric + The Fifth
Doctor (5904-6078, popularity 3,402; prerequisite "creatures that together can tap for at least
{2}{U}") and Gogo + The Fifth Doctor (6078-6657, popularity 232; needs {2}). `card:"The Fifth
Doctor"` returns only those two. A web search found edh.wiki's Fifth Doctor/Adric page listing Echo
in about 50% of those decks at +49% synergy, so players likely run this already. It is still
missing from Spellbook.

**Competes with and wins on:** against Adric + Fifth Doctor, it breaks even at {1} instead of
{2}{U}, so one 1-mana dork does it, and it is cheaper; Adric wins on mana value. Against Gogo +
Fifth Doctor, it wins on running cost and price ($0.20 against $3.24); Gogo is more useful alone.
Other WU infinite-counter combos are three cards, e.g. Steel Overseer + Crystalline Crawler + Freed
from the Real (U, popularity 6,314).

**Limits checked:** end step only; the mana creatures and Echo must not have attacked or entered
this turn, and Echo has the {T} cost; copies resolve first, and the original stays on the stack.

**Same loop with other creature triggers that untap everything** (all uncatalogued with Echo):

| Partner | Count | Identity with Echo | Difference |
|---|---|---|---|
| Lulu, Loyal Hollyphant | 0 | WU | End step, "if a permanent you controlled left the battlefield this turn". Counters and untaps tapped creatures, attackers included. |
| Veteran Beastrider | 0 | GWU | "At the beginning of your end step, untap each creature you control." No counters, no attack restriction. |
| Copperhorn Scout | 0 | GU | "Whenever this creature attacks, untap each other creature you control." Mana value 1; the mana comes in combat. Intruder Alarm + Shrieking Drake (U, popularity 6,824) beats it except on price ($0.53 against $6.35). |

**Commander candidates:** The Fifth Doctor (WU), in a creatures-that-stay-home deck where the end
step grows the board. **Confidence:** high on the rules; a variant, probably known to players.
**Bracket:** 3. No Game Changers.

## 3. Weaver of Harmony + Grim Reaper's Sprint + creatures making {G} plus one more mana

**Pieces**

- Weaver of Harmony: {1}{G}, Enchantment Creature, $2.18.
- Grim Reaper's Sprint: {4}{R}, Aura, $1.08.
- Creatures that together tap for at least two mana including {G}, e.g. Llanowar Elves ($0.36) +
  Fyndhorn Elves ($1.59).
- Colour identity RG. Mana value 7 for the two dedicated cards, or 4 when Sprint's morbid applies.
  Price $3.26 for the two cards, $5.21 with the Elves. Spellbook counts: Weaver 24, Sprint 0.

**Text**

- Weaver: "{G}, {T}: Copy target activated or triggered ability you control from an enchantment
  source. You may choose new targets for the copy."
- Sprint: "Morbid — This spell costs {3} less to cast if a creature died this turn. Enchant creature.
  When this Aura enters, untap each creature you control. If it's your main phase, there is an
  additional combat phase after this phase. Enchanted creature gets +2/+2 and has haste."

**Start.** It is your main phase, and the dorks have been in play since the turn began. Weaver can
have been cast this turn if Sprint enchants it, because haste lets it use {T}. So the whole combo
assembles in one turn.

| Step | Action | Pool |
|---|---|---|
| 1 | Cast Sprint on Weaver. Its trigger goes on the stack. | 0 |
| 2 | Tap both dorks. | GG |
| 3 | Weaver: pay {G}, tap it, copy the trigger. | G |
| 4 | The copy resolves: untap each creature you control. It is your main phase, so one additional combat phase follows this phase. | G |
| 5 | Repeat steps 2–4. | +G per pass |

Each pass gives +G and +1 combat phase. Let the original resolve last.

**Produces.** Infinite mana from your creatures in the main phase, so sorceries and creatures can be
cast; infinite untaps of creatures, so every {T} creature ability repeats; arbitrarily many extra
combat phases. All the untaps happen before those combats: creatures without vigilance attack once,
vigilance creatures attack in every combat, and "beginning of combat" triggers repeat. Optional.

**Outlet.** Comet Storm ({X}{R}{R}, instant, multikicker {1}) with RR from lands and X arbitrarily
large, or any creature with a {T} ability.

**Novelty: new.** Sprint's variantCount is 0. Weaver's 24 Spellbook combos (Virtue of Loyalty,
Intruder Alarm, Curse of Bounty, Awakening, Bear Umbra + Maze of Ith, the Sanctum, Freed, Pemmin's,
Honden and Go-Shintai lines) include no Sprint. A web search for Weaver with Grim Reaper's Sprint or
Aggravated Assault found nothing. Copying Sprint's trigger with Gogo ({2}, UR) or Adric ({2}{U}, UR)
is also uncatalogued. Strionic Resonator and Lithoform Engine fail because they are artifacts and
don't get untapped.

**Competing combos:** for RG infinite combat phases, Combat Celebrant + Helm of the Host (R,
popularity 27,140; mana value 7 plus equip {5}; it untaps every combat and makes tokens), The Reaver
Cleaver + Aggravated Assault (R, popularity 49,675) and Aggravated Assault + Old Gnawbone (RG,
popularity 25,179), both of which need combat damage to connect. For RG infinite creature mana,
Staff of Domination + Priest of Titania (G, popularity 38,606).

**Wins on:** mana to assemble (7, or 4 with morbid, in one turn, against 12 over two turns for
Celebrant + Helm); no combat damage needed, unlike the Aggravated Assault lines; mana arrives in the
main phase, where Celebrant + Helm's arrives in combat; price (Aggravated Assault is $36.45). It loses
on reuse (each run needs a new Sprint), and its extra combats don't untap anything.

**Limits checked:** Sprint ruling: if the creature it would enchant is an illegal target as it
resolves, "its triggered ability won't trigger". "If it's your main phase" is checked as each copy
resolves. Sprint is an enchantment source, so Weaver's restriction is met.

**Reusable alternative: Weaver + Aggravated Assault (24/264), also uncatalogued.** Activate
Aggravated Assault ({3}{R}{R}) once, then copy it with Weaver for {G} a copy; "Activate only as a
sorcery" binds only the activation. Each copy untaps all creatures and adds a combat phase followed
by a main phase. It works every turn, but Aggravated Assault is in 264 combos and costs $36.45.

**Commander candidates:** Anzrag, the Quake-Mole (RG; "Whenever Anzrag becomes blocked, untap each
creature you control. After this phase, there is an additional combat phase."), in a Gruul
extra-combat creature deck. **Confidence:** high on rules and novelty. **Bracket:** 3. No Game
Changers.

## 4. Weaver of Harmony + Unstoppable Plan + nonland permanents making {G} plus one more mana

**Pieces:** Weaver of Harmony ($2.18); Unstoppable Plan ({2}{U}, $2.30); nonland mana sources, e.g.
Sol Ring ($1.15) + Llanowar Elves ($0.36). Colour identity GU. Mana value 5 for the two dedicated
cards, 7 with Sol Ring and Elves. Price $4.48, or $5.99 with them. Spellbook counts: Weaver 24, Plan
5.

**Text.** Plan: "At the beginning of your end step, untap all nonland permanents you control."

**Start.** It is your end step. Weaver has been in play since the turn began.

| Step | Action | Pool |
|---|---|---|
| 1 | Plan's trigger goes on the stack. Tap Sol Ring and the Elves. | CCG |
| 2 | Weaver: pay {G}, tap it, copy the trigger. | CC |
| 3 | The copy resolves and untaps all nonland permanents. | CC |
| 4 | Repeat. | +2 per pass |

With a single green dork the loop breaks even, giving infinite untaps of nonland permanents, so any
{T} permanent can be the outlet.

**Produces.** Infinite mana from nonland permanents at end step and infinite untaps. Optional.

**Novelty: variant.** Weaver is a lookalike copier in Strionic Resonator + Unstoppable Plan
(2751-6286, popularity 2,989), Gogo + Plan (6286-6657, popularity 4,614) and Lithoform Engine + Plan
(3094-6286, popularity 2,532). `card:"Weaver of Harmony" card:"Unstoppable Plan"` returned 0, and a
web search found nothing.

**Competes with and wins on:** against Strionic + Plan (U, same mana value 5), Strionic's {2} needs 2
mana a pass to break even and 3 to gain; Weaver breaks even at {G} and gains at 2, costs $2.18
against $7.10, and isn't an artifact. Against Weaver + Curse of Bounty (G, popularity 333), no attack
is needed, and it doesn't depend on an opponent staying in the game. It loses on colours (GU against
U or G) and on Weaver's summoning sickness.

**Commander candidates:** The Thirteenth Doctor (GU; "At the beginning of your end step, untap each
creature you control with a counter on it."), in a Simic end-step untap deck. **Confidence:** high;
a variant. **Bracket:** 3. No Game Changers.

## 5. Echo, Perceptive Prodigy + Nimbleclaw Adept + a permanent that taps for 2+ mana

**Pieces:** Echo ($0.20); Nimbleclaw Adept ({3}{U}, $0.27); a permanent that taps for 2+ mana: Sol
Ring ($1.15), Lotus Field (land, three mana of one colour, $2.85), Gilded Lotus ($0.86), Palladium
Myr. Colour identity U. Total mana value 8 with Sol Ring ($1.62), or 7 with Lotus Field ($3.32).
Spellbook counts: Echo 0, Adept 41. All 41 are Isochron Scepter + blink + Anger lines and Ashaya +
Ruin Ghost lines. The third pieces count Sol Ring 141 and Lotus Field 130, but they only fill a slot
and do none of the loop's work.

**Text.** Adept: "Bigby's Hand — {T}: Untap two other target permanents. Activate only as a sorcery
and only once each turn."

**Start.** It is your main phase with an empty stack. Echo and Adept have been in play since the turn
began, and Sol Ring is untapped.

| Step | Action | Pool |
|---|---|---|
| 1 | Tap Sol Ring. | 2 |
| 2 | Activate Adept (tap it), targeting Echo and Sol Ring. | 2 |
| 3 | Echo: pay {1}, copy Adept's ability with new targets Echo and Sol Ring. | 1 |
| 4 | The copy resolves and untaps Echo and Sol Ring. | 1 |
| 5 | Tap Sol Ring (3). Echo pays {1} and copies again (2). The copy resolves. | 2 |

Repeat for +1 a pass, or +2 blue a pass with Lotus Field.

**Why it works.** A copy isn't activated, so "only as a sorcery and only once each turn" doesn't
apply to Echo's copies.

**Produces.** Infinite mana of the source's colours, in the main phase, and infinite untaps of the
chosen permanent. Optional.

**Outlet.** With mana banked, retarget each copy to Echo plus a {T} creature, e.g. Prodigal
Sorcerer, for infinite damage. With Lotus Field or Gilded Lotus, Blue Sun's Zenith.

**Novelty: new.** `card:"Nimbleclaw Adept"` shows no copier among its 41 combos. Echo's variantCount
is 0. A web search on Nimbleclaw Adept with Echo, Lithoform or Gogo found nothing. EDHREC's Echo
commander page doesn't list Adept.

**Competing combos:** Basalt Monolith + Forensic Gadgeteer (U, popularity 27,107, mana value 6,
instant speed); Hullbreaker Horror + Sol Ring; for coloured mana, Dramatic Reversal + Lithoform
Engine (U, popularity 5,004).

**Wins on:** commander (Echo); price ($0.47 for the two dedicated cards); a staple third piece (Sol
Ring is in most decks already); a land-only build (Lotus Field: no artifact, coloured mana). It loses
on timing (sorcery speed, once a turn) and on piece count.

**Limits checked:** Adept and Echo both tap, so neither can have entered this turn. The copy needs two
different targets. "Other" excludes Adept, not Echo. When Adept's original finally resolves, it
untaps its targets once more.

**Alternatives** (also uncatalogued): Gogo (X=1, {2}) or Lithoform Engine ({2}) with a permanent
tapping for 3 (Gilded Lotus, Lotus Field). Adric ({2}{U}) needs one tapping for 4+ including {U}.

**Commander candidates:** Echo, in a mono-blue deck that copies creature abilities. Gogo also fits.
**Confidence:** high on the rules and on novelty. **Bracket:** 3. No Game Changers.

## Near misses

Each says what is missing.

- **Echo + Karlach, Fury of Avernus (0/0) or Scourge of the Throne (0/20).** Copying "untap all
  attacking creatures… additional combat phase" gives infinite mana from attacking creatures and
  arbitrarily many combats. Missing: those combats get no further untaps, so only vigilance
  creatures keep attacking. Karlach shares a deck with Echo only through a blue Background.
- **Echo + Ioreth of the Healing House (0/197).** "{T}: Untap two other target legendary
  creatures." Missing: a legendary creature that taps for 2+. Ioreth is also generic.
- **Echo or Gogo + Xolatoyac, the Smiling Flood or The Thirteenth Doctor.** (Closed in round 8,
  `copier-gaps/`: the counter on the copier is setup, as in Spellbook's Gogo + Thirteenth Doctor.) Both untap "each
  permanent with a counter". Missing: a creature copier that keeps a counter on itself. Gogo +
  Thirteenth Doctor is known.
- **Weaver + Faces of the Past (24/99).** It untaps creatures that share a type with a dying
  creature. Weaver is a Snake Druid, so this needs Druid mana creatures and a Druid dying, and it is
  one shot per death.
- **Weaver + Jeskai Ascendancy or All-Out Assault.** Four colours. All-Out Assault's untap is a
  delayed trigger on the next attack.
- **Echo + Village Bell-Ringer (0/68).** It works, but Gilraen + Bell-Ringer (W, popularity 5,956)
  is reusable in fewer colours. Echo only saves one mana a pass.
- **Unbound Flourishing (2) + Magus of the Candelabra.** Needs an untapper: Freed from the Real
  (899) or Hapatra (1; nets X−3 and needs eight lands). Ashaya + Magus + Unbound is a variant of
  Ashaya + Magus + Illusionist's Bracers.
- **Kurkesh + Candelabra of Tawnos + Voltaic Key.** Nets X−3, but Candelabra is in 182 combos, and
  Rings of Brighthearth + Key + Candelabra + High Tide is known.
- **Berta + Unbound Flourishing + Freed.** Breaks even: infinite Fractal tokens and ETBs, but no
  mana. Berta is in 232 combos.
- **Ertha Jo + Pike + Kiora's Follower + a dork.** Works, but it is four cards.
- **Echo + Raph & Leo.** Infinite combats, but only Echo (power 1, vigilance) keeps attacking.

## Five best

1. **Echo + Fleet Captain Christopher Pike + a creature tapping for 2+** (U, 0/0, new). Instant-speed
   infinite mana in mono-blue, with either piece as commander. Competes with Basalt Monolith +
   Forensic Gadgeteer; wins on commander, price and an artifact-free build.
2. **Echo + The Fifth Doctor + any mana creature** (WU, 0/2, variant of Adric + Fifth Doctor). Breaks
   even at {1}, so one dork gives infinite counters. Wins on running cost and price; probably known
   to Fifth Doctor players.
3. **Weaver of Harmony + Grim Reaper's Sprint + {G} plus one more from creatures** (RG, 24/0, new).
   Main-phase infinite mana plus extra combats, cast all in one turn. Competes with Combat Celebrant
   + Helm of the Host; wins on mana to assemble and on mana arriving in the main phase.
4. **Weaver of Harmony + Unstoppable Plan** (GU, 24/5, variant of Strionic Resonator + Plan). One
   mana less per pass, cheaper, no artifact. Also a sidegrade to Weaver + Curse of Bounty, because it
   needs no attack.
5. **Echo + Nimbleclaw Adept + Sol Ring or Lotus Field** (U, 0/41, new). Copies ignore Adept's
   once-a-turn, sorcery-speed limit. Competes with Basalt + Gadgeteer; wins on commander, price and a
   land-only build.

Sources: edh.wiki Fifth Doctor/Adric page
(https://edh.wiki/commanders/the-fifth-doctor-adric-mathematical-genius/tap-untap/); EDHREC Echo
commander page (https://edhrec.com/commanders/echo-perceptive-prodigy); WotC bracket updates of 21
October 2025 and 9 February 2026; Draftsim bracket summary
(https://draftsim.com/mtg-commander-power-bracket/).
