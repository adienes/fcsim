# Seeds tried: making break-even loops pay (round 3)

Session 2026-12-06. Seed: loops that give unlimited triggers but no gain, and the scaling piece that
makes them pay. Scripts are in `combos/break-even/scripts/`.

## Method

1. `scalers.py` tagged scaling text over Commander-legal cards: trigger doublers (40), token
   multipliers (47), counter multipliers (382), mana multipliers (45), cost reducers (599), spell
   copiers (269), mana-on-cast (37).
2. `counts.py` looked up Spellbook's variantCount for the new scalers. Seven had none: Wizard's
   Staff, Lwaxana Troi, Krang, Jabs, Lt. Cmdr. Geordi La Forge, Optimization Annex, Dr. Joseph
   M'Benga. Dr. Beverly Crusher has 6, Twinflame Travelers 1.
3. The productive query was "a creature whose trigger makes mana, cards<=3, -result:mana". It
   returns break-even pairs: Birgi + Ignus (7,757), Steam-Kin + Ignus (5,596), Vision + Ignus (372),
   Goldspan + Crown of Flames (784).
4. A pair plus a doubler of its payoff, or plus a second payoff, is infinite.

## Spellbook blind spot (read this before using Spellbook for this seed)

Spellbook appears not to store a known combo plus an extra card when that card only pays off the
combo's output:

- Gravecrawler + Phyrexian Altar + Pitiless Plunderer is absent.
- EDHREC's Birgi + Ignus triples now return "No Variant matches" from the API.
- Goldspan + Crown + Korvold is kept, because Korvold changes what the loop does.

Check this seed's novelty on the web, not in Spellbook.

## Live

- **Grinning Ignus pairs plus a doubler of the payoff's trigger.** Lwaxana Troi, Twinflame Travelers
  (Elementals), Wizard's Staff, or Roaming Throne (God, Elemental, Mutant or Hero). Findings 1 and 2.
- **Goldspan Dragon + Crown of Flames plus a doubler or Steam-Kin.** Finding 4.
- **Gemstone Array plus two charge-counter replacements (Geordi + Annex).** Finding 3.

## Dead ends

- **Dr. Beverly Crusher** (doubles lifegain triggers, including her own counter trigger). Spellbook
  has her Soul Cauldron + Ballista/Triskelion lines. No card gains life when a +1/+1 counter is put,
  or lets you remove a counter from any creature to gain life (searched both ways). Prize Pig needs a
  1-mana, no-sacrifice gain of 3 or more life; none exists.
- **Krang** (doubles draw triggers). Draw-triggered mana and untaps are all "second card each turn"
  or once per turn (Rom and Leeta, Tataru Taru, Emrakul's Messenger, Tiger-Seal).
- **Jabs** (triggers of permanents you control but don't own). Needs theft; not chased.
- **Dr. Joseph M'Benga** (doubles counters on creatures). A lookalike of Corpsejack Menace and
  Doubling Season, so it only makes variants (e.g. Crystalline Crawler + Freed from the Real). Those
  rest on Freed from the Real, which is in many combos.
- **Wizard's Staff on Wizards** (equip {1}). No Wizard has a mana trigger that closes a pair: Bone
  Miser (discard a land), Vraska, Soul of Stone (Kykar-like, breaks even with Crown), Mastermind
  Plum (attack). On non-Wizards the Staff costs equip {3} and duplicates Lwaxana's role.
- **Lwaxana or Staff on Storm-Kiln Artist with Spiritcall Enthusiast.** Two Treasures against
  Scrollboost's {1}{W}: still break-even.
- **Berta + Wizard's Staff.** Cheapest untapped counter ability is Kenrith {1}{G}: break-even.
- **Kitten loops** (Phytomedic + Berta, prepare creatures + mana-on-cast). Low priority under the
  specificity rule (Kitten is in 1,909 combos). A doubler only adds a fourth card.
- **Cloud of Faeries + Deadeye Navigator** (break-even) **+ an enter-trigger doubler.** Deadeye
  Navigator is a generic engine, and Deadeye + Peregrine Drake already does it in two cards.
- **Free storm loops + Birgi** (Tidespout Tyrant + Mox Amber/Opal, Aluren + Cloudstone Curio). Work,
  but they are payoff supersets resting on Birgi (476).
- **Pitiless Plunderer + Spawnsire of Ulamog + Staff.** +2 a pass but 12 mana.
- **Geordi / Annex + Jeweled Amulet, Empowered Autogenerator or Coalition Relic.** Tap costs or
  once-per-turn removal.
- **Gemstone Array + Power Artifact + Annex.** Works (+1 a pass), but Power Artifact is a common
  combo piece; noted as an alternative in finding 3.

## Counts (Spellbook variantCount, 2026-12-06)

Lwaxana Troi 0, Wizard's Staff 0, Krang 0, Jabs 0, Geordi La Forge 0, Optimization Annex 0, Dr.
Joseph M'Benga 0, Twinflame Travelers 1, Dr. Beverly Crusher 6, Shimmerwilds Growth 6, Autumn
Willow, Harmony 1, Prize Pig 29, Haze of Rage 39, Tidespout Tyrant 51, Runaway Steam-Kin 76, Grinning
Ignus 95, Crown of Flames 98, The Vision and Scarlet Witch 104, Roaming Throne 116, Starfield
Vocalist 127, Aluren 134, Gemstone Array 142, Doc Samson 199, Yarok 221, Storm-Kiln Artist 365,
Goldspan Dragon 374, Birgi 476, Bard, King of Dale 950.
