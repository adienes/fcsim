# Findings: permanents with internal states (round 4)

Session 2026-12-06. Card data is from 2026-11-19. Spellbook counts are `variantCount` from the cards
endpoint, 2026-12-06. Scripts are in `combos/states/scripts/`.

**Bracket rules** (as recorded in `combos/new-cards/findings.md`): brackets 1–2 bar intentional
two-card infinite combos, and lower brackets have "no game-ending combos"; bracket 3 bars cheap early
two-card infinite combos. Every combo below has 4 pieces and costs 12 or more to assemble, so it fits
bracket 3. None of the pieces is a Game Changer, and all are legal in Commander.

## 1. Clive, Ifrit's Dominant + Barbara Wright + Metastatic Evangel + a haste enabler (variant)

**Pieces and cost.** Colour identity RW. Total mana value 12 with Samut; price $7.77.

| Piece | Cost | Price | Spellbook combos |
| --- | --- | --- | --- |
| Clive, Ifrit's Dominant // Ifrit, Warden of Inferno | {4}{R}{R} | $3.28 | 0 |
| Barbara Wright | {1}{W} | $0.57 | 78 |
| Metastatic Evangel | {1}{W} | $0.34 | 38 |
| A permanent haste source | | | template |

Haste sources that work: Samut, Hazoret's Champion ({1}{R}, $3.58, 175 combos); Fervor ({2}{R},
$4.69, 479); Thousand-Year Elixir ({3}, $19.54, 421); Urabrask the Hidden; Tannuk, Steadfast Second
(other creatures).

**Card text**

- Clive: "When Clive enters, you may discard your hand, then draw cards equal to your devotion to
  red. / {4}{R}{R}, {T}: Exile Clive, then return it to the battlefield transformed under its owner's
  control. Activate only as a sorcery."
- Ifrit, Warden of Inferno (legendary enchantment creature — Saga): "I — Ifrit fights up to one other
  target creature. / II, III — Add {R}{R}{R}{R}. If Ifrit has three or more lore counters on it, exile
  it, then return it to the battlefield (front face up)."
- Barbara Wright: "Sagas you control have read ahead. … Doctor's companion"
- Metastatic Evangel: "Whenever another nontoken creature you control enters, proliferate."

**Starting conditions.** Your main phase, stack empty. Clive untapped; Barbara, Evangel and the haste
source on the battlefield. {4}{R}{R} available.

**Loop, with the ledger (pool change after each step)**

1. Activate Clive: pay {4}{R}{R} and tap Clive. Clive is exiled and returns transformed as Ifrit.
   **−6.**
2. Barbara gives Ifrit read ahead. Choose chapter II: Ifrit enters with 2 lore counters, chapter I
   (the fight) is skipped, and chapter II triggers. Evangel also triggers, because Ifrit is another
   nontoken creature.
3. Order the triggers with chapter II on top. It adds {R}{R}{R}{R}. Ifrit has only 2 lore counters,
   so the exile clause does nothing. **−2.**
4. Evangel's trigger resolves: proliferate takes Ifrit from 2 to 3 lore counters, and chapter III
   triggers. Ifrit isn't sacrificed while its chapter ability waits (rule 714.4).
5. Chapter III adds {R}{R}{R}{R}. Ifrit has 3 lore counters, so it is exiled and returned front face
   up as Clive, a new object. **+2.**
6. Clive's enters trigger resolves (optional discard-and-draw), and Evangel's trigger for Clive
   resolves as a spare proliferate. The stack is empty.
7. Clive has haste from the enabler, so go back to step 1.

Net per pass: +{R}{R}, 2 proliferates, 2 cards exiled from the battlefield, Clive and Ifrit each
entering and leaving once, and one optional wheel. The loop is optional and runs at sorcery speed
within one main phase; mana doesn't empty between triggers. Either trigger order in step 3 gives 8
mana: if chapter III resolves first, chapter II still adds four and its exile clause finds no Ifrit.

**Produces:** unlimited red mana, unlimited proliferate, unlimited enters and leaves of two legendary
creatures, and a wheel each pass to dig for an outlet.

**Outlets:** Crackle with Power ({X}{X}{X}{R}{R}, 5X to each of up to X targets) wins at once; Comet
Storm also works. The War Doctor gets a time counter whenever cards are put into exile, and
proliferate adds more (4 a pass), but its attack trigger hits only one target. Proliferate kills any
opponent who already has a poison counter.

**Novelty: variant** of Terra, Magical Adept + Barbara Wright + a haste enabler (Spellbook
1305-4068-6575 and siblings, popularity 308). Both are a legend whose back face is a Saga whose last
chapter makes mana and returns the card front face up. Esper Terra makes 10 mana in one chapter;
Ifrit makes 4 in each of chapters II and III, so it needs a second chapter trigger (Evangel's
proliferate).

- Cards endpoint: Clive 0 (rechecked 2026-12-06), Barbara 78, Evangel 38, Samut 175, Fervor 479, The
  War Doctor 1.
- `card:"Barbara Wright" card:"Metastatic Evangel"`: 0 results (rechecked).
- `card:"Barbara Wright"`: the Terra lines, Legend of Kuruk with blinkers, Three Blind Mice, Heaven
  Sent + Widespread Thieving, Myojin + Knights of Round.
- `card:"Metastatic Evangel"`: Evolution Witness, Aethergeode Miner and Shrieking Drake lines; no
  Saga.
- `ci:rw result:"Infinite colored mana"` and `ci:rw result:"Infinite proliferate"`, by popularity.
- One web search for "Clive, Ifrit's Dominant" "Barbara Wright": only the Terra combo. EDHREC lists
  Clive among cards in Terra + Barbara decks (synergy 12%) but shows no Clive combo.

**Competing combos**

- **Terra + Barbara + haste.** Three cards, but Terra's colour identity is WUBRG (its back face adds
  all five colours), so it is five-colour only.
- **Storm-Kiln Artist + Haze of Rage** (R, 2 cards, popularity 28,144; Storm-Kiln 365). Red mana in
  RW, but it needs three spells already cast this turn.
- **Metastatic Evangel + Aethergeode Miner + Decoction Module** (W, 3 cards). Unlimited proliferate,
  no mana.

**Wins on:** it fits RW, where Terra can't go; Barbara can be a commander with The War Doctor (an RW
Doctor) through Doctor's companion, and the War Doctor is also an outlet; no spell count and no
combat; one loop gives mana, proliferate and a dig.

**Loses on:** 4 pieces against 2; 12 mana value to assemble plus 6 to start; sorcery speed only;
Clive is a 6-drop. A weak sidegrade, not beaten outright: no known RW combo gives both results.

**Limits checked**

- Clive's ability is sorcery speed and needs {T}. Clive returns as a new object, so the haste source
  is needed every pass; the Terra combo needs the same.
- Read ahead on a permanent that enters transformed works (Barbara's ruling; Spellbook's Terra +
  Barbara combo depends on the same interaction).
- Clive's ruling: "You may choose to discard your hand even if your hand contains zero cards." The
  discard and draw are one choice, so declining never forces a draw from an empty library.
- Ifrit's chapters are triggered abilities, not mana abilities, so they use the stack; fine at
  sorcery speed.

**Commander and deck.** The War Doctor + Barbara Wright (RW): exile-and-return Sagas on red devotion,
with Clive, Evangel, Samut or Fervor, and Crackle with Power in the 99. No mono-red card doubles
chapter or legendary triggers, so Clive can't be the commander of this combo.

**Confidence:** high on the loop (same rules as Terra + Barbara); medium on novelty (one web search);
not settled how deep Clive's wheel digs in a real list (devotion is 2 from Clive, plus 1 from Samut).

**Variants**

- **Annie Joins Up instead of Evangel** (GRW; Annie 5 combos). Read ahead chapter III. Ifrit is a
  legendary creature, so chapter III triggers twice: 8 mana for 6. Clive's enters trigger also
  triggers twice. No proliferate.
- **Annie and Evangel together.** Chapters II and III each trigger twice: 16 mana for 6.
- **Mirror Room // Fractured Realm (unlocked) + Evangel, no Barbara** (URW). Chapter and Evangel
  triggers both double, so chapters I, II and III each trigger twice: 16 for 6. Rests on a generic
  piece (Mirror Room, 587 combos).

## Near misses

- **Clive + Barbara + haste alone.** Pays {4}{R}{R} for {R}{R}{R}{R}: −2 a pass. Missing: a second
  chapter trigger. Next search: a mono-red card that doubles chapter or legendary triggers, so Clive
  could be the commander; the regex search found none.
- **Clive + Barbara + Dathon, His Heart Open** (GUR, Dathon 0 combos). Dathon's {2} sorcery ability
  adds a lore counter and turns chapter II into III: 8 for 8, break-even. Clive + Evangel + Dathon
  without Barbara also breaks even.
- **Urabrask // The Great Work + Barbara + Dathon** (GUR; Urabrask 92). Read ahead chapter II makes 3
  Treasures; Dathon's {2} gives chapter III, which returns Urabrask: 3 for 3, break-even, with
  unlimited Treasure and Urabrask enters triggers. Missing: an artifact-enters payoff. Evangel can't
  replace Dathon, because The Great Work isn't a creature.
- **The Celestus + Component Collector** (day/night). Each {3},{T} toggle is untapped by Collector
  and gives 1 life and a loot, but The Celestus taps for only 1: −2 a pass. Breaks even only with a
  trigger doubler and a rock that taps for 3 (4 pieces, no payoff).
- **Summon: G.F. Ifrit.** Chapters III and IV add only {R}.
- **Immovable Rod** (13 combos). Ventures each time it untaps, but no dungeon room makes net mana.
- **Balance of Terror.** Its blink returns at the next end step, so no loop within a turn.

## Best combos

Fewer than five passed.

1. **Clive + Barbara Wright + Metastatic Evangel + haste** (RW). Variant of Terra + Barbara;
   +{R}{R} and two proliferates a pass. Most-used dedicated piece: Barbara, 78.
2. **Clive + Barbara + Annie Joins Up + haste** (GRW). +{R}{R} and two wheels a pass.
3. **Clive + Evangel + Mirror Room // Fractured Realm + haste** (URW). +10 a pass with no Barbara, but
   generic (Mirror Room, 587).
