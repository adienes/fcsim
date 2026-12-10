# Zellix and the Sands of Time: strategy (2026-12-07)

The owner asked for a stax combo deck in B, UB or WUB, built around this session's finds, with the
bracket 3 limit lifted. The first strategy had Princess Irulan as commander. The owner's response:
"It doesn't have to be irulan. Be creative." That led to Zellix. Their next response: "Cool
strategy. Can you improve it more? Turn 7 is still kinda slow". The second revision answered that:
- It corrected the simulation, which had been too optimistic.
- It added the speed that measured as worth its slots.
- It said what limits the speed.

Then: "How can we improve the zellix deck? Be creative", and "Keep looking. Be tenacious and
thorough". The third revision is the result of that search. Then: "Is vohar, vodalian desecrator
another good option?" It is the faster commander; see "Vohar instead of Zellix and Scion". Then:
"Also aren't there a bunch of artifact tutors? ... Why do we need blue sun's zenith? BTW another win
con could be mathemagics". See "Why the Zenith" and "More artifact tutors". Then: "How else can we
improve the deck? Make it a stronger lockout?" See "A stronger lock". Then: "this vohar list is
too expensive and too many GCs. do you think you can try to keep it as fast and strong, but cut out
some of the top tutors? and for example we could add in the hullbreaker horror combo with sol ring
and such". See "The budget list". Then: "you can keep _some_ gcs, just not the $1000 ones. I already
own the tutors in anhelo.txt if you want to steal those to this deck". See "Three Game Changers
back".

Every card text and rules claim below was read from the local data. The numbers come from
`scripts/goldfish.py`.

## The budget list

The budget list costs about $690 and has no Game Changers; `vohar/current.txt` is now that list
with three Game Changers back (the next section). The list it
replaced (commit b8c0e37) cost about $8,900 and had 12. Five of its reserved-list cards made up
$7,100 of that: Mishra's Workshop, Underground Sea, Mox Diamond, Grim Monolith and Transmute Artifact. Prices
are from the card data and, for cards it has no price for, the cheapest paper printing on Scryfall.

**Out (25 cards):**
- **The 12 Game Changers:** Mana Vault, Grim Monolith, Chrome Mox, Mox Diamond, Ancient Tomb,
  Mishra's Workshop, Demonic Tutor, Vampiric Tutor, Imperial Seal, Mystical Tutor, Force of Will and
  Fierce Guardianship.
- **The other reserved-list cards:** Underground Sea, Transmute Artifact and Scorched Ruins.
- **Ten more lands:** the seven fetches, Prismatic Vista, Mana Confluence and City of Brass. The last
  two cost a life each time they tap, so on every pass of the loop.

**In:**
- **Tutors, the best five of a screen:** Scheming Symmetry, Wishclaw Talisman, Transit Mage, Scour for
  Scrap and Diabolic Tutor. Step Through took the eleventh slot.
- **Mana and the Hullbreaker line:** Thran Dynamo, Hullbreaker Horror and Ornithopter.
- **Protection:** An Offer You Can't Refuse and Spell Pierce, in place of the two Forces.
- **Lands:** Lotus Field, Dimir Aqueduct and six cheap duals, plus four Islands and two Swamps.

The lock and protection suite keeps its 20 slots.

### Measured

`goldfish.py`, 20,000 games a version, seeds 1 and 2:

| Version | Price | Game Changers | Win by round 5 | 6 | 7 | 8 |
| --- | --- | --- | --- | --- | --- | --- |
| The list it replaced (`vohar-v3lock4+pilot`) | ~$8,900 | 12 | 20% | 54–55% | 79% | 89% |
| The budget list (`vohar-final+pilot+step`) | ~$690 | 0 | 6–7% | 34% | 71% | 87% |
| + Ancient Tomb (`+tomb`) | +$125 | 1 | 9% | 39–40% | 73–74% | 87–88% |
| + Mana Vault and Ancient Tomb (`+vault+tomb`) | +$235 | 2 | 11% | 41–42% | 74–75% | 87–88% |
| + Mana Vault, Ancient Tomb and Demonic Tutor (`+vault+tomb+demonic`) | +$300 | 3 | 12% | 44% | 75% | 88% |

Each Game Changer added back takes the place of the weakest fill: Step Through, then Diabolic Tutor,
then Scour for Scrap. Ancient Tomb takes a land's place.

- **A round slower at the fast end, within 2 points by round 8.** The cut fast mana is what bought rounds 5
  and 6.
- **Each card in the screen alone was worth 0 to 4 points** of win-by-round-6. The screen filled the
  five freed tutor slots one card at a time, over a base with them blank: 26% by round 6, 60% by
  round 7.
  - Scheming Symmetry: +4.
  - Wishclaw Talisman: +3.
  - Transit Mage, Scour for Scrap, Diabolic Tutor and Cruel Tutor: +1 to +2.
  - Thran Dynamo and a third two-mana rock: +1.
  - Trinket Mage, Diabolic Intent, Jeweled Lotus, Etherium Sculptor and Springleaf Drum: 0.
  - Cruel Tutor scored the same as Diabolic Tutor at twenty times the price.
  - Scheming Symmetry and Wishclaw Talisman each hand an opponent a tutor too. A goldfish can't count
    that cost.
- **Hullbreaker Horror adds about 1 point to the goldfish.** The deck finds Sands first, and the
  Hullbreaker line needs four pieces and about nine mana. Its value is elsewhere:
  - **A win without Sands:** Sol Ring or Mox Amber, with any other of Sol Ring, Mox Amber, Basalt
    Monolith and Ornithopter, makes infinite mana and casts, and Walking Ballista spends it. This
    matters once an opponent removes Sands, which a goldfish never does.
  - **Protection:** it has flash and can't be countered. While it is out, each spell you cast can
    return an opponent's spell to their hand.
- **Mox Amber ($82) is the priciest card left.** It makes mana only with Vohar on the battlefield, and
  it is half of the Hullbreaker loop.
  - Other cards over $25: Mana Drain, Force of Negation, Urza's Saga, Lotus Petal, Otawara, Tangle
    Wire, Tezzeret the Seeker and Grim Tutor. They come to about $280.

## Three Game Changers back

`vohar/current.txt`: the budget list less Step Through, Diabolic Tutor and an Island, plus Demonic
Tutor, Vampiric Tutor and Ancient Tomb. It costs about $935, or about $870 with the Demonic Tutor the
owner has. It has three Game Changers. The owner's Anhelo list (`examples/anhelo.txt`) has three
tutors in these colours: Demonic Tutor, Diabolic Intent and Dark Petition. Only Demonic Tutor made a
difference.

Measured with `goldfish.py`, 20,000 games a version, seeds 1 and 2. Each version starts from the budget
list with Demonic Tutor in Step Through's place. Each Game Changer then takes the place of the
weakest fill: Diabolic Tutor, then Scour for Scrap, then Thran Dynamo, then Transit Mage. Ancient Tomb
takes an Island's place.

| Version (`vohar-own+pilot+...`) | Adds | Game Changers | Win by round 5 | 6 | 7 | 8 |
| --- | --- | --- | --- | --- | --- | --- |
| The list it replaced (`vohar-v3lock4+pilot`) | | 12 | 20% | 54–55% | 79% | 89% |
| The budget list (`vohar-final+pilot+step`) | | 0 | 6–7% | 34% | 71% | 87% |
| Demonic Tutor | $0 (owned) | 1 | 7% | 37% | 73% | 88% |
| + Ancient Tomb | $125 | 2 | 10% | 41–42% | 75–76% | 88–89% |
| **+ Ancient Tomb, Vampiric Tutor: the list** | $177 | 3 | 11–12% | 44–45% | 76% | 89% |
| + Ancient Tomb, Mana Vault | $235 | 3 | 12% | 44% | 75–76% | 88% |
| + Tomb, Vault, Vampiric | $287 | 4 | 13% | 46–47% | 76% | 87–88% |
| + Tomb, Vault, Vampiric, Imperial Seal | $442 | 5 | 14–15% | 49% | 77% | 88% |
| + Tomb, Vault, Vampiric, Seal, Chrome Mox | $606 | 6 | 16% | 50% | 76–77% | 87% |

- **One at a time, over Demonic Tutor alone (37% by round 6):**
  - Ancient Tomb: 41–42%.
  - Mana Vault, Imperial Seal and Vampiric Tutor: 39–40%.
  - Chrome Mox: 39%.
  - Mystical Tutor: 36%. It took a tutor that finds anything, and finds only instants and sorceries.
- **Diabolic Intent and Dark Petition** measured the same as the Diabolic Tutor or Scour for Scrap
  they replaced: 37% by round 6 and 72–73% by round 7. Dark Petition's spell mastery is modelled
  from the instants and sorceries the loot discards and the tutors cast. Diabolic Intent's fodder is
  Ornithopter, Tezzeret's Simulacrum or a creature tutor's body. The lock creatures are blanks, so
  the model undercounts its fodder.
- **Every version is at 87–89% by round 8.** The Game Changers buy rounds 5 and 6 only. By round 6
  the list gets about half the way back to the old list's 54–55%, and the five-card set most of the
  way.
- **Ancient Tomb's 2 life a tap isn't counted.** Each pass of the loop nets mana without it, so it
  can stay untapped through the loop. The goldfish doesn't model life outside the loop.
- **Why turn 4 or 5 is rare (the owner: "why is this still SO slow? lots of decks even in b3 can win
  turn 5"):** the line needs Sands and a copier from the library and about ten mana. It then waits
  for the next upkeep. Two cheap two-card wins, each added in two lock slots, 20,000 games, seeds 1
  and 2:

  | Version (`vohar-list+pilot...`) | Win by round 3 | 4 | 5 | 6 | 7 | 8 |
  | --- | --- | --- | --- | --- | --- | --- |
  | The list | 0% | 1% | 11–12% | 44–45% | 76% | 89% |
  | + Isochron Scepter, Dramatic Reversal | 0–1% | 4–5% | 17% | 37% | 52% | 60% |
  | + Thassa's Oracle (Consultation as its partner) | 4% | 14% | 30% | 51–52% | 66% | 72–73% |
  | The old list (`vohar-v3lock4+pilot`) | 0% | 2% | 20% | 54–55% | 79% | 89% |
  | The old list + Scepter, Reversal (`vohar-old+pilot+scepter`) | 2% | 9% | 25% | 44% | 56% | 63–64% |

  - **Vohar and Scepter:** Vohar is untapped by each Reversal, so with Scepter he draws the library.
    The simulator now counts that as a win, as it counts Zellix's mill.
  - **The later rounds understate the two-line versions.** The simulated pilot chases whichever line
    is closer and doesn't go back to Sands. That is the same flaw as in "Why it isn't faster".
  - **The early rounds show the ceiling:** turn 3 or 4 needs a cheap two-card win, not Sands.
  - **The owner's choice, given these numbers: "Sands".** The deck stays a Sands-first lock-combo
    deck that wins around rounds 6–7. Thassa's Oracle stays out, and the list goes to the pod
    playtest as it is.

- **Vohar's sacrifice (the owner: "Don't forget about vohar's sacrifice ability which lets us eg
  tutor twice"):** "{2}, Sacrifice Vohar: You may cast target instant or sorcery card from your
  graveyard this turn", at sorcery speed, the spell then exiled. The simulation had left it out.
  - **Now modelled:** cast tutors go to the graveyard, and command tax applies (Vohar costs {4}
    after one sacrifice).
  - **Which tutors can be recast:** eleven in the list. Perplex, Muddle the Mixture and Clutch of
    the Undercity search only when transmuted from the hand.
  - **The pilots:**
    - `+sac`: sacrifice whenever a piece is missing and no tutor in hand finds it.
    - `+saclast`: the same, only for the last missing piece.
    - `+sacplan3`: sacrifice only if playing on to the end of the turn after next wins sooner than
      not sacrificing, with blank draws (the pilot can't see the library). `+sacplan4` looks a turn
      further.

  Paired runs, the same 6,000 shuffles with and without the ability:

  | Pilot | Games with a sacrifice | Won sooner / later | Won by round 5 | 6 | 7 | 8 |
  | --- | --- | --- | --- | --- | --- | --- |
  | None (the list) | 0 | – | 11.5% | 44.3% | 76.1% | 88.6% |
  | `+sac` | 586 | 176 / 217 | 11.1% | 43.6% | 76.1% | 89.5% |
  | `+saclast` | 553 | 176 / 205 | 11.1% | 43.6% | 76.2% | 89.5% |
  | `+sacplan3` | 242 | 159 / 3 | 11.5% | 45.1% | 77.6% | 89.8% |
  | `+sacplan4` | 332 | 177 / 40 | 11.4% | 44.9% | 77.5% | 90.0% |
  | `+sacplan3`, every tutor recastable (upper bound) | 317 | 203 / 3 | 11.5% | 45.1% | 77.9% | 90.1% |

  20,000 games, seeds 1 and 2, `+sacplan3` against none: round 6 45% against 44–45%, round 7 78%
  against 76%, round 8 90% against 89%.
  - **It's worth 1–2 points from round 6 on, when the pilot chooses its moment.** Sacrificing
    whenever a piece is missing loses more games than it wins.
  - **Why so little:** a second tutor costs {2}, the tutor again and {4} to recast Vohar, about 7–8
    mana. By the end of turn 5, the games not yet won lack mana as often as cards: in about 30%,
    Sands or a copier is in hand but not cast. In 25–26%, one has not been found.
  - **Swapping in tutors that can be recast isn't worth slots:** with every tutor recastable, the
    gain grows by a few tenths of a point.
  - **The primer now states the ability's rules facts**, as it does for Hullbreaker.

- **Pod playtest, three games** (`fcsim pod` with Anhelo, Hearthhull and Gandalf, the primer for Vohar only,
  seeds 606–608; $64.57 in all): Hearthhull won all three, in rounds 6, 9 and 7. Vohar never started the loop.

  | Seed | Rounds | What stopped Sands | What happened to Vohar |
  | --- | --- | --- | --- |
  | 606 | 6 | Countered (An Offer You Can't Refuse), recast with Buried Ruin, then destroyed by Wear in Hearthhull's upkeep. Hearthhull tapped out in response to the Sands trigger, untapped everything, and won that turn | Bounced by Barrin |
  | 607 | 9 | Countered (An Offer You Can't Refuse); Bojuka Bog later exiled it from the graveyard. Vohar had one or two lands in rounds 3–5 | Killed by Mayhem Devil when two Treasures were sacrificed |
  | 608 | 7 | First found in round 6 (Grim Tutor), then countered (Mana Drain) | Bounced by Venser, killed by Toxic Deluge and by Flame of Anor |

  - **Every counter on Sands came during Vohar's own turn.** Tidal Barracuda ("Your opponents can't cast spells
    during your turn") was in hand and castable for three rounds in games 607 and 608, and wasn't cast.
  - **Vohar was the table's main target in most early rounds** (`fcsim pod` tells the other pilots its Gameplan).
  - **Sands in an opponent's upkeep helps a deck that spends mana at instant speed.** It taps out in response to
    the trigger and gets everything back untapped, as Hearthhull did in game 606.

- **The owner chose to try Sands at instant speed** ("yes flash"). Sands that enters in the end step of the
  opponent just before Vohar starts the loop in Vohar's next upkeep, the same upkeep as Sands cast in his main
  phase the turn before. It can be answered only on the stack and in the rest of that end step: no player gets
  priority in an untap step (rule 502.4), and the upkeep trigger is on the stack before anyone gets priority
  (117.3a). Destroying Sands once that trigger is on the stack doesn't stop it or its copies (113.7a). No
  opponent has an upkeep under it first.

  | In | What it does | Price | Out |
  | --- | --- | --- | --- |
  | Final-Word Phantom {2}{U}, flash | "During each opponent's end step, you may cast spells as though they had flash": Sands, a creature copier or Vohar himself | $1.92 | Reality Ripple |
  | Shimmer Myr {3}, flash | "You may cast artifact spells as though they had flash." An artifact, so the artifact tutors find it | $0.40 | Sapphire Charm |
  | Borne Upon a Wind {1}{U}, instant | Spells this turn as though they had flash; draws a card | $1.63 | Vision Charm |
  | Emergence Zone (land) | {1}, {T}, sacrifice it: the same, for this turn | $3.63 | A Swamp: blue was the short colour in the games |

  With Tidal Barracuda and Whir of Invention (an instant that puts Sands onto the battlefield) already in the
  list, that makes six ways. The three cut cards are one-shot phasing, which the goldfish counts as blanks, as
  it does the three new spells, so the goldfish speed is unchanged but for the land; not re-measured. The
  primer states the timing and the mana, in a section only Vohar's pilot sees. The same three seeds replay
  against the same three decks.

  | Seed | Rounds | Winner | Sands | Flash cards drawn | Cost |
  | --- | --- | --- | --- | --- | --- |
  | 606 | 8 | Hearthhull | Onto the battlefield in round 4, in Vohar's main phase, by Tezzeret the Seeker's −4. Anhelo bounced Abstruse Archaic, the only copier, that turn; Gandalf countered it with Delay when it was recast in round 5. Hearthhull found Tear Asunder with Scheming Symmetry and exiled Sands in its round-5 turn | None. Whir of Invention was held three rounds for want of {U}{U}{U} | $36.99 |
| 607 | 7 | **Vohar** | Whir of Invention (X = 4) put it onto the battlefield in the end step of round 7's Hearthhull turn, the turn just before Vohar's; nobody responded. In Vohar's upkeep Gogo copied the trigger again and again, and Tezzeret's Simulacrum, untapped by each copy, drained Gandalf and Hearthhull to 0. Hearthhull had killed Anhelo that turn. Vohar himself had died in round 5 and was not recast; the loop needed neither him nor Blue Sun's Zenith | Shimmer Myr, discarded to Vohar's loot | $21.28 |
| 608 | 8 | Anhelo | Never cast. Vohar kept two lands and had four by round 6; Whir of Invention was held from round 4 with no copier on the battlefield. Hullbreaker Horror resolved in round 7, and Anhelo bounced it in response to the first loop trigger. Anhelo's Crackle with Power (X = 6) took all three players; Vohar's Force of Negation on it was countered. Vohar was cast four times. The game stopped once in round 6 when the table stopped answering, and was resumed | None | $34.69 |

  One win in three, against none in three for the list before, on the same seeds; too few games to call it
  a difference. The win came from the timing, with Whir of Invention, which the list already had. Of the
  four new cards, one was drawn in three games (Shimmer Myr), and none was cast. The loop won without
  Vohar on the battlefield: Tezzeret's Simulacrum ("{T}: Target opponent loses 1 life") is a kill of its own
  with Sands and a copier. Vohar was cast four times in game 608 and had died before the winning upkeep
  in 607. $92.96 for the three.

- **Not measured: Force of Will and Fierce Guardianship.** They are the strongest free counterspells
  in the colours, and Game Changers. A goldfish can't value protection; the pod playtest can.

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

## Vohar instead of Zellix and Scion

**Vohar, Vodalian Desecrator** ({U}{B}, 1/2): "{T}: Draw a card, then discard a card. If you
discarded an instant or sorcery card this way, each opponent loses 1 life and you gain 1 life." He
has no Background, so he is the only commander, and blue-black on his own.

- **The loop is the same.**
  - Each copy of the Sands trigger untaps him, so each pass is a free loot.
  - With lands and rocks making the copy's cost plus {1}, each pass leaves a spare mana. That is
    the same condition Zellix's {1} mill sets.
  - Loot through the library while the mana builds. Then cast **Blue Sun's Zenith** ("Target
    player draws X cards. Shuffle Blue Sun's Zenith into its owner's library.") at each opponent.
  - A player who draws from an empty library loses the next time state-based actions are
    checked, so each opponent is out at once, in your upkeep.
  - The Zenith shuffles itself back, and the loot finds it again. Stop looting before your own
    library runs out.
- **The Zenith takes the 99th card.** One commander means a 99-card library, so the lock and
  protection keep their 16 slots.
- **Before the loop, he loots every turn,** from the turn after he's cast.
  - Under Sands he still loots once a turn: loot in response to your upkeep trigger if he's
    untapped, and the toggle untaps him.
  - That is the command zone digging for the copier in every game, which the oracle runs above
    said it couldn't do.

Measured with the third build and the improved pilot, 20,000 games on each of two seeds (a range
where the seeds differ):

| Version | Win by round 5 | 6 | 7 | 8 |
| --- | --- | --- | --- | --- |
| **Vohar, with Blue Sun's Zenith** | 21% | **58–59%** | **82–83%** | 91% |
| Zellix + Scion (the third build) | 13–14% | 43% | 70–71% | 83% |
| Vohar without his loot before the loop | 17% | 46–47% | 67% | 77% |
| Vohar in the 99 of the Zellix build | 13% | 43% | 71% | 83% |
| Vohar, with Springleaf Drum tapping him for mana instead of the loot | 21% | 58–59% | 82% | 90% |
| Vohar, with a land instead of Springleaf Drum | 21% | 58–60% | 83% | 92% |

- **The loot is the gain.**
  - A two-mana commander alone is worth about 4 points by round 6, then falls behind, as Scion's
    look at two is gone. The loot adds about 12 more.
  - Games not won by round 7 fall from 29% to 18%. No copier found goes from 10% to 6%, and a
    copier in hand not cast from 7% to 4%.
- **In the 99 he is one more card:** 0 to 1 point, like every single card.
- **Springleaf Drum is neutral.** Tapping Vohar for mana measures the same as letting him loot,
  and so does a land in its place.

### Why the Zenith

Vohar's loot draws your library but kills no one, and the loop's mana exists only in your upkeep:
mana empties at the end of each step. So the finisher must be castable at instant speed, or already
on the battlefield. It must also work from wherever it sits in the library, because the loot is
what finds it.

| Finisher | Instant speed | Works from the library | Kills all three | Verdict |
| --- | --- | --- | --- | --- |
| **Blue Sun's Zenith** | yes | yes | yes: it shuffles back and the loot redraws it | The pick |
| Stroke of Genius | yes | yes | one opponent; then it's in the graveyard | A hedge against a countered Zenith |
| Thassa's Oracle | main phase, after the loop | yes | yes | Works: leave one card for your draw step. A Game Changer, and it also wins with Demonic Consultation alone, without Sands |
| Laboratory Maniac, Walking Ballista, Tezzeret's Simulacrum | they act in the loop | no: cast a turn ahead | yes | Ballista and Simulacrum are in the deck as backups |
| Vohar's own drain | yes | yes | no | Under 30 instants and sorceries in the deck, against 40 life |
| Mathemagics | no: a sorcery | — | — | It can't use the loop's mana |

With no finisher, only the backups cast beforehand win: **15% by round 6 and 41% by round 7**,
against 58–59% and 82–83% with the Zenith. That undercounts a little: the loop still draws your
library, and Ballista cast from it wins a later upkeep. Even so, the Zenith is worth about 40
points by round 7 for one slot.

**Mathemagics** ({X}{X}{U}{U} sorcery, "Target player draws 2ˣ cards"):
- **As a finisher**, it needs X = 7, which is 16 mana, to draw out one opponent. It does nothing in
  the upkeep, when the mana is unlimited.
- **Aimed at yourself**, it digs: two cards for 4 mana, four for 6. That is dearer than the tutors.
  It wins only with Laboratory Maniac or Thassa's Oracle, and Vohar's loop already draws your
  library for free.

What changes in play:
- **Blue Sun's Zenith is a spell; Zellix's mill is an ability.**
  - A counterspell stops a Zenith, and a countered Zenith goes to the graveyard instead of
    shuffling back.
  - By then you have looted your library, so your own counterspells are in hand and the mana has
    no limit.
  - Walking Ballista and Tezzeret's Simulacrum on the battlefield stay as backups.
  - A second draw-X spell, such as Stroke of Genius, would cost a lock slot.
- **Demonic Consultation waits for the Zenith.** It would likely exile it, so the simulated pilot
  casts it only once the Zenith is in hand.
- **The loot costs cards in a real game.** The goldfish discards lock and protection cards for free.
  In a real game those cards matter, so the true gain is smaller than measured.
- **Colours:** Vohar needs {U} and {B} on turn 2, where Zellix needed {2}{U}. The simulation
  ignores colours.
- **What still works:** Mox Amber (Vohar is legendary), and Fierce Guardianship stays free.
- **Rona, Herald of Invasion** ({1}{U}, 1/3) loots the same way.
  - Her identity is blue-black from the {B/P} in her transform cost, so she fits the same 99.
  - The simulation can't tell her from Vohar.
  - Her cost is easier to pay with this deck's colourless mana, and she untaps whenever you cast a
    legendary spell.
  - Vohar's extras are the drain, and "{2}, Sacrifice Vohar" to recast a tutor from the graveyard.
- **The other blue-black looters fall short:**
  - Kitsa, Otterball Elite is mono-blue, so the black tutors go.
  - Jace, Vryn's Prodigy transforms once your graveyard holds five cards.
  - Evie Frye, Urza, Powerstone Prodigy and Leonardo da Vinci pay mana for each loot.
  - Arni, Humble Scribe costs three.

## A stronger lock

### What the lock has to do

Under Sands an opponent taps their lands and mana rocks for mana in response to the trigger, and
the toggle untaps them all. So no number of toggles denies mana. Three things do:
- **Tapping after the toggle:** Tangle Wire, Mana Short, Turnabout.
- **Stopping the toggle:** countering your own Sands trigger in that opponent's upkeep. Whatever they
  tapped on their last turn stays tapped for this one: lands, rocks and creatures.
- **Phasing their permanents out:** that is exile for as long as Sands stays.

Measured with Vohar, the third build and the improved pilot (`--variant vohar-v3+pilot`), 20,000
games:

- **The lock has about two rounds to hold.** In won games, opponents take 2.3 rounds of turns with
  Sands out before the win, on average. That is 1 round in 18% of games, 2 in 45%, 3 in 27%, and 4
  or more in 8%. With Zellix it is 2.7 rounds.
- **It has about one spare mana a round.** That is mana left at the end of your turn beyond the
  first copy's. Spending it on the lock doesn't slow the combo: mana spent in an opponent's turn comes back in your
  upkeep. One mana or more is left in 69% of those rounds, two or more in 46%, and three or more in
  30%.
- **It is about three cards deep.** About 18 cards are seen by the winning turn, so one copy of an
  effect is in hand by then in about 18% of won games, three copies in 45%, and six in 69%. These
  are upper bounds: they count tutored cards as seen, and the tutors look for the combo.
- **Slots cost little.** Springleaf Drum has nothing to tap while Vohar loots, so it becomes a lock
  slot for free. Taking two lands and Mox Opal as well costs 2 to 3 points:

  | Lock and protection slots | Win by round 6 | 7 |
  | --- | --- | --- |
  | 16 (the third build) | 58–59% | 82–83% |
  | 17 (Springleaf Drum out) | 58–59% | 82–83% |
  | 19 (and two lands) | 57% | 81% |
  | 20 (and Mox Opal) | 56% | 81% |

So the lock should be cheap, instant-speed and Sands-specific. It has to make each of about three
cards count, inside two rounds.

### The changes

- **Counter your own Sands trigger, more often.** Stifle does it now.
  - In the upkeep of an opponent who tapped out, their turn is gone for {U}.
  - One who held mana back keeps only what they left untapped.
  - It is the strongest thing a single mana does under Sands. More copies:
    - **Consign to Memory** ({U}): "Counter target triggered ability or colorless spell." It also
      stops a removal creature's enters trigger, and a colourless threat.
    - **Tale's End** ({1}{U}): any activated or triggered ability, or a legendary spell, so a
      planeswalker's ability too. Trickbind ({1}{U}, split second) is the same card for this deck.
    - **Defabricate** ({1}{U}): an ability, or an artifact or enchantment spell.
    - Mystical Tutor, Merchant Scroll and Spellseeker can find any of them once the combo is in
      hand.
- **Protect Sands for free or for {U}:**
  - **Force of Negation:** free on an opponent's turn against any noncreature spell, which is most
    artifact removal.
  - **Swan Song** or An Offer You Can't Refuse ({U}).
  - **Buried Ruin** in place of a basic: it returns Sands from the graveyard to your hand.
- **Where the slots come from:**
  - Springleaf Drum, free.
  - Two lands and Mox Opal, if the owner takes the 2 to 3 points.
  - **Teferi, Master of Time** (four mana, one phase-out, then +1s), which the window can rarely
    pay for.
- **Keep Tidal Barracuda and Conqueror's Flail.** Blue Sun's Zenith is a spell, so with Vohar,
  stopping opponents from casting spells on your turn protects the win itself.
- **Tangle Wire is the best lock permanent.**
  - In each opponent's upkeep, order Sands first and Wire second. The toggle gives them their
    lands back, then Wire taps four, then three, then two, and they can't escape it.
  - In the same upkeep, countering Sands's trigger and letting Wire resolve leaves that opponent
    almost nothing.
  - The artifact tutors, and Perplex, Drift of Phantasms and Dimir Machinations (mana value 3),
    can find it once the combo is in hand.

### Measured or read, and set aside

- **Copiers in opponents' upkeeps** (`+copylock`): copying Tangle Wire's or Sands's trigger there
  would lock one opponent a round. It happens 0.02 times a game: the copier is almost always the
  last piece, and the win comes the next upkeep.
- **Paradox Haze on an opponent:** two toggles a turn. Their lands escape both, so it only keeps
  their attackers tapped.
- **Mana Short ({2}{U}), Turnabout ({2}{U}{U}):** they tap all of one opponent's lands after the
  toggle. The window has three spare mana in only 30% of rounds, and countering the trigger does
  much the same for {U}.
- **Echoes of Eternity** ({3}{C}{C}{C}): two Sands triggers a turn hold every opponent's creatures,
  but it costs six.
- **Smokestack, Braids, Cabal Minion, Mana Vortex:** sacrifice in every upkeep, yours included, in a
  deck whose limit is mana.
- **Stun counters:** the blue cards put them on creatures, not lands.
- **Shimmering Efreet:** phasing stops under Sands, so it never phases in to trigger.
- **Nimble Obstructionist:** it counters only abilities you don't control, not your own Sands
  trigger.

## What changed in the third revision

The sweep covered:
- every card that copies a trigger;
- every Background, and every Doctor for Adric;
- Commander Spellbook's Zellix combos;
- every mana source in the colours;
- every extra turn and extra upkeep;
- every card whose drawback Sands erases.

What it found:

1. **One card can't move this deck much.** A card nobody tutors for is in hand by turn 6 in about
   15% of games, so even a strong one is worth a point or two. Every card measured came out at 0
   to 3 points, from a basic land to Savor the Moment. So did taking out any card already in the
   list.
2. **What binds is mana, then finding the copier.** Each oracle run removes one constraint in every
   game:

   | Oracle | Win by round 5 | 6 | 7 |
   | --- | --- | --- | --- |
   | The second version | 8% | 29% | 56% |
   | Sands and Strionic Resonator in the opening hand | 33% | 59% | 76% |
   | +1 mana every turn from turn 1 | 27% | 61% | 79% |
   | +2 mana every turn from turn 1 | 52% | 78% | 87% |
   | The loop in the same turn, with no upkeep wait | 29% | 56% | 73% |

   Only the command zone is there in every game, and it can hold neither: no Background makes mana,
   and Zellix can't share it with a copier (see "Not in the deck").
3. **So the gain comes from slot count and piloting.** The seven open slots go to speed, and the
   pilot plays better:

   | Version | Win by round 5 | 6 | 7 | 8 |
   | --- | --- | --- | --- | --- |
   | **Third version, improved pilot** | 14% | **43%** | **70%** | 83% |
   | Third version, without pilot changes 1 to 3 (see "The pilot") | 11% | 40% | 69% | 83% |
   | Second version, improved pilot | 9% | 33% | 60% | 75% |
   | Second version | 8% | 29% | 56% | 73% |

   On a second seed: 13% / 43% / 71% / 83% against 7% / 29% / 57% / 74%. Seven plain lands in the
   open slots do almost as well (39% and 68%). Which speed card goes in matters less than that
   one does.
4. **The counts are now by round.** Savor the Moment's extra turn falls in the same round, so a win
   in it counts a round early. Without an extra turn, rounds are turns, and every earlier number
   stands.

## What changed in the second revision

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
| Vohar, Vodalian Desecrator | UB | Each copy untaps him: a free loot, which draws the library; then Blue Sun's Zenith | 83% in the third build (Zellix: 70%) | Faster: see "Vohar instead of Zellix and Scion" |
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
| Lands | 35 | Ancient Tomb, Mishra's Workshop, Inventors' Fair, **Urza's Saga**, **Scorched Ruins**, Talon Gates of Madara, Academy Ruins, and blue-black lands |
| Mana rocks | 16 | Sol Ring, Mana Vault, Grim Monolith, Basalt Monolith, Chrome Mox, Mox Diamond, Mox Amber, **Mox Opal**, Thran Turbine, **Springleaf Drum**, Arcane Signet, three Talismans, Mind Stone, Coalition Relic |
| One-shot mana | 3 | Lotus Petal, Dark Ritual, Cabal Ritual |
| Engine | 7 | Sands of Time; Strionic Resonator, Lithoform Engine, Abstruse Archaic, Gogo, Master of Mimicry; Walking Ballista, Tezzeret's Simulacrum |
| Extra turn | 1 | **Savor the Moment** |
| Tutors | 20 | See "Find it" |
| Lock | 9 | The table above, less Talon Gates |
| Protection | 7 | See "Keep it" |

In bold, the third revision's additions, in what were seven open slots.

### Measured

`goldfish.py` plays 20,000 games per version against no opposition. Each version is played by a
greedy pilot: land, mana that pays for itself, then the closest win line. The Sands-first pilot
casts or tutors for Sands before anything else. The pilot holds back the last piece of the line
until it can also leave the first copy's cost open. "Win by turn N" means the line went off on turn
N or earlier. Differences of a point are within the noise.

| Version | Sands by T4 | T5 | T6 | T7 | Win by T5 | T6 | T7 | T8 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **The build above, improved pilot** | 69% | 81% | 87% | 91% | 14% | **43%** | **70%** | 83% |
| Second version, Sands first | 57% | 72% | 80% | 86% | 7% | 29% | 56% | 73% |
| Second version, fastest line | 40% | 58% | 72% | 81% | 7% | 28% | 54% | 71% |
| Second version without Scion's look at two | 57% | 70% | 78% | 83% | 7% | 27% | 52% | 68% |
| Previous build, corrected | 42% | 57% | 67% | 75% | 4% | 17% | 38% | 56% |
| Previous build, as reported before | 43% | 61% | 73% | 83% | 8% | 29% | 53% | 70% |
| Previous build, no tutors | 8% | 10% | 13% | 17% | 1% | 2% | 5% | 8% |
| Previous build, no fast mana | 34% | 51% | 61% | 69% | 0% | 5% | 23% | 43% |
| Irulan, the same packages, fastest line | 8% | 12% | 18% | 22% | 27% | 52% | 71% | 82% |
| Irulan, the same packages, Sands first | 55% | 70% | 81% | 88% | 5% | 19% | 44% | 66% |

What each change to the second version is worth, Sands first:

| Change | Slots | Win by T6 | Win by T7 |
| --- | --- | --- | --- |
| None: the second version | | 29% | 56% |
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

### The seven open slots

Each card measured alone, added to the second version (points of win by round 6 and 7):

| Card | Round 6 | Round 7 | Why |
| --- | --- | --- | --- |
| Scorched Ruins | +3 | +3 | "Sacrifice two untapped lands" for a land that taps for {C}{C}{C}{C}: a land and two more mana in one slot |
| Urza's Saga, in place of a basic | +2 | +1 | A land for three turns. Then chapter III puts "an artifact card with mana cost {0} or {1}" onto the battlefield: Sol Ring, Mana Vault, Mox Opal, Thran Turbine or Springleaf Drum |
| A basic land | +1 | +2 | |
| Springleaf Drum | +1 | +2 | Taps Zellix for a mana every turn. The ruling allows a summoning-sick creature. Under Sands, a Zellix tapped each turn is untapped by each upkeep's toggle, and the loop's first copy untaps him anyway |
| Mox Opal | +1 | +1 | With this many rocks, metalcraft is on by turn 2 or 3 |
| Savor the Moment | +1 | +1 | See below |
| Black Market Connections | 0 | +1 | A Treasure and a card each turn, for 3 life |
| Teferi's Isle | 0 | +1 | Under Sands it stops phasing and taps for {U}{U} every turn, but before Sands it phases out every other turn. No better than a basic |
| Gemstone Caverns, in place of a basic | 0 | 0 | |

**Savor the Moment** ({1}{U}{U}): "Take an extra turn after this one. Skip the untap step of that
turn." Under Sands you skip every untap step anyway. The extra turn's upkeep has its own Sands
trigger, which untaps your lands, rocks and Zellix. So once Sands is down, it is a three-mana Time
Walk.
- **It also starts the loop a round early.** Cast it after the last piece, with the first copy's
  mana still open. The loop goes off in the extra turn's upkeep, before any opponent has a turn to
  answer Sands.
- **It measures only a point,** because one copy is rarely in hand. A pilot that tutors for it once
  the line is done gained nothing more, as the mana for both is rarely there.

### The pilot

Four changes cost no slots and are worth 4 points together by round 6 and by round 7:
1. **Up to turn 3, cast a two-mana rock before a tutor or a piece:** +2. Early mana compounds.
2. **Take the free first mulligan on any hand without fast mana, a tutor or Sands:** +1.
3. **On turns 1 and 2, with no fast mana in hand, tutor for Sol Ring or Mana Vault rather than
   Sands:** +1.
4. **Count Dark Ritual, Cabal Ritual and Lotus Petal in hand toward the first copy's mana.** {B}
   held with Dark Ritual makes {B}{B}{B}, so the last piece can go down a turn sooner: +1 by
   round 5.

### Why it isn't faster

The line costs about 11 mana, then waits for the next upkeep:
- Sands of Time: 4;
- a copier: 2;
- Zellix: 3;
- the first copy: 2, unless Thran Turbine pays it.

In the games the third version hasn't won by round 6, here is what was missing at the end of turn 5
(share of all games):

| Missing | Share |
| --- | --- |
| No copier found | 21% |
| A copier in hand without the mana to cast it | 16% |
| Sands not found | 10% |
| Sands in hand without the mana to cast it | 8% |
| The copier left tapped by Sands | 2% |

There are no more copiers to add (see "Not in the deck"), and every tutor is worth about a point.
In the second version, mana was short in 37% of these games; now it is 24%. A faster deck needs a
cheaper win:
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

### More artifact tutors

There are many more. Tinker would be the best, but it is banned in Commander. Each candidate was
measured in place of one lock or protection card, with Vohar and the third build:

| Card | What it finds | Win by round 6 | 7 |
| --- | --- | --- | --- |
| None (Vohar, the third build) | | 58–59% | 82–83% |
| Transit Mage ({2}{U}, a Wizard) | An artifact of mana value 4 or 5: Sands or Lithoform | 60% | 84% |
| Scour for Scrap ({3}{U} instant) | Any artifact | 59% | 84% |
| Dimir Infiltrator, Shred Memory (transmute, 3) | Mana value 2: Strionic | 59% | 84% |
| Loyal Inventor ({2}{U}) | Any artifact, on top of the library | 59% | 84% |
| Step Through (wizardcycling {2}) | A Wizard: Gogo, Transit Mage, Tribute Mage, Spellseeker | 59% | 83% |
| Dimir Machinations, Drift of Phantasms (transmute, 3) | Mana value 3: Gogo | 59% | 83% |
| Trinket Mage ({2}{U}) | Mana value 1 or less: Sol Ring, Mana Vault, a Mox | 58% | 82% |
| Transit Mage, Step Through and Scour for Scrap together | | 59–60% | 84–85% |
| The same three, with Zellix | | 44–45% (from 43%) | 73–74% (from 70–71%) |

Each is a point at most, and three together are worth one or two points. That is about what a
lock or protection card is worth as a land. With 20 tutors, and with Vohar's loot, finding the
pieces is mostly solved. Zellix, with no loot, gains slightly more.

Also read and set aside:
- Tezzeret, Cruel Captain, Moonsilver Key, Artificer's Intuition, Tolaria West and Dizzy Spell find
  only cheap mana.
- Repurposing Bay, Kuldotha Forgemaster, Transmutation Font, Vexing Puzzlebox and Dyfed are too
  slow.
- Tezzeret, Agent of Bolas, Reality Heist and Muzzio only look at the top of the library.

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

- **Found by the third revision's sweep, and ruled out:**
  - **More copiers:** there are none.
    - Mirror Room's Fractured Realm and Echoes of Eternity make the Sands trigger trigger twice, and
      two toggles cancel.
    - Mister Fantastic is four colours.
    - Aboleth Spawn, Starfield Vocalist, Naban and Krang copy only some triggers.
  - **Commander Spellbook's Zellix combos:** Intruder Alarm with Phenax, and five-card Haunted One
    loops. They are longer than Sands plus a copier, and share none of its pieces.
  - **A copier in the command zone:**
    - Adric is a "Doctor's companion", but no Doctor is black, and none is a Sands payoff.
    - Vhal, Candlekeep Researcher ("{T}: Add an amount of {C} equal to Vhal's toughness") would pay
      the first copy, but can't share the command zone with Zellix. No other commander that takes
      a Background is a cheaper payoff than Zellix.
  - **A Background that makes mana or tutors:** none in blue or black. Scion stays.
  - **Power Artifact or Rings of Brighthearth:**
    - With Grim or Basalt Monolith, either makes infinite colourless mana, and Gogo then copies
      Zellix's mill X times. That wins in the main phase, with no Sands.
    - It measured at no gain. By the time its pieces are together, the Sands line usually is too.
  - **Time Warp and Time Sieve:** a point at most.
  - **Gogo tapping itself for nothing:** Gogo's text says "X can't be 0".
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
- **Thassa's Oracle with Demonic Consultation** (`vohar-v3+pilot+thoracle`): the generic two-card
  win, three mana. It is the one big jump left, and it is not this deck.
  - Chased first, it wins by round 4 in 17–18% of games (against 2–3%) and by round 5 in 36–37%
    (against 21–23%).
  - The simple pilot then neglects Sands, and falls behind from round 6. Kept as a side line
    under the Sands-first pilot, it adds 1 to 2 points.
  - The deck would become the standard Oracle deck with Sands as a backup. Oracle is a Game
    Changer, and the deck already runs twelve.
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

1. **Mulligan** for fast mana, a tutor or Sands: take the free mulligan on any hand without one.
2. **Turns 1 to 3:** a two-mana rock comes before a tutor. With no fast mana in hand on turn 1 or 2,
   tutor for Sol Ring or Mana Vault.
3. **Get Sands first,** then Zellix, then Scion with spare mana, then the cheapest copier you can
   find. Cast Thran Turbine whenever it's in hand. Springleaf Drum taps Zellix, never a copier.
4. **On the last turn of the setup,** leave {2} untapped for the first copy, or {1} with Abstruse,
   unless Thran Turbine is out. {B} with Dark Ritual in hand, or a Lotus Petal cast and held,
   counts.
   - If you can't, hold the last piece a turn. Casting it anyway costs two turns: the next upkeep
     fails, the copier is tapped by the toggle, and the upkeep after that fails too.
   - With {1}{U}{U} more, cast Savor the Moment after the last piece: the loop goes off in the
     extra turn.
5. **Under Sands,** use the phasing cards as removal, and keep a counter for anything aimed at
   Sands. Savor the Moment is a Time Walk now. Counter your own Sands trigger in the upkeep of the
   opponent who tapped out, and order Tangle Wire after Sands in theirs.
6. **The turn after Sands, Zellix and an untapped copier are all down,** the upkeep loop mills the
   table. Spend spare passes on Vodalian Illusionist.

## Not verified

- **Rulings:** Zellix's rulings cover only the Background rules; none touches his ability, which is
  an ordinary {T} ability.
- **The simulation's scope:** no opponents, no colours, no protection. Treat the numbers as
  comparisons between versions, not predictions of real games.

## Files

- `scripts/goldfish.py`: the simulation.
  - `python3 -I goldfish.py --variant zellix-v3+pilot --sands-first` prints the headline row; the
    second version is `zellix-fast`.
  - `--why 5` adds the breakdown of what was missing.
  - `--naive` restores the old upkeep model.
  - Other variants: `zellix` (the previous build), `zellix-fast-moxen` and the like (one package
    removed), `zellix-fast+cantrips` and the like (one added), `zellix-fast+disciple+drum`,
    `zellix-fast+grave`, `zellix-fast+bob`, `zellix-fast+2lands`, `irulan+fast`, `badgey14`,
    `reveka`, `merieke`.
  - Third revision: `zellix-fast+savor`, `+ruins`, `+drum`, `+opal`, `+isle`, `+bmc`, `+power`,
    `+saga+pilot`; `zellix-fast-N+pilot` takes out one card (the list is in the script); `+pilot`,
    `+mull`, `+ramptutorN`, `+rampfirstN` are the pilot changes, and `-oldpilot` the old pilot.
  - Vohar: `vohar-v3+pilot`, `voharnl-v3+pilot` (no loot before the loop), `vohar-v3nz+pilot` (no
    finisher), `vohar-v3+pilot+transit` and the other tutors (`VOHAR_TUTORS`), `+tutors3`,
    `vohar-v3lock1+pilot`, `lock3`, `lock4` (speed slots made lock slots), `+copylock`. Every run
    prints the lock window and the mana left over in it.
    `vohar-v3+pilot+drumcmd`, `vohar-v3land+pilot`, and `zellix-v3+vohar+pilot` (Vohar in the 99).
  - The budget list: `vohar-final+pilot+step`, `+cruel`, `+relic2` and `+blank` (the
    eleventh slot). `vohar-final+pilot+vault+tomb` and the like put Game Changers back.
    `vohar-scr+pilot+KEY` screens one card in the freed slots (`SCREEN`). `vohar-bud*` and
    `vohar-v3lock4hull+pilot` are the first cuts. Every run counts Hullbreaker's wins.
  - Three Game Changers back: `vohar-own+pilot+tomb+vampiric` (the list), and the other sets in
    `OWNED_SETS`; `vohar-own+pilot+petition`, `+intent` and `+intent4` swap in the owner's Anhelo tutors.
  - Vohar's sacrifice: `vohar-list+pilot+sac`, `+saclast`, `+sacplan` (the turn after next counts
    only a win in it), `+sacplan3`; the same keys on `vohar-v3lock4+pilot` and
    `vohar-list+pilot+thoracle`. Each run prints how often Vohar was sacrificed.
- The other files in `scripts/` are the research behind this:
  - `cmdr_*.py`: the commander sweep.
  - `lich_*.py`: the draw-and-drain engine.
  - `tap_payoffs.py`, `sands_ledger.py`: the Sands engine.
  - `sb.py`, `show.py`: Spellbook and card text.
