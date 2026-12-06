# Seed: untagged lookalikes (round 7, 2026-12-06)

**Seed.** Spellbook generates combos from feature tags, so its gaps are cards that do a feature's job
without carrying the tag. Look for the ones that do the job plus something more (as Nimbleclaw Adept's
second target and Infernal Captor's self-exploit did).

**Method**

1. `feature_stats.py` ranks features by number of carriers and by the popularity of their top 1,000
   combos.
2. `untagged.py` holds one regex (plus type and negative filters) per feature's job. It prints the
   tagged carriers each pattern misses, as a recall check, and the matches that lack the tag.
3. `feature_combos.py` instantiates a feature's shared combos from its top carriers' variants.
4. `multi_job.py` finds cards that match two or more jobs and lack at least one tag.
5. For each candidate: text with `show.py`; Spellbook pairs and features with `sb.py v` and `sb.py c`
   (cached in the session scratchpad, 3 s apart, 60 s on 429); a web search.

**Scripts** (`combos/untagged/scripts/`): `feature_stats.py`, `untagged.py` (72 patterns),
`feature_combos.py`, `multi_job.py`; `sb.py`, `show.py` and `rx.py` copied from earlier rounds, with
`tl_short` added to `rx.py`.

**Key lessons**

1. The "more" that pays is usually a rules corner, not a stat. Toph's X counts only mana spent to cast
   her, so it is 0 on any other entry, and she kills herself with no outlet. Look for ETB numbers
   based on "mana spent to cast" or "if you cast it" that drop to 0 on a blink or return, paired with
   a return-on-death effect (earthbend, persist, undying).
2. A missing combo can be a withdrawn one. Search engines still index EDHREC combo pages whose ids
   now return 404 on Spellbook (the Toph + Ashaya + outlet family). Check the web before calling such
   a loop new.
3. `vc=0?` in `untagged.py` means the card is missing from the dump of cards with at least one combo,
   not that it lacks the tag; query it directly. Pristine Skywise and Thermo-Alchemist are tagged with
   0 variants.
4. A card can lack a feature tag and still have that feature's combos listed by name (Zaxara,
   Blisterspit Gremlin). Check `card:"X"` before calling a combo missing.

**Next searches**

- Creatures whose ETB scales with mana spent, or that enter with X counters, paired with a
  die-and-return effect (earthbend, persist, undying), or with Ashaya, which makes creatures
  targetable by land effects.
- Indexed EDHREC ids that now 404, to find other withdrawn variants and check whether withdrawing them
  was right.
- Buckets not finished: "{T}: Create a token" (112 matches), "Pay mana: create a token" (55), creatures
  that tap for any colour (89), free sacrifice-outlet creatures (51), "Whenever you cast a spell, gain
  life" (32), "Permanent ETB → draw" (36).
- Untagged Avatar-set cards: many earthbend and firebending cards have 0 combos.

**Dead ends and why**

- Erica Ortegas: the land comes back at the next end step.
- Armored Scrapgorger: no net gain. Conductor of Cacophony: loses {B} a pass.
- Night Market Lookout: already known.
- Nanoform Sentinel, Interface Ace, Dionus, Mana Bloom: once each turn.
- See Double: "can't be copied".
- Mirror Universe Intrusion, Dominion Infiltration: work only on opponents' creatures.
- Quantum Entanglement: worse than the tagged blinkers.
- Ageless Entity: a green Sunbond that works only on itself.
- Thieving Magpie, Looter il-Kor and other combat-only Curiosity lookalikes: combat damage only.
  Dragonborn Champion needs 5 or more damage.
- The Naked Time: a one-turn Cathars' Crusade.
- Kurbis: no payoff found.
- Command Chair, Gold-Forge Garrison, Sanctum of the Sun, Harold and Bob: equal lookalikes, or slow.
- Storage lands, depletion lands, mana batteries: nothing.
- Glimmerbell, Futurist Operative, Vigilant Drake: worse Horseshoe Crabs.
- Creatures that tap for 2+ restricted mana: the restriction kills the loops.
