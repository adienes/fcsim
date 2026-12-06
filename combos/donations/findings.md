# Findings: donation mirrors (round 7, 2026-12-06)

The seed: known self-directed loops have a watcher that triggers on *you*. Give that watcher (or the
loop's self-harming piece) to an opponent and aim the loop at them. The productive turn was the
inverse: donate a watcher of *opponents* whose effect is a mandatory "you draw". Once donated, your
own permanents dying make the receiving opponent draw, and your opponent-draw payoffs close the loop.
Spellbook was queried on 2026-12-06.

**Brackets** (Wizards' updates of October 21, 2025 and February 9, 2026): the finding has four pieces;
Orcish Bowmasters is a Game Changer, so it is bracket 3 or higher.

One combo passed, narrowly. Spellbook's donation coverage is far larger than the Vilis + Harmless
Offering family: 31 cards carry the feature "Donate a Permanent", so any donor swap is a variant.

## 1. Massacre Girl, Known Killer (donated) + Orcish Bowmasters + Illness in the Ranks + Fateful Handoff (new)

| Piece | Cost | Price | Spellbook variantCount |
| --- | --- | --- | --- |
| Massacre Girl, Known Killer | {2}{B}{B}, legendary creature 4/4 | $0.72 | 0 |
| Orcish Bowmasters | {1}{B}, creature 1/1, flash | $37.56 | 170 (Game Changer) |
| Illness in the Ranks | {B}, enchantment | $0.21 | 0 |
| Fateful Handoff | {3}{B}, sorcery | $0.26 | 70 |

Colour identity B. Total mana value 11. Price $38.75. One Game Changer (Bowmasters). Highest
variantCount 170 (Bowmasters, just over the 150 guide); the other three are 70 or less.

**Text that matters**

- Massacre Girl: "Creatures you control have wither. Whenever a creature an opponent controls dies,
  if its toughness was less than 1, draw a card." Once donated, "you" is the receiving opponent (A),
  and "an opponent" includes you.
- Bowmasters: "When this creature enters and whenever an opponent draws a card except the first one
  they draw in each of their draw steps, this creature deals 1 damage to any target. Then amass Orcs 1."
- Illness in the Ranks: "Creature tokens get -1/-1."
- Fateful Handoff: "Draw cards equal to the mana value of target artifact or creature you control. An
  opponent gains control of that permanent."

**Start.** Massacre Girl and Illness in the Ranks on the battlefield; you control no Army with
toughness 2 or more. Cast Fateful Handoff on Massacre Girl: you draw 4, and opponent A gains control
of her. Then flash in Bowmasters; its ETB pings and amasses, which starts the loop. If Bowmasters is
already out, any 1/1 creature token you create starts it instead.

**Loop, one pass**

1. A Bowmasters trigger resolves: 1 damage to any target, then amass Orcs 1. You control no Army, so a
   0/0 Orc Army is created and gets a +1/+1 counter in the same action. Illness makes it 0/0.
2. State-based check: the Army dies. You are A's opponent, so A's Massacre Girl triggers; its
   last-known toughness was 0, less than 1.
3. The trigger resolves: A draws a card. It isn't A's first draw-step card, so Bowmasters triggers.
4. Go to 1.

Net per pass: A's library −1; 1 damage to any target; one Army enters and dies; no mana.

**Ending it.** The loop is mandatory but ends by itself. When A's library is empty, A's draw draws
nothing, so Bowmasters doesn't trigger; A loses at the next state-based check (CR 704.5b). When A
leaves the game, Massacre Girl comes back to you (CR 800.4a). Because the loop ends, it is not a draw
(CR 104.4b).

**Output, in a four-player game.** One ping per card in A's library, plus one from the ETB: typically
60 to 80 damage, split however you like. A decks out; the pings can kill B outright (40) and most or
all of C, or kill a Laboratory Maniac on A's side.

**Alternate: Kothophed, Soul Hoarder in Massacre Girl's place** ({4}{B}{B}, $0.36, variantCount 0).
"Whenever a permanent owned by another player is put into a graveyard from the battlefield, you draw a
card and you lose 1 life." Rulings 2015-06-22: mandatory, and it doesn't matter who controlled the
permanent. A also loses 1 life a pass, so the loop ends after min(A's life, A's library) passes: about
40 pings, A plus one more opponent dead. Fateful Handoff draws you 6.

**Other swaps.** Engineered Plague naming Army or Virulent Plague for Illness; Harmless Offering,
Donate or Wrong Turn (an instant) for Fateful Handoff.

**Novelty: new.**
- `card:"Massacre Girl, Known Killer"`, `card:"Kothophed, Soul Hoarder"` and `card:"Illness in the
  Ranks"`: 0 variants each (rechecked).
- `card:"Orcish Bowmasters" card:"Illness in the Ranks"` and `… "Massacre Girl, Known Killer"`: 0.
- The closest relative is The Locust God + Liliana, Dreadhorde General + Engineered Plague
  (90-1339-1940), the same pattern with you as the drawer.
- Web searches for Kothophed or Massacre Girl with Bowmasters, Troi, Illness or Engineered Plague found
  only Body of Knowledge lines and card pages.

**Competes with** (mono-black, opponent-draw → ping lines):
- **Krav, the Unredeemed + Orcish Bowmasters + Pitiless Plunderer** (2354-3862-4871, popularity 298):
  same output, 3 cards, mana value 11, $43.99, highest variantCount 3,282.
  - **Wins on:** specificity (170 against 3,282); price; A gains no life; Handoff draws you 4.
  - **Ties on:** mana value.
  - **Loses on:** card count (4 against 3); sorcery-speed setup; hands A a 4/4 menace if the loop
    breaks; can't be stopped once started.
- **Orcish Bowmasters + Peer into the Abyss** (1561-3862, popularity 47,879): 2 cards, mana value 9;
  about half A's library in pings. Beats this line on cards and mana; this line gives about twice the
  pings and decks A.
- Body of Knowledge or Altanak + Bowmasters + a donor: every ping must hit the donated piece.
- **Not beaten outright.**

**Limits checked and rulings.**
- Massacre Girl uses last-known toughness (ruling 2024-02-02).
- Illness: a token that would have toughness 1 enters at 0 and dies, and enters and dies triggers
  still trigger (ruling 2013-01-24).
- Amass creates the 0/0 and adds the counter within one resolution.
- A new Army is made only when you control none, which is why it must die each pass; deathtouch or
  wither on Bowmasters doesn't work, because the target is chosen before the new Army exists.
- No once-a-turn limit. A makes no choice inside the loop: Massacre Girl's trigger has no "may" and no
  target.
- Fateful Handoff's "an opponent" is chosen on resolution, so a hexproof player can be chosen.

**What stops it.** Instant-speed removal on Bowmasters or Illness (if Illness leaves mid-loop, A keeps
Massacre Girl); A sacrificing Massacre Girl; Stifle effects; Narset, Parter of Veils; Platinum Angel
on A's side; Illness also kills everyone's 1/1 tokens, yours included.

**Commander candidates** (identity B): Massacre Girl herself (she comes back when A loses, or goes to
the command zone if she dies); Kothophed; Ob Nixilis, Captive Kingpin (BR) for the Kothophed version.

**Confidence:** high on the loop; medium on its value next to the Krav line.

## Near misses

- **Vilis, Broker of Blood (donated) + Notion Thief + Psychosis Crawler + Fateful Handoff** (UB).
  Handoff draws you 8 and Crawler makes each opponent lose 8; A's Vilis "draws 8", Notion Thief makes
  you draw instead, and each card you draw makes each opponent lose 1. It ends when A dies; choose the
  highest-life opponent as A and all die in one resolution. 0 on Spellbook; every piece under 150;
  $14.23. Misses: 4 cards, mana value 21, Notion Thief is a Game Changer, and A can kill the 3/1
  Notion Thief with Vilis's own -1/-1 ability. Beaten on cards and mana by Vilis + Assault Suit +
  Underworld Dreams.
- **Troi, Winging It + Massacre Girl or Kothophed (donated) + Illness + Fateful Handoff** (WB, no Game
  Changer, $4.13 to $4.49): the same loop with Faeries, your turn only, no pings. Beaten by Peer into
  the Abyss + Underworld Dreams.
- **Oath of Lim-Dûl (donated with Harmless Offering) + Megrim + Mayhem Devil** (BR): each life A loses
  forces a sacrifice (Mayhem Devil pings) or a discard (Megrim deals 2). Oath's "other than this
  enchantment" stops A sacrificing it. Wipes A's board and hand; lethal only against small boards.
- **Fateful Handoff + Vilis + Underworld Dreams** (B): not generated although Handoff carries the
  donate feature; beaten by Vilis + Assault Suit + Underworld Dreams.
- Kothophed or Party Dude donated + Smothering Tithe: A may pay {2}.
- Forbidden Crypt donated + Rest in Peace or Bojuka Bog: beaten by Demonic Pact + Harmless Offering.
- Marina Vendrell's Grimoire donated + Megrim or Liliana's Caress: four pieces, one opponent.
- Pariah or With Great Power donated onto your Brash Taunter: needs Fiery Emancipation.

## Beaten outright or known

- Transcendence + any donor (Zedruu + Transcendence); Immortal Coil + Fractured Identity.
- Body of Knowledge, Altanak, Ruric Thar, Old Fat Spider + Bowmasters + a donor.
- Vilis + Underworld Dreams, Razorkin Needlehead, Nekusar, Ob Nixilis the Hate-Twisted, Fate
  Unraveler, Scrawling Crawler or Sheoldred + a donor.
- Harmless Offering + Vilis + Curse of Fool's Wisdom (round 6).

## The bottleneck

A donated watcher hands its choices to the receiver: most self-watchers say "may", target, or let the
receiver pick what to sacrifice, and "each opponent" effects hit you once donated. The usable ones are
opponent-watchers with a mandatory "you draw" (Kothophed, Massacre Girl, Party Dude), and the only
pieces that turn an opponent's draw back into a death are Bowmasters, Troi and Xyris plus a token
shrinker, so every such line has four cards.

Sources: https://edhrec.com/combos/kothophed-soul-hoarder ;
https://commanderspellbook.com/combo/700-1844-3862 ; https://edhrec.com/combos/dimir/700-2770-3862
