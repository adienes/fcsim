# Princess Irulan and the Sands of Time: strategy (2026-12-07)

The owner asked for a stax combo deck in B, UB or WUB, built around this session's finds, with the
bracket 3 limit lifted. Their verdict on the first concept (a 100-card list): too loose and not
strong enough. This version is a strategy, not a list. Each card earns its slot by working with the
others, and consistency is measured, not assumed. Every card text and rules claim below was read
from the local data, and the numbers come from `scripts/goldfish.py`.

## The idea

Two hubs, and everything else feeds one of them.

- **Sands of Time is the lock.** It takes away every untap step. With your board built from {T}
  permanents, that costs you nothing and turns a set of cards one-sided: phasing becomes exile,
  Tangle Wire hits only opponents, and Mana Vault and the Monoliths untap every turn.
- **Princess Irulan is the win.** "{T}: You and target opponent each draw two cards." Every combo
  line is a way to untap her again, so the commander is always one of the pieces. Sands with a
  copier is one of those ways, so the lock and the win share their key card.

## Rules the strategy rests on

- **Sands of Time:** "Each player skips their untap step. At the beginning of each player's upkeep,
  that player simultaneously untaps each tapped artifact, creature, and land they control and taps
  each untapped artifact, creature, and land they control."
- **Lands escape Sands.** Ruling 2009-10-01: a player can tap lands for mana before the toggle, so an
  attentive player gets every land back. Sands taps out creatures left untapped. It is not land
  denial by itself.
- **Phasing out becomes permanent.** CR 702.26m: "If an effect causes a player to skip their untap
  step, the phasing event simply doesn't occur that turn." The Sands ruling (2008-08-01) says so too.
  If Sands leaves the battlefield, everything phased out comes back at its owner's next untap step.
- **The loop.** In your upkeep, with the Sands trigger on the stack: tap your mana and your {T}
  pieces, then copy the trigger. The copy untaps them all; repeat. Abstruse Archaic pays {1} a copy;
  Strionic Resonator, Lithoform Engine and Gogo pay {2}. The last activation must copy a different
  ability, or the copier ends the upkeep tapped and the loop works only every other turn.
- **Upkeep mana empties before the draw step**, so the loop needs an instant-speed outlet or a bank.

## Win lines, by what they add

| Line | Pieces besides Irulan | When | Finish |
| --- | --- | --- | --- |
| Sands loop | Sands of Time + a copier + a payoff | your upkeep, everything down since last turn | Walking Ballista or Tezzeret's Simulacrum alone. With Irulan, a bank (Coalition Relic, or a storage land: Dreadship Reef, Calciform Pools, Mage-Ring Network) lets you draw your library in the upkeep and spend the mana in the main phase. Psychosis Crawler or Laboratory Maniac also wins |
| Mind Over Matter | Mind Over Matter | any time, instant speed | Tap Irulan, discard a card to untap her: +1 card a pass. Discard more to untap lands for mana, then cast Thassa's Oracle |
| Kraken | Tolarian Kraken + Palladium Myr | any time, the Myr since last turn | Irulan's two draws give two Kraken triggers; pay {1} each to untap Irulan and the Myr, which taps for {C}{C}, so mana breaks even |

The Sands loop is a variant of Strionic + Sands (2751-3737). Spellbook has only four Sands combos, and
Irulan has none. Irulan + Mind Over Matter is a variant of Loran of the Third Path + Mind Over Matter
(1668-4067). Irulan + Kraken + Myr is a variant of Arcanis + Kraken + Myr (890-1029-5028). Neither of
the last two is listed with Irulan.

**Cut after testing.** Troi + Dire Undercurrents and Doctor Doom + Demonic Consultation are both our
finds and both work here. Together they raised the turn-7 win rate by 2 points (57% to 59%) for four
slots. Those slots go to protection and phasing instead.

## Consistency

### Measured

`goldfish.py` plays 20,000 games per version against no opposition. The core it models:
- about 30 lands, three of them storage lands;
- 10 mana rocks, Coalition Relic among them;
- Sands, four copiers and four more payoffs;
- Mind Over Matter, Tolarian Kraken and Palladium Myr;
- 14 tutors;
- 33 other slots for the lock, protection and flex.

Each version is played by a greedy pilot: land, mana that pays for itself, then the closest win
line (or Sands first, where noted). The other slots are blanks. "Win by turn N" means the line went
off on turn N or earlier.

| Version | Sands by T4 | T5 | T6 | T7 | Win by T6 | T7 | T8 | T9 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Core, Sands first** | 45% | 61% | 74% | 84% | 18% | 43% | 65% | 80% |
| Core, fastest line | 8% | 13% | 19% | 25% | 38% | 57% | 72% | 83% |
| Sands loop only (no Mind Over Matter or Kraken), Sands first | 45% | 61% | 73% | 83% | 15% | 38% | 61% | 76% |
| Core, no tutors, Sands first | 9% | 12% | 16% | 22% | 3% | 7% | 12% | 19% |
| Core, no fast mana, Sands first | 38% | 51% | 65% | 77% | 6% | 29% | 54% | 71% |
| Core + Mystical Tutor, Merchant Scroll and three cantrips, fastest line | | | | | 40% | 61% | 75% | 85% |

What the numbers say:

1. **The tutors are the deck.** Without them, Sands is down by turn 5 in 12% of games instead of 61%.
2. **Fast mana is worth about 10 points** on Sands by turn 5, and 14 on the win by turn 7.
3. **Irulan's own lines win sooner,** 57% against 43% by turn 7, if you go straight for them. The
   price is that Sands rarely comes down. Pick one per game: Sands first when the table has threats
   to phase away, Mind Over Matter when you can just win.
4. **Cantrips and second-order tutors add only 1–4 points.** They're flex, not core.
5. The simulation ignores colours, opponents and protection. Mind Over Matter's {U}{U}{U}{U} is the
   colour risk.

### Find it

| Piece | What finds it |
| --- | --- |
| Sands of Time (artifact, mana value 4) | Demonic Tutor, Vampiric Tutor, Imperial Seal, Grim Tutor, Enlightened Tutor, Fabricate, Perplex (transmute for mana value 4), Inventors' Fair, and four that put it straight onto the battlefield: Whir of Invention (instant, X = 4), Transmute Artifact (sacrifice a Talisman, {U}{U} plus {2}), Reshape, Tezzeret the Seeker (−4) |
| Copiers | Strionic (mana value 2): Tribute Mage, Muddle the Mixture's transmute, and all artifact tutors. Lithoform (mana value 4): Perplex and the artifact tutors. Abstruse (mana value 4 creature): Perplex and the universal tutors. Gogo: the universal tutors |
| Payoffs | Coalition Relic, Tezzeret's Simulacrum and Palladium Myr are mana value 3 artifacts, so Trophy Mage finds them. Psychosis Crawler and Ballista: artifact tutors (Ballista to hand only; on the battlefield it would be 0/0). The storage lands are land drops |
| Mind Over Matter | Enlightened Tutor and the universal tutors |

Almost every engine piece is an artifact or enchantment, so the same 14 tutors serve all three lines.
Enlightened Tutor finds Sands, Mind Over Matter, two copiers, the Myr and four payoffs.

### Cast it

- **Fast mana:** Sol Ring, Mana Vault, Grim Monolith, Basalt Monolith, Ancient Tomb, Mishra's
  Workshop. Workshop's mana pays only for artifacts, which covers most of the engine.
- **Freed by Sands:** before Sands, Mana Vault and the Monoliths give one burst, which is what lands
  Sands early. Once Sands is out they untap every turn, and Forsaken City is a free any-colour land.
- **Rocks:** Arcane Signet, the three Esper Talismans, Mind Stone, Coalition Relic, Palladium Myr.
  The Talismans double as sacrifice fodder for Transmute Artifact and Reshape.
- **Lands:** about 30, including the three storage lands, Ancient Tomb, Workshop, Inventors' Fair,
  Talon Gates and Academy Ruins. That is many colourless lands for {U}{U}{U}{U}; keep the coloured
  sources at 22 or more.

### Keep it

- **Sands on the stack:**
  - Fierce Guardianship is free while Irulan is on the battlefield.
  - Force of Will, Mana Drain.
  - Or put Sands onto the battlefield with Tezzeret the Seeker's −4: once Tezzeret resolves, only
    an ability counter such as Stifle stops it. Or use Whir at instant speed, at an opponent's end
    step.
- **Sands on the battlefield:**
  - Padeem, Consul of Innovation: your artifacts have hexproof, and you draw in your upkeep while you
    control the highest mana value artifact.
  - Teferi, Time Raveler: opponents can cast spells only at sorcery speed, so no spell touches Sands
    or the loop during your turn. Their abilities still can.
  - Academy Ruins: puts it back on top of your library.
- **Don't protect with phasing.** Teferi's Protection and Clever Concealment phase Sands out too, and
  while it's gone each opponent untaps normally and gets their phased-out permanents back.
- **The loop turn:** Grand Abolisher or Teferi, Time Raveler on the battlefield, or Silence cast in
  your upkeep before you start. Abstruse is a creature: Abolisher stops activated abilities of
  artifacts, creatures and enchantments, and Teferi stops instant-speed removal.
- **Irulan:** Swiftfoot Boots (hexproof and haste). Not Lightning Greaves: its shroud would stop your
  own Mind Over Matter and Kraken untapping her.

## The lock

Each card here does its job without Sands and does it permanently with Sands.

| Card | Without Sands | With Sands |
| --- | --- | --- |
| Teferi's Reproach {2}{W} instant | One opponent's nonland permanents are gone until their next untap step | That opponent's whole nonland board is gone |
| Spectral Adversary {1}{U} flash | {1}{U} per artifact, creature or enchantment, until its controller's next untap step | Permanently; cast with the loop's upkeep mana, it takes everything they have of those types |
| Reality Ripple {1}{U} | Tempo on an artifact, creature or land | Exile, lands included |
| Sapphire Charm / Vision Charm {U} | An opponent's creature / an artifact, until its controller's next untap step | Exile for one mana |
| Divine Smite {1}{W} | An opponent's creature or planeswalker until their next untap step (a black one is exiled outright) | Exile |
| Talon Gates of Madara (land) | {4} from hand at instant speed: phase out a creature | Exile on a land drop |
| Equipoise {2}{W} | Each of your upkeeps, one player's lands, artifacts and creatures beyond your count phase out | A Balance that never undoes, one player each upkeep |
| Tangle Wire | Symmetric | You control both triggers in every upkeep. In theirs, Sands untaps and then Wire taps; in yours, Wire taps and then Sands untaps |
| Stifle | Answers a trigger | Counter an opponent's Sands trigger and they don't untap that turn |

An opponent's own phasing protection, such as Teferi's Protection, also leaves their board phased
out for good.

## Not in the deck, and why

- **Troi + Dire Undercurrents, Doom + Demonic Consultation:** measured at +2 points for four slots.
- **Starving Revenant + Lich's Mastery, Queza and the draw punishers:** a second axis that shares no
  tutors or protection with the Sands engine. The mono-black Doom build is the home for them.
- **Notion Thief:** a good card with Irulan, but it adds nothing to the lock and no line needs it.
- **Horizon Stone:** under plain Sands a land untaps once a round, so the Stone keeps mana without
  adding any. Coalition Relic and the storage lands bank the loop's mana more cheaply.
- **Disciple of Caelus Nin, The City on the Edge of Forever, Teferi's Realm:** their phasing is
  symmetric, and Sands or your copier would phase out with everything else.
- **Echoes of Eternity:** two toggles a turn cancel each other, and {C}{C}{C} is hard to pay.

## Piloting

1. Mulligan for fast mana or a tutor. Sands by turn 4–5 is the goal: 45% by turn 4, 61% by turn 5.
2. Tutor for Sands before casting Irulan. In the simulation that ordering moved Sands by turn 5 from
   53% to 61%, and the turn-7 win stayed about the same (44% to 43%).
3. Under Sands, use the phasing cards as removal and keep a counter for anything aimed at Sands.
4. Then Irulan and the cheapest copier, with Strionic often first because Tribute Mage and Muddle
   find it. The payoff is often a storage land you were going to play anyway.
5. If Irulan and Mind Over Matter are both available, just win.

## Not verified

- **Irulan's rulings:** she has none yet. Her ability is an ordinary {T} ability, so nothing here
  depends on an unusual reading.
- **The simulation's scope:** no opponents, no colours, no protection. Treat the numbers as
  comparisons between versions, not predictions of real games.

## Files

- `scripts/goldfish.py`: the simulation. `python3 -I goldfish.py --variant irulan --sands-first`
  prints the headline row.
- The other files in `scripts/` are the research behind this:
  - `cmdr_*.py`: the commander sweep.
  - `lich_*.py`: the draw-and-drain engine.
  - `tap_payoffs.py`, `sands_ledger.py`: the Sands engine.
  - `sb.py`, `show.py`: Spellbook and card text.
