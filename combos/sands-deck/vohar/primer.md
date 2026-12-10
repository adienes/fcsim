## Gameplan

A Bracket 4 blue-black Sands of Time combo-control deck (no Thassa's Oracle). Play a tight B4 midrange/control opening using card-advantage engines (Rhystic Study, Mystic Remora, The One Ring, Orcish Bowmasters, Opposition Agent) and Vohar's looting, then close through one of three interlocking artifact/graveyard win lines:

1. **Sands of Time upkeep loop (primary):** Sands of Time + a copier (Strionic Resonator, Lithoform Engine, Abstruse Archaic, or Gogo, Master of Mimicry) + an outlet (Vohar or The One Ring looting/drawing into Blue Sun's Zenith, Walking Ballista, or Urza, Lord High Artificer).
2. **Vohar Reanimator + Gifts Ungiven → Hullbreaker Horror (secondary):** Loot or Entomb Hullbreaker Horror (or resolve an end-step Gifts Ungiven pile of Hullbreaker Horror + Reanimate + Animate Dead + Necromancy) to cheat Hullbreaker into play on turns 2–5, then loop mana rocks for infinite mana and bounces.
3. **Forensic Gadgeteer + Basalt Monolith (tertiary):** Forensic Gadgeteer reduces Basalt Monolith's untap cost from {3} to {2}, creating infinite colorless mana immediately to win with Walking Ballista, Urza, or Gogo + Vohar/The One Ring.

## How the Sands of Time loop works

- Sands of Time's upkeep trigger is yours in every player's upkeep. It toggles the permanents of the player whose upkeep it is: tapped artifacts, creatures, and lands untap; untapped ones tap.
- In your upkeep, with the Sands trigger on the stack: tap Vohar (or The One Ring) to loot/draw, tap your lands and rocks (and artifacts via Urza) for mana, and activate an untapped copier targeting the Sands trigger. The copy resolves first and untaps everything you tapped, including the copier. Repeat. Mana stays in your pool until the upkeep step ends, so every pass adds what your sources make minus the copy cost ({1} for Abstruse Archaic; {1} for Strionic Resonator or Lithoform Engine with Forensic Gadgeteer; otherwise {2}).
- Blue Sun's Zenith is an instant: cast it in the same upkeep with X greater than an opponent's library, let it shuffle back, keep looting/drawing to find it again for the next opponent, and stop before your own library runs out.
- **Starting the loop:** The copier must be untapped when the Sands trigger goes on the stack, and the first copy must be paid before anything untaps. Leave its cost open at the end of your turn, OR have Thran Turbine ({C}{C} in upkeep), OR have **Unstoppable Plan** (untaps all your rocks, copiers, Vohar, and The One Ring at your end step!), OR tap non-mana artifacts via Urza.
- **Keep copiers in step:** Without Unstoppable Plan, a copier left unused through your upkeep gets tapped by Sands. Unstoppable Plan, Tezzeret, Cruel Captain (0), and Minamo (for Gogo) all untap a tapped copier.
- **Alternative Sands payoffs:** Walking Ballista ({4} per counter; {3} with Forensic Gadgeteer) or Urza, Lord High Artificer ({5} exiles and casts your library) win even if Vohar or Blue Sun's Zenith is gone. The One Ring draws 1+2+3+... cards per upkeep loop pass with zero life loss until a future upkeep.

## Sands at instant speed & uncounterability

- **Instant-speed Sands deployment:**
  - **Whir of Invention** ({X}{U}{U}{U}, improvise): instant that puts Sands (X=4), The One Ring (X=4), Strionic Resonator (X=2), Mana Vault (X=1), or Tangle Wire (X=3) straight onto the battlefield.
  - **Liberator, Urza's Battlethopter** ({3}, flash, artifact): lets you cast colorless spells AND artifact spells with flash — including Sands of Time, Abstruse Archaic, Strionic Resonator, Lithoform Engine, The One Ring, Walking Ballista, and Tangle Wire.
  - **Borne Upon a Wind** ({1}{U}, instant, draws a card) and **Emergence Zone** ({1}, {T}, sac): flash for all spells this turn.
- **Mistrise Village:** `{U}, {T}: The next spell you cast this turn can't be countered.` Use it to make Sands of Time, Whir of Invention, Gifts Ungiven, or Blue Sun's Zenith uncounterable.
- Deploying Sands on the end step of the opponent immediately before your turn skips your untap step and starts your upkeep loop immediately with zero opponent upkeeps in between. Once your upkeep Sands trigger is on the stack, destroying Sands does not stop it or its copies (rule 113.7a).

## Vohar Reanimator, Gifts Ungiven & Hullbreaker Horror

- **Deterministic Gifts Ungiven pile (instant speed on opponent's end step):** Search for `Hullbreaker Horror`, `Reanimate`, `Animate Dead`, and `Necromancy`.
  - If they bin Hullbreaker, you have a reanimation spell in hand to cheat it in next turn for 1–3 mana.
  - If they give you Hullbreaker in hand, tap Vohar to discard Hullbreaker and reanimate it anyway.
- **Other Gifts / Entomb / Reanimate lines:**
  - `Entomb` ({B}) into `Reanimate` ({B}) / `Animate Dead` ({1}{B}) / flash `Necromancy` ({2}{B}) cheats `Hullbreaker Horror`, `Abstruse Archaic` (saving 3 mana!), `Gogo, Master of Mimicry`, or `Urza` straight onto the battlefield.
  - Casting `Necromancy` on the previous opponent's end step brings back `Abstruse Archaic` or `Gogo` with no summoning sickness on your upkeep.
  - You can also reanimate opponents' best dead creatures in B4 pods.
- **Hullbreaker Horror loops:** Any net-positive rock (`Sol Ring`, `Mana Vault`, `Mox Opal` with metalcraft, `Mox Amber` with Vohar/Gogo/Urza) paired with another mana-positive/neutral rock (`Lotus Petal`, `Basalt Monolith`, or a 2-mana rock paired with `Mana Vault`) makes infinite mana and bounces all opponents' nonland permanents and spells. Win with `Walking Ballista`, `Urza`, or `Blue Sun's Zenith`.

## Executing Deterministic Loops in the Simulator

- **Basalt Monolith + Forensic Gadgeteer:** Once both are on the battlefield and `Basalt Monolith`'s `{2}: Untap` ability is in your legal options, use `action="loop"` with `steps=[monolith_untap_index]`, `repeat=80`, `float_mana=true` to generate +80 colorless mana in ONE decision, then cast `Walking Ballista` for lethal X (or activate `Urza, Lord High Artificer` repeatedly)!
- **Sands of Time + Copier (+ Vohar / The One Ring):** In your upkeep with the `Sands of Time` trigger on the stack, use `action="loop"` with `steps=[vohar_loot_index, copier_index]` (or just `[copier_index]` to build mana first), `repeat=40`, `float_mana=true`. The engine floats all painless `{T}` mana, loots/copies through real Forge rules, protects finishers from discard, and wakes you up with 100+ mana and `Blue Sun's Zenith` in hand to deck every opponent!
- **The One Ring life management:** Watch burden counters vs burn/group-slug tables — bounce `The One Ring` (`Chain of Vapor` / `Otawara`), bargain it to `Beseech the Mirror`, or close the game before burden counters reach lethal.

## Key Synergies & Lock Tricks

- **Unstoppable Plan ({2}{U}):** Untaps all nonland permanents at your end step. Turns `Mana Vault` and `Basalt Monolith` into permanent +3 mana engines even before Sands lands, doubles `Vohar` loots and `The One Ring` draws every turn cycle, lets you tap out main phase and still hold full rock mana for interaction/first copy, and resets tapped copiers.
- **Forensic Gadgeteer + Basalt Monolith:** Gadgeteer cuts Basalt Monolith's untap from {3} to {2}, producing infinite `{C}` on the spot, cuts `Strionic Resonator`/`Lithoform Engine` to `{1}`, and floods the board with Clues for `Mox Opal`, `Whir`, `Beseech the Mirror` bargain, and `Urza`.
- **Tezzeret, Cruel Captain ({3}, loyalty 4):** `-3` fetches `Mana Vault`, `Sol Ring`, `Mox Opal`, `Mox Amber`, `Lotus Petal`, `Thran Turbine`, or `Walking Ballista`; `0` untaps `Mana Vault`, `Basalt Monolith`, `The One Ring`, `Vohar`, or a copier; gains loyalty whenever any artifact or Clue enters.
- **Top-of-deck tutors + Vohar:** Cast `Vampiric Tutor`, `Mystical Tutor`, or `Lim-Dûl's Vault`, then immediately tap Vohar to draw the tutored card into your hand on the same turn.
- **Vohar's tap loot costs ZERO mana (`{T}` only — NOT `{U}{B}`!):** Once Vohar has no summoning sickness, tap him every turn cycle for free to loot (discarding excess lands, Hullbreaker Horror/Abstruse Archaic for Reanimate, or instants/sorceries to drain 1).
- **Vohar's sacrifice (`{2}`, sac, sorcery speed):** Recasts `Demonic Tutor`, `Vampiric Tutor`, `Mystical Tutor`, `Entomb`, `Reanimate`, `Gifts Ungiven`, `Whir of Invention`, `Beseech the Mirror`, `Fabricate`, `Merchant Scroll`, `Savor the Moment`, or `Toxic Deluge` from your graveyard.
- **Opposition Agent + Wishclaw Talisman:** Hold Opposition Agent (or win the same turn) before giving away Wishclaw, or bounce Wishclaw with `Chain of Vapor` / `Hullbreaker`.
- **Under Sands:**
  - `Mana Vault` and `Basalt Monolith` untap for free every upkeep.
  - `Savor the Moment` is a 3-mana Time Walk that triggers your winning upkeep immediately.
  - `Tangle Wire`: in opponents' upkeeps order Sands first and Wire second; in yours order Wire first and Sands second.
  - Counter your own Sands trigger in an opponent's upkeep with `Stifle` or `Consign to Memory` to leave everything they tapped last turn tapped.
  - `Spectral Adversary` and `Talon Gates of Madara` permanently exile threats while Sands is out (and can save your Sands from exile removal).
