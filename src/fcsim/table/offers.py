"""What has triggered: matched, and queued for its controller or put on the stack by the table.

A triggered ability reaches a player in one of two ways. Where its whole effect is the table's to carry out (a
trusted script, the rad counters of rule 728.1, a suspended card's time counter of rule 702.62a), the table puts it
on the stack itself and resolves it with nobody woken (`_stack_script`). Otherwise it waits (`Game.wait_for_trigger`)
for its controller to put it on the stack or decline it before anyone gets priority.

Three things set a trigger off: a step beginning (`at_step`: the ledger's step triggers and delayed triggers, and
the two the rules give no permanent), something the table saw happen (`collect`: the ledger's event triggers as
patterns over facts, see `triggers`), and a permanent leaving with a trigger of its own still to be matched (`last`).
"""

from __future__ import annotations

import re

from . import mana, mutations, rules, scripts, told, triggers
from .model import NAMELESS, Game, Obj, StackItem, Waiting


# Match the whole trigger. Additional conditions or instructions need the controller to resolve it.
_CAST_DRAW = re.compile(r"Whenever (an opponent|a player) casts an? (?:(non)?(creature|artifact|enchantment|instant|sorcery) )?spell, "
                       rf"(you may )?draw (a card|two cards|three cards) unless that player pays ({mana.FIXED_COST})\.", re.I)


def _draw_unless_paid(game: Game, hook: dict, fact: dict) -> dict | None:
    if fact["event"] != "cast" or not rules.payment_choices(game):
        return None
    match = _CAST_DRAW.fullmatch(hook.get("text", "").strip())
    if not match:
        return None
    who, non, kind, optional, cards, cost = match.groups()
    if who.lower() == "an opponent" and hook["controller"] == fact["controller"]:
        return None
    if kind:
        types = fact.get("type_line", "").lower().split(" — ")[0].split()
        if not types or (kind.lower() in types) == bool(non):
            return None
    return {"cost": cost.upper(), "draw": {"a card": 1, "two cards": 2, "three cards": 3}[cards.lower()], "optional": bool(optional)}


_PAYMENT_EVENT = re.compile(r"Whenever (an opponent|a player) (draws a card|casts a spell), (.+)", re.I)
_MAY_PAY = re.compile(rf"that player may pay ({mana.FIXED_COST})\. If (?:the player|that player|they) (?:doesn't|don't), ([^.]+)\.", re.I)
_UNLESS = re.compile(rf"([^.]+) unless that player pays ({mana.FIXED_COST})\.", re.I)


def _payment_trigger(game: Game, hook: dict, fact: dict) -> dict | None:
    if draw := _draw_unless_paid(game, hook, fact):
        return draw
    if not rules.trigger_payments(game):
        return None
    match = _PAYMENT_EVENT.fullmatch(hook.get("text", "").strip().replace("’", "'"))
    if not match or (match[1].lower() == "an opponent" and hook["controller"] == fact["controller"]):
        return None
    event = "cast" if match[2].lower() == "casts a spell" else "moved"
    if fact["event"] != event or (event == "moved" and not (fact.get("from") == "library" and fact.get("to") == "hand" and fact.get("nth"))):
        return None
    if paid := _MAY_PAY.fullmatch(match[3]):
        cost, effect = paid.groups()
    elif unless := _UNLESS.fullmatch(match[3]):
        effect, cost = unless.groups()
        if re.search(r"[,;:]|\b(?:then|and|unless|if)\b", effect, re.I):
            return None  # the payment may govern only the last part of a compound instruction
    else:
        return None
    # Targets and modes must be selected as the ability goes on the stack.
    if re.search(r"\b(?:target|choose)\b", effect, re.I):
        return None
    tax = {"cost": cost.upper(), "effect": effect + "."}
    token = re.fullmatch(r"(?:you create|create) an? (\w+) token", effect, re.I)
    if token and (name := token[1].capitalize()) in told.PREDEFINED:
        tax["operation"] = {"op": "create_token", "token": {"name": name, "types": f"Artifact — {name}"}}
    return tax


def at_step(game: Game, step: str) -> None:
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
                and entry.get("whose", "each") in ("each", game.turn.active) and not _below_its_level(game, entry):
            if rules.scripts_resolve(game) and entry.get("scripted") and entry.get("script"):
                _stack_script(game, entry, f"the {step} step began")
                continue
            game.wait_for_trigger(entry["controller"], entry.get("text", ""), entry.get("source"))


def _below_its_level(game: Game, hook: dict) -> bool:
    """Whether a hook's text is an ability its permanent has only at a level it has not reached, as the table counts
    (`told.unreached`): the ability does not exist yet, and nothing is offered. The hook library holds hooks written
    before a level's abilities were read as the level's, with no condition in them at all."""
    source = game.objects.get(hook.get("source")) if rules.levels_hold_triggers(game) else None
    gap = told.unreached(source, getattr(game, "_lookup", None), str(hook.get("text", ""))) if source is not None else None
    return gap is not None and gap["sure"]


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


def collect(game: Game) -> None:
    """Match what has happened against the ledger's event triggers and queue each match for its
    controller. The table cannot read a card, but it can tell that "a Dragon entered under seat 2"
    fits the pattern the auditor wrote down for Ganax (see `triggers`). A loose match is fine: the
    controller declines a trigger that does not really apply, and the auditor checks."""
    facts, game.facts = game.facts, []
    if rules.suspend_ticks(game):
        _last_counters(game, facts)
    _match(game, facts, game.ledger)


def last(game: Game) -> None:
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
            if not (on.get("event") or on.get("any_of")) or _below_its_level(game, hook):
                continue
            cause = triggers.because(game, fact)
            if tax := _payment_trigger(game, hook, fact):
                _stack_script(game, hook, cause, fact, unless_paid=tax)
                continue
            if rules.scripts_resolve(game) and hook.get("scripted") and hook.get("script") and not (rules.trigger_payments(game) and scripts.payer_choice(hook.get("text", ""))):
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


def about(game: Game, fact: dict | None) -> dict:
    """What a script's "it", "that_player" and "that_many" stand for, from the fact that set the trigger off."""
    it = game.objects.get((fact or {}).get("id"))
    player = (fact or {}).get("to_player") if (fact or {}).get("to_player") is not None else (fact or {}).get("controller")
    return {"it": it.uid if it else None, "player": player, "amount": abs(int((fact or {}).get("amount") or (fact or {}).get("delta") or 0))}


def _stack_script(game: Game, entry: dict, cause: str, fact: dict | None = None, *, unless_paid: dict | None = None) -> None:
    """A trigger whose effect the table carries out itself goes straight on the stack: nobody has to be
    woken to put it there, and nobody to resolve it. It can still be responded to."""
    source = game.objects.get(entry.get("source"))
    card = source or mutations.successor(game, entry.get("source"))  # a permanent that has just left is still that card, wherever it went
    bound = dict(entry.get("bound") or {"self": card.uid if card else None, **about(game, fact)})
    if rules.recognize_stacked_triggers(game) and entry.get("source") is not None:
        bound["trigger_cause"] = cause
    if unless_paid:
        bound.update(player=fact["controller"], unless_paid=unless_paid)
    if source is None:  # a delayed trigger belongs to no permanent, but the card it came from is still somewhere ("return Norin the Wary")
        source = next((o for o in game.objects.values() if bound.get("self") is not None and o.uid == bound["self"]), None)
    game.stack.append(StackItem(id=game.new_id(), kind="triggered", controller=entry["controller"], source=entry.get("source"),
                                source_name=source.name if source is not None and source.public else NAMELESS,
                                text=str(entry.get("text", "")), script=None if unless_paid else list(entry["script"]), bound=bound))
    game.turn.passed = []
    game.announcements.append(f"The table puts {game.seats[entry['controller']].name}'s trigger on the stack: {entry.get('text', '')} (because {cause})")


def _same_ability(printed: str, reported: str) -> bool:
    """A report can quote just the applicable condition of a compound trigger, then note what happened in parentheses."""
    def wording(text: str) -> str:
        return re.sub(r"\. \([^()]*\)\.?$", "", " ".join(text.casefold().split())).rstrip(".")

    ability, report = wording(printed), wording(reported)
    if ability == report:
        return bool(report)
    conditions, comma, effect = ability.partition(", ")
    return bool(comma) and any(report == condition + comma + effect
                               for condition in re.split(r" (?:and|or) (?=whenever |when |at )", conditions))


def reported(game: Game, seat: int, source: Obj, text: str) -> Waiting | str | None:
    """Return the outstanding occurrence, or tell the reporter what the table already stacked. Each occurrence keeps its own stack item."""
    waiting = [t for t in game.pending_triggers if t["seat"] == seat and t.get("source") == source.id and _same_ability(t["text"].split(" (because ")[0], text)]
    if waiting:
        return waiting[0] if len(waiting) == 1 else None  # the normal pending-handle check disambiguates several
    stacked = [i for i in game.stack if i.controller == seat and i.source == source.id and "trigger_cause" in i.bound and _same_ability(i.text, text)]
    if len(stacked) == 1:
        item = stacked[0]
        return f"{item.source_name}'s ability is already on the stack because {item.bound['trigger_cause']}."
    if stacked:
        return f"{len(stacked)} instances of {stacked[0].source_name}'s ability are already on the stack."
    return None


def _describe(waiting: dict, hook: dict) -> None:
    causes, count = waiting["causes"], waiting["count"]
    shown = "; ".join(causes[:3]) + (f"; and {count - 3} more" if count > 3 else "")
    waiting["text"] = f"{hook.get('text', '')} (because {shown})" + (f" [triggered {count} times]" if count > 1 else "")
