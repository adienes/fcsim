# Seeds tried: copied abilities and abilities that cost nothing (round 3, 2026-12-06)

**Seed.** Cards that copy activated or triggered abilities, reduce activated-ability costs, or allow
alternative payment, joined against the abilities they can affect.

**Scripts** (in `combos/copied-abilities/scripts/`): `copiers.py` (copier and reducer classes);
`abilities.py` (per-ability split with source tags; its colourless tag is wrong for MDFCs); `sb.py`
(Spellbook client with 3 s spacing and a cache, `.sb_cache.json`, which is not committed); `txt.py`
(compact oracle text).

## Worked (see findings)

- Echo + Pike; Echo + The Fifth Doctor (also Lulu, Veteran Beastrider and Copperhorn Scout as
  partners); Weaver + Grim Reaper's Sprint (also Weaver + Aggravated Assault); Weaver + Unstoppable
  Plan; Echo + Nimbleclaw Adept.
- The general pattern: a cheap tap copier copies an "untap two others" or "untap all" ability that
  stays on the stack.
- Copies ignore activation limits ("only once each turn", "only as a sorcery"), because a copy is
  not activated.
- Next search: other once-per-turn or sorcery-speed untap abilities with a copier whose source
  restriction they meet.

## Dead ends

**Copiers**

- **Echo with a single partner (two-card Echo combos).** A scripted scan found no creature that both
  taps for 2+ mana and untaps others; the only hit was Emrakul, the Exigent Doom.
- **Echo + Pike alone.** A copied "other" can't untap Pike; it needs a mana creature.
- **Verrak, Warped Sengir.** Life-cost abilities don't refund life. The only pay-life untaps are
  Beledros Witherbloom (once each turn) and Phyrexian Colossus.
- **Scientist Supreme of A.I.M.** Once each turn.
- **Pit Automaton.** Exhaust is one shot.
- **Kirol, Attentive First-Year.** Once each turn.
- **Sunken Palace.** Graveyard cost, and once per untap.
- **Peter Parker's Camera.** Three film counters, then done.
- **Dynaheir.** Needs a 4+ mana activation, and it is in 350 combos.
- **Loyalty copiers** (Rowan's Talent, Leori). One activation a turn. Rowan's Talent + Teferi,
  Temporal Archmage + The Chain Veil is beaten by Teferi + Chain Veil.
- **Soulbright Seeker.** "Third time this turn": once a turn.
- **Firebender Ascension.** No attack triggers make extra combats without a "first combat" or exert
  limit.
- **Abstruse Archaic + Genji Glove.** {1} per extra combat; no gain.
- **Ashnod the Uncaring + Shilgengar + Falkenrath Forebear.** Costs {B} per loop. Ashnod doesn't copy
  graveyard abilities.
- **Ertha Jo + Pike + Kiora's Follower + a dork.** Four cards.
- **Echo + Raph & Leo.** Only vigilance creatures keep attacking.
- **Echo + Karlach, Fury of Avernus or Scourge of the Throne.** The extra combats come without
  untaps.
- **Echo + Ioreth of the Healing House.** Needs a legendary creature that taps for 2+, and Ioreth is
  in 197 combos.
- **Echo + Village Bell-Ringer.** Gilraen + Bell-Ringer is reusable in fewer colours.
- **Echo or Gogo + Xolatoyac, the Smiling Flood or The Thirteenth Doctor.** The copier needs a
  counter on itself.
- **Weaver + Faces of the Past.** Needs creature types to line up (Snake Druid), and it is one shot
  per death.
- **Weaver + Jeskai Ascendancy or All-Out Assault.** Four colours, and All-Out Assault's untap is a
  delayed trigger.
- **Lithoform Engine, Gogo or Adric + Nimbleclaw Adept or Pike.** They work but need more mana per
  pass than Echo; also uncatalogued.
- **Strionic Resonator or Lithoform Engine + Grim Reaper's Sprint.** The copier is an artifact and
  isn't untapped.
- **The Peregrine Dynamo.** It can copy Pike's and the Fifth Doctor's abilities (legendary sources),
  but it is in 98 combos. Not pursued.
- **Chrome Dome + Command Chair.** Token copies of Command Chair enter tapped.

**Cost reducers**

- **Reducers that stop at one mana** (Training Grounds, Biomancer's Familiar, Heartstone, Zirda,
  Agatha, Power Artifact, Forensic Gadgeteer, Convergence of Dominion). Their Monolith lines are
  known.
- **Mutagen Man.** Free abilities for Blood, Map and Mutagen tokens, but no explore payoff to feed
  Maps: 15 cards match `o:/whenever[^.]*explores/`, none useful.
- **Sam (Foods) and Embalmer's Tools (graveyard creatures).** No {1}-only return. Unshakable Tail
  costs {2} and a Clue.
- **Blossoming Tortoise.** In 402 combos (generic).
- **Self-reducing abilities** (Kami of Jealous Thirst once each turn; Waterbending Scroll, Diary of
  Dreams and similar tap-draw cards). One per untap.
- **Equip {0} reducers.** No attach trigger that loops.

**Unbound Flourishing**

- No X ability without {T} makes mana.
- Unbound + Magus of the Candelabra needs Freed from the Real (899) or Hapatra (1, net X−3, eight
  lands).
- Ashaya + Magus + Unbound is a variant of Ashaya + Magus + Illusionist's Bracers.
- Kurkesh + Candelabra of Tawnos + Voltaic Key nets X−3, but Candelabra is generic (182) and a High
  Tide version is known.
- Berta + Unbound + Freed breaks even (Fractal tokens, no mana).

## Not finished

- A scan of paid self-untap abilities (Glimmerbell, Horseshoe Crab, Simic Ragworm, Morphling, Fain,
  Saryth, Hope Tender, Ley Weaver and others) as targets for cost reducers and copiers is listed but
  not evaluated.
- No copier with a counter on itself was found for the Xolatoyac or Thirteenth Doctor lines.
