# Seeds tried: ability copiers' partner gaps (round 8, 2026-12-06)

Spellbook: one request at a time, 3 s apart, 60 s on HTTP 429; none occurred. Caches and scratch data
stayed in the session scratchpad. EDHREC: a few JSON page fetches, 2–3 s apart. Web searches (Echo +
Thirteenth Doctor, Gogo + Virtue of Loyalty, Abstruse + Sands of Time, Echo + Jorn, Dynamo + Moraug,
Unswerving Sloth, Xolatoyac + copiers, Xolatoyac infinite mana) found none of the combos.

**Scripts** (`combos/copier-gaps/scripts/`)

- `sb.py` (from trigger-points): cached client, modes `v`, `c`, `all`.
- `find_copiers.py`: oracle regex for ability copiers (71 hits).
- `fetch_copier_combos.py OUT.json "Card" ...`: saves every variant of each card.
- `show_combos.py`: listing by popularity, with `--grep`. `roles.py`: groups a copier's variants by
  what it copies. `variant.py`: prints saved variants by id.
- `swaps.py`: parses the copied card from Spellbook's step text, tests every other tap copier's source
  restriction against it, and looks the swapped set up among the saved variants.
- `echo_untappers.py`: creature-source abilities that untap a group Echo is in (52 hits).
- `txt.py`, `show.py`: oracle text and rulings.

## The copiers

| Copier | Cost per copy | Restriction | "Copies Abilities" tag | Combos |
| --- | --- | --- | --- | --- |
| Echo, Perceptive Prodigy | {1}, {T} | creature sources | no | 0 |
| Gogo, Master of Mimicry | {X}{X}, {T} | X copies | yes | 80 |
| Adric, Mathematical Genius | {2}{U}, {T} | — | yes | 59 |
| Mister Fantastic | {R}{G}{W}{U}, {T} | triggered only, two copies | no | 31 |
| Weaver of Harmony | {G}, {T} | enchantment sources | yes | 24 |
| Abstruse Archaic | {1}, {T} | colourless sources | yes | 9 |
| The Peregrine Dynamo | {1}, {T}, haste | another legendary non-commander source | yes | 98 |
| Tawnos, Urza's Apprentice | {U}{R}, {T} | artifact sources | yes | 14 |
| Strionic Resonator | {2}, {T} | triggered only | yes | 163 |
| Lithoform Engine | {2}, {T} | — | yes | 315 |
| Peter Parker's Camera | {2}, {T}, film counter | three uses | yes | 42 |
| Rings of Brighthearth | {2} | activated, nonmana | yes | 136 |
| Illusionist's Bracers | free | equipped creature's activations | yes | 153 |
| Battlemage's Bracers | {1} | equipped creature, haste | no | 177 |
| Kurkesh, Onakke Ancient | {R} | artifact activations | no | 23 |
| Locus of Enlightenment | free | nonmana activations (after Craft) | — | 103 |
| Kirol, Attentive First-Year | tap two creatures | once each turn | no | 228 |
| Scientist Supreme of A.I.M. | 2 life | artifact sources; your turn, once each turn | no | 0 |
| Verrak, Warped Sengir | the life paid again | life-paid activations | no | 0 |

Also fetched: Ertha Jo 74, Agrus Kos 40, Return the Favor 38, Ashnod the Uncaring 55, Unbound
Flourishing 2, Sunken Palace 11. 1,845 unique variants in all. The brief's "Elmar, Ulvenwald Steward"
and "Tawnos, Seeker of Insight" don't exist (Elmar, Ulvenwald Informant isn't a copier; Tawnos, Urza's
Apprentice was used).

## The swap matrix (11 tap copiers)

4,187 swaps allowed by source restrictions; 3,648 unlisted. Unlisted by copier swapped in: Mister
Fantastic 600, Camera 584, Adric 567, Gogo 544, Strionic 389, Abstruse 228, Lithoform 212, Tawnos 194,
Echo 194, Dynamo 104, Weaver 32. By cost per copy: dearer 1,392; same 993; cheaper 679 (from 328 known
combos); into Camera (finite) 584. The 679 cheaper swaps and the 194 Echo swaps were read by hand.

Pairwise: Illusionist's ↔ Battlemage's Bracers (Battlemage's listed combos are Illusionist's plus a
mana piece); Rings ↔ Kurkesh (Kurkesh needs red each pass; the reverse turns 3-mana rock loops into
break-even); Rings and Kurkesh → Locus (covered by Locus's listed subsets).

## What failed and why

- Haste needed: Dynamo and Tawnos lines whose window is the turn the copier arrives.
- The untap misses Echo: Clock of Omens, Voltaic Construct, Lita, Filigree Sages untap only artifacts.
- Astral Dragon needs a noncreature target; Glava needs X; Dynaheir needs 4+ mana; Camera has three
  uses.
- Generic (over 150 combos): Retreat to Coralhelm 616, Selvala 995, Biovisionary 284, Progenitor
  Mimic 231, Feldon 301, Worldgorger 377, Mirror of the Morning 781, Corridor Monitor 205, Myr
  Battlesphere 203, Gonti 187, Palinchron 278, Minamo 168, Intruder Alarm 1,543, Combat Celebrant 471,
  Ioreth 197, Moritte 177.
- Strionic and Lithoform copying Moraug, Sloth or the Thirteenth Doctor: the untap misses the
  artifact. (Corrected in round 9: Xolatoyac untaps every permanent with a counter, so a Strionic with a
  counter on it loops; see `combos/counter-untaps/findings.md`.)
- Echo on enchantment or artifact triggers (Virtue, Sands, Curse of Bounty, Awakening): creature
  sources only.
- Mister Fantastic: triggered only and four colours.
- Spellbook data quirk: 1067-2010-2751 lists "Thermal Flux in hand" as a prerequisite of the Owl
  version.

## Next seeds

- Echo's missing "Card that Copies Abilities" tag is the gap: rounds 3, 7 and 8 all found Echo lines.
  Any creature-source ability that untaps Echo and a mana source is a likely unlisted loop.
- "Untap each permanent with a counter on it": other counter-keyed untaps, and counter-bearing mana
  sources (flood counters, charge-counter rocks).
- Delayed triggers carry their creator's source (CR 603.7e): delayed "untap all" triggers from
  legendary or creature sources, like Moraug's, are invisible to Spellbook's templates.
- Abstruse Archaic on other colourless upkeep or untap triggers.
- Verrak, Warped Sengir and Scientist Supreme of A.I.M. have 0 combos each.
