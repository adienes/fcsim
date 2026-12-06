# Seed: values that collapse when a permanent isn't cast (round 8, 2026-12-06)

**Method.** `combos/uncast/scripts/uncast.py` tags every Commander-legal card (reminder text removed,
the card's name replaced by ~):

- Collapse tags: spent, foreach_spent, colorspent, xtext, xcost, sunburst, converge, ifcast, kicked,
  squad, multikick, mockingbird.
- Reverse tags: notcast, fromgy, rev_kw.
- Engine tags: persist and undying (printed or granted), dies_return, earthbend, land_gy_return,
  landfall_return, gy_self_return, etb_reanimate, dies_reanimate, ctr_suppress.
- `die0` mode lists 0/0 creatures whose entering counters depend on being cast.

Also `rx.py` (regex search with variantCount, date and colour filters), `show.py`, `sb.py` (Spellbook,
3.5 s apart, cache outside the repo).

**Counts**

| Group | Cards | Breakdown |
| --- | --- | --- |
| Collapse permanents | 597 | xtext 193, xcost 151, kicked 151, ifcast 81, colorspent 57, spent 23, squad 23, sunburst 18, multikick 16, converge 12, foreach_spent 1, mockingbird 1 |
| Reverse corner | 194 | rev_kw 178, fromgy 11, notcast 8 |
| Engines | 335 | gy_self_return 96, dies_return 88, earthbend 37, etb_reanimate 31, persist 24, undying 23, dies_reanimate 12, grant persist 8, ctr_suppress 7, land_gy_return 6, grant undying 4, landfall_return 1 |
| Toughness-0 creatures | 257 | 97 die on entering uncast; 94 of those are under 150 combos |

About 45 pairings were checked by ledger or Spellbook query.

**Lessons**

1. Spellbook is thorough for tagged 0/0s: its "Creature with MV=0 and Toughness=0" feature covers the
   artifact X creatures, and they are paired with Broodmoth + Solemnity, Isilu, Mikaeus and Ashaya.
   Coloured X hydras, sunburst and converge 0/0s are untagged but gain nothing from the same engines.
2. Spellbook's "Elder Titans" feature misses the Dissension hybrids that "sacrifice it unless {C} was
   spent" (Azorius Herald, Court Hussar, Patagia Viper, Plaxmanta, Squealing Devil, Crypt Champion).
   Their Broodmoth + Solemnity loops are uncatalogued but mandatory and beaten.
3. The reverse corner gave the one new card: Venser, Visionary Traveler. A "+2 counters if not cast
   from hand" static makes every persist creature loop, as Denry Klin and Grumgully do. It breaks
   undying loops and the Toph loop.
4. Meathook Massacre II + Solemnity is an uncatalogued "every creature returns for 3 life" engine.
5. When Spellbook lists a 0/0 with the engine that undoes its death, novelty has to come from a new
   engine card (Venser, MMII) rather than a new 0/0.

**Dead ends**

- No 0/0 that dies uncast has an ETB reanimation.
- Crypt Champion is MV 4, so its own ETB can't return it, and it reanimates for every player.
- Mockingbird uncast copies only MV-0 creatures. Song of the Dryads strips abilities.
- Thunderbolts Conspiracy has no Villain that kills itself uncast.
- Nine-Lives Familiar uncast gets no revival counters.
- Freestrider Commando, Epochrasite, Patched Plaything: bonus or lost drawback uncast, but no loop.
- The 25 recent put-onto-battlefield engines (since 2025-06) are attack, combat-damage or end-step
  triggers; none repeats within a turn.
- Preston, the Vanisher (555 combos) is generic. Prized Amalgam returns at the end step.
- Kotis, Grist, Breathless Knight, Fire Lord Zuko: payoff-only.
- Venser + undying breaks.

**Script caveat.** The `ctr_suppress` regex misses Melira's wording ("can't have -1/-1 counters put on
them"); add it before reusing.

**Next searches**

1. Payoffs for Meathook Massacre II + Solemnity: ETB or death lifegain of 3 or more, or drain that
   scales with the number of opponents.
2. Other new cards with "enters with additional counters if not cast" or "if it entered from a
   graveyard" wording, joined against the 24 persist creatures and 8 persist granters.
3. A WU free sacrifice outlet with a low Spellbook count, to make the Venser line specific.
