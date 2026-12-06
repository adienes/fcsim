# Combo search: results

Searches run with `prompts/combo-discovery.md`. Each folder holds one search's findings, its log of
seeds tried (`seeds.md`) and its scripts. This page ranks the combos from all of them together. The
card data is from 2026-11-19, and the Spellbook checks were run on 2026-12-05 and 2026-12-06.

"Beaten outright" means a known combo with the same result, in the same colours or fewer, is at
least as good on every count. "Sidegrade" means it wins on at least one count that matters to some
deck; the count is named.

## Round 1 (seeds: new mechanics, rare counters, new cards)

### Sidegrades

| Combo | Colours | Status | Competes with | Wins on |
| --- | --- | --- | --- | --- |
| Displacer Kitten + Skycoach Conductor + Cloud of Faeries (or Peregrine Drake) | U | not in Spellbook | Ghostly Flicker + Archaeomancer + Peregrine Drake; Deadeye Navigator + Peregrine Drake | cheaper (9 mana value against 11), nothing held in hand, all creatures (creature tutors find it), and the deck's other Kitten + Conductor combos share two pieces |
| Rok-Tahk, Budding Scientist + Pili-Pala | G | variant (Careful Cultivation's role) | Selvala, Heart of the Wilds + Staff of Domination | one piece is the commander, so it is always available; the other costs 2 |
| Displacer Kitten + Elite Interceptor + Bloom Tender | WUG | not in Spellbook | Displacer Kitten + Teferi, Time Raveler + Mox Opal | draws cards as well as making mana, so it wins on its own with Thassa's Oracle; the draw is mandatory, so stop before the library runs out |

### Narrow sidegrades

- **Flickering Hound + Shrieking Drake + Peregrine Drake** (WU). Not in Spellbook, but MTGRocks
  described it in September 2026. It loses to the mono-blue Peregrine Drake lines on colours and
  pieces, and wins only on making unlimited creature casts, for decks with creature-cast payoffs.
- **Glamdring, Foe-hammer + Sprout Swarm, on a creature with power 4 or more** (GU). A variant of
  Witherbloom, the Balancer + Sprout Swarm. It loses to Earthcraft + Squirrel Nest on pieces, and
  wins on spell-cast triggers (storm, magecraft) at instant speed.
- **Spiritcall Enthusiast + Storm-Kiln Artist + Birgi, God of Storytelling** (RW, breaks even on
  mana). A variant of the Kykar version, without blue.

### Beaten outright or low value

- **Foreboding Statue + Freed from the Real + All Will Be One** (UR, 3 cards). Beaten by All Will
  Be One + The Red Terror (R, 2 cards, the most popular All Will Be One combo).
- **Displacer Kitten + Molten-Core Maestro + Strife Scholar** (UR). Needs the Maestro grown to
  power 5 and 6 mana to start; two-card Izzet mana combos such as Hullbreaker Horror + Mox Amber
  need no setup.
- **Displacer Kitten + Emergency Phytomedic + Berta, Wise Extrapolator** (WUG, breaks even). The
  known version with Crystalline Crawler has the same colours, and Berta can't be the commander.
- **Noggle Robber + Nim Deathmantle + Ashnod's Altar** (RG, breaks even). A variant of a combo
  almost nobody plays (Aerid Konstrari's, popularity 65), and it needs a fourth card to win.

## Round 2 (seeds: colour gaps, blink engines; commanders still running)

### Sidegrades

| Combo | Colours | Status | Competes with | Wins on |
| --- | --- | --- | --- | --- |
| Displacer Kitten + Emeritus of Ideation + Smothering Tithe | WU | not in Spellbook | Faerie Mastermind + Smothering Tithe + Mirrormade | works one on one, you never draw, and it wins by itself by decking each opponent three cards a pass, at instant speed; Tithe is a Game Changer, and the pieces total 13 mana value |
| Starving Revenant + Lich's Mastery | B | variant (the Horizon Chimera and Sheoldred + Lich's Mastery loop) | Sheoldred, the Apocalypse + Lich's Mastery; Peer into the Abyss + Alhammarret's Archive | about $1 against $83, and it drains an opponent of your choice for every card drawn; it needs eight permanent cards in your graveyard, and the loop is mandatory and empties your library |
| Displacer Kitten + Heroes for Hire + Crown of Flames | UR | variant (Priest of Urabrask's role) | Blazing Firesinger + Displacer Kitten | mana of any colour, and the spare Treasures dig through the whole library |
| Displacer Kitten + Arcade Gannon + Lotus Petal | WU | variant (Lurrus's role) | Displacer Kitten + Teferi, Time Raveler + Mox Amber | coloured mana without an $82 Mox Amber, and Arcade can be the commander |
| Displacer Kitten + Emeritus of Abundance + Lion's Eye Diamond | GU | variant (Tamiyo's role) | Tamiyo, Collector of Tales + Displacer Kitten + Lion's Eye Diamond | a spare blink each pass, so it also gives unlimited enter triggers of a permanent you choose |
| Displacer Kitten + The Holodeck + Lotus Petal | U | variant (Lurrus's role) | Hullbreaker Horror + Mox Amber | price and no legendary needed; possibly a two-card combo if The Holodeck's casual "outside the game" ruling holds in Commander (unsettled) |

### What the gap map showed

`colour-gaps/gap-map.md` lists Spellbook's best combo for each mono and two-colour identity and
four results. Colourless combos fill every cell, and seven of the eight thin cells are closed by
the colour pie itself: white can't turn lifegain into cards, black can't untap, red only draws by
rummaging, and blue and green have no card that drains each opponent. The eighth, black card draw,
gave the combo above.

### What round 1 showed

- Spellbook keeps up with new sets: of about 70 candidates read closely, most were already listed.
- What it missed were loops where a new card's effect closes an older engine. A creature that
  "enters prepared", reset by Displacer Kitten, closed four of the five combos in that vein.
- A combo whose piece is a commander is a sidegrade by construction, which makes commanders with
  no Spellbook entries a good place to look.
