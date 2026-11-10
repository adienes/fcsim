# fcsim

Playtest and tune Commander decks with LLM agents; `PLAN.md` is the design. Built
so far, each described below: an offline Comprehensive Rules reference, a deck
check, the game table, a rules auditor with a scenario suite that measures it, and
an audited solo goldfish in which an agent pilots a deck through tools served over
MCP, and a first multiplayer driver. Disputes, rewinds and the deck workshop are not
built yet. There
are no runtime dependencies outside Python 3.12+ and its SQLite FTS5 support; model
calls go through your local Claude Code or Codex CLI login.

```sh
uv sync
uv run fcsim rules info
uv run fcsim rules get 117.3c
uv run fcsim rules search "replacement effects drawing cards" --limit 5
uv run fcsim rules section 117 --limit 20
uv run fcsim rules glossary "Summoning Sickness Rule"
```

Every command returns JSON with the rules version, effective date, source URL,
file hashes, and source-text line numbers. Exact lookup includes the rule's
section, parent rule, child identifiers, and references. Search covers numbered
rules and the glossary, uses ranked lexical matching with English stemming, and
returns exact passages rather than generated answers. Section browsing is
paginated; use `next_offset` for the next page. Results are limited to 100 entries
per request. It is a reference, not a rules engine or a semantic search model.

`lookup` accepts either a rule/section number, an exact glossary term, or a text
query:

```sh
uv run fcsim rules lookup "117.3c"
uv run fcsim rules lookup "priority after casting a spell"
```

Agents can use the same read methods when the tool registry is built:

```python
from fcsim.rules import RulesReference

rules = RulesReference()
rules.lookup_rule("117.3c")
rules.get_rule("903.9a")
rules.get_section("614", offset=0, limit=10)
rules.search_rules("replacement effects drawing cards", limit=5)
```

Construct the reference in the host and bind only its read methods as agent
tools. Choosing a source directory/version and exporting files are host actions.
Players already get `lookup_rule` this way, over the MCP server in `fcsim.mcp`.

To give a game its own self-contained reference:

```sh
uv run fcsim rules export games/example/rules
uv run fcsim rules --directory games/example/rules get 117.3c
```

Export requires a new directory and copies the original source, extracted text,
and a manifest containing only the selected version. Loading verifies both
hashes. There is no network access or automatic update during lookup. The default
is pinned in the manifest; an explicitly selected future-effective version needs
`--allow-future`. `--as-of YYYY-MM-DD` checks applicability for a historical game
but does not automatically choose another version. All global rules options go
before the subcommand.

See [rules/README.md](rules/README.md) for provenance, extraction, and updates.

## Deck check

The second component reads a decklist and reports on it without playing a game:
Commander legality, composition and curve, color sources against costs, card
roles guessed from oracle text, power signals (Game Changers, fast mana, tutors;
reported, never enforced), and a shuffle simulation of the opening turns under a
stated mulligan and land policy.

```sh
uv run fcsim cards update                  # once: download Scryfall's Oracle cards (about 25 MB)
uv run fcsim deck check examples/talrand.txt
uv run fcsim deck check mydeck.txt --commander "Atraxa, Praetors' Voice" --verbose
uv run fcsim deck check mydeck.txt --json  # the same content for tools
uv run fcsim cards show "Rhystic Study"
```

Decklists are MTGO text (`1 Card Name`, the commander after a blank line), and
the parser also accepts Moxfield, Archidekt and Arena exports. Card data lives in
`data/scryfall/` (or `$FCSIM_DATA`) and only `cards update` uses the network. The
exit status is 0 for a legal deck, 1 for an illegal one, and 2 for an error.
This is deliberately shallow: what a deck is really like comes from playing it.

## The table

`fcsim.table` is the game table that agents will play at (PLAN.md §4 to §6). It
knows zones, turns and priority, and no card text: seats carry out the rules
through calls, and a later auditor checks them. There is no command for it yet;
it is driven from Python, and by written scripts in the tests.

```python
from fcsim.table import ScriptedRunner, Table

table = Table([{"name": "Ann", "commanders": ["Talrand, Sky Summoner"], "library": [...]}, ...], seed=1)
table.expected()                       # [(0, "mulligan"), (1, "mulligan"), ...]: who must act, and how
table.act(0, "keep")                   # every call returns a result or {"error": {code, message}}
table.view(0)                          # what seat 0 may see; table.view(None) is the public view
Table.replay(table.config, table.events)   # the event log rebuilds the same game
```

- **Hidden information.** Internal ids never leave the table. Each seat has its
  own handles, only for things it can tell apart; another seat's hand or library
  is a count. A handle dies when its card changes zones or is shuffled away. A
  property test plays pairs of games that differ only in cards one seat cannot
  see, and requires everything that seat observes to be identical.
- **The pen.** Exactly the seats in `expected()` may change the table. A caster
  keeps priority; after a resolution the active player gets it; waiting triggers
  go on the stack before anyone receives priority.
- **Resolutions are state.** An effect is carried out in as many batches as it
  needs ("draw two", then choose the discard), can stop to ask other seats a
  question in APNAP order, and ends with `finish_resolution`.
- **Mechanical steps** (untap, draw, cleanup) run by themselves unless a hook in
  the ledger holds them for a seat, as when a draw is replaced.
- **Audit checkpoints.** A `gated` table stops whenever something auditable has
  happened and the pen would move on or a mechanical step would run, and at the
  end of every turn; the driver audits what it wants and calls `release`. So a
  turn's hooks exist before the next untap and upkeep.
- **The log** records each call with handles resolved and every random outcome.
  `rewind` returns to an earlier event and reshuffles what nobody knew; `patch`
  repairs the state going forward. Both kill open wakes, and a repeated call id
  inside a wake acts once.

## The auditor

Players carry out the rules themselves, so a non-playing auditor checks each
stretch of play (PLAN.md §8). It is shown public information only: the board
before and after, the record of what was done and in which step, and oracle text
and official rulings for the cards involved. It answers with findings (`illegal`,
`misresolved`, `sba`, `trigger`, or a non-blocking `note`), each naming the text
or rule it rests on, and with the hooks the card-blind table needs for permanents
that just arrived, such as "Mana Vault does not untap".

Model calls go through a selected CLI backend in headless mode, using its local
login. Claude Code remains the default; `--backend codex` selects Codex. Each
call is a fresh session, with coding tools and unrelated MCP servers disabled.

```sh
uv run fcsim audit list                        # the scenarios
uv run fcsim audit show blood-moon-beats-urborg   # exactly what the auditor is shown; no model call
uv run fcsim audit suite --tier weird --max-calls 20 --out report.json
uv run fcsim audit suite --model claude-sonnet-5 --only first-strike-ignored
```

The suite is how the auditor is measured. Each scenario sets up a board, plays a
short script, and knows the right answer: a planted error, or a legal play that
looks wrong. Misses and false alarms both count, because a false alarm stalls a
game as surely as a miss corrupts one. The ordinary tier covers summoning
sickness, land drops, timing, costs, commander tax, a missed trigger, state-based
actions, a replaced draw and hooks. The weird tier covers fizzling and partial
fizzling, combat-trick timing, a removed blocker, Humility with Opalescence,
Blood Moon with Urborg, what a blinked creature forgets, last known information,
split second, first strike, and trample with deathtouch. Every run has a hard
limit on calls. Claude-only runs also default to a limit on Claude Code's cost
estimate; on a subscription that estimate is plan usage at list prices, not a
charge. Codex reports tokens but no dollar estimate; see backend configuration below.

Measured on 2026-09-20 over all 41 scenarios: `claude-opus-5` passed 41 with no
false alarms, about 11 seconds and 4 cents (estimated) an audit; `claude-sonnet-5`
passed 39, missing one of two triggers on a busy board and a tapped land played
untapped, at half the time and a third of the usage.

## Goldfish

```sh
uv run fcsim goldfish examples/zuko.txt --turns 5 --max-calls 16
```

One agent pilots the deck against a seat, Goldfish, that never acts and is passed
for mechanically. The pilot is a fresh session in the selected backend, given
the table's tools over MCP with a token for its seat (`fcsim.mcp`,
`fcsim.tools`). Each pilot turn is one wake, and the auditor reviews it before the
game goes on, so its hooks are in the ledger before any later step runs. A game
directory under `games/` gets the configuration, the deck as played, card text,
the event log, a readable `log.md`, state, audits, the pilot's notes and
transcript, usage, and `report.md`: lands, spells and attacks by turn, the pilot's
own account of each turn, and rules health. Findings are recorded but not yet
corrected. A three-turn run took about four minutes and seven model calls.

## Card research

```sh
uv run fcsim cards search 'o:airbend mv<=3' --deck examples/zuko.txt       # within the deck's colours, leaving out what it runs
uv run fcsim cards search 'o:"from exile" o:/you may (play|cast)/ -t:creature id<=rwb' --names
```

Scryfall's search syntax over the local card data: offline, a third of a second, ordered by how much Commander players use
each card. `fcsim cards search --help` lists what is understood; a term that is not understood is refused, never ignored.
`.claude/skills/card-research/SKILL.md` tells an agent working in this repository how to research cards with it and with the
game records, and what "better" means for these decks.

## Deck projects

```sh
uv run fcsim deck init examples/zuko.txt --name zuko       # decks/zuko/: current.txt, primer.md, lessons.jsonl, CHANGELOG.md
uv run fcsim pod decks/zuko --random-opponents 3           # its pilot is given the primer; the game keeps exactly what it was told
uv run fcsim deck learn decks/zuko games/<a> games/<b>     # piloting lessons from finished games, fact-checked; the primer rewritten
uv run fcsim deck learn all games/<a> games/<b>            # the same for every project that sat in them, opponents included
uv run fcsim pilot games/<a> --seat zuko                   # how a seat was played, from the journal; no model
```

A project is a deck's identity across revisions of its list. What its pilots learn accumulates there: a lesson is recorded
with its evidence, stays tentative until a different game bears it out, and is flagged rather than taught once none of the
cards it leans on is in the list. Only the primer reaches a pilot: about 600 words, and more where every line earns its place.

`decks/_generic/primer.md` is how to play Commander well whatever the deck: every pilot reads it before its own deck's
primer. The lesson learner marks a lesson `general` when it would hold for any deck (mulligans, threats, when to use an
answer, what to keep home); such lessons go to `decks/_generic/lessons.jsonl` instead of the deck's own, are validated by
any deck's games, and have the guide rewritten, so no deck has to learn them again. Every pilot is also told what the other
decks do, from the Gameplan section of each one's primer, as players say before a game.

A deck that loses has not shown that it is weak. `fcsim pilot` reads from the journal what each seat kept, the land drops
it missed, the turns it ended with mana untapped beside a card it could have cast, and the turns its attackers stayed
home; the lesson learner starts from that, and the deck reviewer is told to tell the pilot from the deck and to propose no
swap on the evidence of a pilot's loss. `fcsim report` sums it per deck. Opponents drawn at random are projects too
(`decks/<slug>/`): drawn again, a commander plays the list and the primer it has.

## Opponents

```sh
uv run fcsim deck average "Miirym, Sentinel Wyrm" --out decks/miirym.txt    # EDHREC's average list for one commander
uv run fcsim deck random --count 3 --seed 4 --exclude "Fire Lord Zuko"      # three drawn from its hundred most built
```

`fcsim pod examples/zuko.txt --random-opponents 3` does the draw as the game starts, and with `--games N` every game draws its own three. Average lists are seeds for opponents, not tuned decks. `deck random` prints the paths it wrote, ready to paste after your own list in `fcsim pod`.

## Pod

```sh
uv run fcsim pod examples/zuko.txt decks/lathril.txt decks/miirym.txt decks/wilhelt.txt --cycles 10
uv run fcsim pod --resume games/<game_dir> --cycles 4      # play on, by replaying the journal
uv run fcsim pod --resume games/<game_dir> --rewind-to 733 --because "why"   # take it up again from an earlier event
uv run fcsim pod <four decks> --cycles 10 --wait-for-limit  # if the subscription's session limit stops it, wait for the reset and go on
uv run fcsim pod <four decks> --cycles 10 --games 4 --parallel 2   # several games, then one report over them
uv run fcsim status games/<game_dir>                       # where it stands and where the time went; works mid-game
```

A multiplayer game: one agent per deck, each seeing only its own seat. `--cycles` caps the game
in rounds (each living player's own turns). A list that breaks a deck-building rule (104 cards, a
card outside the commander's colours) is refused unless `--allow-illegal` is given. Nothing keeps
the machine awake unless you ask: on a Mac, `--stay-awake` (or `FCSIM_STAY_AWAKE=1`) holds off idle
sleep while a command that asks a model runs, and without it the command says once that the
machine may sleep. `config.json` records what was run in every role (each seat, its triage
questions, the auditor, the judge): backend, model and effort, and each resume adds its own.

**How a turn runs.** The driver wakes whichever seat the table is waiting for. Every wake opens
with a briefing: what the seat has already done this turn, the table with its handles, a standing
for each player, its hand and the cards in play with their text, its notes, and any judge's
rulings. Cards lying in graveyards and exile are named, and given in full only where they can
still be played from there; `lookup_card` has the rest. The table counts what it can for the
pilot: whether the land for the turn is played and which lands it holds, what its untapped mana
comes to and which castable cards it pays for together, and, before an attack, which opponent the
attack kills whatever they block with, said only where that sum is certain. When a seat passes
and the pen comes straight back, the same session carries on, so a turn is normally one session;
it is shown the table again and the text of any card that is new, not the whole reference.
Whatever needs no judgement is done without a model: passing on an empty stack in someone
else's turn, a quiet upkeep or draw step, a seat with no cards and nothing untapped, combat
damage that is plain arithmetic.

**One call where three were made.** A tool call is a round trip of seconds, so the tools chain what
a pilot does next anyway: `cast`, `activate` and `add_trigger` pass priority unless told
`"pass": false`; `resolve` takes `finish` and `pass`; `declare_attackers` takes `until: "main2"`,
which makes a whole attack one call. Each is made at the table as the separate calls it stands
for, so the journal is what a player calling by hand would have left. Every result that changed
the table lists the handles that are new (`moved`, `hand`, `stack`), so nobody looks again to
find them.

**Other players' chances to act** cost one tool-less question each, asked of every seat at once:
whether to respond when something goes on the stack (one answer can cover the whole stack), and
whether to act when attackers have been declared and again when blocks have. Only a yes is a
wake. These questions run at a lower effort, except for a seat that holds an instant it could
cast: that seat is asked at its full effort, told what it could cast, and asked who wins if this
resolves. A player can set a private standing policy (`pass_always`, `pass_unless_targeted`), and can
ask to be given priority in the end step before its own turn; in another player's big turn (three
spells or more) a seat holding an answer is asked anyway, twice a turn at most. On its own turn,
before attacking, a pilot's briefing counts what each opponent could swing back with and what would
be left to block. Opening hands are decided the
same way, all seats together. Table talk works the same way too: a `say` addressed to named players
gets their answers back in the same call, so a deal can be struck before the speaker acts.

**What the table enforces itself.** Whatever depends on no card's text: turn order and priority,
land and spell timing, which creatures may attack and block (tapped, defender, summoning
sickness, flying), state-based losses, a commander's return to the command zone however it left
play (unless its owner says it stays), and the arithmetic of combat damage (first strike, trample,
deathtouch, lifelink, indestructible, deaths), worked out from printed numbers, counters and the
auditor's stamps and offered to the attacker as `combat_damage {as_proposed: true}`. A player gets
past a refusal by naming, in `because`, the effect that allows the play, which the auditor then
reads.

**Triggers.** The auditor writes down, for each permanent, what it triggers on as a pattern over the
few things the table can see happen (a card moving between zones, damage, life, counters, tapping,
attacks, blocks, casts), and the table puts a matching trigger in front of its controller the moment
it happens; several at once are one item with a count. What is learned about a card is kept in
`data/hooks.json` for later games, under the card's name; a token's is kept under everything it
was made with, and read only by a token made exactly so, never by a card or another token of the
name. A card with fewer trigger hooks than its text has triggered abilities (counted from its
ability lines, no model) is not yet described: its casts go on being audited and the auditor is
asked to write its hooks again. A description that names a player of this game is not kept. A delayed trigger is recorded by the player with the `delay`
mutation and comes back at its step. An ability with nothing to decide can carry its effect as a
script, which the table runs by itself once the card's text, the script's vocabulary and two
separate audits all agree; one finding that the resolution was wrong revokes it. A pattern can say
the trigger is about the permanent itself (`self`), another one (`other`) or what it is attached to
(`attached`: "whenever equipped creature attacks"); a script can speak of the player and the amount
its trigger was about (`that_player`, `that_many`). A trigger written as text alone that gets missed
is flagged, and the next audit is asked to give it a pattern. A script a player gives for one
trigger that turns out to do nothing is handed back to them to resolve by hand, and one for a
trigger whose text speaks of a target, an enchanted or equipped thing, or a choice is refused. Rad
counters are the table's own: it mills, counts the nonland cards and takes the life and counters
itself. A mutation with a key it does not read is refused, naming the fields it takes.

**Rules integrity.** The auditor checks each whole turn (`--audit-every checkpoint` checks every
time the pen moves: stricter, several times slower). When no permanent that arrived in a turn is
one the audit still owes hooks (its text has nothing a hook could say, or it took all its hooks
from the library as it arrived), that turn's audit runs while the next is played, and its
verdict is applied at the next point where a player would have priority; otherwise the next turn
waits for it. The auditor is given rulings for the cards a stretch uses, the text of the rest in
play, and nothing for graveyard cards the stretch never names. The auditor runs at medium effort (`--audit-effort`). Its hooks go into
the ledger; a trigger it reports is put in front of its controller; event triggers it has
described are queued by the table the moment their event happens; and it stamps creatures with
their current power and toughness, which is worked out again before blocks if the battlefield
has changed. A seat it faults is asked to correct the table, or may `contest`: a judge, given
both sides and the text of every rule either cited, upholds, overrules or amends, and its ruling
binds the auditor and the players for the rest of the game. Any player can `dispute` another's
play, which the auditor must answer in public. The driver itself removes a player at 0 life, 10
poison, 21 commander damage or a draw from an empty library before anyone gets priority; since
nothing brings a player back, the turn so far is audited and put right first, and the loss is
applied only if it still stands. A game a player ends by hand has its last stretch audited
afterwards; nothing can be corrected then, so the report says whether the ending stands or what is
held against it.

A game can stop anywhere (a budget, a bug, a closed laptop) and be resumed: the journal holds every
accepted call, and it is replayed with the cards as the game pinned them, whatever the card data
says now. A resumed game is first owed the audit of everything played since the last one that
was completed. `--rewind-to EVENT` takes it up again from an earlier event with the table's own
rewind: what was played after it stays in the journal, which must replay as played, and is counted
by nobody: not the auditor, not the scores.

**After the game.**

```sh
uv run fcsim summarize games/<game_dir>          # narrative.md: the story, then the round accounts it came from
uv run fcsim rubric games/<game_dir>             # scores from the log alone; no model
uv run fcsim report games/*_pod-* --deck zuko    # several games side by side, and every card a deck's pilot saw
uv run fcsim review examples/zuko.txt games/<game_dir> [more games]
uv run fcsim deck apply examples/zuko.txt examples/zuko.review.md -o examples/zuko-v2.txt
```

`rubric` scores length, participation, sitting out, interaction, threat rotation, turn weight
and the ending, each with its threshold stated; the same scores close every pod's `report.md`.
`review` is the first piece of the workshop: a reviewer with full information reads how the
deck fared (the rubric, the round accounts, what happened to every card its pilot saw, the
pilot's notes, rules findings, and your own `feedback.md` if the game has one), separates the
deck from the pilot, the pod and the draws, and proposes at most five swaps. It is told that
better means better games, not more power. Swaps are checked against the card data and written
beside the list as checkboxes; `deck apply` makes the ones you tick into a new list.

`FINDINGS.md` logs what real games have shown about the harness, with evidence and status. Not
built yet: rewinds as a judge's remedy, and `ask_judge`.

## Model backends

The game logic, prompts and seat-bound MCP tools are shared across backends.
Select the CLI separately for players and the auditor:

```sh
# Codex pilots and audits, using its built-in default model.
uv run fcsim goldfish examples/zuko.txt --backend codex --turns 3 --max-calls 12

# Codex players, Claude auditor.
uv run fcsim pod examples/zuko.txt examples/talrand.txt --backend codex --audit-backend claude

# Measure the Codex auditor against the same rules scenarios.
uv run fcsim audit suite --backend codex --tier ordinary --max-calls 10
```

`--backend` defaults to `claude` and applies to every player in a pod.
`--audit-backend` inherits it unless supplied. `--model` and `--audit-model` are
independent: each defaults to its backend's model, not to the other role's choice.
Claude's default remains `claude-opus-5`; Codex uses its built-in default, ignoring
personal model settings. Pass explicit model IDs when comparing runs. Reasoning
effort is optional via `--effort` and `--audit-effort`; supported values depend on
the backend and model. Game configurations record the backend and requested model
for each role (`codex-default` when no model was specified).

Install and log in to the CLIs you select. Codex must support `exec` with
`--ignore-user-config`, `--ignore-rules`, `--ephemeral` and structured output;
tested with **0.155.1**. fcsim retains the CLI's authentication but skips personal
configuration, project instructions, skills, plugins and unrelated tools. Codex's
generic MCP discovery helpers may still appear; the server exposes no resources.
Shell, file, web, app and delegation tools are disabled so agents cannot read
game files or other seats' private state. Older incompatible CLIs fail with an
upgrade message. Tool isolation should be rechecked when upgrading Codex.

`--max-calls` bounds model attempts, including failures; each call also has a
timeout (30 minutes for players, 10 for auditors). For Claude-only runs,
`--max-cost` defaults to 10 USD for an audit suite, 15 for a goldfish, and 40 for
a pod. Any run containing Codex defaults to no dollar limit and rejects an
explicit finite `--max-cost`, because Codex cannot report or enforce it. Use
`--max-cost none` to disable it explicitly. This is a call limit, not a token or
spending cap within one call. Reports mark the overall dollar estimate as
unavailable when any call is unpriced, preserving the known subtotal separately.
Input token counts exclude cache reads/writes so mixed-backend totals remain
comparable; reasoning tokens are a subset of output tokens, not an extra charge.

New backends implement `Runner.ask(system, prompt, schema=..., tools=...)` in
`fcsim.agents` and join the factory there. Drivers hand them a neutral
`McpConnection`; adapter code owns CLI flags, tool configuration and output
parsing. Python callers can already pass a different runner for each pod seat.
No reusable client skill or outside-client seat workflow is implemented yet.

The optional CLI compatibility test uses the installed Codex with a **local mock
model endpoint**, calls the real MCP server, and verifies the offered tools,
structured output and accounting. It makes no paid model requests:

```sh
FCSIM_TEST_CODEX=1 uv run pytest tests/test_codex_cli.py
```

```sh
uv run pytest
uv build
```

Wheels include the reference files, so installed lookups also work outside this
checkout. `PLAN.md` describes the broader project.
