# Seed: unusual trigger points (round 6, 2026-12-06)

**Seed.** Older cards whose loop-relevant effect (untap, copy, blink, return, mana, tokens) fires at an
unusual trigger point. Model: Infernal Captor's exploit trigger has Zealous Conscripts' untap-and-haste
effect, so a Splinter Twin or Kiki-Jiki token exploits itself and untaps the engine.

**Method**

1. Collected Spellbook features keyed on untap effects, with how many cards carry each: Creature with
   ETB: "Untap another creature" (18); Creature with "{T}: Untap a permanent" (23); Creature that can
   Sacrifice Itself (48); When a permanent LTB, untap a permanent (4); Creature with Notable Tap
   Trigger (14); Inspired / Untap Ability (7); Attack/Combat Damage Trigger: Untap (6); Whenever a
   permanent enters, untap (15); Whenever you cast a spell, untap this (3); Pay Mana: Untap a creature
   (13). The unusual trigger points carry almost none.
2. `triggers.py matrix` counted every triggered ability by trigger point and effect. Before 2025, an
   untap effect appears in about 50 abilities at unusual trigger points, against about 180 at the
   common ones; most of the 50 untap only the card itself.
3. `effect_twins.py` paired low-count cards with known pieces whose effect matches from another trigger
   point. Role-swaps' `lookalikes.py --known-from` was run against the pieces of Kiki-Jiki's and
   Splinter Twin's 966 variants (0-combo query side, pre-2025).
4. Regex sweeps: red creatures with untap effects; casualty; Aura and Equipment movers.
5. For each hit: text and rulings; Spellbook features and pairs; Twin's 132 and Kiki's 834 variants
   fetched whole (`sb.py all`) to compare partner lists; web search; `ci:` + `result:` dominance query.

**Scripts** (`combos/trigger-points/scripts/`): `triggers.py` (trigger-point and effect classifier,
modes `matrix` and `list TRIGGER [EFFECT]`); `effect_twins.py` (same effect, different trigger point);
`sb.py` (role-swaps' cached client, 3 s apart, 60 s on 429, plus `all '<query>'` to page through every
variant). Counts come from role-swaps' `sb_allcards.py` output; re-run it if the scratch copy is gone.

**Key lessons**

1. A trigger point is rarely where Spellbook is thin; tagging and per-engine lists are. Spellbook pairs
   Kiki-Jiki with all seven "{T}: untap" creatures and Splinter Twin with none. Compare engines'
   partner lists before searching for new partners.
2. Each Twin or Kiki token is a new object, so "once each turn" on the copied creature doesn't stop the
   loop (Nanoform Sentinel). The same limit on the original or on a static source does (Interface Ace,
   Captain America).
3. Most untap effects at unusual trigger points untap only the card itself: Deep-Slumber Titan,
   Dormant Gomazoa, Liege of the Axe, Tiger-Seal, Prize Pig, Anje Falkenrath.
4. A steal-untap-haste effect closes a copy loop only if it can target your own creature.
   Opponent-only: Conquering Manticore, Sauron the Lidless Eye, Enthralling Victor, Smelt-Ward
   Gatekeepers, Act of Aggression. Kicked ETBs don't fire on token copies (Keldon Overseer). Twin and
   Kiki can't copy artifacts (Eriette's Tempting Apple).
5. Face-up triggers need a free face-down engine. Yedora is the only one, and it pays one {G} a pass;
   face-up untappers there break even (Jeering Instigator, Unyielding Gatekeeper) or are listed
   (Rattleclaw Mystic, Coral Trickster, Granite Witness).
6. Exploit creatures without Spellbook's "Creature that can Sacrifice Itself" tag (Infernal Captor,
   Rakshasa Gravecaller and other 0-combo exploit creatures) miss every template variant built on it.
7. Twin + Goblin Sharpshooter and Twin + Marvin, Murderous Mimic already give instant-speed deaths in
   mono-R; check both before claiming a death-trigger edge for a Twin line.

**Next searches**

- Submit to Spellbook: Twin + the seven "{T}: untap" creatures; Twin and Kiki + Reptilian Recruiter;
  Twin or Kiki + Infernal Captor; the "Creature that can Sacrifice Itself" tag for the untagged exploit
  creatures.
- Compare other copy engines' partner lists the same way (Helm of the Host, Mirror March, Reflection of
  Kiki-Jiki, Saheeli).
- Verrak, Warped Sengir (BW, 0 combos) copies any non-mana ability paid for with life: a search for
  life-cost activated abilities.

**Dead ends and why**

- Riptide Chronologist, Smelt-Ward Ignus: the self-sacrifice untap costs mana every pass.
- Chained Brute: costs mana; your turn only.
- Akroan Conscriptor: heroic needs a spell each pass.
- Stonybrook Angler, Puppeteer, Puppet Strings: the untap costs mana.
- Tenth District Veteran, Inverted Iceberg, Ghostly Touch, Tidal Force: attack or upkeep triggers.
- Interface Ace, Captain America: once per creature each turn, on the original.
- Sneaky Snacker, Homunculus Horde, Mindlink Mech, Whiskervale Forerunner, Bill Potts, Riveteers
  Ascendancy: once each turn.
- Afterburner Expert: exhaust works once per object.
- Mistmeadow Vanisher, Astral Drift, Astral Slide: the blink returns at the end step.
- Mirozel, Petrahydrox: bounce only themselves.
- Valiant cards: none untap.
- Branch of Vitu-Ghazi: net −1 mana.
- Shorecrasher Elemental: returns face down with no abilities. Wall of Deceit: {3} to turn face down.
- Copy Catchers: costs mana. Splitting Slime: monstrosity costs {4}{G}{G}.
- Pine Walker, Essence of Antiquity: face-up only, no free face-down engine.
- Watchful Radstag, Telekinetic Bonds, Rattleclaw Mystic, Coral Trickster, Granite Witness: loops
  already listed.
- Oblivion Ring-style LTB creatures (Slithery Stalker, Wormfang Crab, Faceless Devourer, Petradon, Wall
  of Nets): Spellbook's Banisher feature covers them.
- Arni, Humble Scribe: nontoken only.
- Malik, Grim Manipulator: opponents run out of creatures.
- Baloth Prime, Tiger-Seal, Dormant Gomazoa, Deep-Slumber Titan, Liege of the Axe, Prize Pig: untap
  only themselves.
- Thorn Lieutenant, Silverfur Partisan, Swarm Shambler, MACO Strike Team: trigger only on an
  opponent's targeting or on instants and sorceries.
- Casualty: on spells only (plus Ob Nixilis, the Adversary).
