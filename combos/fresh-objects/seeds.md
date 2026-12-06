# Seed: fresh objects reset per-object limits (round 6, 2026-12-06)

**Method**

1. **Tag the limits.** `limited.py` tags every ability line by its limit (once_turn; once_ever:
   activate only once, exhaust, power-up; trig_once; first_time; loyalty, once per turn per walker;
   tap_noncre, {T} on a noncreature that a fresh token can use at once) and by effect (untap, mana,
   copy, combat, turn, token, tokcopy, draw, blink, counter, damage, cast). It found 4,425 lines on
   2,921 cards, and 73 strong lines under the non-loyalty limits.

   | Limit | untap | mana | copy | token |
   | --- | --- | --- | --- | --- |
   | once_turn | 20 | 20 | 12 | 46 |
   | trig_once | | | | 38 |
   | loyalty | 41 | | | |
   | tap_noncre | 49 | 1,644 | | |

2. **Collect fresh-object sources.** About 50 activated token-copy makers (Kiki-Jiki, Twin, Reflection,
   Jolly Balloon Man, Orthion, both Saheelis, Mimic Vat, Chrome Dome, Cogwork Assembler, Worldwalker
   Helm, Tawnos, Romana II, Replicator, Prototype Portal, Soul Foundry, Feldon, Dollhouse); combat-time
   copiers (Mirage Phalanx, Helm of the Host, Rionya); class and ability grants (Hazel, Agatha's Soul
   Cauldron, Night of the Sweets' Revenge, Ninja Pizza, Jaheira, Insidious Roots, Springleaf Parade,
   Mm'menon, Galazeth, A Realm Reborn, Dionus, Tyvar, Danny Pink, Cursed Wombat, Ichormoon Gauntlet,
   the "Way of" planeswalker grants); 27 "all activated abilities" granters; Felidar Guardian, the only
   immediate permanent blinker; planeswalker creature-copiers (Saheeli Rai, Chandra Flameshaper,
   Kaya); 274 token-copy permanents in all; 12 Equipment and Aura grants of untap or copy text, none
   adding a loop beyond Splinter Twin.
3. **Pair each strong limited ability with a source** so each pass's fresh object pays for the next;
   then the ledger, rulings, Spellbook features and counts, web search and dominance query.

**Scripts** (`combos/fresh-objects/scripts/`): `cards.py`, `q.py`, `abil.py` (from near-misses);
`show.py` (from states); `sb.py` (cached Spellbook client, `.sb_cache.json` git-ignored, requests 3.2 s
apart across runs via a stamp file at `$SB_STAMP` outside the repo; `sb.py v 'q' [--full] [--top]`,
`sb.py c "Name"`); `limited.py` (new).

**Key lessons**

1. **Spellbook's feature tagging skips limited untappers.** Kiora's Follower is tagged 'Creature with
   "{T}: Untap a permanent"'; Nimbleclaw Adept, limited to once each turn, has no features. So copier +
   limited-untapper pairs are missing, though the copier makes the limit irrelevant. Spellbook also
   lacks Twin + Kiora's Follower while listing Kiki + Follower.
2. **Read whose history a limit tracks.** "Whenever this creature attacks for the first time each turn"
   (Scourge, FOMO, Aurelia, Godo) tracks the object and resets. "Whenever you attack with … for the
   first time each turn" (Desert Were-Worm) and "your second spell each turn" track the player and
   don't.
3. **Timing.** Combat-time copiers (Phalanx, Helm, Rionya) can't feed sorcery-speed abilities such as
   Bigby's Hand. Main-phase copiers (Twin, Kiki, Reflection, Feldon, Vat) can.
4. **Felidar Guardian is the only card that blinks a permanent and returns it at once** on entering. Every
   loyalty-reset loop runs through Felidar, which is in 443 combos.
5. **Free copiers profit from any land; paid copiers need a rock** that taps for at least one more than
   the copy cost.

**Next searches**

- Free repeatable tappers (tap an untapped creature as a cost) for Nanoform Sentinel and Interface Ace
  tokens, looking for a mana-positive version.
- Other two-target untappers with a per-object limit, including ones printed after 2026-11-19
  (Nimbleclaw is currently unique).
- Main-phase noncreature token copiers, for {T} mana permanents that tap for more than the copy cost.

**Dead ends and why**

- Desert Were-Worm: game-history wording.
- Hazel alternatives (Kiora's Follower + Wall of Roots; Gilded Goose + Wall + Kozilek's Translator): 4
  pieces, or break-even with life loss.
- Patron of the Orochi: legendary, so copies die to the legend rule. Twin + Patron + Mirror Gallery is
  a variant of Aurelia + Twin + Mirror Box.
- Nanoform Sentinel: needs a free tapper (near misses).
- Interface Ace: untaps only itself. DOT-7: {1}{W} a pass.
- Reflection, Jolly Balloon Man (URW), Mimic Vat + Gilded Lotus, Feldon + Lotus Field with Nimbleclaw
  and a plain land: break-even.
- Saheeli, the Sun's Brilliance: −1 a pass, and Lotus colours don't match.
- Kang power-up: no power-ups during Kang's extra turns.
- Jace, Cunning Castaway: loyalty 3, so it needs a doubler (known).
- Filter mana (Scarecrows, Devotees, Three Tree Mascot): net 0.
- Vivi and Ramos: fresh copies have no counters or the needed power.
- Twilight Diviner: the copies didn't come from a graveyard.
- Spell copiers (Cosmic Crucible, Iron Man, Everforger, Spider-Verse): copies aren't cast.
- Ondu Spiritdancer + Enchanted Evening: known.
- Akki Battle Squad with Helm, Kiki or Rionya: known.
- Quirion Ranger, Scryb Ranger, Wirewood Symbiote: spend finite Forests or Elves.
- Dionus + Temur Sabertooth or Emiel: known.
- Hardbristle Bandit, Legolas, Locust Swarm: untap only themselves.
- Nimbleclaw with Phalanx, Helm or Rionya: tokens arrive in combat, and Bigby's Hand is sorcery speed.
- Miirym + Nimbleclaw: called not infinite on TappedOut in 2022; the Deadeye + haste fix is 4+ cards.
- Agatha's Soul Cauldron + Nimbleclaw: needs a fresh creature with a +1/+1 counter and haste each pass,
  and token copies don't copy counters.
- Chandra's +2 on a fresh Chandra: ends the loop.
- Phalanx + Scourge: life condition; beaten by Rionya + Scourge.
- Valgavoth, Reg Barclay: once-each-turn wordings that track a player.

**Spellbook queries:** about 30, all 3.2 s or more apart, no 429s. **Web searches:** five, plus one
fetch of the TappedOut thread.
