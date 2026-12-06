# Seeds tried: untaps keyed on counters (round 9, 2026-12-06)

Spellbook: one request at a time, 3 s apart; no HTTP 429; cache in the session scratchpad. Web
searches (Dynamo + Xolatoyac, Thirteenth Doctor + Dynamo, Xolatoyac + Strionic, Rishkar + Thirteenth
Doctor) found none of the combos. EDHREC's Thirteenth Doctor combos page lists 15 combos, none with
Dynamo, Echo, Rishkar, Strionic, Lithoform, Mister Fantastic or Xolatoyac.

**Scripts** (`combos/counter-untaps/scripts/`)
- `counter_untaps.py`: sentences that untap and mention a counter, tagged ALL, KEYED, TARGET or OTHER
  (75 sentences, 74 cards).
- `mana_counters.py`: permanents with a {T} mana ability that carry counters, tagged ENTERS, ONTAP,
  REMOVE, SCALES, IFCOUNTER, GROWS, SELFCOUNTER, LEVEL or MULTI (125 cards).
- `colourless_untaps.py`: colourless sources with untap abilities, for Abstruse Archaic.
- `pairings.py`: 6 untaps × 19 repeaters; checks the copier's source restriction, whether the untap
  reaches the copier, and the cost a pass (114 pairs, 16 loops).
- `sb.py`, `txt.py`, `show.py`: copied from copier-gaps.

## The untaps

| Card | Form | Group | Counter | Spellbook |
| --- | --- | --- | --- | --- |
| Xolatoyac, the Smiling Flood | your end step trigger | permanents | any | 0 |
| The Thirteenth Doctor | your end step trigger | creatures | any | 57 (only 296-6657 uses the untap) |
| Vigean Graftmage | {1}{U} activated | one target creature | +1/+1 | 92 |
| Akki Battle Squad | attack trigger, once each turn | modified creatures | any | 8 |
| Ivorytusk Fortress | static, other players' untap steps | creatures | +1/+1 | 0 |
| Unity of Purpose | instant | creatures | +1/+1 | 0 |

Near relatives that check their own counters: Quest for Renewal, Prize Pig, Foreboding Statue, Hostile
Hostel. Untaps paid with counters: Devoted Druid and kin, Rustvine Cultivator, Trade Caravan,
Lattice-Blade Mantis. No card grants a counter-keyed untap. The delayed "untap all" triggers (Moraug,
World at War, Swinging Ship) aren't keyed on counters.

## The mana sources

- **Lands:** flood counters (Xolatoyac, Eluge, Aquitect's Will, Quicksilver Fountain); vivid lands;
  depletion duals (each tap adds a counter); storage lands; Gemstone Mine.
- **Artifacts:** Everflowing Chalice and Astral Cornucopia (one mana per counter); Coalition Relic,
  Pyramid of the Pantheon, Strixhaven Stadium, Exploding Barrel, Hourglass of the Lost.
- **Creatures:** Incubation Druid, Gyre Sage, Marwyn, Heronblade Elite, Joraga Treespeaker, Twitching
  Doll, Devoted Druid.
- **Grants:** Rishkar, Peema Renegade and Jiang Yanggu (neither has Spellbook features).
- **Earthbend:** 37 cards make land creatures with +1/+1 counters and haste. Spellbook tags this only
  as "Creature with ETB: Earthbend" and uses it only with Ashaya.
- Pentad Prism and Gemstone Array don't tap, so untapping them gives nothing.

## Repeaters

Loops: Xolatoyac × {Echo, Gogo, Adric, Dynamo, Strionic, Lithoform, Mister Fantastic}; Thirteenth ×
{Echo, Gogo, Adric, Dynamo, Mister Fantastic}; Akki × {Echo, Gogo, Adric, Mister Fantastic}. Failures:
- Camera is finite.
- Weaver, Abstruse, Tawnos, Scientist Supreme: wrong source type.
- Kirol and Scientist Supreme: once each turn.
- Lwaxana and Roaming Throne add only one extra trigger.
- Verrak needs a life cost.
- Strionic, Lithoform and Camera with the Doctor or Akki: creatures only, so they miss the artifact.
- Vigean: one target.
- No card gives repeatable extra end steps; Y'shtola gives one.

Abstruse Archaic: no colourless trigger untaps a group that includes Abstruse (Myr Galvanizer and Urtet
untap Myr only; Sword of Feast and Famine and Emrakul, the Exigent Doom untap lands only; Paradox
Engine is banned; the rest untap one target). Verrak and Scientist Supreme: still dead.

## Spellbook queries

- Counts: Thirteenth 57, Xolatoyac 0, Vigean 92, Ivorytusk 0, Unity 0, Akki 8, Echo 0, Dynamo 98,
  Badgermole Cub 80, Earthbender Ascension 0, Toph the Blind Bandit 24, Ba Sing Se 26, Lotus Field 130,
  Haru 804, Rishkar 46, Jiang 11, Elite Arcanist 69, Mister Fantastic 31, Strionic 163, Lithoform 315,
  Camera 42, Gogo 80, Twitching Doll 2, Saprazzan Cove 0, Karn's Bastion 51, Y'shtola 50, Strixhaven
  Stadium 0.
- Pairs returning 0: Dynamo+Xolatoyac, Dynamo+Thirteenth, Rishkar+Thirteenth, Rishkar+Gogo,
  Strionic+Xolatoyac, Fantastic+Thirteenth, Lithoform+Thirteenth, Vigean+Lotus Field,
  Vigean+Earthbender Ascension.
- Listed: Strionic+Plan 2751-6286 (popularity 2,989); Lithoform+Plan 3094-6286; Arcanist+Reversal
  2825-4821; Twitching Doll+Freed 4222-6037; Cub+Freed 4222-7008.

## Next seeds

- Rishkar and Jiang Yanggu (untagged) in the mana-creature slot of listed "untap all creatures" loops,
  e.g. Echo + The Fifth Doctor + Rishkar.
- Storage lands to carry end-step-only mana into the next turn, for every end-step land loop.
- Earthbend lands, which have haste, in the slot of mana creatures that need T+1.
