# fcsim

Playtest and tune Commander decks with LLM agents: a model decides in every seat of a real multiplayer
game. There are two places to play:

- **The table** (`fcsim pod`) knows zones, turns and priority and no card's text. The players carry out
  what their cards say and a rules auditor checks each turn. Any card works and every game can be read
  as a story; a game takes 30 to 60 minutes. A workshop turns games into piloting lessons, a primer
  for each deck, and proposed swaps.
- **Forge** (`fcsim forge`) is the open-source rules engine, which plays by the rules and asks the
  model only what is a decision. Games are cheaper and played several at once, so this is where decks,
  cards and pilots are compared with statistics, and where the endgame puzzles are proved.

`PLAN.md` is the design of the table and `FINDINGS.md` what real games have shown about it.

Python 3.12+, no runtime dependencies. Model calls go through your local Claude Code login (or
Codex, `--backend codex`), one fresh headless session a call, with no tools but the game's own.

## The commands, in the order you would run them

```sh
uv sync
uv run fcsim cards update                                  # once: Scryfall's card data and rulings, into data/ (or $FCSIM_DATA)
uv run fcsim deck check examples/zuko.txt                  # legality, composition, shuffle statistics; no model
uv run fcsim deck init examples/zuko.txt --name zuko       # a deck project, decks/zuko/: the list, its primer, its lessons
uv run fcsim deck describe decks/zuko                      # the table's hooks for its cards, written by the auditor before its first game
uv run fcsim pod decks/zuko --random-opponents 3 --cycles 10       # a game: 30 to 60 minutes, into games/<game_dir>
uv run fcsim status games/<game_dir>                       # where it stands, where its time went, how the players' calls ran; works mid-game
uv run fcsim pod --resume games/<game_dir> --cycles 4      # play a stopped game on, from its journal
uv run fcsim recap games/<game_dir>                        # what happened, on one screen: who won, who went out to what, the swings; no model
uv run fcsim pilot games/<game_dir> --seat zuko            # how a seat was piloted, turn by turn; no model
uv run fcsim rubric games/<game_dir>                       # how the game went as a game; no model
uv run fcsim report games/<a> games/<b> --deck zuko        # several games added up, and each card Zuko held: cast, payable, short of mana or of a colour
uv run fcsim report games/<a> games/<b> --against games/<c> games/<d>   # two sets of games side by side: the code and models of each, how each ran, how each was piloted
uv run fcsim game void games/<game_dir> --from 1885 --because "the auditor queued a trigger that had resolved"   # an ending that did not happen: every command reads the game as stopped before that event
uv run fcsim deck learn decks/zuko games/<a> games/<b>     # piloting lessons from its games, fact-checked, and ruled on where they state a rule; the primer rewritten
uv run fcsim deck lessons decks/zuko --rules --text        # the lessons on record that state how a card or a rule works, each with its standing and its cards' text; no model
uv run fcsim deck rule decks/zuko                          # the judge rules on those from the cards' text and the rules reference; one not upheld is no longer taught
uv run fcsim review decks/zuko/current.txt games/<a> games/<b>     # how the deck fared, and a few swaps as checkboxes
uv run fcsim deck apply decks/zuko/current.txt decks/zuko/current.review.md -o zuko-v2.txt   # the swaps you ticked
uv run fcsim deck revise decks/zuko zuko-v2.txt            # the new list into the project, as one recorded step
uv run fcsim pilot-suite run --repeat 3 --out pilots.json  # measure a pilot on written positions, in minutes
uv run fcsim audit suite --out audits.json                 # measure the rules auditor on written scenarios
uv run fcsim forge setup                                   # verify Java 17+, local MTG Forge fork build (../forge-fcsim), and compile forge-bridge
uv run fcsim forge check decks/gandalf inventory/anhelo.txt # verify every card in your lists resolves in Forge's card DB
uv run fcsim forge pod decks/gandalf inventory/anhelo.txt inventory/rakdos.txt inventory/zurzoth.txt --games 20 --workers 4 --llm none   # fast pure-Forge-AI bulk sim
uv run fcsim forge pod decks/gandalf inventory/anhelo.txt inventory/rakdos.txt inventory/zurzoth.txt --games 5 --workers 2 --llm gandalf # Forge rules engine + LLM pilot on your seat
uv run fcsim forge report games/<forge_batch> --deck gandalf # win rates with 95% CIs, avg win round, and card win% delta when seen
uv run fcsim forge replay games/<forge_batch> --questions 40 # a recorded game played again from its answers, at no cost, and a question as its pilot saw it
uv run fcsim forge compare decks/gandalf/v22.txt decks/gandalf/v21.txt --opponents decks/urza decks/yuriko decks/kinnan --out games/v22-v21   # two lists of a deck on the same pods
uv run fcsim forge screen decks/gandalf --slots slots.txt --opponents decks/urza decks/yuriko decks/kinnan --out games/screen   # which of many one-for-one swaps help
uv run fcsim forge evolve decks/gandalf --pool pool.txt --opponents decks/urza decks/yuriko decks/kinnan --out games/evolution   # a deck improved over generations of lists
uv run fcsim forge pilots decks/gandalf --model claude-sonnet-5-6 --opponent-model claude-haiku-5-5 --opponents decks/urza decks/yuriko decks/kinnan --out games/pilots   # how much the pilot matters
uv run fcsim forge puzzles play --model claude-haiku-5-5 --out games/puzzles/haiku   # a model plays the endgame puzzles in puzzles/, shown each board and asked for its next move, against opponents that defend as well as a search can find
uv run fcsim forge puzzles check                             # whether each puzzle's strategy still beats every block and play the opponents have, after a change to Forge or the bridge; no model
uv run fcsim forge puzzles list                              # the library: opponents, plays, how each is won, whether attacking or random play finds it
scripts/puzzles/tools/test position.json [seconds|play]      # proves a position against every defence, or plays its line out once; scripts/puzzles/ is how the library was made (common.py says what is where)
uv run --no-sync python scripts/puzzles/design.py run --calls 12 --max-cost 5   # models of several makers and efforts think up puzzles around cards dealt to them, and Forge proves what they hand in; `show 3` prints a request and asks no model
uv run --no-sync python scripts/puzzles/shake.py --against BUILD    # plays at random in Forge to find crashes and plays that are offered but don't work; with an older build, what a change stopped offering
```

Every command has `--help`, which says what each option does and its default. The commands that
ask a model say so there; each has `--max-calls`, a hard limit on model calls, and for Claude a
`--max-cost` on the CLI's own estimate (plan usage at list prices on a subscription, not a
charge). Nothing keeps the machine awake unless you ask: on a Mac, `--stay-awake` or
`FCSIM_STAY_AWAKE=1` holds off idle sleep while such a command runs. Errors are JSON on stderr,
labelled by where they came from (`cards_error`, `rules_error`, `model_error`, or the command),
with exit status 2.

Also there: `fcsim goldfish` (one pilot against one to three seats nobody plays, on the pod's own driver; `--opponents 3` for a deck that must beat a table), `fcsim summarize` (the
story of a game), `fcsim cards search` (card research in Scryfall's syntax, offline), `fcsim deck
average` and `deck random` (EDHREC's average lists, as opponents), `fcsim rules` (the rules
reference), and `fcsim pod --games N` (several games of one pod, then one report).

## The pieces

Each section is the idea; the module docstrings have the detail.

**Rules reference** (`fcsim.rules`, `rules/README.md`). A pinned snapshot of the Comprehensive
Rules, verified by hash on every load and searched offline: exact rules, sections, the glossary,
ranked text search. It quotes; it does not interpret. Players and the judge reach it as a tool.

**Cards and decks** (`fcsim.cards`). A local index of Scryfall's Oracle data. A decklist is MTGO
text; Moxfield, Archidekt and Arena exports are read too. What the table needs of a card it gets
as data, read from the card's text here and nowhere else (`Card.table_facts`): every activated
ability with its cost in the parts a table can pay, the zone it functions in and when it may be
activated (a keyword's from its rule), every mana ability with what it makes, what casting the
card costs beside mana, a planeswalker's loyalty, and what it says of combat (can't block, can't be
blocked, infect, toxic, and by name what no table can check). What a
leveler, a Class or a station card has only at a level is told apart from what it always has
(rules 711, 716 and 721), for the table, which counts the counters, and for every model that is
shown the card, which reads each level as one line (`Card.reading`). `cards search` is Scryfall's
query language over the same data.

**The table** (`fcsim.table`). One game's state and the calls a seat may make on it. It holds
whatever depends on no card's text: zones and hidden information (each seat has its own handles,
and another's hand is a count), the turn and priority, land and spell timing, who may attack and
block, the arithmetic of combat damage, payment, a commander's way home. A payment is checked
against the cost, colours included, and with `"payment": "auto"` the table chooses what to tap,
leaving the other cards in hand their colours. It pays what an activated ability costs beside its
mana, as the card states it (the source tapped, untapped, sacrificed or exiled, a card discarded,
life, counters, a planeswalker's loyalty, what the payment names to tap or give up; a Talisman
tapped for a colour deals its damage), refuses an activation it can see cannot be paid, says in a
warning which part of a cost it did not read and left to the player, and carries out a sacrifice
or discard the payment names for an additional cost. A block is held to what the cards say
flatly, infect and toxic are dealt as counters, and what the table cannot check it names where it
matters. A player who has lost is removed by the table, not by the driver or another player, and
in an audited game only once the turn so far has been checked.

An effect can ask for a fixed mana payment with `request_choice`, for example
`{"op":"request_choice","seats":[1],"prompt":"Pay to prevent the effect?","mana_cost":"{2}{U}"}`.
The player answers `pay` or `decline`. A pay answer spends mana immediately, and the player can
limit which permanents the table uses with `mana_sources`. For cast triggers such as Rhystic Study
and Mystic Remora, the table asks the caster when the trigger resolves. If the caster declines,
the controller still chooses whether to draw.

Everything else a card says, the players carry out themselves with a small vocabulary of
mutations; a triggered ability whose whole effect is certain can carry it as a script over a few
such operations, which the table carries out when the ability resolves. A card named in a
mutation that nobody can see is one in the player's own library, so a search is one call. What
the table has been told of the cards in play is its ledger: triggers as patterns over the few
things it can see happen (a permanent becoming the target of a spell or an ability and a Class
reaching a level among them), and replacement effects that only change an amount ("mill that many
plus four instead") as data it applies to whatever it does by itself. Where an effect it cannot
apply speaks of something it was about to do, it hands that step to a player. A few things the data
lets it do alone: a planeswalker enters with its printed loyalty, a suspended card's time counter
comes off in its owner's upkeep, a Class's level ability resolves and the level is kept, and an
ability a permanent has only at a level is not offered below it, and draws a warning if it is put
on the stack there by hand. A commander another player's effect puts into its owner's hand or
library goes there, and the owner is asked at once whether it goes to the command zone instead
(rule 903.9b).

Every accepted call is journalled with its random outcomes, so the journal replays to the same
game under the rules version it was played with (what the table does by itself changes
only with a new one), and `rewind` takes a game back to an earlier event. An event also holds
what the table saw happen in it and what each thing was the doing of: the spell or ability that
was resolving, a cost and what it was paid for, combat, a state-based action by its rule, a
correction and the finding it was made for.

**Forge** (`fcsim.forge`, `forge-bridge/`). A game on MTG Forge, with a model at every seat, or
Forge's own AI at some. A JVM plays one game after another and asks over a pipe; the bridge, in Java,
turns each of Forge's callbacks into a question with its options listed, passes by itself where a
player could do nothing, and hands Forge the answer. The packages, each of which needs only those before it:

- `engine` finds Java and Forge, compiles the bridge when its source has changed (each build is kept
  in a folder by its hash, so a running batch keeps the one it began with), and holds the pool of JVMs.
- `seat` is what a model reads and what counts as an answer. `SeatAgent` asks any backend, keeps the
  seat's plan from question to question, and asks once more when an answer breaks the question's rules;
  what it cannot answer goes to Forge's AI and is counted with the reason.
- `analysis` reads games back, whatever run played them: win rates and placements with intervals,
  each deck's strength from who finished ahead of whom, and what a card did for its deck compared among
  games in which it came as early.
- `batch` plays a pod: several games at once, each written down as it ends. A game broken off by a
  limit goes on from its last answer, and `forge replay` plays any recorded game again from its answers.
- `tuning` plays games in order to compare. `compare` sets two lists on the same pods, `screen`
  flips a coin for each contested slot in every game, `evolve` breeds lists and halves the field, and
  `pilots` seats one model among others. Each is one run in one directory: a design settled before the
  first game, a line a game, one budget, and the same command to go on.
- `puzzles` keeps endgames with a win to find (`puzzles/`). Forge is the only judge: a search plays
  the position out against every answer the opponents have, and what it proves is kept as a strategy
  that can be checked again after any change. A model is shown the board and asked for its next
  move, and never told that there is a win.

What Forge itself gets wrong is fixed in the project's fork of it, not in the bridge. `FCSIM_FORGE_DIR`
says where that checkout is.

**Players' tools** (`fcsim.tools`, `fcsim.mcp`). A seat's agent gets the table through an MCP
server, with a token that is its seat. One call does what a pilot would do next anyway: a cast
passes priority, a whole attack is one call, and every result gives the handles that are new. A
`plan` is a whole turn as an ordered list of such calls in one round trip, each made as if by
hand, stopped where its author would have thought again: a refusal, another player acting, a card
it had not seen and did not itself name; the result says what the table now waits for. A seat asked to choose by another player's effect answers and, in the same
call, carries out its own part of the choice: its discard, its sacrifice, its life. What the games
showed nobody calling is not offered: notes come with every
briefing, a resolution is finished by `resolve`, a response policy is given with a pass. The
manual of mutations is written by the table, from the registry that checks their arguments.

**The auditor and the judge** (`fcsim.audit`). Since players carry out the rules, a non-playing
auditor reads each turn with public information, card text and rulings, and answers with findings
and with hooks: what each new permanent triggers on and what it replaces, in the table's own
terms, kept across games in `data/hooks.json` (`deck describe` writes a deck's before its first
game). A fix the auditor can state exactly, as mutations the table accepts on a copy, is put to
the seat as one question and made for it on a yes; otherwise the seat corrects the table.
Whoever objects to a finding, in whichever way a seat can (a contest, a no to a fix, a queued
trigger declined, a dispute), is heard by a judge with the rules reference and never by the
auditor that made it, and the ruling binds everyone. A finding nobody objected to is put to the
judge all the same before a player is removed because of it, with the whole turn it is about, and
where it is not upheld what was done for it is taken back. `fcsim audit
list | show ID | check | suite` measures an auditor on written scenarios with known answers, legal
plays that look wrong among them, because a false alarm stalls a game as surely as a miss corrupts
one; `check` holds the scenarios themselves to the card data, with no model.

**The driver** (`fcsim.play`: `pod` puts together `scheduler`, `questions`, `auditflow`,
`corrections` and `sessions` around one `sitting`; with `manual`, `briefing`, `moments`, `options`,
`memory`, `hooklib`, `report`, `gamedir`). It
wakes whichever seat the table waits for, with a briefing that carries what the seat would
otherwise fetch and counts what can be counted without reading a card: its land for the turn,
which cards and which sets of them its mana pays for, whom an attack kills, which of its attacks
nothing untapped could block, what each opponent has done this game.
Whatever needs no judgement costs no model call. Other players' chances to act are one tool-less
question each, asked of all at once, and only a yes is a session; a seat is asked only where the
table and the card data show something it could cast or activate then (`options`), whatever they
cannot read is asked, and the game's report counts what was not asked, by reason. A turn's audit runs while the
next turn is played when nothing waits on it, and while its verdict is applied the checkpoint is
the verdict's own. A game can stop anywhere and be resumed, and plays on with the cards and
guidance it began with. A goldfish is the same driver with a second seat nobody plays, and
`play_decision` the same driver for a single decision on a table that already stands.

**Reading a game** (`fcsim.play`: `status`, `recap`, `rubric`, `pilotlog`, `cardlog`, `aggregate`,
`narrative`, with `void` and `findings`). All but the narrative are computed from the journal with
no model, and read only what stands: a line of play a rewind took back happened to nobody. `status` says where a game
stands and where its time went, while it is played or after, and how the players' calls ran: the
plans and how far each got, the wakes that were one round trip, the pairs of round trips that most
often followed one another, and how far each pass moved the game before the same player called
again, which is where a round trip that could have been spared shows; and how the questions asked
without tools ran: how many and how many a table turn, their seconds, what they were about (what
was on the stack by name, a seat's waiting triggers, a window, the auditor's fix, another player's
question), how many each seat was asked, how many were answered with a yes or a request to be
woken, how many of those went to a seat that then did nothing in the wake it was given, and how
many were not asked because the seat could have done nothing. It lists the judge's rulings, a
second ruling before a player's removal among them. `recap` tells one game on one
screen: who won, or who stands where in a game that stopped; each elimination with what last hurt
the player and whose it was; the largest swings of life, of permanents, of spells and of cards;
each commander's casts; the clock, the cost and the findings the directory records. It names a
cause only where the journal does: a game under rules version 15 or later records it with each
thing that happened, and of an older journal the recap reads what the table's state shows (what
was resolving, the attackers of a damage step, the spell a player was paying for, who acted and
why). The narrative is given the same facts. What a
player gave up to pay for its own spell is a cost and no swing. A line of it is a line: a swing
of several things is told a thing to a line, a long list is folded, and cards are parted by a
semicolon, since a card's name may have a comma of its own. `rubric` scores the game as a
game (length, participation, interaction, how the losers went out). `pilot` tells how each seat
was played: the hand it kept, land drops missed with a land in hand, what each card it held as a
main phase began could be paid with that turn, turns ended with a castable card and the mana,
attacks that left nothing to block with, and open attacks left at home. A turn is a few short
lines, the last of which says which of the counts at the foot the turn is in. An open attack is what
the record can call worth making without judging a combat: a creature with power that could
attack, and a player none of whose untapped creatures could block it. Every one of these is the
table's own answer, the same the pilot's briefing gave (`Table.payability`, `open_attacks`,
`land_play_open`), read at the moment the player could have done otherwise and not from how the
turn was left: a land drawn in the end step is no land drop missed, mana from a creature still
summoning sick is no mana left, and a spell that asks for a target is told apart, since no
journal says whether one was there. `report` adds several games
up, each count with what it is out of and the games it came from; it says for every deck which
cards it held with the mana for them in number and not in colours, and with `--deck` gives each
card's own turns in hand as cast, payable and passed over, short of mana, or short of a colour.
With `--against` it sets two sets of games side by side: under which rules versions and by which
models each set's games were played, as their own records say; how each set ran, as rates each
with the sums it is out of (model time, round trips and calls a wake, wakes the driver had to
finish, questions a table turn and how they were answered, findings a game by kind, model time
and estimated cost a table turn); then how they were piloted, count for count, with how many
seat-games stand behind each. It makes no claim of significance and says that two sets of pods
are no controlled comparison. A round means one thing in all of them: the active
player's own turn number, as the table says it.

A journal records what the table accepted, and the table accepts what an auditor rules: a game
decided by a wrong ruling replays and reports a winner like any other. `fcsim game void GAME --from
EVENT --because "..."` writes a person's mark into the game's directory (`void.json`: from which
event, why, who, when), and every command above, the review and the lesson study then read the
game as one that stopped just before that event (`play.void`): its turns up to there count as any
stopped game's do, it has no winner, a player the table already said had lost is out and nobody
who went out later is, and a finding put to its player from there on is no finding. What the run
cost is still told, of the whole run. Without `--from` the whole game is void: shown under the
mark by a command that reads one game, left out by whatever adds games up or studies them, which
says so. `--lift` takes the mark off. `pod --resume` refuses a game void as a whole, and one void from an
event unless it is taken back to before it (`--rewind-to EVENT`); a game so taken back and played
on is read whole again by everyone: the rewind has undone what the mark was for, and the file
stays as the record. A
finding is likewise told with what became of it (`play.findings`): overruled by the judge, not
upheld on a second ruling, taken back on a dispute, or, in an older game, held to by the auditor
that made it with no judge asked; and only one that stands is counted. The journal and each
ruling's record name the finding they are for (the audit by its turn and its stretch of events,
the finding by its place in the verdict), which is how one is found.

**Deck projects and the workshop** (`fcsim.decks`, and `fcsim.workshop` for what is learned from
games). `deck check` is what a list says of itself
before a card is drawn: legality, curve, colours against the lands that make them, a shuffle
simulation under a stated policy, and roles guessed from card text by pattern, never by name (a
card exiled from the top of your library that you may play is card draw). A project
(`decks/<name>/`) is a deck's
identity across revisions of its list. A lesson is recorded with its evidence, is tentative until
a second game bears it out, contested when games go against it, and stale, kept but not taught,
once no card it leans on is in the list. The primer, and `decks/_generic/primer.md` for what
holds for any deck, are what the lessons come to, written for whoever owns the deck. A pilot is
given neither unless the game is asked to (`fcsim pod --primers --guide decks/_generic/primer.md`):
by default it plays on the table's manual, the position as the table counts it and its own list.
Measured, the guidance bought nothing: the pilot suite passed 90 of 92 runs without the guide
and no more with it, and one game played twice from the same shuffles was the livelier without
guide and primers (FINDINGS.md, F49).
`deck learn` writes
both from finished games and checks its own claims against the computed record. That check is of
a lesson's account of the games; whether what it says of a card is true no game can show, since a
table does what an auditor rules. A lesson that states how a card or a rule works (its kind, a
rule it cites, or a sentence that says what one of its cards does) is therefore put to the judge
with the cards' text as every model is shown it, the rules it cites and the rules its cards'
keywords point to, and nothing of any game (`workshop.rulings`). Only a lesson the ruling upholds
is recorded and taught, with the ruling and the text it was made on; one already on record with
no ruling is unverified and kept out of the primer and the guide until `deck rule` has it upheld.
`deck lessons` lists what is on record, with no model: how each stands, its games, whether its
evidence rests on an audit finding, and its cards' text beside it. `review` reads how
a deck fared and proposes swaps, told to tell the pilot from the deck. `deck revise` makes a new
list the project's own: checked, logged to CHANGELOG.md, with the lessons and primer sentences
that speak of cards now gone reported, and with `--strip-primer` exactly those sentences deleted.

**The pilot suite** (`fcsim.pilot`). A game is too long and too noisy to say whether a change
made the pilots better. A scenario is one decision with one right answer: a position put on a real
table, put to the pilot by the game's own driver (the same system prompt, briefing, questions and
tools), and scored from the actions and the resulting board. Most positions run to the end of
one turn. Crowded Crypt starts in an opponent's end step and runs through the pilot's next attack.
The suite has 49 scenarios in seven tiers: opening hands, sequencing, combat,
interaction, multiplayer, bookkeeping (an effect carried out exactly: who loses what, which trigger
is real, the one the table does not list, the one it has already made) and turns (more than one
decision, where the order matters); most of the last two are mistakes real games recorded. Each carries a written right
line that must pass its checks and a wrong line that must fail them, and eleven right lines are
played a second time as a single `plan`, which must leave the same game.

```sh
uv run fcsim pilot-suite list
uv run fcsim pilot-suite show counter-the-game-winner      # exactly what the pilot is shown; no model
uv run fcsim pilot-suite check                             # every scenario's written lines, by hand and as one plan; no model
uv run fcsim pilot-suite run --tier turns --repeat 5        # one decision is noisy: how often each is got right, at the effort a game's pilots have (high)
uv run fcsim pilot-suite run --guide decks/_generic/primer.md --out with-guide.json   # the same pilots with the general guide, to see what it is worth
```

**Backends and roles** (`fcsim.agents`). A runner answers `ask(system, prompt, schema=...,
tools=...)`. Claude Code is the default, at `claude-opus-5-5`; `--backend codex` chooses
otherwise. A game asks models in six roles (`agents.roles`): a seat's own wakes, its bookkeeping
wakes that only carry something out, its quick questions (triage), the auditor, the judge, and the
refresh of power and toughness before blocks. `--audit-model`, `--triage-effort`,
`--bookkeeping-effort`, `--judge-model` and the like give a role a runner of its own; a role
given none is played by the one it stands in for. A game's `config.json` records the backend,
model and effort of every role.

## Development

```sh
uv run pytest                 # no model is ever called; some tests want the card data: FCSIM_DATA=<data dir>
uvx ruff check
uv build
```

Tests drive the table with scripts and stand a scripted seat or a list of answers where a model
would be. What reads a journal is tested on small games written by hand (`tests/journals.py`:
made-up cards, libraries dealt in the order written), never on a recorded game. What a model is
told the table does, in the system prompt, the tool descriptions, the auditor's prompt and the
judge's, is held to the table sentence by sentence (`tests/test_told.py`), and the first two to a
budget of tokens. The command line is the package `fcsim.cli`, a module for each group of
commands. `FCSIM_TEST_CODEX=1 uv run pytest tests/test_codex_cli.py` checks the installed Codex
CLI against a local mock endpoint. Not built: `ask_judge`, and a rewind as a remedy a judge can
order for a contested play.
