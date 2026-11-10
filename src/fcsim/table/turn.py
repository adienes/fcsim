"""The turn skeleton: whose turn, which step, who holds the pen, when the stack resolves.

Nothing here knows a card. Where a step depends on cards (a replaced draw, an upkeep
trigger), a hook in the ledger says so and the step is handed to a seat instead.
"""

from __future__ import annotations

from . import ledger, mana, mutations, rules, state_based, told, triggers
from .model import STEPS, Control, Dice, Game, Obj, Request, Resolution, Resume, StackItem, TableError, resume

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


def _next_turn(game: Game) -> None:
    turn = game.turn
    if turn.extra_turns:
        return begin_turn(game, turn.extra_turns.pop())  # the most recently created extra turn is first
    order = game.turn_order_from(turn.active + 1)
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


def open_correction(game: Game, seat: int, finding: str) -> None:
    """At a checkpoint, hand the pen to the seat an auditor finding is about, to put it right."""
    if game.control.kind != "audit":
        raise TableError("not_waiting", "Corrections are made at an audit checkpoint.")
    game.control = Control.correction(seat, finding, game.control.detail["resume"])


def correction_done(game: Game) -> None:
    game.control = Control.audit(game.control.detail["resume"])


def contest(game: Game, seat: int, objection: str) -> None:
    """The seat asked to correct the table says the auditor is wrong. Nobody holds the pen until the judge rules."""
    detail = game.control.detail
    if detail.get("final"):
        raise TableError("ruling_final", "The judge has already ruled on this, and the ruling is final. Make the correction and call finish_step.")
    game.control = Control.dispute(seat, detail["finding"], objection, detail["resume"])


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
        game.control = Control.correction(detail["seat"], finding, detail["resume"], final=True)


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
            _queue_step_triggers(game, step)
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
        _queue_step_triggers(game, step)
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


def _queue_step_triggers(game: Game, step: str) -> None:
    active = game.seats[game.turn.active]
    rad = sum(n for kind, n in active.counters.items() if kind.lower().startswith("rad"))
    if rules.rad_trigger(game) and step == "main1" and rad > 0 and active.status == "alive":
        # Rule 728.1: an ability with no source, so no permanent's hook can carry it. In the fourth pod a
        # player remembered it late and put it on the stack by hand.
        text = (f"Rad counters (rule 728.1): mill {rad} card(s), one for each of your rad counters; for each nonland card milled this way, "
                "lose 1 life and remove one rad counter.")
        if rules.rad_by_table(game) and all(game.objects[i].type_line for i in active.library):
            # Nobody chooses anything in it, and once The Wise Mothman is out it comes up on nearly every turn: in the 72nd game 19 of
            # 30 wakes for triggers had rad counters in them, 18 minutes of the pilots' 50. The table knows which cards are lands.
            _stack_script(game, {"controller": active.index, "source": None, "text": text, "script": [{"op": "rad"}]},
                          "their first main phase began")
        else:
            game.wait_for_trigger(active.index, text)
    if rules.suspend_ticks(game) and step == "upkeep" and active.status == "alive":
        _tick_suspended(game)
    due = [e for e in game.ledger if e.get("kind") == "delayed" and e.get("step") == step and e.get("whose", "any") in ("any", game.turn.active)]
    for entry in due:  # once: a delayed trigger is used up by the step it waited for
        game.ledger.remove(entry)
        if rules.scripts_resolve(game) and entry.get("script") and game.seats[entry["controller"]].status == "alive":
            _stack_script(game, entry, f"the {step} step began")
        elif game.seats[entry["controller"]].status == "alive":
            game.wait_for_trigger(entry["controller"], entry.get("text", ""), **({"about": dict(entry["bound"])} if entry.get("bound") else {}))
    for entry in game.ledger:
        if entry.get("kind") == "step_trigger" and entry.get("step") == step \
                and entry.get("whose", "each") in ("each", game.turn.active):
            if rules.scripts_resolve(game) and entry.get("scripted") and entry.get("script"):
                _stack_script(game, entry, f"the {step} step began")
                continue
            game.wait_for_trigger(entry["controller"], entry.get("text", ""), entry.get("source"))


def time_counters(obj: Obj) -> int:
    return sum(n for kind, n in obj.counters.items() if kind.lower().startswith("time"))


def has_suspend(game: Game, obj: Obj) -> bool:
    """Whether the card data says this card has suspend, the one part of rule 702.62b a table cannot count: a card is
    suspended if it is in exile, has suspend and has a time counter on it. A card an effect gave suspend to ("it gains
    suspend") is not known to have it."""
    return bool(told.keywords(told.known(obj, getattr(game, "_lookup", None)), ("suspend",)))


def _tick_suspended(game: Game) -> None:
    """Rule 702.62a, its second ability: "At the beginning of your upkeep, if this card is suspended, remove a time
    counter from it." It is no permanent's, so no hook can carry it, and it depends on no card's text: the table puts
    it on the stack for each suspended card of the player whose upkeep it is and resolves it itself, as it does the
    rad counter trigger. In game 0023 it was missed in four upkeeps of four, and the pilot suite's scenario for it was
    failed in both of its runs.

    A card in exile with time counters that the card data does not show to have suspend is one an effect may have
    suspended: that trigger is offered to its owner, who knows."""
    owner = game.seats[game.turn.active]
    for obj in (game.objects[i] for i in owner.exile):
        left = time_counters(obj)
        name = obj.name if obj.public else "a card in exile"
        if left and has_suspend(game, obj) and not obj.face_down:
            _stack_script(game, {"controller": owner.index, "source": None, "bound": {"self": obj.uid}, "script": [{"op": "tick"}],
                                 "text": f"Suspend (rule 702.62a): remove a time counter from {name}, which has {left}."}, "their upkeep began")
        elif left:
            game.wait_for_trigger(owner.index, f"{name} is in exile with {left} time counter(s), and the table does not know it to have suspend. If an effect gave it suspend "
                                               "(rule 702.62b), put this on the stack and take a time counter off it as it resolves; if not, decline it.", about={"self": obj.uid})


def _last_counters(game: Game, facts: list[dict]) -> None:
    """Rule 702.62a, the third ability of suspend: "When the last time counter is removed from this card, if it's
    exiled, you may play it without paying its mana cost if able." The table sees the counter come off, whoever takes
    it; the cast is the card's owner's, so the trigger waits for them with what to do in its words."""
    for fact in facts:
        obj = game.objects.get(fact.get("id")) if fact.get("event") == "counters" and str(fact.get("kind", "")).lower().startswith("time") and int(fact.get("delta") or 0) < 0 else None
        if obj is None or obj.zone != "exile" or time_counters(obj) or game.seats[obj.owner].status != "alive":
            continue
        known = has_suspend(game, obj) and not obj.face_down
        name = obj.name if obj.public else "a card in exile"
        game.wait_for_trigger(obj.owner, f"Suspend (rule 702.62a): the last time counter came off {name}" + ("" if known else ", if it has suspend, which the table does not know")
                              + ". You may cast it now without paying its mana cost: put this trigger on the stack, and as it resolves call `cast` for the card with \"because\": "
                              "\"suspend\" and a payment whose `note` says its mana cost is not paid. A creature cast this way has haste. If you do not cast it, decline the "
                              "trigger: the card stays in exile.", about={"self": obj.uid})


def collect_triggers(game: Game) -> None:
    """Match what has happened against the ledger's event triggers and queue each match for its
    controller. The table cannot read a card, but it can tell that "a Dragon entered under seat 2"
    fits the pattern the auditor wrote down for Ganax (see `triggers`). A loose match is fine: the
    controller declines a trigger that does not really apply, and the auditor checks."""
    facts, game.facts = game.facts, []
    if rules.suspend_ticks(game):
        _last_counters(game, facts)
    _match(game, facts, game.ledger)


def last_triggers(game: Game) -> None:
    """The triggers of permanents that have just left, matched before their hooks are dropped from the ledger.

    A hook lasts as long as its permanent, and triggers are collected when somebody is next to receive priority. A
    creature sacrificed in the middle of a resolution was gone by then, hooks and all, and "when this dies" was never
    offered; the same death in combat, collected in the same breath, was. A permanent that leaves sees what happened
    up to its leaving and whatever left with it (rule 603.10a), and nothing after."""
    for hook in [h for h in game.ledger if h.get("kind") == "event_trigger" and h.get("source") is not None and h["source"] not in game.objects]:
        left = next((i for i, f in enumerate(game.facts) if f.get("old_id") == hook["source"] and f.get("from") == "battlefield"), None)
        if left is not None:
            _match(game, game.facts[:left + 1] + [f for f in game.facts[left + 1:] if f.get("from") == "battlefield"], [hook])


def _match(game: Game, facts: list[dict], hooks: list[dict]) -> None:
    fired: set[int] = set()  # hooks that have triggered in this batch
    grouped: dict[int, dict] = {}
    for fact in facts:
        if "attachments" not in fact:  # a move records them itself, since it lets go of them
            fact["attachments"] = [o.id for o in game.objects.values() if o.attached_to is not None and o.attached_to == fact.get("id")]
        for hook in hooks:
            on = hook.get("on") or {}
            if hook.get("kind") != "event_trigger" or not triggers.matches(on, fact, hook, alternatives_alone=rules.alternatives_alone(game),
                                                                           exceptions=rules.patterns_know_when(game), nowhere=rules.created_from_nowhere(game)):
                continue
            if not (on.get("event") or on.get("any_of")):
                continue
            cause = triggers.because(game, fact)
            if rules.scripts_resolve(game) and hook.get("scripted") and hook.get("script"):
                _stack_script(game, hook, cause, fact)
                continue
            if on.get("once") or rules.triggers_grouped(game):
                if id(hook) in fired:
                    # The same ability triggering again for something that happened together: one waiting item with a
                    # count, not an item each. Ten attackers made Norin the Wary's controller decline thirty offers.
                    if not on.get("once"):
                        grouped[id(hook)].pop("about", None)  # about several things at once: no one "that player"
                        grouped[id(hook)]["count"] += 1
                        grouped[id(hook)]["causes"].append(cause)
                        _describe(grouped[id(hook)], hook)
                    continue
                fired.add(id(hook))
            # What its text excepts, the pattern excepted: said with the offer, so that nobody is told the table did not check it.
            excepted = rules.patterns_know_when(game) and any("except" in p for p in (on, *(a for a in on.get("any_of") or [] if isinstance(a, dict))))
            waiting = game.wait_for_trigger(hook["controller"], "", hook.get("source"), count=1, causes=[cause],
                                            about=about(game, fact),  # for a script its controller may give: "that player mills that many"
                                            **({"excepted": True} if excepted else {}))
            _describe(waiting, hook)
            grouped[id(hook)] = waiting


def _state_based_actions(game: Game) -> None:
    """Rule 704.3: whenever a player would receive priority, the state-based actions the table applies itself
    (`state_based`), and then the triggers of everything that has happened since priority was last given."""
    if rules.table_applies_losses(game) and not game.gated:
        state_based.remove_losers(game)
    if rules.sure_deaths(game):
        state_based.bury(game)
    if rules.commander_goes_home(game):
        state_based.commanders_home(game)
    collect_triggers(game)


def about(game: Game, fact: dict | None) -> dict:
    """What a script's "it", "that_player" and "that_many" stand for, from the fact that set the trigger off."""
    it = game.objects.get((fact or {}).get("id"))
    player = (fact or {}).get("to_player") if (fact or {}).get("to_player") is not None else (fact or {}).get("controller")
    return {"it": it.uid if it else None, "player": player, "amount": abs(int((fact or {}).get("amount") or (fact or {}).get("delta") or 0))}


def _stack_script(game: Game, entry: dict, cause: str, fact: dict | None = None) -> None:
    """A trigger whose effect the table carries out itself goes straight on the stack: nobody has to be
    woken to put it there, and nobody to resolve it. It can still be responded to."""
    source = game.objects.get(entry.get("source"))
    card = source or mutations.successor(game, entry.get("source"))  # a permanent that has just left is still that card, wherever it went
    bound = dict(entry.get("bound") or {"self": card.uid if card else None, **about(game, fact)})
    if source is None:  # a delayed trigger belongs to no permanent, but the card it came from is still somewhere ("return Norin the Wary")
        source = next((o for o in game.objects.values() if bound.get("self") is not None and o.uid == bound["self"]), None)
    game.stack.append(StackItem(id=game.new_id(), kind="triggered", controller=entry["controller"], source=entry.get("source"),
                                source_name=source.name if source is not None and source.public else "a triggered ability",
                                text=str(entry.get("text", "")), script=list(entry["script"]), bound=bound))
    game.turn.passed = []
    game.announcements.append(f"The table puts {game.seats[entry['controller']].name}'s trigger on the stack: {entry.get('text', '')} (because {cause})")


def _describe(waiting: dict, hook: dict) -> None:
    causes, count = waiting["causes"], waiting["count"]
    shown = "; ".join(causes[:3]) + (f"; and {count - 3} more" if count > 3 else "")
    waiting["text"] = f"{hook.get('text', '')} (because {shown})" + (f" [triggered {count} times]" if count > 1 else "")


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
            game.control = Control.triggers(candidate, then=seat)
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
            if not any(t["seat"] == trigger["seat"] for t in game.pending_triggers):
                grant_priority(game, game.control.detail["then"])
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


def finish_resolution(game: Game, card_to: str = "graveyard", enters: dict | None = None) -> None:
    item: StackItem = game.resolution["item"]
    obj = game.objects.get(item.obj) if item.obj is not None else None
    if obj is not None and obj.zone == "stack":
        mutations.move(game, obj, card_to, controller=item.controller, enters=enters, face_down=_stays_face_down(game, item, card_to))
    game.resolution = None
    game.requests[:] = [r for r in game.requests if r["status"] == "pending"]
    grant_priority(game, game.turn.active)


def request_choice(game: Game, requester: int, seats: list[int], prompt: str, options: list | None) -> Request:
    order = [s for s in game.turn_order_from(game.turn.active) if s in seats]
    if not order:
        raise TableError("bad_request", "Name at least one living seat to ask.")
    request = game.ask(requester, order, prompt, options)
    if game.resolution:
        game.resolution["status"] = "suspended"
    game.control = Control.request(order[0], request["id"])
    return request


def answer(game: Game, seat: int, request_id: int, value) -> None:
    request = next((r for r in game.requests if r["id"] == request_id and r["status"] == "pending"), None)
    if request is None or not request["waiting"] or request["waiting"][0] != seat:
        raise TableError("no_such_request", "No question is waiting for your answer with that id.")
    if request["options"] and value not in request["options"]:
        raise TableError("bad_answer", f"Answer with one of: {request['options']}.")
    request["answers"][str(seat)] = value
    request["waiting"].pop(0)
    request["waiting"][:] = [s for s in request["waiting"] if game.seats[s].status == "alive"]
    if request["waiting"]:
        game.control = Control.request(request["waiting"][0], request_id)
        return
    if game.resolution:
        game.resolution["status"] = "open"
    _answered(game, request)


def _answered(game: Game, request: dict) -> None:
    """Everyone asked has answered, or left: the pen goes back to where the question was asked from."""
    request["status"] = "answered"
    game.control = Control(**request.pop("return_to"))
    if game.control.kind == "turn_action" and game.control.detail.pop("done", False):
        turn_action_done(game)  # the action the question was part of was complete but for the answer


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
        _queue_step_triggers(game, step)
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
