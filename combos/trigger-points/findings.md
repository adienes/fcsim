# Trigger-point findings (round 6, 2026-12-06)

Seed: older cards whose loop-relevant effect fires at an unusual trigger point (exploit, casualty,
becomes tapped, whenever you sacrifice, turned face up, attached, cycle or discard, land to graveyard,
becomes the target, leaves the battlefield), modelled on Infernal Captor, whose exploit trigger has
Zealous Conscripts' enters effect. Spellbook was queried 2026-12-06. Every deterministic loop below
puts a deck in bracket 3 or higher; no piece is a Game Changer.

No combo with all-new pieces turned up. The seed's best is still the model; entries 2 and 3 are
Spellbook gaps, variants of listed combos.

## 1. Splinter Twin + Infernal Captor: corrected competition

Pieces, loop and rulings as in `role-swaps/findings.md` entry 1 (R, mana value 8, about $7.46; Twin
132 combos, Captor 0 and no features).

**Correction.** Role-swaps and the README said the competing mono-R lines "only get deaths at the end
step". Two listed two-card Twin combos already give unlimited deaths at instant speed (rechecked
2026-12-06):

- Splinter Twin + Goblin Sharpshooter (1228-4702, R, popularity 1502; Sharpshooter {2}{R}, $26.57, 47
  combos). Sharpshooter: "Whenever a creature dies, untap this creature. {T}: This creature deals 1
  damage to any target." The token pings itself and its death untaps the original. With one extra
  death a spare Sharpshooter token remains and pings once per pass: unlimited damage, no payoff needed.
- Splinter Twin + Marvin, Murderous Mimic (4702-5963, popularity 941; Marvin {2}, $5.30, 310 combos).
  Marvin borrows Twin's granted ability; each hasty token copy sends the older Marvin to the graveyard
  by the legend rule.

**What Captor still wins on:** real sacrifice triggers at instant speed (Sharpshooter's deaths come
from damage and Marvin's from the legend rule; Spellbook tags the Sharpshooter line "Infinite creature
sacrifice triggers", but its steps contain no sacrifice). Korvold, Fae-Cursed King can be the
commander: each pass adds a +1/+1 counter and draws a card. Price: $0.10 against $26.57 and $5.30. The
last pass takes an opponent's artifact or creature, untapped and with haste. **Loses on:** Captor needs
a payoff to win; Sharpshooter needs only one extra death.

## 2. Splinter Twin + a "{T}: untap" creature (Spellbook lists these only with Kiki-Jiki)

| Partner | Text | Identity with Twin | MV total | Price total | Partner's combos |
| --- | --- | --- | --- | --- | --- |
| Seeker of Skybreak {1}{G} | "{T}: Untap target creature." | RG | 6 | $12.78 | 155 |
| Kiora's Follower {G}{U} | "{T}: Untap another target permanent." | GUR | 6 | $7.72 | 262 |
| Fatestitcher, Vizier of Tumbling Sands, Kelpie Guide, Aphetto Alchemist, Tidewater Minion | {T}: untap (another) target permanent / artifact or creature | UR | 7–9 | — | 157–226 |

**Loop.** Twin on the partner X, which has been under your control since your turn began. Tap X for
Twin's ability: a hasty token copy enters. Tap the token for its own ability: untap X. Repeat. Net per
pass: +1 hasty token and +1 ETB; no mana. Optional. Run in an opponent's end step, the tokens survive
to your end step and attack.

**Novelty: variants** (Twin in Kiki-Jiki's role) of Kiki + Fatestitcher (popularity 906), Kiki +
Kiora's Follower (538), Kiki + Vizier of Tumbling Sands (521), Kiki + Seeker of Skybreak (423), Kiki +
Aphetto Alchemist (363), Kiki + Kelpie Guide (252) and Kiki + Tidewater Minion (28).
`card:"Splinter Twin" card:"Seeker of Skybreak"` (rechecked), `… "Kiora's Follower"`, `… "Vizier of
Tumbling Sands"`, `… "Fatestitcher"`: 0 each. None of the seven is in Twin's 132 variants, while
Pestermite, Deceiver Exarch, Great Oak Guardian, Bounding Krasis, Little Bear and other entering-untap
creatures are. Web: no page pairs Twin with Kiora's Follower; for Seeker, only general Twin articles.
Worth submitting as a batch.

**Competition.** In UR, Twin + Pestermite (1304) and Twin + Deceiver Exarch (1388) beat the five blue
partners: 3 mana, flash. Seeker in RG is a sidegrade on mana: 6 in total, against 9 for Twin + Zealous
Conscripts; it loses on colours. Kiora's Follower in Temur is 1 mana cheaper than Pestermite and
untaps a land each turn on its own; it needs green and has no flash. A narrow sidegrade.

**Highest variantCount:** 155 (Seeker) or 262 (Follower).

## 3. Splinter Twin + Reptilian Recruiter (tagged on Spellbook, no variants)

**Pieces.** Splinter Twin ($7.36, 132); Reptilian Recruiter {3}{R}{R}, Creature — Lizard Warrior 4/2,
trample (2024-08), $0.20, 0 combos. R, mana value 9, $7.56.

**Text.** "When this creature enters, choose target creature. If that creature's power is 2 or less or
if you control another Lizard, gain control of that creature until end of turn, untap it, and it gains
haste until end of turn."

**Loop.** Twin on Recruiter. Tap Recruiter: a hasty token copy enters; its trigger targets the
original, which is "another Lizard", so it untaps. Repeat: +1 hasty 4/2 trampler and +1 ETB a pass,
free. It also works with Kiki-Jiki (power 2). The last token can take an opponent's creature instead.

**Novelty: variant** of Twin + Coercive Recruiter (popularity 1573) and Twin + Zealous Conscripts.
`card:"Reptilian Recruiter"`: 0 variants, but it carries Spellbook's feature 'Creature with ETB:
"Untap another creature"' (status PU), so it is probably awaiting review.

**Competition.** Coercive Recruiter ({4}{R}, 4/3, no condition, $0.31) and Zealous Conscripts are at
least as good on cost, toughness and range. Reptilian Recruiter wins only on creature type, in a Lizard
deck. Near enough to beaten outright.

## Near misses

- **Nanoform Sentinel** ({2}{U}, 0 combos): "Whenever this creature becomes tapped, untap another
  target permanent. This ability triggers only once each turn." Each Twin or Kiki token is a new
  object, so the limit doesn't stop the loop, but each token needs a free way to become tapped (crew
  any Vehicle; Cryptolith Rite; Earthcraft; Urza, Lord High Artificer, since the tokens are
  artifacts). Beaten by Twin or Kiki + Pestermite.
- **Esper Sojourners** (WUB, 4 combos): "when this creature dies, you may tap or untap target
  permanent". Twin or Kiki + Sojourners + a free sacrifice outlet is 3 cards in 4 colours; beaten by
  Twin or Kiki + Teardrop Kami.
- **Unyielding Gatekeeper + Yedora, Grave Gardener + Phyrexian Altar** (GW; Gatekeeper 0 combos).
  Sacrifice Gatekeeper to the Altar (+{W}); Yedora returns it face down as a Forest (+{G}); pay
  disguise {1}{W} to turn it face up; Gatekeeper blinks another nonland permanent. Breaks even, with
  unlimited deaths, sacrifices, landfall and blinks. Missing one more mana a pass. A variant of Yedora
  + Phyrexian Altar + Coral Trickster (listed, makes mana). Generic: Altar 5,781, Yedora 374.
- **Infernal Captor + Luminous Broodmoth + Solemnity** (RW): Captor exploits itself, Broodmoth returns
  it, and each pass steals an artifact or creature. A variant of Rot-Tide Gargantua + Broodmoth +
  Solemnity. Generic: Solemnity 513, Broodmoth 420.
- **Jeering Instigator** (R, morph): with Yedora + Phyrexian Altar + a mana creature it breaks even, 4
  cards, your turn only. Beaten by Rattleclaw Mystic + Yedora + Altar.
- **Kiki-Jiki + Thornbite Staff + Rakshasa Gravecaller** (BR; Gravecaller 0 combos): the token exploits
  itself and leaves two 2/2 Zombies; Staff untaps Kiki on the death. A variant of Kiki + Staff + Mogg
  Fanatic. Generic: Kiki 834, Staff 1,148. Captor and Gravecaller lack Spellbook's "Creature that can
  Sacrifice Itself" tag, so every template variant built on it misses them.

## Best combos

1. **Splinter Twin + Infernal Captor** (R): instant-speed sacrifice triggers; its edge over Twin +
   Goblin Sharpshooter and Twin + Marvin is real sacrifices and a $0.10 piece.
2. **Splinter Twin + Seeker of Skybreak** (RG): missing from Spellbook though Kiki + Seeker is listed; 6
   mana in total against 9 for Twin + Conscripts.
3. **Splinter Twin + Kiora's Follower** (GUR): the same gap; a 2-drop that untaps a land on its own.
4. **Splinter Twin + Reptilian Recruiter** (R): tagged, no variants; better than Coercive Recruiter
   only in a Lizard deck.
5. **Unyielding Gatekeeper + Yedora + Phyrexian Altar** (GW): breaks even.

Sources: https://edhrec.com/combos/mono-red/618-4050-4783 ; https://tappedout.net/mtg-card/splinter-twin/combos/ ;
https://edhrec.com/combos/kioras-follower ; https://edhrec.com/combos/splinter-twin ;
https://commanderspellbook.com/combo/618-3457
