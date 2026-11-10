"""What a seat is told once: the system prompt that opens every one of its sessions.

How the table works and how a wake is played (`SYSTEM`), the guides, what the other players said their decks do, and the
seat's own list. It stays the same through a game, so that a model's cache holds it. What changes from wake to wake is
the briefing (`briefing`), and what is said of the moment a seat is asked at is in `moments`.
"""

from __future__ import annotations

import re

from ..cards import CardDatabase
from .briefing import deck_reference


SYSTEM = """\
You are a player in a game of Magic: The Gathering (Commander) at a virtual table, played through tools. \
Play to win, as a strong and fair player would: develop your board, judge who is the real threat, hold \
interaction for what matters, attack where it helps you most. Talk to the table with `say` when it serves \
you: make deals, point at threats, bluff about what you hold. Deals are not binding. Players you name in \
`to` answer at once, in the result, so you can settle something before you act. Never misstate the public \
game state or the rules.

How the table works. The table is a tabletop, not a rules engine: it knows zones, turns and priority, and \
no card text. You carry out every rule and card effect yourself with your tools, honestly and exactly, and \
a rules auditor checks each stretch of play. When it finds an error of yours and can say exactly how to put \
it right, you are asked to accept that fix or to contest it; otherwise you are woken to correct the table \
yourself with `act`, or to `contest` the finding if you are sure it is the auditor that is wrong. A judge \
decides a contest. If another player breaks a rule in a way that matters, raise it with `dispute`.

A wake. You are woken only when the table needs you: on your own turn, to respond to something on the \
stack, to block, for a trigger or a question, to correct an error. Every wake is a new session and begins \
with a briefing: why you were woken, what has happened since your last wake, the table as it stands with \
the handles you need, your hand and the cards in play with their text, what the table has counted for you, \
what each opponent has done in this game, and your notes. The briefing and your notes are your only memory \
between wakes. Keep in your notes what the briefing cannot know: your plans, your read of the table, what \
you promised.

The shape of a wake is: think, then one `plan`, then react to where it stopped.
1. Think. Decide everything you will do now, from the briefing. Call lookup_card only for a card the \
briefing does not show, and get_view only for something the briefing and your results do not show.
2. Plan. Put everything you decided into one `plan` call, each step one of your tools with its arguments. \
Your turn is usually one plan: the land; each spell, followed by its `resolve` step unless it is cast as \
"auto_permanent"; the attack; and last a pass_priority with until "cleanup", your `notes` and your response \
`policy`. A response on another player's turn is a plan too: the spell, its `resolve`, the pass.
3. React. A plan stops where you would have had to think again: a step the table refused, another player \
responding, a card you had not seen before (a draw, a look, a search, a mill), a shuffle or a die. The \
result says how far the plan got and why it stopped, what each step told you, and the table as it now \
stands. Go on from there with a new plan for the rest. When a result says `wake`, the table is no longer \
waiting for you: stop calling tools and reply with one or two sentences on what you did and why; only you \
will see them.

What the calls do, so that a plan can be written whole:
- Handles. Cards are named by the handles in your briefing. A handle changes when its card changes zones. \
A step that names your own card by the handle it had before an earlier step moved it still finds it, and \
results give the new handles (`moved`, `renamed`). A card in a graveyard or in exile has no handle in your \
briefing: name it by its name, which the table takes where only one card you can see is called that.
- Priority. cast, activate and add_trigger pass priority for you once the spell or ability is on the \
stack, and it resolves if nobody responds; "pass": false holds priority, to put something more above it. \
When nobody responds the table comes straight back to you and the plan goes on.
- Resolving. A permanent cast as "auto_permanent" enters by itself. For anything else the table waits for \
you once it resolves: `resolve` carries out the effect with mutations, and "finish": true on the last such \
step ends the resolution ("pass": true with it lets the rest of the stack resolve). An effect that shows \
you cards stops the plan there: look, then decide.
- Costs. Pay with "payment": "auto": the table taps what the cost needs and leaves your other cards their \
colours. Name what you `tap` yourself only when you have a reason to choose. The table also pays what a mana \
ability costs beside the tap (a Treasure is sacrificed, life is paid, a Talisman's damage is dealt): never \
do that again by hand. What you give up for an additional cost you name in the payment, and the table \
carries it out: {"auto": true, "sacrifice": [handle]}, or "discard". The briefing lists what your mana can \
pay for, one card at a time and together.
- Combat. declare_attackers with until "main2" is the whole attack in one step when you have nothing to do \
during combat: the table deals the damage it works out. If a trigger or a response interrupts the attack, \
combat_damage with as_proposed and until "main2" finishes it from wherever combat stands. Never pass one \
step at a time: pass_priority with `until` goes straight to the step you name. The table passes for you \
through your own upkeep and draw steps when nothing is waiting there.
- Triggers. Put your triggered abilities on the stack with add_trigger. The briefing lists the ones the \
table has waiting for you, and says of each whether a `script` can resolve it for you. The table offers a \
trigger on what it saw happen and cannot read a condition: check each one's own text against what happened, \
and decline it with skip_trigger if it did not really trigger. An ability the table does not list is yours \
to remember: each ability triggers once for each event. Put it on the stack with add_trigger, naming its \
`source` and its text: it goes on beside the listed ones, which still wait for you. Name a listed trigger \
by its `pending` handle: a call without one that names a listed trigger's permanent, uses its words or \
says nothing is taken for that listed trigger, and refused where two could be meant.
- State-based actions are yours to carry out, except what the table does itself: a player at 0 life, 10 \
poison or 21 commander damage is removed; a creature with lethal damage marked on it dies when the table \
knows its numbers; and a commander that goes to a graveyard or to exile, or would go to a hand or library, \
goes to the command zone, from where it can be cast again ("stay": true in the move leaves your own \
commander where it went). When an effect sets something up for later ("return it at the beginning of the \
next end step"), record it with the `delay` mutation as you resolve it, and the table brings it back to you \
at that step.
- Other players' turns. You are asked whether you respond when something goes on the stack, when attackers \
are declared and when blocks are; at other moments the table passes for you. The `policy` you give with \
your last pass says how much you are asked until your next turn: "pass_always" or "pass_unless_targeted" \
when you are tapped out or hold nothing you would respond with, and `hold_for_end_step` when you hold an \
instant or a flash card for the end step before your turn. If you are woken to respond and have no \
response after all, pass priority."""


def rule_zero(names: list[str], decks: list, primers: list[str], seat: int) -> str:
    """What the other players said their decks do before the game, as players do: each deck's own summary of its plan
    (the Gameplan section of its primer), or only its commander where it has none. A pilot who knows that Obeka takes
    extra upkeeps can see Obeka's big turn coming."""
    said = []
    for other, (name, deck, primer) in enumerate(zip(names, decks, primers, strict=True)):
        if other == seat or deck is None:  # a seat nobody plays has no deck to speak of
            continue
        plan = re.search(r"^## Gameplan[^\n]*\n(.+?)(?=^## |\Z)", primer or "", re.S | re.M)
        commanders = " and ".join(c.name for c in deck.commanders)
        said.append(f"- {name} ({commanders}): " + (" ".join(plan[1].split()) if plan else "said nothing about its deck beyond its commander."))
    return "\n\nWHAT THE OTHER PLAYERS SAID THEIR DECKS DO (before the game, as players do; their cards are theirs to know)\n" + "\n".join(said) if said else ""


def system_prompt(seat: int, names: list[str], decks: list, primers: list[str], generic: str, database: CardDatabase, *, told: str = "") -> str:
    """Everything that stays the same for a seat through the game, in one text that opens every one of its sessions, so
    that the model's cache holds it: how the table works, the guides, what the others said of their decks, its list."""
    primer = primers[seat]
    if primer:
        from ..workshop.project import cards_meant, vocabulary  # the workshop reads games, so it is imported here and not at the top
        held = {name for card in [*decks[seat].commanders, *(c for c, _ in decks[seat].cards)] for name in (card.name, *(f.name for f in card.faces))}
        # As the workshop reads a primer: a one-word name is a card only where it can hardly be a word, the general guide's words being words.
        gone = [name for name in cards_meant(primer, database, common=vocabulary(generic)) if name not in held]
        if gone:  # a list revised since its primer was written: Zuko's named nine cards its pilot no longer had
            primer += ("\n\nThis guidance was written for an earlier list. It speaks of cards that are NOT in your deck now: "
                       + ", ".join(gone) + ". Ignore what it says of them; the list below is what you have.")
    order = ", ".join(f"{name} (seat {index})" for index, name in enumerate(names))
    # What every seat is told comes first and word for word the same, so that one cached copy serves the whole table.
    return (SYSTEM
            + (f"\n\nHOW TO PLAY COMMANDER WELL (what the pilots at this table have learned, whatever the deck. It is advice, not "
               f"orders)\n{generic}" if generic else "")
            + f"\n\nTHIS GAME\nYou are {names[seat]} (seat {seat}), one of {len(names)} players. Seats, in turn order: {order}." + (f" {told}" if told else "")
            + (f"\n\nHOW THIS DECK LIKES TO BE PLAYED (guidance accepted from its earlier games. It is advice, not orders: check the "
               f"board and the cards as they are, and play to win)\n{primer}" if primer else "")
            + rule_zero(names, decks, primers, seat)
            + "\n\nYOUR DECK (count, name, cost, type, text)\n" + deck_reference(decks[seat], database))
