# Seeds tried: mechanics first printed in the last year

Seed: keywords that appear only on cards from the last year (Prepared, Power-up, Empower Jace,
Sneak, Blight, Strange new worlds, Teamwork, Vivid, Infusion, Repartee, Seek, Beam me up, Opus,
Recruit, Storied, Disappear, Increment). Scripts in `combos/new-mechanics/scripts/`:
`keyword_cards.py` (dump every Commander-legal card with a keyword), `rulings.py`,
`spellbook.py` (variants API), `sb_cards.py` (Spellbook's per-card variant count and features).

## What Spellbook already covers (read this first)

Spellbook is far faster than "new cards are thin" suggests. As of 2026-12-05 it lists combos for
Secrets of Strixhaven (April 2026), Reality Fracture (October 2026) and even Star Trek (November
2026) cards: Blazing Firesinger has ~90 variants, Codie has 4 (Codie + Storm-Kiln + Spiritcall,
Codie + Inspired Skypainter + untapper), Molten-Core Maestro 14 (Searing Touch, Fanning the Flames,
Reiterate, Kitten + Storm-Kiln + 5-mana prepare creature, Skypainter + mana filter), Berta 232,
Colossal Clone Master 54. Its generator works from tagged features (e.g. "Prepare Creature",
"Creature That Taps for 2+ Mana", "Instant / Sorcery that Blinks a Permanent"), so the gaps are
combinations of features nobody wrote a template for, not untagged sets.

Per-card variant counts checked (2026-12-05): Abigale 0, Hexhaven Dueling Arena 0, Jadzi 0,
Colorstorm Stallion 0, Tam 1, Goblin Glasswright 2, Kirol 3, Skycoach Waypoint 3, Elite
Interceptor 5, Pyre Rhymer 6, Emeritus of Conflict 6, Spiritcall Enthusiast 7, Pigment Wrangler 7,
Strife Scholar 11, Lluwen 16, Heartwood Crafter 18, Woodwork Prodigy 19, Pensive Professor 21,
Skycoach Conductor 22, Harmonized Trio 32, Topiary Lecturer 40, Biblioplex Tomekeeper 62.

The API rate-limits (HTTP 429) when three sessions query at once; the scripts back off.

## Keywords judged unlikely to loop (read, not chased)

- **Power-up** (37): "activate only once" is per object, and the cost drops by the mana cost if the
  creature entered this turn, so blink resets it. But no power-up makes mana, untaps or blinks.
  Kang the Conqueror's extra turn forbids power-up during that turn, so Kang + Hulk (costs {3}
  less) cannot chain turns. Dead end.
- **Teamwork** (17), **Recruit** (10), **Storied** (9), **Disappear** (9), **Infusion** (12):
  one-shot or once-per-turn effects (end step, ETB, first lifegain). Bifur (Dwarf triggers twice
  with an enduring story) is a doubler without a Dwarf loop to double.
- **Seek out** (Star Trek): "your second card each turn", once per turn. Chief Miles O'Brien and
  Reg Barclay have 0 Spellbook variants for that reason.
- **Beam me up**: casts from the graveyard and then exiles itself. One-shot.
- **Strange new worlds**: counts differently named lands; no loop resource.
- **Empower Jace** (35): loyalty abilities are once per turn per planeswalker; Jace's Machinations
  only changes timing.
- **Blight** (26): -1/-1 counters as a cost. Champion of the Weird (pay 1 life, blight 2:
  opponent blights 2; sorcery speed, no tap) + Auntie Ool (draw / drain 1 per counter event)
  repeats only while your creatures have toughness left. Needs a creature that absorbs unlimited
  -1/-1 counters; belongs to the counters seed, not chased.
- **Vivid** (14): Bloom Tender is the only engine, and it is an old card Spellbook knows well;
  used below as a mana creature.

## Keywords that loop, and what happened

- **Prepared** (72). The loop resource is "becomes prepared". Cheapest repeatable source is
  Displacer Kitten (blink on noncreature cast) on a creature that "enters prepared"; Spellbook has
  Kitten + Firesinger, Kitten + Glasswright, and Kitten + Maestro + Storm-Kiln + 5-mana prepare
  creature. Gaps found: Kitten + Maestro + Strife Scholar (no Storm-Kiln needed), Kitten + Elite
  Interceptor + mana creature, Kitten + Seed Suture/Have a Bite creature + Berta, and Kitten +
  Skycoach Conductor + an ETB land-untapper (Cloud of Faeries, Peregrine Drake). See findings.
  Spellbook's generator covers "Kitten + enters-prepared creature with a 1-mana spell + mana-on-
  cast" (Hallway Heckler + Birgi/Electro/Storm-Kiln, Pigment Wrangler + Birgi, Adventurous Eater +
  Storm-Kiln all listed); its gaps are prepare spells used for their *effect* as an engine
  (Rejoinder's untap, All Aboard's blink of a third creature) rather than for their cost.
  - Spiritcall Enthusiast (prepared when tokens enter) + Storm-Kiln (Treasure per cast): Scrollboost
    costs 2, one Treasure returns 1, so it needs Codie or Kykar (both known) — or Birgi/Electro
    (uncatalogued variant, findings #5).
  - Kitten + Hallway Heckler / Pigment Wrangler / Glasswright / Eater + mana-on-cast: all known.
  - Displacer Kitten is the only "blink on cast" card (search `o:/whenever you cast ...exile ...
    return/` finds it and Oji, which is once per turn).
  - Skycoach Conductor (All Aboard blinks a non-Pilot) + Biblioplex Tomekeeper (ETB: prepare a
    creature): loops for {U} each, but nothing in the pair makes blue mana. Four cards with Codie
    and a mana piece. Dropped.
  - Abigale (prepared on creature spell cast): Heroic Stanza is a sorcery, so it cannot re-prepare
    her; needs an outside creature-cast loop and only adds +1/+1 counters. Dropped.
  - Tam (landfall): Deep Sight costs {G}{U} and makes no land drop. Dropped.
  - Jadzi (enters prepared, Oracle's Gift {X}{X}{U}): needs blue each pass; with Kitten + Maestro
    it is the known Storm-Kiln template. Dropped.
  - Hexhaven Dueling Arena / Skycoach Waypoint: re-prepare needs the land untapped each pass.
- **Opus** (10). Molten-Core Maestro is heavily catalogued. Colorstorm Stallion (token copy of
  itself per 5-mana spell, 0 variants) doubles per spell but makes no mana: needs a repeatable
  5-mana spell and a token-to-mana card (Cryptolith Rite), and ~12 mana of start-up. Near miss.
- **Increment** (9). Berta (mana per counter event) and Topiary Lecturer are catalogued (232 and 40
  variants). Increment stops firing once power and toughness both reach the mana spent, so it
  cannot carry a loop of cheap spells.
- **Repartee** (12). Forum Necroscribe (reanimate on every creature-targeting instant/sorcery) is
  catalogued with Kirol + Composite Golem. Graduation Day turns a targeted spell into a second
  counter event on Berta (see the four-card note under the Berta finding).
