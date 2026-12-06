# Combos from mechanics first printed in the last year

Seed and dead ends: `seeds.md`. Card text from `uv run fcsim cards show` (data 2026-11-19),
rulings from `data/scryfall/rulings.jsonl.gz`, novelty from Commander Spellbook's API on
2026-12-05. None of the pieces below is a Game Changer in the local data.

Bracket notes: from secondary sources (draftsim, mtg.wiki summaries of the Wizards beta updates);
the official page fetched (2026-02-09 update) did not restate the rules. Bracket 3 allows
infinite combos but not intentional early-game two-card ones; three-card combos are not
restricted there. Bracket 2 expects no intentional two-card infinites. All combos below are three
cards, so they fit bracket 3, and arguably 2 if not tutored for.

---

## 1. Displacer Kitten + Molten-Core Maestro + Strife Scholar (variant)

- **Pieces:** Displacer Kitten {3}{U}; Molten-Core Maestro {1}{R}; Strife Scholar // Awaken the
  Ages {2}{R} // {5}{R}. Colour identity UR. Total MV 9. About $35.40 (Kitten $35.02, Maestro
  $0.34, Scholar $0.08).
- **Text that matters.** Kitten: "Whenever you cast a noncreature spell, exile up to one target
  nonland permanent you control, then return that card to the battlefield." Maestro (Opus):
  "Whenever you cast an instant or sorcery spell, put a +1/+1 counter on this creature. If five or
  more mana was spent to cast that spell, add an amount of {R} equal to this creature's power."
  Strife Scholar: "This creature enters prepared." Awaken the Ages ({5}{R} sorcery): "Create two
  2/2 red and white Spirit creature tokens."
- **Start:** all three on the battlefield, Strife Scholar prepared, your main phase, empty stack,
  6 mana including {R}, Maestro at power P.

**Loop**

| Step | Action | Mana |
| --- | --- | --- |
| 1 | Cast the exiled copy of Awaken the Ages for {5}{R}. Scholar becomes unprepared. Kitten and Maestro trigger. | −6 |
| 2 | Maestro's trigger: +1/+1 counter (power P+1); 6 ≥ 5 mana was spent, so add {R} × (P+1). | +(P+1) R |
| 3 | Kitten's trigger, targeting Strife Scholar: it leaves and returns as a new object that enters prepared, with a new copy of Awaken the Ages in exile. | 0 |
| 4 | Awaken the Ages resolves: two 2/2 Spirits. Stack empty, still main phase: go to 1. | 0 |

Net per pass: P − 5 red mana, and P rises by 1 each pass. Profitable from the first pass once
P ≥ 5. Start-up mana with a fresh Maestro (P = 2): 12 (passes return 3, 4, 5, 6, 7, ...); P = 3:
9; P = 4: 7; P ≥ 5: 6. **Veyran, Voice of Duality** (UR commander) makes Kitten's and Maestro's
triggers fire twice (both are caused by casting a sorcery), so Maestro adds (P+1) + (P+2): from a
fresh Maestro the first pass already returns 7 for 6.

- **Produces:** infinite red mana, infinite 2/2 Spirit tokens, infinite +1/+1 counters on Maestro
  (a menace creature of any size), infinite storm count and magecraft, infinite ETB/LTB of Strife
  Scholar. Optional: you choose how many passes.
- **Outlet:** any red X spell or mana sink; Thunderdrum Soloist (Opus: 3 damage to each opponent
  per 5-mana instant/sorcery) kills the table outright; or attack with the giant menace Maestro.
  The Spirits are summoning sick.
- **Limits checked.** Awaken is a sorcery: every pass starts with an empty stack in a main phase,
  which holds because all triggers and the spell resolve before the next cast; mana stays in the
  pool within the phase. Maestro's ability is not a mana ability and resolves before the spell
  (ruling 2026-03-20); fine here. Kitten says "up to one" and has no once-per-turn clause. The
  prepared copy is "cast", so it triggers both. Rulings: "As an effect causes a creature ... to
  become prepared (including ... 'enters prepared'), that creature's controller creates a copy of
  that creature's prepare spell in exile"; the blinked Scholar is a new object, so it is prepared
  again; the spell already on the stack is unaffected by Scholar leaving. Strife Scholar's ward
  only answers opponents. No piece is legendary except the optional Veyran.
- **Novelty: variant.** Spellbook lists Displacer Kitten + Molten-Core Maestro + Storm-Kiln Artist
  + {Campus Composer, Sanar, Infirmary Healer, Vastlands Scavenger} (1170-5195-7420-7517 etc.):
  those prepare spells need blue or green, so Storm-Kiln's Treasures supply it. Awaken the Ages is
  mono-red, so Maestro alone pays for it and Storm-Kiln drops out. Queries: `card:"Strife Scholar"
  card:"Molten-Core Maestro"` → 0; `card:"Molten-Core Maestro"` → 14 variants, none with Strife
  Scholar; `card:"Strife Scholar"` → 11 variants (Kitten + Mana Echoes + filter, Kitten + Intruder
  Alarm, Dovescape), none with Maestro. Web search for the three names: only the Storm-Kiln
  versions.
- **Commanders:** Veyran, Voice of Duality (best: doubles both triggers), Sanar, Unfinished Genius
  (UR, itself a prepare creature), any Izzet spells commander. Deck: Izzet spellslinger whose
  instants and sorceries grow Maestro all game, so the combo needs only 6 mana late.
- **Each piece alone:** Kitten is a strong blink engine; Maestro is a fine spells-deck threat and
  ritual; Strife Scholar is a 3-mana 3/2 that later makes two 2/2s. Kitten is the only expensive
  piece.
- **Confidence:** high. Unsettled: nothing.

---

## 2. Displacer Kitten + Elite Interceptor + Bloom Tender (new; library-bounded)

- **Pieces:** Displacer Kitten {3}{U}; Elite Interceptor // Rejoinder {W} // {1}{W}; Bloom Tender
  {1}{G}. Colour identity WUG (Bant). Total MV 7. About $49.62 (Kitten $35.02, Tender $14.36,
  Interceptor $0.24).
- **Text that matters.** Elite Interceptor: "This creature enters prepared." Rejoinder ({1}{W}
  sorcery): "You may tap or untap target creature. Draw a card." Bloom Tender (Vivid): "{T}: For
  each color among permanents you control, add one mana of that color." Kitten as above.
- **Start:** all three on the battlefield, Bloom Tender untapped and not summoning sick,
  Interceptor prepared, your main phase, empty stack. The three are blue, white and green, so
  Bloom Tender makes {W}{U}{G}.

**Loop**

| Step | Action | Mana | Cards |
| --- | --- | --- | --- |
| 1 | Tap Bloom Tender for {W}{U}{G}. | +3 | |
| 2 | Cast the exiled copy of Rejoinder for {1}{W} targeting Bloom Tender. Interceptor becomes unprepared; Kitten triggers. | −2 | |
| 3 | Kitten's trigger blinks Elite Interceptor: it returns prepared. | 0 | |
| 4 | Rejoinder resolves: untap Bloom Tender, draw a card. Stack empty: go to 1. | 0 | +1 |

Net per pass: +1 mana (W, U or G, by what you spend) and one card. Each further colour among your
permanents adds one more (+3 per pass with all five).

- **Produces:** mana and card draw up to the size of your library (Rejoinder's draw is
  mandatory), and as many storm, magecraft, prowess and Interceptor ETB/LTB triggers. Optional.
  It is **not** truly infinite: stop before the library runs out.
- **Outlet:** draw the deck with about a library's worth of mana floating, or finish with Thassa's
  Oracle / Laboratory Maniac / Jace, Wielder of Mysteries (all blue, in colours).
- **Limits checked.** Rejoinder is a sorcery: each pass starts in a main phase with an empty
  stack; Kitten's trigger resolves above Rejoinder, then Rejoinder, leaving the stack empty.
  Bloom Tender must have been under your control since the turn began (its ability has {T});
  Rejoinder untaps it and it is never blinked. Bloom Tender rulings: at most one mana per colour,
  colorless doesn't count. Interceptor is the white permanent; it is back before the next tap.
  A prepare spell with an illegal target doesn't resolve (ruling) — Bloom Tender is always a
  legal target.
- **Novelty: new, with a caveat.** `card:"Elite Interceptor"` → 5 variants: Kitten + Intruder
  Alarm + token maker (x3), Dovescape + Kitten + Phyrexian Altar, Dual Casting + Storm-Kiln. None
  uses Rejoinder's untap on a mana creature. `card:"Elite Interceptor" card:"Bloom Tender"` → 0;
  `card:"Bloom Tender" card:"Displacer Kitten"` → 0. It is the familiar "untap a creature that taps
  for 3+" shape, so an editor might file it in that family, but no listed combo repeats an untap
  spell with Kitten.
- **Other mana creatures:** anything that taps for three or more covering {1}{W}: Selvala, Heart
  of the Wilds; Faeburrow Elder (three colours). Bloom Tender is the cleanest because the combo's
  own pieces give it three colours.
- **Commanders:** any Bant commander (Chulane, Teller of Tales; Derevi). Deck: Bant blink/value
  with Kitten as the engine and Thassa's Oracle as the finisher.
- **Each piece alone:** Kitten (blink engine), Bloom Tender (ramp), Interceptor (a 1-drop that
  later cantrips and taps a blocker).
- **Confidence:** high on the loop.

---

## 3. Displacer Kitten + Skycoach Conductor + Cloud of Faeries (new; mono-blue, instant speed)

- **Pieces:** Displacer Kitten {3}{U}; Skycoach Conductor // All Aboard {2}{U} // {U}; Cloud of
  Faeries {1}{U}. Colour identity U. Total MV 9. About $35.78 (Kitten $35.02, Cloud $0.43,
  Conductor $0.33). Peregrine Drake ({4}{U}, untaps five lands, $0.23) or Great Whale can replace
  Cloud of Faeries for a bigger surplus.
- **Text that matters.** Skycoach Conductor: "Flash. Flying, vigilance. This creature enters
  prepared." All Aboard ({U} instant): "Exile target non-Pilot creature you control, then return
  that card to the battlefield under its owner's control." Cloud of Faeries: "When this creature
  enters, untap up to two lands." Conductor is a Bird **Pilot**, so All Aboard can never blink it
  back; Kitten does that.
- **Start:** all three on the battlefield, Conductor prepared, at least two lands, one of which
  makes {U}. Any time you have priority (All Aboard is an instant).

**Loop**

| Step | Action | Mana |
| --- | --- | --- |
| 1 | Tap an Island; cast the exiled copy of All Aboard for {U}, targeting Cloud of Faeries. Conductor becomes unprepared; Kitten triggers (noncreature spell). | −1 |
| 2 | Kitten's trigger targets Skycoach Conductor: it returns as a new object that enters prepared. | 0 |
| 3 | All Aboard resolves: Cloud of Faeries leaves and returns; its ETB untaps two lands. | +2 (tap them) |
| 4 | Go to 1 with one of the untapped Islands. | |

Net per pass: +1 mana in your lands' colours (+4 with Peregrine Drake, +6 with Great Whale).

- **Produces:** infinite mana of the colours your lands make, infinite ETB/LTB of Cloud of Faeries
  and of Skycoach Conductor, infinite storm count, magecraft and prowess triggers (All Aboard is an
  instant). Optional; no card draw, so not library-bounded.
- **Outlet:** any blue X spell (Blue Sun's Zenith, Stroke of Genius) to draw out and then Thassa's
  Oracle; or, with the mana, let All Aboard blink an ETB-damage or ETB-drain creature instead of
  Cloud on later passes; or Aetherflux Reservoir with the storm count.
- **Limits checked.** Kitten: "up to one target nonland permanent you control", no
  once-per-turn. All Aboard targets "non-Pilot creature you control": Cloud of Faeries is a Faerie,
  legal; Conductor is not, which is why Kitten must be the one to reset it. Ordering: Kitten's
  trigger goes above All Aboard and resolves first; the All Aboard already on the stack is
  unaffected by Conductor leaving (the copy left exile when cast). The new Conductor enters
  prepared (rulings: "including effects that state that a creature 'enters prepared'"). Cloud of
  Faeries ruling: lands are chosen on resolution, untargeted. Conductor's ruling: the returned
  creature is a new object, counters and Auras fall off (none needed). Summoning sickness:
  nothing in the loop taps a creature. All three are nonlegendary.
- **Novelty: new, close to two known families.** `card:"Skycoach Conductor"` → 22 variants; the
  nearest is Displacer Kitten + Storm-Kiln Artist + Skycoach Conductor (1170-5195-7495), where a
  Treasure per cast pays the {U} and the result is break-even ETB/storm, not mana. Kitten +
  Peregrine Drake combos exist with other enablers (e.g. 1170-3540-3821). No variant uses Kitten +
  Conductor as a repeatable blink for an ETB land-untapper. Queries: `card:"Skycoach Conductor"
  card:"Peregrine Drake"` → 0; `card:"Skycoach Conductor" card:"Cloud of Faeries"` → 0;
  `card:"Displacer Kitten" card:"Cloud of Faeries"` → 1 (a five-card Snap/Eternal Witness line).
  Web search: nothing combining the three.
- **Commanders:** any blue commander; mono-blue fits all three. Deck: mono-U or Simic blink/flash
  (Conductor has flash, Cloud cycles, Kitten is the engine), Thassa's Oracle as the finisher.
- **Each piece alone:** Kitten (blink engine), Conductor (3-mana flash flyer with a 1-mana
  protection/ETB-reuse spell), Cloud of Faeries (free 2-drop, cycles late).
- **Confidence:** high.

---

## 4. Displacer Kitten + Emergency Phytomedic + Berta, Wise Extrapolator (variant; break-even)

- **Pieces:** Displacer Kitten {3}{U}; Emergency Phytomedic // Seed Suture {G/W} // {G/W}; Berta,
  Wise Extrapolator {2}{G}{U}. Colour identity WUG (Phytomedic's hybrid counts as both green and
  white, so Berta as commander cannot run it). Total MV 9. About $35.48. Adventurous Eater // Have a
  Bite ({B}: same effect) gives a Sultai version.
- **Text that matters.** Seed Suture ({G/W} sorcery): "Put a +1/+1 counter on target creature. You
  gain 1 life." Phytomedic enters prepared. Berta: "Whenever one or more +1/+1 counters are put on
  Berta, add one mana of any color" (not a mana ability; uses the stack).
- **Loop:** main phase, {G} floating. (1) Cast Seed Suture's copy for {G} targeting Berta; Kitten
  triggers. (2) Kitten blinks Phytomedic, which returns prepared. (3) Seed Suture resolves: counter
  on Berta, gain 1. (4) Berta's trigger: add {G}. Stack empty, go to 1. Net 0 mana, +1 counter,
  +1 life. Increment never fires (1 mana is not greater than Berta's power 1 or toughness 4).
- **Produces:** infinite lifegain and lifegain triggers, an arbitrarily large Berta, infinite storm
  count, magecraft and ETB/LTB of Phytomedic. Break-even on mana. Adding Graduation Day ({W};
  Repartee puts a second counter on Berta per targeted spell) makes it net +1 mana per pass:
  infinite mana in four cards.
- **Novelty: variant** of Emergency Phytomedic + Displacer Kitten + Crystalline Crawler
  (1170-2060-8165), Berta standing in for Crawler as the counter-to-mana piece (Spellbook already
  treats them as lookalikes in its Agatha's Soul Cauldron + Farmstead Gleaner lines).
  `card:"Berta, Wise Extrapolator" card:"Displacer Kitten"` → 0; `card:"Adventurous Eater"` → 5
  variants, none with Berta or Crawler.
- **Confidence:** high on the loop; low value (break-even, colours exclude Berta as commander).

---

## 5. Spiritcall Enthusiast + Storm-Kiln Artist + Birgi, God of Storytelling (variant; break-even)

- **Pieces:** Spiritcall Enthusiast // Scrollboost {2}{W} // {1}{W}; Storm-Kiln Artist {3}{R};
  Birgi, God of Storytelling {2}{R} (or Electro, Assaulting Battery {1}{R}{R}). Colour identity RW.
  Total MV 10. About $27.54 with Birgi ($25.39 + $1.93 + $0.22), $5.84 with Electro.
- **Text that matters.** Spiritcall: "Whenever one or more tokens you control enter, this creature
  becomes prepared." Scrollboost ({1}{W} sorcery): "One or two target creatures each get +2/+2
  until end of turn." Storm-Kiln: "Magecraft — Whenever you cast or copy an instant or sorcery
  spell, create a Treasure token." Birgi: "Whenever you cast a spell, add {R}. Until end of turn,
  you don't lose this mana as steps and phases end."
- **Loop:** main phase, Spiritcall prepared, {1}{W} available. (1) Cast Scrollboost's copy;
  Spiritcall becomes unprepared; Birgi and Storm-Kiln trigger. (2) Birgi: add {R}. (3) Storm-Kiln:
  a Treasure enters, so Spiritcall's trigger makes it prepared again. (4) Scrollboost resolves.
  Next pass pays {1} with Birgi's {R} and {W} by sacrificing the Treasure. Net 0 mana.
- **Produces:** arbitrarily large +2/+2 pumps on two creatures until end of turn, infinite
  magecraft and storm count, infinite Treasure ETB and artifact-sacrifice triggers. Break-even, so
  it needs an outlet: an evasive or trampling attacker for the pump (Scrollboost is a sorcery, so
  pump before combat), or a storm/magecraft/sacrifice payoff.
- **Limits checked.** Spiritcall's trigger has no once-per-turn clause; the Treasure enters after
  the cast unprepared it, so the re-prepare is never "already prepared" (ruling: a prepared creature
  can't become prepared twice). Scrollboost needs at least one legal target or it doesn't resolve;
  it doesn't matter to the loop (the Treasure and {R} come from cast triggers, which resolve even
  if the spell is countered). Birgi's mana persists through phases.
- **Novelty: variant** of Kykar, Wind's Fury + Storm-Kiln Artist + Spiritcall Enthusiast
  (3581-5195-7515) and Codie + Storm-Kiln + Spiritcall (5195-7515-8208): Birgi or Electro supplies
  the second mana instead of Kykar's Spirit or Codie's copy, which drops the deck to two colours.
  `card:"Spiritcall Enthusiast" card:"Birgi, God of Storytelling"` → 0; with Electro → 0.
- **Commanders:** Birgi or Electro themselves are legendary; a Boros spells commander. 
- **Confidence:** high on the loop; modest value.

---

## Near misses

- **Colorstorm Stallion** (Opus: token copy of itself per instant/sorcery with 5+ mana spent; 0
  Spellbook variants). Copies double each 5-mana spell, but nothing in the keyword pool turns
  tokens into mana. With Cryptolith Rite (hasty tokens tap for any colour) and a repeatable 5-mana
  spell (Searing Touch with buyback, {4}{R}) it goes exponential, but needs about 12 mana of
  start-up (passes return 1, 2, 4, 8). Missing piece: a 5+-mana instant/sorcery that recurs for
  free, or tokens that make mana on entering in a colour.
- **Displacer Kitten + Elite Interceptor + Topiary Lecturer**: Rejoinder untaps Lecturer ({T}: {G}
  equal to power), but Rejoinder needs {W} and Increment stops growing Lecturer at power 2 off a
  2-mana spell. Missing: a {G}→{W} converter (or use Bloom Tender, combo 2).
- **Abigale, Poet Laureate** (prepared on every creature spell; 0 variants): Heroic Stanza only puts
  a counter, so Abigale is a payoff for creature-cast loops, not a loop. Missing: a counter-to-
  creature-cast piece.
- **Skycoach Conductor + Biblioplex Tomekeeper**: All Aboard blinks Tomekeeper, whose ETB
  re-prepares Conductor, for {U} a pass; nothing in the pair makes blue mana (Spellbook has the
  Storm-Kiln and Earthcraft closers).
- **Codie + Elite Interceptor + Bloom Tender** (no Kitten): Codie's WUBRG re-prepare costs 5 and
  Rejoinder 2; Codie's copy untaps Codie and Tender for 5 back. Net −2 per pass.

## Five best

1. **Displacer Kitten + Skycoach Conductor + Cloud of Faeries** — new. Mono-blue, instant-speed
   infinite mana: Kitten re-prepares Conductor, All Aboard blinks Cloud to untap two lands, +1 a pass.
2. **Displacer Kitten + Molten-Core Maestro + Strife Scholar** — variant (drops Storm-Kiln from
   Spellbook's 4-card lines). Izzet infinite red mana and Spirits; 6 mana once Maestro has power 5.
3. **Displacer Kitten + Elite Interceptor + Bloom Tender** — new, library-bounded. Bant: Rejoinder
   untaps Bloom Tender for {W}{U}{G}, +1 mana and a card per pass; finish with Thassa's Oracle.
4. **Spiritcall Enthusiast + Storm-Kiln Artist + Birgi** — variant (Birgi/Electro for Kykar/Codie).
   Boros break-even: infinite pumps, magecraft, Treasure triggers.
5. **Displacer Kitten + Emergency Phytomedic + Berta** — variant (Berta for Crystalline Crawler).
   Bant break-even: infinite life and counters; Graduation Day as a fourth card makes it mana.
