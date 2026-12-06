# Role-swap findings (round 5, 2026-12-06)

Seed: cards with few or no Spellbook combos (weighted to 2025–26 releases) that can fill a known combo
piece's role, and win on some count. Card data is from 2026-11-19; Spellbook was queried 2026-12-06.

Bracket notes (Wizards' updates of October 21, 2025 and February 9, 2026): the lower brackets have
"no game-ending combos", so every deterministic win below puts a deck in bracket 3 or higher. Bracket
3 allows up to three Game Changers. None of the pieces below is a Game Changer except Ad Nauseam and
Necropotence, which are flagged where they appear.

No combo with all-new pieces turned up. Every swap below is a variant of a known combo.

## 1. Splinter Twin + Infernal Captor (+ a death, sacrifice or ETB payoff)

**Pieces.** Splinter Twin {2}{R}{R}, $7.36, 132 combos. Infernal Captor {3}{R} (MH3, 2024-06), $0.10,
0 combos. Colour identity R, total mana value 8, about $7.46. Payoff, for example Impact Tremors (R,
22 combos), Blood Artist (B) or Mayhem Devil (BR).

**Card text**

- Infernal Captor: "Exploit (When this creature enters, you may sacrifice a creature.) / When this
  creature exploits a creature, gain control of target artifact or creature until end of turn. Untap
  that permanent. It gains haste until end of turn."
- Splinter Twin: "Enchanted creature has '{T}: Create a token that's a copy of this creature, except
  it has haste. Exile that token at the beginning of the next end step.'"

**Rulings that settle it** (Infernal Captor, 2024-06-07): "You can sacrifice the creature with exploit
if it's still on the battlefield. This will cause its other ability to trigger." and "You can target
an artifact or creature you already control (including Infernal Captor) with Infernal Captor's last
ability just to untap that permanent and give it haste."

**Start.** Splinter Twin is on Infernal Captor. Captor is untapped and has been under your control
since your turn began (or has haste). No mana is needed.

**Loop**

1. Tap Captor for Splinter Twin's ability. A hasty token copy of Captor enters. (+1 ETB)
2. The token's exploit trigger resolves. You sacrifice the token itself. (+1 sacrifice, +1 death, +1
   leaves-the-battlefield)
3. The token's "when this creature exploits a creature" ability triggers. Target the original Captor:
   you keep control of it, untap it, and it gains haste.
4. Return to step 1.

Net per pass: +1 token ETB, +1 death, +1 sacrifice, +1 LTB; Captor ends untapped; no mana. Exploit
says "may" and the tap is optional, so the loop is optional.

**Produces.** Unlimited ETB, death, sacrifice and LTB triggers, at instant speed. On the last pass
you can instead aim the trigger at an opponent's artifact or creature and take it until end of turn,
untapped and with haste.

**Outlet.** A payoff is needed: Impact Tremors, Purphoros or Witty Roastmaster in mono-R; Blood
Artist, Zulaport Cutthroat or Mayhem Devil in B or BR.

**Novelty: variant with a changed result; known in one deck list.** It is a role swap of Splinter
Twin + Zealous Conscripts (R, pop 4796): Conscripts untaps on entering, Captor untaps when it
exploits. `card:"Infernal Captor"` returns 0 variants and Captor has no Spellbook features
(rechecked 2026-12-06); Kiki-Jiki's untap combos use the feature "Creature with ETB: Untap another
creature", which Captor doesn't carry. Web: one Archidekt Kiki-Jiki deck note
(https://archidekt.com/decks/3613496/kiki_mirror) describes Infernal Captor untapping Kiki-Jiki for
infinite creatures and lists Splinter Twin; no combo site or article names it. Worth submitting to
Spellbook.

**Competition.** Twin + Conscripts gives unlimited hasty tokens and ETB triggers but no death
triggers, because Twin exiles its tokens. The best mono-R combos with death triggers (Kiki +
Conscripts pop 28767, Dualcaster Mage + Molten Duplication pop 51683) only get their deaths at the end
step, when the tokens are sacrificed. Captor wins on: death and sacrifice triggers whenever you hold
priority, with two cards and no sacrifice outlet; 1 mana cheaper than Conscripts; $0.10. It loses on
needing a payoff to win, where Conscripts' hasty army can win in combat.

**Highest variantCount:** 132 (Splinter Twin).

**Limits checked.** The first activation needs Captor free of summoning sickness; after that each
trigger grants haste. The token doesn't copy the Aura, so the untap has to target the original
Captor. Removal on Captor in response to an activation still yields a token, but nothing can then be
untapped.

**Confidence:** high; the two rulings settle the loop.

## 2. Kiki-Jiki, Mirror Breaker + Infernal Captor (+ payoff)

**Pieces.** Kiki-Jiki {2}{R}{R}{R}, $17.37, 834 combos; Infernal Captor, $0.10. Colour identity R,
total mana value 9, about $17.47.

**Loop.** Kiki-Jiki taps for a hasty token copy of Captor; the token's exploit sacrifices the token
itself; the trigger targets Kiki-Jiki and untaps it. Net per pass: +1 ETB, +1 death, +1 sacrifice, no
mana.

**Novelty: variant**, a role swap of Kiki + Zealous Conscripts; unlisted on Spellbook (`card:"Kiki-Jiki,
Mirror Breaker" card:"Infernal Captor"`: 0); the same Archidekt deck note describes it.

**Competition.** Kiki + Conscripts (pop 28767) beats it on pieces, since hasty tokens win without a
third card. Captor wins on mana (4 against 5) and instant-speed deaths. A sidegrade only, and by the
specificity rule Kiki-Jiki's discovery (834); entry 1 is the specific version.

## 3. Gul Dukat, Colonial Prefect + Fraying Omnipotence

**Pieces.** Gul Dukat {4}{B}{B}{B} (Star Trek, 2026-11), legendary 6/6 menace, $1.38, 0 combos.
Fraying Omnipotence {3}{B}{B}, $0.81, 6 combos. Colour identity B, total mana value 12, $2.19.

**Card text**

- Gul Dukat: "At the beginning of each end step, each opponent loses life equal to the life that
  player lost this turn. You gain life equal to the life lost this way."
- Fraying Omnipotence: "Each player loses half their life, then discards half the cards in their
  hand, then sacrifices half the creatures they control of their choice. Round up each time."

**Start.** Gul Dukat and at least one other creature you control on the battlefield; 5 mana in your
main phase.

**Steps.**

1. Cast Fraying Omnipotence. Each player loses half their life, rounded up; an opponent at L goes to
   floor(L/2). You choose which of your creatures to sacrifice, so keep Dukat.
2. Your end step: Gul Dukat makes each opponent lose life equal to the life they lost this turn, at
   least ceil(L/2). Each opponent ends at 0 or −1 and loses.
3. You gain all the life lost this way, which more than refunds your own half.

**Produces.** Every opponent loses at once. Not a loop.

**Novelty: variant**, a role swap of Fraying Omnipotence + Wound Reflection (B, pop 3568). Gul Dukat
already carries Spellbook's "Doubler - Lifeloss" feature (as Wound Reflection does) but has 0
variants, so the variant is probably generated and waiting for review. The mtgrocks review of Gul
Dukat names Unstoppable Slasher, Virtus, Repay in Kind and Sorin Markov, but not Fraying Omnipotence.

**Competition.** Against Wound Reflection + Fraying it wins on commander (Gul Dukat is legendary).
Against Vito + Exquisite Blood (B, pop 129759), Vito wins on mana (8 against 12); Dukat's line wins on
price ($2.19 against about $53) and on standalone value.

**Highest variantCount:** 6.

**Limits checked.** An opponent who gains life after Fraying survives by that much: Gul Dukat counts
life lost, not net life. Gul Dukat must be on the battlefield when the end step begins. With Pox
Plague (rounds down) an opponent on an odd life total survives at 1 (near miss).

**Confidence:** high on the rules; medium on staying unlisted, because the feature tag is already
there.

## 4. Doctor Strange, Surgeon + Aetherflux Reservoir + Purity

**Pieces.** Doctor Strange, Surgeon {4}{W} (2026-06), legendary, $1.10, 0 combos ("If you would gain
life, you gain twice that much life instead"). Aetherflux Reservoir {4}, $19.69, 209 combos. Purity
{3}{W}{W}{W}, $2.78, 26 combos. Colour identity W, total mana value 15, about $23.57.

**Start.** At least 50 life.

**Loop.** Pay 50 life and have Aetherflux deal 50 damage to yourself; Purity prevents that noncombat
damage and you gain 50; Doctor Strange doubles it to 100. Net +50 life a pass, no mana. Optional.
Then aim 50-damage shots at opponents.

**Novelty: variant**, a role swap of Aetherflux + Purity + Rhox Faithmender (W, pop 784). The pair is
listed with The Wind Crystal, Alhammarret's Archive, Cleric Class, Boon Reflection and Selenia (WB),
not with Doctor Strange, which lacks the "Doubler - Lifegain" tag. No page names the three together;
EDHREC shows Aetherflux in 59% of Doctor Strange decks.

**Competition.** Cleric Class and Rhox Faithmender are cheaper. Doctor Strange is the only mono-W
legendary creature in this slot, so it wins on commander only. **Highest variantCount:** 209
(Aetherflux), over the 150 line.

## 5. Georgiou, Terran Emperor + Soul Conduit or Magus of the Mirror + Wall of Blood or Blood Celebrant

**Pieces.** Georgiou {4}{B}{B} (Star Trek, 2026-11), legendary, $2.20, 0 combos ("You don't lose the
game for having 0 or less life. / At the beginning of your end step, you lose 3 life and draw a card.
Then if your life total is 0 or less, create ten 1/1 red Officer creature tokens."). Soul Conduit
{6}, $0.56, 25 combos. Wall of Blood {2}{B}, $3.05, 32 combos. Colour identity B, total mana value 15,
$5.81. Swaps: Magus of the Mirror for Soul Conduit; Blood Celebrant for Wall of Blood; or Necropotence
(a Game Changer).

**Steps.** Pay life with Wall of Blood down to exactly 0; Georgiou keeps you alive. Activate Soul
Conduit (or Magus of the Mirror in your upkeep) to swap life totals with an opponent, who goes to 0 and
loses. With Soul Conduit this repeats every turn.

**Novelty.** On Spellbook an unlisted variant of Platinum Angel + Soul Conduit + Wall of Blood (B, pop
1415), because Georgiou lacks the "Lich" feature. **Known on the web:** Draftsim's Georgiou guide names
Soul Conduit, Magus of the Mirror, Wall of Blood and Blood Celebrant. Georgiou + Repay in Kind + a
life sink is covered by Spellbook template 84. Highest variantCount 32.

## 6. Known, unlisted on Spellbook

- **Georgiou + Ad Nauseam** (B; Ad Nauseam is a Game Changer): like Platinum Angel + Ad Nauseam (pop
  2427). Draftsim lists it. Leave at least one card for Georgiou's end-step draw.
- **Pavel Chekov, First Posting + Cultivator Colossus** (GU): like Colossus + Abundance; mtgrocks
  describes it.
- **Gul Dukat + Unstoppable Slasher, or + Virtus the Veiled** (B): named in the mtgrocks review, and
  Spellbook's feature tag covers it.

## Near misses and beaten

- **Radioactive Man** ({4}{B}, legendary 3/5 deathtouch) in Unstoppable Slasher's role: beaten by
  Virtus the Veiled ({2}{B}, also legendary; Virtus + Bloodletter pop 3132, Virtus + Wound Reflection
  pop 3085).
- **Gul Dukat + Pox Plague:** Pox Plague rounds down, so an opponent on an odd life total ends at 1.
  One life short.
- **Gul Dukat + Bloodletter of Aclazotz:** a finisher, not a combo.
- **The Naked Time:** chapter II has First Day of Class's text; beaten by First Day of Class, which
  needs no wait for a chapter.
- **Larval Scoutlander:** Springbloom Druid's ETB, but it becomes a creature only at 7 charge counters;
  beaten by Springbloom Druid.
- **Deanna Troi, Psychic Counsel:** her Redcap line needs WBR and is beaten by Gev + Redcap.
- **Esper Sojourners** (WUB, 4 combos): untaps on death. With Kiki-Jiki and a free sacrifice outlet it
  should loop, but that needs a third card and wasn't checked against Spellbook. Next search.

## Best combos

1. **Splinter Twin + Infernal Captor** (R): a free loop of death and sacrifice triggers at instant
   speed with no outlet. Not in Spellbook; one deck note on the web. Highest piece 132.
2. **Kiki-Jiki + Infernal Captor** (R): the same loop with the engine in the command zone; a sidegrade
   of Kiki + Conscripts on cost and on instant-speed deaths. Kiki-Jiki is in 834 combos.
3. **Gul Dukat + Fraying Omnipotence** (B, $2): all opponents lose at your end step, with a commander
   piece. Spellbook's tag covers it but it isn't published yet.
4. **Doctor Strange + Aetherflux Reservoir + Purity** (W): the only mono-W commander in the
   Aetherflux–Purity slot; Aetherflux is generic (209).
5. **Georgiou + Soul Conduit + Wall of Blood** (B, $6): unlisted on Spellbook but known on Draftsim.

Sources: https://archidekt.com/decks/3613496/kiki_mirror ; https://draftsim.com/mtg-star-trek-georgiou/ ;
https://mtgrocks.com/gul-dukat-colonial-prefect-mtg/ ; https://mtgrocks.com/pavel-chekov-first-posting/ ;
https://edhrec.com/commanders/doctor-strange-surgeon ; https://edhrec.com/combos/radioactive-man ;
https://draftsim.com/kiki-jiki-combos-mtg/
