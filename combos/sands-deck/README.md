# Princess Irulan and the Sands of Time: an Esper stax combo deck (concept, 2026-12-07)

The owner asked for a deck around Abstruse Archaic + Sands of Time and Starving Revenant + Lich's
Mastery, first mono-black, then UB or WUB "for a stax-y combo deck", with the bracket 3 limit lifted.
This is the concept and a first list (`irulan.txt`); nothing has been playtested. Three research
passes (the Sands engine, the draw-and-drain engine, and the WUB commanders) fed it. Every card text
below was read from the local data, and every rules claim was rechecked.

**The deck in three sentences.** Princess Irulan hands an opponent two cards at a time, and the
deck's punishers make every one of those cards cost them life. Sands of Time takes away everyone's
untap step, and Abstruse Archaic turns it into unlimited untaps in your own upkeep, so any {T}
ability you control, Irulan's included, repeats as often as you like. Taxes and rule-setters (one
spell a turn, nothing from the graveyard, nothing on your turn) keep the table from using the gifts.

## Rules that shape the deck

- **Sands of Time:** "Each player skips their untap step. At the beginning of each player's upkeep,
  that player simultaneously untaps each tapped artifact, creature, and land they control and taps
  each untapped artifact, creature, and land they control."
- **Sands doesn't deny lands.** Ruling 2009-10-01: a player may tap lands for mana in response to
  the toggle; that mana lasts only through the upkeep. So an attentive player taps every unused land
  and mana rock in response and gets them all back untapped. Sands really hits creatures with no {T}
  ability that were left untapped (blockers, vigilance attackers): they are tapped for a whole round.
  An earlier message in this session said Sands stops opponents using lands; that was wrong.
- **Sands frees "doesn't untap" cards:** Mana Vault, Basalt Monolith and Forsaken City become plain
  mana sources, and Merieke Ri Berit kills what she stole every round.
- **The copier must end the upkeep tapped.** Each copy of the Sands trigger untaps the copier, so if
  its last activation copies Sands, the original trigger taps it, and the loop runs only every other
  turn. End with one activation that copies a different colourless ability. This list has Coalition
  Relic's charge counter, Temple Bell, Tezzeret's Simulacrum, Scrawling Crawler's upkeep trigger and
  Lux Cannon. Paradox Haze on yourself also fixes it. `copier-gaps/findings.md` entry 3 is corrected.
- **Upkeep mana empties before the draw step.** Coalition Relic banks it: put a charge counter on
  it each pass, and at your first main phase it adds that much mana of any colour.
- **Phasing out is permanent under Sands.** CR 702.26m: "If an effect causes a player to skip their
  untap step, the phasing event simply doesn't occur that turn." Teferi's Reproach and Reality Ripple
  are exile while Sands stays. Your own Teferi's Protection phases Sands out too, which gives you back
  your untap step.
- **You control the Sands trigger in every player's upkeep.** Stifle it in an opponent's upkeep and
  they don't untap. You also control both triggers when Tangle Wire is out, so you order them. In an
  opponent's upkeep, let Sands resolve first, then Wire taps their permanents for the turn. In yours,
  let Wire resolve first, then Sands untaps what it tapped. Under Sands, Tangle Wire is one-sided.

## Commander

| Commander | Colours | Why | EDHREC decks | Spellbook combos |
| --- | --- | --- | --- | --- |
| **Princess Irulan Corrino** (pick) | WUB | {T}: you and a target opponent each draw two. Under the Sands loop it repeats; each activation gains you 2 and costs the opponent 2 (her two "second card" triggers). She starts four of the win lines | 1,842 after one week; none run Sands, Abstruse, Revenant or Mastery | 0 |
| Doctor Doom, Unrivaled | B | {T}: draw, lose 1, win if your library is empty. A piece of Doom + Consultation and of the Sands line; the mono-black build (below) | 1,679 | 1 |
| The Ancient One | UB | {2}{U}{B}: loot and mill an opponent; spends the loop's upkeep mana, and shares descend 8 with Revenant | 3,768 | 0 |
| Mohiam, Imperial Truthsayer | UB | {T}: mill one card from a player; the loop mills a library away. Another new Dune card | 425 | 0 |
| Merieke Ri Berit | WUB | Under Sands she steals and kills a creature every round; with the loop, every creature | 3,088 | 2 |

**Irulan's legality.** She is from Secret Lair x Dune: Balance of Power (on sale 2026-11-30, in stores
2026-12-18). Our local card data predates her and says not legal. Wizards' announcement says the
new-to-Magic Dune cards "will be legal in Commander, Legacy, and Vintage", and live Scryfall lists her
as Commander-legal. `fcsim cards update` should fix the local data. She has no rulings yet.

## Win lines in the list

Every loop on Sands runs in your upkeep and needs each tapping piece to have been under your control
since the turn began (T+1).

| # | Pieces | Timing | What happens | Novelty |
| --- | --- | --- | --- | --- |
| 1 | Sands + Abstruse (or Gogo) + a land + Irulan + Laboratory Maniac or Jace, Wielder of Mysteries | upkeep | Each pass you and the target draw 2; your first draw from an empty library wins | unlisted; Sands has only 4 Spellbook combos |
| 2 | 1 with Psychosis Crawler as the finisher | upkeep | Each pass every opponent loses 2. A table at 40 dies in 20 passes, 40 of your cards | unlisted |
| 3 | 1 with Doctor Doom tapping too | upkeep | 3 cards and 1 life a pass; Doom's tap wins on the empty library | unlisted |
| 4 | Sands + Abstruse + a land + Niv-Mizzet, Ghost Counsel or Tezzeret's Simulacrum (or Leechridden Swamp) | upkeep | A free {T} drain each pass; needs no library | payoffs on the engine; Niv + Sheoldred beats it as a combo |
| 5 | Sands + Abstruse + a land + Temple Bell + Sheoldred | upkeep | Each player draws 1 a pass; every opponent loses 2, you gain 2 | payoff on the engine |
| 6 | Irulan + Mind Over Matter + a finisher (as 1 or 2) | instant | Tap Irulan, discard 1 to untap her: +1 card a pass for you | variant of Loran of the Third Path + Mind Over Matter (1668-4067); not listed |
| 7 | Irulan + Tolarian Kraken + Palladium Myr + a finisher | instant | Kraken's two triggers untap Irulan and the Myr; mana breaks even | variant of Arcanis + Kraken + Myr (890-1029-5028); not listed |
| 8 | Troi, Winging It + Dire Undercurrents, started by Irulan on your turn | your turn | Each Faerie makes an opponent draw, each draw makes a Faerie: decks the table, and every punisher fires on each draw | ours (README row); unlisted |
| 9 | Queza + Lich's Mastery, finished by Lab Man, Jace, Doom or Crawler + Exquisite Blood | instant | Mandatory: empties your library draining 1 a card | Queza + Mastery is listed (679-1786); the Crawler + Blood + Mastery finish is a variant of Crawler + Drogskol Reaver + Blood (444-2384-3966) |
| 10 | Doctor Doom + Demonic Consultation | instant | Tap Doom, exile your library in response, win | ours (README row) |

Krang, the All-Powerful (no Spellbook combos) makes every trigger caused by a draw trigger twice:
Irulan's own, Crawler's, Kraken's, Queza's, Sheoldred's, Underworld Dreams'. It halves lines 2, 5 and
9, and turns line 7 into +2 colourless a pass.

The research's arithmetic (`scripts/lich_ledger.py`): the drain alone (Queza or Revenant with
Mastery) needs a library of about 120 to kill three opponents at 40; a turn-6 library is about 85.
Every drain line needs one of the finishers.

## Locks and value under Sands

- **Merieke Ri Berit:** steal a creature; Sands untaps her in your upkeep, which destroys it. In the
  loop she kills every creature on the table.
- **Icy Manipulator in the loop:** tap every opposing land and creature, so nobody can answer you on
  your turn. Grand Abolisher covers the rest (spells, and artifact, creature and enchantment
  abilities).
- **Lux Cannon in the loop:** three passes for counters, one to destroy a permanent; repeat to clear
  whatever you choose.
- **Paradox Haze on yourself:** two upkeeps, so two Sands toggles a turn. Without any copier, Irulan
  taps three times a round (once in response to each toggle, once later).
- **Teferi's Reproach and Reality Ripple:** phasing that never ends while Sands stays.

## The 100 by role

| Role | Cards |
| --- | --- |
| Commander | Princess Irulan Corrino |
| Sands engine (9) | Sands of Time, Abstruse Archaic, Gogo, Master of Mimicry, Paradox Haze, Coalition Relic, Tezzeret's Simulacrum, Temple Bell, Lux Cannon, Icy Manipulator |
| Irulan untaps and doublers (6) | Mind Over Matter, Tolarian Kraken, Palladium Myr, Thousand-Year Elixir (haste and {1} untap), Illusionist's Bracers (copies her ability), Krang |
| Finishers (8) | Laboratory Maniac, Jace, Wielder of Mysteries, Doctor Doom, Demonic Consultation, Psychosis Crawler, Niv-Mizzet, Ghost Counsel, Troi, Winging It, Dire Undercurrents |
| Draw punishers (7) | Sheoldred, the Apocalypse, Underworld Dreams, Scrawling Crawler, Orcish Bowmasters, Smothering Tithe, Faerie Mastermind, Queza |
| Lich (2) | Lich's Mastery, Exquisite Blood |
| Stax (7) | Tangle Wire, Grand Abolisher, Ethersworn Canonist (one nonartifact spell a turn; most of this deck's engine is artifacts and abilities), Drannith Magistrate, Merieke Ri Berit, Ghostly Prison, Propaganda |
| Removal and protection (11) | Swords to Plowshares, Anguished Unmaking, Vindicate, Teferi's Reproach, Reality Ripple, Toxic Deluge, Counterspell, Arcane Denial, Stifle, Fierce Guardianship, Teferi's Protection |
| Tutors (6) | Demonic Tutor, Vampiric Tutor, Enlightened Tutor, Fabricate, Whir of Invention, Trophy Mage (8 targets at mana value 3: Temple Bell, Tangle Wire, Coalition Relic, Palladium Myr, Scrawling Crawler, Tezzeret's Simulacrum, Thousand-Year Elixir, Basalt Monolith) |
| Ramp (8) | Sol Ring, Arcane Signet, Mana Vault, Basalt Monolith, Talismans of Dominance, Progress and Hierarchy, Fellwar Stone |
| Draw (2) | Rhystic Study, Mystic Remora |
| Lands (33) | shocks, checks, fetches, Raffine's Tower, Arcane Sanctum, Vault of Champions, Reliquary Tower, Mikokoro (Temple Bell's ability on a land, for {2}), Forsaken City, Leechridden Swamp, 11 basics |

`fcsim deck check`: 33 lands, average mana value 3.0, keeps the first seven in 56% of shuffles,
Irulan castable by turn 4 in 85%. The only error is Irulan's stale legality.

## How a game goes

1. **Turns 1–3.** Rocks, Remora or Rhystic, and a cheap rule-setter: Canonist, Abolisher, Drannith.
2. **Irulan.** Tap her on an opponent's turn, after their draw step. Your two draws are usually your
   first and second that turn (+2 life), and theirs is at least their second (−2). With Sheoldred out that
   is −6 for them and +6 for you a tap; with Dreams or Scrawling Crawler, −4.
3. **Sands of Time** once Abstruse is ready, or earlier as a stax piece if your creatures all have
   {T} abilities (they ignore the toggle). Tangle Wire is one-sided once Sands is out.
4. **Win** in your upkeep with lines 1–5, or at instant speed with 6, 7, 9 or 10. Fabricate, Whir and
   Trophy Mage find the artifacts; Enlightened Tutor finds Sands, Mastery, Mind Over Matter and the
   enchantment punishers.

## Power and price

- **10 Game Changers** (Bowmasters, Tithe, Drannith, Fierce Guardianship, Teferi's Protection,
  Demonic, Vampiric and Enlightened Tutor, Mana Vault, Rhystic Study) and several two-card wins: a
  bracket 4 deck, as the owner allowed.
- **$1,149** in the local prices, plus Irulan (foil about $37) and Demonic Consultation (no price in
  the data). Eleven cards make up $700: Mana Vault 110, Sheoldred 99, Rhystic 68, Demonic 66, Fierce
  Guardianship 66, Tithe 61, Vampiric 52, Mind Over Matter 48, Teferi's Protection 47, Doom 43,
  Exquisite Blood 43.
- **Cheaper swaps:**
  - Mana Vault → Thran Dynamo ($4).
  - Sheoldred → Fate Unraveler ($3).
  - Demonic Tutor → Diabolic Tutor ($2).
  - Exquisite Blood → Sanguine Bond ($6; a different direction, gain → loss).
  - Mind Over Matter → Pemmin's Aura ($8; {U} an untap, so it needs the loop's mana).
  - Fierce Guardianship → Swan Song; Vampiric Tutor → Diabolic Tutor or cut.
- **Notion Thief** (Game Changer) is left out on purpose: it turns Irulan into "you draw four", but
  it cancels the punishers and Troi's loop. It belongs in a pure Lab Man version.

## The mono-black version: Doctor Doom, Unrivaled

The tightest combo commander, and the owner's first idea. Core, all read from the local data:

- **Engine:** Sands of Time, Abstruse Archaic, Coalition Relic, Temple Bell, Lux Cannon, Icy
  Manipulator, Tangle Wire, Mana Vault, Basalt Monolith.
- **Doom's lines:**
  - Doom + Demonic Consultation: instant win.
  - Doom + Sands + Abstruse: 1 card and 1 life a pass. Pristine Talisman ({T}: {C}, gain 1) or
    Starving Revenant at descend 8 makes each pass life-neutral.
  - Doom + Mesmeric Orb + Sands + Abstruse: every untap mills a card, so a few passes empty the
    library; Doom's tap wins.
- **Revenant + Lich's Mastery** (the README row), finished by Doom's tap, or by Psychosis Crawler +
  Exquisite Blood (every card drawn costs every opponent 1).
- **Free {T} drains for the loop:** Tezzeret's Simulacrum, Blightspeaker ($0.07), Leechridden Swamp,
  Endbringer (1 damage a pass).
- **Punishers:** Sheoldred, Underworld Dreams, Fate Unraveler, Scrawling Crawler, Bowmasters; Gul
  Dukat and Bloodletter of Aclazotz double a turn's drain.
- **Creature control:** Royal Assassin and King Macar (inspired: Sands untaps him every round he
  attacked).

What mono-black loses: Irulan's group draw, Troi, Mind Over Matter, Kraken, the phasing exile, and
the white rule-setters. It is the leaner, faster combo deck; Irulan's is the stax deck.

## Not verified

- **Krang's novelty:** no web search was made for it.
- **Krang and Irulan:** that Krang doubles Irulan's "second card" triggers is a reading of the text.
  She has no rulings yet.
- **Teferi's Protection with Sands:** that your own Protection gives back your untap step (Sands
  phases out with everything else) is a reading of CR 702.26m.
- **Price:** the local prices are from 2026-11-19.

## Files

- `irulan.txt`: the list, in the repo's deck format.
- `scripts/`: the research scripts.
  - `cmdr_*.py`: commanders.
  - `lich_*.py`: the draw-and-drain engine, with the library ledger.
  - `tap_payoffs.py`, `sands_ledger.py`, `facts.py`: the Sands engine.
  - `sb.py`, `show.py`: Spellbook and card-text helpers.
  - Caches are in the session scratchpad.
