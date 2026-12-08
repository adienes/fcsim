"""The table: one game's state, the calls seats may make on it, and an append-only event log.

Every accepted call is applied to a copy of the state and swapped in whole, so a rejected
call changes nothing. Events store calls with handles already resolved, plus every random
outcome, so replaying the log rebuilds the same game.

This module is the call itself: who may call what (`act`, `refusal`), how a call is made and journalled (`_commit`),
and what each of a seat's tools does (`_do_...`). The rest of a `Table` is in three modules beside it, each a part
of the class: what it can be asked without changing anything (`answers`), what the host, the auditor and the judge
do to it (`host`), and how its journal is read back (`journal`).
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable

from . import combat, host, ledger, mana, mutations, offers, ops, payment, rules, scripts, state_based, told, triggers, turn
from .answers import Answers
from .host import Host
from .journal import Journal
from .model import MECHANICS, NAMELESS, PUBLIC_ZONES, STEPS, Dice, Game, Obj, Seat, StackItem, TableError, refuse
from .views import Handles, obj_view, view

_OBJECT_KEYS = frozenset({"card", "source", "obj", "objs", "attacker", "blocker", "attached_to", "copy_of",
                          "commander", "host", "bottom", "tap", "sacrifice", "discard", "delve", "mana_sources"})
_SEARCHES = ("obj", "objs")  # where a name can mean a card in the caller's own library: the objects of a mutation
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
    "payment.tap": _HANDLES, "payment.sacrifice": _HANDLES, "payment.discard": _HANDLES, "payment.delve": _HANDLES, "objs": _HANDLES, "bottom": _HANDLES,
    "mana_sources": _HANDLES,
    "mutations": _MUTATIONS, "then": _MUTATIONS,
    "attacks": (list, dict, 'a list like [{"attacker": "c1", "target": {"seat": 1}}]'),
    "blocks": (list, dict, 'a list like [{"blocker": "c1", "attacker": "c2"}]'),
    "assignments": (list, dict, 'a list like [{"source": "c1", "target": {"seat": 1}, "amount": 2}]'),
    "targets": (list, dict, 'a list like [{"seat": 1}], [{"object": "c1"}] or [{"stack_item": "s1"}]'),
    "target": (dict, None, 'an object: {"seat": 1} for a player or {"object": "c1"} for a permanent'),
    "from": (dict, None, 'a place, like {"seat": 0, "zone": "library", "position": "top", "count": 1}'),
    "enters": (dict, None, 'an object like {"tapped": true, "counters": {"+1/+1": 1}}'),
    # Game 9705: a Curse was entered "attached to" {"seat": 2}, the table kept that, and every call after it failed.
    "attached_to": ((str, int), None, 'a card handle, like "c12": the permanent it is attached to. An Aura that enchants a player, such as a '
                                      'Curse, is attached to no permanent: leave attached_to out, and annotate the Aura with the player it enchants'),
    "host": ((str, int), None, 'a card handle, like "c12", or null to unattach'),
    "copy_of": ((str, int), None, 'a card handle, like "c12"'),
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
# What a seat may still do once its wake has ended: nothing here touches the game.
_AFTER_WAKE = frozenset({"write_notes", "set_response_policy", "get_view", "get_log"})
# Calls that change nothing an auditor could judge. Every other seat call marks the table as unaudited.
_NOT_AUDITABLE = frozenset({"pass_priority", "say", "write_notes", "mulligan", "keep", "concede", "answer", "finish_step",
                            "set_response_policy", "contest"})


class Table(Answers, Host, Journal):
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
            self._searched: set[int] = set()  # the cards of its own library a call has named so far: a second "Forest" is another Forest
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
        if tool in host.TOOLS or not hasattr(self, f"_do_{tool}"):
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
        named_only = internal is None and kind == "c" and isinstance(value, str) and not re.fullmatch(r"[cstq]\d+", value)
        if named_only:
            internal = self._named(seat, value, key)
        if internal is None:
            ability = kind == "c" and any(item.id == self.handles[seat].resolve("s", value) for item in self.game.stack)
            raise TableError("unknown_handle", f"{value!r} is an ability on the stack, which has no card: to take it off the stack use "
                                               f"{{\"op\": \"counter\", \"item\": \"{value}\"}}." if ability else
                             f"No card you can see is called {value!r}" + (", and none in your library" if key in _SEARCHES else "") + ". Nothing was done." if named_only else
                             f"{value!r} is not one of your handles for `{key}`. Handles come from get_view and change when a card changes zones.")
        if kind == "c" and internal not in self._searched:  # a card searched for is one its player could not point at before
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

    def _named(self, seat: int, name: str, key: str | None) -> int | None:
        """The card a name stands for where a handle belongs: players write it again and again, and it is taken when it can
        mean only one thing. That is the one card of that name the seat can see. Where it can see several, a payment that
        taps or sacrifices means the seat's own permanent, if it has one of that name: "Sol Ring" in a payment was refused
        while two players each had one. Where it can see none, a mutation means a card of that name in the seat's own
        library, the topmost the call has not named already: that is a search, and what an effect lets a player search for
        is the auditor's to check, as ever. A fetch land was three round trips, the first a refusal and the second a list
        of ninety cards, eight times in one game. None where no card is meant."""
        game, same = self.game, name.casefold()
        seen = [o for o in game.objects.values() if o.zone != "library" and o.addressable_by(seat) and o.face_known_to(seat) and o.name.casefold() == same]
        if len(seen) > 1 and key in ("tap", "sacrifice", "mana_sources"):
            seen = [o for o in seen if o.zone == "battlefield" and o.controller == seat] or seen
        if len(seen) > 1 and key == "delve":
            seen = [o for o in seen if o.zone == "graveyard" and o.owner == seat] or seen
        if len(seen) == 1:
            return seen[0].id
        if seen:
            raise TableError("unknown_handle", f"{len(seen)} cards you can point at are called {name!r}: "
                             + ", ".join(f"{self.handles[seat].of('c', o.id)} ({ops.whereabouts(game, o)})" for o in seen[:8]) + ". Use the handle.")
        found = next((i for i in game.seats[seat].library if key in _SEARCHES and i not in self._searched and game.objects[i].name.casefold() == same), None)
        if found is not None:
            self._searched.add(found)
        return found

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
        doing = self._doing(game, seat, tool)
        triggers.begin(game, doing)
        try:
            outcome = run(game) or ops.Told()
        except Exception:
            self.dice.rollback()
            raise
        told = outcome if isinstance(outcome, ops.Told) else outcome[0]
        lints = [] if isinstance(outcome, ops.Told) else outcome[1]
        # A payer leaving can resolve a draw. Log the public result and the private card in the event that caused it.
        if rules.payment_choices(game):
            turn.repair_after_elimination(game)
        told.public += game.announcements
        game.announcements = []
        for whispered_to, sentence in game.whispers:
            told.secretly([whispered_to], sentence)
        game.whispers = []
        if not rules.payment_choices(game):
            turn.repair_after_elimination(game)
        if rules.last_triggers(game):
            offers.last(game)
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
                 **({"judged": told.judged} if told.judged else {}),
                 # What the table saw happen in the call, each with what it was the doing of (`triggers.doing`): a reader need not work it out again.
                 # `cause` is what the call itself was the doing of: a state-based action that follows a spell's resolution is told with the spell.
                 **({"facts": saw, "cause": doing} if rules.doings_recorded(game) else {})}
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
        elif lints:
            result["lints"] = lints  # what the table remarks on in a call of the host's or the auditor's: a trigger queued for an ability its permanent does not have yet
        return result

    @staticmethod
    def _doing(game: Game, seat: int | None, tool: str) -> dict | None:
        """What a call's doings are the doing of where the table knows more than the call says of itself: the spell or
        ability its player is resolving, a correction after an audit, the setup. None is the call itself."""
        if tool == "setup" or game.control.kind == "setup":
            return {"kind": "setup"}
        if game.control.kind == "correction" and seat is not None:
            detail = game.control.detail
            return {"kind": "correction", "controller": seat, "finding": str(detail.get("finding", "")), **({"of": detail["of"]} if detail.get("of") else {})}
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
        if self._replaying and not turn.own_main_phase(game, seat):
            lints.append("A land is normally played in your own main phase with an empty stack.")
        elif not turn.own_main_phase(game, seat):
            # The table knows the turn, so this much of rule 305 it can hold: no effect lets a land be
            # played, as a land play, at another time. An effect that puts a land onto the battlefield is a move.
            raise TableError("not_now", "A land can be played only in your own main phase while the stack is empty (rule 305.1). "
                             + (f"It is your {game.turn.step} step: pass priority until \"main1\"." if game.turn.active == seat and not game.stack
                                else "If an effect is putting this land onto the battlefield, move it there as part of resolving that effect."))
        origin, because = ops.whereabouts(game, obj), str(args.get("because", "")).strip()
        if not (obj.owner == seat and obj.zone == "hand") and not because:
            self._refuse("say_why", f"{obj.name} is in {origin}, not in your hand. If an effect lets you play it from there, "
                                    "call play_land again with `because` naming that effect.")
        land = mutations.move(game, obj, "battlefield", controller=seat, enters=args.get("enters"), as_land=True)
        game.turn.land_plays += 1
        turn.acted(game)
        told = ops.Told(public=[f"{self._name(seat)} plays {land.name} from {origin}" + (f" (allowed by: {because})" if because else "") + "."],
                        show=[land.id])
        return told, lints

    def _refuse(self, code: str, message: str) -> None:
        """Refuse a live call for something a replayed journal is let by (`model.refuse`)."""
        refuse(self._replaying, code, message)

    def _aim(self, game: Game, targets) -> None:
        """A player who has lost is out of the game (rule 800.4a) and cannot be targeted, including one the table has not
        removed yet because the turn is still to be audited: they would have left before anyone got priority (rule 704.3).
        A goldfish at -1 life was pinged twice more by a Walking Ballista whose counters were then short."""
        gone = {seat for seat, _ in state_based.lost(game)} | {s.index for s in game.seats if s.status != "alive"}
        named = sorted({game.seats[t["seat"]].name for t in targets or [] if isinstance(t, dict) and t.get("seat") in gone})
        if named:
            self._refuse("player_gone", f"{' and '.join(named)} {'has' if len(named) == 1 else 'have'} lost and {'is' if len(named) == 1 else 'are'} out of the "
                                        "game (rules 704.3, 800.4a): a player who has lost cannot be targeted. Nothing was done.")

    def _do_cast(self, game: Game, seat: int, args: dict):
        """Cast a card: may it be cast from there and now, can what was tapped pay for it, then the payment, and the
        spell on the stack. What the table cannot check (a cost changed, an effect that allows it) the player says in
        `because` or the payment's `note`, which is where the auditor reads it."""
        obj = mutations.get(game, args["card"])
        face_down, because = bool(args.get("face_down")), str(args.get("because", "")).strip()
        name, origin, from_command = obj.name, ops.whereabouts(game, obj), obj.zone == "command"
        info = (self.card_lookup(name) if self.card_lookup else None) if not face_down else None  # a face-down spell is no card the table knows
        adventuring = rules.adventures(game) and bool(args.get("adventure"))
        if adventuring:
            info = (info or {}).get("adventure")
            if not info or args.get("resolves") == "auto_permanent":
                raise TableError("bad_adventure", "An Adventure needs a card with an Adventure spell and resolves as an instant or sorcery.")
            name = info["name"]
        halves = (info or {}).get("halves", []) if rules.split_spells(game) else []
        aftermath = False
        if halves or (rules.split_spells(game) and "half" in args):
            named = args.get("half")
            if named is None:
                from_grave = obj.zone == "graveyard" and any("Aftermath" in f["keywords"] for f in halves)
                choices = [f for f in halves if ("Aftermath" in f["keywords"]) == from_grave]
            else:
                choices = [f for f in halves if f["name"].casefold() == str(named).strip().casefold()]
            if len(choices) != 1 or args.get("resolves") == "auto_permanent":
                names = " or ".join(f["name"] for f in halves)
                raise TableError("bad_half", f"Cast a single instant or sorcery half using `half` ({names or 'no spell halves available'}).")
            info = choices[0]
            name = info["name"]
            aftermath = "Aftermath" in info["keywords"]
            if aftermath and obj.zone != "graveyard":
                raise TableError("bad_half", f"{name} has aftermath and can only be cast from a graveyard.")
        self._may_cast(game, seat, obj, info, because, face_down, aftermath=aftermath and obj.owner == seat)
        as_copy = bool(args.get("copy"))
        if as_copy:
            self._may_cast_copy(game, name, info, because, face_down or adventuring)
            from_command = False  # a copy is no casting of the commander: no tax, and no cast counted for it
        tax = 2 * game.seats[seat].commander_casts.get(obj.name, 0) if from_command else 0
        cost = mana.cost_of(info, tax, x=int(args.get("x") or 0))
        shown = str((info or {}).get("mana_cost") or "") + (f" plus {{{tax}}} commander tax" if tax else "")
        written = args.get("payment")
        if rules.delve_pays(game) and isinstance(written, dict) and written.get("delve") and not self._replaying:
            cost = payment.after_delve(game, seat, obj, info, cost, written["delve"])
            shown += f" less {{{len(written['delve'])}}} paid by delve"
        others = self._kept_for(seat, game, cost, info, {obj.id}) if payment.automatic(args) and cost is not None else []
        ahead = game.new_id() if rules.doings_recorded(game) else None  # the spell's place on the stack, named before it is paid for: what the payment gives up is laid to it
        made = payment.pay(game, seat, args, name=name, cost=cost, card=info, spell=obj, lookup=self.card_lookup,
                           shown=shown, replaying=self._replaying, others=others,
                           paid_for=triggers.cost_of("spell", "a face-down spell" if face_down else name, seat, item=ahead))
        paid = made.words
        lints = self._cast_lints(name, info, args, paid, from_command, tax) + made.owed
        if from_command:
            game.seats[seat].commander_casts[obj.name] = game.seats[seat].commander_casts.get(obj.name, 0) + 1
        cast_from = obj.zone
        # Rule 707.12: a copy of a card is made in the card's zone and cast from there; the card itself stays put.
        card = obj if as_copy else mutations.move(game, obj, "stack", controller=seat, face_down=face_down, adventuring=adventuring,
                                                  spell_half=info if halves else None)
        game.turn.casts[seat] = game.turn.casts.get(seat, 0) + 1
        triggers.saw(game, "cast", name=name, controller=seat, obj=card, token=False, nth=game.turn.casts[seat], **{"from": cast_from},
                     **({"id": None, "copy": True} if as_copy else {}))
        self._aim(game, args.get("targets"))
        item = StackItem(id=ahead if ahead is not None else game.new_id(), kind="spell", controller=seat,
                         source_name="a face-down spell" if face_down else name, text=str(args.get("text", "")),
                         obj=None if as_copy else card.id, targets=args.get("targets", []), x=args.get("x"),
                         modes=args.get("modes", []), payment=paid, bound={"aftermath": True} if aftermath else {},
                         auto_permanent=args.get("resolves") == "auto_permanent")
        game.stack.append(item)
        triggers.aimed(game, item)
        turn.acted(game)
        told = ops.Told(public=[f"{self._name(seat)} casts {'a copy of ' if as_copy else ''}{item.source_name} from {origin}"
                                f"{ops.targets_text(game, item.targets)}" + (f", {paid}" if paid else "")
                                + (f" (allowed by: {because})" if because else "")
                                + self._declared(item, hide_text=face_down) + ".", *made.told])
        return told, lints

    @staticmethod
    def _may_cast_copy(game: Game, name: str, info: dict | None, because: str, unusual: bool) -> None:
        """A copy of a card is cast only where an effect says so (Mizzix's Mastery, Surge to Victory, a Paradigm). The
        table used to have no such cast: in game 5778 the copies were cast as the cards themselves, which then went to
        the graveyard as they resolved, and Surge to Victory exiled from there a card that should have stayed in exile."""
        if not rules.cast_copies(game):
            raise TableError("bad_copy", "This game's table has no casting of a copy of a card: cast the card, and correct what follows by hand.")
        if not because:
            raise TableError("say_why", f"A copy of {name} is cast only because an effect says so: call cast again with `because` naming it.")
        if unusual:
            raise TableError("bad_copy", "A copy is cast face up, and as the card's own spell, not its Adventure.")
        if info and info.get("types") and not {"Instant", "Sorcery"} & set(info["types"]):
            raise TableError("bad_copy", f"{name} is not an instant or sorcery. A copy of a permanent spell becomes a token as it resolves, "
                                         "which this cast does not do: cast it as the card, and correct what follows by hand.")

    def _may_cast(self, game: Game, seat: int, obj: Obj, info: dict | None, because: str, face_down: bool, *, aftermath: bool = False) -> None:
        """Where the card is cast from and when: the usual place and time need no reason, anything else needs `because`."""
        name, origin = obj.name, ops.whereabouts(game, obj)
        if not (obj.owner == seat and obj.zone in ("hand", "command")) and not because and not aftermath:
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
        if info and info.get("types") and not turn.own_main_phase(game, seat) and not because and not face_down \
                and "Instant" not in info["types"] and "Flash" not in info.get("keywords", []):
            # The table is told a card's types, so this much of the timing rules it can ask about. In
            # the second pod a creature was cast in the end of combat step.
            self._refuse("say_why", f"{name} is not an instant and has no flash, and this is not your main phase with an empty stack "
                                    f"(it is the {game.turn.step} step of {game.seats[game.turn.active].name}'s turn"
                                    + (", with something on the stack" if game.stack else "") + "). If an effect lets you cast it "
                                    "now, call cast again with `because` naming that effect.")

    @staticmethod
    def _cast_lints(name: str, info: dict | None, args: dict, paid: str, from_command: bool, tax: int) -> list[str]:
        """What the table lets by and marks for the auditor: a cast that paid nothing, too few permanents tapped, commander tax."""
        lints, payment = [], args.get("payment") or {}
        tapped = len(payment.get("tap", []))
        owed = mana.parse_cost(info.get("mana_cost") or "", int(args.get("x") or 0)) if info else None
        if not paid and (owed not in (None, (0, [])) or (info and tax)):
            # A cast with no payment at all went through without a word, for the auditor to find or not.
            lints.append(f"{name} costs {info.get('mana_cost') or 'nothing'}" + (" and commander tax" if from_command else "") + ", and this cast paid "
                         "nothing: it has no `payment`. If something pays or waives the cost, the payment's `note` is where to say what.")
        if info and tapped and not payment.get("note") and not payment.get("delve") and tapped < info.get("mana_value", 0):
            lints.append(f"{name} has mana value {info['mana_value']:g} and {tapped} permanent(s) were tapped for it.")
        if tax:
            lints.append(f"Commander tax: {name} costs {{{tax}}} more this time.")
        return lints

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
        ahead = game.new_id() if rules.doings_recorded(game) and not makes_mana else None  # as for a spell; a mana ability uses no stack
        made = payment.pay(game, seat, args, name=f"{ops.public_name(source)}'s ability", cost=mana.parse_cost(ability["price"]["mana"], x) if read else payment.stated(text, x),
                           shown=ability["cost"] if read else text.partition(":")[0], lookup=self.card_lookup, replaying=self._replaying, source=source, ability=ability,
                           at_once=makes_mana, paid_for=triggers.cost_of("ability", ops.public_name(source), seat, item=ahead, text=text))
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
            if not turn.own_main_phase(game, seat):
                lints.append(f"{ops.public_name(source)}'s level ability can be activated only as a sorcery (rule 716.2a), and this is not {self._name(seat)}'s main phase with "
                             "an empty stack.")
        # The card the ability came from, wherever paying its cost has sent it: a delayed trigger made as it resolves is about that card.
        self._aim(game, args.get("targets"))
        item = StackItem(id=ahead if ahead is not None else game.new_id(), kind="activated", controller=seat, source=source.id,
                         source_name=ops.public_name(source), text=text, targets=args.get("targets", []),
                         x=args.get("x"), payment=made.words, level=level)
        game.stack.append(item)
        triggers.aimed(game, item)
        if game.control.kind == "priority":
            turn.acted(game)
        return ops.Told(public=[f"{self._name(seat)} activates {label}{ops.targets_text(game, item.targets)}"
                                + (f" [X={item.x}]" if item.x is not None else "") + ".", *made.told]), made.owed + unread + lints

    def _do_add_trigger(self, game: Game, seat: int, args: dict):
        source = mutations.get(game, args["source"]) if args.get("source") is not None else None
        waiting, answering = None, game.control.kind == "triggers"
        recognize = rules.recognize_stacked_triggers(game)
        additional = str(args.get("additional") or "").strip() if recognize else ""
        if recognize:
            if not answering:
                offers.collect(game)  # the previous play can already have put this very ability on the stack
            report = str(args.get("text") or "")
            if additional and args.get("pending"):
                raise TableError("bad_arguments", "Use pending for a listed trigger, or additional for another instance.")
            if source and report and not additional and args.get("pending") is None:
                match = offers.reported(game, seat, source, report)
                if isinstance(match, str):
                    return ops.Told(public=[match])
                if match is not None:
                    args["pending"] = match["id"]
        if answering or (recognize and (game.pending_triggers or args.get("pending") is not None)):
            if args.get("pending") is None:  # which waiting trigger is meant, written into the call: a replay does not work it out again
                args["pending"] = False if additional else self._meant(game, seat, source, str(args.get("text") or ""))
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
            if rules.trigger_payments(game) and any(scripts.payer_choice(words) for words in (text, (waiting or {}).get("text", ""))):
                self._refuse("bad_script", "The payer must decide whether to pay. Resolve this trigger with a payment question.")
            named = scripts.unscriptable(text)
            if named:
                self._refuse("bad_script", f"This ability speaks of \"{named}\", which a script cannot name. Leave `script` out and "
                                            "resolve the trigger by hand, choosing its targets.")
            if (wrong := scripts.problem(script, says_more=rules.scripts_say_more(game))) is not None:
                raise TableError("bad_script", f"That is not a script the table can run ({wrong}). Leave `script` out and resolve the trigger by hand.")
        bound = {"self": source.uid if source else None, "it": None, **((waiting or {}).get("about") or {})}
        about = source or next((o for o in game.objects.values() if bound["self"] is not None and o.uid == bound["self"] and o.public), None)
        self._aim(game, args.get("targets"))
        item = StackItem(id=game.new_id(), kind="triggered", controller=seat, source=source.id if source else None,
                         source_name=ops.public_name(about) if about else NAMELESS, text=text,
                         targets=args.get("targets", []), script=script, bound=bound,
                         given=bool(script) and rules.given_script_must_act(game))
        game.stack.append(item)
        triggers.aimed(game, item)
        lints = self._level_lints(game, seat, source, text)
        if answering:
            game.turn.passed = []  # something new is on the stack: everyone gets priority again, whoever passed before
            turn.trigger_handled(game, args["pending"], one_of_them=True)
        else:
            if not recognize and game.control.kind != "triggers":
                # Older journals collected after adding the item and consumed the first offer from that source.
                offers.collect(game)
                queued = next((t for t in game.pending_triggers if t["seat"] == seat and source is not None
                               and t.get("source") == source.id), None)
                if queued:
                    game.pending_triggers.remove(queued)
            turn.acted(game)
        return ops.Told(public=[f"{self._name(seat)} puts a trigger on the stack ({item.source_name}): {text}"
                                f"{ops.targets_text(game, item.targets)}" + (f" (additional trigger: {additional})" if additional else "")
                                + (", to resolve by the script they gave" if script else "") + "."]), lints

    def _level_lints(self, game: Game, seat: int, source: Obj | None, text: str) -> list[str]:
        """What the table says of a trigger whose text is an ability its permanent has only at a level it has not reached
        (`told.unreached`): of the permanent named, or of the one permanent of the seat's that the words fit."""
        if not rules.levels_hold_triggers(game):
            return []
        among = [source] if source is not None else [game.objects[i] for i in game.battlefield if game.objects[i].controller == seat]
        found = [(obj, gap) for obj in among if (gap := told.unreached(obj, self.card_lookup, text)) is not None]
        return [told.unreached_said(*found[0])] if len(found) == 1 else []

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
        # The table hears that it was declined; why is for the auditor, as a player at a real table says only "no".
        trigger = turn.trigger_handled(game, args["pending"])
        because = str(args.get("because") or "no reason given")
        return ops.Told(public=[f"{self._name(seat)} does not put a trigger on the stack: {trigger['text']}"],
                        private={seat: [f"Your reason, told to the auditor and to no other player: {because}"]},
                        judged=[f"Reason given to the auditor: {because}"])

    def _do_act(self, game: Game, seat: int, args: dict):
        if game.control.kind == "request" and any(r["id"] == game.control.detail["request"] and (r.get("mana_cost") or r.get("then") == "optional_draw") for r in game.requests):
            raise TableError("bad_answer", "Answer this choice directly. The table carries out the payment or draw with your answer.")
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
        turn.finish_resolution(game, args.get("card_to"), args.get("enters"))
        return ops.Told(public=[f"{item.source_name} ({self._name(seat)}) has resolved."])

    def _do_answer(self, game: Game, seat: int, args: dict):
        request = next((r for r in game.requests if r["id"] == args.get("request") and r["waiting"][:1] == [seat]), None)
        if request is None or (rules.answer_mutations(game) and game.control.detail.get("request") != request["id"]):
            raise TableError("no_such_request", "No question is waiting for your answer with that id.")
        value = args.get("answer")
        own = args.get("mutations") if rules.answer_mutations(game) else None
        if own and (request.get("mana_cost") or request.get("then") == "optional_draw" or "commander" in request):
            raise TableError("bad_answer", "Answer this choice directly. The table carries it out with your answer.")
        result = ops.apply_batch(game, self.dice, seat, own, replaying=self._replaying, own_only=True) if own else ops.Told()
        if own and game.control.detail.get("request") != request["id"]:
            raise TableError("bad_answer", "These changes ask another player to choose. Make them with act, then answer after that choice.")
        result.public.insert(0, f"{self._name(seat)} answers {request['prompt']!r}: {value!r}")
        if request.get("mana_cost") and value == "pay":
            result.public.extend(payment.pay_choice(game, seat, args, request["mana_cost"], self.card_lookup, replaying=self._replaying))
        elif "mana_sources" in args or ("payment" in args and rules.payment_choices(game)):
            raise TableError("bad_answer", "Only a pay answer to a mana payment question takes mana sources.")
        if self.gated and (own or request.get("mana_cost") or request.get("then") == "optional_draw"):
            game.audit_pending = True
        turn.answer(game, seat, request, value)
        return result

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

    def _do_concede(self, game: Game, seat: int, args: dict):
        mutations.eliminate(game, seat, "conceded", reason="conceded")
        return ops.Told(public=[f"{self._name(seat)} concedes."])

    def _do_say(self, game: Game, seat: int, args: dict):
        text = str(args.get("text", "")).strip()
        if not text:
            raise TableError("empty", "Say something.")
        to = [ops.seat_number(game, s) for s in args.get("to", [])]
        address = f" (to {', '.join(game.seats[s].name for s in to)})" if to else ""
        result = ops.Told(public=[f"{self._name(seat)}{address}: {text}"])
        if (rules.answer_mutations(game) and game.control.kind == "resolution" and seat in game.control.seats
                and any(other != seat for other in to)):
            result.secretly([seat], "You still control this resolution. If a recipient needs to choose or act, use request_choice "
                            "as the last mutation in resolve. They can search their library, move cards, or shuffle with their answer.")
        return result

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
