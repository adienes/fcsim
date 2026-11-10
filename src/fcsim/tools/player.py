"""The tools a player's agent gets, bound to one seat. The descriptions are the agent's manual."""

from __future__ import annotations

import copy

from ..cards import CardDatabase
from ..rules import RulesError, RulesReference
from ..table import Table, ops
from . import scripting

_HANDLE = {"type": "string"}  # a handle, such as "c12": the system prompt says what handles are
_TARGETS = {"type": "array", "description": "Each is {\"object\": handle}, {\"seat\": number} or {\"stack_item\": handle}.", "items": {"type": "object"}}
_HANDLES = {"type": "array", "items": _HANDLE}
# A payment as `table.payment` takes it. What the table charged by itself and what it left owed come back in `log` and `lints`.
_PAYMENT = {"type": ["string", "object"],
            "description": "\"auto\": the table chooses what to tap; pay so unless you have a reason to choose. Or an object: `tap`, handles of "
            "the permanents you tap, and `pool`, mana from your pool (\"RR\"), checked against the cost, colors included; `sacrifice` and "
            "`discard`, handles of what you give up for an additional cost, which the table carries out (`auto` true beside them: it "
            "chooses the mana); `note`, whatever else pays or changes the cost: the sums are then the auditor's. The table pays what a "
            "mana ability costs beside the tap (a Treasure sacrificed, life, a Talisman's damage): never do that by hand as well. `log` "
            "says what was charged, `lints` what is still yours to pay.",
            "properties": {"tap": _HANDLES, "pool": {"type": "string"}, "sacrifice": _HANDLES, "discard": _HANDLES, "auto": {"type": "boolean"},
                           "note": {"type": "string"}}}
_AS_CAST = {"targets": {"type": "array", "items": {"type": "object"}, "description": "As for cast."},
            "payment": {"type": ["string", "object"], "description": "As for cast."}}
_ENTERS = {"type": "object", "description": "How a permanent enters: {\"tapped\": true, \"counters\": {\"+1/+1\": 2}, \"attached_to\": handle}."}
# The mutation manual is the table's own, written from the registry that checks a mutation's arguments (`ops.manual`); what
# follows it here is advice on using them that no single mutation's line can give.
MUTATIONS = ops.manual() + """
State-based actions are yours to carry out, except what the table does itself (it removes a player who has lost, sends a commander \
home, and destroys a creature with lethal damage when it knows its numbers): look before you move a creature that may \
already have gone."""


def _tool(name: str, description: str, properties: dict | None = None, required: tuple[str, ...] = ()) -> dict:
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties or {}, "required": list(required)}}


_BATCH = {"type": "array", "items": {"type": "object"}}  # a list of mutations, which `resolve` describes
_STEP = {"type": "string", "enum": ["draw", "main1", "begin_combat", "declare_attackers", "declare_blockers",
                                    "combat_damage", "end_combat", "main2", "end", "cleanup"]}
_HOLD = {"type": "boolean", "description": "Give false only to hold priority and put something more on the stack above this."}
_THEN_PASS = {"type": "boolean", "description": "Pass priority straight after."}
_THEN_UNTIL = {"type": "string", "enum": _STEP["enum"][4:], "description": "Pass straight after, and keep passing until this step."}
_POLICIES = ["ask", "ask_everything", "pass_unless_targeted", "pass_always"]
PLAYER_TOOLS = [
    _tool("get_view", "Everything you may see, as data: the turn, `pen` (whom the table waits for), every zone, the stack, triggers and "
          "questions waiting for you, continuing effects, warnings. Call it only for what your briefing and results do not show."),
    _tool("get_log", "What has happened, as the table saw it, with what was private to you.",
          {"since": {"type": "integer", "description": "First event number wanted; use the last `next`."}}),
    _tool("lookup_card", "Oracle text, type, cost and official rulings for a card by name.", {"name": {"type": "string"}}, ("name",)),
    _tool("lookup_rule", "The Comprehensive Rules by rule number (\"117.3c\"), glossary term or search phrase.", {"query": {"type": "string"}}, ("query",)),
    _tool("pass_priority", "Pass priority. When all players pass in succession the top of the stack resolves, or with an empty stack "
          "the game moves to the next step. `until` keeps passing for you up to that later step of this turn (through combat it attacks "
          "with nothing; \"cleanup\" ends your turn): the stack resolves on the way, and only something new that is yours to decide "
          "stops you.",
          {"until": _STEP,
           "notes": {"type": "string", "description": "Replace your notes first, as write_notes does."},
           "policy": {"type": "string", "enum": _POLICIES,
                      "description": "Set first what you are asked about on other players' turns, until your next turn begins. \"ask\" (the "
                      "default): every spell and activated ability, and a trigger that targets you or yours. \"ask_everything\": every "
                      "trigger too. \"pass_unless_targeted\": only what targets you or yours. \"pass_always\": nothing (tapped out, or "
                      "nothing to respond with). Blocks, triggers and questions always come to you."},
           "hold_for_end_step": {"type": "boolean", "description": "With `policy`: you hold something for the end step of the turn before "
                                 "yours, and are given priority there."}}),
    _tool("play_land", "Play a land from your hand, or from anywhere else an effect lets you play it, with `because` naming that effect. "
          "It uses your land play for the turn.", {"card": _HANDLE, "enters": _ENTERS, "because": {"type": "string"}}, ("card",)),
    _tool("cast", "Cast a spell: it goes on the stack, and priority is passed for you so that it resolves if nobody responds. With "
          "`resolves` \"auto_permanent\" (only for a permanent that enters with nothing to decide: not tapped, no counters, choices or "
          "copy) it enters by itself; otherwise the table waits for you to `resolve` it. A spell an effect has you cast while it "
          "resolves (cascade) is cast with this too.",
          {"card": _HANDLE, "targets": _TARGETS, "payment": _PAYMENT, "x": {"type": "integer"},
           "modes": {"type": "array", "items": {"type": "string"}},
           "text": {"type": "string", "description": "What the spell will do as cast, including how damage is divided."},
           "resolves": {"type": "string", "enum": ["auto_permanent"]}, "face_down": {"type": "boolean"}, "pass": _HOLD,
           "because": {"type": "string", "description": "Only for a cast the table would not expect, naming the effect that allows it: "
                       "from anywhere but your hand or command zone (flashback, \"you may play it this turn\"); at instant speed for a "
                       "card that is no instant and has no flash; while another spell resolves (the payment's `note` then says what is "
                       "or is not paid)."}}, ("card",)),
    _tool("activate", "Activate an ability of a permanent. A mana ability (`mana_ability` true) does not use the stack: the table taps or "
          "sacrifices its source as the ability says, and adding the mana (the `mana` mutation) is yours. Anything else goes on the "
          "stack, and priority is passed for you so that it resolves if nobody responds.",
          {"source": _HANDLE, "ability": {"type": "string", "description": "The ability's text."}, **_AS_CAST,
           "x": {"type": "integer"}, "mana_ability": {"type": "boolean"}, "pass": _HOLD}, ("source", "ability")),
    _tool("add_trigger", "Put a triggered ability of yours on the stack. Once no other trigger of yours is waiting, priority is passed for "
          "you so that it resolves if nobody responds. For a trigger the table has waiting, give its handle in `pending`; one that says "
          "it triggered several times stands for that many, and each call puts one of them on the stack. One the table does not list, "
          "named by `source` and `text`, goes on beside the waiting ones. For a trigger marked \"script: yes\", `script` gives its "
          "whole effect in the table's own operations and the table resolves it by itself: "
          + scripting.VOCABULARY + ".",
          {"source": _HANDLE, "text": {"type": "string"}, "targets": _AS_CAST["targets"], "pending": {"type": "string"},
           "script": {"type": "array", "items": {"type": "object"}}, "pass": _HOLD}),
    _tool("skip_trigger", "Decline a waiting trigger: a \"may\" you do not want, one whose condition is false, or all that is left of one "
          "that triggered several times.", {"pending": {"type": "string"}, "because": {"type": "string"}}, ("pending", "because")),
    _tool("resolve", "Carry out the effect of your spell or ability that is resolving, in one call or in several (draw, see the cards, "
          "then choose). With `finish` true the resolution ends once these mutations are made (none if nothing is left to do): a "
          "spell's card goes to `card_to`, \"graveyard\" by default or \"battlefield\" for a permanent (with `enters`), and `pass` "
          "true then passes priority. " + MUTATIONS,
          {"mutations": {**_BATCH, "description": "A list of mutations."}, "finish": {"type": "boolean"}, "card_to": {"type": "string"},
           "enters": {"type": "object", "description": "As for play_land."},
           "pass": {"type": "boolean", "description": "With `finish`: pass priority after, to let the rest of the stack resolve or when "
                    "you are done on another player's turn. With the stack empty on your own turn a pass ends the step."}}),
    _tool("act", "Change the table outside a resolution: a special action, a state-based action, a cost, a correction, a step the "
          "table handed you. `because` must name the rule or effect. The mutations are those of `resolve`. While a question waits for "
          "your answer, only what is yours: your cards, permanents, life, counters and mana.",
          {"mutations": _BATCH, "because": {"type": "string"}}, ("mutations", "because")),
    _tool("finish_step", "You have finished a step the table handed you (a held untap or draw, the cleanup discard, a correction)."),
    _tool("declare_attackers", "Declare attackers; an empty list attacks with nothing. From your main phase, priority is passed for you "
          "first to reach the step. Attackers are tapped unless `tap` is false (vigilance). A tapped creature, one with defender and "
          "one that arrived this turn without haste are refused unless `because` names the effect that lets it attack. With `until` "
          "\"main2\" the whole combat is this one call: blocks are declared, the table deals the damage it works out, and you are stopped "
          "only if something goes on the stack or the damage needs a decision of yours.",
          {"pass": _THEN_PASS, "until": _THEN_UNTIL, "because": {"type": "string"}, "attacks": {"type": "array", "items": {"type": "object"},
                       "description": "Each is {\"attacker\": handle, \"target\": {\"seat\": n} or {\"object\": planeswalker handle}, \"tap\"?: false}."}}),
    _tool("declare_blockers", "Declare blockers; an empty list blocks nothing. A block the table knows to be illegal (a tapped blocker, a "
          "flier blocked without flying or reach, a creature that can't block or can't be blocked) is refused unless `because` names "
          "the effect that allows it.",
          {"because": {"type": "string"}, "blocks": {"type": "array", "items": {"type": "object"}, "description": "Each is {\"blocker\": handle, \"attacker\": handle}."}}),
    _tool("combat_damage", "As the attacking player, deal this combat damage step's damage: send `as_proposed` true or `assignments`. "
          "With priority after your attack is declared, it first passes for you to reach the step. `as_proposed` deals exactly what the "
          "table worked out from power, toughness and keywords: it moves the creatures that die, gains lifelink life and handles a "
          "first-strike step. Give `assignments` only when a card changes how this combat's damage works (prevention, protection, "
          "another division among blockers); an empty list deals none. The table updates life, marked damage, commander damage and the "
          "counters of infect and toxic from them: never repeat those as mutations. `then` is for what follows that the table did not do.",
          {"as_proposed": {"type": "boolean"}, "assignments": {"type": "array", "items": {"type": "object"},
                           "description": "Each is {\"source\": handle, \"target\": {\"seat\": n} or {\"object\": handle}, \"amount\": n}."},
           "then": _BATCH, "another_step": {"type": "boolean", "description": "After a first-strike step you dealt by hand."},
           "pass": _THEN_PASS, "until": _THEN_UNTIL}),
    _tool("answer", "Answer a question another player's effect asks you (QUESTIONS FOR YOU). `mutations`: what your choice has you do "
          "with what is yours (a card discarded, a permanent sacrificed, life paid), made as your own `act` before the answer.",
          {"request": {"type": "string"}, "answer": {}, "mutations": _BATCH}, ("request", "answer")),
    _tool("say", "Say something to the table; everyone sees it. Players you name in `to` answer at once, in `replies`; a few times a "
          "turn at most.",
          {"text": {"type": "string"}, "to": {"type": "array", "items": {"type": "integer"}}}, ("text",)),
    _tool("contest", "Only when woken to correct the table and sure the auditor is wrong: say why, quoting the card or the rule. A judge "
          "rules, finally. Do not correct and contest both. After three lost contests or disputes you may raise no more.", {"reason": {"type": "string"}}, ("reason",)),
    _tool("dispute", "Say that another player broke the rules or carried an effect out wrongly: what and why, with the event number "
          "if you have it. The auditor answers in public at its next audit; if it agrees, the player puts it right. For rules "
          "errors, not strategy.", {"claim": {"type": "string"}, "event": {"type": "integer"}}, ("claim",)),
    _tool("write_notes", "Replace your private notes: your plans and your read of the table. Every briefing gives them back to you.",
          {"text": {"type": "string"}}, ("text",)),
    _tool("concede", "Leave the game."),
]
# The calls a step of a plan can be: everything that acts at the table. Looking something up is done before planning.
STEP_TOOLS = frozenset(t["name"] for t in PLAYER_TOOLS) - {"get_view", "get_log", "lookup_card", "lookup_rule", "contest", "dispute", "concede"}
PLAN = _tool("plan", "Everything you have decided to do, as one call: an ordered list of steps, each one of your other tools with its "
             "arguments, made one after another exactly as if you had called them. It stops, and says where and why, at a step the "
             "table refuses, when the table stops waiting for you, and after a step that showed you something new (a card, a random "
             "outcome, another player acting): the later steps were written without knowing it. Nothing after the stop is made: go on "
             "from the result, which gives what each step told you and the table as it stands, with a new plan.",
             {"steps": {"type": "array", "description": "In order. Each is {\"tool\": name, \"args\": {...}} with the arguments that tool takes.",
                        "items": {"type": "object", "properties": {"tool": {"type": "string", "enum": sorted(STEP_TOOLS)}, "args": {"type": "object"}},
                                  "required": ["tool"]}}}, ("steps",))
# What a seat deciding on its opening hand in a session is given: that question is otherwise asked with no tools at all.
OPENING_TOOLS = [
    PLAYER_TOOLS[0], PLAYER_TOOLS[2],
    _tool("mulligan", "Shuffle your hand into your library and draw seven. The first mulligan is free."),
    _tool("keep", "Keep your hand. After more than one mulligan, `bottom` lists one card for each mulligan after the first.",
          {"bottom": {"type": "array", "items": _HANDLE}}),
]


class SeatTools:
    """One seat's tools for one wake. Table calls go through the wake, so a late or repeated
    call cannot act twice or on a corrected board."""

    def __init__(self, table: Table, seat: int, wake: str, *, database: CardDatabase | None = None,
                 rules: RulesReference | None = None, opening: bool = False):
        self.table, self.seat, self.wake, self.database, self.rules = table, seat, wake, database, rules
        self.calls: list[dict] = []
        self._answered: dict[str, dict] = {}
        # One list for every wake of every seat, so that a model's cache of it is shared; only the opening hand has its own.
        self.definitions = [t for t in (OPENING_TOOLS if opening else [PLAN, *PLAYER_TOOLS])
                            if (t["name"] != "lookup_card" or database) and (t["name"] != "lookup_rule" or rules)]

    def call(self, request_id: str, name: str, arguments: dict, *, within: str | None = None) -> dict:
        """One call. `within` names the plan a call is a step of, for the record of what the model itself asked for."""
        if name == "lookup_card":
            card = self.database.find(str(arguments.get("name", "")))
            if card is None:
                hint = ", ".join(self.database.suggest(str(arguments.get("name", ""))))
                result = {"error": {"code": "unknown_card", "message": "No such card." + (f" Did you mean: {hint}?" if hint else "")}}
            else:
                result = {"name": card.name, "mana_cost": card.mana_cost, "mana_value": card.mana_value,
                          "faces": [{k: v for k, v in {**vars(face), "oracle_text": "\n".join(card.reading(face))}.items() if v not in (None, "")} for face in card.faces],
                          "color_identity": list(card.color_identity), "rulings": self.database.rulings(card)[-8:]}
        elif name == "lookup_rule":
            try:
                result = self.rules.lookup_rule(str(arguments.get("query", "")), limit=5)
            except RulesError as error:
                result = {"error": {"code": "rules_error", "message": str(error)}}
        else:  # a request repeated (a retry over the wire) is answered as it was the first time, and acts once
            result = self._answered[request_id] = self._answered.get(request_id) or self._chained(request_id, name, dict(arguments))
        self.calls.append({"tool": name, "arguments": arguments, "error": (result.get("error") or {}).get("code"), **({"within": within} if within else {})})
        return result

    def begin_plan(self, arguments: dict) -> dict:
        """The record of a plan, as the one call the model made; the steps it stands for follow it, each marked `within`."""
        self.calls.append({"tool": "plan", "arguments": arguments, "error": None})
        return self.calls[-1]

    @property
    def round_trips(self) -> int:
        """The calls the model made itself: a plan is one, whatever it stood for."""
        return sum(1 for call in self.calls if not call.get("within"))

    def _chained(self, request_id: str, name: str, arguments: dict) -> dict:
        """One tool call that stands for the two or three the pilots made one after another in nearly every wake, each a
        round trip to the model of some three seconds: cast, activate or add_trigger then pass (unless told to hold);
        resolve then finish_resolution then pass; an attack or its damage then pass; write_notes and set_response_policy
        then pass. The table is called exactly as before, one explicit call each, so the journal holds what a player who
        made every call by hand would have left, and replays the same. A refusal of the first call is returned as it is;
        a later call the table refuses leaves what was done done, and the result says what was not (`refused`)."""
        call = lambda suffix, tool, args: self.table.call(self.wake, f"{request_id}{suffix}", tool, args)  # noqa: E731
        before = self._handles()
        if name in ("resolve", "act") and (found := self._searched(call, name, arguments)):
            if isinstance(found, dict):
                return found
            result = self._chained(request_id, name, arguments)
            return result if "error" in result else {**result, "searched": f"The table looked through your library for {', '.join(found)} and took what you named."}
        if name == "pass_priority":
            notes, policy, hold = arguments.pop("notes", None), arguments.pop("policy", None), arguments.pop("hold_for_end_step", None)
            if notes is not None and "error" in (done := call(":notes", "write_notes", {"text": str(notes)})):
                return done
            if policy is not None and "error" in (done := call(":policy", "set_response_policy",
                                                            {"policy": policy, **({"hold_for_end_step": hold} if hold is not None else {})})):
                return done
            result = self._enriched(call("", name, arguments), before)
            kept = " and ".join(what for what, given in (("notes", notes), ("response policy", policy)) if given is not None)
            # A pass the table refuses has still saved what came with it: one pilot, refused, planned again without its notes.
            return {**result, "kept": f"Your {kept} had been recorded before the pass was refused."} if "error" in result and kept else result
        if name == "answer":
            return self._enriched(own_part_and_answer(call, self.table, self.seat, arguments), before)
        if name == "resolve" and arguments.get("finish") and not arguments.get("mutations"):
            # Nothing left to do but finish: said as a resolve with no mutations, which the table refuses as an empty batch.
            name, arguments = "finish_resolution", {k: v for k, v in arguments.items() if k in ("card_to", "enters", "pass")}
        ignored = None
        if name == "add_trigger" and arguments.get("script"):
            # A script the table would refuse is left out before the call is made, and the trigger goes on the stack to be
            # resolved by hand: the refusal is decided by the trigger's text and the script alone, and cost a round trip each time.
            waiting = [t for t in self.table.view(self.seat)["waiting_triggers"] if t["seat"] == self.seat]
            named = next((t for t in waiting if t["handle"] == arguments.get("pending")), waiting[0] if len(waiting) == 1 else {})
            ignored = scripting.refusal(arguments.get("text") or named.get("text", ""), arguments["script"], arguments.get("targets"))
            if ignored:
                del arguments["script"]
        passes, finish, steps = arguments.pop("pass", None), arguments.pop("finish", False), []
        passes = passes if name in _PASSES else None
        until = arguments.pop("until", None) if name in _PASSES and _PASSES[name] == "asked" else None
        if name == "resolve" and finish:
            steps.append((":finish", "finish_resolution", {k: arguments.pop(k) for k in ("card_to", "enters") if k in arguments}, True))
        elif name == "resolve":
            passes = None  # a pass belongs to the end of a resolution, not to a part of it
        if name in _PASSES and (passes or until or (passes is None and _PASSES[name] == "default" and not arguments.get("mana_ability"))):
            steps.append((":pass", "pass_priority", {"until": until} if until else {}, bool(passes or until)))
        result = call("", name, arguments)
        if ignored and "error" not in result:
            result = {**result, "script_ignored": f"The trigger is on the stack without your script: {ignored}. Resolve it by hand when it resolves."}
        for suffix, tool, args, asked in steps if "error" not in result else []:
            pen = result.get("pen") or {}
            if self.seat not in (pen.get("seats") or []):
                # The pen has left this seat already: the table is passing for it up to a step it named before, or its part
                # is over. A pass asked for here has nothing left to do, and is no refusal: `combat_damage` with `until`
                # after a pass with the same `until` was told "made only in part", and the plan it was a step of stopped.
                break
            if not asked and pen.get("kind") != "priority":
                break  # passed by default only where a pass is what comes next: not inside a resolution, nor with triggers waiting
            then = call(suffix, tool, args)
            if "error" in then:
                result = {**result, "refused": f"`{tool}` was not made after it: {then['error'].get('message', '')}"} if asked else result
                break
            result = {**result, **{k: v for k, v in then.items() if k not in _LISTS}, **{k: [*result.get(k, []), *then.get(k, [])] for k in _LISTS
                                                                                     if k in result or k in then}}
        return self._enriched(result, before)

    def _searched(self, call, name: str, arguments: dict) -> list[str] | dict:
        """A search of the seat's own library, said as a `move` that names the card: by `from` {"zone": "library", "name":
        ...}, or by `obj` where a card of that name is nowhere the seat can see but in its library. The look that finds the
        card is made first, as the explicit call a player makes, and the name is written as the handle the card then has.
        Returns the names found, having rewritten `arguments`; none if nothing was searched for; the refusal if a card
        asked for is not there. A fetch land was three round trips, the first a refusal and the second a list of ninety
        cards: eight times in one game."""
        game, handles, me = self.table.game, self.table.handles[self.seat], self.seat
        library = [game.objects[i] for i in game.seats[me].library]

        def only_there(value) -> bool:
            """Named, and to be found only in the library: a name the seat can see elsewhere is the table's to read."""
            if not isinstance(value, str) or handles.resolve("c", value) is not None:
                return False
            seen = any(o.name.casefold() == value.casefold() and o.zone != "library" and o.addressable_by(me) and o.face_known_to(me) for o in game.objects.values())
            return not seen and any(o.name.casefold() == value.casefold() for o in library)

        def by_place(move: dict) -> bool:
            where = move.get("from")
            return isinstance(where, dict) and where.get("zone") == "library" and isinstance(where.get("name"), str) and where.get("seat", me) == me

        def asked(move: dict) -> list[tuple[str, int]]:
            """The cards a move asks the library for, each with how many of it."""
            if by_place(move):
                return [(move["from"]["name"], int(move["from"].get("count") or 1))]
            return [(value, 1) for value in (move.get("obj"), *(move.get("objs") or [])) if only_there(value)]

        def moves(mutations) -> list[dict]:
            return [inner for m in mutations if isinstance(m, dict) for inner in [m if m.get("op") == "move" else m.get("move")] if isinstance(inner, dict)] \
                if isinstance(mutations, list) else []
        if not any(asked(move) for move in moves(arguments.get("mutations"))):
            return []
        looked = call(":search", name, {"mutations": [{"op": "look", "from": {"seat": me, "zone": "library", "position": "top", "count": len(library)}}],
                                        **({"because": f"Searching my library: {arguments.get('because', '')}"[:400]} if name == "act" else {})})
        if "error" in looked:
            return looked
        left, found = list(library), []
        arguments["mutations"] = copy.deepcopy(arguments["mutations"])
        for move in moves(arguments["mutations"]):
            took: dict[str, list[str]] = {}
            for wanted, count in asked(move):
                cards = [o for o in left if o.name.casefold() == wanted.casefold()][:count]
                if not cards:
                    return {"error": {"code": "not_in_library", "message": f"You looked through your library, and no card called {wanted!r} is left in it. Nothing else was done."}}
                left = [o for o in left if o not in cards]
                took.setdefault(wanted.casefold(), []).extend(handles.of("c", o.id) for o in cards)
                found.append(wanted)
            if by_place(move):
                del move["from"]
                move["objs"] = [handle for taken in took.values() for handle in taken]
                continue
            for key in ("obj", "objs") if took else ():
                values = move.get(key)
                swapped = [took[v.casefold()].pop(0) if isinstance(v, str) and took.get(v.casefold()) else v for v in (values if isinstance(values, list) else [values])]
                if key in move:
                    move[key] = swapped if isinstance(values, list) else swapped[0]
        return list(dict.fromkeys(found))
    def _handles(self) -> tuple:
        game = self.table.game
        return set(game.objects), list(game.seats[self.seat].hand), [item.id for item in game.stack]

    def _enriched(self, result: dict, before: tuple) -> dict:
        """What a player would otherwise call get_view for straight after acting, which it did after every other
        resolution: the handles that are new. `moved` is every card that changed zones and that it may see, where it now
        is; `hand` and `stack` (top first) are given whole when they changed; and when the table now waits for this seat's
        triggers, or for it to resolve something, which."""
        if "ok" not in result or "waiting_triggers" in result:
            return result  # a view already shows them, and a refusal is told as it is
        game, pen, handles = self.table.game, result.get("pen") or {}, self.table.handles[self.seat]
        known, hand, stack = before
        mine = self.seat in (pen.get("seats") or [])
        fresh = [o for i, o in game.objects.items() if i not in known and o.zone != "hand" and o.face_known_to(self.seat)]
        if fresh:
            result = {**result, "moved": [{"handle": handles.of("c", o.id), "name": o.name, "zone": o.zone} for o in fresh[:40]]}
        if game.seats[self.seat].hand != hand:
            result = {**result, "hand": [{"handle": handles.of("c", i), "name": game.objects[i].name} for i in game.seats[self.seat].hand]}
        if [item.id for item in game.stack] != stack:
            result = {**result, "stack": [{"handle": handles.of("s", item.id), "source": item.source_name, "controller": item.controller}
                                          for item in reversed(game.stack)]}
        if pen.get("kind") == "triggers" and mine:
            waiting = [t for t in self.table.view(self.seat)["waiting_triggers"] if t.get("seat") == self.seat]
            if waiting:
                result = {**result, "waiting_triggers": [scripting.line(t) for t in waiting]}
        if pen.get("kind") == "resolution" and mine and game.resolution:
            item = game.resolution["item"]
            result = {**result, "resolving": {"source": item.source_name, **({"text": item.text} if item.text else {})}}
        return result


def own_part_and_answer(call, table: Table, seat: int, arguments: dict) -> dict:
    """An answer to another player's question, and with it what the answer has this seat do with what is its own (a
    permanent sacrificed, a card discarded, life paid): `call(suffix, tool, args)` makes each as that seat's own explicit
    call, the changes first as an `act`, which the table takes from a seat it is asking for what is that seat's own, then
    the answer. In one game nine choices were answered in words; the player who had asked was left to carry them out and
    could not name a card in another player's hand, so a discard was never made. Changes the table refuses are told as
    they are, and nothing is answered."""
    mine = arguments.get("mutations")
    made: dict = {}
    if mine:
        asked = next((q for q in table.view(seat)["questions"] if q["handle"] == arguments.get("request")), None)
        whose = f"{table.game.seats[asked['from']].name}'s question" if asked else "a question"
        made = call(":own", "act", {"mutations": mine, "because": f"My part of the answer to {whose}: {arguments.get('answer')}"[:400]})
        if "error" in made:
            return made
    result = call("", "answer", {key: value for key, value in arguments.items() if key != "mutations"})
    if "error" in result:
        return {**result, **({"refused": "Your changes were made, and the answer was not: answer again without `mutations`."} if "ok" in made else {})}
    return {**made, **result, **({key: [*made.get(key, []), *result.get(key, [])] for key in _LISTS if key in made or key in result})}


# The tools that can end with a pass of priority: by default, for what is put on the stack to resolve; or when asked.
_PASSES = {"cast": "default", "activate": "default", "add_trigger": "default",
           "resolve": "asked", "finish_resolution": "asked", "declare_attackers": "asked", "combat_damage": "asked"}
_LISTS = ("log", "private", "values", "lints", "shown")  # what each call of a chain told, told together
