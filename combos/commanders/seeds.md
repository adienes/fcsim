# Commanders as combo pieces: seed log (round 2)

**Method.** Scripts are in `combos/commanders/scripts/`.

- `tag_commanders.py`: tags every legal commander by loop resource, using regexes for untap, {Q},
  mana, Treasure, granted abilities, blink, copy, cast, counter, cost reduction, self-return, ETB,
  dies, sac outlets, life, tapped and extra combats.
- `pick.py`: stricter regexes. It drops once-per-turn and first-time wording, keeping 176
  commanders with EDHREC rank ≤ 25000.
- `twins.py`: commanders that share an exact or loose ability with another card, i.e. lookalikes of
  combo pieces.
- `sb.py`: Spellbook queries, cached, one at a time, 2.5 s apart, with a 60 s wait on 429. No 429s
  occurred.

**Spellbook counts.**

- Variant counts for 344 commanders: batch 1 had 179, batch 2 had 165 (strong tags, rank
  700–8000). Of these, 96 had 0 variants and 61 had 1–5.
- About 10 one-off counts: Jolene the Plunder Queen 173, Xorn 206, Dina Soul Steeper 2, Grand Nagus
  Zek 0, Human Torch 23, Master of Lake-town 40, Doctor Doom 1, Destined White Mage 402, Lwaxana 0.

**Leads that passed:** Doctor Doom, Unrivaled (empty-library win), and Lwaxana Troi, Charming Guest
(doubles one creature's triggers, like a one-creature Roaming Throne). See findings.

**D'Vana Tendi.** A Kiora's Follower lookalike that can be a commander. Its variants are all beaten;
see findings.

**Rok-Tahk** (round 1's example). Spellbook now tags it 'Creature That Taps for 2+ Mana' but still
shows 0 variants.

**Batch 1, 0 variants. Dead because the text has no loop half, or the combo needs three or more
pieces:** Arni, Ashling Rekindled, Captain America Living Legend, Chandra Fire of Kaladesh,
Codsworth, Echo, Fangorn, Fíli and Kíli, Fin Fang Foom, Fleet Captain Pike, Giant-Man, Gimli, Harold
and Bob, Hulk, Immortus, Iron Man Titan, Jadzia, Jasmine Boreal, Jolene Plundering Pugilist,
Karlach, Katilda Dawnhart Prime, Kellogg, Kiora of Salt and Sand, Knuckles, Lavinia, Leori, Muerra,
Olivia, Omnath Void, Photon, Professor Hojo, Prompto, Puppet Master, Queen's Diamond, Raiyuu, Rev,
Rivaz, Rosheen Meanderer, Rosheen Roaring Prophet, Sachi, Sakiko, Tadeas, Taranika, The Beast, The
Belligerent, Thurid, Tifa, Traxos Scourge Eternal, Troyan, Ultima, Verrak, Vikya.

Specific reasons:

- **Sachi:** grants only to Shamans. Sachi + Maskwood Nexus + Pili-Pala is 3 cards and loses to
  Rok-Tahk + Pili-Pala.
- **Codsworth:** its {W}{W} is only for Aura and Equipment spells.
- **Rosheen:** there are no X-cost creature untappers.
- **Verrak:** pay-life untaps are only Beledros (once per turn) and Phyrexian Colossus.
- **Katilda:** the Jaheira analogs are token-specific.
- **Pike:** 3–4 pieces, as round 1 found.
- **Hapatra** ({2}{U} untap): no blue creature taps for 4+.
- **Ultima:** no colourless land-untap loop.
- **Lavinia, Troyan, Immortus, Rivaz, Zek:** restricted mana or once per turn.
- **Captain America:** creatures tap twice a turn, resetting on entering. This belongs to the
  blink/reset seed; noted only.

**Batch 1, low counts, combos already known:**

- Notary Hobbits + Umbral Mantle, Staff of Domination or Sword of the Paruns (2816-7908, 2645-7908,
  5200-7908).
- Redshift with Mantle, Staff, Aggravated Assault, Sword of the Paruns, Freed or Pemmin's.
- Clement + Intruder Alarm + Stickytongue Sentinel, and the Shrieking Drake + Cloud of Faeries lines.
- Raggadragga with Selvala, Marwyn, Heronblade or Viridian Joiner, plus Wurmcalling, Fanning the
  Flames or Temur Sabertooth.
- Dina + Exquisite Blood.
- Ertha Jo + Palladium Myr or Metalworker + Voltaic Key (617-890-5640, 578-617-5640). Ertha + Seeker
  of Skybreak is RGW.

**Batch 2, 0–5 variants. Read; the text has no loop half, or only once-per-turn or end-step
effects:** Aclazotz, Aerith Last Ancient, Avatar Kyoshi, Baron Bertram Graywater, Clive, Commissar
Severina Raine, Cosima, Danny Pink, Denethor, Drana the Last Bloodchief, Edgar Charmed Groom, Erebos
Bleak-Hearted, Gandalf the Grey, Geralf, both Glóins, Golden Argosy, Jace Vryn's Prodigy, Jecht,
Jin-Gitaxias Core Augur, Joshua, Kaervek, Kalitas, Kopala, Moraug, Narset Enlightened Exile,
Nemata, Nezahal, Nicol Bolas the Ravager, Norin, Octavia, Oji, Omnath Locus of All, Sheoldred's
Assimilator, Slicer, The Cabbage Merchant, Tidus, Ajani Nacatl Pariah, Anje, Dina Essence Brewer,
Dion, Ezuri Stalker of Spheres, Felothar, Grishnákh, High Perfect Morcant, Jill, Koma, Marchesa,
Meren, Prime Speaker Vannifar, Sephiroth, Shadowheart, Aron, Daretti Scrap Savant, Dionus, Nissa
Vastwood Seer, Stella Lee, Agent Frank Horrigan, Sorin of House Markov, Greta, Omnath Locus of
Creation, Selvala Explorer Returned, Atraxa, Betor, Gyome, Uurg, Xolatoyac, Tori D'Avenant, Valki,
Yorion, Toxrill, Vincent Valentine, Vraska the Silencer, Urabrask Heretic Praetor.

Notes on a few: **Gandalf:** its four modes are each one per object. **Dionus:** once each turn.
**Oji and Stella:** "second spell each turn". **Xolatoyac and Betor:** end-step untaps.

**2026 Star Trek and Marvel commanders read** (none gives a one-card loop): The Guardian of Forever
(delayed return); Aziza (copies by tapping three creatures); Mica (copies by sacrificing
artifacts); Joven and Chandler (steal an artifact); Hemmer, Jett Reno, Lt. Sulu (tap triggers);
Chekov and McCoy (once per turn); Loki Laufeyson (copies one small spell).

**Other searches:**

- **Counter-removal damage commanders** (Kurbis, Auntie Blyte, Ulasht, Arcee). Auntie Blyte damaging
  herself breaks even on counters but costs {1}{R} and an untap. The others have no loop.
- **Lifegain-to-counter commanders** (19 found: Aerith Gainsborough, Treebeard, Karlov, Trelasarra,
  Spider-Man Peter Parker, Destined White Mage and others). The partners would be Spike Feeder
  (costs {2}) or Walking Ballista plus a lifelink grant, which is 3 cards and loses to Heliod +
  Ballista. Destined White Mage already has 402 variants.
- **Empty-library win commanders:** Doctor Doom passed. Fblthp, Impossibly Lost is known with
  Consultation (742-8266) and needs combat damage. Ormos has no win.
- **Master of Lake-town:** known with Bloodchief Ascension and Duskmantle Guildmage.
- **Lwaxana partners tried:** Birgi + Ignus and Steam-Kin + Ignus passed. Hellkite Charger + Palace
  or Roku is a variant of the Throne combos. Neheb + Assault: the known combo already works.
  Storm-Kiln Artist and Goldspan Dragon: no mono-red repeatable spell. Magda: needs an artifact
  Dwarf. Karlach, Scourge of the Throne, Port Razer: first-combat-only or opponent-limited. Priest of
  Urabrask and other ETB creatures: the doubled creature can't re-enter, because it would be a new
  object.
- **Other Roaming Throne templates** (116 variants) only matter for Lwaxana in mono-red. Of the 5
  mono-red ones, Magda + Clock and the Kiki-Jiki and Dino DNA token lines can't use a one-creature
  doubler.

**Overlap with the other searches:** Doctor Doom + Consultation also fills a mono-black gap.
Captain America is the blink/reset seed's territory.

**Unqueried and left for later:** Spider-Man, Peter Parker's variant count; rulings for Doom (none in
local data); Demonic Consultation's price (none in local data).
