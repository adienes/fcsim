# Combo search: results

Searches run with `prompts/combo-discovery.md`. Each folder holds one search's findings, its log of
seeds tried (`seeds.md`) and its scripts; what they share is in `lib/`. This page ranks the combos from all of them together. The
card data is from 2026-11-19, and the Spellbook checks were run on 2026-12-05 and 2026-12-06.

**How they are ranked.**

- **Beaten outright:** a known combo with the same result, in the same colours or fewer, is at
  least as good on every count. **Sidegrade:** it wins on at least one count that matters to some
  deck; the count is named.
- **Specific or generic:** a combo whose work is done by a piece that already loops with almost
  anything is that piece's discovery, not a new one. The measure is the number of Spellbook combos
  each piece is already in (`variantCount` from Spellbook's cards endpoint, 2026-12-06), and the
  "most-used piece" column gives the highest. Displacer Kitten is in 1,909; Lwaxana Troi is in 0.
- **Mana value:** the total mana value of the named pieces, the cost of casting them all; open slots
  ("a mana creature") are added in words. Activation costs to start the loop aren't counted.
- **Speed:** when the loop can run once the pieces are out. *Instant* runs whenever you have
  priority; *sorcery* needs your main phase and an empty stack; a named step (your end step, an
  opponent's declare-attackers step) means the loop runs only then. *T+1* means a piece taps or
  attacks, so it must have been on the battlefield since your turn began; *same turn* means it can
  go off the turn the last piece lands.

## Specific: every piece in fewer than 150 known combos

| Combo | Colours | Mana value | Speed | Status | Most-used piece | Competes with | Wins on |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Splinter Twin + Nimbleclaw Adept (+ any land) | UR | 8 + a land | sorcery, T+1 | not in Spellbook or on the web | Splinter Twin, 132 | Splinter Twin + Deceiver Exarch; Hullbreaker Horror + Mox Amber | each hasty token copy is a new object with its own "only once each turn", so it untaps the original and a land: +1 mana and a hasty 2/3 a pass, the only two-card Twin line that makes mana. Sorcery speed. Kiki-Jiki (834) works too |
| Reflection of Kiki-Jiki + Nimbleclaw Adept + Sol Ring (or another permanent tapping for 2+) | UR | 8 (Fable of the Mirror-Breaker) | sorcery; T+1 after Fable flips (T+3 from casting Fable) | not in Spellbook or on the web | Sol Ring, 141 (a replaceable slot) | Splinter Twin + Nimbleclaw Adept | the same loop with a {1} copier: every piece is good alone, and the tokens die at end step |
| Gul Dukat, Colonial Prefect (commander) + Fraying Omnipotence | B | 12 | sorcery (Fraying Omnipotence); kills at your end step, same turn | variant (Wound Reflection's role); Spellbook's tag covers Dukat but no combo is published | Fraying Omnipotence, 6 | Fraying Omnipotence + Wound Reflection; Vito + Exquisite Blood | every opponent loses at your end step with a commander piece, for $2; not a loop |
| Troi, Winging It + Dire Undercurrents | WUB | 9 | your turn, any time; same turn (a blue creature entering or an opponent's draw starts it) | not in Spellbook or on the web | Dire Undercurrents, 8 | Mind Over Matter + Temple Bell | two cards, free to run: each blue Faerie entering makes an opponent draw, and each opponent draw on your turn makes a blue Faerie. Only opponents draw, so it decks them and leaves you a flying army; the mirror of the known The Watcher in the Water + Dire Undercurrents, which draws your own deck |
| Hazel's Brewmaster + Transmutation Font + Nimbleclaw Adept (exiled by Hazel) | UB | 13 | sorcery, same turn (the Foods aren't creatures) | not in Spellbook or on the web | Hazel's Brewmaster, 52 | Hullbreaker Horror + Mox Amber; Transmutation Font + Academy Manufactor + Clock of Omens | each Food the Font makes gets Nimbleclaw's "untap two other target permanents" through Hazel, and a new object each time, so "only once each turn" never binds: untap the Font and a land, +1 mana and a Food a pass, at sorcery speed, for about $6 |
| Troi, Winging It + Aura of Dominion + Red Death, Shipwrecker | WUR | 8 | your turn, any time; T+1 (Red Death taps) | variant (Xyris, the Writhing Storm's role) | Aura of Dominion, 70 | Red Death + Chromatic Orrery + Freed from the Real; Xyris + Aura of Dominion + Red Death | Red Death's tap makes an opponent draw and adds {R}; Troi's new Faerie and the {R} pay Aura of Dominion to untap Red Death. Free each pass, decks opponents and leaves fliers, for $6 against the Orrery lines' $42; your turn only |
| Lwaxana Troi, Charming Guest (commander) + Runaway Steam-Kin + Grinning Ignus | R | 7 | sorcery (Ignus); T+1 (Lwaxana taps) | variant: not in Spellbook, but an Arena guide says two Steam-Kin-like triggers make Ignus infinite, and Lwaxana is the new second trigger | Grinning Ignus, 95 | Reiterate + Jeska's Will; Birgi + Steam-Kin + Ignus | no condition on opponents' hands or lands, $2.53, and the commander is a piece; found independently by the commander and break-even searches. Twinflame Travelers (UR) can replace Lwaxana and needs no activation |
| Doctor Doom, Unrivaled (commander) + Demonic Consultation | B | 5 | instant, T+1 (Doom taps) | variant (Thassa's Oracle's role) | Demonic Consultation, 10 | Doctor Doom + Leveler; Thassa's Oracle + Demonic Consultation | an instant win for {B} against Leveler's 5-mana creature; against Thassa's Oracle, mono-black, no Game Changer, and always available from the command zone |
| Starving Revenant + Lich's Mastery | B | 10 | instant: any draw starts it; same turn (needs 8 permanent cards in your graveyard) | variant (Sheoldred's role) | Starving Revenant, 71 | Sheoldred, the Apocalypse + Lich's Mastery | about $1 against $83, and it drains an opponent for every card drawn; it needs eight permanent cards in your graveyard, and the loop is mandatory and empties your library |
| Echo, Perceptive Prodigy (commander) + Fleet Captain Christopher Pike + any creature that taps for 2+ mana | U | 7 with Omen Hawker, 9 with Palladium Myr | instant, T+1 | not in Spellbook or on the web | Echo 0, Pike 0; the third piece is any such creature | Basalt Monolith + Forensic Gadgeteer | instant-speed mana with either dedicated piece as commander, $0.79 for the two, and no artifacts with Kozilek's Channeler or Omen Hawker. Pike untaps Echo and the mana creature; Echo copies Pike's ability, still on the stack, for {1} a time |
| Weaver of Harmony + Grim Reaper's Sprint + creatures making {G} and one more mana | RG | 7 + mana creatures | sorcery; the mana creatures need T+1 (Sprint gives Weaver haste) | not in Spellbook or on the web | Weaver of Harmony, 24 | Combat Celebrant + Helm of the Host | Weaver copies the Aura's "untap each creature you control; extra combat" trigger for {G} a time: unlimited main-phase mana and combats, assembled in one turn (Sprint gives Weaver haste) for 4–7 mana |
| Echo, Perceptive Prodigy + Nimbleclaw Adept + Sol Ring or Lotus Field | U | 8 (7 with Lotus Field) | sorcery, T+1 | not in Spellbook or on the web | Nimbleclaw Adept, 41 | Basalt Monolith + Forensic Gadgeteer | a copied ability isn't activated, so Adept's "only once each turn" doesn't stop Echo's copies; the third piece is a staple, or a land |
| Adric, Mathematical Genius + The Thirteenth Doctor (both commanders) + Mona Lisa, Science Geek or Heronblade Elite with 3 counters | UG | 8 | your end step, T+1 | variant (Gogo, Master of Mimicry's role) | Heronblade Elite 82; Mona Lisa 73 | The Thirteenth Doctor + Gogo | both dedicated pieces start in the command zone: in your end step Adric copies Team TARDIS for {2}{U}, untapping himself and the mana creatures. One deck card instead of Gogo's two; loses {U} a pass to Gogo, and needs counters on Adric and on the mana creature, which taps for its power in any one colour |
| Echo + The Fifth Doctor + any mana creature | WU | 7 + a mana creature | your end step, T+1 | variant (Adric's role); likely played already | The Fifth Doctor, 2 | Adric + The Fifth Doctor | breaks even at {1} a pass, so one mana creature gives unlimited +1/+1 counters |
| Weaver of Harmony + Unstoppable Plan + nonland mana sources | GU | 5 + mana sources | your end step, T+1 | variant (Strionic Resonator's role) | Weaver of Harmony, 24 | Strionic Resonator + Unstoppable Plan | one mana less a pass, $5 cheaper, no artifact |
| Gemstone Array + Lt. Cmdr. Geordi La Forge (commander) + Optimization Annex | U | 9 | instant, same turn | variant (Pir + Doubling Season's roles) | Gemstone Array, 142 | Hullbreaker Horror + Mox Amber | instant speed, no legendary needed, mana of any colour; two charge-counter replacements turn Array's {2} into four counters |
| The Vision and Scarlet Witch + Grinning Ignus + Lwaxana Troi | R | 9 | sorcery (Ignus); T+1 (Lwaxana taps) | variant | The Vision and Scarlet Witch, 104 | the Steam-Kin version above | a built-in win: the loop also grows Vision into an arbitrarily large flyer |
| Clive, Ifrit's Dominant + Barbara Wright + Metastatic Evangel + any haste source | RW | 10 + a haste source | sorcery, same turn (needs haste) | variant (Terra, Magical Adept's role) | Barbara Wright, 78; Clive 0; the fourth is any haste source | Terra + Barbara + haste; Storm-Kiln Artist + Haze of Rage | Clive turns into a Saga that read ahead starts at chapter II; Evangel's proliferate reaches chapter III, which returns Clive: {6} in, {8} out, plus two proliferates and an optional wheel a pass. Terra's back face makes it five-colour, so this is the pattern in two colours, with Barbara as a commander beside The War Doctor; loses on pieces (4) |
| Hazel's Brewmaster + Mutagen Man, Living Ooze + Bog Initiate (exiled by Hazel; or Dollhouse of Horrors copying Bog Initiate from your graveyard) | BG | 8 (13 with Dollhouse of Horrors) | instant, same turn | variant (Sam, Loyal Attendant's role) | Hazel's Brewmaster, 52 | Magus of the Coffers + Staff of Domination; Hazel + Sam + Bog Initiate | Hazel's Food gets Bog Initiate's "{1}: Add {B}" and Mutagen Man makes it free: unlimited black mana with no Swamp count, and without Sam's white |
| Urabrask // The Great Work + Barbara Wright + Dathon, His Heart Open + Crime Novelist or Reckless Fireweaver | WURG | 12 (11 with Reckless Fireweaver) | sorcery, same turn, after three instants or sorceries | not in Spellbook or on the web | Urabrask, 92 | Hullbreaker Horror + Mox Amber | read ahead starts the Saga at chapter II (three Treasures), Dathon's {2} lore counter reaches chapter III, which returns Urabrask; Novelist turns the Treasures into +3 a pass. A weak sidegrade: 4 pieces, and three instants or sorceries cast first |
| One with the Kami + Skullclamp + Éowyn, Lady of Rohan or Auriok Steelshaper (or Firion, Wild Rose Warrior) | GW (RG with Firion) | 8 (7 with Auriok Steelshaper) | sorcery (equip), same turn | variant (Pitiless Plunderer's role) | One with the Kami, 120 | One with the Kami + Skullclamp + Pitiless Plunderer; Peregrin Took + Nuka-Cola Vending Machine | an equip reducer makes Skullclamp's {1} equip free; each 1/1 dies as a 2/0 and One with the Kami makes two Spirits: draw your library and keep a Spirit army, for about $4. Bounded by the library |
| Splinter Twin + Infernal Captor (+ a sacrifice or death payoff) | R | 8 + a payoff | instant, T+1 | not in Spellbook; one Archidekt deck note pairs Captor with Kiki-Jiki and Twin | Splinter Twin, 132 | Splinter Twin + Goblin Sharpshooter; Splinter Twin + Marvin, Murderous Mimic | the token copy exploits itself, and its trigger untaps the original (both by Captor's rulings). The listed Sharpshooter and Marvin lines already give instant-speed deaths, so Captor wins only on real sacrifice triggers (Korvold as commander), price ($0.10 against Sharpshooter's $27) and stealing a creature on the last pass. A weak sidegrade |
| Reveille Squad + Echo, Perceptive Prodigy + Lavinia, Foil to Conspiracy + Prodigal Sorcerer | WU | 13 | an opponent's declare-attackers step, T+1 | not in Spellbook or on the web | Prodigal Sorcerer, 2 | Echo + Fleet Captain Christopher Pike + a mana creature; Heliod, Sun-Crowned + Walking Ballista | an ambush: it goes off only when an opponent attacks you. Echo copies the Squad's untap-all trigger, Lavinia pays for Echo, and the Sorcerer pings once per pass, killing everyone in the attacker's combat. Alluring Siren or Trove of Temptation forces the attack. Gogo, Master of Mimicry also works in Echo's place: it breaks even on mana, but the pings are free. Loses to Echo + Pike on reliability; wins on the trigger condition and $2.36 |
| Avatar Roku, Firebender + Echo, Perceptive Prodigy + Aura of Dominion (on Echo) + Torchling, with Comet Storm | UR | 16, + Comet Storm paid from the loop | any player's declare-attackers step, T+1 (Echo taps) | not in Spellbook or on the web | Aura of Dominion, 70 | Reiterate + Jeska's Will; Neheb, the Eternal + Aggravated Assault | goes off whenever any player attacks, even an opponent attacking another opponent: Echo copies Roku's six-red trigger, and the Aura (paid by tapping Torchling, which untaps itself for {R}) untaps Echo. +3 red a pass until end of combat; Comet Storm kills every opponent before blockers. Goad (Red Death) forces the spark |
| Avatar Roku, Firebender + Gogo, Master of Mimicry + Aura of Dominion (on Gogo) + Fire Nation Archers | UR | 15 | any player's declare-attackers step, T+1 (Gogo taps) | not in Spellbook or on the web | Gogo, 80 | Niv-Mizzet, Parun + Curiosity | the same spark, and it kills by itself: each Archers activation deals 2 to each opponent and makes the Soldier that pays the Aura to untap Gogo, and Gogo's two copies make 12. +2 a pass |
| Echo, Perceptive Prodigy + Xolatoyac, the Smiling Flood (+ any counter on Echo, e.g. Snakeskin Veil) | GU | 9 (10 with Snakeskin Veil) | your end step, T+1 | not in Spellbook or on the web (round 3's near miss: Spellbook treats a counter on the copier as setup in Gogo + The Thirteenth Doctor) | Echo 0, Xolatoyac 0 | The Thirteenth Doctor + Gogo; Staff of Domination + Priest of Titania | at your end step Echo copies Xolatoyac's "untap each permanent you control with a counter on it" for {1}, untapping itself and the lands Xolatoyac flooded: +1 a pass with two flooded lands. {1} a copy against Gogo's {2}, basic lands as the mana, $1.47, Xolatoyac a precon commander. The Peregrine Dynamo (98) also works in Echo's place: it has haste, so the loop runs the turn it lands, but Xolatoyac then can't be the commander |
| Echo, Perceptive Prodigy + Jorn, God of Winter + Thermal Flux (or Rimefeather Owl) on Echo | BGU | 7 (13 with Rimefeather Owl) | your declare-attackers step, T+1 | variant (Strionic Resonator's role) | Rimefeather Owl, 8 (Jorn 7) | Strionic Resonator + Jorn + Thermal Flux | Echo made snow copies Jorn's attack trigger, untapping every snow permanent; {1} a copy against {2}, $0.86, and Strionic is in 163 combos. Jorn can be the commander |
| Abstruse Archaic + Sands of Time | colourless | 8 | your upkeep, T+1 | variant (Strionic Resonator's role) | Abstruse Archaic, 9 | Strionic Resonator + Sands of Time; Tawnos + Sands of Time | in your upkeep, tap everything, then Abstruse copies the Sands trigger for {1}; the copy untaps it all. Coloured mana in any deck, every piece under 150, {1} a copy against {2}; Sands is symmetric stax. Make the last activation copy another colourless ability (Coalition Relic, Temple Bell), or Abstruse is still tapped at your next upkeep. A deck built on it is in `sands-deck/` |
| Echo, Perceptive Prodigy + The Thirteenth Doctor + creatures with counters tapping for 2+ | GU | 6 + mana creatures (8 with Incubation Druid) | your end step, T+1 | variant (Gogo's role) | The Thirteenth Doctor, 57 | The Thirteenth Doctor + Gogo | {1} a copy against Gogo's {2}: Incubation Druid with a counter alone nets +2 a pass. Rishkar, Peema Renegade (46) needs no mana creature: every creature with a counter taps for {G}, and its ETB places two of the counters, so Echo, the Doctor and Rishkar net +1 a pass on their own |
| Meathook Massacre II + Sanctuary Warden + Righteous Valkyrie + a free sacrifice outlet (Cartel Aristocrat or Martyr's Cause) | WB | 15 (16 with Martyr's Cause) | instant, same turn | not in Spellbook or on the web | Righteous Valkyrie, 12 | Mikaeus, the Unhallowed + Solemnity + Ashnod's Altar | Warden removes Meathook's finality counter from itself as it returns, so no Solemnity is needed, and it flies, so Luminous Broodmoth can't do Meathook's job. Each pass: pay 3 life, Valkyrie gains 5 (7 under its own anthem), draw a card, make a Citizen, two deaths. Bounded by your library; every step is optional. Purging Stormbrood + Sultai Flayer in place of Warden and Valkyrie is unbounded (+1 life a pass) but WBG and draws nothing |
| Venser, Visionary Traveler (commander) + Kithkin Spellduster or River Kelpie + Martyr's Cause or Fanatical Devotion | WU | 13 | instant, same turn | variant (Denry Klin's role in Denry + Kelpie + Ashnod's Altar) | River Kelpie 19 (Spellduster 3) | Denry Klin + River Kelpie + Ashnod's Altar; Spark Double + Kelpie + Ashnod's Altar | Venser's two extra +1/+1 counters cancel persist's −1/−1 counter, so the creature persists every time. The outlet is a $1 white enchantment instead of Ashnod's Altar (6,724), and Venser is a planeswalker, so creature removal and wipes miss the engine. Unlimited deaths and ETBs with Spellduster; Kelpie draws your library. No mana |
| Glamdring, Foe-hammer + Sprout Swarm, on a creature with power 4 or more | GU | 4 + a creature with power 4 or more | instant (after a sorcery-speed equip), same turn | variant (Witherbloom, the Balancer's role) | Sprout Swarm, 69 | Earthcraft + Squirrel Nest | spell-cast triggers (storm, magecraft) with the tokens, at instant speed; loses on pieces |

## One piece in a few hundred known combos

| Combo | Colours | Mana value | Speed | Status | Most-used piece | Wins on |
| --- | --- | --- | --- | --- | --- | --- |
| Rok-Tahk, Budding Scientist (commander) + Pili-Pala | G | 8 | instant, T+1 (Pili-Pala taps) | variant (Careful Cultivation's role) | Pili-Pala, 306 | the commander is a piece; against Selvala + Staff of Domination |
| Lwaxana Troi (commander) + Birgi, God of Storytelling + Grinning Ignus | R | 8 | sorcery (Ignus); T+1 (Lwaxana taps) | not in Spellbook | Birgi, 476 | as the Steam-Kin version, with a piece that is stronger alone and costs $26 |
| Lwaxana Troi (commander) + Hellkite Charger + Fire Nation Palace (or Avatar Roku) | R | 8 (14 with Avatar Roku) | your combat; T+1 (Lwaxana taps) | variant (Roaming Throne's role) | not counted | unlimited combats with a reusable engine and a land as the second piece; a weak sidegrade to Hellkite Charger + Sozin's Comet |
| Troi, Winging It + Krav, the Unredeemed (commander, with Regna) + Smothering Tithe | WB | 13 | your turn, any time; same turn | variant (Orcish Bowmasters' and Pitiless Plunderer's roles) | Smothering Tithe, 146 | Treasures one on one, and Krav grows from the command zone; Tithe is a $61 Game Changer, so it's a weak sidegrade |
| Doctor Strange, Surgeon (commander) + Aetherflux Reservoir + Purity | W | 15 | instant, same turn (needs 50 life) | variant (Rhox Faithmender's role) | Aetherflux Reservoir, 209 | the only mono-white commander in the Aetherflux + Purity lifegain-doubler slot |
| Massacre Girl, Known Killer (given to an opponent with Fateful Handoff) + Orcish Bowmasters + Illness in the Ranks (or Kothophed, Soul Hoarder in Massacre Girl's place) | B | 11 (13 with Kothophed) | sorcery (Fateful Handoff), same turn | not in Spellbook or on the web | Orcish Bowmasters, 170 | your shrunken Army dies, so the opponent's Massacre Girl makes them draw, and Bowmasters pings and amasses again: about 70 pings to split, and the receiver decks. Against Krav + Bowmasters + Pitiless Plunderer: specificity (170 against 3,282), price, and you draw 4; loses on card count (4 against 3) |
| Goldspan Dragon + Crown of Flames + Lwaxana Troi (or Runaway Steam-Kin, or Roxanne, Starfall Savant) | R | 8 | sorcery (Crown is an Aura); T+1 with Lwaxana, same turn with Steam-Kin | not in Spellbook or on the web | Goldspan Dragon, 374 | mana of any colour from the known break-even Goldspan + Crown pair, with no combat needed |

## Generic: built on Displacer Kitten (1,909 combos) or Flickering Hound (685)

These pass the checks but rest on a universal engine. Details are in `new-mechanics/` and
`blink-engines/`.

- Displacer Kitten + Emeritus of Ideation + Smothering Tithe (WU, not in Spellbook): decks each
  opponent and makes Treasures, at instant speed.
- Displacer Kitten + Skycoach Conductor + Cloud of Faeries or Peregrine Drake (U, not in
  Spellbook): unlimited mana.
- Displacer Kitten + Elite Interceptor + Bloom Tender (WUG, not in Spellbook): mana and cards.
- Displacer Kitten + Heroes for Hire + Crown of Flames (UR), + Arcade Gannon + Lotus Petal (WU),
  + Emeritus of Abundance + Lion's Eye Diamond (GU), + The Holodeck + Lotus Petal (U): variants.
- Flickering Hound + Shrieking Drake + Peregrine Drake (WU): not in Spellbook, but described by
  MTGRocks in September 2026.

## Beaten outright or low value

- **Foreboding Statue + Freed from the Real + All Will Be One** (UR): beaten by All Will Be One +
  The Red Terror (R, 2 cards).
- **Displacer Kitten + Molten-Core Maestro + Strife Scholar** (UR): needs setup that two-card Izzet
  mana combos don't.
- **Displacer Kitten + Emergency Phytomedic + Berta** (WUG) and **Spiritcall Enthusiast +
  Storm-Kiln Artist + Birgi** (RW): break even on mana.
- **Noggle Robber + Nim Deathmantle + Ashnod's Altar** (RG): breaks even, and needs a fourth card
  to win.
- **Dargo, the Shipwrecker + Jeska, Thrice Reborn (both commanders) + Phyrexian Altar or Thermopod**
  (R): Dargo's known loop gives unlimited commander casts, so Jeska enters with that much loyalty and
  her −X kills three opponents. Known on the web (edh-combos.com 7363, deck lists) but missing from
  Spellbook, where Jeska has no combos; worth submitting.
- **Toph, Greatest Earthbender + Ashaya, Soul of the Wild** (RG): once Toph dies or enters without
  being cast, X is 0, so she earthbends herself into a 0/0, dies and returns, with no outlet. The loop
  was published with a sacrifice outlet (Toph + Ashaya + Altar of Dementia, Zuran Orb, Blasting
  Station), but Spellbook has withdrawn those ids and lists only blink versions. The outlet-free form,
  where any one removal spell, blink or Green Sun's Zenith starts it, is unlisted. Ashaya has 1,380
  combos.
- **Meathook Massacre II + Solemnity** (B): every creature you control comes back for 3 life, and no
  Spellbook combo uses it. With Solemnity only Azorius Herald closes a loop, and known lifegain and
  death-trigger combos beat that. Round 9's Sanctuary Warden row above needs no Solemnity.
- **Mikaeus, the Unhallowed + Sanctuary Warden + a free outlet** (WB): Warden removes its own undying
  counter, drawing a card and making a Citizen each pass; Medicine Runner's role in 628-3826-4050.
  Unlisted, but Mikaeus is in 1,038 combos. **Meathook Massacre II + Suncleanser + Righteous
  Valkyrie** also loops (+1 life a pass), but Luminous Broodmoth + Suncleanser (listed) does it
  without the life cost.
- **Gogo or Adric + Virtue of Loyalty** (WU): Weaver of Harmony + Virtue's loop moved into Azorius,
  untapping attackers too; Gogo is in 80 combos. Weaker Echo lines: Moraug's delayed combat untap,
  Unswerving Sloth's saddled attack, Caetus's end-step untap.
- **Strionic Resonator + Xolatoyac** (GU), with a counter on Strionic (Surge Node): copies Xolatoyac's
  untap for {2}, untapping itself and the flooded lands; gains with three. The land-based analogue of
  Strionic + Unstoppable Plan, and Strionic is in 163 combos. Round 8 wrongly ruled it out.
- **Raphael, Ninja Destroyer + Echo + Aura of Dominion + Torchling** (UR): unlimited red mana when
  Raphael blocks a 4-power attacker; beaten by Raphael + Blazing Sunsteel. **Karolina Dean, Runaway +
  Echo + Aura + Torchling** (WUBRG): copies her WUBRG main-phase trigger; beaten by Echo + Pike.
- **Abdel Adrian + Agent of the Iron Throne (both commanders) + Animate Dead** (WB): known, the
  standard combo for that pair.
- **Georgiou, Terran Emperor + Soul Conduit + Wall of Blood** (B) and **Georgiou + Ad Nauseam**:
  Platinum Angel's role, unlisted on Spellbook but in Draftsim's Georgiou guide.
- **Splinter Twin + a "{T}: untap" creature** (Seeker of Skybreak, Kiora's Follower, Fatestitcher, Vizier of
  Tumbling Sands, Kelpie Guide, Aphetto Alchemist, Tidewater Minion) and **Twin + Reptilian Recruiter**:
  Spellbook lists all of them with Kiki-Jiki but none with Twin. Worth submitting; in UR they lose to
  Twin + Pestermite, and Seeker (RG) and Follower (GUR) are narrow sidegrades.
- **D'Vana Tendi** as a commander copy of Kiora's Follower (GU): its combos lose to Hullbreaker
  Horror + Mox Amber and Marvin + Ioreth.

## What the searches showed

- Spellbook keeps up with new sets: most loops built on popular new cards were already listed.
- What it misses: a new card that copies an old combo piece's role (Rok-Tahk, Lwaxana, Doctor
  Doom), and a new card's effect closing an older engine (the "enters prepared" creatures).
- Commanders are the richest seed for sidegrades. A commander that is a combo piece is always
  available, and 96 of 344 loop-capable commanders checked have no Spellbook entries at all.
- A copy of an ability isn't activated (Gogo's ruling, 2025-06-06), so "only once each turn" and
  "only as a sorcery" bind only the original. A cheap copier with a source restriction (Echo copies
  from creatures, Weaver of Harmony from enchantments) turns a limited "untap two" or "untap all"
  ability into a loop, and Spellbook has almost none of these.
- A cheap way to a sidegrade: a known pair that only breaks even, plus a new trigger or counter
  doubler with no Spellbook combos of its own (Lwaxana Troi, Geordi La Forge, Optimization Annex).
  Spellbook seems not to store such supersets at all, so their novelty has to be checked on the web.
- A colour identity wider than the combo needs leaves the pattern open in fewer colours. Terra,
  Magical Adept's back face adds all five colours, so every Terra combo is five-colour; Clive does the
  same job in RW.
- Forcing opponents to act is the bottleneck for loops through their triggers: nothing forces an
  opponent to cast, gifts are one-shot, and most effects that hand them cards say "may". The loop
  that closed (Troi + Dire Undercurrents) uses an effect that targets a player, with no choice for
  them.
- Spellbook generates combos from feature tags, and new cards lag: Georgiou lacks "Lich", Doctor
  Strange lacks "Doubler - Lifegain". A card that already carries the tag has its variants coming,
  so check `features` before calling a swap unlisted. Popular new legends also get combo write-ups
  on Draftsim and mtgrocks within weeks.
- Of 83 near misses logged by the first ten searches, 12 closed and 3 passed. One missing card would
  close five of them: an artifact untapper with no tap cost, payable in colourless. None exists yet.
- Cost reducers stack in any order you choose (CR 601.2f), so a reducer that says it can't go below
  one mana, applied first, plus one with no floor, reaches {0}. Narrow reducers with no floor (Mutagen
  Man for artifact tokens, Éowyn and Steelshaper for equip) are where the free loops are.
- Each new object has its own "only once each turn" (Volrath's Shapeshifter and Carnival Barker
  rulings). Spellbook tags Kiora's Follower as an untapper but not Nimbleclaw Adept, whose untap is
  once each turn, so pairs that make a fresh Nimbleclaw every pass are missing: Hazel's Brewmaster's
  Foods, Splinter Twin's tokens.
- Universal engines dominate any search that doesn't filter them: four of five round 2 blink finds
  used Displacer Kitten. Rank by the most-used piece.
- `colour-gaps/gap-map.md` lists Spellbook's best combo for each mono and two-colour identity and
  four results. Seven of the eight thin cells are closed by the colour pie itself: white can't turn
  lifegain into cards, black can't untap, red only draws by rummaging, and blue and green have no
  card that drains each opponent.
