# Command-zone combos: seed log (round 4)

**Method.** Scripts are in `combos/command-zone/scripts/`:

- `pairs.py`: every Commander-legal legendary card that can be half of a legal pair, grouped by
  pairing rule (P, PW, FF/CS/SV/FS, CB, BG, DC, DR) and tagged by what it makes and uses. Modes
  `list`, `text`, `join TAG_A TAG_B` and `count`; `legal()` follows the pairing rules. A card can have
  several pairing rules (Amy Pond is PW+DC; Faceless One is CB+BG). King and Queen exists but isn't
  legal.
- `card.py`: text, identity, price, Game Changer flag, legality and rulings from the local Scryfall
  data.
- `twoway.py`: legal pairs linked both ways by a producer → consumer map. It found 53 pairs, none of
  them a loop.
- `sbpairs.py`: Spellbook `variants/?q=card:"X"&limit=100` for all 222 cards, keeping combos that
  contain two cards legal together. Its output was kept in the session scratchpad.
- `cached.py`: prints the cached Spellbook combos of named cards.
- `cbscan.py`: the cached combos of Choose-a-Background commanders that a Background payoff could
  finish.
- Spellbook calls went through `combos/commanders/scripts/sb.py`: cached, one at a time, about 3 s
  apart, with a 60 s wait on HTTP 429. No 429s occurred.

**Counts.** 222 pairable cards: BG 29, CB 31, DC 26, P 58, PW 41, DR 17, FF 7, CS 5, SV 4, FS 2, PW+DC
1, CB+BG 1. They make 3,130 legal pairs: Background–CB about 959, DC–DR 459, P 1,653, PW 21, FF 21, CS
10, SV 6, FS 1. Every card's text was read.

**Spellbook scan.** Of the 222 cards, 115 have 0 combos, 33 have 1–5 and 19 have 100+. 195 known
combos contain two cards legal together. The main families:

- Krark + Sakashima (popularity 9175 and its templates).
- Adric + The Fifth Doctor (5904-6078).
- Kodama + Sakashima + a karoo; Kodama + Toggo + a karoo.
- Romana II + The Sixth Doctor + Adrix and Nev, Teferi Who Slows the Sunset, Jace Ingenious
  Mind-Mage, Gideon Martial Paragon or Nissa Genesis Mage.
- Dargo + Silas Renn; Dargo + Ishai; Dargo + Sidar; Malcolm + Dargo + Lightning-Rig Crew + Blasting
  Station.
- Bjorna + Othelm + Intruder Alarm + Cathodion.
- Kydele + Thrasios + Mind Over Matter + Retreat to Coralhelm or Eligeth; Kydele + Prava.
- Ganax, Burakos, Vhal or Zellix + Haunted One.
- Tevesh + Sidar + Norn's Choirmaster + Doubling Season.
- Jaheira or Lae'zel + Master Chef; Clan Crafter + Lae'zel.
- Malcolm + Vial Smasher.
- The Rograkh + Skyfire Phoenix + Cloudstone Curio + Phyrexian Altar family.
- Sakashima + Sidar.

**Counts read (Spellbook variantCount, 2026-12-06)**

| Card | Combos | Card | Combos |
| --- | --- | --- | --- |
| Romana II | 39 | The Thirteenth Doctor | 57 |
| The Sixth Doctor | 10 | The Twelfth Doctor | 24 |
| Clara Oswald | 1 | Gogo | 80 |
| Donatello | 32 | Incubation Druid | 80 |
| Teferi, Who Slows the Sunset | 19 | Dargo | 225 |
| Nissa, Genesis Mage | 5 | Jeska | 0 |
| Kiora, Master of the Depths | 0 | Phyrexian Altar | 5,781 |
| Thrasios | 4 | Thermopod | 3,117 |
| Kydele | 64 | Abdel | 904 |
| Alena | 80 | Animate Dead | 119 |
| Sakashima | 317 | Agent of the Iron Throne | 0 |
| Krark | 52 | Candlekeep Sage | 0 |
| Kodama | 1,974 | Shameless Charlatan | 2 |
| Livio | 20 | Street Urchin | 34 |
| Tevesh | 6 | Clan Crafter | 36 |
| Vhal | 89 | Othelm | 51 |
| Adric | 59 | Bjorna | 2 |
| Nardole | 44 | Hargilde | 2 |
| Abby | 127 | Wernog | 23 |
| Sophina | 10 | | |

**Leads that passed:** Adric + The Thirteenth Doctor (see findings).

**Known:**

- **Dargo + Jeska + an Altar:** edh-combos.com 7363 and deck lists. Spellbook stores only the
  commander-cast loop.
- **Abdel + Agent of the Iron Throne + Animate Dead:** the EDHREC archetype.
- **Malcolm + Glint-Horn Buccaneer:** Spellbook 4508-4869.
- **Dargo + Phyrexian Altar or Thermopod:** 3327-4050 and 3327-5231.
- **Romana II + The Sixth Doctor + planeswalkers:** Spellbook, and an MTGRocks article from April
  2026.
- **Donatello's lines:** Basking Broodscale and others.

**Dead ends and why:**

- **Kiora, Master of the Depths and Estrid with Romana II + The Sixth Doctor:** beaten outright by the
  Teferi or Nissa lines.
- **Will + Rowan Kenrith:** each emblem works alone, and getting both is slow. No combo uses the pair.
- **Pir + Toothy:** limited by library size.
- **Brallin + Shabraz:** no free looter.
- **Ellie, Vengeful Hunter:** the outlet costs 2 life; Kitchen Finks is outside the colours.
- **Clara Oswald:** doubling a Doctor's triggers makes no loop. Her one combo is an unrelated
  four-card line.
- **The other Doctors with Adric:** the Ninth gives extra upkeeps only while Adric has mana, and Adric
  can't untap himself. The Second, Twelfth, Tenth, Fourth, Third, War, Eighth, Eleventh, First,
  Seventh, Fourteenth, Fifteenth and Fugitive Doctors have attack, cast, once-per-turn or ETB
  triggers with no loop.
- **New pairing groups** (TMNT Character select, Survivors, Father & son, the FF14 pair,
  Bebop/Rocksteady): their engines are once per turn, combat-only or end-step-only.
- **Backgrounds:** Agent of the Iron Throne and Candlekeep Sage are only payoffs. Street Urchin's
  combos run through Malcolm or Smaug, which can't pair with it. Shameless Charlatan's 2 combos are
  unrelated. Passionate Archaeologist and Far Traveler have no loop. Of the Choose-a-Background
  commanders' two-card loops, only Abdel's make death triggers (known with Agent); Lae'zel, Jaheira
  and Ganax have none.
- **Jeska with other engines:** Dargo is the only commander whose cost reduction outpaces the tax.
  Other commanders that mention commanders (Reyhan, Tevesh, Keleth, Kediss, Falthis, Anara, Esior)
  have no loop.

**Overlap with the other searches:**

- Adric + The Thirteenth Doctor also belongs to the copied-abilities seed, which logged "no copier
  with a counter on itself" for the Thirteenth Doctor. Adric, given a counter by Paradox or Forge of
  Heroes, is that copier.
- Romana II + The Sixth Doctor's token copies belong to the token-kinds seed.
- Kraum and Tymna belong to the opponent-trigger seed. Noted only.

**Left for later:**

- The Thirteenth Doctor's price (none in the local data).
- The full text of edh-combos.com 7363 (404) and the tappedout "dargo on your jeska" list (403).
- A UG creature that taps for 4+ including {U} by itself, which would make near miss 1 a
  two-commanders-plus-one-card combo.
- Halsin + Agent of the Iron Throne lines that need two deck cards.
