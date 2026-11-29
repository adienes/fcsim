"""The turn skeleton: whose turn, which step, who holds the pen, when the stack resolves.

Nothing here knows a card. Where a step depends on cards (a replaced draw, an upkeep
trigger), a hook in the ledger says so and the step is handed to a seat instead. What triggers
as a step begins or as something happens is `offers`'s to queue; this module asks it at the
right moments.
"""

from __future__ import annotations

import re

from . import ledger, mana, mutations, offers, rules, state_based, triggers
from .model import STEPS, Control, Dice, Game, Obj, Request, Resolution, Resume, StackItem, TableError, resume
from .told import CARD_TYPES

_PRIORITY_STEPS = frozenset(STEPS) - {"untap", "cleanup"}
_HOLDABLE = frozenset({"untap", "draw", "cleanup"})
_STEP_DOES = {"untap": "untap", "draw": "draw"}  # the kind of event (`ledger.CONCERNS`) the table performs in a step


def start_game(game: Game, dice: Dice, first: int | None = None) -> None:
    for seat in game.seats:
        mutations.shuffle(game, seat.index, dice)
        mutations.draw(game, seat.index, 7)
    game.turn.active = first if first is not None else dice.pick(len(game.seats))
    game.control = Control("setup", seats=[seat.index for seat in game.seats])


def mulligan(game: Game, seat: int, dice: Dice) -> None:
    player = game.seats[seat]
    for obj_id in list(player.hand):
        mutations.move(game, game.objects[obj_id], "library", position="shuffled")
    mutations.shuffle(game, seat, dice)
    mutations.draw(game, seat, 7)
    player.mulligans += 1


def keep(game: Game, seat: int, bottom: list[int]) -> None:
    player = game.seats[seat]
    owed = max(0, player.mulligans - 1)  # the first mulligan is free
    if len(bottom) != owed or len(set(bottom)) != owed or any(i not in player.hand for i in bottom):
        raise TableError("bad_bottom", f"After {player.mulligans} mulligan(s) you must put exactly {owed} "
                                       "different card(s) from your hand on the bottom of your library.")
    for obj_id in bottom:
        mutations.move(game, game.objects[obj_id], "library", position="bottom")
    player.kept = True
    game.control.seats.remove(seat)
    if not game.control.seats:
        _first_turn(game)


def _first_turn(game: Game) -> None:
    """Everyone has kept: the game begins, with the first player still in it if the one chosen has already left."""
    begin_turn(game, game.turn_order_from(game.turn.active)[0] if rules.concession_before_keeping(game) else game.turn.active)


def begin_turn(game: Game, seat: int) -> None:
    if rules.timed_effects(game):
        _expire_next_turn(game, seat)
    turn = game.turn
    turn.number += 1
    game.seats[seat].turns_taken += 1
    game.seats[seat].turn_began = turn.number
    game.seats[seat].response_policy = "ask"  # a standing "pass for me" lasts until one's own next turn
    game.seats[seat].holds_for_end_step = False
    turn.active, turn.remaining, turn.passed = seat, list(STEPS), []
    turn.land_plays, turn.attackers, turn.blockers, turn.damage_steps, turn.struck_first, turn.casts, turn.draws = 0, [], [], 0, [], {}, {}
    mana.empty_pools(game, entering=None)
    advance(game)


def own_main_phase(game: Game, seat: int) -> bool:
    """A main phase of the seat's own turn with the stack empty: when a land is played and a spell that is no instant is cast."""
    return game.turn.active == seat and game.turn.step in ("main1", "main2") and not game.stack


def _expire_next_turn(game: Game, seat: int) -> None:
    expires = {"next_turn": seat}
    for obj in game.objects.values():
        if obj.annotations:
            obj.annotations = [a for a in obj.annotations if a.get("expires") != expires]
    game.ledger[:] = [e for e in game.ledger if e.get("expires") != expires]


def _next_turn(game: Game) -> None:
    turn = game.turn
    while turn.extra_turns:
        seat = turn.extra_turns.pop()
        if game.seats[seat].status == "alive" or not rules.timed_effects(game):
            return begin_turn(game, seat)
        _expire_next_turn(game, seat)  # rule 800.4m: the turn would have begun now
    order = game.turn_order_from(turn.active + 1)
    if rules.timed_effects(game):
        skipped = (turn.active + 1) % len(game.seats)
        while skipped != order[0]:
            _expire_next_turn(game, skipped)
            skipped = (skipped + 1) % len(game.seats)
    begin_turn(game, order[0])


def _held(game: Game, step: str) -> str | None:
    """Why the table does not perform this step by itself, if it does not: the ledger holds it for the active player,
    or an effect the table cannot apply speaks of what the step does. The step is then the active player's to carry out."""
    entry = ledger.hold(game, step, game.turn.active)
    if entry is not None:
        return entry.get("text", "")
    if step not in _STEP_DOES or not rules.modifiers_apply(game) or game.seats[game.turn.active].status != "alive":
        return None
    why = ledger.adjusted(game, ledger.would(game, "draw", seat=game.turn.active, amount=1)).unsure if step == "draw" \
        else ledger.reason(game, _STEP_DOES[step])
    return f"{why}, which the table cannot apply: carry out the {step} step yourself" if why else None


def _gate(game: Game, how: Resume) -> bool:
    """The audit checkpoint. If anything auditable has happened since the last one, stop here,
    before the next seat receives priority and before any mechanical step runs, and remember
    what to do when the driver releases the table. The driver decides what to audit and when."""
    if not game.audit_pending or game.gated == "turn":  # "turn": the only checkpoint is the one between turns
        return False
    game.control = Control.audit(how)
    return True


def open_correction(game: Game, seat: int, finding: str, of: dict | None = None) -> None:
    """At a checkpoint, hand the pen to the seat an auditor finding is about, to put it right. `of` names the findings (`Host.queue_trigger`)."""
    if game.control.kind != "audit":
        raise TableError("not_waiting", "Corrections are made at an audit checkpoint.")
    game.control = Control.correction(seat, finding, game.control.detail["resume"], of=of)


def correction_done(game: Game) -> None:
    game.control = Control.audit(game.control.detail["resume"])


def contest(game: Game, seat: int, objection: str) -> None:
    """The seat asked to correct the table says the auditor is wrong. Nobody holds the pen until the judge rules."""
    detail = game.control.detail
    if detail.get("final"):
        raise TableError("ruling_final", "The judge has already ruled on this, and the ruling is final. Make the correction and call finish_step.")
    game.control = Control.dispute(seat, detail["finding"], objection, detail["resume"], of=detail.get("of"))


def ruled(game: Game, decision: str, fix: str) -> None:
    """The judge's decision on a contested finding: "overrule" ends the correction with nothing changed;
    "uphold" and "amend" hand the pen back to the seat, this time with no appeal."""
    if game.control.kind != "dispute":
        raise TableError("not_waiting", "No contested finding is waiting for a ruling.")
    detail = game.control.detail
    if decision == "overrule":
        game.control = Control.audit(detail["resume"])
    else:
        finding = fix if decision == "amend" and fix else detail["finding"] + (f" | The judge's instructions: {fix}" if fix else "")
        game.control = Control.correction(detail["seat"], finding, detail["resume"], final=True, of=detail.get("of"))


def release(game: Game) -> None:
    if game.control.kind != "audit":
        raise TableError("not_waiting", "The table is not waiting at an audit checkpoint.")
    how, game.audit_pending = game.control.detail["resume"], False
    if rules.table_applies_losses(game):
        state_based.remove_losers(game)  # what led to them has now been checked
        if game.control.kind == "over":
            return
    if how["do"] == "restore":
        game.control = Control(how["kind"], list(how["seats"]), dict(how["detail"]))  # whoever held the pen holds it again
    elif how["do"] == "next_turn":
        _next_turn(game)
    elif how["do"] == "advance":
        advance(game)
    elif how["do"] == "give" and not game.pending_triggers:
        _give_priority(game, how["seat"])
    else:
        grant_priority(game, how["seat"])


def advance(game: Game) -> None:
    """Run mechanical steps until some seat has to act."""
    while game.control.kind != "over":
        if _gate(game, resume("advance")):
            return
        turn = game.turn
        if not turn.remaining:
            if game.gated:  # always stop between turns: hooks from this turn must exist before the next untap and upkeep
                game.control = Control.audit(resume("next_turn"))
                return
            return _next_turn(game)
        step = turn.step = turn.remaining.pop(0)
        turn.passed, turn.draws = [], {}
        mana.empty_pools(game, entering=step)
        if step in _HOLDABLE and (why := _held(game, step)) is not None:
            game.control = Control.held_step(turn.active, step, why)
            return
        if _perform(game, step):
            return


def _perform(game: Game, step: str) -> bool:
    """Do a step's mechanical part. True when a seat now holds the pen."""
    turn, active = game.turn, game.turn.active
    if game.seats[active].status != "alive":
        # Rule 800.4j: the turn of a player who has left runs to its end without an active player.
        # They draw, attack and discard nothing; priority goes to the next player in turn order.
        if step == "declare_attackers":
            turn.remaining[:] = [s for s in turn.remaining if s not in ("declare_blockers", "combat_damage")]
        if step == "cleanup":
            return _cleanup(game)
        if step in _PRIORITY_STEPS:
            offers.at_step(game, step)
            grant_priority(game, active)
            return True
        return False
    if step == "begin_combat":
        # Every combat starts clean, an additional one too. The count of damage steps was never reset, so in
        # the fourth pod the table's arithmetic served the first combat of the game and refused all the rest.
        turn.attackers, turn.blockers, turn.damage_steps, turn.struck_first = [], [], 0, []
    if step == "untap":
        for obj_id in game.battlefield:
            obj = game.objects[obj_id]
            if obj.controller == active and not obj.phased_out:
                obj.tapped = False
        return False
    if step == "draw":
        count = 1
        if rules.modifiers_apply(game):
            result = ledger.adjusted(game, ledger.would(game, "draw", seat=active, amount=1))
            count = result.amount
            if result.why:
                game.announcements.append(f"{game.seats[active].name} draws {count} for the turn ({result.why}).")
        with triggers.doing(game, {"kind": "turn", "step": "draw"}):
            mutations.draw(game, active, count)
    elif step == "declare_attackers":
        if _yielding(game, active):   # passing through combat means attacking with nothing
            turn.remaining[:] = [s for s in turn.remaining if s not in ("declare_blockers", "combat_damage")]
        else:
            game.control = Control.turn_action([active], "declare_attackers")
            return True
    elif step == "declare_blockers":
        defenders = [s for s in game.turn_order_from(active)
                     if any(a["target"].get("seat") == s or controller_of(game, a["target"]) == s
                            for a in turn.attackers)]
        if defenders:
            game.control = Control.turn_action(defenders[:1], "declare_blockers", waiting=defenders[1:])
            return True
    elif step == "combat_damage":
        game.control = Control.turn_action([active], "combat_damage")
        return True
    elif step == "cleanup":
        return _cleanup(game)
    if step in _PRIORITY_STEPS:
        offers.at_step(game, step)
        grant_priority(game, active)
        return True
    return False


def controller_of(game: Game, target: dict) -> int | None:
    obj = game.objects.get(target.get("obj", -1))
    return obj.controller if obj else None


def _cleanup(game: Game) -> bool:
    for obj in game.objects.values():
        obj.damage = 0
        obj.annotations = [a for a in obj.annotations if a.get("expires") != "eot"]
    game.ledger[:] = [e for e in game.ledger if e.get("expires") != "eot"]
    if len(game.seats[game.turn.active].hand) > 7 and game.control.detail.get("action") != "discard":
        game.control = Control.turn_action([game.turn.active], "discard")
        return True
    return False


def _state_based_actions(game: Game) -> None:
    """Rule 704.3: whenever a player would receive priority, the state-based actions the table applies itself
    (`state_based`), and then the triggers of everything that has happened since priority was last given."""
    if rules.table_applies_losses(game) and not game.gated:
        state_based.remove_losers(game)
    if rules.sure_deaths(game):
        state_based.bury(game)
    if rules.commander_goes_home(game):
        state_based.commanders_home(game)
    offers.collect(game)


def grant_priority(game: Game, seat: int) -> None:
    """The priority checkpoint: waiting triggers go on the stack, in APNAP order, before anyone
    receives priority. (The audit of what just happened gates this too, once there is an auditor.)"""
    if game.control.kind == "over" or _gate(game, resume("grant", seat)):
        return
    _state_based_actions(game)
    if game.control.kind == "over":
        return
    owed = {t["seat"] for t in game.pending_triggers}
    for candidate in game.turn_order_from(game.turn.active):
        if candidate in owed:
            # Found as a player passed: what set them off happened before the pass, and they go on the stack before that player
            # would have received the priority it then passed (rules 117.3c and 603.3b). The pass was made without them in sight.
            passed = game.turn.passed[-1] if game.turn.passed and rules.pass_waits_for_triggers(game) else None
            game.control = Control.triggers(candidate, then=seat, again=passed)
            return
    game.pending_triggers.clear()  # any left belong to players who have gone
    _give_priority(game, game.turn_order_from(seat)[0])  # the seat itself, or the next living one in turn order


def _yielding(game: Game, seat: int) -> bool:
    """Whether the seat asked to pass by itself up to a later step of this turn. The request
    lapses as soon as anything is on the stack, the step is reached, or the turn changes."""
    wanted = game.seats[seat].yield_to
    if wanted and wanted["turn"] == game.turn.number and not game.stack and not game.pending_triggers \
            and STEPS.index(game.turn.step) < STEPS.index(wanted["step"]):
        return True
    game.seats[seat].yield_to = None
    return False


def _give_priority(game: Game, seat: int) -> None:
    if _gate(game, resume("give", seat)):
        return
    _state_based_actions(game)
    if game.control.kind == "over":
        return
    if game.pending_triggers:  # something triggered since priority was last granted: it goes on the stack first
        return grant_priority(game, seat)
    if rules.table_applies_losses(game) and (game.seats[seat].status != "alive" or state_based.has_lost(game, seat)):
        return pass_priority(game, seat)  # nobody who has left, or who has lost and waits only for the audit, gets priority
    game.control = Control.priority(seat)
    if _yielding(game, seat):
        pass_priority(game, seat)


def trigger_handled(game: Game, pending_id: int, *, one_of_them: bool = False) -> dict:
    """A waiting trigger has been put on the stack or declined. With `one_of_them`, only one of a
    group that triggered several times is used up; the rest go on waiting."""
    for index, trigger in enumerate(game.pending_triggers):
        if trigger["id"] == pending_id and trigger["seat"] in game.control.seats:
            if one_of_them and trigger.get("count", 1) > 1:
                trigger["count"] -= 1
                trigger["causes"] = trigger["causes"][1:]
                trigger["text"] = trigger["text"].split(" [triggered ")[0] + (f" [triggered {trigger['count']} more times]" if trigger["count"] > 1 else " [once more]")
                return trigger
            del game.pending_triggers[index]
            if game.control.kind == "triggers" and not any(t["seat"] == trigger["seat"] for t in game.pending_triggers):
                # A trigger that went on the stack emptied the list of who has passed: the player whose pass they were found at
                # has priority again, with them in sight. Where every one was declined, nothing is new, and the pass stands.
                again = game.control.detail.get("again")
                back = again is not None and not game.turn.passed and game.seats[again].status == "alive"
                grant_priority(game, again if back else game.control.detail["then"])
            return trigger
    raise TableError("no_such_trigger", "No waiting trigger of yours has that id. Look at the table again.")


def acted(game: Game) -> None:
    """The priority holder did something: everyone gets to respond again, and they keep priority."""
    game.turn.passed = []


def pass_priority(game: Game, seat: int) -> None:
    turn = game.turn
    turn.passed.append(seat)
    living = game.turn_order_from(seat + 1)
    waiting = [s for s in living if s not in turn.passed]
    if waiting:
        _give_priority(game, waiting[0])
    elif game.stack:
        _begin_resolution(game)
    else:
        advance(game)


def _begin_resolution(game: Game) -> None:
    item: StackItem = game.stack.pop()
    game.turn.passed = []
    if tax := item.bound.get("unless_paid"):
        game.resolution = Resolution(item=item, batches=0, status="open")
        game.control = Control.resolution(item.controller)
        payer = item.bound["player"]
        if payer in game.alive():
            prompt = (f"{item.source_name}: pay {tax['cost']}? If unpaid, its controller resolves “{tax['effect']}”" if "effect" in tax
                      else f"Pay {tax['cost']} to prevent the draw from {item.source_name}?")
            request = request_choice(game, item.controller, [payer], prompt, None, mana_cost=tax["cost"])
            request["then"] = "unless_paid"
        else:
            _resolve_unpaid(game, item)
        return
    if item.auto_permanent and item.obj in game.objects:
        with triggers.doing(game, triggers.of_item(item)):
            mutations.move(game, game.objects[item.obj], "battlefield", controller=item.controller, face_down=_stays_face_down(game, item, "battlefield"))
        game.announcements.append(f"{item.source_name} ({game.seats[item.controller].name}) has resolved and is on the battlefield.")
        return grant_priority(game, game.turn.active)
    if item.level is not None:
        # Rule 716.2a: "This Class's level becomes N." Nobody chooses anything in it, and the table then knows the level, which no counter shows.
        source = game.objects.get(item.source)
        if source is not None and source.zone == "battlefield":
            source.level = item.level
            with triggers.doing(game, triggers.of_item(item)):
                triggers.saw(game, "level", name=source.name, controller=source.controller, obj=source, nth=item.level)
        game.announcements.append(f"{item.source_name} ({game.seats[item.controller].name}) has resolved: " + (
            f"it is now level {item.level} (rule 716.2a)." if source is not None and source.zone == "battlefield" else "it is no longer on the battlefield, and nothing happens."))
        return grant_priority(game, game.turn.active)
    if item.script and rules.modifiers_apply(game):
        from . import scripts
        why = ledger.unsure(game, scripts.concrete(game, item.script, item.controller, item.bound), item.controller)
        if why:
            # The Water Crystal ("if an opponent would mill one or more cards, they mill that many cards plus four instead")
            # was on the ledger as text for a whole game, and every rad trigger the table resolved milled four too few.
            game.announcements.append(f"The table does not resolve {item.source_name} ({game.seats[item.controller].name}) by itself: {why}, "
                                      "which it cannot apply. It is theirs to resolve by hand.")
            item.script = None
    if item.script:
        from . import ops, scripts  # ops imports this module
        told, written = ops.Told(), len(game.ledger)
        with triggers.doing(game, triggers.of_item(item, script=True)):
            scripts.run(game, item.script, item.controller, item.bound, lambda op: ops.apply_op(game, None, item.controller, op, told, own=True))
        if told.public or len(game.ledger) != written or not item.given:
            game.announcements.append(f"{item.source_name} ({game.seats[item.controller].name}) resolves by script: "
                                      + (" ".join(told.public) or "it does nothing now."))
            if game.control.kind == "request":  # what the script did put a question to a player (a commander's owner, rule 903.9b)
                game.requests[-1]["then"] = "grant"
                return None
            return grant_priority(game, game.turn.active)
        # A card's own script may find nothing to do. One a player wrote a moment ago for this very trigger meant something,
        # and the table's few operations could not say it: "that player mills that many cards" was written as a mill that
        # milled nothing, the stack item was gone, and the auditor had it put right a turn later.
        game.announcements.append(f"The script {game.seats[item.controller].name} gave for {item.source_name} does nothing as written, "
                                  "so it is theirs to resolve by hand.")
        item.script = None
    game.resolution = Resolution(item=item, batches=0, status="open")
    game.control = Control.resolution(item.controller)


def _stays_face_down(game: Game, item: StackItem, to: str) -> bool:
    """A spell cast face down becomes a face-down permanent (rule 708.4); anywhere else it goes, it is turned up. It used
    to enter face up, its name in everyone's view, by either road off the stack."""
    return rules.face_down_is_secret(game) and to == "battlefield" and item.obj in game.objects and game.objects[item.obj].face_down


def finish_resolution(game: Game, card_to: str | None = None, enters: dict | None = None) -> None:
    item: StackItem = game.resolution["item"]
    obj = game.objects.get(item.obj) if item.obj is not None else None
    if obj is not None and obj.zone == "stack":
        adventuring = rules.adventures(game) and "Adventure" in obj.type_line.partition("—")[2].split() and not obj.face_down
        if card_to is None:  # Roaming Throne resolved by hand, its resolution was finished, and it went to the graveyard
            permanent = rules.permanent_spells_enter(game) and any(word in CARD_TYPES for word in obj.type_line.split("//")[0].split("—")[0].split())
            card_to = "exile" if adventuring else "battlefield" if permanent else "graveyard"
        mutations.move(game, obj, card_to, controller=item.controller, enters=enters, face_down=_stays_face_down(game, item, card_to))
        if adventuring and card_to == "exile":
            obj.annotations.append({"text": f"{game.seats[item.controller].name} may cast this card from exile as its non-Adventure face.", "expires": None})
    game.resolution = None
    game.requests[:] = [r for r in game.requests if r["status"] == "pending"]
    grant_priority(game, game.turn.active)


def request_choice(game: Game, requester: int, seats: list[int], prompt: str, options: list | None, *, mana_cost: str | None = None) -> Request:
    order = [s for s in game.turn_order_from(game.turn.active) if s in seats]
    if not order:
        raise TableError("bad_request", "Name at least one living seat to ask.")
    if mana_cost is not None:
        if not rules.payment_choices(game) or not isinstance(mana_cost, str) or not re.fullmatch(mana.FIXED_COST, mana_cost):
            raise TableError("bad_request", "A payment question needs a fixed mana cost such as {2}{U} and rules version 19 or later.")
        if options is not None and not (rules.trigger_payments(game) and options in (["pay", "decline"], ["decline", "pay"])):
            raise TableError("bad_request", "A payment question supplies its own options, decline and pay.")
        options = ["decline", "pay"]
    request = game.ask(requester, order, prompt, options)
    if mana_cost is not None:
        request["mana_cost"] = mana_cost
    if game.resolution:
        game.resolution["status"] = "suspended"
    game.control = Control.request(order[0], request["id"])
    return request


HOME = "command zone"  # the answer that takes a commander there (`ask_home`)


def ask_home(game: Game, requester: int, commander: Obj) -> bool:
    """Rule 903.9b: "If a commander would be put into its owner's hand or library from anywhere, its owner may put it
    into the command zone instead." Another player's effect has put this commander into its owner's hand or library:
    its owner is asked, as an effect asks a player anything, and the table carries the answer out (`answer`). False
    where there is nobody to ask."""
    if game.seats[commander.owner].status != "alive":
        return False
    where = commander.zone
    request = request_choice(game, requester, [commander.owner], f"{game.seats[requester].name} puts your commander {commander.name} into your {where}. You may put it into the "
                             f"command zone instead (rule 903.9b). Answer \"{HOME}\", or \"{where}\" to leave it there.", [HOME, where])
    request["commander"] = commander.uid
    return True


def answer(game: Game, seat: int, request: Request, value) -> None:
    if request["options"] and value not in request["options"]:
        raise TableError("bad_answer", f"Answer with one of: {request['options']}.")
    request["answers"][str(seat)] = value
    commander = next((o for o in game.objects.values() if o.uid == request.get("commander") and o.owner == seat and o.zone in ("hand", "library")), None)
    if commander is not None and value == HOME:
        came_from = commander.zone
        with triggers.doing(game, {"kind": "replacement", "rule": "903.9b"}):
            mutations.move(game, commander, "command")
        game.announcements.append(f"{commander.name} is a commander: {game.seats[seat].name} puts it into the command zone instead of their {came_from} (rule 903.9b).")
    request["waiting"].pop(0)
    request["waiting"][:] = [s for s in request["waiting"] if game.seats[s].status == "alive"]
    if request["waiting"]:
        game.control = Control.request(request["waiting"][0], request["id"])
        return
    if game.resolution:
        game.resolution["status"] = "open"
    _answered(game, request)


def _answered(game: Game, request: dict) -> None:
    """Everyone asked has answered, or left: the pen goes back to where the question was asked from."""
    request["status"] = "answered"
    game.control = Control(**request.pop("return_to"))
    then = request.pop("then", None)
    if game.control.kind == "resolution" and game.resolution and rules.payment_choices(game):
        game.resolution["status"] = "open"
        item = game.resolution["item"]
        if then == "unless_paid":
            if "pay" in request["answers"].values():
                game.announcements.append(f"{item.source_name} resolves. Its payment was made.")
                finish_resolution(game)
            else:
                _resolve_unpaid(game, item)
            return
        if then == "optional_draw":
            if "draw" in request["answers"].values():
                _resolve_unpaid(game, item, chosen=True)
            else:
                finish_resolution(game)
            return
    if game.control.kind == "turn_action" and game.control.detail.pop("done", False):
        turn_action_done(game)  # the action the question was part of was complete but for the answer
    elif then == "grant":
        grant_priority(game, game.turn.active)  # asked while the table resolved a script: the game goes on from where that resolution ended


def _resolve_unpaid(game: Game, item: StackItem, *, chosen: bool = False) -> None:
    """Continue the same resolution after the payer declines or leaves. The controller still owns any optional draw."""
    from . import ops

    tax = item.bound["unless_paid"]
    if "effect" in tax and "operation" not in tax:
        game.announcements.append(f"{item.source_name} was unpaid. Resolve the remaining effect: {tax['effect']}")
        return
    if tax.get("optional") and not chosen:
        request = request_choice(game, item.controller, [item.controller], f"{item.source_name} was unpaid. Draw {tax['draw']} card(s)?", ["decline", "draw"])
        request["then"] = "optional_draw"
        return
    op = tax.get("operation") or {"op": "draw", "seat": item.controller, "count": tax["draw"]}
    if why := ledger.unsure(game, [op], item.controller):
        effect = tax.get("effect", "its draw")
        game.announcements.append(f"{item.source_name} was unpaid. Resolve {effect} by hand because {why}.")
        return
    told = ops.Told()
    with triggers.doing(game, triggers.of_item(item)):
        ops.apply_op(game, None, item.controller, op, told, own=True)
    game.announcements.extend(told.public)
    finish_resolution(game)


def turn_action_done(game: Game) -> None:
    """A turn-based action is complete; move on to whoever acts next."""
    detail, turn = game.control.detail, game.turn
    action = detail["action"]
    if action == "declare_blockers" and detail.get("waiting"):
        game.control = Control.turn_action(detail["waiting"][:1], "declare_blockers", waiting=detail["waiting"][1:])
    elif action == "discard":
        game.control = Control.turn_action([], "discard")  # marks the discard as done
        if not _cleanup(game):
            advance(game)
    else:
        if action == "declare_attackers" and not turn.attackers:
            turn.remaining[:] = [s for s in turn.remaining if s not in ("declare_blockers", "combat_damage")]
        grant_priority(game, turn.active)


def held_step_done(game: Game) -> None:
    step = game.control.detail["step"]
    if step in _PRIORITY_STEPS:
        offers.at_step(game, step)
        return grant_priority(game, game.turn.active)
    if step == "cleanup" and _cleanup(game):
        return
    advance(game)


def repair_after_elimination(game: Game) -> None:
    """Someone left while holding the pen, or during their own turn."""
    if game.control.kind == "over":
        return
    turn, control = game.turn, game.control
    alive = set(game.alive())
    for request in game.requests:
        request["waiting"][:] = [s for s in request["waiting"] if s in alive]
    if control.kind == "setup" and rules.concession_before_keeping(game):
        # Conceding before keeping left the table waiting for a keep that could not come; and when the last player still
        # deciding conceded, priority was given in a turn that had not begun, and the first player's turn was skipped.
        control.seats[:] = [s for s in control.seats if s in alive]
        return None if control.seats else _first_turn(game)
    if game.resolution and game.resolution["item"].controller not in alive:
        if rules.payment_choices(game):
            game.requests[:] = [r for r in game.requests if r["from"] in alive]
        game.resolution = None
        return grant_priority(game, turn.active)
    if control.seats and not set(control.seats) & alive:
        if control.kind == "priority":
            return pass_priority(game, control.seats[0])
        if control.kind == "request":
            request = next(r for r in game.requests if r["id"] == control.detail["request"])
            if request["waiting"]:
                game.control = Control("request", [request["waiting"][0]], control.detail)
            else:
                _answered(game, request)
            return
        if control.kind == "turn_action":
            return turn_action_done(game)
        grant_priority(game, turn.active)
