# Narrow cost reducers for activated abilities: seeds and dead ends (round 5, 2026-12-06)

Scripts in `combos/cost-reducers/scripts/`: `reducers.py` (tags Commander-legal reducers, setters and
loyalty or crew patterns with scope and floor); `abilities.py` (activated abilities with generic-only
mana ≤ N, tagged by effect and limits); `grants.py` (static grants of quoted activated abilities);
`refill.py` (triggers that remake a token kind); `clamp_engines.py` (draw- or death-triggered
creature-token makers for Skullclamp); `stack.py` (a cost under several reducers in every order);
`sb.py` (Spellbook client; cache `.sb_cache.json`, git-ignored); `show.py` (a card with its rulings).

Floor 1 means the card says it "can't reduce the mana in that cost to less than one mana"; floor 0
means no such text. Rulings confirm {0} for Mutagen Man, Boom Scholar, Fighter Class, Bureau
Headmaster, Éowyn, Cloud, Helitrooper, Fervent Champion and Professor Hojo. Stacking: CR 601.2f lets
you apply floor-1 reducers first, so floor 1 + floor 0 reaches {0}.

## Reducers of other objects' abilities (37; Spellbook variantCount, 2026-12-06)

| Reducer | Scope | Floor | Count |
| --- | --- | --- | --- |
| Mutagen Man, Living Ooze | artifact tokens you control, −1 | 0 | 12 |
| Sam, Loyal Attendant | Foods you control, −1 | 0 | 46 |
| Training Grounds | creatures you control, −2 | 1 | 428 |
| Biomancer's Familiar | creatures you control, −2 | 1 | 384 |
| Heartstone | all creatures, −1 | 1 | 168 |
| Agatha of the Vile Cauldron | creatures you control, −X (Agatha's power) | 1 | 439 |
| Zirda, the Dawnwaker | your non-mana abilities, −2 | 1 | 466 |
| Forensic Gadgeteer | artifacts you control, −1 | 1 | 94 |
| Power Artifact | enchanted artifact, −2 | 1 | 93 |
| Convergence of Dominion | cards in your graveyard, −2, needs your commander | 1 | 65 |
| Tezzeret, Betrayer of Flesh | first artifact ability you activate each turn, −2 | 0 | 61 |
| Embalmer's Tools | creature cards in your graveyard, −1 | 0 | 28 |
| Fluctuator | cycling, −2 | 0 | 94 |
| Gavi, Nest Warden | first cycle each turn for {0} | 0 | 0 |
| Silver-Fur Master | ninjutsu, −1 | 0 | 7 |
| Boom Scholar | exhaust of other permanents, −2 | 0 | 0 |
| Hulk, Gamma Goliath | power-up of other creatures, −3 | 0 | 0 |
| Advancing the Spirit | first power-up each turn for {0} | 0 | 0 |
| Dragonkin Berserker | boast, −1 per Dragon | 0 | 0 |
| Blossoming Tortoise | lands you control, −1 | 0 | 402 |
| Bladegraft Aspirant | Equipment abilities that target it, −1 | 0 | 1 |
| Professor Hojo | first ability each turn that targets your creature, −2 | 0 | 0 |
| Bureau Headmaster | equip, −1 | 0 | 3 |
| Éowyn, Lady of Rohan | equip, −1 | 0 | 3 |
| Auriok Steelshaper | equip, −1 | 0 | 16 |
| Fighter Class (level 2) | equip, −2 | 0 | 11 |
| Nahiri, Storm of Stone | equip during your turn, −1 | 0 | 3 |
| Bladehold War-Whip | equip of other Equipment, −1 | 0 | 3 |
| Dwarven Mauler | equips that target it, −2 | 0 | 0 |
| Helitrooper | equips that target it, −2 | 0 | 0 |
| Fervent Champion | equips that target it, −3 | 0 | 5 |
| Cloud, Planet's Champion | equips that target it, −2 | 0 | 1 |
| Strong Back | equips that target the enchanted creature, −3 | 0 | 2 |
| Firion, Wild Rose Warrior | token copies of your Equipment get equip −2 | 0 | 1 |
| Bruenor Battlehammer | first equip each turn for {0} | 0 | 0 |
| Forge Anew | first equip each turn (your turn) for {0} | 0 | 3 |
| Kíli the Resourceful | first equip each turn for {0}, needs an enduring story | 0 | 0 |

## Setters, printed equip {0}, loyalty and crew

| Card | Effect | Count |
| --- | --- | --- |
| Puresteel Paladin | Equipment have equip {0} with metalcraft | 422 |
| Lightning Greaves | equip {0} printed | 243 |
| Umbral Mantle | equip {0} printed | 308 |
| Grafted Wargear | equip {0} printed | 89 |
| Shuko | equip {0} printed | 79 |
| Leather Armor | equip {0} printed | 0 |
| Nahiri, the Lithomancer | her Equipment token has equip {0} | 0 |
| Heart of Kiran | crew alternative (remove loyalty) | 125 |
| Carth the Lion | loyalty abilities cost an extra +1 | 41 |
| Oath of Teferi | loyalty abilities twice each turn | 39 |
| Kaito, Dancing Shadow | Kaito's loyalty abilities twice | 0 |
| Urza Assembles the Titans | loyalty abilities twice (chapter III) | 1 |

## Food bridges (make Sam a floor-0 reducer for more objects)

Ragost, Deft Gastronaut ("Artifacts you control are Foods", 126); Gourmand's Talent (during your
turn, artifacts you control are Foods, 45); Ygra, Eater of All (other creatures are Food artifacts,
543).

Other counts used: Hazel's Brewmaster 52, Night of the Sweets' Revenge 13, Ninja Pizza 38, Kwia
Vigorbloom 664, Lurking Roper 84, Famished Paladin 109, Nuka-Cola Vending Machine 105, Peregrin Took
537, Loki, God of Mischief 0, Cephalid Illusionist 30, Skullclamp 58, Koll 330, Enduring Renewal 577,
Memnite 428, Mortarpod 9, Mask of Immolation 8, Crackdown Construct 80, Dan Lewis 27, The Locust God
865, One with the Kami 120, Fecundity 95, Dollhouse of Horrors 11, Nexus of Becoming 0, Feldon of the
Third Path 301, Brenard 13, Ashnod's Altar 6,726, Phyrexian Altar 5,781, Pitiless Plunderer 3,282.

## Self-reducers (54; each cuts only its own ability)

None loops. By reason:

- **Needs {T}:** Tamiyo's Logbook, Esquire of the King, Starport Security, Towashi Guide-Bot,
  Deepwood Denizen, Mirror of Galadriel, Wayta, Jodah's Codex, Suus Mahna Practitioner, Waterbending
  Scroll, Baru, The Lonely Mountain, Voldaren Estate, Battlefield Butcher, Diary of Dreams, Flying
  Drone, Hylda's Crown of Winter, Mariposa Military Base, Raft Security Officer, Whtz.
- **Needs a sacrifice or discard:** Survey Mechan, Warp Speed, Qiqirn Merchant, Exploding Barrel,
  Quest for the Necropolis, Thaumaton Torpedo, Vindictive Flamestoker, the Kamigawa channel lands.
- **One-shot or coloured:** Etherium Pteramander, Pteramander, Llanowar Greenwidow, Grim
  Giganotosaurus, Nemesis of Mortals, Razorlash Transmogrant, Sanctum of Tranquil Light, Seafloor
  Stalker, Sewer Crocodile, The Dominion Bracelet.
- **Gives nothing back:** Mobilized District, Astute Terraformer, Radha's Firebrand, Balamb Garden,
  Kami of Jealous Thirst.
- **Equipment:** Plate Armor and Arm-Mounted Anchor reach equip {0} but are beaten by Lightning
  Greaves; Belt of Giant Strength and Warrior's Blades have no loop payoff; Crown of Gondor and
  Ghostfire Blade stop at {1}; Dragonfire Blade gets no reduction on colourless tokens.

## Dead ends, with reasons

- **Exhaust (Boom Scholar):** the cheapest generic-only exhausts cost {3}, and exhaust is once per
  object.
- **Ninjutsu (Silver-Fur Master):** every ninjutsu cost has a coloured symbol. Known loops: Satoru or
  Thousand-Faced Shadow + Peregrine Drake, Great Whale or Palinchron.
- **Power-up and boast:** once per object or once per turn.
- **Cycling (Fluctuator, Gavi):** the card has to come back to hand. Fluctuator's 94 combos are the
  Escape Protocol and The Necrobloom families.
- **Embalmer's Tools and Convergence of Dominion:** graveyard abilities are one-shots. Known lines:
  Tools + Reassembling Skeleton, Bloodsoaked Champion or Cult Conscript + Phyrexian Altar, Slimefoot;
  Convergence + Drownyard Temple.
- **Mutagen Man + Forensic Gadgeteer** (free {2} artifact-token abilities): no refill trigger. Clue
  refills fire on death or landfall, never on a Clue sacrifice; none for Food; Lander only Seedship
  Agrarian and Horizon Explorer; no discard-to-Blood or explore-to-Map trigger.
- **Mutagen Man's 12 known combos:** Mechanized Production, Donatello, token copies of Basalt Monolith
  via Chrome Dome or Cogwork Assembler, Esix + Biovisionary.
- **Sam is fully mapped** (46 combos): Gourmand's Talent + Basalt Monolith; Ragost + Basalt Monolith;
  Talent + Staff of Domination + mana Elves; Ygra + Bog Initiate, Initiates of the Ebon Hand or
  Farrelite Priest; Brenard + Bog Initiate; Exchange of Words; Shelob.
- **Floor-1 reducers alone** (Training Grounds, Biomancer's Familiar, Heartstone, Zirda, Agatha,
  Gadgeteer, Power Artifact): their Basalt and Grim Monolith lines are known. Stacked with a floor-0
  reducer they free {2} or {3} abilities of artifact tokens and equip {3} (Zirda + Éowyn), but no new
  three-piece loop.
- **X costs:** Chimeric Staff, Chimeric Coils, Demonspine Whip, Snake Basket, Illusionary Mask, Steel
  Hellkite. A reducer only cuts the fixed generic part.
- **Bladegraft Aspirant:** the only non-equip Equipment abilities that target are on Lightning Spear
  and Bloodthirsty Blade.
- **Equip attach triggers:** almost all combat triggers.
- **"Equipped creature dies" Equipment besides Skullclamp** (Transmogrant's Crown, Slayer's Plate,
  Avacyn's Collar, Oathkeeper, Halvar's Sword, Resurrection Orb, Scythe of the Wretched, Harvest
  Hand): none has −1 toughness, so each needs a sacrifice outlet.
- **Known equip-reducer templates in Spellbook:** Koll + Skullclamp, Mortarpod or Mask + a 0-drop with
  Steelshaper, Fighter Class or Fervent Champion; Enduring Renewal + Memnite + Skullclamp + Steelshaper
  or Puresteel; Crackdown Construct + Dan Lewis + any equip reducer; Oathkeeper + Skirk Prospector + a
  reducer; Firion, Fervent Champion, Cloud or Bladegraft Aspirant + Crackdown Construct.
- **Payoffs on activation or targeting:** Loki, God of Mischief and Elrond are once each turn; Kwia is
  once each turn and in 664 combos; Crackdown Construct is generic.
- **Copy-makers that give Mutagen Man an artifact token copy:** Dollhouse of Horrors (near miss B),
  Nexus of Becoming (weaker), Feldon (temporary), Leonardo (beaten), Brenard (adds white), Shelob
  (needs Spider damage), the two Saheelis (UR).
- **First-ability-each-turn reducers:** Tezzeret, Professor Hojo, Bruenor, Forge Anew, Kíli.
- **Blossoming Tortoise:** 402 combos; the land abilities it frees need {T}.

## Open threads

- Other creature-token-on-death or token-on-draw engines for a free Skullclamp besides One with the
  Kami and The Locust God. `clamp_engines.py` found none without a type restriction.
- Zirda + Éowyn or Steelshaper makes any equip of {3} or less free. No three-piece loop found yet.
