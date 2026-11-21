"""What a player is told at the start of every wake: the briefing.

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
from ..table import Table, mana, mechanics
from ..tools import scripting
from . import memory
from .moments import set_off
from .options import FROM_ELSEWHERE, FROM_ITS_ZONE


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
    offers = [f"- {offer['name']}" + (f" (cast with half={offer['half']})" if "half" in offer else "") + _beside_mana(offer) for offer in table.affordable(seat)]
    for obj_id, count in table.delve_options(seat).items():
        name = game.objects[obj_id].name
        offers.append(f"- {name} with delve. Choose at least {count} graveyard {'card' if count == 1 else 'cards'} in payment.delve and use auto for the remaining mana.")
    lines = ["", "WHAT YOUR UNTAPPED MANA CAN PAY FOR, by the table's count (before cost reducers; a spell with X is counted at X = 1; a card whose "
                 "additional cost you have no way of paying is left out). Pay with \"payment\": \"auto\" and the table taps for you. One at a time:",
             *(offers or ["- nothing"])]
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


def deck_reference(deck, database: CardDatabase | None = None) -> str:
    """A list as a prompt gives it: count, name, cost, type line and text, a card a line."""
    lines = []
    for card, count in [(c, 1) for c in deck.commanders] + list(deck.cards):
        face = card.front
        stats = f" {face.power}/{face.toughness}" if face.power is not None else ""
        lines.append(f"{count} {card.name} {card.mana_cost} [{face.type_line}{stats}] {card.read}")
    return "\n".join(lines)


