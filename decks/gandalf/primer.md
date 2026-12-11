## Gameplan

A Jeskai Legendary-Wizards & big-spell free-cast deck built around **Gandalf, Party Guest** (`{1}{U}{R}{W}`):
*"At the beginning of combat on your turn, you may cast an instant or sorcery spell with mana value X or less from your hand without paying its mana cost, where X is twice the number of legendary Wizards you control."*

- **Gandalf triggers immediately on the turn he enters** at Beginning of Combat (no haste needed!).
  - Alone: X = 2 (`Brainstorm`, `Ponder`, `Preordain`, `Expressive Iteration`, `Snap`, `Path`, `Swords`).
  - With 1 other Legendary Wizard: X = 4 (`Gifts Ungiven`, `Irenicus's Vile Duplication`, `Frantic Search`, `Will of the Jeskai`, `Mizzix's Mastery`, `Flame of Anor`, `Generous Gift`).
  - With 2 other Legendary Wizards: X = 6 (`Surge to Victory`, `Savage Beating`, `Time Warp`, `Temporal Manipulation`, `Karn's Temporal Sundering`, `Lórien Revealed`, `Baral's Expertise`, `Raise the Palisade`).
  - With 3+ other Legendary Wizards: X = 8 (`Jeskai Revelation`, `Sea Gate Restoration`).

## Curves & Key Synergies

- **Turns 1–3:** Prioritize hitting `{U}{R}{W}` land drops (`Ponder`, `Preordain`, `Expressive Iteration`, `Lórien Revealed` Islandcycling `{1}` if short on lands/colors), 2-mana rocks (8 rocks total for Turn-3 Gandalf), and cheap Legendary Wizards (`Ashling, Rekindled`, `Balmor, Battlemage Captain`, `Jace, Vryn's Prodigy`, `Kitsa`, `Baral`, `Ral`, `The Emperor of Palamecia`, `Samut, Tyrant of Naktamun`, `Vivi Ornitier`, `Vraska, Soul of Stone`, `Venat, Heart of Hydaelyn`, `Gandalf, Goblins' Bane`).
- **Multiplying Gandalf's free-cast trigger:**
  - `Irenicus's Vile Duplication` (`{3}{U}`, free at X=4!) creates a flying non-legendary copy of `Gandalf, Party Guest` → two free casts every combat!
  - `Sakashima the Impostor` copying `Gandalf, Party Guest` is ANOTHER Legendary Wizard (boosts X by +2 AND gives a second free cast!).
  - `Wizard's Staff` equipped to Gandalf (`Equip Wizard {1}`) and `Harmonic Prodigy` each double Gandalf's Beginning-of-Combat trigger!
- **Protection & Board Control:**
  - `Samut, Tyrant of Naktamun` (`{1}{U}` Legendary Wizard) gives ALL your instants & sorceries **Split Second** (uncounterable `Surge to Victory`, `Gifts Ungiven`, extra turns, and wipes!).
  - `Linvala, Shield of Sea Gate` sacrifices to save your entire Wizard board from wipes.
  - Use `Blasphemous Act` or `Raise the Palisade` (naming Wizard or Spirit — one-sided bounce!) to clear blockers before a lethal `Surge to Victory` combat, and `Jeskai Revelation` to swing tempo and gain 4 life.

## Primary Win Conditions (Close the Game Decisively!)

Don't just spin wheels for value — actively assemble a **`Surge to Victory`** kill once you have Gandalf + 2 other Legendary Wizards (`X = 6`) and any flyers or clear attack lanes (`Gandalf`, `Kykar` Spirits, `Irenicus's` copy, `Linvala`, `Vraska`, or post-`Raise the Palisade` / `Baral's Expertise`):

1. **Infinite Combats + Infinite Gandalf Triggers (`Surge to Victory` + `Savage Beating`):**
   - Put `Savage Beating` (`{3}{R}{R}`, MV 5) in your graveyard (via `Gifts Ungiven`, `Jace`, `Kitsa`, `Ashling`, `Frantic Search`, `Will of the Jeskai`, or casting it earlier), then free-cast **`Surge to Victory`** (`{4}{R}{R}`, MV 6) off Gandalf at Beginning of Combat exiling `Savage Beating`.
   - Every creature you control gets `+5/+0` until end of turn. Whenever **any** creature deals combat damage to a player, `Surge` casts a free copy of `Savage Beating` (still during combat!) — choose the extra-combat mode to untap all your creatures and get another combat phase (which also triggers `Gandalf, Party Guest` again at Beginning of Combat!). Repeat until every opponent is dead.
   - **`Balmor, Battlemage Captain`** (`{U}{R}` Flying Legendary Wizard) makes `Surge to Victory` nearly impossible to chump-block: casting `Surge` (and every copied spell!) triggers Balmor for `+1/+0` and **trample** across your entire board (doubled by `Veyran`/`Harmonic Prodigy`/`Wizard's Staff`), punching lethal damage through tokens to guarantee `Surge` triggers — and turning `Kykar` Spirits / `Vraska` Sculptures into a backup lethal combat kill even without `Surge`.
   - `Savage Beating` is also a strong standalone free-cast at `X >= 6` (right at Beginning of Combat!) for an extra combat + extra Gandalf trigger, or double strike for lethal.
2. **1-Card Deterministic Setup with `Gifts Ungiven` (`{3}{U}`, Instant — free at `X = 4`):**
   - Cast `Gifts Ungiven` on an opponent's end step (or free off Gandalf at `X = 4`) naming: **`Surge to Victory`, `Savage Beating`, `Mizzix's Mastery`, `Time Warp`** (or `Will of the Jeskai` if `Time Warp` is already in hand/graveyard).
   - If the opponent bins `Savage Beating` + `Time Warp` → you hold `Surge to Victory` with `Savage Beating` already in the graveyard for the instant infinite-combat win.
   - If the opponent bins `Surge to Victory` + `Savage Beating` → free-cast `Mizzix's Mastery` (`X = 4`!) targeting `Surge to Victory`, whose copy exiles `Savage Beating` from your graveyard for infinite combats!
   - If the opponent bins `Mizzix's Mastery` + `Time Warp` → free-cast `Surge to Victory` exiling `Time Warp` for `+5/+0` and **one extra turn per creature that connects** (or loot `Savage Beating` into the yard first!).
3. **Backup `Surge to Victory` & Extra-Turn Kills:**
   - Exiling **`Time Warp`** or **`Temporal Manipulation`** (MV 5; both go straight to your graveyard after resolving!) gives your whole board `+5/+0` and **multiple free extra turns** whenever creatures connect.
   - Exiling **`Jeskai Revelation`** (MV 7) gives `+7/+0` + repeated bounce / 4 damage / two 1/1 prowess Monks / draw 2 / gain 4 per hit; exiling a cycled **`Lórien Revealed`** (MV 5) gives `+5/+0` and draw 3 per hit.
   - Use **`Solve the Equation`** proactively to tutor **`Surge to Victory`** (if a big spell/extra turn/`Savage Beating` is already in your graveyard) or **`Gifts Ungiven`** (if you need both halves!).
