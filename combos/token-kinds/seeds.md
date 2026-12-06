# Seeds tried: token kinds other than creatures and Treasure (round 3, 2026-12-06)

**Counts.** Commander-legal cards, tagged by `scripts/count_tokens.py`: make / sac / trig / other.

| Kind | Any | Make | Sac | Trig | Other |
| --- | --- | --- | --- | --- | --- |
| Food | 188 | 112 | 48 | 16 | 47 |
| Clue | 172 | 79 | 20 | 21 | 76 |
| Blood | 50 | 29 | 10 | 4 | 19 |
| Map | 15 | 12 | 0 | 1 | 2 |
| Junk | 15 | 12 | 1 | 1 | 3 |
| Powerstone | 34 | 19 | 1 | 0 | 15 |
| Incubator | 35 | 20 | 0 | 0 | 15 |
| Lander | 21 | 17 | 0 | 0 | 4 |
| Gold | 4 | 2 | 0 | 0 | 2 |
| Shard | 5 | 2 | 0 | 0 | 3 |
| Mutagen | 19 | 16 | 0 | 1 | 3 |
| Heartwood | 6 | 3 | 0 | 0 | 3 |
| Vibranium | 6 | 4 | 0 | 0 | 2 |
| Role | 38 | 38 | 0 | 24 | 0 |
| Treasure (reference) | 374 | 269 | 17 | 11 | 96 |

**Bridge classes:** sac_artifact_cost 303, token_replace 96, artifact_token_untap 71, artifact_enter
49, token_copy 37, sac_artifact_trigger 26, artifact_leave 19, artifact_token_enter 15, token_mana 5.

**Scripts** (`combos/token-kinds/scripts/`): `token_kinds.py` (lists token kinds);
`count_tokens.py` (tagging and bridge counts); `dump_kind.py`, `dump_bridge.py` (dump oracle text);
`token_loops.py` (loop-graph search over token, artifact and creature events with a cost model; its
"counter" condition matches only +1/+1 counters); `rulings.py` (reads `data/scryfall/rulings.jsonl.gz`,
because `fcsim cards show` prints none); `sb.py`, `sb_cards.py` (Spellbook variants and variantCount,
3 s apart); `show.py` (card text); `recent.py` (new token-kind cards).

**Spellbook variant counts (2026-12-06)**

- Universal (avoid): Animation Module 2,239; Krark-Clan Ironworks 2,049; Shilgengar 1,874; Pitiless
  Plunderer 3,282; Clock of Omens 974; Cauldron Familiar 826; Academy Manufactor 791; Warren
  Soultrader 759; The Ooze 615; Basking Broodscale 588; Ygra 543; Peregrin Took 537; Tireless
  Provisioner 530; Devoted Druid 390; Tippy-Toe (both cards) 268; Tireless Tracker 265; Lonis,
  Genetics Expert 243; the "{T}: untap a permanent" creatures 188–262; Battered Golem 197.
- Middling: Ragost 126, Eloise 120, Camellia 105, Nuka-Cola 105, Worldwalker Helm 99, Samwise Gamgee
  95, Barret 93, Michelangelo 78, Crime Novelist 73, Experimental Confectioner 67, Hazel's Brewmaster
  52, King Macar 48, Sam, Loyal Attendant 46, Gourmand's Talent 45, Krenko, Baron of Tin Street 44,
  Flitwing 40.
- Low: Ulvenwald Mysteries 33, Donatello, the Brains 32, Lonis, Cryptozoologist 32, Case of the
  Pilfered Proof 28, Bog Initiate 27, Ekthi 24, Transmutation Font 24, Gilded Goose 24, Pippin 22,
  Falkenrath Forebear 21, Gemcutter Buccaneer 21, Astrid Peth 19, Tamiyo's Journal 19, Genghis Frog
  18, Roxanne 16, Seedship Agrarian 16, Asmoranomardicadaistinaculdacar 14, Esoteric Duplicator 13,
  Piper Wright 13, Jenny Flint 12, Mutagen Man 12, Slagstone Refinery 12, Voldaren Bloodcaster 12,
  Bill the Pony 10, Rose, Cutthroat Raider 6, Feasting Troll King 6, Armed with Proof 5, Gyome 5,
  Osteomancer Adept 5, Bonecache Overseer 5, Greta 4, June 4, Wicked Wolf 4, Mirkwood Bats 4, Senator
  Peacock 3, Mushroom Watchdogs 3, Tempting Witch 3, Insatiable Frugivore 2, Savvy Hunter 1,
  Moonstone Eulogist 1.
- Zero: The Cabbage Merchant, Bilbo, Fellow Conspirator, Persuasive Interrogators, Maraleaf Rider,
  Dyfed, the Guiding Hand, Trail of Crumbs, Rapacious Guest, Sierra, Thornvault Forager, Sweettooth
  Witch, Honored Dreyleader, Graf Mole, Erdwal Illuminator, Teysa, Opulent Oligarch, Thorough
  Investigation, Fleeting Memories, Gluttonous Guest, Sanguine Statuette, Glass-Cast Heart,
  Topography Tracker, Progenitor Exarch, Elvish Vatkeeper, Splinter, the Mentor, Jaws, Corpseberry
  Cultivator, Banquet Guests.

**Seeds tried**

- **Food.** Nuka-Cola + Gourmand's Talent or Ragost + a free outlet: known template (KCI, Atog,
  Arcbound Ravager, Wicked Wolf, Mushroom Watchdogs and many more). "Maraleaf Rider / Wicked Wolf /
  Bill the Pony → Nuka-Cola → Bilbo" cycles are false: Bilbo acts only on Food creation, and
  Nuka-Cola makes a Treasure. Peregrin + Bilbo + Krenko, Baron of Tin Street works, but Peregrin is
  universal. Food sacrifice → creature token (Camellia, Experimental Confectioner) goes back to Food
  only through Ygra (universal). Boneyard Desecrator gives a Treasure only for outlaws; Squirrels,
  Rats and Human Soldiers aren't outlaws. The Cabbage Merchant needs an untapper. Hazel's
  Brewmaster: all 52 Spellbook combos read; Devoted Druid, Sam lines, Pippin lines, Synod Artificer
  lines and Kiki-Jiki are known.
- **Hazel's Brewmaster + Mutagen Man + Bog Initiate:** passed (findings 1).
- **Hazel's Brewmaster + an untapper:** new engine, beaten (see findings).
- **Clue.** Every loop needs a free artifact sacrifice outlet (universal) or Lonis, Genetics Expert
  (universal). Senator Peacock + Ulvenwald + Soultrader: life-limited and universal. Peacock +
  Ulvenwald + Boneyard Desecrator: false (Human Soldier isn't an outlaw). Persuasive Interrogators is
  only a payoff. Teysa triggers once each turn.
- **Blood:** no Blood maker triggers on discarding or drawing; loops need Shilgengar (universal).
  Arterial Alchemy only helps the Equipment lines.
- **Mutagen:** the known Donatello + Mutagen Man family covers the counter loops. Splinter + persist +
  Mutagen Man needs a universal outlet (4 pieces). Michelangelo + The Ooze: Ooze is universal.
- **Map:** random explore results, Worldwalker Helm is middling, and the loops are bounded by the
  library.
- **Junk:** sorcery speed with a tap. Rose adds {R} for each Junk sacrificed, but nothing makes Junk
  repeatably.
- **Lander:** bounded by basics in the library.
- **Gold:** King Macar needs untaps and a creature to exile each time.
- **Shard:** Niko only.
- **Powerstone:** enters tapped; Dyfed's untap is a loyalty ability (once a turn). Roxanne doubles it
  but nothing untaps it repeatably.
- **Incubator:** no loop. Corruption of Towashi is once each turn.
- **Role:** no repeatable cheap Role maker. Knight of Doves and Warehouse Tabby would pay off Roles
  going to the graveyard, but there is nothing to feed them.
- **Heartwood:** only {6} makers, or prepared Soul Tether costing {2}{R/G}.
- **Vibranium:** no loop.
- **Equipment bridge (Gemcutter Buccaneer, Armed with Proof, Arterial Alchemy):** Barret or Sokka and
  Suki lines need a sacrifice outlet. Ekthi's anthem breaks the 3-card Germ loop. Spellbook already
  has the feature "Turns Artifacts Into Equipment".
- **Activation bridge:** Gemcutter + Mutagen Man gives free equips but lacks a payoff.
- **Token grants:** Jaheira, Night of the Sweets' Revenge and Ninja Pizza give mana once per untap.
  Roxanne's doubler lacks a cheap token maker. Bag End Banquet lacks a colourless untapper.
- **Lifegain → token:** Kwia Vigorbloom only, and it triggers once each turn.
- **Animation Module cycles** (universal, 2,239) and **Nuka-Cola + Gourmand's or Ragost + outlet**
  (known) were dropped.
- **New cards since June 2026** (75 read, including Ekthi, Bilbo, Meatsqueak, Grand Nagus Zek,
  Quark, Replicator, Bag End Banquet, Tippy-Toe, Terrific Partner): Meatsqueak, Grand Nagus Zek and
  Kingpin trigger once each turn; Replicator taps. No loop beyond those above.
