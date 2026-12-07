# Zellix and the Sands of Time: strategy (2026-12-07)

The owner asked for a stax combo deck in B, UB or WUB, built around this session's finds, with the
bracket 3 limit lifted. The first strategy had Princess Irulan as commander. The owner's response:
"It doesn't have to be irulan. Be creative." So this version starts from the question of which
commander Sands of Time changes the most. Every card text and rules claim below was read from the
local data, and the numbers come from `scripts/goldfish.py`.

## The idea

**Zellix, Sanity Flayer**, with the Background **Scion of Halaster** as the second commander,
blue-black.

- **Sands of Time is the lock.** It takes away every untap step. With your board built from {T}
  permanents that costs you nothing, and it turns a set of cards one-sided: phasing becomes exile,
  Tangle Wire hits only opponents, and Mana Vault and the Monoliths untap every turn.
- **Zellix is the win.** "{1}, {T}: Target player mills three cards." Each copy of the Sands
  trigger untaps him, so Sands plus any copier mills every opponent out. The combo is two cards in
  the 98, and the third is in the command zone. Irulan needed a bank or a finisher as well.
- **Scion of Halaster** ({1}{B}) adds black, and with it the tutors. While Zellix is on the
  battlefield, it also replaces your first draw each turn: look at the top two, put one in the
  graveyard, draw the other.

## Choosing the commander

Sands changes a commander in two ways. It erases a "doesn't untap" drawback, or it fires a
"becomes tapped" or "becomes untapped" trigger on every toggle. Each candidate below was tested with
the same lands and mana rocks, the copiers its colours allow, and 11 to 14 tutors, as many as its
colours offer.

| Commander | Colours | What Sands does to it | Win by turn 7 | Verdict |
| --- | --- | --- | --- | --- |
| **Zellix + Scion of Halaster** | UB | Each copy untaps him: mill 3 for {1} | **53%** | Chosen |
| Princess Irulan Corrino | WUB | A payoff that needs a bank or finisher. She draws two for you and two for an opponent | 42% (59% if you skip Sands) | The previous plan |
| Badgey, Malicious Glitch | B | Every second copy taps her: each opponent loses 1 | 38% | Mono-black has three copiers, as Gogo is blue |
| Reveka, Wizard Savant | U | Her "doesn't untap" drawback disappears; each copy is 2 damage | 27% | Blue's tutors cost more |
| Merieke Ri Berit | WUB | Untapping destroys the creature she stole, then she steals another | 22% | Not a piece of the win, so the 99 must hold Sands, a copier and a payoff |
| King Macar, the Gold-Cursed | B | Untapping exiles a creature and makes a Gold token | not run | Same shape as Merieke |
| Kilo, Apogee Mind | URW | Being tapped proliferates | not run | Outside the colours asked for |

"Win by turn 7" is with the pilot that gets Sands down first.

Rejected on the rules:
- **The Ninth Doctor:** his trigger needs an untap step.
- **Taniwha:** your lands phase out and never return.
- **Vision, Synthezoid Avenger and King of the Oathbreakers:** your own phasing would become
  permanent.

None of these commanders appears with Sands on Commander Spellbook, which lists four Sands combos:
Strionic Resonator, Lithoform Engine, Awakening and Tawnos. The Zellix line is a variant of
Strionic + Sands (2751-3737).

## Rules the strategy rests on

- **Sands of Time:** "Each player skips their untap step. At the beginning of each player's upkeep,
  that player simultaneously untaps each tapped artifact, creature, and land they control and taps
  each untapped artifact, creature, and land they control." You control that trigger in every
  upkeep.
- **Lands escape Sands.** Ruling 2009-10-01: a player can tap lands for mana before the toggle, so
  an attentive player gets every land back. Sands taps out creatures and artifacts left untapped. It
  is not land denial by itself.
- **Phasing out becomes permanent.** CR 702.26m: "If an effect causes a player to skip their untap
  step, the phasing event simply doesn't occur that turn." If Sands leaves the battlefield,
  everything phased out comes back at its owner's next untap step.
- **The loop.** In your upkeep, with the Sands trigger on the stack:
  1. Activate a copier targeting the trigger.
  2. Activate Zellix targeting an opponent.
  3. Tap every land and rock for mana.

  The copy untaps all of them; repeat. Each pass costs {1} for Zellix plus {1} (Abstruse Archaic)
  or {2} (Strionic Resonator, Lithoform Engine, Gogo), so your mana sources must make at least {3}.
- **Milling wins at the draw.** Each opponent loses when they next draw from an empty library.
  Zellix's Hive Mind also gives you a 1/1 Horror for every mill that hits a creature card.
- **Gogo can copy Zellix's ability** as well as the Sands trigger.
- **Backups if Zellix is gone:** Walking Ballista (with the loop's mana) or Tezzeret's Simulacrum
  ("{T}: Target opponent loses 1 life") complete the same loop.
- **Against a graveyard-shuffling card,** finish with Ballista instead of mill.

## The lock

Each card here works without Sands and works permanently with it. All are blue or colourless.

| Card | Without Sands | With Sands |
| --- | --- | --- |
| **Vodalian Illusionist** {2}{U}: "{U}{U}, {T}: Target creature phases out." | One creature, until its controller's next untap step | One creature exiled every turn, since Sands untaps him in your upkeep. During the loop each copy untaps him again, so the winning upkeep also exiles every creature you can pay {U}{U} for |
| Spectral Adversary {1}{U}, flash | {1}{U} per artifact, creature or enchantment, until its controller's next untap step | Permanently. Cast with the loop's mana, it takes every artifact, creature and enchantment |
| March of Swirling Mist {X}{U} | Up to X creatures, until their controllers' next untap steps | Exile; pitch blue cards to cut the cost |
| Teferi, Master of Time | −3 at instant speed: a creature you don't control phases out | Exile, on any player's turn |
| Reality Ripple {1}{U} | An artifact, creature or land, for a turn | Exile, lands included |
| Sapphire Charm / Vision Charm {U} | An opponent's creature / an artifact, for a turn | Exile for one mana |
| Talon Gates of Madara (land) | {4} from hand at instant speed: a creature phases out | Exile on a land drop |
| Tangle Wire | Symmetric | You control both triggers in every upkeep. In theirs, Sands untaps and then Wire taps; in yours, Wire taps and then Sands untaps |
| Stifle {U} | Counters a trigger | Counter an opponent's Sands trigger and they don't untap that turn, lands included |

An opponent's own phasing protection, such as Teferi's Protection, also leaves their board phased
out for good.

Going blue-black loses the white cards the Irulan plan had: Teferi's Reproach, Equipoise and Divine
Smite.

## Consistency

### Measured

`goldfish.py` plays 20,000 games per version against no opposition. The core it models:
- about 30 lands;
- 10 mana rocks;
- Sands, four copiers, and Ballista and Simulacrum as backups;
- 14 tutors;
- 38 other slots for the lock, protection and flex. That's five more than Irulan's deck, because
  the commander is the payoff.

Each version is played by a greedy pilot: land, mana that pays for itself, then the closest win
line. The Sands-first pilot casts or tutors for Sands before anything else. "Win by turn N" means
the line went off on turn N or earlier.

| Version | Sands by T4 | T5 | T6 | T7 | Win by T6 | T7 | T8 | T9 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Zellix + Scion, Sands first** | 43% | 61% | 73% | 83% | 29% | 53% | 70% | 81% |
| Zellix + Scion, fastest line | 30% | 50% | 68% | 80% | 29% | 53% | 70% | 81% |
| Zellix without Scion's look at two | 43% | 60% | 70% | 77% | 28% | 49% | 62% | 70% |
| Zellix, no tutors | 8% | 11% | 15% | 18% | 4% | 6% | 9% | 12% |
| Zellix, no fast mana | 35% | 54% | 67% | 78% | 16% | 41% | 62% | 76% |
| Irulan, Sands first | 43% | 61% | 73% | 84% | 18% | 42% | 64% | 80% |
| Irulan, fastest line | 8% | 12% | 19% | 24% | 40% | 59% | 74% | 84% |

What the numbers say:

1. **With Zellix, the lock and the win are the same line.** Getting Sands first costs nothing: 53%
   by turn 7 either way.
2. **Irulan wins sooner only by skipping the lock.** Her fastest line reaches 59% by turn 7 with
   Sands down in 12% of games, and each tap draws an opponent two cards. The simulation doesn't
   charge her for that.
3. **The tutors are still the deck.** Without them the turn-7 rate falls from 53% to 6%.
4. **Fast mana is worth about 12 points** by turn 7; Scion's look at two is worth 4 by turn 7 and 8
   by turn 8.
5. **Second lines didn't help.** Power Artifact on a Monolith, or Rings of Brighthearth with Basalt
   Monolith, each with Ballista, added nothing measurable: the pilot rarely has reason to choose
   them over Sands.
6. **Scope:** the simulation ignores colours, opponents and protection.

### Find it

| Piece | What finds it |
| --- | --- |
| Sands of Time (artifact, mana value 4) | <ul><li>**Universal:** Demonic Tutor, Vampiric Tutor, Imperial Seal, Grim Tutor.</li><li>**Beseech the Mirror:** bargain a spent Mana Vault or a Talisman and cast Sands free.</li><li>**Mana value 4:** Dimir House Guard (transmute).</li><li>**Artifact tutors:** Fabricate, Inventors' Fair.</li><li>**Straight onto the battlefield:** Whir of Invention (X = 4, instant), Transmute Artifact, Reshape, Tezzeret the Seeker (−4).</li></ul> |
| Strionic Resonator (mana value 2) | Muddle the Mixture (transmute), Tribute Mage, the artifact tutors, the universal tutors |
| Lithoform Engine (mana value 4) | Dimir House Guard, Beseech (free), the artifact tutors, the universal tutors |
| Abstruse Archaic (mana value 4 creature) | Dimir House Guard, Beseech (free), the universal tutors |
| Gogo (mana value 3 creature) | Perplex (transmute), Beseech (free), the universal tutors |

**Correction to the previous version:** Perplex is {1}{U}{B}, mana value 3, so it transmutes for
Gogo, not for Sands, Lithoform or Abstruse. The simulation now models it that way.

### Cast it

- **Fast mana:** Sol Ring, Mana Vault, Grim Monolith, Basalt Monolith, Ancient Tomb, Mishra's
  Workshop. Workshop's mana pays only for artifacts, which covers most of the engine.
- **Freed by Sands:** before Sands, Mana Vault and the Monoliths give one burst, which is what lands
  Sands early. Once Sands is out they untap every turn.
- **Rocks:** Arcane Signet, Coalition Relic, Talismans and Mind Stone. Talismans double as sacrifice
  fodder for Transmute Artifact, Reshape and Beseech's bargain.
- **The commanders are cheap:** Zellix costs three and Scion two, so Zellix is usually out the turn
  before the loop without delaying Sands.

### Keep it

- **Sands on the stack:**
  - Fierce Guardianship is free while you control a commander.
  - Force of Will, Mana Drain, Pact of Negation.
  - Or put Sands onto the battlefield with Tezzeret the Seeker's −4, or with Whir at an opponent's
    end step.
- **Sands on the battlefield:**
  - Padeem, Consul of Innovation: your artifacts have hexproof.
  - Academy Ruins: puts Sands back on top of your library.
- **The loop turn:** Conqueror's Flail (equipped, opponents can't cast spells during your turn) or
  Tidal Barracuda (the same, though it also gives every player flash). These replace the Irulan
  plan's Grand Abolisher, Silence and Teferi, Time Raveler. Neither stops activated abilities.
- **Zellix:** Swiftfoot Boots give hexproof. Haunted One is the alternative Background: whenever
  Zellix becomes tapped, he and your Horrors gain undying until end of turn. He comes back if he
  dies, but summoning-sick, so it saves the card, not that turn's loop.
- **Don't protect with phasing.** Teferi's Protection and Clever Concealment phase Sands out too,
  and while it's gone each opponent untaps normally and gets their phased-out permanents back.

## Not in the deck, and why

- **Irulan's lines** (Mind Over Matter, Tolarian Kraken + Palladium Myr): they were ways to untap
  Irulan, and Zellix's line doesn't need them.
- **Power Artifact and Rings of Brighthearth:** measured at no gain.
- **Troi + Dire Undercurrents, Doom + Demonic Consultation:** +2 points for four slots in the Irulan
  test.
- **Starving Revenant + Lich's Mastery:** a second axis that shares no tutors or protection with the
  engine. A mono-black Badgey build is its home.
- **Horizon Stone:** under plain Sands a land untaps once a round, so the Stone keeps mana without
  adding any.
- **Symmetric phasing and Echoes of Eternity:** Disciple of Caelus Nin, The City on the Edge of
  Forever and Teferi's Realm would phase Sands or your copier out with everything else. Echoes of
  Eternity's two toggles a turn cancel each other.

## Piloting

1. Mulligan for fast mana or a tutor.
2. Get Sands first, then Zellix, then Scion with spare mana, then the cheapest copier you can
   find.
3. Under Sands, use the phasing cards as removal, and keep a counter for anything aimed at Sands.
4. The turn after Sands, Zellix and a copier are all down, the upkeep loop mills the table. Spend
   spare passes on Vodalian Illusionist.

## Not verified

- **Rulings:** Zellix's rulings cover only the Background rules; none touches his ability, which is
  an ordinary {T} ability.
- **The simulation's scope:** no opponents, no colours, no protection. Treat the numbers as
  comparisons between versions, not predictions of real games.

## Files

- `scripts/goldfish.py`: the simulation.
  - `python3 -I goldfish.py --variant zellix --sands-first` prints the headline row.
  - Other variants: `irulan`, `badgey14`, `reveka`, `merieke`, and `zellix-no-tutors` and the like.
- The other files in `scripts/` are the research behind this:
  - `cmdr_*.py`: the commander sweep.
  - `lich_*.py`: the draw-and-drain engine.
  - `tap_payoffs.py`, `sands_ledger.py`: the Sands engine.
  - `sb.py`, `show.py`: Spellbook and card text.
