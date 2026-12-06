# Gap map: Commander Spellbook's best combos by colour identity and result

Fetched 2026-12-06 with `scripts/gap_map.py`. Each cell shows the most popular two-card combo
without a Game Changer whose identity isn't colourless. Where there is none, it shows the best combo
of any size. Brackets give the number of two-card combos without a Game Changer among those
fetched. The fetch was the top 25 by popularity per query, plus the top 50 two-card combos; for
pairs the count is capped by those limits. Prices are Spellbook's TCGplayer prices.

| Identity | mana | damage | tokens | draw |
| --- | --- | --- | --- | --- |
| W | Livio + Village Bell-Ringer (2 pc, $0.43) [3] | Heliod + Walking Ballista (2 pc, $26) [23] | Ondu Spiritdancer + Secret Arcade (2 pc, $10) [14] | none in colour; best: Sensei's Divining Top + Foundry Inspector + Mystic Forge (3 pc, $34) [1] |
| U | Hullbreaker Horror + Mox Amber (2 pc, $91) [13] | Aetherflux Reservoir + Cyberdrive Awakener (2 pc, $23) [11] | Astral Dragon + Machine God's Effigy (2 pc, $44) [25] | Teferi + The Chain Veil (2 pc, $20) [17] |
| B | Magus of the Coffers + Staff of Domination (2 pc, $13) [2] | Sanguine Bond + Exquisite Blood (2 pc, $46) [30] | Sedgemoor Witch + Chain of Smog (2 pc, $6) [7] | Peer into the Abyss + Alhammarret's Archive (2 pc, $13) [9] |
| R | The Reaver Cleaver + Aggravated Assault (2 pc, $46) [44] | All Will Be One + The Red Terror (2 pc, $16) [19] | Dualcaster Mage + Twinflame (2 pc, $4) [47] | Staff of Domination + Howlsquad Heavy (2 pc, $11) [4] |
| G | Staff of Domination + Priest of Titania (2 pc, $10) [86] | Walking Ballista + Heroic Feast (2 pc + a lifelink source, $5) [10] | Scurry Oak + Ivy Lane Denizen (2 pc, $2) [16] | Peregrin Took + Nuka-Cola Vending Machine (2 pc, $12) [31] |
| WU | Hullbreaker Horror + Mox Amber (2 pc, $91) [19] | Heliod + Walking Ballista (2 pc, $26) [32] | Ondu Spiritdancer + Secret Arcade (2 pc, $10) [43] | Teferi + The Chain Veil (2 pc, $20) [25] |
| UB | Hullbreaker Horror + Mox Amber (2 pc, $91) [16] | Sanguine Bond + Exquisite Blood (2 pc, $46) [36] | Sedgemoor Witch + Chain of Smog (2 pc, $6) [36] | Teferi + The Chain Veil (2 pc, $20) [32] |
| BR | The Reaver Cleaver + Aggravated Assault (2 pc, $46) [58] | Sanguine Bond + Exquisite Blood (2 pc, $46) [39] | Dualcaster Mage + Twinflame (2 pc, $4) [46] | Peer into the Abyss + Alhammarret's Archive (2 pc, $13) [12] |
| RG | The Reaver Cleaver + Aggravated Assault (2 pc, $46) [125] | All Will Be One + The Red Terror (2 pc, $16) [19] | Dualcaster Mage + Twinflame (2 pc, $4) [47] | Peregrin Took + Nuka-Cola Vending Machine (2 pc, $12) [38] |
| GW | Staff of Domination + Priest of Titania (2 pc, $10) [98] | Heliod + Walking Ballista (2 pc, $26) [29] | Scurry Oak + Ivy Lane Denizen (2 pc, $2) [38] | Peregrin Took + Nuka-Cola Vending Machine (2 pc, $12) [34] |
| WB | Magus of the Coffers + Staff of Domination (2 pc, $13) [5] | Sanguine Bond + Exquisite Blood (2 pc, $46) [48] | Ondu Spiritdancer + Secret Arcade (2 pc, $10) [20] | Peer into the Abyss + Alhammarret's Archive (2 pc, $13) [12] |
| UR | Hullbreaker Horror + Mox Amber (2 pc, $91) [80] | All Will Be One + The Red Terror (2 pc, $16) [16] | Dualcaster Mage + Twinflame (2 pc, $4) [46] | Curiosity + Niv-Mizzet, Parun (2 pc, $5) [41] |
| BG | Chatterfang + Pitiless Plunderer (2 pc, $11) [93] | Sanguine Bond + Exquisite Blood (2 pc, $46) [39] | Scurry Oak + Ivy Lane Denizen (2 pc, $2) [21] | Peregrin Took + Nuka-Cola Vending Machine (2 pc, $12) [42] |
| RW | The Reaver Cleaver + Aggravated Assault (2 pc, $46) [51] | Heliod + Walking Ballista (2 pc, $26) [25] | Dualcaster Mage + Twinflame (2 pc, $4) [43] | Staff of Domination + Howlsquad Heavy (2 pc, $11) [6] |
| GU | Hullbreaker Horror + Mox Amber (2 pc, $91) [108] | Aetherflux Reservoir + Cyberdrive Awakener (2 pc, $23) [19]; nothing specific to Simic | Scurry Oak + Ivy Lane Denizen (2 pc, $2) [40] | Peregrin Took + Nuka-Cola Vending Machine (2 pc, $12) [49] |

The most popular combos of any size in the thin cells:

- W mana: Luminous Broodmoth + Phyrexian Altar + a persist creature (3 pc, $57).
- B mana: Mikaeus + Phyrexian Altar + a persist creature (3 pc, $71).
- G damage: Vigor + Hardened Scales + Walking Ballista (3 pc, $11).
- R damage: Krenko + Thornbite Staff + Skirk Prospector (3 pc, $15).
- R draw, B draw and W draw: Sensei's Divining Top + Foundry Inspector + Mystic Forge (3 pc,
  colourless, $34, popularity 61,796).

## Verdicts on the thin cells

| Cell | Verdict | Evidence |
| --- | --- | --- |
| W draw | closed by the colour pie | No white card draws on lifegain or gains life on a draw (search returned 0). White draw engines either pay per card (Dawn of Hope, {2}) or trigger on casting. The one-colour-away scan (`ci:wX`) shows the missing piece is always a blue cost reducer or top-of-library caster, Bolas's Citadel, Sheoldred, a big-mana creature for Staff, or Peregrin Took. White has no creature that taps for scaling mana: only Codsworth's restricted {W}{W}, and Serra's Sanctum, a Game Changer land. |
| W mana | closed beyond what is known | One white card untaps lands. The white untap-target effects are one-shot, attack triggers, once each turn (DOT-7 Repair Squad), need a Gideon (Companion of the Trials), or phase the target out (The Pandorica). |
| B mana, WB mana | closed by the colour pie | Black has 1 card that untaps permanents and 0 that untap lands. No white or black card turns lifegain, drain or a death into mana (search returned 0). |
| R draw, RW draw | closed by the colour pie | Red draw is rummage or impulse exile. Infinite draw in red needs infinite mana plus a colourless outlet, as in Staff + Howlsquad Heavy. |
| U damage | closed by the colour pie | 0 blue cards make each opponent lose life. Every route goes through Aetherflux Reservoir or Psychosis Crawler. |
| G damage | closed beyond what is known | 0 green cards drain each opponent, and green has no tap-to-drain. Green lifelink grants are colourless (Resurrection Orb, Witch's Clinic) or need a white permanent. |
| GU damage | closed by the colour pie | Same reasons as U and G. Lush Oasis has 0 Spellbook combos. Squallmonger and Ifh-Bíff Efreet hit everyone, you included. |
| B draw | **filled** | Starving Revenant + Lich's Mastery, about $1.10 (see `findings.md`). |
| U tokens | not a gap | 25 two-card combos, e.g. Myojin of Cryptic Dreams + Deepglow Skate ($0.86) and Myr Propagator + Intruder Alarm. |

## Colour-pie counts

Commander-legal nonland cards whose identity is exactly that column, from `scripts/pie_counts.py`.
The tags are generous regexes.

| effect | C | W | U | B | R | G |
| --- | --- | --- | --- | --- | --- | --- |
| adds coloured mana | 167 | 36 | 58 | 91 | 203 | 233 |
| untaps lands | 5 | 1 | 15 | 0 | 1 | 26 |
| untaps permanents | 30 | 38 | 82 | 1 | 33 | 35 |
| adds mana on cast | 0 | 0 | 0 | 0 | 5 | 0 |
| triggered "you draw" | 14 | 10 | 83 | 45 | 1 | 29 |
| drains each opponent | 16 | 4 | 0 | 216 | 120 | 0 |
| creates creature tokens | 136 | 524 | 201 | 328 | 278 | 424 |
| creates token copies | 21 | 35 | 82 | 26 | 46 | 31 |
| blinks | 8 | 70 | 47 | 7 | 8 | 10 |
| returns itself to hand | 11 | 16 | 59 | 16 | 33 | 18 |
| reduces costs | 35 | 19 | 38 | 11 | 23 | 20 |
