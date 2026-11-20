"""What a seat is told about the moment it is asked at: why the table waits for it, and what bears on that.

The sentence that opens a wake (`WHY`), the table's arithmetic for a damage step, a correction, another player's
question and the answers to one's own, a permanent that arrived, and what set the waiting triggers off. Each is said where it applies and nowhere else. What every wake is given is the
briefing (`briefing`), and what a seat is told once, the system prompt (`manual`).
"""

from __future__ import annotations

import json

from ..table import Table, ops


WHY = {"mulligan": "Your opening hand has been dealt. Keep it or mulligan.",
        "priority": "You have priority.", "resolution": "Your spell or ability is resolving: carry out its effect.",
        "triggers": "One or more of your triggered abilities are waiting to go on the stack.",
        "request": "Another player's effect asks you to choose.", "declare_attackers": "Declare your attackers.",
        "declare_blockers": "You are being attacked: declare blockers.", "combat_damage": "Deal this step's combat damage.",
        "discard": "It is your cleanup step and you have more than seven cards: discard down with `act`, then finish_step.",
        "held_step": "The table has handed you a step it must not perform by itself."}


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
    if cost := question.get("mana_cost"):
        return (f"{question['prompt']} Answer pay to spend {cost} now or decline to spend nothing. The table chooses the mana. "
                "To limit it to particular permanents and your floating mana, include their handles in mana_sources.")
    if question.get("optional_draw"):
        return f"{question['prompt']} Answer draw or decline. The table carries out your choice."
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
        if "payment" in event["args"]:
            lines.append(f"- {names[event['seat']]} paid. " + " ".join(event["public"][1:]))
            continue
        own, before = list(event["public"][1:]) if event["args"].get("mutations") else [], index - 1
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


# Calls that answer a waiting trigger or change nothing: what set the waiting triggers off is the last event before them.
_AFTER_THE_FACT = frozenset({"add_trigger", "skip_trigger", "write_notes", "say", "set_response_policy"})


def found_missed(handles: list[str]) -> str:
    """What a seat is told of the waiting triggers that an audit's finding put in front of it (`Corrections.declined`)."""
    return (f"[{'], ['.join(handles)}] {'is' if len(handles) == 1 else 'are'} there because the rules auditor found {'it' if len(handles) == 1 else 'them'} "
            "missed. The auditor can be wrong: if it did not trigger, decline it with your reason, quoting the card or the rule, and a judge rules on the "
            "finding before anything else is done; the ruling is final.")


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
    if origin["tool"] == "queue_trigger":  # the driver's doing: for a finding of the auditor's, which the journal then names, or for a permanent it had no hooks for as it entered
        return ("What set them off: the auditor found that a trigger had been missed, and the table has put it in front of you." if origin["args"].get("of") else
                "What set them off: the table learned what this permanent triggers on after it had entered, and puts its trigger in front of you now.")
    if origin["tool"] == "pass_priority" and origin["step"] != game.turn.step:
        return (f"What set them off: what the table did by itself as the {game.turn.step} step began (such as the untap, the turn's own "
                "draw, the step's own triggers), not anything a player did in that step.")
    return f"What set them off: event {origin['n']} ({game.seats[origin['seat']].name}, {origin['tool']}, {origin['step']} step): " + " ".join(origin["public"])[:300]
