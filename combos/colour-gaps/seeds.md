# Seeds tried: gaps by colour identity (round 2)

- **Method.** Scripts are in `combos/colour-gaps/scripts/`.
  - `gap_map.py fetch [--two]` queried Spellbook one request at a time, 2.5 s apart: 100 queries
    for the top 25 by popularity and 100 for the top 50 two-card combos, covering the 5 mono and 10
    two-colour identities and 4 results. `pivot`, `table`, `show` and `summary` print the map.
  - `pie_counts.py` counts the effects that close loops in each mono identity.
  - `one_out.py IDENT FEATURE` lists known combos that need exactly one card from outside the gap's
    colours, to show what the colours lack.
  - `loops_in_identity.py` pairs triggered and activated abilities inside an identity. It is noisy;
    use `--trig-only`.
  - The query caches were kept in the session scratchpad, not the repo. Rebuilding them takes about
    9 minutes of queries.
- **Colourless combos** (Sensei's Divining Top + Mystic Forge + a cost reducer, Staff of
  Domination, Aetherflux Reservoir) fit every identity and set the bar in every cell.
- **W draw:** closed by the colour pie.
  - No white card draws on lifegain or gains on a draw; both searches returned 0.
  - White draw engines pay per card (Dawn of Hope, {2}) or trigger on casting.
  - One-colour-away scan: the single outside piece is always a blue top-of-library caster or cost
    reducer, Bolas's Citadel or Sheoldred, a scaling mana creature for Staff, or Peregrin Took.
  - White's only scaling mana sources are Codsworth (restricted mana) and Serra's Sanctum (Game
    Changer).
- **W mana:** closed beyond the known Livio + Village Bell-Ringer.
  - 1 white card untaps lands.
  - The untap-target cards are one-shot, attack triggers, once each turn (DOT-7 Repair Squad), need
    a Gideon (Companion of the Trials), or phase the target out (The Pandorica).
- **B mana and WB mana:** closed.
  - Black has 1 card that untaps permanents and 0 that untap lands.
  - No white or black card turns lifegain, drain or a death into mana (search returned 0).
  - Bone Miser (discarded lands make {B}{B}) and Carnival of Souls were read; neither closes a loop
    on its own.
- **R draw and RW draw:** closed. Red's triggered draw is rummage or impulse exile; 1 red card has a
  plain "you draw" trigger.
- **U damage:** closed. 0 blue cards drain each opponent; every route uses Aetherflux Reservoir or
  Psychosis Crawler.
- **G damage:** closed beyond what is known.
  - 0 green cards drain each opponent, and green has no tap-to-drain (search returned 0).
  - Heroic Feast + Walking Ballista needs lifelink from colourless gear (Spellbook 3693-7743).
  - Lurking Roper lines all need a lifelink grant, and Spellbook has them.
- **GU damage:** closed. Nothing specific to Simic. Lush Oasis has 0 Spellbook combos. Squallmonger
  and Ifh-Bíff Efreet hit everyone, you included. Venerated Rotpriest gives poison, not damage.
- **U tokens:** not a gap (25 two-card combos, the cheapest under $1).
- **B draw (live):** this gave Starving Revenant + Lich's Mastery.
  - Every card that gains life on a draw was listed (14).
  - Every card that draws on lifegain or opponent life loss was listed (10).
  - Revenant's only free partner that Spellbook lacks is Lich's Mastery. Drogskol Reaver, Marina
    Vendrell's Grimoire, Niv-Mizzet, Ghost Counsel and Kefka are already known.
- **Dead ends:**
  - Second-card-each-turn drainers + Lich's Mastery (Gixian Puppeteer, Raven Eagle, Kang, Zimone
    and Dina, Dr. Pulaski): once each turn.
  - Revenant + Oloro / Well of Lost Dreams / Dawn of Hope: pay per loop.
  - Revenant + Nefarious Lich / Lich: decks you out (near miss).
  - Vilis + Spiteful Visions: damages you on every draw (near miss, not checked in Spellbook).
  - Gleaming Splendor: once each turn.
  - Wan Shi Tong: about 40 Spellbook combos already.
  - Sunscorched Desert: 1 Spellbook combo; the Nantuko line is a 4-piece variant.
  - Also already known or not loops: Farrelite Priest (in WB combos), Minimus Containment, Pestered
    Wellguard / Intruder Alarm lines, Pensive Professor + Wizard Class + Psychosis Crawler.
- **Other agents' seeds, not chased:** Livio + Village Bell-Ringer and Displacer Kitten lines
  (blink); Vito, Oloro and Ketramose as commander pieces.
