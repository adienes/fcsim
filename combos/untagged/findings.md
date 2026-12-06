# Findings: untagged lookalikes (round 7, 2026-12-06)

Seed: cards that do a Spellbook feature's job, lack the feature tag, and do something more. Spellbook
was queried on 2026-12-06.

- 67 features were scanned with 72 text patterns over the Commander-legal oracle data, and the
  generated combos of 46 of them were pulled.
- 1,386 untagged matches, about 60 of them read closely.
- 11 had a real "more": Toph, Greatest Earthbender; Formidable Speaker; Saryth; Blisterspit Gremlin;
  Zaxara; Garna; Poison-Tip Archer; Dreadhound; Canopy Tactician; Flash Photography; Tergrid's
  Lantern.
- One loop closed, and it turned out to be a known loop in a form Spellbook doesn't list.

## 1. Toph, Greatest Earthbender + Ashaya, Soul of the Wild (known loop, outlet-free form unlisted)

| Piece | Cost | Price | Spellbook variantCount |
| --- | --- | --- | --- |
| Toph, Greatest Earthbender | {2}{R}{G}, legendary creature 3/3 | $16.57 | 122 |
| Ashaya, Soul of the Wild | {3}{G}{G}, legendary creature */* | $12.76 | 1,380 |

Colour identity RG. Total mana value 9. Price $29.33. No Game Changers.

**Text that matters**

- Toph: "When Toph enters, earthbend X, where X is the amount of mana spent to cast her. Land creatures
  you control have double strike."
- Earthbend N (ruling 2025-10-02): "Target land you control becomes a 0/0 land creature with haste in
  addition to its other types. Put N +1/+1 counters on it. When it dies or is exiled, return it to the
  battlefield tapped under your control."
- Ruling 2025-10-02: a land that is already a creature can be targeted; its base power and toughness
  become 0/0.
- Ashaya: "Nontoken creatures you control are Forest lands in addition to their other types."

**Loop.** Toph enters without being cast, so X = 0. Her trigger earthbends herself (she is a Forest
through Ashaya): base 0/0, no counters. She dies to state-based actions, and earthbend's delayed
trigger returns her tapped as a new object that wasn't cast. Repeat. Each pass: +1 creature ETB, +1
landfall, +1 death, +1 LTB; no mana; no outlet. Optional: to stop, target any other land, which dies
and returns tapped. As commander, choose the graveyard each time.

**Starter, used once.** Anything that puts Toph onto the battlefield without casting her, or kills or
exiles her once while she is earthbent:
- Green Sun's Zenith or Chord of Calling;
- any blink;
- reanimation;
- after casting her normally and earthbending herself as an X/X, any one removal spell, fight or
  sacrifice.

**Output.** Unlimited ETB, LTB, death and landfall triggers. To win, add Impact Tremors or Purphoros
(in colour) or Blood Artist (needs black). For mana, add Lotus Cobra; for Treasures, Tireless
Provisioner.

**Novelty: known loop, outlet-free form unlisted.**
- The loop of Toph earthbending herself has been published with a sacrifice outlet:
  - Toph + Ashaya + Altar of Dementia (539-5256-7038);
  - + Zuran Orb (539-1315-7038, still on edh-combos.com);
  - + Blasting Station, Viscera Seer, Thermopod, Overgrown Estate, Lithatog and others.
- EDHREC pages for these are still indexed, but every id checked now returns 404 on Spellbook's
  backend (539-5256-7038, 539-1315-7038, 539-2292-7038, 539-5226-7038, rechecked).
- What Spellbook still lists:
  - `card:"Toph, Greatest Earthbender" card:"Ashaya, Soul of the Wild"` gives three blink versions,
    with Restoration Angel, Felidar Guardian or Wispweaver Angel (popularity 8, 8 and 0). They use
    the same X = 0 corner to kill the blinker each pass.
  - It lists no two-card Toph combo.
- The listed versions sacrifice Toph on every pass. After the first return she dies on her own, so
  the outlet is a one-shot and any removal, blink or tutor can replace it. No source found says so.

**Competes with.** Badgermole Cub + Ashaya + Sylvan Safekeeper (G, popularity 12,490); Toph, the
Blind Bandit + Ashaya + Zuran Orb (G, 8,562) or + Sylvan Safekeeper (6,753).
- **Wins on:** only two cards need to stay on the battlefield, and the third card can be a tutor
  (Green Sun's Zenith finds Toph and starts the loop), a blink or a removal spell. It needs no
  repeatable sacrifice outlet. It costs $29, against Badgermole Cub's $42 plus Safekeeper.
- **Loses on:** colours (RG against G); 9 mana in total; Ashaya's 1,380 combos make it generic by the
  specificity rule.
- **Not beaten outright.** Worth submitting to Spellbook as Toph + Ashaya with the prerequisite "Toph
  dies or enters without being cast".

**Confidence:** high on the loop (the rulings above and Spellbook's own X = 0 steps); low on novelty,
since the outlet form was published.

## Beaten, known or weak

- **Blisterspit Gremlin** (untaps whenever you cast a noncreature spell, untagged): Gremlin + Sol Ring
  + Retraction Helix is already listed (popularity 108, UR). Kindlespark Duo, Tal Shiar Analyst and
  Nettle Drone are pricier lookalikes.
- **Formidable Speaker** ("{1}, {T}: Untap another target permanent", ETB tutor) + Freed from the Real
  or Pemmin's Aura + Gilded Lotus: +1 mana a pass, beaten by Freed + Bloom Tender. Saryth + Freed +
  Lotus Field is listed.
- **Flash Photography** (copies a creature, no haste, $51) + Dualcaster Mage: no better than Twinflame
  + Dualcaster.
- **Zaxara**: lacks the "taps for 2+" and "any colour" tags, but its Freed, Pemmin's and Umbral Mantle
  combos are listed by name.
- **Canopy Tactician**: equal to tagged creatures that tap for 2+.
- **Tergrid's Lantern**: its untap is on an artifact, so the creature-untap templates don't apply.

## Untagged cards worth submitting for tags

- Blood Artist (gain life on creature death): Garna, Bloodfist of Keld; Poison-Tip Archer;
  Dreadhound.
- Creature that taps for 2+ mana: Canopy Tactician.
- Instant or sorcery that copies a creature: Flash Photography.
- Creature with ETB: Earthbend: Toph, Greatest Earthbender, noting that her loop needs no outlet.
- "{T}: Untap a permanent" and "Pay mana: untap a creature": Formidable Speaker, Saryth.
- Cast-a-spell untap: Kindlespark Duo, Tal Shiar Analyst, Nettle Drone. That feature has no generic
  combos, though; Pristine Skywise and Thermo-Alchemist carry it and have 0 variants.

Sources: https://edhrec.com/combos/gruul/539-5256-7038 ; https://edh-combos.com/combo/539-1315-7038/ ;
https://edhrec.com/combos/rgw/539-1090-7038 ; https://commanderspellbook.com/combo/539-1621-7038 ;
https://edhrec.com/combos/toph-greatest-earthbender
