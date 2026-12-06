# Seed: role swaps (round 5, 2026-12-06)

**Method.** Two passes found cards with 0–1 Spellbook combos (weighted to 2025–26 releases) that could
fill a known combo piece's role.

1. **Regex roles.** `roles.py` has about 65 roles, each built from popular narrow combos: gain→drain,
   draw-punisher, mill-half, cast→untap, recast-from-exile, end-step-loss, half-life,
   double-lifeloss, plus-counter-on-enter, damage-boost and others.
2. **Ability lookalikes.** `lookalikes.py` splits cards into abilities and normalizes them (own name
   and "this creature" become ~; mana symbols, numbers and colour words become placeholders), then
   compares abilities by word-3-gram Jaccard similarity. `--rare` drops boilerplate abilities;
   `--known-from` limits the known side to pieces of the 1,000 most popular combos of three cards or
   fewer.

For each hit: read the card's text and rulings; list its role partner's Spellbook combos, including
`requires` templates and features; search the web; check dominance with `ci:` and `result:` queries.

**Scripts** (`combos/role-swaps/scripts/`): `sb_allcards.py` (every card with at least one combo, with
variant count, identity, Game Changer flag and features); `sb_top.py` (most popular combos for a
query); `lookalikes.py`; `rx.py` (regex search over normalized text, with counts, prices and Game
Changer flags); `roles.py`; `sb.py` (cached Spellbook client, 3 s apart; cache outside git).

**Pagination note.** Paginate Spellbook's cards endpoint by `ordering=-variant_count,name`. Ordering by
`-variant_count` alone gives unstable offsets: the first run had 836 duplicates and skipped cards. The
fixed run gave 7,563 cards with at least one combo; a card absent from the list has 0.

**Key lessons.**

1. Spellbook relies on feature tags, and new cards lag. Georgiou lacks "Lich", Doctor Strange lacks
   "Doubler - Lifegain", Radioactive Man lacks "Card that Causes a Player to Lose Half Their Life
   Total". Gul Dukat is tagged but has 0 variants, so they are probably waiting for review. Read a
   card's `features` before calling a swap unlisted; a tagged card's variants are effectively known.
2. Template 84 (Repay in Kind) already covers every "don't lose at 0 life" permanent.
3. Popular new legends from the Star Trek and Marvel sets get combo write-ups on Draftsim and mtgrocks
   within weeks; their obvious role swaps are known on the web even when Spellbook lacks them.
4. The real find came from the lookalike matcher, not from regexes: Infernal Captor matched Zealous
   Conscripts at similarity 0.43, an older card with an unusual trigger point.

**Next searches.**

- Other untap or blink triggers that fire from a self-sacrifice (exploit, "when this dies", casualty),
  to pair with Kiki-Jiki, Splinter Twin and other "copy, then untap" engines. Esper Sojourners is the
  only other regex hit.
- Lookalikes of 0-combo pre-2025 cards against Kiki-Jiki and Splinter Twin's features.

**Dead ends and why.**

- Merciful Mandate: Dramatic Reversal is better.
- Kindle the Inner Flame: Electroduplicate is cheaper.
- Tempestra, Dame of Games: each copy costs {2}{R} and an artifact.
- Timeline Culler: costs 2 life each pass.
- Khan, Vengeful Heart + Food Chain: known, and Eternal Scourge is colourless.
- Iron Man + Pensive Professor: known.
- Human Torch + Keen Sense: library-limited, and Human Torch already has 23 combos.
- Payoffs only: Tal Shiar Analyst, Kindlespark Duo, Ark of Hunger, Blastoneuron, Excalibur II.
- Wiccan, Rising Magician: returns at the end step.
- Once each turn: Reg Barclay, Valgavoth.
- The Water Crystal: adds 4 to mills rather than doubling them.
- Space-Time Anomaly: a finisher.
- One mode each: Command Chair, Jefferies Tube, Kimoyo Beads.
- Infernal Phantom: a death trigger, not a persist loop.
- Damage-plus with no loop: Fated Firepower, Hawkeye, Tomik.
- Glacierwood Siege: beaten on colours by Ramunap and Crucible.
- Holo-Engineer: replaces tokens instead of adding them.
- Multiversal Recruitment: a sorcery copy, beaten by Electroduplicate.
- Already catalogued: Kitsune's Technique, Doctor Doom, Iron Man (90 combos), South Wind Avatar.
