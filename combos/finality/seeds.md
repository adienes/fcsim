# Seed: finality counters undone (round 9, 2026-12-06)

**Method.** `combos/finality/scripts/finality.py` modes:

| Mode | What it does | Result |
|---|---|---|
| `returners` | Classifies each finality return: when it fires (dies, cast from graveyard, end step, upkeep, combat, enter, activated, draw), its form, and its limits | 43 cards |
| `markers` | Other one-time counter markers | 29 clauses |
| `stoppers` | Effects that stop counters | |
| `removers [--self] [--free]` | Counter removers, tagged by trigger, plus SELF-OK and FREE | 78 |
| `villains` | Villains and changelings, for Thunderbolts Conspiracy | 265 |
| `payoffs --min N` | ETB or death lifegain and drains | 131 rows |

The `sentence()` helper walks up from a mode bullet to its ability header; without it, modal ETBs such
as Thornmantle Striker's, Suncleanser's and Cemetery Desecrator's were missed. Also `rx.py`, `sb.py`
(3.5 s apart, cache in the scratchpad) and `show.py` from earlier rounds. About 50 pairings checked;
each candidate searched on the web.

**Counts**
- Repeating, free or cheap returns: MMII (any creature you control, 3 life; 0 combos); Thunderbolts
  Conspiracy (Villains, free; 20); Leonardo (419); Noctis (16); Osteomancer Adept (5); Storied Veteran
  ({B}; 0); Hundred-Battle Veteran (0).
- Activated or once-a-turn returns: Winter Soldier, Grim Repriser, Proctor of Potential, Relentless
  X-ATM092, Wolfbat, Balustrade Wurm, Resurrected Cultist, Uchbenbak, Gastal Thrillroller, Tarrian's
  Journal, Overflow Submatrix.
- Self-cleaners: Medicine Runner 14, Suncleanser 18, Thornmantle Striker 0, Purging Stormbrood 0
  (flier), Sanctuary Warden 0 (flier; draws and makes a Citizen), Cemetery Desecrator 0
  (graveyard-bounded), Slippery Bogbonder 1 (moves the counter).
- Stoppers: Solemnity is the only global one; Suncleanser and Blossombind cover one object; Tatterkite
  and Melira's Keepers only themselves; Vorinclex halves opponents' counters only.
- Free outlets with low counts: Cartel Aristocrat 1, Maw of the Obzedat 1, Martyr's Cause 2, Fanatical
  Devotion 3, Dimir House Guard 6, Varolz 7, Greater Good 14; Phyrexian Ghoul 36 and Nantuko Husk 78.
  Many black outlets have 0: Vampire Aristocrat, Blood Bairn, Fallen Angel, Falkenrath Aristocrat,
  Butcher of the Horde.

**Lessons**
1. A creature whose ETB removes a counter from itself undoes finality, undying, persist and Broodmoth's
   flying counter alike, and replaces Solemnity (513) with a card in 0–18 combos. Search for
   self-cleaners first, then the engine.
2. Broodmoth returns only creatures without flying, so self-cleaning fliers (Warden, Stormbrood) are
   where MMII isn't dominated by the Broodmoth template.
3. If the removal is tied to "If you do, draw", the loop is bounded by your library. Prefer removers
   with no forced draw (Stormbrood, Runner, Suncleanser).
4. MMII needs 3 or more life a pass from the same creature. Toughness-based gain (Righteous Valkyrie,
   Sultai Flayer) suits big self-cleaners.
5. No Villain or changeling among 265 cleans its own counter, so Thunderbolts Conspiracy still needs
   Solemnity.

**Dead ends**
- Vampire Hexmage: one shot, it sacrifices itself.
- Hex Parasite: {X}{B/P} a pass, so −5 life a pass with Ashnod's Altar.
- Thrull Parasite: taps.
- Vorinclex: opponents' counters only.
- Blossombind and Suncleanser as stoppers: one object only.
- Transcendence + MMII: you lose at 20 life or less.
- "Can't lose the game" effects don't extend MMII payments (CR 119.4).
- Flying 0/0s and self-sacrificing creatures with MMII + Solemnity: nothing beyond round 8's Azorius
  Herald, Phlage, Uro and Kroxa lines.
- Missy, Valkyrie's Call and Athreos: type-restricted or cost life to opponents.
- Leonardo + Medicine Runner: Runner needs two coloured mana a pass.

**Next searches**
1. A lifegain payoff of 3 or more for a Dragon or other big self-cleaning flier, to bring entry 2 to
   two colours; or a self-cleaning Angel or Cleric with toughness 4 or more and no forced draw, for
   Righteous Valkyrie.
2. A free sacrifice outlet in green, red or blue with a low count, for Slinza + River Kelpie or Trapjaw
   Kelpie.
3. Self-cleaners with flash, or among Villains and changelings, for Thunderbolts Conspiracy without
   Solemnity.
4. Bounce-based resets: finality doesn't stop moves to hand.
