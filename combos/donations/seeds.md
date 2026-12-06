# Seeds tried: donation mirrors (round 7, 2026-12-06)

Scripts are in `combos/donations/scripts/`. The Spellbook response cache stayed in the session
scratchpad. One request at a time, 3 s apart, 60 s wait on HTTP 429; no 429s occurred.

- `donate.py`:
  - `donors [-v]`: donate effects by repeatability and cost.
  - `grants [-v]`: Auras that grant a "you" ability.
  - `watchers [KIND] [-v]`: self-watchers with effect classes, and flags for limits and "may".
  - `losers [-v]`; `closers KIND [-v]`.
  - `join [-v]`: donated watcher X→Y against your closer "opponent does Y → that player does X".
  - `inverse [-v]`: opponent-watchers with a mandatory "you draw" or "you lose life", and token makers
    on opponent draws. Bowmasters' amass falls outside its regex; add it by hand.
- `known_mirror.py [--max-cards N] [--key NAME]`: pieces of round 6's cached known combos that are
  mandatory self-watchers, where every other piece can reach an opponent.
- `cards.py`, `show.py`, `sb.py`, `tag.py`: copies from earlier rounds (tag.py gained a sys.path fix
  so it runs under `python3 -I`).

## Counts

| Set | Count |
| --- | --- |
| Donate abilities (cards) | 102 (98): activated 7, activated with {T} 6, triggered 19, upkeep or step 16, loyalty 2, limited 4, static 14, ETB 8, spell 25 |
| Self-watcher abilities (cards) | 1,947 (1,888): upkeep 744, cast 516, dies 120, land 92, gain 81, draw 76, attack 74, damage 59, sac 59, leave 42, discard 35, state 25, tapped 11, lose 9, mill 4, token 4, counter 4 |
| Automated watcher × closer joins | 61 |
| Known combo rows with a donatable piece | 415 (111 pieces) |
| Inverse watchers | 33 |
| Token makers on opponent draws | Troi, Xyris (+ Bowmasters by amass) |
| Spellbook "Donate a Permanent" cards | 31 |

## Pairings checked (piece → partner → outcome)

Lose-the-game and static self-harm:
1. Transcendence + any donor: variant of Zedruu + Transcendence.
2. Immortal Coil + Fractured Identity: variant.
3. Forbidden Crypt donated + Rest in Peace or Bojuka Bog: beaten by Demonic Pact + Harmless Offering.
4. Marina Vendrell's Grimoire + Megrim, Tinybones, Liliana's Caress, Raiders' Wake or Fell Specter:
   four pieces, one opponent.
5. Lich donated: leaves you at 0 life.
6. Pariah, Pariah's Shield, With Great Power donated onto your Stuffy Doll or Brash Taunter: a
   mandatory draw, or four pieces.

Lose life → draw (Vilis 117):
7. + Underworld Dreams, Razorkin Needlehead, Nekusar, Ob Nixilis the Hate-Twisted, Fate Unraveler,
   Scrawling Crawler, Sheoldred, Bowmasters, Spiteful Visions, Zurzoth: known or variants.
8. + Curse of Fool's Wisdom: round 6's lookalike.
9. + Notion Thief + Psychosis Crawler: near miss.

Damage → draw:
10. Body of Knowledge + Bowmasters or a draw punisher: known.
11. Illusory Ambusher: dies to 1 damage.
12. Flumph: the receiver chooses the target opponent.

Damage or life loss → sacrifice or discard:
13. Phyrexian Negator, Phyrexian Totem, Lich's Tomb, Volatile Rig, Swarmborn Giant + Mayhem Devil or
    Vengeful Tracker: the receiver sacrifices the watcher itself.
14. Jagged Poppet + Megrim or Tinybones: Megrim hits the player, not the Poppet.
15. Oath of Lim-Dûl + Megrim + Mayhem Devil: near miss.

"Each opponent" and resource watchers:
16. Glint-Horn Buccaneer, Magmakin Artillerist, Brallin, Psychosis Crawler donated: they now hit you.
17. The Locust God, the counter-on-draw family, Drogskol Reaver, Horizon Chimera, Shabraz: they only
    help the receiver.

Inverse donation (opponent-watcher with "you draw"):
18. Kothophed + Bowmasters + Illness in the Ranks, Engineered Plague (Army) or Virulent Plague:
    passes (alternate in finding 1).
19. Massacre Girl, Known Killer + Bowmasters + Illness: passes (finding 1).
20. Kothophed or Massacre Girl + Troi + Illness: near miss.
21. Kothophed or Massacre Girl + Xyris + Illness: four colours.
22. Kothophed or Party Dude + Smothering Tithe: the receiver may pay {2}.
23. Kothophed + Bowmasters with deathtouch or wither instead of a shrinker: fails.
24. Altanak, Ruric Thar, Old Fat Spider + Bowmasters + a donor: the known Altanak family.
25. Nezahal, Kraum, Niv-Mizzet Parun, Esper Sentinel donated: your casts make A draw, but no loop.
26. Assault Suit carrying Kothophed or Massacre Girl: five pieces.

Donated Auras and others:
27. Betrayal, Coercive Impetus, Spirit Link, Vampiric Link, Soul Link, Bequeathal, Fruit of the First
    Tree, Shiny Impetus, the reanimation Auras: one-shot, or help the receiver.
28. Zidane, Xantcha, Sire of Stagnation, Wedding Ring: no free repeatable donor closes a loop in under
    four pieces.

## Dead ends, with reasons

- A donated watcher's "may", targets and choices belong to the receiver.
- Self-watchers whose effect hits "each opponent" hit you once donated.
- Resource watchers only help the receiver unless something converts the resource; the only working
  conversion found is "opponent draws → your ping or token".
- Lich and Lich's Mastery: donating them costs you, or protects the receiver.
- No card makes an opponent draw when a creature enters under your control, and no single card both
  makes a token on an opponent's draw and kills it, so every inverse-donation loop has four cards.

## Next seeds

- **Self-excluding harm watchers.** "Sacrifice a permanent other than this" and "unless you discard"
  wording (Oath of Lim-Dûl's shape): self-harm watchers a receiver can't dodge.
- **A two-in-one opponent-draw piece**: a token that dies on its own when an opponent draws would make
  the Massacre Girl and Kothophed lines three cards.
- **Spellbook template gaps**: Fateful Handoff + Vilis + Underworld Dreams isn't generated although
  Handoff carries "Donate a Permanent".

## Counts (Spellbook variantCount, 2026-12-06)

Kothophed 0; Massacre Girl, Known Killer 0; Illness in the Ranks 0; Virulent Plague 0; Troi 0; Megrim 0;
Party Dude 0; Forbidden Crypt 0; Oath of Lim-Dûl 3; Krav 4; Notion Thief 9; Psychosis Crawler 10;
Engineered Plague 18; Xyris 26; Peer into the Abyss 38; Fateful Handoff 70; Wrong Turn 70; Harmless
Offering 96; Vilis 117; Smothering Tithe 146; Orcish Bowmasters 170; Carnival of Souls 644; Pitiless
Plunderer 3,282.
