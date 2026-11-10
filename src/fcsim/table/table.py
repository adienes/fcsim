"""The table: one game's state, the calls seats may make on it, and an append-only event log.

Every accepted call is applied to a copy of the state and swapped in whole, so a rejected
call changes nothing. Events store calls with handles already resolved, plus every random
outcome, so replaying the log rebuilds the same game.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Iterator

from . import combat, ledger, mana, mechanics, mutations, ops, payment, rules, scripts, state_based, triggers, turn
from .model import MECHANICS, PUBLIC_ZONES, STEPS, Control, Dice, Game, Obj, Seat, StackItem, TableError, refuse, resume
from .views import Handles, obj_view, view

_OBJECT_KEYS = frozenset({"card", "source", "obj", "objs", "attacker", "blocker", "attached_to", "copy_of",
                          "commander", "host", "bottom", "tap", "sacrifice", "discard"})
_OTHER_KEYS = {"item": "s", "pending": "t", "request": "q"}
_RENAMED = {"object": "obj", "stack_item": "item"}
# The arguments that are a list or an object, wherever they appear: (what it is, what each item in it is, how to say so).
# A payment written as "tap my lands" or a `from` written as "library" used to surface as a bare internal error.
_WORDS = {"payment": ("auto",)}  # a word an argument may be in place of its shape
_MUTATIONS = (list, dict, 'a list of mutations, each an object like {"op": "tap", "objs": ["c1"]}')
_HANDLES = (list, (str, int), 'a list of handles, like ["c1", "c2"]')
_SHAPES = {
    "payment": (dict, None, 'an object like {"tap": ["c1", "c2"], "pool": "RR", "sacrifice": ["c3"], "note": "what else pays or changes the cost"}, or "auto" for the '
                            'table to choose what to tap'),
    "payment.tap": _HANDLES, "payment.sacrifice": _HANDLES, "payment.discard": _HANDLES, "objs": _HANDLES, "bottom": _HANDLES,
    "mutations": _MUTATIONS, "then": _MUTATIONS,
    "attacks": (list, dict, 'a list like [{"attacker": "c1", "target": {"seat": 1}}]'),
    "blocks": (list, dict, 'a list like [{"blocker": "c1", "attacker": "c2"}]'),
    "assignments": (list, dict, 'a list like [{"source": "c1", "target": {"seat": 1}, "amount": 2}]'),
    "targets": (list, dict, 'a list like [{"seat": 1}], [{"object": "c1"}] or [{"stack_item": "s1"}]'),
    "target": (dict, None, 'an object: {"seat": 1} for a player or {"object": "c1"} for a permanent'),
    "from": (dict, None, 'a place in a hidden zone, like {"seat": 0, "zone": "library", "position": "top", "count": 1}'),
    "enters": (dict, None, 'an object like {"tapped": true, "counters": {"+1/+1": 1}}'),
    "token": (dict, None, 'an object like {"name": "Soldier", "types": "Creature — Soldier", "power": "1", "toughness": "1"}'),
    "seats": (list, int, "a list of seat numbers, like [0, 2]"), "viewers": (list, int, "a list of seat numbers, like [0, 2]"),
}
# Which kinds of control let a seat call which tools. Tools not listed need no pen.
_ALLOWED = {
    "mulligan": ("setup",), "keep": ("setup",),
    "pass_priority": ("priority",), "play_land": ("priority",), "cast": ("priority", "resolution"),
    # A seat that is being asked a question may `act` too, on what is its own (`ops.apply_batch`, `own_only`): the card it
    # says it discards and the life it says it pays are its own to give, and whoever asked cannot name a card in a hand it cannot see.
    "activate": ("priority", "resolution", "held_step"), "act": ("priority", "held_step", "turn_action", "correction", "request"),
    "add_trigger": ("priority", "triggers"), "skip_trigger": ("triggers",),
    "resolve": ("resolution",), "finish_resolution": ("resolution",),
    "answer": ("request",), "finish_step": ("held_step", "turn_action", "correction"),
    "declare_attackers": ("turn_action",), "declare_blockers": ("turn_action",), "combat_damage": ("turn_action",),
    "contest": ("correction",),
}
PAYABILITY = ("payable", "mana_alone", "extra_cost", "colours", "short")  # how a card held stands to being paid for, the best first (`Table.payability`)
_ACTIONS = ("declare_attackers", "declare_blockers", "combat_damage")  # each is the one tool that completes the turn action of its name
_DISPUTES = 3  # contests and disputes a seat may lose before it may raise no more
_READ_ONLY = frozenset({"get_view", "get_log"})
# What the host, the auditor and the judge do to a table, each through a method of its own: never a seat's to call.
_HOSTS = frozenset({"release", "checkpoint", "mechanics", "computed", "queue_trigger", "open_correction", "rule", "answer_dispute", "hooks"})
# What a seat may still do once its wake has ended: nothing here touches the game.
_AFTER_WAKE = frozenset({"write_notes", "set_response_policy", "get_view", "get_log"})
# Calls that change nothing an auditor could judge. Every other seat call marks the table as unaudited.
_NOT_AUDITABLE = frozenset({"pass_priority", "say", "write_notes", "mulligan", "keep", "concede", "answer", "finish_step",
                            "set_response_policy", "contest"})


class Table:
    def __init__(self, seats: list[dict], *, seed: int | None = None, first: int | None = None, gated: bool | str = False,
                 card_lookup: Callable[[str], dict | None] | None = None, on_event: Callable[[dict], None] | None = None,
                 mechanics: int | None = None, _setup_random: list | None = None):
        """`seats` is a list of {name, commanders: [card names], library: [card names]}.

        With `gated`, the table stops at an audit checkpoint whenever something auditable has
        happened and the pen would move on or a mechanical step would run; the driver calls
        `release` when it is satisfied. With `gated="turn"` it stops only between turns, which is all a
        driver that audits whole turns needs: every other stop is journalled and released for nothing. `on_event` receives each event as it is committed, so a
        journal on disk never lags the game."""
        self.config = {"seats": copy.deepcopy(seats), "seed": seed, "first": first, "gated": gated,
                       "mechanics": MECHANICS if mechanics is None else mechanics}
        self.card_lookup, self.gated, self.on_event = card_lookup, gated, on_event
        self.dice = Dice(seed)
        self.events: list[dict] = []
        self.rev = 0
        self.notes = {index: "" for index in range(len(seats))}
        self.handles: dict[int | None, Handles] = {viewer: Handles() for viewer in (None, *range(len(seats)))}
        self._wakes: dict[str, dict] = {}
        self._replaying = False  # a journal holds calls that were accepted: checks added since must not refuse them
        game = Game(seats=[Seat(index, seat["name"]) for index, seat in enumerate(seats)], gated=gated, mechanics=self.config["mechanics"])
        for index, seat in enumerate(seats):
            for zone, names, commander in (("command", seat.get("commanders", []), True),
                                           ("library", seat.get("library", []), False)):
                for name in names:
                    obj = Obj(id=game.new_id(), uid=0, owner=index, controller=index, zone=zone, name=name,
                              is_commander=commander, public=commander,
                              type_line=str(((card_lookup(name) if card_lookup else None) or {}).get("type_line", "")))
                    obj.uid = obj.id
                    game.objects[obj.id] = obj
                    getattr(game.seats[index], zone).append(obj.id)
        game._lookup = card_lookup  # not a field: what the table was told about cards, for the rules it applies itself
        self.game = game
        self._commit(None, "setup", {}, lambda g: turn.start_game(g, self.dice, first), _setup_random)

    # ---- the call contract -------------------------------------------------------------------

    def open_wake(self, seat: int, kind: str = "priority") -> str:
        token = f"w{len(self._wakes) + 1}"
        self._wakes[token] = {"seat": seat, "kind": kind, "alive": True, "calls": {}}
        return token

    def close_wake(self, token: str) -> None:
        if token in self._wakes:
            self._wakes[token]["alive"] = False

    def call(self, token: str, call_id: str, tool: str, args: dict | None = None) -> dict:
        """A call made inside a wake. A dead wake cannot act, and a call repeated whole (the same id, tool and
        arguments: a retry) returns the first result instead of acting twice. An id used again for a different
        call is a different call: on the id alone, it was answered with the earlier call's result and never made."""
        wake = self._wakes.get(token)
        if wake is not None and not wake["alive"] and tool in _AFTER_WAKE:
            return self.act(wake["seat"], tool, args)  # a player's last act is often to save its notes
        if wake is None or not wake["alive"]:
            return TableError("stale_wake", "This wake has ended or the table was corrected under it. "
                                            "Stop; you will be woken again if you are needed.").to_dict()
        key = json.dumps([call_id, tool, args], sort_keys=True, default=str)
        if key not in wake["calls"]:
            wake["calls"][key] = self.act(wake["seat"], tool, args)
        return wake["calls"][key]

    def expected(self) -> list[tuple[int, str]]:
        """The seats the table is waiting for, and the kind of wake each needs."""
        control = self.game.control
        kind = control.waits_for
        return [(seat, "mulligan" if kind == "setup" else kind) for seat in control.seats]

    # ---- seat calls --------------------------------------------------------------------------

    def act(self, seat: int, tool: str, args: dict | None = None) -> dict:
        """One call from a seat. Returns a result, or {"error": {code, message}}; never raises for
        anything an agent can get wrong."""
        try:
            self._may_call(self.game, seat, tool, pen=False)  # the pen is asked for on the copy the call is made on
            args = dict(args or {})
            if tool in _READ_ONLY:
                return getattr(self, f"_{tool}")(seat, args)
            self._followed: dict[str, str] = {}
            result = self._execute(seat, tool, self._resolve(seat, args))
            # A handle that had died was taken for the card it named: said, so that the caller uses the new one from here on.
            return result | ({"renamed": self._followed} if self._followed else {})
        except TableError as error:
            return error.to_dict()
        except (KeyError, TypeError, ValueError, IndexError, AttributeError) as error:
            missing = isinstance(error, KeyError) and error.args and isinstance(error.args[0], str)
            what = f"it needs `{error.args[0]}`, which is missing" if missing else \
                "one of them is not the kind of value the tool takes" + (f" ({error})" if type(error) is ValueError else "")
            return TableError("bad_arguments", f"The table could not read the arguments to `{tool}`: {what}. Nothing was done. "
                                               "Check the tool description for the shape of each argument.").to_dict()

    def refusal(self, seat: int, tool: str) -> dict | None:
        """Why `seat` may not call `tool` now, as the error such a call would get ({"code", "message"}), or None if it
        may: there is such a seat, it is still in the game, the tool is one a seat has, and the pen is held for it. It
        asks who may call what, and nothing about a call's arguments, which can still be refused. Nothing is changed."""
        try:
            self._may_call(self.game, seat, tool)
        except TableError as error:
            return error.to_dict()["error"]
        return None

    def _may_call(self, game: Game, seat: int, tool: str, *, pen: bool = True) -> None:
        """Raise the refusal a call of `tool` by `seat` meets before its arguments are read; with `pen`, the pen's too."""
        if not isinstance(seat, int) or isinstance(seat, bool) or not 0 <= seat < len(game.seats):
            raise TableError("bad_seat", "No such seat.")
        if tool in _READ_ONLY:
            return
        if game.seats[seat].status != "alive":
            raise TableError("not_playing", "You are out of this game.")
        if tool in _HOSTS or not hasattr(self, f"_do_{tool}"):
            raise TableError("unknown_tool", f"There is no tool called {tool!r}.")
        if pen:
            self._pen(game, seat, tool)

    def view(self, viewer: int | None) -> dict:
        result = view(self.game, viewer, self.handles[viewer], self.rev)
        result["warnings"] = self._state_warnings()
        return result

    def _get_view(self, seat: int, args: dict) -> dict:
        return self.view(seat)

    def _get_log(self, seat: int | None, args: dict) -> dict:
        since = int(args.get("since", 0))
        shown: list[dict] = []
        for e in self.events[since:]:
            if not (e["public"] or str(seat) in e["private"] or e["lints"]):
                continue  # an event with nothing for this viewer is not shown, tool name included
            entry = {"n": e["n"], "seat": e["seat"], "tool": e["tool"], "turn": e["turn"], "step": e["step"], "text": e["public"],
                     **({"private": e["private"][str(seat)]} if str(seat) in e["private"] else {}),
                     **({"lints": e["lints"]} if e["lints"] else {})}
            plain = e["tool"] == "pass_priority" and "private" not in entry and "lints" not in entry and len(e["public"]) <= 1
            if plain and shown and shown[-1].get("passes") and shown[-1]["turn"] == e["turn"]:
                # A run of passes is one entry: who passed matters now and then, a line each never does.
                run = shown[-1]
                run["to"], run["passes"] = e["n"], run["passes"] + 1
                name = self._name(e["seat"])
                run["who"] += [] if name in run["who"] else [name]
                run["text"] = [f"{', '.join(run['who'])} passed priority."]
            elif plain:
                shown.append({**entry, "seat": None, "to": e["n"], "passes": 1, "who": [self._name(e["seat"])],
                              "text": [f"{self._name(e['seat'])} passed priority."]})
            else:
                shown.append(entry)
        return {"events": shown, "next": len(self.events)}

    def _resolve(self, seat: int, value, key: str | None = None):
        """Replace the caller's handles with internal ids, refusing anything they cannot point at."""
        if isinstance(value, dict):
            for name, given in value.items():
                kind, each, words = _SHAPES.get(f"{key}.{name}") or _SHAPES.get(name) or (object, None, "")
                if given is not None and given not in _WORDS.get(name, ()) and not (isinstance(given, kind) and (each is None or all(isinstance(item, each) for item in given))):
                    raise TableError("bad_arguments", f"`{name}` must be {words}. You gave {json.dumps(given, default=str)[:80]}. Nothing was done.")
            return {_RENAMED.get(k, k): self._resolve(seat, v, _RENAMED.get(k, k)) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve(seat, v, key) for v in value]
        if value is None or isinstance(value, bool) or (key not in _OBJECT_KEYS and key not in _OTHER_KEYS):
            return value  # `tap: false` on an attacker is a flag; `tap: [handles]` in a payment is a list of cards
        kind = "c" if key in _OBJECT_KEYS else _OTHER_KEYS[key]
        internal = self.handles[seat].resolve(kind, value)
        if internal is None:
            internal = self._other_half(seat, kind, value)
        if internal is None and kind == "c" and isinstance(value, str):
            # A card's name where a handle belongs: players write it again and again. It is taken when it can mean only one thing.
            named = [o for o in self.game.objects.values() if o.addressable_by(seat) and o.face_known_to(seat) and o.name.casefold() == value.casefold()
                     and o.zone != "library"]
            if len(named) == 1:
                return named[0].id
            if named:
                raise TableError("unknown_handle", f"{len(named)} cards you can point at are called {value!r}: "
                                 + ", ".join(f"{self.handles[seat].of('c', o.id)} ({ops.whereabouts(self.game, o)})" for o in named[:8]) + ". Use the handle.")
        if internal is None:
            ability = kind == "c" and any(item.id == self.handles[seat].resolve("s", value) for item in self.game.stack)
            raise TableError("unknown_handle", f"{value!r} is an ability on the stack, which has no card: to take it off the stack use "
                                               f"{{\"op\": \"counter\", \"item\": \"{value}\"}}." if ability else
                             f"{value!r} is not one of your handles for `{key}`. Handles come from get_view and change when a card changes zones.")
        if kind == "c":
            obj = self.game.objects.get(internal)
            if obj is None or not obj.addressable_by(seat):
                moved = mutations.successor(self.game, internal)
                found = moved is not None and moved.addressable_by(seat) and moved.zone != "library"
                if found and seat in (moved.owner, moved.controller) and (moved.zone in PUBLIC_ZONES or moved.owner == seat):
                    # The land just played, tapped by the handle it had in hand: `cast` straight after `play_land` was refused 39
                    # times in twelve games. A seat's own card that went somewhere it can see is still the card it means, and it
                    # learns nothing from being taken to mean it. Another player's card is not followed: that is a target, and
                    # one that left and came back is a new object.
                    self._followed[value] = self.handles[seat].of("c", moved.id)
                    return moved.id
                where = f" It is now {self.handles[seat].of('c', moved.id)}, in {ops.whereabouts(self.game, moved)}." if found \
                    else " Call get_view for current handles."
                raise TableError("gone", f"{value!r} is no longer there: the card changed zones or was shuffled away.{where}")
        return internal

    def _other_half(self, seat: int, kind: str, value) -> int | None:
        """A spell on the stack is two things with a handle each, the stack item and its card, and a player names it by
        either: its card where a stack item is asked for, its stack item where a card is. `move {obj: "s12", to:
        "graveyard"}` for a countered spell was refused three times in one game."""
        other = self.handles[seat].resolve("s" if kind == "c" else "c", value) if kind in ("c", "s") else None
        if other is None:
            return None
        if kind == "c":
            return next((item.obj for item in self.game.stack if item.id == other and item.obj in self.game.objects), None)
        return next((item.id for item in self.game.stack if item.obj == other), None)

    # ---- execution, shared by live calls and replay ------------------------------------------

    def _execute(self, seat: int | None, tool: str, args: dict, recorded: list | None = None) -> dict:
        handler = getattr(self, f"_do_{tool}", None)
        if handler is None:
            raise TableError("unknown_tool", f"There is no tool called {tool!r}.")

        def run(game: Game):
            if seat is not None:
                self._pen(game, seat, tool)
            if self.gated and seat is not None and tool not in _NOT_AUDITABLE:
                game.audit_pending = True
            return handler(game, seat, args)

        return self._commit(seat, tool, args, run, recorded)

    def _pen(self, game: Game, seat: int, tool: str) -> None:
        control = game.control
        if tool in _ALLOWED and (seat not in control.seats or control.kind not in _ALLOWED[tool]):
            holders = ", ".join(game.seats[s].name for s in control.seats) or "nobody"
            raise TableError("not_your_pen", f"`{tool}` is not available to you now. The table is waiting "
                                             f"for {holders} ({control.waits_for}). {self._open_to(game, seat)}")

    @staticmethod
    def _open_to(game: Game, seat: int | None) -> str:
        """What a seat refused the pen can do now: met 46 times in twelve games by players who then tried something else."""
        control, action = game.control, game.control.action
        if seat not in control.seats:
            return "There is nothing for you to do until you are woken again: stop here. (You may still `say` something or write your notes.)"
        fits = [t for t, kinds in _ALLOWED.items() if control.kind in kinds and (t == action or t not in _ACTIONS)
                and (t != "finish_step" or action not in _ACTIONS)]
        return f"What you hold the pen for is {action or control.kind}: use {' or '.join(f'`{t}`' for t in fits)}."

    def _commit(self, seat: int | None, tool: str, args: dict, run: Callable, recorded: list | None = None) -> dict:
        # A live call runs on a copy, so that one refused halfway leaves the table as it was. A replay runs on the game itself:
        # everything in a journal was accepted once, and a replay that fails fails whole. The copy was 98% of a replay's time,
        # nine seconds a game, paid again by every report, rubric and resume that rebuilt the game.
        game = self.game if self._replaying else self.game.copy()
        before = copy.copy(self.game.turn)
        self.dice.begin(recorded)
        triggers.begin(game, self._doing(game, seat, tool))
        try:
            outcome = run(game) or ops.Told()
        except Exception:
            self.dice.rollback()
            raise
        told = outcome if isinstance(outcome, ops.Told) else outcome[0]
        lints = [] if isinstance(outcome, ops.Told) else outcome[1]
        told.public += game.announcements
        game.announcements = []
        for whispered_to, sentence in game.whispers:
            told.secretly([whispered_to], sentence)
        game.whispers = []
        turn.repair_after_elimination(game)
        if rules.last_triggers(game):
            turn.last_triggers(game)
        ledger.forget_gone(game)
        if rules.cards_conserved(game) and not self._replaying and (lost := mutations.misplaced(game)):
            self.dice.rollback()
            raise TableError("lost_card", f"Nothing was done, because it would leave a card where nobody can reach it: {'; '.join(lost[:3])}. "
                                          "Every card is in exactly one zone. To take a spell off the stack use `counter`, which puts its card "
                                          "in its owner's graveyard or wherever `to` says; to finish resolving one, `finish_resolution`.")
        self.game, self.rev = game, self.rev + 1
        saw = triggers.happened(game)
        event = {"n": len(self.events), "rev": self.rev, "seat": seat, "tool": tool, "args": args,
                 "turn": before.number, "step": before.step,  # when the call was made, not where it led
                 "round": self.game.seats[before.active].turns_taken if before.number else 0,
                 "random": list(self.dice.recorded), "public": told.public,
                 "private": {str(s): lines for s, lines in told.private.items()}, "lints": lints,
                 # What the table saw happen in the call, each with what it was the doing of (`triggers.doing`): a reader need not work it out again.
                 **({"facts": saw} if rules.doings_recorded(game) else {})}
        self.events.append(event)
        if self.on_event:
            self.on_event(event)
        control = game.control
        result = {"ok": True, "rev": self.rev, "log": told.public,
                  "pen": {"kind": control.waits_for, "seats": control.seats}}
        if seat is not None:
            shown = [game.objects[i] for i in told.show if i in game.objects and game.objects[i].face_known_to(seat)]
            for key, value in (("private", told.private.get(seat)), ("values", told.values), ("lints", lints),
                               ("shown", [obj_view(game, o, seat, self.handles[seat]) for o in shown])):
                if value:
                    result[key] = value
        return result

    @staticmethod
    def _doing(game: Game, seat: int | None, tool: str) -> dict | None:
        """What a call's doings are the doing of where the table knows more than the call says of itself: the spell or
        ability its player is resolving, a correction after an audit, the setup. None is the call itself."""
        if tool == "setup" or game.control.kind == "setup":
            return {"kind": "setup"}
        if game.control.kind == "correction" and seat is not None:
            return {"kind": "correction", "controller": seat, "finding": str(game.control.detail.get("finding", ""))}
        return triggers.of_item(game.resolution["item"]) if game.resolution and seat is not None else None

    def _state_warnings(self) -> list[str]:
        """Player-level conditions the rules would act on. The table only points them out."""
        warnings = []
        losing = dict(self.pending_losses()) if rules.table_applies_losses(self.game) else {}
        for seat in self.game.seats:
            if seat.status != "alive":
                continue
            if seat.index in losing:
                warnings.append(f"{seat.name} has lost the game ({losing[seat.index]}). The table removes them as soon as the turn so far "
                                "has been checked, and gives them no priority meanwhile: play as if they had gone.")
                continue
            if seat.life <= 0:
                warnings.append(f"{seat.name} is at {seat.life} life and still in the game.")
            if seat.counters.get("poison", 0) >= 10:
                warnings.append(f"{seat.name} has {seat.counters['poison']} poison counters.")
            if seat.drew_from_empty:
                warnings.append(f"{seat.name} tried to draw from an empty library.")
            warnings += [f"{seat.name} has taken {n} commander damage from {source}."
                         for source, n in seat.commander_damage.items() if n >= 21]
        return warnings

    # ---- handlers: each takes the working copy, the seat and resolved arguments --------------

    def _name(self, seat: int) -> str:
        return self.game.seats[seat].name

    def _do_mulligan(self, game: Game, seat: int, args: dict):
        turn.mulligan(game, seat, self.dice)
        told = ops.Told(public=[f"{self._name(seat)} mulligans (number {game.seats[seat].mulligans})."])
        told.show = list(game.seats[seat].hand)
        return told

    def _do_keep(self, game: Game, seat: int, args: dict):
        turn.keep(game, seat, args.get("bottom", []))
        return ops.Told(public=[f"{self._name(seat)} keeps {len(game.seats[seat].hand)} cards."])

    def _do_pass_priority(self, game: Game, seat: int, args: dict):
        until = args.get("until")
        if until is not None and until not in STEPS:
            raise TableError("bad_step", f"`until` names a step: one of {', '.join(STEPS[STEPS.index(game.turn.step) + 1:])}.")
        ahead = until is not None and STEPS.index(until) > STEPS.index(game.turn.step)
        if ahead:
            game.seats[seat].yield_to = {"turn": game.turn.number, "step": until}
        # `until` the step the game is already in, or one behind it, can only mean "pass": it is taken as one, not refused.
        turn.pass_priority(game, seat)
        return ops.Told(public=[f"{self._name(seat)} passes priority" + (f", and will keep passing until the {until} step "
                                "unless something happens." if ahead else ".")])

    def _do_play_land(self, game: Game, seat: int, args: dict):
        obj = mutations.get(game, args["card"])
        lints = []
        if game.turn.land_plays >= 1:
            lints.append(f"This is land number {game.turn.land_plays + 1} this turn.")
        if self._replaying and not self._own_main_phase(game, seat):
            lints.append("A land is normally played in your own main phase with an empty stack.")
        elif not self._own_main_phase(game, seat):
            # The table knows the turn, so this much of rule 305 it can hold: no effect lets a land be
            # played, as a land play, at another time. An effect that puts a land onto the battlefield is a move.
            raise TableError("not_now", "A land can be played only in your own main phase while the stack is empty (rule 305.1). "
                             + (f"It is your {game.turn.step} step: pass priority until \"main1\"." if game.turn.active == seat and not game.stack
                                else "If an effect is putting this land onto the battlefield, move it there as part of resolving that effect."))
        origin, because = ops.whereabouts(game, obj), str(args.get("because", "")).strip()
        if not (obj.owner == seat and obj.zone == "hand") and not because:
            self._refuse("say_why", f"{obj.name} is in {origin}, not in your hand. If an effect lets you play it from there, "
                                    "call play_land again with `because` naming that effect.")
        land = mutations.move(game, obj, "battlefield", controller=seat, enters=args.get("enters"))
        game.turn.land_plays += 1
        turn.acted(game)
        told = ops.Told(public=[f"{self._name(seat)} plays {land.name} from {origin}" + (f" (allowed by: {because})" if because else "") + "."],
                        show=[land.id])
        return told, lints

    @staticmethod
    def _own_main_phase(game: Game, seat: int) -> bool:
        """A main phase of the seat's own turn with the stack empty: when a land is played and a spell that is no instant is cast."""
        return game.turn.active == seat and game.turn.step in ("main1", "main2") and not game.stack

    def land_play_open(self, seat: int) -> bool:
        """Whether `seat` could play a land now as its land play for the turn, as far as the table can tell (rules 305.1
        and 305.2): it has priority in a main phase of its own turn with the stack empty, and has played no land this
        turn. A land play beyond the first is an effect's to allow and its player's to name; the table then takes it."""
        game = self.game
        return self._own_main_phase(game, seat) and game.control.kind == "priority" and seat in game.control.seats and game.turn.land_plays < 1

    def _refuse(self, code: str, message: str) -> None:
        """Refuse a live call for something a replayed journal is let by (`model.refuse`)."""
        refuse(self._replaying, code, message)

    def _do_cast(self, game: Game, seat: int, args: dict):
        """Cast a card: may it be cast from there and now, can what was tapped pay for it, then the payment, and the
        spell on the stack. What the table cannot check (a cost changed, an effect that allows it) the player says in
        `because` or the payment's `note`, which is where the auditor reads it."""
        obj = mutations.get(game, args["card"])
        face_down, because = bool(args.get("face_down")), str(args.get("because", "")).strip()
        name, origin, from_command = obj.name, ops.whereabouts(game, obj), obj.zone == "command"
        info = (self.card_lookup(name) if self.card_lookup else None) if not face_down else None  # a face-down spell is no card the table knows
        self._may_cast(game, seat, obj, info, because, face_down)
        tax = 2 * game.seats[seat].commander_casts.get(name, 0) if from_command else 0
        cost = mana.cost_of(info, tax, x=int(args.get("x") or 0))
        others = self._kept_for(seat, game, cost, info, {obj.id}) if payment.automatic(args) and cost is not None else []
        made = payment.pay(game, seat, args, name=name, cost=cost, card=info, spell=obj, lookup=self.card_lookup,
                           shown=str((info or {}).get("mana_cost") or "") + (f" plus {{{tax}}} commander tax" if tax else ""), replaying=self._replaying, others=others)
        paid = made.words
        lints = self._cast_lints(game, seat, name, info, args, paid, from_command) + made.owed
        if from_command:
            game.seats[seat].commander_casts[name] = game.seats[seat].commander_casts.get(name, 0) + 1
        cast_from = obj.zone
        card = mutations.move(game, obj, "stack", controller=seat, face_down=face_down)
        game.turn.casts[seat] = game.turn.casts.get(seat, 0) + 1
        triggers.saw(game, "cast", name=name, controller=seat, obj=card, token=False, nth=game.turn.casts[seat], **{"from": cast_from})
        item = StackItem(id=game.new_id(), kind="spell", controller=seat,
                         source_name="a face-down spell" if face_down else name, text=str(args.get("text", "")),
                         obj=card.id, targets=args.get("targets", []), x=args.get("x"),
                         modes=args.get("modes", []), payment=paid,
                         auto_permanent=args.get("resolves") == "auto_permanent")
        game.stack.append(item)
        self._targets(game, item)
        turn.acted(game)
        told = ops.Told(public=[f"{self._name(seat)} casts {item.source_name} from {origin}"
                                f"{ops.targets_text(game, item.targets)}" + (f", {paid}" if paid else "")
                                + (f" (allowed by: {because})" if because else "")
                                + self._declared(item, hide_text=face_down) + ".", *made.told])
        return told, lints

    def _may_cast(self, game: Game, seat: int, obj: Obj, info: dict | None, because: str, face_down: bool) -> None:
        """Where the card is cast from and when: the usual place and time need no reason, anything else needs `because`."""
        name, origin = obj.name, ops.whereabouts(game, obj)
        if not (obj.owner == seat and obj.zone in ("hand", "command")) and not because:
            # A slip of a handle, or a real permission (flashback, a card exiled "you may play it", an
            # opponent's card): only the player knows, so it has to say. In the second pod a player cast
            # another player's exiled card by mistake and had to undo it by hand.
            self._refuse("say_why", f"{name} is in {origin}, not in your hand or your command zone. If an effect lets you cast it "
                                    "from there, call cast again with `because` naming that effect.")
        if game.control.kind == "resolution" and not because:
            # Cascade, Etali, Goliath Daydreamer: a spell cast while something resolves (rule 608.2g). The table had no way to
            # say so, and a player moved the card to the stack by hand, where with no spell to go with it, it was in no zone at all.
            raise TableError("say_why", f"You are resolving {game.resolution['item'].source_name}. If that is what has you cast {name} now, "
                                        "call cast again with `because` naming it, and say in the payment's `note` what is or is not paid.")
        if info and info.get("types") and not self._own_main_phase(game, seat) and not because and not face_down \
                and "Instant" not in info["types"] and "Flash" not in info.get("keywords", []):
            # The table is told a card's types, so this much of the timing rules it can ask about. In
            # the second pod a creature was cast in the end of combat step.
            self._refuse("say_why", f"{name} is not an instant and has no flash, and this is not your main phase with an empty stack "
                                    f"(it is the {game.turn.step} step of {game.seats[game.turn.active].name}'s turn"
                                    + (", with something on the stack" if game.stack else "") + "). If an effect lets you cast it "
                                    "now, call cast again with `because` naming that effect.")

    def _cast_lints(self, game: Game, seat: int, name: str, info: dict | None, args: dict, paid: str, from_command: bool) -> list[str]:
        """What the table lets by and marks for the auditor: a cast that paid nothing, too few permanents tapped, commander tax."""
        lints, payment = [], args.get("payment") or {}
        tapped, casts = len(payment.get("tap", [])), game.seats[seat].commander_casts.get(name, 0) if from_command else 0
        owed = mana.parse_cost(info.get("mana_cost") or "", int(args.get("x") or 0)) if info else None
        if not paid and (owed not in (None, (0, [])) or (info and casts)):
            # A cast with no payment at all went through without a word, for the auditor to find or not.
            lints.append(f"{name} costs {info.get('mana_cost') or 'nothing'}" + (" and commander tax" if from_command else "") + ", and this cast paid "
                         "nothing: it has no `payment`. If something pays or waives the cost, the payment's `note` is where to say what.")
        if info and tapped and not payment.get("note") and tapped < info.get("mana_value", 0):
            lints.append(f"{name} has mana value {info['mana_value']:g} and {tapped} permanent(s) were tapped for it.")
        if casts:
            lints.append(f"Commander tax: {name} costs {{{2 * casts}}} more this time.")
        return lints

    @staticmethod
    def _targets(game: Game, item: StackItem) -> None:
        """What a spell or ability just put on the stack targets, as facts a trigger can wait on ("whenever this creature
        becomes the target of a spell"): `triggers.targeted_by`."""
        if rules.targets_seen(game):
            triggers.targeted_by(game, item.targets, controller=item.controller, by="spell" if item.kind == "spell" else "ability", source=item.source_name)

    @staticmethod
    def _declared(item: StackItem, *, hide_text: bool = False) -> str:
        """X, modes and the announced text, which an auditor needs once the item is off the stack."""
        parts = ([f"X={item.x}"] if item.x is not None else []) + ([f"modes: {', '.join(map(str, item.modes))}"] if item.modes else [])
        parts += [f"announced: \"{item.text}\""] if item.text and not hide_text else []
        return f" [{'; '.join(parts)}]" if parts else ""

    def _do_activate(self, game: Game, seat: int, args: dict):
        """Activate an ability: its payment, then the ability on the stack, or for a mana ability nothing more. Where the
        text given names an ability the card data has (`payment.activated`), the table pays its own cost as part of the
        activation, and the mana is held to what the card states; otherwise the mana is held to what the text states,
        and the rest of the cost is its player's, which the result says."""
        source, text, makes_mana = mutations.get(game, args["source"]), str(args.get("ability", "")), bool(args.get("mana_ability"))
        if game.control.kind != "priority" and not makes_mana:
            raise TableError("not_now", "Only a mana ability can be activated while something is resolving.")
        x = int(args.get("x") or 0)
        mine = makes_mana and rules.sources_pay(game) and source.zone == "battlefield" and source.controller == seat
        ability = payment.activated(game, seat, source, text, self.card_lookup, makes_mana=makes_mana, replaying=self._replaying)
        read = ability is not None and rules.activations_pay(game)
        made = payment.pay(game, seat, args, name=f"{ops.public_name(source)}'s ability", cost=mana.parse_cost(ability["price"]["mana"], x) if read else payment.stated(text, x),
                           shown=ability["cost"] if read else text.partition(":")[0], lookup=self.card_lookup, replaying=self._replaying, source=source, ability=ability,
                           at_once=makes_mana)
        label = f"{ops.public_name(source)}: {text}" + (f" ({made.words})" if made.words else "")
        unread = payment.unread(source, text) if ability is None and rules.activations_pay(game) else []
        if makes_mana:
            unsure = mine and ability is None and len(mana.ways(game, source, self.card_lookup)) > 1
            return ops.Told(public=[f"{self._name(seat)} activates a mana ability of {label}.", *made.told]), made.owed + (
                [f"{ops.public_name(source)} has more than one mana ability, and the table cannot tell which this is: what it costs beside mana is yours to pay."] if unsure else
                [f"{ops.public_name(source)} has more than one mana ability that costs \"{ability['cost']}\", and the table cannot tell which this is: it has paid that cost, "
                 "and what the one you used does besides (damage to you, a rider) is yours to carry out."] if ability is not None and "among" in ability else unread)
        level, lints = (ability or {}).get("level") if rules.class_levels(game) and source.zone == "battlefield" else None, []
        if level is not None:
            # Rule 716.2a: "[Cost]: This Class's level becomes N. Activate only if this Class is level N-1 and only as a sorcery."
            noted = isinstance(args.get("payment"), dict) and bool(args["payment"].get("note"))
            if (source.level or 1) != level - 1 and not noted:
                self._refuse("not_at_level", f"{ops.public_name(source)} is level {source.level or 1} as the table has it, and its level {level} ability can be activated only at "
                                             f"level {level - 1} (rule 716.2a). If it gained a level some other way, say how in the payment's `note`. Nothing was done.")
            if not self._own_main_phase(game, seat):
                lints.append(f"{ops.public_name(source)}'s level ability can be activated only as a sorcery (rule 716.2a), and this is not {self._name(seat)}'s main phase with "
                             "an empty stack.")
        # The card the ability came from, wherever paying its cost has sent it: a delayed trigger made as it resolves is about that card.
        item = StackItem(id=game.new_id(), kind="activated", controller=seat, source=source.id,
                         source_name=ops.public_name(source), text=text, targets=args.get("targets", []),
                         x=args.get("x"), payment=made.words, level=level)
        game.stack.append(item)
        self._targets(game, item)
        if game.control.kind == "priority":
            turn.acted(game)
        return ops.Told(public=[f"{self._name(seat)} activates {label}{ops.targets_text(game, item.targets)}"
                                + (f" [X={item.x}]" if item.x is not None else "") + ".", *made.told]), made.owed + unread + lints

    def _do_add_trigger(self, game: Game, seat: int, args: dict):
        source = mutations.get(game, args["source"]) if args.get("source") is not None else None
        waiting, answering = None, game.control.kind == "triggers"
        if answering:
            if args.get("pending") is None:  # which waiting trigger is meant, written into the call: a replay does not work it out again
                args["pending"] = self._meant(game, seat, source, str(args.get("text") or ""))
            waiting = next((t for t in game.pending_triggers if t["id"] == args["pending"]), None) if args["pending"] is not False else None
            answering = args["pending"] is not False  # False: none of them, and this trigger goes on the stack beside the ones still waiting
            if source is None and waiting and waiting.get("source") in game.objects:
                source = game.objects[waiting["source"]]  # the table knows what triggered: no need to say it again
        text = str(args.get("text") or (waiting or {}).get("text", ""))
        script = args["script"] = scripts.shaped(args.get("script")) or None  # an empty script is none: six calls in one game were refused for it
        if script is not None:
            # The player says what the ability does, in the few operations the table carries out itself, and nobody
            # has to be woken to resolve it. Anything else it needs is resolved by hand, as ever.
            if args.get("targets"):
                raise TableError("bad_script", "A trigger with targets is resolved by hand: leave `script` out.")
            named = scripts.unscriptable(text)
            if named:
                self._refuse("bad_script", f"This ability speaks of \"{named}\", which a script cannot name. Leave `script` out and "
                                            "resolve the trigger by hand, choosing its targets.")
            if (wrong := scripts.problem(script)) is not None:
                raise TableError("bad_script", f"That is not a script the table can run ({wrong}). Leave `script` out and resolve the trigger by hand.")
        bound = {"self": source.uid if source else None, "it": None, **((waiting or {}).get("about") or {})}
        about = source or next((o for o in game.objects.values() if bound["self"] is not None and o.uid == bound["self"] and o.public), None)
        item = StackItem(id=game.new_id(), kind="triggered", controller=seat, source=source.id if source else None,
                         source_name=ops.public_name(about) if about else "a triggered ability", text=text,
                         targets=args.get("targets", []), script=script, bound=bound,
                         given=bool(script) and rules.given_script_must_act(game))
        game.stack.append(item)
        self._targets(game, item)
        if answering:
            game.turn.passed = []  # something new is on the stack: everyone gets priority again, whoever passed before
            turn.trigger_handled(game, args["pending"], one_of_them=True)
        elif game.control.kind == "triggers":
            game.turn.passed = []  # the waiting triggers are still this seat's to put on the stack or decline
        else:
            # Put on the stack by hand before the table asked: the matching queued trigger is this one.
            turn.collect_triggers(game)
            queued = next((t for t in game.pending_triggers if t["seat"] == seat and source is not None
                           and t.get("source") == source.id), None)
            if queued:
                game.pending_triggers.remove(queued)
            turn.acted(game)
        return ops.Told(public=[f"{self._name(seat)} puts a trigger on the stack ({item.source_name}): {text}"
                                f"{ops.targets_text(game, item.targets)}" + (", to resolve by the script they gave" if script else "") + "."])

    @staticmethod
    def _meant(game: Game, seat: int, source: Obj | None, text: str) -> int | bool:
        """Which of a seat's waiting triggers a call that names none is for: its id, or False where it is for none of
        them. A call that says nothing means the one that waits: nine calls were lost to leaving `pending` out when only
        one trigger could be meant. But a call was taken for the one waiting trigger whatever source and text it gave,
        and used it up; one that names another permanent, or whose words are about something else, is a trigger of its
        own and goes on the stack beside it. Where it could be more than one of them, the seat has to say."""
        def words(said: str) -> set[str]:
            return set(re.findall(r"[a-z]{4,}", said.split(" (because ")[0].casefold()))

        def could_be(waiting: dict) -> bool:
            if source is not None and waiting.get("source") is not None:
                return waiting["source"] == source.id  # both name a permanent: the same one, or not
            if source is not None and source.name.casefold() in str(waiting.get("text", "")).casefold():
                return True  # a waiting trigger with no permanent of its own (the auditor's, a delayed one) that names this one
            mine, theirs = words(text), words(str(waiting.get("text", "")))
            return not text and source is None or (bool(mine & theirs) and 2 * len(mine & theirs) >= min(len(mine), len(theirs)))
        found = [t for t in game.pending_triggers if t["seat"] == seat and could_be(t)]
        if len(found) > 1:
            raise TableError("pending_required", "Say which waiting trigger this is with `pending`, or decline it with skip_trigger.")
        return found[0]["id"] if found else False

    def _do_skip_trigger(self, game: Game, seat: int, args: dict):
        trigger = turn.trigger_handled(game, args["pending"])
        return ops.Told(public=[f"{self._name(seat)} does not put a trigger on the stack: {trigger['text']} "
                                f"({args.get('because', 'no reason given')})."])

    def _do_act(self, game: Game, seat: int, args: dict):
        if not args.get("because"):
            raise TableError("because_required", "`act` needs a `because`: the rule or effect you are carrying out.")
        told = ops.apply_batch(game, self.dice, seat, args.get("mutations"), replaying=self._replaying, own_only=game.control.kind == "request")
        told.public.insert(0, f"{self._name(seat)} acts: {args['because']}")
        if game.control.kind == "priority" and seat in game.control.seats:
            turn.acted(game)
        return told

    def _do_resolve(self, game: Game, seat: int, args: dict):
        told = ops.apply_batch(game, self.dice, seat, args.get("mutations"), replaying=self._replaying)
        if game.resolution:
            game.resolution["batches"] += 1
        return told

    def _do_finish_resolution(self, game: Game, seat: int, args: dict):
        item = game.resolution["item"]
        turn.finish_resolution(game, args.get("card_to", "graveyard"), args.get("enters"))
        return ops.Told(public=[f"{item.source_name} ({self._name(seat)}) has resolved."])

    def _do_answer(self, game: Game, seat: int, args: dict):
        request = next((r for r in game.requests if r["id"] == args.get("request")), None)
        turn.answer(game, seat, args.get("request"), args.get("answer"))
        return ops.Told(public=[f"{self._name(seat)} answers {request['prompt']!r}: {args.get('answer')!r}"])

    def _do_finish_step(self, game: Game, seat: int, args: dict):
        what = game.control.detail.get("step") or game.control.action
        if game.control.kind == "correction":
            turn.correction_done(game)
            return ops.Told(public=[f"{self._name(seat)} has finished correcting the table."])
        if game.control.kind == "held_step":
            turn.held_step_done(game)
        elif game.control.action == "discard":
            turn.turn_action_done(game)
        else:
            raise TableError("not_finishable", f"Use `{game.control.action}` to complete this step.")
        told = ops.Told(public=[f"{self._name(seat)} has finished the {what} step."])
        over = len(game.seats[seat].hand) - 7
        return told, ([f"{self._name(seat)} ends the turn with {over + 7} cards in hand."] if what == "discard" and over > 0 else [])

    def _do_declare_attackers(self, game: Game, seat: int, args: dict):
        return combat.declare_attackers(game, seat, args, lookup=self.card_lookup, replaying=self._replaying)

    def _do_declare_blockers(self, game: Game, seat: int, args: dict):
        return combat.declare_blockers(game, seat, args, lookup=self.card_lookup, replaying=self._replaying)

    def _do_combat_damage(self, game: Game, seat: int, args: dict):
        return combat.damage(game, self.dice, seat, args, lookup=self.card_lookup, replaying=self._replaying)

    def affordable(self, seat: int) -> list[dict]:
        """The cards in `seat`'s hand and command zone that it could pay for now, each with a payment ready to use, in
        the seat's own handles: {name, card, tap, pool?, costs?}. Mana is counted from its usable sources and its pool
        (`mana.usable`), and each payment is the one the table would make by itself for that card alone (`mana.plan`): it
        spends first what the other cards held want least. `costs` says what the payment costs beside mana, a sentence
        a source ("Treasure: it is sacrificed"); the table pays those as the payment is made. A card with an additional
        cost ("sacrifice a creature") is left out when the board shows no way of paying it; where it is paid, or the
        table cannot tell, the entry has `also`, the cost in the card's words, and with it `unchecked` true for a card
        that is castable by its mana alone, as far as the table can say. Each payment is for its card alone: two of
        them may tap the same land (`payments_together` gives payments that do not)."""
        if not self.card_lookup:
            return []
        held = self._castable(seat)
        by_name = {self.game.objects[i].name: i for i, _ in reversed(held)}
        return [self._offer(seat, by_name[name], used) for name, used in mana.affordable(self.game, seat, self._costed(held), self.card_lookup)]

    def _offer(self, seat: int, obj_id: int, used: list[mana.Use]) -> dict:
        """A card with the payment the table worked out for it, as `affordable` gives it."""
        game, handles, name = self.game, self.handles[seat], self.game.objects[obj_id].name
        floating = "".join(use.floating for use in used if use.floating)
        dear = [f"{game.objects[use.id].name}: {', '.join(mana.price(use.way))}" for use in used if use.way is not None and mana.price(use.way)]
        extra = payment.additional(game, seat, game.objects[obj_id], self.card_lookup(name))
        return {"name": name, "card": handles.of("c", obj_id), "tap": [handles.of("c", use.id) for use in used if use.id is not None],
                **({"pool": floating} if floating else {}), **({"costs": dear} if dear else {}),
                **({"also": extra[1], **({"unchecked": True} if extra[0] == payment.UNCHECKED else {})} if extra else {})}

    def _held(self, seat: int, game: Game | None = None) -> list[tuple[int, int]]:
        """The cards a seat could cast in the ordinary way, each with its commander tax: its hand and its command zone."""
        game = game or self.game
        me = game.seats[seat]
        return [(i, 0) for i in me.hand] + [(i, 2 * me.commander_casts.get(game.objects[i].name, 0)) for i in me.command]

    def _kept_for(self, seat: int, game: Game, cost: mana.Cost, card: dict | None, but: set[int], spent: frozenset[int] | set[int] = frozenset()) -> list[mana.Cost | None]:
        """What a payment the table chooses for one card is to leave the colors for (`mana.beside`): the costs of the
        other cards its player holds, all but those in `but`, that could be paid for beside it."""
        if not self.card_lookup:
            return []
        return mana.beside(game, seat, cost, card, self._costed([entry for entry in self._held(seat, game) if entry[0] not in but], game), self.card_lookup, spent=spent)

    def _castable(self, seat: int) -> list[tuple[int, int]]:
        """`_held`, without the cards whose additional cost the board shows no way of paying."""
        def unmet(obj_id: int) -> bool:
            extra = payment.additional(self.game, seat, self.game.objects[obj_id], self.card_lookup(self.game.objects[obj_id].name))
            return extra is not None and extra[0] == payment.UNMET
        return [(obj_id, tax) for obj_id, tax in self._held(seat) if not unmet(obj_id)]

    def _costed(self, held: list[tuple[int, int]], game: Game | None = None) -> list[tuple[str, dict | None, int]]:
        game = game or self.game
        return [(game.objects[i].name, self.card_lookup(game.objects[i].name), tax) for i, tax in held]

    def mana_ready(self, seat: int) -> list[dict]:
        """The mana `seat` could spend now, source by source: each permanent with a mana ability it could use now and the
        table could pay for whole (`mana.usable`) as {"colors", "amount", "of_each", "card": its handle}, and each floating
        mana as {"colors", "amount": 1, "of_each", "card": None, "floating": color}. `amount` is what the source nets, less
        the mana its own ability takes (Cabal Coffers with five Swamps is 3), and with `colors` it is what pays for
        anything, which is what `affordable` counts when it is not told what is paid for. `of_each` is how much of
        `amount` could be each of those colors: a land that makes {R}{G} is two mana, one of them red. A source whose mana may be spent only on some things
        also has "restricted": {"amount", "colors", "text"}, the most it gives where its restriction fits and what the
        card says that restriction is; its `amount` is then 0 if none of its mana pays for anything. A source whose mana
        costs more than a tap has "costs", a sentence for each ability that does ("{U}{R}: it deals 1 damage to its
        controller", "{W}{U}{B}{R}{G}: it is sacrificed"); the table pays those when the source is used in a payment."""
        def colors(found) -> list[str]:
            return sorted(found, key=(mana.COLORS + "C").index)

        def most(found: list) -> tuple[int, set[str]]:
            return max([0, *(len(units) - way["mana_in"] for way, units in found)]), {color for _, units in found for unit in units for color in unit}

        def of_each(found: list, amount: int) -> dict[str, int]:
            return {color: min(amount, max(sum(1 for unit in units if color in unit) for _, units in found)) for color in colors(most(found)[1])}
        by_source: dict[int, list] = {}
        for obj, way, units in mana.usable(self.game, seat, self.card_lookup):
            by_source.setdefault(obj.id, []).append((way, units))
        ready = []
        for obj_id, found in by_source.items():
            plain = [(way, units) for way, units in found if not way["restricted"]]
            (amount, free), (limit, any_colors) = most(plain), most(found)
            limited = limit > amount or (any_colors != free and limit > 0)
            dear = ["".join(f"{{{c}}}" for c in colors(way["colors"])) + ": " + ", ".join(mana.price(way)) for way, _ in found if mana.price(way)]
            if amount or limited:
                ready.append({"colors": colors(free) if amount else [], "amount": amount, "of_each": of_each(plain, amount) if amount else {}, "card": self.handles[seat].of("c", obj_id),
                              **({"restricted": {"amount": limit, "colors": colors(any_colors),
                                                 "text": " ".join(dict.fromkeys(way["restriction"] for way, _ in found if way["restricted"]))}} if limited else {}),
                              **({"costs": dear} if dear else {})})
        return ready + [{"colors": [m[0]], "amount": 1, "of_each": {m[0]: 1}, "card": None, "floating": m[0]} for m in self.game.seats[seat].pool]

    def payable_together(self, seat: int, *, among: int = 10) -> list[list[str]]:
        """The largest sets of the cards in `seat`'s hand and command zone that its ready mana pays for together, by
        name, commander tax included: see `mana.payable_together` for what "largest" means and what the search costs.
        Together means a payment for each with no permanent in two of them, and `payments_together` gives those. A card
        whose additional cost the board shows no way of paying is in none (see `affordable`)."""
        if not self.card_lookup:
            return []
        return mana.payable_together(self.game, seat, self._costed(self._castable(seat)), self.card_lookup, among=among)

    def payments_together(self, seat: int, names: list[str]) -> list[dict] | None:
        """Payments that pay for all of these cards of `seat`'s at once, in the order given: an entry each, as `affordable`
        gives one, and no permanent or floating mana in two of them, so that all can be made one after another. None if
        the cards cannot be paid for together, or one of them is not a card the seat could cast (`payable_together`
        gives the sets that can)."""
        if not self.card_lookup:
            return None
        held = self._castable(seat)
        chosen = []
        for name in names:
            found = next((entry for entry in held if self.game.objects[entry[0]].name == name and entry not in chosen), None)
            if found is None:
                return None
            chosen.append(found)
        paid = mana.together(self.game, seat, self._costed(chosen), self.card_lookup, others=self._costed([entry for entry in held if entry not in chosen]))
        return None if paid is None else [self._offer(seat, obj_id, used) for (obj_id, _), used in zip(chosen, paid, strict=True)]

    def payments_in_turn(self, seat: int, names: list[str]) -> list[dict] | None:
        """The payments the table would choose by itself (`"payment": "auto"`) for these cards of `seat`'s, cast one after
        another in the order given: an entry each, as `affordable` gives one. None where the table's own choice for one
        card leaves a later one unpaid, or one of them is not a card the seat could cast: cards that `payable_together`
        lists are then paid for only by payments chosen together (`payments_together`). Each choice is made as the cast
        would make it, on the mana as it stands now: what a spell does once it has resolved is not foreseen."""
        if not self.card_lookup:
            return None
        held, cast, spent, offers = self._castable(seat), [], set(), []
        for name in names:
            found = next((entry for entry in held if self.game.objects[entry[0]].name == name and entry not in cast), None)
            card = self.card_lookup(name)
            cost = mana.cost_of(card, found[1]) if found is not None else None
            if cost is None:
                return None
            cast.append(found)
            used = payment.choice(self.game, seat, cost, card, self.card_lookup, self._kept_for(seat, self.game, cost, card, {i for i, _ in cast}, spent), spent=spent)
            if used is None:
                return None
            spent |= {use.slot for use in used}
            offers.append(self._offer(seat, found[0], used))
        return offers

    def payability(self, seat: int) -> list[dict]:
        """How each card `seat` could cast in the ordinary way stands to being paid for now: every card in its hand and
        its command zone with a mana cost (a land and a card that can only be suspended have none, `mana.cost_of`), as
        {"name", "card": its handle, "can", "needs": the mana its cost takes, commander tax included and X at 1}.
        `can` is one of `PAYABILITY`, the best first:

            payable      the table would take a payment for it now (`affordable` offers it)
            mana_alone   its mana is there, and it has an additional cost the table cannot check
            extra_cost   its mana is there, and the board shows no way of paying its additional cost
            colours      there is as much mana as its cost has symbols, and not in the colours
            short        too little mana

        A card the table was told nothing of is left out."""
        if not self.card_lookup:
            return []
        game, found, ready = self.game, [], mana.usable(self.game, seat, self.card_lookup)
        for obj_id, tax in self._held(seat):
            obj = game.objects[obj_id]
            card = self.card_lookup(obj.name)
            cost = mana.cost_of(card, tax)
            reach = mana.reach(game, seat, cost, card, self.card_lookup, ready=ready)
            if reach is None:
                continue
            extra = payment.additional(game, seat, obj, card)
            can = reach if reach != "payable" or extra is None or extra[0] == payment.MET else "mana_alone" if extra[0] == payment.UNCHECKED else "extra_cost"
            found.append({"name": obj.name, "card": self.handles[seat].of("c", obj_id), "can": can, "needs": cost[0] + len(cost[1])})
        return found

    def attackers(self, seat: int) -> list[dict]:
        """The creatures `seat` could declare as attackers as the table stands, as far as it can tell
        (`mechanics.attack_problem`: untapped, no defender, there since its turn began or with haste), each as {"id",
        "card": its handle for `seat`, "name", "power": its power now, or None where the table does not know it}."""
        game, lookup = self.game, self.card_lookup
        return [{"id": obj.id, "card": self.handles[seat].of("c", obj.id), "name": obj.name, "power": (mechanics.stats(game, obj, lookup) or {}).get("power")}
                for obj in mechanics.creatures(game, seat) if mechanics.attack_problem(game, obj, lookup) is None]

    def could_block(self, blocker: int, attacker: int) -> bool:
        """Whether the table would let one permanent block another now, both by internal id (`mechanics.block_problem`):
        what the numbers and keywords say, and what the card data says flatly of either ("can't block", "can't be blocked")."""
        return mechanics.block_problem(self.game, self.game.objects[blocker], self.game.objects[attacker], self.card_lookup) is None

    def open_attacks(self, seat: int) -> list[dict]:
        """The attacks of `seat`'s that nothing untapped could block (`mechanics.open_attacks` says exactly what that
        means and what it leaves out), each as {"id", "card": its handle for `seat`, "name", "power", "at": the seats of
        the opponents it is open at}. A fact about the board, and no advice: whether to attack is its player's to judge."""
        return [{"id": obj.id, "card": self.handles[seat].of("c", obj.id), "name": obj.name, "power": power, "at": at}
                for obj, power, at in mechanics.open_attacks(self.game, seat, self.card_lookup)]

    def bearing(self, kind: str) -> list[dict]:
        """The effects in play that the table cannot apply itself and that speak of events of this kind (a key of
        `ledger.CONCERNS`: draw, mill, life, counters, token, damage, untap, loss, combat, death, unspent_mana), each as
        {source, controller, text}. While the list is not empty the table does not perform such an event by itself,
        and a driver should not have it do so either: `not table.bearing("combat")` is what a driver asks before it
        applies the table's combat arithmetic unasked. For combat the list also has what the card data shows a card in
        play to say of combat damage that the table does not apply (`mechanics.said`): protection, a creature in this
        combat with "prevent all combat damage that would be dealt to this creature", a permanent with "each creature
        assigns combat damage equal to its toughness"."""
        found = [{"source": ledger.named(self.game, e), "controller": e.get("controller"), "text": str(e.get("text", ""))} for e in ledger.bearing(self.game, kind)]
        if kind == "combat" and self.card_lookup:
            fighting = [i for entry in (*self.game.turn.attackers, *self.game.turn.blockers) for i in (entry["attacker"], entry.get("blocker"))]
            found += [{"source": source.name, "controller": source.controller, "text": text}
                      for source, text in mechanics.said(self.game, self.card_lookup, "damage", [i for i in fighting if i is not None])]
        return found

    def proposed_damage(self, viewer: int | None) -> dict | None:
        """This combat damage step as the table works it out, in `viewer`'s handles, with a line of
        text for each thing that would happen. None when it cannot, or no damage step is waiting."""
        return combat.proposed(self.game, self.handles[viewer], self.card_lookup)

    def _do_concede(self, game: Game, seat: int, args: dict):
        mutations.eliminate(game, seat, "conceded", reason="conceded")
        return ops.Told(public=[f"{self._name(seat)} concedes."])

    def _do_say(self, game: Game, seat: int, args: dict):
        text = str(args.get("text", "")).strip()
        if not text:
            raise TableError("empty", "Say something.")
        to = [ops.seat_number(game, s) for s in args.get("to", [])]
        address = f" (to {', '.join(game.seats[s].name for s in to)})" if to else ""
        return ops.Told(public=[f"{self._name(seat)}{address}: {text}"])

    def _may_dispute(self, game: Game, seat: int) -> None:
        if game.seats[seat].failed_disputes >= _DISPUTES:
            raise TableError("no_more_disputes", f"{_DISPUTES} of your contests and disputes have failed; you may raise no more this game.")

    def _do_contest(self, game: Game, seat: int, args: dict):
        reason = str(args.get("reason", "")).strip()
        if not reason:
            raise TableError("empty", "Say why the auditor is wrong: quote the card or the rule.")
        self._may_dispute(game, seat)
        turn.contest(game, seat, reason)
        return ops.Told(public=[f"{self._name(seat)} contests the auditor's finding: {reason} The judge will rule."])

    def _do_dispute(self, game: Game, seat: int, args: dict):
        claim = str(args.get("claim", "")).strip()
        if not claim:
            raise TableError("empty", "Say what was done wrongly, and why.")
        self._may_dispute(game, seat)
        about = args.get("event")
        if about is not None and not (isinstance(about, int) and 0 < about < len(self.events)):
            raise TableError("bad_event", "`event` is an event number from get_log.")
        return ops.Told(public=[f"{self._name(seat)} disputes {f'event {about}' if about is not None else 'what was done'}: {claim} "
                                "The auditor will answer at its next check."])

    def _do_set_response_policy(self, game: Game, seat: int, args: dict):
        policy = args.get("policy")
        if policy not in ("ask", "ask_everything", "pass_unless_targeted", "pass_always"):
            raise TableError("bad_policy", "The policy is \"ask\", \"ask_everything\", \"pass_unless_targeted\" or \"pass_always\".")
        game.seats[seat].response_policy = policy
        told = [f"Until your next turn, when others put something on the stack: {policy.replace('_', ' ')}."]
        if "hold_for_end_step" in args:
            game.seats[seat].holds_for_end_step = bool(args["hold_for_end_step"])
            told.append("You will be given priority in the end step of the turn before yours." if args["hold_for_end_step"]
                        else "You will not be stopped for in the end step before your turn.")
        return ops.Told(private={seat: told})

    def _do_write_notes(self, game: Game, seat: int, args: dict):
        self.notes[seat] = str(args.get("text", ""))
        return ops.Told(public=[f"{self._name(seat)} writes in their notes."], private={seat: ["Notes saved."]})

    # ---- host, auditor and judge actions: not available to seats -----------------------------

    @property
    def awaiting_audit(self) -> bool:
        return self.game.control.kind == "audit"

    def release(self) -> dict:
        """Let the game go on from an audit checkpoint."""
        return self._execute(None, "release", {})

    def checkpoint(self) -> dict:
        """An audit checkpoint where the table would not have stopped by itself. A driver calls one when a player has
        lost (`pending_losses`), since the table removes them as the checkpoint is released and nothing brings a
        player back; and to apply a verdict that came after its turn was over. Whoever held the pen holds it again
        when the table is released, unless they were the one to go."""
        return self._execute(None, "checkpoint", {})

    def _do_checkpoint(self, game: Game, seat: None, args: dict):
        control = game.control
        if control.kind == "priority":
            game.control = Control.audit(resume("give", control.seats[0]))
        elif rules.table_applies_losses(game) and control.kind in ("triggers", "turn_action", "held_step", "resolution", "request"):
            # A loss can be pending while somebody else holds the pen for something other than priority. Whoever held it
            # holds it again on release, unless they were the one to go.
            game.control = Control.audit(resume("restore", held=control))
        else:
            raise TableError("not_now", "A checkpoint is called while a player holds the pen.")
        return ops.Told()

    def pending_losses(self) -> list[tuple[int, str]]:
        """The living players who have lost by a state-based action, each as (seat, reason), unless the ledger holds
        their loss. In a game with no auditor nobody is ever listed for long: the table removes them the next time
        anyone would get priority. In a gated game it removes them when a checkpoint is released, so that what led to
        the loss is audited first: a driver that sees a loss here calls `checkpoint()`, audits, and calls `release()`."""
        return state_based.lost(self.game)

    def upgrade(self) -> dict:
        """Bring a game recorded under older table rules up to the current ones, from this point on. The
        change is an event in the journal, so a replay makes it at the same moment."""
        return self._execute(None, "mechanics", {"to": MECHANICS})

    def _do_mechanics(self, game: Game, seat: None, args: dict):
        game.mechanics = int(args["to"])
        return ops.Told(public=[f"The table's own rules are now version {args['to']}."])

    def _do_release(self, game: Game, seat: None, args: dict):
        turn.release(game)

    def apply_computed(self, computed: list[dict]) -> dict:
        """Stamp permanents with the power and toughness the auditor worked out, replacing every
        earlier stamp. Each is {handle, power, toughness, because}, by the auditor's public handle.
        Rules knowledge the card-blind table cannot have, kept where every player will read it."""
        resolved = []
        for entry in computed:
            obj = self.game.objects.get(self.handles[None].resolve("c", entry.get("handle")) or -1)
            if obj is not None and obj.zone == "battlefield":
                resolved.append({"id": obj.id, "power": str(entry.get("power", "")), "toughness": str(entry.get("toughness", "")),
                                 "because": str(entry.get("because", "")),
                                 **({"keywords": [str(k).lower() for k in entry["keywords"]]} if isinstance(entry.get("keywords"), list) else {})})
        return self._execute(None, "computed", {"computed": resolved})

    def _do_computed(self, game: Game, seat: None, args: dict):
        when = f"turn {game.turn.number}, {game.turn.step}"
        for obj in game.objects.values():
            obj.computed = None
        for entry in args["computed"]:
            if entry["id"] in game.objects:
                game.objects[entry["id"]].computed = {k: entry[k] for k in ("power", "toughness", "because", "keywords") if k in entry} \
                    | {"as_of": when} | ({"counted": mechanics.grown(game.objects[entry["id"]])} if rules.stamp_follows_counters(game) else {})
        return ops.Told()

    def queue_trigger(self, seat: int, text: str) -> dict:
        """An ability the auditor says has triggered: its controller must deal with it before anyone gets priority."""
        return self._execute(None, "queue_trigger", {"seat": seat, "text": text})

    def _do_queue_trigger(self, game: Game, seat: None, args: dict):
        game.wait_for_trigger(ops.seat_number(game, args["seat"]), str(args["text"]))
        return ops.Told(public=[f"A trigger is waiting for {self._name(args['seat'])}: {args['text']}"])

    def open_correction(self, seat: int, finding: str) -> dict:
        """Give the pen to the seat a finding is about. They fix the table with `act` and end with `finish_step`."""
        return self._execute(None, "open_correction", {"seat": seat, "finding": finding})

    def _do_open_correction(self, game: Game, seat: None, args: dict):
        turn.open_correction(game, ops.seat_number(game, args["seat"]), str(args["finding"]))
        return ops.Told(public=[f"The auditor asks {self._name(args['seat'])} to correct the table: {args['finding']}"])

    def rule(self, decision: str, explanation: str, *, ruling: str = "", fix: str = "") -> dict:
        """The judge's decision on a contested finding: "uphold", "overrule" or "amend" (a problem, but
        not the auditor's fix). `ruling` is kept for the rest of the game and shown to every player and
        every audit, so the same question is not argued twice."""
        if decision not in ("uphold", "overrule", "amend"):
            raise TableError("bad_decision", "A ruling upholds, overrules or amends.")
        return self._execute(None, "rule", {"decision": decision, "explanation": explanation, "ruling": ruling, "fix": fix})

    def _do_rule(self, game: Game, seat: None, args: dict):
        contesting = game.control.detail.get("seat")
        turn.ruled(game, args["decision"], str(args.get("fix") or ""))
        if args["decision"] == "uphold":
            game.seats[contesting].failed_disputes += 1
        if args.get("ruling"):
            game.rulings.append({"turn": game.turn.number, "text": str(args["ruling"])})
        words = {"uphold": "upholds the auditor's finding", "overrule": "overrules the auditor: nothing is to be corrected",
                 "amend": "amends the auditor's finding"}[args["decision"]]
        return ops.Told(public=[f"The judge {words}. {args['explanation']}"
                                + (f" What {self._name(contesting)} must do: {args['fix']}" if args["decision"] != "overrule" and args.get("fix") else "")
                                + (f" Ruling for the rest of this game: {args['ruling']}" if args.get("ruling") else "")])

    def answer_dispute(self, seat: int, upheld: bool, answer: str) -> dict:
        """The auditor's public answer to a player's dispute. One that fails counts against the seat."""
        return self._execute(None, "answer_dispute", {"seat": seat, "upheld": bool(upheld), "answer": answer})

    def _do_answer_dispute(self, game: Game, seat: None, args: dict):
        who = ops.seat_number(game, args["seat"])
        if not args["upheld"]:
            game.seats[who].failed_disputes += 1
        return ops.Told(public=[f"The auditor {'agrees with' if args['upheld'] else 'rejects'} {self._name(who)}'s dispute: {args['answer']}"])

    def rewrite_hooks(self, handle: str, hooks: list[dict]) -> dict:
        """Replace everything the ledger holds for one permanent, named by its public handle, with
        `hooks`: for when a better description of the card has been learned since the first was written."""
        source = self.game.objects.get(self.handles[None].resolve("c", handle) or -1)
        if source is None or source.zone != "battlefield":
            raise TableError("bad_hook", f"{handle!r} is not a permanent on the battlefield.")
        return self._execute(None, "hooks", {"replace": source.id, "hooks": [{**{k: v for k, v in h.items() if k != "handle"}, "source_id": source.id}
                                                                          for h in hooks]})

    def apply_hooks(self, hooks: list[dict]) -> dict:
        """Write an auditor's hooks into the ledger. A hook lasts until its source leaves the battlefield.

        A hook names its permanent by the public handle the auditor was shown. A name alone is
        accepted only while exactly one permanent on the battlefield has it (with the hook's
        controller, if it gives one): two players can each have a Howling Mine."""
        resolved = []
        for hook in hooks:
            game, source = self.game, None
            if hook.get("handle"):
                source = game.objects.get(self.handles[None].resolve("c", hook["handle"]) or -1)
                if source is None or source.zone != "battlefield" or (hook.get("source") and source.public
                                                                      and source.name != hook["source"]):
                    raise TableError("bad_hook", f"{hook['handle']!r} is not {hook.get('source') or 'a permanent'} on the battlefield.")
            else:
                named = [game.objects[i] for i in game.battlefield if game.objects[i].public
                         and game.objects[i].name == hook.get("source")
                         and hook.get("controller") in (None, game.objects[i].controller)]
                if len(named) != 1:
                    raise TableError("bad_hook", f"A hook needs the handle of its permanent: {len(named)} permanents "
                                                 f"on the battlefield are called {hook.get('source')!r}.")
                source = named[0]
            resolved.append({**{k: v for k, v in hook.items() if k != "handle"}, "source_id": source.id})
        return self._execute(None, "hooks", {"hooks": resolved})

    def _do_hooks(self, game: Game, seat: None, args: dict):
        told = ops.Told()
        if args.get("replace") is not None:
            ledger.forget(game, {args["replace"]})
        elif rules.hooks_are_one_set(game):
            # A permanent is described as a whole: what is written for it now replaces what it had. Norin the Wary,
            # described afresh each time it came back, had seven hooks for one ability.
            ledger.forget(game, {hook.get("source_id") for hook in args["hooks"]})
        for hook in args["hooks"]:
            source = game.objects.get(hook.get("source_id"))
            entry = ledger.from_hook(hook, source, script_problem=scripts.problem, shaped=scripts.shaped, exceptions=rules.patterns_know_when(game))
            hook["script"] = scripts.shaped(hook.get("script"))  # the journal keeps the script as it was read
            if not any(ledger.same(entry, other) for other in game.ledger):
                game.ledger.append(entry)
                told.public.append(f"Ledger: {source.name}: {entry['text']}" + (
                    f" [the table applies it: {json.dumps(entry['adjust'])} on {json.dumps(entry['on'])}]" if ledger.expressed(entry) else ""))
        return told

    def dry_run(self, seat: int, batches: list[list[dict]], *, because: str = "tried, not made") -> tuple[Table, list[str | None]]:
        """Try lists of mutations without making them. Each is applied in turn to a copy of this table, as `seat`
        would apply it with `act` while correcting the table, in `seat`'s own handles. Returns the copy as it then
        stands and, for each list, why the table refused it, or None if it took it; a refused list changes nothing,
        and the next is tried on what stands. Nothing of this table is changed, journalled or told to anyone."""
        tried = copy.copy(self)
        tried.game, tried.dice, tried.handles = self.game.copy(), copy.deepcopy(self.dice), copy.deepcopy(self.handles)
        tried.events, tried.notes, tried._wakes, tried.on_event = list(self.events), dict(self.notes), {}, None
        tried.game.control = Control.correction(seat, because, resume("advance"))  # the pen, for as long as the copy lasts
        refused = []
        for batch in batches:
            result = tried.act(seat, "act", {"mutations": batch, "because": because})
            refused.append(result["error"].get("message", "refused") if "error" in result else None)
        return tried, refused

    def patch(self, batch: list[dict], because: str, *, _recorded: list | None = None) -> dict:
        """Repair the state going forward (a judge's remedy). Kills every open wake."""
        def run(game: Game):
            told = ops.apply_batch(game, self.dice, game.turn.active, batch, by_table=True)
            told.public.insert(0, f"The judge corrects the table: {because}")
            return told
        result = self._commit(None, "patch", {"mutations": batch, "because": because}, run, _recorded)
        self._kill_wakes()
        return result

    def rewind(self, to_event: int, because: str, *, _recorded: list | None = None, _past: Table | None = None) -> dict:
        """Return to the state just after event `to_event`, then reshuffle the part of every
        library nobody knows, since rewound players may have seen cards they would draw again."""
        if not 0 <= to_event < len(self.events):
            raise TableError("bad_event", "There is no such event to rewind to.")
        past = _past or Table.replay(self.config, self.events[: to_event + 1], card_lookup=self.card_lookup)

        def run(game: Game):
            restored = past.game.copy()
            restored.next_id = game.next_id  # ids are never reused, so handles from the abandoned line stay dead
            for seat in restored.seats:
                mutations.shuffle(restored, seat.index, self.dice, only_unknown=True)
            game.__dict__.update(restored.__dict__)
            return ops.Told(public=[f"The table is rewound to just after event {to_event}: {because}"])
        result = self._commit(None, "rewind", {"to": to_event, "because": because}, run, _recorded)
        self.notes = dict(past.notes)
        self._kill_wakes()
        return result

    @staticmethod
    def undone(events: list[dict]) -> set[int]:
        """The numbers of the events a later rewind took back. The abandoned line stays in the journal,
        which must replay as it was played, and nobody counts it: not the auditor, not the scores."""
        gone: set[int] = set()
        for index, event in enumerate(events):
            if event["tool"] == "rewind":
                gone.update(range(event["args"]["to"] + 1, index))
        return gone

    @classmethod
    def standing(cls, events: list[dict]) -> list[dict]:
        """The events of a journal that stand: all but the lines a later rewind took back. A rewind itself stands."""
        gone = cls.undone(events)
        return [event for event in events if event["n"] not in gone]

    def _kill_wakes(self) -> None:
        for wake in self._wakes.values():
            wake["alive"] = False

    @classmethod
    def moments(cls, config: dict, events: list[dict], *, card_lookup=None) -> Iterator[Moment]:
        """Replay a journal one event that stands at a time: the one way to read what happened in a game together
        with the state it happened in.

            for moment in Table.moments(config, events, card_lookup=lookup):
                before = moment.table.game.seats[0].life      # the table as it stood when the event happened
                after = moment.after().game.seats[0].life     # the same game, with the event applied

        Events a later rewind took back are replayed, since the journal must be, and never shown. A rewind is shown
        with the table it went back to as its `table`, not the abandoned line it left: before a rewind the replayed
        table still holds the life totals, hands and battlefield of plays that were taken back, and a reader that
        looked there counted them. The setup event is not shown: there is no table before it."""
        for stands, moment in cls._history(cls._begun(config, events, card_lookup), events):
            if stands:
                yield moment
            moment.after()

    @classmethod
    def _begun(cls, config: dict, events: list[dict], card_lookup) -> Table:
        if not events or events[0]["tool"] != "setup":
            raise TableError("bad_log", "An event log starts with the setup event.")
        table = cls(config["seats"], seed=config["seed"], first=config["first"], gated=config.get("gated", False),
                    card_lookup=card_lookup, mechanics=config.get("mechanics", 0), _setup_random=events[0]["random"])
        table._replaying = True
        return table

    @classmethod
    def _history(cls, table: Table, events: list[dict]) -> Iterator[tuple[bool, Moment]]:
        """Every event after the setup with whether it stands, the caller applying each (`Moment.after`) before asking for the next."""
        gone = cls.undone(events)
        for event in events[1:]:
            past = cls.replay(table.config, events[: event["args"]["to"] + 1], card_lookup=table.card_lookup) if event["tool"] == "rewind" else None
            yield event["n"] not in gone, Moment(event, past or table, table, past)
        table._replaying = False

    def _replay_one(self, event: dict, past: Table | None) -> None:
        if event["tool"] == "patch":
            self.patch(event["args"]["mutations"], event["args"]["because"], _recorded=event["random"])
        elif event["tool"] == "rewind":
            self.rewind(event["args"]["to"], event["args"]["because"], _recorded=event["random"], _past=past)
        else:
            self._execute(event["seat"], event["tool"], event["args"], event["random"])

    @classmethod
    def replay(cls, config: dict, events: list[dict], *, card_lookup=None, before=None) -> Table:
        """Rebuild a table from its configuration and event log. `before(table, event)` is called ahead of each
        event that stands, with the table as `moments` gives it; a reader is better served by `moments` itself."""
        table = cls._begun(config, events, card_lookup)
        for stands, moment in cls._history(table, events):
            if stands and before is not None:
                before(moment.table, moment.event)
            moment.after()
        return table


class Moment:
    """One event of a journal and the table around it (see `Table.moments`). `table` is the table as it stood when
    the event happened; `after()` applies the event and returns the table as it stood then. Both are the replay's own
    table, not copies: read what you need from `table` before you call `after`."""

    def __init__(self, event: dict, table: Table, replayed: Table, past: Table | None):
        self.event, self.table, self._replayed, self._past, self._applied = event, table, replayed, past, False

    def after(self) -> Table:
        if not self._applied:
            self._applied = True
            self._replayed._replay_one(self.event, self._past)
            self.table = self._replayed
        return self._replayed
