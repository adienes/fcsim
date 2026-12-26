# Finding combos nobody has catalogued

Find Magic card combinations that Commander Spellbook does not list yet, interesting enough to
build a Commander deck around. A combo here is a loop that gives an arbitrarily large amount of
something (mana, damage, cards, tokens, life, counters, turns) or wins outright. Check every claim
against the card text, and check every "new" against Spellbook.

If you were given a seed (a card, a mechanic or a resource), start there. Otherwise choose seeds
yourself, as described below, and say why each looks promising.

## Search by resource, not by pair

Tens of thousands of cards are legal in Commander. That makes hundreds of millions of pairs and far
more triples, too many to check one by one. But a combo is a loop: each piece turns one resource
into another, and the chain gives back at least what it started with. Two cards can only loop if
one makes something the other uses. So sort cards by what they make and what they use, and pair
only producers with consumers of the same resource. That leaves a few thousand candidates, few
enough to read.

Resources include mana (by colour, and in forms such as Treasure), untapping, tapping, cards drawn
or discarded, life gained or lost, each kind of counter, each kind of token, a permanent entering
or leaving the battlefield, a creature dying, a spell cast or copied, an ability activated, a card
moving between zones, a step of the turn, combat. Get the full list from the data, not from this
paragraph.

## Where uncatalogued combos hide

Spellbook is maintained by the community and is thorough for well-known cards. Spend your time
where it is thin:

- **New cards.** Spellbook lists popular new cards within weeks. It misses loops where a new card's
  effect, rather than just its cost, closes an older engine, and it misses new lookalikes of old
  combo pieces.
- **Gaps.** A commander or colour identity whose best combo for some result needs many pieces or
  poor cards. A combo that fills a gap is a sidegrade from the start.
- **Rare resources.** If only a few cards make a counter type, token type or keyword and only a few
  use it, nobody has paired them.
- **Unusual wording.** An effect that is worded differently from the usual template slips past the
  searches people normally run.
- **Scaling outputs.** Text such as "for each", "double", "twice that many", X costs and copies can
  turn a loop that only breaks even into one that gains every time.
- **Self-feeding triggers.** Text of the form "whenever you do A, do B", where B can count as A once
  one more card is added.
- **Rules corners.** Copied abilities, costs reduced to nothing, replacement effects, permission to
  act at instant speed, and things that return at once rather than at the next end step.

Base these on counts, not hunches. Write a short Python script over
`data/scryfall/oracle-cards.jsonl.gz`, which holds one Scryfall card object per line with
`oracle_text`, `keywords`, `legalities`, `released_at` and `reprint`. Use it to count, for example,
how many cards put each kind of counter and how many remove it or care about it, how many cards
have each keyword, or which cards were first printed in the last year. For that last count, keep
cards whose `reprint` is false and whose `released_at` is recent. The file keeps one printing of
each card, so this only approximates the first printing.

`combos/lib/` has what the earlier searches kept writing: `cards.py` (every legal card with its text
joined, and its abilities apart), `rx.py` and `abil.py` (cards, or activated abilities, by regular
expression, with how many known combos each is in), `sb.py` (Commander Spellbook, cached and at the
pace it allows) and `sb_allcards.py` (that count for every card; run it once first). Import them or
run them; add to them rather than copying one into a search's own folder.

## Working from a seed

1. **Read it.** Run `uv run fcsim cards show "<name>"`. Never work from memory of what a card does:
   the text and the rulings decide. Write the card as a rule: what it takes, what it gives, and
   every limit, such as once each turn, sorcery speed, a tap symbol (summoning sickness), nontoken,
   "another", "you control", targets, legendary, optional ("you may") or mandatory, the mana spent,
   or the zone it works from.
2. **Ask what would close the loop.** Look for something that turns the seed's output back into its
   input, or that makes its input from its output plus something cheap. Write that as a query for
   `uv run fcsim cards search`. The card-research skill lists the syntax, and `o:/regex/` takes a
   regular expression. Try several phrasings, because the same effect is worded many ways. Then
   search in the other direction, for what feeds the seed.
3. **Join a whole resource at once** when one search is not enough. Write a script that tags every
   Commander-legal card as making or using the resource by regex, then lists producer–consumer
   pairs and triples linked by one card in the middle. Tag generously: every candidate gets read
   anyway, so a card tagged wrongly costs a minute, but one never tagged is lost.
4. **Prefer two or three pieces.** Accept four only if each piece is good on its own.

Log every seed you try in `combos/seeds.md`, dead ends included, with the reason each one failed
(for example, a "once each turn" that breaks the loop), so a later session does not repeat it. Other
sessions may share that file: add to it, never rewrite it.

## Checking a candidate

1. **Walk through the loop with a ledger.** Write down the starting board and the mana available,
   then what each step costs and gives, and the net result of one iteration. It is a loop only if
   it gains something on every pass and nothing it needs runs out. Check each limit from step 1
   against each step. Read every piece's rulings, because that is where loops die.
2. **Say what it produces and what wins with it.** Name the outlet that turns the output into a win,
   and say whether the loop is optional (you choose how many times it runs) or mandatory (it can
   draw the game).
3. **Check that it is new.** Commander Spellbook's API lists known combos:

   ```sh
   curl -sG https://backend.commanderspellbook.com/variants/ --data-urlencode 'q=card:"A" card:"B"'
   ```

   Empty `results` do not prove a combo is new. Spellbook seems not to store a known combo plus a
   card that only pays off its output (Gravecrawler + Phyrexian Altar is listed, the famous triple
   with Pitiless Plunderer is not), so for that shape the web search decides. Spellbook also stores combos as templates, such as
   "a creature with an untap ability". Query each piece alone and read its known combos, including
   their `requires` field, to see whether yours is a known loop with one piece swapped for a
   lookalike. Then search the web for the card names together. Classify each combo as **new**, a
   **variant** of a known combo (say which one), or **known**. Report variants too, but rank new ones
   first.
4. **Check that it is legal.** No piece may be banned in Commander, and the pieces' combined colour
   identity is the deck's.
5. **Check that a known combo doesn't beat it outright.** List the most popular known combos with
   the same result in the same colours or fewer:

   ```sh
   curl -sG https://backend.commanderspellbook.com/variants/ --data-urlencode 'q=ci:wu result:"Infinite colored mana"' \
        --data-urlencode 'ordering=-popularity' --data-urlencode 'limit=10'
   ```

   `ci:` keeps to combos whose colour identity is within the colours given. Take the result's name
   from the `produces` field of a known combo like yours, such as "Infinite colored mana", "Infinite
   mana lands you control can produce", "Infinite creature ETB" or "Infinite death triggers". A known
   combo beats yours outright if it is at least as good on every count: pieces, colours, mana to
   assemble and to run, setup, timing, what stops it (a board wipe, graveyard hate, artifact
   removal, a counterspell), what it produces, how useful each piece is alone, and price. Yours is
   a sidegrade if it wins on at least one count that matters to some deck: say which, and which
   known combo it competes with. A piece that can be the commander counts in its favour, because it
   is always available. A combo that is beaten outright goes in a short list, with the combo that
   beats it.

Query Spellbook one request at a time, a couple of seconds apart, and wait a minute if it answers
HTTP 429.

## What makes a combo worth building around

In order:

- Not beaten outright beats beaten outright.
- Specific beats generic. A piece that loops with almost anything, such as Displacer Kitten, makes
  every combo it is in that piece's discovery rather than a new one. Report how many known combos
  each piece is already in, from `curl -sG https://backend.commanderspellbook.com/cards/
  --data-urlencode 'q=<name>'` (the `variantCount` field): Displacer Kitten is in 1,909, Lwaxana
  Troi in 0. Rank by the highest count among the pieces, and don't spend effort on loops whose work
  is done by a piece in hundreds of known combos.
- New beats a variant.
- Fewer pieces.
- Cheap to assemble and to run.
- One piece can be the commander, or one commander's colour identity covers all the pieces.
- Each piece is useful when the combo is not assembled.
- Strange: it uses a mechanic in a way its designers did not intend.

For each combo, note its price and any Game Changers. Also note which bracket it would put a deck in
under the current bracket rules; look those rules up rather than recall them.

## Output

Write `combos/findings.md` as you go, one entry per combo that passes the checks, so nothing is
lost if the session ends. If the harness won't let you write it, which it refuses to subagents, put
its contents in your final report instead, and don't work around the refusal. Each entry has:

- the pieces (exact names), their combined colour identity, total mana value and price
- the starting conditions, and the loop as a numbered walkthrough with the ledger
- what it produces, and the outlet it needs to win
- novelty (new, a variant of a named Spellbook combo, or known), with the queries you ran
- the known combo it competes with, and the count on which it wins, or the combo that beats it
  outright
- the limits you checked and the rulings that matter
- commander candidates, and one line on the deck it suggests
- your confidence, and anything you could not settle

Give near misses their own section. These are loops one step short, or loops that only break even.
Say what is missing from each: the missing piece is the next search.

End with your five best combos, two lines each.
