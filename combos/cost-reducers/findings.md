# Narrow cost reducers for activated abilities: findings (round 5, 2026-12-06)

Seed: every reducer of activated-ability costs, with its scope and its floor, joined against in-scope
abilities costing {1} (or {2} with two reducers) that give back mana, an untap, a token in scope or a
counter. Granted abilities, stacking reducers and X costs included. Model find: Hazel's Brewmaster +
Mutagen Man + Bog Initiate (round 3). Spellbook was queried on 2026-12-06; card text, rulings and
prices come from the local Scryfall data.

**Stacking rule.** CR 601.2f, applied to abilities by 602.2b: "If multiple cost reductions apply, the
player may apply them in any order. If the mana component of the total cost is reduced to nothing by
cost reduction effects, it is considered to be {0}. It can't be reduced to less than {0}." A floor-1
reducer ("can't reduce the mana in that cost to less than one mana") applied first and a floor-0
reducer applied second therefore reach {0}. Only generic mana is reduced (118.7a).
`scripts/stack.py` checks any combination (`stack.py 2 1f 1` gives {0}).

**Brackets.** Bracket 2 bars intentional two-card infinites, bracket 3 bars cheap early two-card
infinites. Every entry here has three pieces. No piece below is a Game Changer.

## 1. One with the Kami + Skullclamp + Éowyn, Lady of Rohan (or Auriok Steelshaper) (variant)

**Pieces**

- One with the Kami {3}{G}: $0.33, 120 Spellbook variants.
- Skullclamp {1}: $3.32, 58 variants. Not a Game Changer.
- Éowyn, Lady of Rohan {2}{W}: $0.24, 3 variants. Or Auriok Steelshaper {1}{W}: $0.85, 16 variants.

Colour identity GW. Total mana value 8 with Éowyn, 7 with Steelshaper. Price $3.89 or $4.50. Highest
variantCount 120 (One with the Kami); every piece is under 150.

**Card text**

- One with the Kami: "Enchant creature you control. Whenever enchanted creature or another modified
  creature you control dies, create X 1/1 colorless Spirit creature tokens, where X is that
  creature's power. (Equipment, Auras you control, and counters are modifications.)" Ruling
  2022-02-18: "A creature that is equipped is considered modified no matter who controls the
  Equipment that's attached to it."
- Skullclamp: "Equipped creature gets +1/-1. Whenever equipped creature dies, draw two cards. Equip
  {1}"
- Éowyn, Lady of Rohan: "Equip abilities you activate cost {1} less to activate." Ruling 2023-06-16:
  "it will reduce an equip cost of {1} to {0}".
- Auriok Steelshaper: "Equip costs you pay cost {1} less." Spellbook's Enduring Renewal + Memnite +
  Skullclamp + Auriok Steelshaper (228-678-1778-3701) relies on the same {1}-to-{0} reduction.

**Starting conditions.** Your main phase, stack empty (equip is sorcery speed). One with the Kami
enchants a creature you won't equip, for example Éowyn herself. Skullclamp and the reducer are on the
battlefield. You control one other creature with toughness 1, such as any 1/1 token. No mana needed.

**Loop**

1. Equip Skullclamp to a creature with toughness 1. The cost is {1} − {1} = {0}.
2. The creature becomes 2/0 and dies. It was equipped, so it was modified, and its last-known power is
   2. One with the Kami creates two 1/1 Spirits, and Skullclamp draws two cards.
3. Equip Skullclamp to one of the new Spirits and repeat.

Net per pass: +1 Spirit, +2 cards, 1 death trigger, 2 creature ETBs. Each equip is optional, so the
loop is bounded by library size and stops when you choose: a 60-card library gives about 30 passes
and 31 Spirits.

**Produces:** near-infinite card draw, 1/1 Spirit tokens, death triggers and creature ETBs. No win
built in; the outlet is the hand of cards plus the token army, or any death-trigger or token payoff.

**Same loop with a different free equip**

| Free equip | Colour | Pieces | Note |
| --- | --- | --- | --- |
| Firion, Wild Rose Warrior {2}{R}, $0.60, 1 variant | RG | 3 | Skullclamp must enter after Firion; the token copy has equip {0} and is sacrificed at the next upkeep, after the loop ends. $4.25, mana value 8 |
| Bureau Headmaster {R}{W}, 3 variants | RGW | 3 | Beaten by the Éowyn row (more colours) |
| Fighter Class, level 2 | RGW | 3 | Beaten by the Éowyn row |
| Nahiri, Storm of Stone (RW identity) | RGW | 3 | Your turn only; beaten |
| Puresteel Paladin {W}{W}, 422 variants | GW | 3 + metalcraft | Needs two more artifacts; over 150 |
| Sam, Loyal Attendant + Gourmand's Talent (Skullclamp is a Food during your turn) | GW | 4 | Beaten by the three-piece rows |

**Novelty: variant.** `card:"One with the Kami" card:"Skullclamp"` gives two variants: + Pitiless
Plunderer (228-1475-4871, BG, popularity 177) and + Skirge Familiar (228-1475-1742, BG). 0 results
each for One with the Kami with Éowyn, Auriok Steelshaper, Fighter Class, Firion or Bureau Headmaster,
and for Skullclamp with Éowyn, Firion or Bureau Headmaster. One with the Kami + Puresteel Paladin
gives five variants, all with a sacrifice outlet and none with Skullclamp. Web searches found only
the Spellbook and EDHREC pages for those lines. It is the Plunderer template with Plunderer's job
(paying the {1} equip) handed to an equip reducer, which removes black.

**Competing combos**

- **Peregrin Took + Nuka-Cola Vending Machine** (mono-G, 2 pieces, popularity 63,318, mana value 6,
  $24.82). Beats ours on pieces, colours and mana value. Ours wins on price, on output kinds
  (creature tokens, death triggers, ETBs) and on specificity (120 against Peregrin's 537).
- **One with the Kami + Skullclamp + Pitiless Plunderer** (BG, popularity 177, mana value 9, $7.63).
  Different colours, so neither dominates. Ours wins on mana value, price and specificity (120
  against Plunderer's 3,282).
- **Enduring Renewal + Memnite + Skullclamp + Auriok Steelshaper** (mono-W, 4 pieces). Ours wins on
  pieces.
- **Dissection Tools + One with the Kami** (mono-G, 2 pieces): unbounded tokens and death triggers
  but no cards. Ours adds the draw.

**Commander candidates (identity fit):** Nazahn, Revered Bladesmith (GW); Cloud, Ex-SOLDIER (RGW);
any Gruul commander for the Firion row.

**Confidence:** high on the rules (One with the Kami and Éowyn rulings; Spellbook's Plunderer and
Steelshaper lines use the same interactions); high on novelty.

## 2. The Locust God + Skullclamp + Firion, Wild Rose Warrior (variant, lower tier)

The Locust God {4}{U}{R} ($6.88, 865 variants), Skullclamp, Firion ($0.60, 1 variant). UR; The Locust
God can be the commander. Mana value 10, $10.80. Firion must be on the battlefield before Skullclamp
enters, so the token copy has equip {0}. Equip the token Skullclamp to an Insect; it dies, Skullclamp
draws two, The Locust God makes two hasty flying Insects. Net +1 Insect and +2 cards a pass, bounded
by the library. `card:"The Locust God" card:"Firion, Wild Rose Warrior"` and `card:"Skullclamp"
card:"Firion, Wild Rose Warrior"`: 0. Competes with The Locust God + Skullclamp + Ashnod's Altar (UR,
popularity 5,454, $26.26), which also makes mana; ours wins on price only. Over 150 (865).

## Near misses

**A. One with the Kami + Mortarpod (or Mask of Immolation) + Firion (RG, $1.11).** Firion's token copy
equips for {0} and grants "Sacrifice this creature: … deals 1 damage to any target". Equip it to a
power-1 creature that One with the Kami doesn't enchant, sacrifice it for 1 damage, and One with the
Kami makes one Spirit; repeat. Unbounded damage. `card:"One with the Kami" card:"Mortarpod"` and
`…"Mask of Immolation"`: 0. Beaten in practice by One with the Kami + Lightning Greaves + Goblin
Bombardment (876-1475-5147, RG) and + Blasting Station (G); wins on price only, and Mortarpod must
enter after Firion.

**B. Dollhouse of Horrors + Mutagen Man + Bog Initiate (BG, $2.95).** Dollhouse makes a token copy of
Bog Initiate from your graveyard that is also an artifact, so it has "{1}: Add {B}" as an artifact
token, and Mutagen Man makes it {0}: infinite black mana. `card:"Dollhouse of Horrors"
card:"Mutagen Man, Living Ooze"`: 0; a web search found nothing. Against Hazel's Brewmaster + Mutagen
Man + Bog Initiate it wins on price but loses on setup (Bog Initiate in your own graveyard; Dollhouse
needs {1}, a tap and sorcery speed). Recorded as an alternate enabler for the round-3 find. Nexus of
Becoming is a weaker sibling.

## Beaten outright

- One with the Kami + Skullclamp with Bureau Headmaster, Fighter Class or Nahiri, Storm of Stone (RGW):
  beaten by the GW rows.
- One with the Kami + Skullclamp + Puresteel Paladin: metalcraft, and Puresteel is in 422 variants.
- Sam + Gourmand's Talent + Skullclamp + One with the Kami (4 pieces).
- The Locust God + Skullclamp + Éowyn or Steelshaper (URW): beaten by the Ashnod's Altar line.
- One with the Kami + Mortarpod + Fighter Class (RGW), + Puresteel (GW, metalcraft), or + Éowyn +
  Steelshaper (4 pieces): beaten by the Lightning Greaves and Puresteel + Blasting Station lines.
- Plate Armor or Arm-Mounted Anchor at equip {0} + One with the Kami + an outlet: beaten by Lightning
  Greaves, whose equip {0} is printed.
- Hazel's Brewmaster + Forensic Gadgeteer + Mutagen Man + Prismite (UBG, 4 pieces): beaten by the
  round-3 three-piece line.
- Forensic Gadgeteer + Sam + Gourmand's Talent + Prismite: beaten by Sam + Gourmand's Talent + Basalt
  Monolith (known).
- Leonardo da Vinci + Mutagen Man + Basalt Monolith (UG): beaten by Mutagen Man + Basalt Monolith +
  Chrome Dome (known).

## Best combos

1. One with the Kami + Skullclamp + Éowyn or Auriok Steelshaper (GW). Highest piece 120.
2. One with the Kami + Skullclamp + Firion (RG). Highest piece 120; cast-order constraint.
3. Dollhouse of Horrors + Mutagen Man + Bog Initiate (BG; alternate enabler for round 3). Highest 27.
4. One with the Kami + Mortarpod or Mask of Immolation + Firion (RG; price only). Highest 120.
5. The Locust God + Skullclamp + Firion (UR; price only). Highest 865.
