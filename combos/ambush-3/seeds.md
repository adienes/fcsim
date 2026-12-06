# Seeds tried: ambush combos, round 3 (round 9, 2026-12-06)

Scripts are in `combos/ambush-3/scripts/`; outputs stayed in the session scratchpad. Spellbook: about
20 requests, one at a time, 3 s apart, cache outside the repo; no HTTP 429. Web: two searches (Raphael
with copiers; Karolina Dean), EDHREC's Raphael combo page, Draftsim's Raphael article.

- `ambush.py`, `sb.py`, `show.py`: copied from round 8.
- `a3scan.py`: `combat [--eff …] [--side any|self|all]` lists combat-shaped triggers (attack, block,
  beginning of combat, combat damage, dealt damage) tagged ANY (can fire on another player's combat)
  or SELF; `damage` lists "dealt damage" triggers and statics with mana, Treasure, untap, token or copy;
  `forcers` lists goad, "attacks/blocks each combat if able", "must be blocked" and lure lines;
  `act` lists activations usable only in combat or on an opponent's turn that make mana, untap or copy.
- Spellbook's `features/` endpoint finds a feature by name (id 2815 is "Creature that adds mana each
  combat") but `cards/` can't be filtered by feature; use a saved list of cards with at least one combo
  and regex lookalikes for the rest.

## Step 1: payoffs and forcers collected

| Scan | Rows |
| --- | --- |
| Combat-shaped triggers with mana, untap, copy or extra-combat effects | 584 rows on 579 cards: 463 SELF, 121 cards ANY or unclassified (read by hand) |
| "Creature that adds mana each combat" carriers | 16 (Goldspan 374, Savage Ventmaw 24, Grand Warlord Radha 22, Professional Face-Breaker 19, Klauth 16, Roku 13, Old Gnawbone 7, Ant-Man 5, Tanuki Transplanter 4, Ancient Copper Dragon 3, Grim Hireling 3, Captain Lannery Storm 2, Radha Heir to Keld 2, Tesak 2, Colossal Plow 1, Ragavan 1); only Roku fires on others' combats |
| Damage-triggered abilities | 28 |
| Creature triggers adding 3+ or scaling mana that can fire off your turn | Roku, Raphael, Smaug the Impenetrable, Rattleclaw Mystic (face up), Karolina Dean (your main phase) |
| Forcers | 365 cards: 143 aimed at opponents' creatures (86 goad, 57 attack-if-able), 90 block forcers |
| Opponent-turn or combat-only activations making mana, untap or copy | 3 (Lavinia, Trade Caravan, Najeela) |
| Opponent-turn text with mana, untap or copy | 18 (12 "untap during each other player's untap step") |

Forcers by kind: lasting goad on one creature (The Sound of Drums, Psychic Impetus, Shiny Impetus,
Ghoulish Impetus, Hot Pursuit, Kang, Suspicious Captain, Balefang, Baeloth, Koloth, Mocking
Doppelganger); goad until your next turn (Disrupt Decorum, Kardur, Vengeful Ancestor, Red Death,
Frenzied Gorespawn, Maeve, Karazikar, Seifer, Geode Rager); global "attack each combat" (Grand Melee,
Warmonger Hellkite, Avatar of Slaughter, Thantis, Angler Turtle, Fumiko, Curse of the Nightly Hunt,
War's Toll, Seeker of Slaanesh, Trove of Temptation, Goblin Spymaster, Pursued Whale, The Akroan War,
Maximum Carnage); one turn (Bident of Thassa, Taunt, Alluring Siren, Siren's Call, Maddening Imp,
Nettling Imp, Rowan Kenrith, Oracle en-Vec). Block forcers: Lure, Nemesis Mask, Gift of the Deity,
Noble Quarry and 45 more lasting; Raphael itself "must be blocked". All feed Roku's any-player trigger;
none closes a new loop.

## Step 2: candidates checked (30)

1. Raphael + Echo + Aura of Dominion + Torchling: works at N ≥ 4; beaten by Raphael + Blazing Sunsteel.
2. Raphael + Gogo + Aura + Torchling: N ≥ 3, X ≥ 3; beaten the same way.
3. Raphael + Peregrine Dynamo + Voltaic Construct or Sword of the Paruns: N ≥ 4 or 5; generic.
4. Raphael + Pariah's Shield + Echo + Aura + Torchling: five cards.
5. Raphael + Pyrohemia + Pariah's Shield: asymmetric +1 a pass; beaten by Sunsteel.
6. Raphael + Pyrohemia or a pinger + Furnace of Rath, Dictate, Roaming Throne, Annie Joins Up or
   Bitter Feud: needs indestructible; beaten by Sunsteel.
7. Raphael + Lure or Nemesis Mask on your turn + Echo + Aura + Torchling: five cards.
8. Raphael + {1}{R} pingers (Shivan Hellkite, Kumano, Realm-Scorcher Hellkite): 2 mana for 1.
9. Raphael + Hornet Nest blocking together + Echo + Aura: breaks even at N = 3.
10. Smaug the Impenetrable + Echo + Aura + Torchling: 172 combos; Sunsteel pair is better.
11. Sonic the Hedgehog: tapped Treasures.
12. Jolene, the Plunder Queen + Echo or Gogo: 2 Treasures against 3 mana a pass; attacker gets them
    on others' combats.
13. Curse of Opulence + Weaver of Harmony: one Gold per {G}, Weaver stays tapped.
14. Shiny Impetus + Weaver: one Treasure per {G}, no untap.
15. Curse of Bounty + Strionic Resonator: round 7's variant; untaps the attacker too.
16. Merfolk Skyscout + Echo or Gogo: one untap a copy.
17. Cacophodon (115) + Echo or Gogo: same.
18. Deep-Slumber Titan + a {T} pinger Aura + Sunsteel: the known reflector shape; needs indestructible.
19. Sting, the Glinting Dagger + Abstruse Archaic: one copy a combat.
20. Vengeful Ancestor + Echo: 1 damage per {1}, no mana.
21. Emberwilde Captain, Aurelia the Law Above, Kardur: damage or drain outlets, no loop.
22. Puppet Master, Baeloth: one Treasure per combat or death.
23. Mirror Mockery on an opponent's attacker: one token copy per attack.
24. Lavinia, Trade Caravan, Zealous Display, Stinging Lionfish: once per turn or one-shot.
25. "Untap during each other player's untap step" cards (Seedborn Muse, Drumbellower and 10 more):
    once per turn.
26. Roku + Reveille Squad + Echo + Gogo: +3 a pass only when attacked; worse than round 8.
27. Quintessential Katana on a blocker: untaps it, no mana.
28. Fire Nation Occupation + Aura of Dominion: spell-cast trigger, not combat.
29. Rattleclaw Mystic face up + Gogo + Aura + Torchling (off-seed): X − 2 a pass; Echo breaks even.
30. Karolina Dean + Echo + Aura + Torchling (off-seed): +2 a pass; beaten by Echo + Pike.

## Dead ends, with reasons

- Mana from other players' combats is two cards: Roku and Raphael. Every other combat mana source
  says "~ attacks", "you attack" or "combat damage to a player", so it fires only on your turn.
- Damage-to-mana is Raphael alone (Smaug the Impenetrable is noncombat; Sonic's Treasures enter
  tapped), and Spellbook already lists Raphael's self-feeding loops (Sunsteel, Pyrohemia, Chain
  Lightning), which need only an indestructible effect and start from any damage.
- No-tap pingers in red or colourless cost at least as much as the damage they deal ({R} for 1 at
  best: Pyrohemia), so Raphael gains only with a doubler.
- Goad sends attackers elsewhere, so it suits Roku, not "attacks you" payoffs (round 7's point holds).
- Block triggers: none adds mana; Merfolk Skyscout and Cacophodon untap one target.
- Opponent-turn activations: Lavinia is still the only mana ability, and nothing copies a mana ability.
- Creature triggers adding 3+ mana, copied by Echo with Aura of Dominion + Torchling (3 a pass), lose
  to Echo + Pike + a mana creature unless the trigger fires outside your turn (Roku).

## Next seeds

- A card reading "whenever a player attacks, untap target creature" or "whenever a creature blocks,
  add mana" would reopen this seed; none exists yet.
- A Treasure untapper would make Sonic the Hedgehog's tapped Treasures usable.

## Counts (Spellbook variantCount, 2026-12-06)

Echo 0; Karolina Dean 0; Shiny Impetus 0; Curse of Opulence 0; Merfolk Skyscout 0; Vengeful Ancestor 0;
Kardur 0; Disrupt Decorum 0; Fumiko 0; Angler Turtle 0; Grand Melee 0; Seeker of Slaanesh 0; The Sound
of Drums 0; Bident of Thassa 0; Alluring Siren 0; Taunt 0; Puppet Master 0; Baeloth 0; Emberwilde
Captain 0; Fireblast 0; Curse of Bounty 1; Sting 1; Trove of Temptation 1; Bitter Feud 1; Mirror Mockery
1; Mithril Coat 2; Deep-Slumber Titan 3; Hornet Nest 3; Darksteel Plate 3; Comet Storm 3; Pain for All
4; Annie Joins Up 5; Fire Nation Archers 5; Chain Lightning 8; Abstruse Archaic 9; Rattleclaw Mystic 11;
Avatar Roku 13; Sonic 18; Blazing Sunsteel 18; Weaver of Harmony 24; Polyraptor 25; Raphael 26;
Pyrohemia 32; Torchling 33; Dictate of the Twin Gods 42; Furnace of Rath 43; Boros Reckoner 44; Brash
Taunter 52; Pariah's Shield 59; Red Death 67; Aura of Dominion 70; Gogo 80; The Peregrine Dynamo 98;
Cacophodon 115; Roaming Throne 116; Lure 116; Bruce Banner 132; Strionic Resonator 163; Coveted Jewel
166; Smaug the Impenetrable 172; Jolene, the Plunder Queen 173; Sword of the Paruns 180; Lithoform
Engine 315; Freed from the Real 899; Voltaic Construct 1,162. Dominance references: Raphael + Blazing
Sunsteel (2723-7283, popularity 854); Raphael + Pyrohemia (4629-7283, 1,821); Reiterate + Jeska's Will
(1878-3368, 39,765).
