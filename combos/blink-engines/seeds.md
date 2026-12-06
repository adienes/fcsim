# Blink engines, round 2: seed log (2026-12-06)

The scripts are in `combos/blink-engines/scripts/`:

- `engines.py` tags "whenever <repeatable action> ... <blink / untap / becomes prepared>" engines
  and flags those with a turn limit; it found 192 engine cards. It also sorts cards whose resource
  refreshes when they enter.
- `cards.py` greps the card data by regex.
- `sb.py` is a cached Spellbook client that waits 3 s between requests. Its cache was kept in the
  session scratchpad, not the repo.

Spellbook coverage was read in full:

- Displacer Kitten: 1909 variants.
- Flickering Hound: 685 variants. Only the Spell Queller, Kwia, Lurrus, Rescue Girl and Guile
  families. Round 1's Hound + Shrieking Drake + Peregrine Drake is still absent.
- Smothering Tithe: 146 variants.

## Engines tried

- **Displacer Kitten.** Productive; all five findings use it.
  - Teferi, Tezzeret and Tamiyo planeswalker lines are known.
  - Great Whale, Palinchron and Peregrine Drake with self-returning Auras are known.
  - Kitten + Storm-Kiln Artist + Skycoach Conductor is known and breaks even.
- **Flickering Hound** (whenever you cast a creature spell; blinks another creature; it is white):
  - Workhorse and Ancestral Statue: break even.
  - Cavern Harpy, Horned Kavu, Lava Zombie, Priest of Gix and Priest of Urabrask: wrong colours for
    a white engine.
  - Mono-W: no white or colourless creature that adds mana on entering was found.
  - Arcade Gannon + Ballista: a lookalike of Lurrus + Hound + Ballista.
  - Dead end.
- **Kess:** exiles the spell it casts. Dead.
- **Overflow Submatrix, Rivaz:** finality counters or exile on death. Dead.
- **The Eighth Doctor, Serra Paragon:** exile clauses break the recast. Dead.
- **Edgar, Master Machinist + Kitten + Lotus Petal:** dead, because Edgar makes the artifact enter
  tapped. Spellbook lists it as infinite coloured mana, which looks like a Spellbook error. Noted
  only.
- **Victor Timely, Wily Tycoon:** needs two artifacts, because its return can't target the spell on
  the stack. Four cards. Near miss.
- **The Mirari Conjecture:** same stack-targeting problem. Dead.
- **Founding the Third Path:** consumes your hand. Dead.
- **Ashiok:** exiles a card from your hand each time. Dead.
- **Dyfed; Chandra, Chill of Compliance:** need a repeatable spell from somewhere else. Dead.
- **Molten Tide, Pyre Rhymer:** scale but stay finite; known with Biblioplex Tomekeeper.
- **Gandalf the Grey:** its "hasn't been chosen" modes reset on a blink. With Kitten + Skycoach
  Conductor it breaks even; with Storm-Kiln Artist (4 cards) it gives infinite mana or damage, but
  is beaten by Niv-Mizzet, Parun + Curiosity. Near miss. Spellbook has 0 Gandalf the Grey variants.
- **Merrow Reejerey:** known Shrieking Drake template. Not pursued.
- **Chakram Retriever:** 88 Spellbook variants under its own template. Not pursued.
- **Untap on drawing:** Tiger-Seal and Rom and Leeta trigger only on the "second card each turn",
  once a turn. Dead.

## Permanents whose resource refreshes on entering

- **Enters prepared:**
  - Emeritus of Ideation: finding 1.
  - Emeritus of Abundance: finding 4. With Lotus Petal it loses 1 mana a pass.
  - Blazing Firesinger, Goblin Glasswright: known with Kitten.
  - Fatehold Chronologist, Semester Foreseer: Peer Review costs 3 a pass, and the closers are the
    known Intruder Alarm template. Dead.
  - Adventurous Eater (Have a Bite: a +1/+1 counter and 1 life): Basking Broodscale breaks even;
    Axgard Artisan is once each turn; Famished Paladin and Lurking Roper only untap themselves.
    Dead.
  - Maelstrom Artisan: its spell makes no resource. Dead.
  - Sanar, Unfinished Genius: its prepare spell costs 5, and its Treasure ability needs {T}. Dead.
- **Enters and makes Treasures:**
  - Heroes for Hire: finding 2.
  - Rain of Riches, Stimulus Package: two Treasures, so they break even with a 2-mana Aura loop.
  - Treasure Sagas: one Treasure each. Dead.
- **Enters and adds mana:** Priest of Urabrask (known with Crown of Flames); Priest of Gix (known
  with Lab Rats + Memory Crystal).
- **Enters and untaps lands:** Great Whale, Palinchron, Peregrine Drake (known). Treachery is a
  $45.48 lookalike of Peregrine Drake and is beaten.
- **Skypainter + Great Whale:** beaten by Kitten + Great Whale + Shimmering Wings.
- **Once-per-turn permissions a blink refreshes:**
  - Lurrus, Muldrotha: known.
  - Arcade Gannon: finding 3.
  - The Holodeck: finding 5.
  - Edgar: dead (see above).

## Effects that close the loop

- **Self-returning Auras** (Crown of Flames, Shimmering Wings, Whip Silk, Flickering Ward,
  Conviction, Ghitu Firebreathing, Mourning):
  - Spellbook pairs them with Kitten and Overlord of the Hauntwoods, Great Whale, Palinchron,
    Peregrine Drake, Intruder Alarm or Priest of Urabrask.
  - New partner: Heroes for Hire.
  - Auras that cost 2 to return (Hypervolt Grasp, Viscerid Armor, Agoraphobia) are too dear for a
    3-mana enters trigger.
- **Turning opponents' draws into mana:**
  - Smothering Tithe: finding 1.
  - Gleaming Splendor (second card each turn) and Tataru Taru (only once each turn; tapped
    Treasure): one-shots.
  - Troi, Winging It; Xyris; Zurzoth: make tokens, not mana. Dead.
- **Regrowth copy + Lion's Eye Diamond:** finding 4.

## Crossovers (not chased)

- Arcade Gannon as commander leaves Kitten + Lotus Petal as a two-card combo in the 99. This is the
  commanders agent's seed.
- Sai, Master Thopterist as a mono-U commander turns any Lotus Petal recast loop into infinite 1/1
  flying Thopters. Commanders agent's seed.
- The Holodeck's outside-the-game ruling might make some combos one card shorter in casual play.
  Unsettled rules question.
