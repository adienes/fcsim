# Seeds tried: rare counter kinds

Session 2026-12-05. Seed: counter kinds that only a few cards put and use, joined through the
cards that work on counters of any kind (proliferate, move, double, remove as a cost, counter
triggers). Scripts in `combos/rare-counters/scripts/`.

## The count

`count_counters.py` tags each Commander-legal card as putting a kind (put / enters with / gets)
or using it (any other mention). Of about 400 kinds, most rare ones are self-contained: the one
card that puts the kind is the one card that uses it (hatchling, fungus, healing, wind, scream,
gold, eon, net, devotion, slime, omen, feather, luck, tide, dream, pressure, plague, stash, wish,
brick, growth, study all have put = use = "both"). Only a handful cross between cards: coin
(Athreos puts, Noble's Purse and Wishing Well use their own), hit, infection, corpse, bounty,
doom, blood, memory, void. So the joins that matter are rare-kind card + generic counter card,
not rare-kind card + rare-kind card. `dump_rare.py 10` prints all 336 cards with a kind used by
at most 10 cards; `remove_costs.py free` lists abilities whose whole cost is removing counters;
`generic_counters.py CLASS` lists the kind-agnostic pieces.

## Dead ends

- **Athreos, Shroud-Veiled (coin) + Denry Klin + free sac outlet.** Denry copies its coin counter
  onto each returning nontoken creature, so Athreos returns it again. Works, but Spellbook has it
  (251-1349-2034 and siblings). Athreos + Resourceful Defense is also listed (1349-2034-4153).
  Spellbook covers Athreos thoroughly: about 90 variants.
- **Myojin of Cryptic Dreams (indestructible) + any permanent spell with an ETB proliferate.**
  Copies resolve into tokens that proliferate the counter back, three for one. Known: Spellbook
  lists it with Bloom Hulk, Glistening Sphere, Pollenbright Druid, Huatli's Raptor, Kiora's
  Dambreaker, Gitaxian Anatomist, Proud Pack-Rhino, Gulping Scraptrap, Quarry Hauler, Maulfist
  Revolutionary, Dramatist's Puppet, Deepglow Skate, Throne of Geth and more.
- **Kate Stewart (time) + Soultether Golem.** Each creature entering puts a time counter on the
  Golem, each time counter makes Kate's Soldier, which enters. Two cards, mandatory. Known:
  Spellbook 5371-5372 (lists "Draw the game", since neither trigger is optional).
- **All Will Be One + anything that puts a counter when a source you control damages an
  opponent.** Found by `trigger_cycles.py` (two-card trigger cycles with a non-P/T counter link):
  Night Dealings (theft), Talon of Pain (charge), Quest for Pure Flame (quest), War Elemental
  (+1/+1). All four are in Spellbook (2390-3922, 426-2390, 2390-4522, 2390-3310). The rest of the
  165 two-card cycles it printed were one-shot plan-counter enchantments, once-per-turn triggers,
  combat-damage conditions All Will Be One cannot meet, or chains that do not close (Aragorn and
  Captain Marvel both put counters on others, never back on Aragorn).
- **Brad Boimler (new, 2026-11-13) as an any-kind Hardened Scales.** Already in Spellbook ~90
  variants, as a lookalike of Pir and Hardened Scales.
- **Gemstone Array, Iceberg, Pentad Prism, Rasputin Dreamweaver (free mana from counters) with
  doublers or Kilo.** Known (Pir + Doubling Season + Array/Iceberg, Kilo + Aura of Dominion +
  Array/Iceberg, Gilder Bairn + Iceberg + Cryptolith Rite). Rasputin Dreamweaver is a lookalike.
- **Magnanimous Magistrate (reprieve) + ETB-proliferate creature + doubler + sac outlet.** Known,
  about 30 variants (Pollenbright Druid, Huatli's Raptor, Martyr for the Cause with Doubling
  Season, Vorinclex, Pir, Deepglow Skate).
- **Myojin of Grim Betrayal / Blooming Dawn (indestructible).** Known with Pollenbright Druid,
  Blightbelly Rat, Core Prowler, Martyr for the Cause, Viral Drake.
- **Twitching Doll (nest) + Freed from the Real.** Known (4222-6037). Foreboding Statue (omen)
  + Freed from the Real + All Will Be One is a lookalike, not worth a finding.
- **Triad of Fates (fate) blink.** Known only with Skullbriar + Intruder Alarm (Skullbriar keeps
  the fate counter). Denry Klin holding a fate counter would replace Skullbriar but costs a fourth
  piece and a mana dork: a weak variant.
- **Myojin of Roaring Blades + Urban Daggertooth (+ Darksteel Plate).** A free loop, not in
  Spellbook, but it needs Daggertooth made indestructible, Myojin at two counters first (it enters
  with one only if cast from hand), and eight mana for Myojin: a lookalike of Daggertooth + Walking
  Ballista / Triskelion, not worth building.
- **Time counters (suspend, time travel, Kate Stewart).** The only "creature enters, put a time
  counter" card is Soultether Golem (known with Kate). Out of the Tombs (eon) is known, 16 Leveler
  variants.
- **Three-card trigger cycles** (`trigger_cycles3.py`, starting at an effect that names a rare
  kind): 1,615 cycles after dropping self-ETB and one-shot conditions, all through hub cards whose
  tagging is too generous (Aragorn, Captain Marvel, Kros, Stalwart Successor). None closed on
  reading: Kros + Temporal Distortion fails because a tapped creature cannot "become tapped" again.

Note for later sessions: Spellbook's /cards/ endpoint returns `variantCount` per card, a fast way
to see where it is thin, but it rate-limits (HTTP 429) after about 150 requests at 0.4 s spacing
and stays limited for several minutes. Of the 150 rare-counter cards counted before the limit,
about 120 had zero variants; nearly all are self-contained or one-shot.
