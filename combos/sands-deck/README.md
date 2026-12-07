# Zellix and the Sands of Time: strategy (2026-12-07)

The owner asked for a stax combo deck in B, UB or WUB, built around this session's finds, with the
bracket 3 limit lifted. The first strategy had Princess Irulan as commander. The owner's response:
"It doesn't have to be irulan. Be creative." That led to Zellix. Their next response: "Cool
strategy. Can you improve it more? Turn 7 is still kinda slow". This revision answers that:
- It corrects the simulation, which had been too optimistic.
- It adds the speed that measured as worth its slots.
- It says what limits the speed.

Every card text and rules claim below was read from the local data. The numbers come from
`scripts/goldfish.py`.

## The idea

**Zellix, Sanity Flayer**, with the Background **Scion of Halaster** as the second commander,
blue-black.

- **Sands of Time is the lock.** It takes away every untap step. With your board built from {T}
  permanents that costs you nothing, and it turns a set of cards one-sided: phasing becomes exile,
  Tangle Wire hits only opponents, and Mana Vault and the Monoliths untap every turn.
- **Zellix is the win.** "{1}, {T}: Target player mills three cards." Each copy of the Sands
  trigger untaps him, so Sands plus any copier mills every opponent out. The combo is two cards in
  the 98, and the third is in the command zone.
- **Scion of Halaster** ({1}{B}) adds black, and with it the tutors. While Zellix is on the
  battlefield, it also replaces your first draw each turn: look at the top two, put one in the
  graveyard, draw the other. It is worth 4 points of win-by-turn-7.

## What changed in this revision

1. **The simulation was too optimistic.** It let the loop start in any upkeep with Sands, Zellix
   and a copier down. Two rules were missing:
   - **The first copy is paid with mana you left untapped the turn before.** Nothing untaps before
     the Sands trigger resolves.
   - **The copier has to be untapped.** Sands toggles an unused copier in each of your upkeeps, so
     one that sat through an upkeep without the loop starts the next one tapped.

   With those rules, the previous build wins by turn 7 in **38%** of games, not the 53% reported.
2. **The faster build** adds:
   - six tutors;
   - Chrome Mox, Mox Diamond, Mox Amber and Lotus Petal;
   - Dark Ritual and Cabal Ritual;
   - **Thran Turbine**, which pays for the first copy;
   - a 31st land.

   It wins by turn 7 in **56%** of games and by turn 6 in 29%: **+18 points** on the corrected
   baseline. 23 slots stay free for the lock and protection.
3. **The limit:** the line costs about 11 mana, then waits for the next upkeep. The section "Why
   it isn't faster" has the breakdown, and what would be faster.

## Choosing the commander

Sands changes a commander in two ways. It erases a "doesn't untap" drawback, or it fires a
"becomes tapped" or "becomes untapped" trigger on every toggle. Each candidate below was tested with:
- the same lands and mana rocks;
- the copiers its colours allow;
- 11 to 14 tutors, as many as its colours offer;
- the corrected model.

| Commander | Colours | What Sands does to it | Win by turn 7 | Verdict |
| --- | --- | --- | --- | --- |
| **Zellix + Scion of Halaster** | UB | Each copy untaps him: mill 3 for {1} | **38%** (56% in the faster build) | Chosen |
| Princess Irulan Corrino | WUB | A payoff that needs a bank or finisher. She draws two for you and two for an opponent | 30% (55% if you skip Sands) | The first plan |
| Badgey, Malicious Glitch | B | Every second copy taps her: each opponent loses 1 | 29% | Mono-black has three copiers, as Gogo is blue |
| Reveka, Wizard Savant | U | Her "doesn't untap" drawback disappears; each copy is 2 damage | 17% | Blue's tutors cost more |
| Merieke Ri Berit | WUB | Untapping destroys the creature she stole, then she steals another | 12% | Not a piece of the win, so the 99 must hold Sands, a copier and a payoff |
| King Macar, the Gold-Cursed | B | Untapping exiles a creature and makes a Gold token | not run | Same shape as Merieke |
| Kilo, Apogee Mind | URW | Being tapped proliferates | not run | Outside the colours asked for |

"Win by turn 7" is with the pilot that gets Sands down first.

**The Irulan trade-off.** Irulan's other lines (Mind Over Matter, Tolarian Kraken, Troi) don't need
Sands, so the upkeep correction doesn't touch them. With the same speed packages, her fastest
line wins by turn 7 in 71% of games, against Zellix's 56%. It does so with Sands down in only 22%
of those games, and every Irulan tap draws an opponent two cards. That deck is faster; it is not
the Sands lock.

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

  The copy untaps all of them; repeat. Mana stays in your pool for the whole upkeep step. Each
  pass costs {1} for Zellix plus {1} (Abstruse Archaic) or {2} (Strionic Resonator, Lithoform
  Engine, Gogo), so your mana sources must make at least {3}.
- **Starting the loop.** Before the first copy resolves, only what you left untapped is available.
  You need {2} open for Strionic, Lithoform or Gogo, or {1} for Abstruse. Otherwise **Thran
  Turbine** pays it: "At the beginning of your upkeep, you may add {C}{C}. This mana can't be spent
  to cast spells." Order its trigger above Sands's. Mana Vault doesn't help: its upkeep untap costs
  {4}.
- **The copier's state.** The copier must be untapped when the trigger goes on the stack.
  - **Cast it after Sands:** it is untapped at the next upkeep.
  - **It sits through an upkeep unused:** the toggle taps it, so it misses the following upkeep.
    Activating it then doesn't help: the original trigger resolves last and taps it again.
  - **Keep it untapped:** copy some other trigger of yours with it, such as Thran Turbine's.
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

## The build

98 cards with the two commanders:

| Group | Count | Cards |
| --- | --- | --- |
| Lands | 31 | Ancient Tomb, Mishra's Workshop, Inventors' Fair, Talon Gates of Madara, Academy Ruins, and blue-black lands |
| Mana rocks | 14 | Sol Ring, Mana Vault, Grim Monolith, Basalt Monolith, Chrome Mox, Mox Diamond, Mox Amber, Thran Turbine, Arcane Signet, three Talismans, Mind Stone, Coalition Relic |
| One-shot mana | 3 | Lotus Petal, Dark Ritual, Cabal Ritual |
| Engine | 7 | Sands of Time; Strionic Resonator, Lithoform Engine, Abstruse Archaic, Gogo, Master of Mimicry; Walking Ballista, Tezzeret's Simulacrum |
| Tutors | 20 | See "Find it" |
| Lock | 9 | The table above, less Talon Gates |
| Protection | 7 | See "Keep it" |
| Open | 7 | |

### Measured

`goldfish.py` plays 20,000 games per version against no opposition. Each version is played by a
greedy pilot: land, mana that pays for itself, then the closest win line. The Sands-first pilot
casts or tutors for Sands before anything else. The pilot holds back the last piece of the line
until it can also leave the first copy's cost open. "Win by turn N" means the line went off on turn
N or earlier. Differences of a point are within the noise.

| Version | Sands by T4 | T5 | T6 | T7 | Win by T5 | T6 | T7 | T8 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **The build above, Sands first** | 57% | 72% | 80% | 86% | 7% | **29%** | **56%** | 73% |
| The build, fastest line | 40% | 58% | 72% | 81% | 7% | 28% | 54% | 71% |
| The build without Scion's look at two | 57% | 70% | 78% | 83% | 7% | 27% | 52% | 68% |
| Previous build, corrected | 42% | 57% | 67% | 75% | 4% | 17% | 38% | 56% |
| Previous build, as reported before | 43% | 61% | 73% | 83% | 8% | 29% | 53% | 70% |
| Previous build, no tutors | 8% | 10% | 13% | 17% | 1% | 2% | 5% | 8% |
| Previous build, no fast mana | 34% | 51% | 61% | 69% | 0% | 5% | 23% | 43% |
| Irulan, the same packages, fastest line | 8% | 12% | 18% | 22% | 27% | 52% | 71% | 82% |
| Irulan, the same packages, Sands first | 55% | 70% | 81% | 88% | 5% | 19% | 44% | 66% |

What each change to the build is worth, Sands first:

| Change | Slots | Win by T6 | Win by T7 |
| --- | --- | --- | --- |
| None: the build | | 29% | 56% |
| Without the six added tutors | −6 | 24% | 48% |
| Without Chrome Mox, Mox Diamond, Mox Amber and Lotus Petal | −4 | 24% | 50% |
| Without Dark Ritual and Cabal Ritual | −2 | 27% | 54% |
| Without Thran Turbine | −1 | 28% | 54% |
| 30 lands instead of 31 | −1 | 28% | 54% |
| Add Brainstorm, Ponder, Preordain and Gitaxian Probe | +4 | 30% | 58% |
| Add Necropotence | +1 | 29% | 57% |
| Add Adric, Mathematical Genius | +1 | 29% | 56% |
| Add Etherium Sculptor | +1 | 29% | 56% |
| Add Scientist Supreme of A.I.M. | +1 | 29% | 56% |
| Add Isochron Scepter + Dramatic Reversal | +2 | 29% | 56% |

What the numbers say:

1. **The tutors and the zero-cost mana carry the build:** 8 and 6 points by turn 7.
2. **The cantrips are the best of what was left out:** +2 for four slots. Take them if the lock
   needs fewer slots than planned.
3. **A mulligan that keeps only hands with fast mana, a tutor or Sands** adds about 1 point. It is
   not in the table, as the simulation's own mulligan keeps any 2 to 5 lands.
4. **Scope:** the simulation ignores colours, opponents and protection. Read the numbers as
   comparisons between versions, not as predictions of real games.

### Why it isn't faster

The line costs about 11 mana, then waits for the next upkeep:
- Sands of Time: 4;
- a copier: 2;
- Zellix: 3;
- the first copy: 2, unless Thran Turbine pays it.

In the games the build hasn't won by turn 6, here is what was missing at the end of turn 5 (share of
all games):

| Missing | Share |
| --- | --- |
| Sands, or the copier, in hand without the mana to cast it | 37% |
| No copier found | 22% |
| Sands not found | 10% |
| The copier left tapped by Sands | 1% |

More cards can't fix the first row. A faster deck needs a cheaper win:
- **Isochron Scepter + Dramatic Reversal** is the stock option. Reversal untaps Zellix and the rocks,
  and the line wins the turn it lands. It measured at no gain: by the time the Scepter pieces are
  found, Sands is usually down. A pilot that chases whichever line is closer did worse, 36% by
  turn 7.
- **Irulan's lines** are faster (71%), but they skip the lock.

### Slots that do two jobs

The owner's next question: "How can we improve the zellix deck? Be creative". The simulation's
answer is that speed has become a slot budget. Any card that adds speed is worth about 1 to 1.5
points of win-by-turn-7 per slot, whether it is a land, a tutor or a clever engine:

| Added to the build | Slots | Win by T6 | T7 | T8 |
| --- | --- | --- | --- | --- |
| None: the build | | 29% | 56% | 73% |
| One, two or three more lands | +1 / +2 / +3 | 30% / 31% / 32% | 57% / 59% / 61% | 75% / 76% / 78% |
| Disciple of Deceit, attacking each turn | +1 | 30% | 57% | 74% |
| Disciple of Deceit + Springleaf Drum | +2 | 30% | 57% | 74% |
| Dark Confidant | +1 | 29% | 57% | 75% |
| Entomb, Reanimate, Animate Dead | +3 | 29% | 56% | 73% |

So the 23 lock and protection slots cost about 30 points of goldfish speed between them. No single
card moves the floor. The way to improve the deck is to fill those slots with cards that do both
jobs. Some already do:
- Chrome Mox turns a lock card into mana.
- Mana Drain counters and ramps.
- Merchant Scroll finds either a counterspell or Whir and Muddle.

These are the ones that would join them.

- **Inspired creatures: Sands fires their untap triggers.**
  - The trigger fires "no matter how the creature becomes untapped" (ruling), including Sands's
    toggle in your upkeep.
  - Springleaf Drum taps one each turn for a mana, and a summoning-sick one too (ruling), so it
    fires every turn from the turn after it lands, with no attack.
  - In the loop, each copy untaps it again.

  | Card | What its untap trigger does | In the loop |
  | --- | --- | --- |
  | **Disciple of Deceit** {U}{B} | Discard a nonland card, find a card of the same mana value. Every lock card stuck in hand becomes half a tutor: a mana-value-2 card finds Strionic or Demonic Tutor, a 4 finds Sands, Pact of Negation (0) finds Walking Ballista | Tutors every time: find Spectral Adversary and March of Swirling Mist, and cast them with the loop's mana |
  | **Siren of the Silent Song** {1}{U}{B} | Each opponent discards a card, then mills one: a discard lock every turn with Drum | The table discards its hands |
  | **Servant of Tymaret** {2}{B} | Each opponent loses 1 life, and you gain it | A third payoff, which wins through a graveyard shuffle or with Zellix removed |
- **Paradox Haze** {2}{U} gives the enchanted player an extra upkeep step each turn. The ruling
  confirms that upkeep triggers fire in both, so Sands toggles that player twice.
  - **On an opponent:** two toggles cancel. Their creatures that attack or tap stay tapped for good,
    so they can't block either. Lands and mana creatures escape by tapping for mana in response.
    The cost is that their own upkeep triggers fire twice.
  - **On you:** an unused copier is never left tapped, and you get two loop windows a turn.
    Zellix mills six or nine a turn, and inspired creatures fire every turn without Drum.
- **Opposition** {2}{U}{U}: "Tap an untapped creature you control: Tap target artifact, creature, or
  land."
  - Zellix's Hive Mind makes a Horror whenever a mill hits a creature card. The ruling lets each new
    Horror tap something at once.
  - In an opponent's upkeep, after Sands's toggle, each of your creatures keeps one of their lands
    or creatures tapped for the turn.
  - In the loop, each copy untaps your creatures, so it taps everything they have.
- **The graveyard as a second hand** (Entomb, Reanimate, Animate Dead, Academy Ruins, Buried Ruin):
  - Entomb plus Reanimate puts Abstruse Archaic into play for {B}{B} and 4 life.
  - Scion's bin feeds it.
  - It brings back a copier that was destroyed.

  No speed in the goldfish; its value is against removal.

The goldfish can't value a lock, so the trade is the owner's. A suggestion: Disciple of Deceit and
Springleaf Drum, Siren of the Silent Song and Paradox Haze in place of the four one-shot cards in the
lock (Reality Ripple, Sapphire Charm, Vision Charm, Stifle). That keeps the build's speed, as
Disciple pays for Drum's slot, and turns four one-time effects into four that repeat every turn.

### Find it

| Piece | What finds it |
| --- | --- |
| Sands of Time (artifact, mana value 4) | <ul><li>**Universal:** Demonic Tutor, Vampiric Tutor, Imperial Seal, Grim Tutor, Lim-Dûl's Vault, Demonic Consultation.</li><li>**Beseech the Mirror:** bargain a spent Mana Vault or a Talisman and cast Sands free.</li><li>**Mana value 4:** Dimir House Guard and Clutch of the Undercity (transmute).</li><li>**Artifact tutors:** Fabricate, Inventors' Fair.</li><li>**Straight onto the battlefield:** Whir of Invention (X = 4, instant), Transmute Artifact, Reshape, Tezzeret the Seeker (−4).</li></ul> |
| Strionic Resonator (mana value 2) | Muddle the Mixture (transmute), Tribute Mage, the artifact tutors, the universal tutors |
| Lithoform Engine (mana value 4) | Dimir House Guard, Clutch of the Undercity, Beseech (free), the artifact tutors, the universal tutors |
| Abstruse Archaic (mana value 4 creature) | Dimir House Guard, Clutch of the Undercity, Beseech (free), the universal tutors |
| Gogo (mana value 3 creature) | Perplex (transmute), Beseech (free), the universal tutors |

The tutors that find tutors:
- **Mystical Tutor** puts any of the instant or sorcery tutors on top.
- **Merchant Scroll** finds a blue instant:
  - Whir of Invention, Muddle the Mixture, Clutch of the Undercity, Lim-Dûl's Vault or Mystical
    Tutor;
  - or a counterspell, when protection is what's missing.
- **Spellseeker** finds an instant or sorcery of mana value 2 or less: Transmute Artifact, Reshape,
  Demonic Tutor, Vampiric Tutor, Imperial Seal, Lim-Dûl's Vault and the rest.

Demonic Consultation exiles the named card if it is in the top six, about one game in fifteen. The
simulation counts that game as lost.

Correction from the version before last: Perplex is {1}{U}{B}, mana value 3, so it transmutes for
Gogo, not for Sands, Lithoform or Abstruse.

### Cast it

- **Fast mana:** Sol Ring, Mana Vault, Grim Monolith, Basalt Monolith, Ancient Tomb, Mishra's
  Workshop. Workshop's mana pays only for artifact spells, which covers most of the engine.
- **Zero-cost mana:**
  - Chrome Mox: imprint a lock or protection card you don't need yet.
  - Mox Diamond: discard a spare land.
  - Mox Amber: makes mana once Zellix, Gogo, Padeem or Teferi is out.
  - Lotus Petal.
- **Rituals:** Dark Ritual and Cabal Ritual. They are instants, so they can also pay for the first
  copy in the upkeep. The simulation doesn't use them that way.
- **Thran Turbine** frees the last turn of the setup from holding back {2}.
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

- **Measured at no gain:**
  - **Adric, Mathematical Genius** ({1}{U}: "{2}{U}, {T}: Copy target activated or triggered
    ability you control"). A fifth copier that the earlier sweep missed. Each copy costs three,
    so the first copy needs {3} held back and each pass {4}.
  - **Scientist Supreme of A.I.M.** Its once-a-turn copy (2 life) untaps a copier Sands left tapped,
    but that is about 1% of games.
  - **Etherium Sculptor.**
  - **Isochron Scepter + Dramatic Reversal.**
  - **Power Artifact and Rings of Brighthearth**, measured in the previous version.
- **Optional:**
  - **The four cantrips,** +2 points.
  - **Necropotence,** +1.
- **Copies that don't loop:**
  - **Peter Parker's Camera:** three film counters, so three copies.
  - **The Peregrine Dynamo:** copies only legendary sources.
  - **Echo, Perceptive Prodigy:** copies only creature sources.
  - **Vantress Visions:** one copy.
- **Banned:** Tinker.
- **Irulan's lines** (Mind Over Matter, Tolarian Kraken + Palladium Myr): ways to untap Irulan;
  Zellix doesn't need them.
- **Troi + Dire Undercurrents, Doom + Demonic Consultation:** +2 points for four slots in the Irulan
  test.
- **Starving Revenant + Lich's Mastery:** a second axis that shares no tutors or protection with the
  engine. A mono-black Badgey build is its home.
- **Horizon Stone:** under plain Sands a land untaps once a round, so the Stone keeps mana without
  adding any.
- **Paradox Haze:** an extra upkeep a turn means two toggles, which keeps a copier's state. It
  comes too late to speed the win.
- **Symmetric phasing and Echoes of Eternity:** Disciple of Caelus Nin, The City on the Edge of
  Forever and Teferi's Realm would phase Sands or your copier out with everything else. Echoes of
  Eternity's two toggles a turn cancel each other.

## Piloting

1. **Mulligan** for fast mana, a tutor or Sands.
2. **Get Sands first,** then Zellix, then Scion with spare mana, then the cheapest copier you can
   find. Cast Thran Turbine whenever it's in hand.
3. **On the last turn of the setup,** leave {2} untapped for the first copy, or {1} with Abstruse,
   unless Thran Turbine is out. If you can't, hold the last piece a turn. Casting it anyway costs
   two turns: the next upkeep fails, the copier is tapped by the toggle, and the upkeep after that
   fails too.
4. **Under Sands,** use the phasing cards as removal, and keep a counter for anything aimed at
   Sands.
5. **The turn after Sands, Zellix and an untapped copier are all down,** the upkeep loop mills the
   table. Spend spare passes on Vodalian Illusionist.

## Not verified

- **Rulings:** Zellix's rulings cover only the Background rules; none touches his ability, which is
  an ordinary {T} ability.
- **The simulation's scope:** no opponents, no colours, no protection. Treat the numbers as
  comparisons between versions, not predictions of real games.

## Files

- `scripts/goldfish.py`: the simulation.
  - `python3 -I goldfish.py --variant zellix-fast --sands-first` prints the headline row.
  - `--why 5` adds the breakdown of what was missing.
  - `--naive` restores the old upkeep model.
  - Other variants: `zellix` (the previous build), `zellix-fast-moxen` and the like (one package
    removed), `zellix-fast+cantrips` and the like (one added), `zellix-fast+disciple+drum`,
    `zellix-fast+grave`, `zellix-fast+bob`, `zellix-fast+2lands`, `irulan+fast`, `badgey14`,
    `reveka`, `merieke`.
- The other files in `scripts/` are the research behind this:
  - `cmdr_*.py`: the commander sweep.
  - `lich_*.py`: the draw-and-drain engine.
  - `tap_payoffs.py`, `sands_ledger.py`: the Sands engine.
  - `sb.py`, `show.py`: Spellbook and card text.
