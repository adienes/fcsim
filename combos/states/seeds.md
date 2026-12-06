# Seeds tried: permanents with internal states (round 4)

Session 2026-12-06. The seed is permanents with internal states and the cards that move them between
states. A loop closes when one state change pays for the next.

## Method

Scripts are in `combos/states/scripts/`: `states.py` tags each mechanic's cards by role (has the
state, changes it, or triggers on it); `grep_text.py` is a regex search over card text, sorted by
EDHREC rank; `show.py` shows a card with rulings from `data/scryfall/rulings.jsonl.gz`; `cards.py`,
`sb.py` and `counts.py` are copied from `break-even/`. Spellbook was queried one request at a time,
3 seconds apart, and never returned HTTP 429.

## Counts (Commander-legal cards: has / changes on demand / triggers on change)

The "changes" column is a regex count and over-counts. Few changes are repeatable on demand.

| Mechanic | Has | Changes | Triggers | Repeatable state change? |
| --- | --- | --- | --- | --- |
| Transform (388 transform layouts) | 460 | 205 | 64 | Mostly once a turn or needs untaps; external transformers are one-shots or Incubator-only |
| Day/night | 50 | 47 | 10 | One toggle on demand: The Celestus ({3},{T}, sorcery) |
| Saga / lore | 237 | 347 | 254 | Yes: read ahead (Barbara Wright is the only source), proliferate, Dathon's {2}, and the back faces of transforming legends |
| Class | 34 | 12 | 13 | Levels cost mana at sorcery speed; nothing outside changes them |
| Room | 28 | 151 | 25 | Unlocking is a sorcery-speed special action; Marina Vendrell lines are known |
| Case | 13 | 20 | 18 | Static once solved |
| Leveler | 25 | 28 | 0 | Static, no triggers |
| Station / Spacecraft | 66 | 204 | 47 | The Eternity Elevator + untapper is the generic template |
| Dungeon / initiative | 68 | 61 | 22 | Rooms give at most about one Treasure a run; Acererak covered (150) |
| Monarch | 63 | 61 | 4 | Not repeatable |
| The Ring | 54 | 54 | 8 | Generic |
| Face-down / morph | 295 | 339 | 132 | Face-down creatures have no abilities; only Pine Walker untaps |
| Monstrous | 37 | 41 | 37 | Once per object |
| Flip | 19 | 8 | 0 | One-way |
| Speed | 41 | 0 | 0 | Once a turn |
| Battle | 36 | 2 | 360 | One-shot |
| Crewed / saddled | 182 | 218 | 10 | Tap-generic |
| Phasing | 285 | 72 | 7 | Phases in only at the untap step |

Went deep on: Sagas with read ahead and lore adders; legends that transform into Sagas (Terra,
Clive, Urabrask); Rooms (Marina Vendrell); day/night (The Celestus); dungeons and initiative; 153
cards printed in 2026 with state words, including about 39 new Sagas and Dathon, His Heart Open.

## Live

- **Transform-to-Saga legend + read ahead + a second chapter trigger.** Finding 1 (Clive + Barbara +
  Evangel). Terra's colour identity is WUBRG because its back face adds all five colours, so every
  Terra combo is five-colour only and smaller-colour versions of the pattern are open. Next search:
  any other legend whose back-face Saga makes mana and returns itself; Clive and Urabrask are the
  ones found.

## Dead ends

- **Transform.** No repeatable outside transformer: Progenitor Exarch and Elvish Vatkeeper only
  transform Incubators; Moonmist and Waxing Moon are one-shots; DFCs that flip back and forth do so
  once a turn (upkeep, or the first main phase for the Lorwyn Eclipsed legends), or need untaps
  (Mysterious Tome, Civilized Scholar).
- **Day/night.** The Celestus + Component Collector: −2 a pass (near miss).
- **Classes, Cases, levelers.** Static once reached. Class levels are sorcery-speed mana sinks; Monk
  Class has 0 combos but no loop.
- **Monstrosity.** Once per object, and costly.
- **Face-down.** Shorecrasher Elemental and Wall of Deceit make face-down enters triggers, but no
  payoff turns them into mana. Pine Walker untaps but needs a morph cost every time.
- **Dungeons.** Immovable Rod ventures each time it untaps (near miss). Hama Pashar doubles room
  triggers, but no dungeon nets mana. The Baldur's Gate Wilderness dungeon isn't Commander-legal.
- **Initiative.** White Plume Adventurer (22) and the like are blink-generic.
- **Monarch.** Four triggers, none repeatable.
- **The Ring.** Generic.
- **Speed.** Once a turn.
- **Battles.** One-shot.
- **Exhaust.** Loot + Deadeye only breaks even, and it belongs to the blink seed.
- **Phasing.** Phases in only at the untap step.
- **Single Sagas:** Summon: G.F. Ifrit (chapters III and IV add only {R}); Tom Bombadil's Saga chain
  triggers once a turn; Storyweave is a one-shot; Balance of Terror's blink returns at the end step;
  Heaven Sent + Dathon is finite without Widespread Thieving, which is already known.
- **Dathon, His Heart Open** (2026-11-13, 0 combos). {2} per lore counter, at sorcery speed. Only
  Ifrit pays 4 per chapter, and with Barbara or Evangel the loop breaks even.
- **Urabrask // The Great Work + Barbara.** Needs a lore adder each pass. With Dathon it breaks even.
  Evangel doesn't work, because The Great Work isn't a creature.

## Already in Spellbook (don't re-search)

- **Terra, Magical Adept + Barbara Wright + a haste enabler** (Anger, Temur Ascendancy, Rising of the
  Day, Concordant Crossroads, Thousand-Year Elixir). Example 1305-4068-6575.
- **Other Terra lines:** Terra + Estrid's Invocation; Terra + Summon: Esper Valigarmanda + Clash of the
  Eikons; Terra + a copy effect (Apprentice's Folly, Yenna, Spark Double, Mirrormade, Copy
  Enchantment, Mirror Room); Terra + Resourceful Defense + haste; Terra + Mesmerizing Dose or The
  First Tyrannic War + haste; Terra + Doubling Season or Innkeeper's Talent, and the Vorinclex,
  Lae'zel, Pir and Winding Constrictor lines.
- **Summon: Esper Valigarmanda lines:** + Replenish + Resourceful Defense + a Saga with read ahead;
  + Clockspinning + Magnus the Red or Mizzix + Mycosynth Lattice or Chromatic Orrery.
- **Barbara Wright lines:** + The Legend of Kuruk + a blinker (Mind Stone, Brago, Conjurer's Closet,
  Deadeye, Soulherder, Eldrazi Displacer) for extra turns; + Three Blind Mice + Yenna, Calix or
  Anikthea; + Myojin + Summon: Knights of Round; + Heaven Sent + Widespread Thieving.
- **Satsuki lines:** + There and Back Again + Hex Parasite + an untapper (Freed from the Real, Staff,
  Pemmin's, Umbral Mantle); Rydia + There and Back Again + Barbara + Hex Parasite.
- **Marina Vendrell lines:** + Ghostly Dancers or Unholy Annex + Intruder Alarm + untappers; + Mirror
  Room + Kiora's Follower or Kelpie Guide + Thousand-Year Elixir; + Spiked Corridor + Phyrexian Altar.
- **Templates seen:** "Nonlegendary Saga", "Saga with Read Ahead", "Haste Enabler", "Room
  Enchantment".

## Leads for other seeds (not chased)

- Annie Joins Up and Fractured Realm doubling chapter triggers → copied abilities.
- Alchemist's Talent as a Treasure doubler → token kinds.
- Exhaust + Deadeye → blink.
