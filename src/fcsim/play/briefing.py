"""What a player is told: the system prompt, and the briefing that opens every wake.

A wake is a fresh session, so the briefing carries everything the seat would otherwise spend round trips fetching: the
table with its handles, its hand, the cards in play, its notes. It also counts for the pilot what the table can count
without reading a card: its land for the turn, what its mana pays for together, each player's standing, and whom an
attack kills. All of it is computed from the table, with no model.
"""

from __future__ import annotations

import itertools
import json
import re

from ..audit.tabletext import card_reference, describe
from ..cards import CardDatabase
from ..table import Table, mana, mechanics, ops
from ..tools import scripting
from . import memory
from .options import FROM_ELSEWHERE, FROM_ITS_ZONE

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


WHY = {"mulligan": "Your opening hand has been dealt. Keep it or mulligan.",
        "priority": "You have priority.", "resolution": "Your spell or ability is resolving: carry out its effect.",
        "triggers": "One or more of your triggered abilities are waiting to go on the stack.",
        "request": "Another player's effect asks you to choose.", "declare_attackers": "Declare your attackers.",
        "declare_blockers": "You are being attacked: declare blockers.", "combat_damage": "Deal this step's combat damage.",
        "discard": "It is your cleanup step and you have more than seven cards: discard down with `act`, then finish_step.",
        "held_step": "The table has handed you a step it must not perform by itself."}


# A continuous effect that can change who attacks, who blocks or what combat damage does: with one in play the table's sums are not certain.
_BENDS_COMBAT = re.compile(r"can't attack|can't block|can block|can't be blocked|unless|prevent|protection|redirect|instead|can't lose|life total", re.I)


def _standings(table: Table, seat: int) -> list[str]:
    """A line for each player still in: life, hand, creatures and their power, and commander damage taken, with what is
    left of the 21 once a commander is past halfway."""
    game, lookup, lines = table.game, table.card_lookup, []
    for other in game.seats:
        if other.status != "alive":
            continue
        known = [mechanics.stats(game, obj, lookup) for obj in mechanics.creatures(game, other.index)]
        power, flying = sum(k["power"] for k in known if k), sum(k["power"] for k in known if k and "flying" in k["keywords"])
        unsure = sum(1 for k in known if k is None)
        taken = [f"{n} commander damage from {source}" + (f" ({21 - n} more is lethal)" if n >= 11 else "") for source, n in other.commander_damage.items()]
        lines.append(f"- {other.name}{' (you)' if other.index == seat else ''}: {other.life} life; {len(other.hand)} card(s) in hand; {len(known)} creature(s) "
                     f"with {power} power" + (f", {flying} of it flying" if flying else "")
                     + (f", and {unsure} whose power the table does not know" if unsure else "") + "".join(f"; {t}" for t in taken))
    return lines


def _land_for_turn(table: Table, seat: int) -> list[str]:
    """On a seat's own turn: whether it has played a land, and the lands it holds. Pilots ended turns holding one."""
    game, lookup = table.game, table.card_lookup or (lambda _: None)
    if game.turn.active != seat:
        return []
    held = [f"{game.objects[i].name} [{table.handles[seat].of('c', i)}]" for i in game.seats[seat].hand
            if "Land" in (lookup(game.objects[i].name) or {}).get("types", [])]
    played = game.turn.land_plays
    return [f"LAND FOR THE TURN: you have played {played} this turn" + (", and still hold " + ", ".join(held) if held else "") + "." if played else
            "LAND FOR THE TURN: not played yet. You hold " + (", ".join(held) if held else "no land") + "."]


def _written(offer: dict) -> str:
    """A payment the table worked out, as a pilot would write it."""
    return json.dumps({"tap": offer["tap"], **({"pool": offer["pool"]} if offer.get("pool") else {})})


def _beside_mana(offer: dict) -> str:
    """What a card the mana pays for costs besides, as the table found it (`Table.affordable`): what its own choice of
    sources would cost beside the tap, and the card's additional cost."""
    dear = f" (as the table would pay: {'; '.join(offer['costs'])})" if offer.get("costs") else ""
    if "also" not in offer:
        return dear
    return dear + (f" (by mana alone: it also costs \"{offer['also']}\", which the table could not check)" if offer.get("unchecked") else
                   f" (and its additional cost, which you can pay: {offer['also']})")


def _payable(table: Table, seat: int) -> list[str]:
    """WHAT YOUR UNTAPPED MANA CAN PAY FOR: the cards it pays for one at a time, what it comes to, and the largest sets of
    them it pays for together, so that a turn's mana is planned whole and not one spell at a time. All of it is the
    table's own count (`Table.affordable`, `mana_ready`, `payable_together`): mana that may be spent only on some things
    is in the total only as far as it pays for anything, and is said beside it in the card's own words.

    No payment is printed for a pilot to copy: "auto" has the table choose. The payments printed for each card alone
    tapped the same lands, and a pilot that cast two cards by them was refused the second. A set is given its payments
    (`Table.payments_together`) only where the table's own choice for one of its cards, in some order of casting them,
    would take what another needs (`Table.payments_in_turn`)."""
    game, lookup = table.game, table.card_lookup
    lines = ["", "WHAT YOUR UNTAPPED MANA CAN PAY FOR, by the table's count (before cost reducers; a spell with X is counted at X = 1; a card whose "
                 "additional cost you have no way of paying is left out). Pay with \"payment\": \"auto\" and the table taps for you. One at a time:",
             *([f"- {offer['name']}{_beside_mana(offer)}" for offer in table.affordable(seat)] or ["- nothing"])]
    if not lookup:
        return lines
    ready, me = table.mana_ready(seat), game.seats[seat]
    total = sum(s["amount"] for s in ready)
    by_colour = [f"{c} {n}" for c in mana.COLORS + "C" if (n := sum(s["of_each"].get(c, 0) for s in ready))]
    lines.append(f"Your untapped mana comes to {total}" + (f" (of which could be {', '.join(by_colour)})" if by_colour else "") + ".")
    lines += [f"- not all of it counted: {game.objects[table.handles[seat].resolve('c', s['card'])].name} [{s['card']}] gives {s['restricted']['amount']} where "
              f"its mana may be spent, and {s['amount']} of that pays for anything. {s['restricted']['text']}" for s in ready if s.get("restricted")]
    tax = {game.objects[i].name: 2 * me.commander_casts.get(game.objects[i].name, 0) for i in me.command}

    def takes(name: str) -> int:
        cost = mana.cost_of(lookup(name), tax.get(name, 0)) or (0, [])
        return cost[0] + len(cost[1])

    def together(chosen: tuple[str, ...]) -> str:
        said = f"- together: {' + '.join(chosen)} ({sum(takes(name) for name in chosen)} of the {total})"
        if len(chosen) <= _ORDERS_TRIED and all(table.payments_in_turn(seat, list(order)) is not None for order in set(itertools.permutations(chosen))):
            return said
        paid = table.payments_together(seat, list(chosen)) or []
        return said + ", but only as paid here, since the table's own choice for one could tap what another needs: " \
            + "; ".join(f"{offer['name']} {_written(offer)}" for offer in paid)
    sets = sorted((tuple(chosen) for chosen in table.payable_together(seat) if len(chosen) > 1), key=lambda chosen: sum(takes(name) for name in chosen), reverse=True)
    return lines + [together(chosen) for chosen in sets[:4]]


# A set of more cards than this is not tried in every order of casting them, and is given its payments.
_ORDERS_TRIED = 4


def _lethal(table: Table, seat: int, database: CardDatabase | None = None) -> list[str]:
    """The opponents this seat's attack kills whatever they block with, by the table's numbers. Said only where the sum is
    certain: every creature that can attack is counted at its power, every untapped creature of the defender's is taken to
    block and stop the largest attacker it could, and nothing is said at all while an effect in play could bend combat."""
    game, lookup = table.game, table.card_lookup
    if any(_BENDS_COMBAT.search(str(e.get("text", ""))) for e in game.ledger if e.get("kind") in ("static", "hold", "replacement")):
        return []
    mine = [(obj, k) for obj in mechanics.creatures(game, seat) if (k := mechanics.stats(game, obj, lookup)) and not obj.annotations
            and mechanics.attack_problem(game, obj, lookup) is None and not mechanics.facts(game, obj, lookup)["as_counters"]]  # infect takes no life
    lines = []
    for other in game.seats:
        if other.index == seat or other.status != "alive" or not mine:
            continue
        blockers = [(obj, mechanics.stats(game, obj, lookup)) for obj in game.objects.values()
                    if obj.zone == "battlefield" and obj.controller == other.index and not obj.tapped and not obj.phased_out
                    and ("creature" in obj.type_line.lower() or obj.annotations or obj.face_down)]
        if any(database is not None and obj.token is None and (card := database.find(obj.name)) is not None
               and re.search(r"can block (?:an additional|any number)", card.text) for obj, _ in blockers):
            continue
        anything = sum(1 for _, k in blockers if k is None or k["keywords"] & {"flying", "reach"})  # could block a flier too, for all the table knows
        ground, air = sorted((k["power"] for _, k in mine if "flying" not in k["keywords"]), reverse=True), [k["power"] for _, k in mine if "flying" in k["keywords"]]
        stopped = sum(ground[:len(blockers) - anything]) + sum(sorted(ground[len(blockers) - anything:] + air, reverse=True)[:anything])
        through = sum(k["power"] for _, k in mine) - stopped
        if through >= other.life:
            lines.append(f"- LETHAL on {other.name}, by the table's numbers: all {len(mine)} of your creatures that can attack have "
                         f"{sum(k['power'] for _, k in mine)} power, and {other.name}'s {len(blockers)} untapped creature(s) stop {stopped} of it at "
                         f"most: {through} gets through against {other.life} life. Not counted: instants, flash blockers, what a card says of this combat.")
            continue
        for obj, k in mine:
            taken = other.commander_damage.get(f"{obj.name} ({game.seats[obj.owner].name})", 0)
            free = not blockers if "flying" not in k["keywords"] else not anything
            if obj.is_commander and free and taken + k["power"] >= 21:
                lines.append(f"- LETHAL on {other.name} by commander damage, by the table's numbers: {obj.name} has dealt {taken} and has "
                             f"{k['power']} power, and nothing untapped of {other.name}'s can block it.")
    return lines


def _open_attacks(table: Table, names: list[str], seat: int) -> list[str]:
    """The attacks of this seat's that nothing untapped could block, as the table counts them (`Table.open_attacks`: a
    creature that could attack, with power, and a living opponent none of whose untapped creatures could block it). A
    fact, and no advice. In the first model run of the suite a pilot kept home a token it was to sacrifice at the end
    step although one opponent had no untapped creature, and another at 4 life kept home a creature that could not
    block the flier threatening it although an opponent had no creature at all."""
    found = [f"{attack['name']} [{attack['card']}] ({attack['power']} power) at {' or '.join(names[other] for other in attack['at'])}" for attack in table.open_attacks(seat)]
    return ["- Open attacks (nothing untapped of that player's could block it): " + "; ".join(found) + "."] if found else []


def _before_attacking(table: Table, names: list[str], seat: int, database: CardDatabase | None = None) -> list[str]:
    """On a seat's own turn, before it declares attackers: what it would have left to block, since STANDINGS says what the
    others could swing back with, whom its attack kills, and which of its attacks nothing could block. The table can
    count this much from printed values, counters and the auditor's numbers, and a pilot left to count it did not: one
    attacked with everything two turns running and went from 40 life to out in two rounds."""
    game, lookup = table.game, table.card_lookup
    if game.turn.active != seat or game.turn.step not in ("main1", "begin_combat", "declare_attackers") or game.turn.attackers:
        return []
    mine = [(obj, mechanics.stats(game, obj, lookup)) for obj in mechanics.creatures(game, seat)]
    stays = [obj.name for obj, k in mine if k and "vigilance" in k["keywords"]]
    air = [obj.name for obj, k in mine if k and k["keywords"] & {"flying", "reach"}]
    return ["", "BEFORE YOU ATTACK (the table's count; what cards do to combat is not counted). Each opponent untaps before it can attack you, "
                "with what STANDINGS gives it.", *_lethal(table, seat, database), *_open_attacks(table, names, seat),
            f"- You: {game.seats[seat].life} life; {len(mine)} creature(s). Whatever attacks now without vigilance stays tapped through "
            "every other player's turn and cannot block" + (f"; vigilance: {', '.join(stays)}" if stays else "")
            + (f"; can block fliers: {', '.join(air)}" if air else "; nothing of yours can block a flier") + "."]


def arithmetic(table: Table, seat: int) -> str:
    """What the table has worked out for the combat damage step it is waiting on, for the prompt of the player who deals it."""
    proposal = table.proposed_damage(seat)
    if proposal is None:
        return ""
    sums = (" THE TABLE'S ARITHMETIC for this " + ("first-strike " if proposal["first_strike_step"] else "") + "damage step, from "
            + " and ".join(proposal["basis"]) + ": " + "; ".join(proposal["lines"])
            + (f" (changed as it is dealt: {'; '.join(proposal['changed'])})" if proposal["changed"] else "") + ".")
    if proposal["unsure"]:
        # An effect in play that the table cannot apply speaks of this damage: the sums are a starting point and no more.
        return (sums + " The table is NOT sure of these sums: " + "; ".join(proposal["unsure"]) + ", which it cannot apply. Work out what that "
                "changes and give the `assignments` yourself; use as_proposed only if it changes nothing here.")
    return (sums + " Call combat_damage with as_proposed true to deal exactly this, unless a card changes how this combat's damage works"
            + (f" or you want to divide the damage of {', '.join(proposal['needs_your_choice'])} among its blockers differently"
               if proposal["needs_your_choice"] else "") + ".")


def correction(detail: dict) -> str:
    """What a seat is told when the pen is handed to it to put the table right."""
    if detail.get("final"):
        return ("You contested the auditor's finding and the judge has ruled that there is something to correct. The ruling is "
                "final. Put the table right with `act` (say what you are correcting in `because`), then call finish_step.\n- "
                + detail["finding"])
    return ("The rules auditor found a problem with what you did. If it is right, put the table right with `act` (say what you "
            "are correcting in `because`), then call finish_step. If you are sure it is wrong, do not change anything: call "
            "`contest` with your reason, quoting the card or the rule, and an independent judge will rule. The auditor does "
            "raise false alarms, and a wrong correction damages the game as much as a missed one.\n"
            + "\n".join(f"- {problem}" for problem in detail["finding"].split(" | ")))


def asked(table: Table, names: list[str], seat: int) -> str:
    """What a seat is told when another player's effect asks it to choose: that its own part of the effect is its own to
    carry out as it answers, and exactly what the table lets it change meanwhile (`ops.apply_batch` with `own_only`: the
    mutations the registry marks as a seat's own, on its own cards, permanents, life, counters and mana). In one game two
    players answered nine choices each in words, the player who had asked could not name a card in another's hand, and
    a discard was found by the auditor a turn later."""
    question = next((q for q in table.view(seat)["questions"] if q["waiting"][:1] == [seat]), None)
    if question is None:
        return WHY["request"]
    asker, own = names[question["from"]], ", ".join(name for name, known in ops.MUTATIONS.items() if known.own)
    return (f"{WHY['request']} Whatever your choice has you do with what is yours, you carry out yourself, now: give those changes as `mutations` "
            f"with your answer. The table makes them as you answer, and {asker} is told they are made. A permanent sacrificed "
            "or a card discarded is {\"op\": \"move\", \"obj\": its handle, \"to\": \"graveyard\"}; life paid or lost is {\"op\": \"life\", \"seat\": "
            f"{seat}, \"delta\": -3}}; a card shown is {{\"op\": \"reveal\", \"obj\": its handle}}. While you are asked you may change only what is "
            f"yours (your own cards, the permanents you control, your life, your counters, your mana), with {own}: the table refuses anything "
            f"else. What the effect does to anybody else is {asker}'s to do.")


def answered(table: Table, names: list[str], requests: set[int]) -> str:
    """What a seat is told when the players it asked have answered and it goes on resolving: what each said and what each
    did itself as it answered, read from the journal, so that nothing is done twice and nothing is taken to be done."""
    lines = []
    for index, event in enumerate(table.events):
        if event["tool"] != "answer" or event["args"].get("request") not in requests:
            continue
        own, before = [], index - 1
        while before >= 0 and table.events[before]["seat"] == event["seat"] and table.events[before]["tool"] != "answer":
            own = (table.events[before]["public"][1:] if table.events[before]["tool"] == "act" else []) + own
            before -= 1
        lines.append(f"- {names[event['seat']]} answered {json.dumps(event['args'].get('answer'), ensure_ascii=False)}"
                     + (", and made its own changes: " + " ".join(own) if own else ", and changed nothing at the table: whatever that has it do is still to be done."))
    return ("The players you asked have answered. What a player did itself is done: do not make it again. Carry out what is left of the effect, "
            "then finish the resolution.\n" + "\n".join(lines)) if lines else ""


def arrival(names: list[str]) -> str:
    """What a seat is told when it is given priority because a permanent of its own arrived on another player's turn and
    the table has no hooks for it yet."""
    return (f"You have priority because {', '.join(names)} came under your control this turn and the table does not yet know what "
            "triggers it has. If an ability of it triggered when it entered, put that on the stack now with add_trigger (naming it as "
            "`source`); if none did, pass priority.")


def when(table: Table, names: list[str]) -> str:
    game = table.game
    return (f"Round {game.seats[game.turn.active].turns_taken}, {names[game.turn.active]}'s turn "
            f"(table turn {game.turn.number}), {game.turn.step} step.")


def hand_facts(table: Table, database: CardDatabase, deck, seat: int) -> str:
    """What an opening hand holds, counted, and what players of the format keep. Two of four games of one deck began
    with seven cards, two lands and nothing cheap, kept though the first mulligan was free; one of them never saw a
    fourth land. The decision stays the pilot's, and its deck's primer may know better."""
    cards = [database.find(table.game.objects[i].name) for i in table.game.seats[seat].hand]
    known = [card for card in cards if card is not None]
    lands = [card for card in known if "Land" in card.table_facts()["types"]]
    spells = [card for card in known if card not in lands]
    rocks = [card.name for card in spells if card.table_facts().get("produces") and card.table_facts()["mana_value"] <= 3]
    cheap = [card.name for card in spells if card.table_facts()["mana_value"] <= 2]
    # Colours, which no pilot can count at the table: one kept four lands without white for a commander that costs {R}{W}{B},
    # sure that "the deck has plenty of white sources to draw into". It had 14 in 104 cards, and saw none in six turns.
    def makes(card) -> set[str]:
        facts = card.table_facts()
        return set(facts.get("produces") or []) & set("WUBRG") if "Land" in facts["types"] or (facts.get("produces") and facts["mana_value"] <= 3) else set()
    wanted = [c for c in "WUBRG" if any(c in (commander.table_facts().get("mana_cost") or "") for commander in deck.commanders)]
    here = set().union(*(makes(card) for card in known)) if known else set()
    in_list = {c: sum(count for card, count in deck.cards if c in makes(card)) for c in wanted}
    size = sum(count for _, count in deck.cards) + len(deck.commanders)
    colours = (f" Your commander costs {' and '.join(c.table_facts().get('mana_cost') or '?' for c in deck.commanders)}. This hand's mana makes "
               f"{', '.join(c for c in 'WUBRG' if c in here) or 'no colour'}" + (f" and not {', '.join(c for c in wanted if c not in here)}" if set(wanted) - here else "")
               + f". In the whole list of {size}, sources of each: " + ", ".join(f"{c} {n}" for c, n in in_list.items()) + " (lands that fetch are not counted).") if wanted else ""
    return (f"Counted for you: {len(lands)} land(s), {len(rocks)} cheap mana source(s) besides ({', '.join(rocks) or 'none'}), "
            f"{len(cheap)} spell(s) costing two or less, out of {len(cards)} cards.{colours} As the format is usually played, a hand to keep has "
            "three or four lands, or two with cheap mana beside them, makes the colours of its first plays, and has something to do in "
            "the first three turns; the free mulligan is there to be used on a hand that does not.")


def reference(table: Table, database: CardDatabase, seat: int, view: dict | None = None) -> list[str]:
    """The cards whose text a seat's briefing gives under CARDS IN PLAY: the battlefield, the stack, the command zones, and
    of the cards in graveyards and exile only those that can still do something from there. The rest are named under THE TABLE
    and their text is a lookup_card away: by turn 32 of one game they were 177 cards and ten thousand tokens of every prompt."""
    view = view or table.view(seat)
    game, said = table.game, " ".join(str(e.get("text", "")) for e in table.game.ledger)
    names = [o.get("name") for o in view["battlefield"]] + [i["source"] for i in view["stack"]] \
        + [o.get("name") for s in view["seats"] for o in s["command"]]
    for shown in (o for s in view["seats"] for zone in ("graveyard", "exile") for o in s[zone] if o.get("name")):
        obj, card = game.objects.get(table.handles[seat].resolve("c", shown["handle"]) or -1), database.find(shown["name"])
        if (obj is not None and obj.annotations) or re.search(rf"\b{re.escape(shown['name'])}\b", said) \
                or (card is not None and ({k.lower() for k in card.keywords} & FROM_ELSEWHERE or FROM_ITS_ZONE.search(card.text))):
            names.append(shown["name"])
    return list(dict.fromkeys(n for n in names if n))


def shown(table: Table, database: CardDatabase, seat: int) -> set[str]:
    """Every card whose text a briefing of this seat gives now: those in play and its own hand."""
    view = table.view(seat)
    return set(reference(table, database, seat, view)) | {c["name"] for c in view["seats"][seat]["hand"].get("cards", [])}


def briefing(table: Table, database: CardDatabase, names: list[str], seat: int, *, known: set[str] | None = None) -> str:
    """Everything a seat would otherwise spend two or three round trips fetching. With `known`, the cards whose text
    this session has already been given, it is the short form for a wake that carries on: the table as it stands
    now, and the text of what is new."""
    view, again = table.view(seat), known is not None
    mine = view["seats"][seat]["hand"].get("cards", [])
    hand = []
    for card in mine:
        found = database.find(card["name"]) if not again or card["name"] not in known else None
        face = found.front if found else None
        stats = f" {face.power}/{face.toughness}" if face and face.power is not None else ""
        hand.append(f"- [{card['handle']}] {card['name']}" + (f" {found.mana_cost} [{face.type_line}{stats}] "
                                                               f"{found.read}" if found else ""))
    cards = card_reference([n for n in reference(table, database, seat, view) if not again or n not in known], database, rulings_per_card=0)
    waiting = [scripting.line(t) for t in view["waiting_triggers"] if t["seat"] == seat]
    asked = [f"- [{q['handle']}] from {names[q['from']]}: {q['prompt']}" + (f" Options: {q['options']}" if q["options"] else "")
             for q in view["questions"] if q["waiting"] and q["waiting"][0] == seat]
    # A wake is a fresh session: without this a player repeats what it did a moment ago, such as
    # putting the same end-step trigger on the stack again each time it gets priority in that step.
    done = [f"- [{e['step']}] " + " ".join(e["public"]) for e in table.events
            if e["seat"] == seat and e["turn"] == table.game.turn.number and e["public"]
            and e["tool"] not in ("pass_priority", "write_notes")][-25:]
    return "\n".join([*([] if again else ["WHAT YOU HAVE ALREADY DONE THIS TURN (do not repeat it: each ability triggers once per event)",
                                           *(done or ["(nothing yet)"]), ""]),
                      "THE TABLE (the codes in brackets are your handles; NOW is a creature's current power and toughness as "
                      "the auditor last worked it out: trust it unless the board has changed since)",
                      describe(view, database), "", "STANDINGS (the table's count: printed values, counters and the auditor's numbers)",
                      *_standings(table, seat), "", "YOUR HAND", *(hand or ["(empty)"]), *_land_for_turn(table, seat),
                      *_payable(table, seat),
                      *_before_attacking(table, names, seat, database),
                      *(["", "YOUR TRIGGERS WAITING TO GO ON THE STACK (offered on what the table saw happen: a condition in a trigger's own "
                             "text is yours to check)", *waiting, set_off(table)] if waiting else []),
                      *(["", "QUESTIONS FOR YOU", *asked] if asked else []),
                      *(["", "THE JUDGE'S RULINGS IN THIS GAME (they bind everyone, the auditor included)",
                         *(f"- {r['text']}" for r in view["rulings"])] if view["rulings"] and not again else []),
                      *(["", "CARDS NEW SINCE YOUR BRIEFING", cards] if again and cards else []),
                      *([] if again else ["", "CARDS IN PLAY (the battlefield, the stack, the command zones, and what can still be played from a "
                                          "graveyard or from exile; the other cards there are named under THE TABLE, and lookup_card has their text)",
                                          cards or "(none)", "", "WHAT EACH OPPONENT HAS DONE THIS GAME (the table's record of what everyone saw, "
                                          "and of what you alone were shown)", *memory.opponents(table, seat),
                                          "", "YOUR NOTES", table.notes[seat] or "(none yet)"])])


# Calls that answer a waiting trigger or change nothing: what set the waiting triggers off is the last event before them.
_AFTER_THE_FACT = frozenset({"add_trigger", "skip_trigger", "write_notes", "say", "set_response_policy"})
_PLANNED = "of your plan put it on the stack"


def found_missed(handles: list[str]) -> str:
    """What a seat is told of the waiting triggers that an audit's finding put in front of it (`Corrections.declined`)."""
    return (f"[{'], ['.join(handles)}] {'is' if len(handles) == 1 else 'are'} there because the rules auditor found {'it' if len(handles) == 1 else 'them'} "
            "missed. The auditor can be wrong: if it did not trigger, decline it with your reason, quoting the card or the rule, and a judge rules on the "
            "finding before anything else is done; the ruling is final.")


def planned_trigger(text: str, source: str, step: int) -> str:
    """A trigger a seat's plan was about to put on the stack when the table moved on, as the table is told to wait for it
    again (`Sessions.left_undone`): the seat's own words for it, with the permanent it named."""
    return f"{source + ': ' if source and source not in text else ''}{text} (because the table moved on before step {step} {_PLANNED})"


def set_off(table: Table) -> str:
    """What the waiting triggers arose from, as far as the journal tells: the last thing that happened before the table
    began to wait for them. Said so that a condition the table cannot check ("except the first one they draw in each of
    their draw steps") can be checked by the player against what actually happened."""
    game = table.game

    def quiet(event: dict) -> bool:
        """Sets nothing off: an answer to a waiting trigger, or a pass in this step at which the table did nothing by itself.
        A land sacrificed as a cost and then a pass: the triggers were said to come from "Ann passes priority"."""
        return event["tool"] in _AFTER_THE_FACT or (event["tool"] == "pass_priority" and event["step"] == game.turn.step and len(event["public"]) <= 1)
    origin = next((e for e in reversed(table.events) if not quiet(e) and (e["seat"] is not None or e["tool"] == "queue_trigger")), None)
    if origin is None:
        return "What set them off: nothing in the record."
    if origin["tool"] == "queue_trigger":
        return ("What set them off: your own plan named this trigger, and the table moved on before that step was made. Put it on the stack now, "
                "unless what has happened since changes it." if _PLANNED in str(origin["args"].get("text")) else
                "What set them off: the auditor found that a trigger had been missed, and the table has put it in front of you.")
    if origin["tool"] == "pass_priority" and origin["step"] != game.turn.step:
        return (f"What set them off: what the table did by itself as the {game.turn.step} step began (such as the untap, the turn's own "
                "draw, the step's own triggers), not anything a player did in that step.")
    return f"What set them off: event {origin['n']} ({game.seats[origin['seat']].name}, {origin['tool']}, {origin['step']} step): " + " ".join(origin["public"])[:300]


def _short(text: str, most: int = 400) -> str:
    """What a seat alone was told, as the news repeats it: a library looked through was ninety names, told once in the
    result of the look and again at the head of whatever came next."""
    return text if len(text) <= most else text[:most].rsplit(", ", 1)[0] + ", ... (the call's own result had the rest)"


def news(table: Table, seat: int, since: int) -> str:
    events = table.act(seat, "get_log", {"since": since})["events"]
    lines = [f"[{e['step']}] " + " ".join(e["text"]) + (" (to you: " + _short(" ".join(e["private"])) + ")" if e.get("private") else "")
             for e in events if (e["text"] and not e.get("passes") and (e["tool"] != "pass_priority" or len(e["text"]) > 1))
             or e.get("private")][-40:]  # passes are noise, unless the table did something by itself as one was made
    return "Since your last wake:\n" + "\n".join(lines) if lines else "Nothing has happened since your last wake."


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


def deck_reference(deck, database: CardDatabase | None = None) -> str:
    """A list as a prompt gives it: count, name, cost, type line and text, a card a line."""
    lines = []
    for card, count in [(c, 1) for c in deck.commanders] + list(deck.cards):
        face = card.front
        stats = f" {face.power}/{face.toughness}" if face.power is not None else ""
        lines.append(f"{count} {card.name} {card.mana_cost} [{face.type_line}{stats}] {card.read}")
    return "\n".join(lines)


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
