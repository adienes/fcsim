# Fresh-object findings (round 6, 2026-12-06)

Seed: abilities held back only by a per-object limit, and engines that make a fresh object carrying
the ability on every pass. A new object has no history (CR 400.7), so "activate only once each turn"
starts over. Card data is from 2026-11-19; Spellbook was queried 2026-12-06.

**Brackets.** Per Wizards' updates of October 21, 2025 and February 9, 2026, the lower brackets allow
no game-ending combos; every deterministic loop below puts a deck in bracket 3 or higher. No piece
below is a Game Changer.

**The rule that makes every entry work**

- Volrath's Shapeshifter ruling, 2019-08-23: "If Volrath copies a creature with an ability that can be
  activated only once each turn … you can activate that ability once. If Volrath then becomes a copy
  of that same creature, you can activate that ability another time."
- Carnival Barker ruling, 2022-10-07: "'Only once' means once for that particular creature. If a
  different copy … enters the battlefield … it's a new object and its ability can be activated."

## 1. Splinter Twin + Nimbleclaw Adept (+ any land) (new)

**Pieces**

| Card | Cost | Price | Spellbook combos | Features |
| --- | --- | --- | --- | --- |
| Splinter Twin | {2}{R}{R} | $7.36 | 132 | 'Permanent allowing Creatures to Tap for Free' |
| Nimbleclaw Adept (CLB, 2022) | {3}{U} | $0.27 | 41 | none |

Colour identity UR. Total mana value 8. About $7.63. The land can be any land, or anything that taps
for mana.

**Card text**

- Nimbleclaw Adept: "Bigby's Hand — {T}: Untap two other target permanents. Activate only as a
  sorcery and only once each turn."
- Splinter Twin: "Enchanted creature has '{T}: Create a token that's a copy of this creature, except
  it has haste. Exile that token at the beginning of the next end step.'"

**Rulings that matter.** Twin, 2010-06-15: the token "doesn't copy the ability granted to the
enchanted creature by Splinter Twin", so the untap must go back to the original; and "If you activate
the ability and the enchanted creature leaves the battlefield before the ability resolves, you still
get a token." Plus the two per-object rulings above.

**Start.** Twin is on Nimbleclaw Adept (A0), which has been under your control since your turn began.
Your main phase, stack empty. You control a land L, tapped or untapped. No mana needed.

**Loop**

1. Tap A0 for Twin's ability. A hasty token copy A1 enters. (+1 token, +1 creature ETB)
2. Twin's ability has resolved, so the stack is empty in your main phase. A1 has haste, so it can tap
   for Bigby's Hand. Target A0 and L; both untap. A1's once-each-turn use is spent, but A1 is never
   asked to use it again.
3. Tap L for mana. (+1 mana)
4. Return to step 1. The next pass uses a new token, A2.

**Net per pass:** +1 mana of L's colour, +1 tapped hasty 2/3, +1 ETB. A0 ends untapped.

**Variations**

- Untap Sol Ring instead of L for +2 a pass, or Gilded Lotus for +3 of any colour.
- Untap any {T}-ability permanent instead, for unlimited sorcery-speed activations of it.
- Untap A0 and the previous token A(n−1): each pass then leaves one more untapped hasty 2/3. After N
  passes, N−1 tokens are untapped and can attack this turn; Twin exiles them only at the end step.

**Produces:** unbounded mana, unbounded hasty tokens, unbounded creature ETBs, unbounded untaps of one
other permanent. All at sorcery speed. Optional.

**Outlet:** none needed (alternate the untaps for an arbitrarily large untapped hasty army in main
phase 1, then attack); or any mana sink or X spell; or an ETB payoff such as Impact Tremors.

**Novelty: new as a pair; a variant with a changed result of Kiki-Jiki + Kiora's Follower.**

- `card:"Nimbleclaw Adept" card:"Splinter Twin"`, `… card:"Kiki-Jiki, Mirror Breaker"` and `…
  card:"Fable of the Mirror-Breaker"`: 0 each (rechecked 2026-12-06). Nimbleclaw has 41 combos
  (Isochron Scepter + blink + Anger lines, Ashaya + Ruin Ghost lines), none with a copier, and no
  Spellbook features.
- `card:"Splinter Twin" result:"Infinite colored mana"` returns only 4-card Atsushi + Clock of Omens
  lines and Gilder Bairn + Crystalline Crawler (GUR, 3 cards). `card:"Kiki-Jiki, Mirror Breaker"
  result:"Infinite colored mana"` returns only 3-card Phyrexian Altar lines and Faeburrow Elder +
  Aggravated Assault.
- **Why Spellbook misses it.** Kiora's Follower carries the feature 'Creature with "{T}: Untap a
  permanent"'; Nimbleclaw doesn't, presumably because its once-each-turn limit keeps it out. Kiki +
  Follower is listed (116-618, popularity 538), but it untaps only Kiki and gives tapped tokens and no
  mana. Nimbleclaw's second target turns the loop into mana. Spellbook doesn't even list Splinter Twin
  + Kiora's Follower.
- **Web.** Searches for Nimbleclaw with Twin or Kiki found nothing. A TappedOut thread, "I just
  discovered accidental infinite mana in Miirym" (2022-09-03), rightly calls Miirym + Nimbleclaw not
  infinite because of once each turn; one reply proposes fresh Adepts via Deadeye Navigator plus a
  haste granter (4+ cards), and another just says "Obligatory Splinter Twin mention", without the loop.
- Worth submitting to Spellbook.

**Competition**

| Known combo | Colours | Popularity | Produces |
| --- | --- | --- | --- |
| Twin + Deceiver Exarch (2198-4702) | UR | 1388 | hasty tokens, ETB, instant speed |
| Twin + Pestermite (2905-4702) | UR | 1304 | hasty tokens, ETB, instant speed |
| Kiki + Zealous Conscripts | R | 28,767 | hasty tokens, ETB, instant speed |
| Hullbreaker Horror + Mox Amber | UR | 69,676 | infinite colored mana |
| Vivi Ornitier + Quicksilver Elemental | UR | 17,883 | infinite colored mana |
| The Reaver Cleaver + Aggravated Assault | R | 49,675 | infinite colored mana |

- **Wins on:** the only two-card Twin or Kiki line that also makes infinite mana; 0 mana a pass; the
  same tokens double as an army. The UR mana leaders make no hasty tokens, and Hullbreaker costs 7.
- **Loses on:** sorcery speed, where Exarch and Pestermite flash in and go off at end of turn; Adept
  costs 4 against Exarch's 3.
- **Verdict:** not beaten outright; a sidegrade in any Twin shell on the "infinite mana" count.

**Highest variantCount:** 132 (Splinter Twin).

**Limits checked.** A0 must have been under your control since your turn began, because Twin's
granted ability has {T}; Twin can be cast and used the same turn. The token has haste, so its own {T}
works. Bigby's Hand needs your main phase with an empty stack, which holds after each Twin
resolution. Removing A0 in response still yields a token, but nothing then untaps A0.

**Confidence:** high. Two published rulings settle the rules, and the ledger is two activations a
pass.

## 2. Reflection of Kiki-Jiki + Nimbleclaw Adept + a permanent that taps for 2+ (new)

**Pieces.** Fable of the Mirror-Breaker // Reflection of Kiki-Jiki ({2}{R}, $6.21, 55 combos, no
features); Nimbleclaw Adept ($0.27, 41); Sol Ring ($1.15, 141), or any rock or land that taps for 2+
(Gilded Lotus 250, Lotus Field). Colour identity UR. Total mana value 8. About $7.63.

**Card text.** Reflection: "{1}, {T}: Create a token that's a copy of another target nonlegendary
creature you control, except it has haste. Sacrifice it at the beginning of the next end step."

**Start.** Reflection free of summoning sickness (chapter III returns it as a new object, so it is
usable the turn after it flips); Nimbleclaw and Sol Ring on the battlefield; your main phase, stack
empty.

**Loop**

1. Tap Sol Ring for {C}{C}.
2. Pay {1} and tap Reflection. A hasty Nimbleclaw token enters.
3. The token untaps Reflection and Sol Ring.
4. Repeat.

**Net per pass:** +1 colourless mana, +1 hasty 2/3, +1 ETB, and at the end step +1 death and sacrifice
trigger per token. With Gilded Lotus, +2 of any colour. With a plain land it only breaks even.

**Novelty: new.** `card:"Nimbleclaw Adept" card:"Fable of the Mirror-Breaker"`: 0; neither card is
tagged with an untapper feature; the web search found nothing.

**Competition.** Against Twin + Nimbleclaw it loses a piece. It wins on every piece being useful alone
(Fable is a premium value card, Sol Ring is Sol Ring), on death triggers, and on Reflection being a
separate creature, so one removal spell doesn't take an Aura with it. Not beaten outright.

**Highest variantCount:** 141 (Sol Ring, a replaceable slot). Every piece is under 150.

## 3. Kiki-Jiki, Mirror Breaker + Nimbleclaw Adept (+ any land) (new pair, generic)

The same loop as entry 1: Kiki taps, the hasty Nimbleclaw token untaps Kiki and a land, +1 mana a
pass. UR, total mana value 9, $17.64. Spellbook: 0. Against entry 1 it wins on end-step death triggers
and on not being an Aura, and loses on mana, price and fragility. Kiki + Felidar Guardian (popularity
12,708) and Kiki + Conscripts (28,767) give tokens but no mana. **Highest variantCount:** 834
(Kiki-Jiki), so it ranks as Kiki's discovery.

## Beaten or weak

- **Mirage Phalanx + Fear of Missing Out** (R; Phalanx 11 combos, FOMO 135). Paired with delirium, at
  each beginning of combat Phalanx makes a hasty Phalanx token and a hasty FOMO token; the new FOMO
  attacks "for the first time each turn" (per object), untapping a creature and adding a combat. The
  FOMO token's enter trigger (discard, then draw) is mandatory, so it is library-bounded. Spellbook: 0
  for the pair. A variant of FOMO + Helm of the Host (1692-6188), FOMO + Kiki, FOMO + Twin, and Phalanx
  + Combat Celebrant (1378-2105). Twin + FOMO is 6 mana against 8; Phalanx wins only on damage per
  combat. A weak sidegrade.
- **Mirage Phalanx + Scourge of the Throne** (R). Needs an opponent at the highest life total, so not
  deterministic. Beaten by Rionya + Scourge (1405-1908) and Phalanx + Combat Celebrant.
- **Chandra, Flameshaper + Felidar Guardian** (RW; Chandra 3, Felidar 443). Chandra's +1 copies Felidar
  with haste; the token blinks Chandra, who returns as a new object with a fresh loyalty activation.
  Unbounded hasty tokens, ETB, LTB and end-step deaths. Spellbook: 0. A variant of Saheeli Rai +
  Felidar (142-2781); beaten by Kiki-Jiki + Felidar (618-2781) except on price. Felidar is generic.

## Near misses

- **Nanoform Sentinel + Twin** (Sentinel 0 combos: "Whenever this creature becomes tapped, untap
  another target permanent. This ability triggers only once each turn."). Each token needs a free,
  repeatable way to become tapped. With a Vehicle of crew 3 or less it works at instant speed but
  gives no mana (a 3-card Twin + Exarch); with Cryptolith Rite it makes mana, but Exarch + Rite already
  does that.
- **Paid copiers with Nimbleclaw and a plain land break even:** Reflection ({1}), Feldon ({2}{R}) +
  Lotus Field, Mimic Vat ({3}) + Gilded Lotus, Jolly Balloon Man. Each needs a permanent that taps for
  one more than the copy cost; Reflection + Sol Ring is entry 2.
- **DOT-7 Repair Squad + Kiki** loses {1}{W} a pass; **Saheeli, the Sun's Brilliance** loses 1 a pass.
- **Chandra's +2 ({R}{R}{R}) on a fresh Chandra** ends the loop: each Chandra gets one loyalty
  activation, and a second blinker would be needed.

## Best combos

1. **Splinter Twin + Nimbleclaw Adept** (UR, 132/41, new). The only two-card Twin line with infinite
   mana: any land, sorcery speed, plus an unbounded hasty army.
2. **Reflection of Kiki-Jiki + Nimbleclaw Adept + Sol Ring** (UR, all under 150, new). +1 colourless a
   pass (+2 any colour with Gilded Lotus), with end-step deaths; every piece is good alone.
3. **Kiki-Jiki + Nimbleclaw Adept** (UR, 834/41, new pair). Kiki's count makes it generic.
4. **Mirage Phalanx + Fear of Missing Out** (R, variant). Twin + FOMO is cheaper.
5. **Chandra, Flameshaper + Felidar Guardian** (RW, variant of Saheeli + Felidar). Beaten by Kiki +
   Felidar except on price.

Sources: https://tappedout.net/mtg-forum/commander/i-just-discovered-accidental-infinite-mana-in-miirym ;
https://grimoria.app/card-combos/nimbleclaw-adept
