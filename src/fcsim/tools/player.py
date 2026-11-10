"""The tools a player's agent gets, bound to one seat. The descriptions are the agent's manual."""

from __future__ import annotations

from ..cards import CardDatabase
from ..rules import RulesError, RulesReference
from ..table import Table
from . import scripting

_HANDLE = {"type": "string", "description": "A handle, such as \"c12\"."}
_TARGETS = {"type": "array", "description": "Each is {\"object\": handle}, {\"seat\": number} or {\"stack_item\": handle}.", "items": {"type": "object"}}
_PAYMENT = {"type": "object", "description": "`tap`: permanents you control to tap for the cost. `pool`: mana spent from your mana pool (\"RR\"). "
            "The table checks that together they make the cost, colors included. `note`: anything else (life paid, a card discarded, a "
            "Treasure sacrificed, a cost reducer); with a note the sums are the auditor's to check.",
            "properties": {"tap": {"type": "array", "items": _HANDLE}, "pool": {"type": "string"}, "note": {"type": "string"}}}
_AS_CAST = {"targets": {"type": "array", "items": {"type": "object"}, "description": "As for cast."},
            "payment": {"type": "object", "description": "As for cast."}}
_ENTERS = {"type": "object", "description": "How a permanent enters: {\"tapped\": true, \"counters\": {\"+1/+1\": 2}, \"attached_to\": handle}."}
MUTATIONS = """\
A mutation is one object, {"op": name, ...}; a list of them is applied all at once or not at all. Objects are named by handle \
with `obj` (one) or `objs` (several), or by place with `from`: {"seat": n, "zone": "library", "position": "top" | "bottom", \
"count": k} or {"seat": n, "zone": "hand", "position": "random", "count": k}. Reaching into another player's hand or library \
needs a `because` naming the effect. The mutations:
move {obj|objs|from, to: zone, position?: "top"|"bottom" (library), controller?, enters?, face_down?, reveal?, stay? (your \
own commander only: it stays there instead of going to the command zone)}: zones are library, hand, graveyard, exile, command, \
battlefield, stack. Cards go to their owner's zones; a token that leaves the battlefield is gone; the card gets a new handle.
tap / untap {objs} · counters {obj | seat, kind, delta | set} · life {seat, delta | set} · damage {obj, amount}
create_token {token: {name, types, power, toughness, text}, count?, controller?, enters?, copy_of?: handle}
attach {obj, host: handle | null} · annotate {obj, text, expires?: "eot"} · clear_annotations {obj}
set_controller {obj, controller} · face {obj, face_down?, transformed?} · phase {obj, out}
draw {seat?, count} · mill {seat?, count} · shuffle {seat?} · discard_random {seat?, count}
look {from | seat (a whole hand), viewers?: [seats], because?}: the viewers, by default you, learn the cards
reveal {obj | objs | from | seat (a whole hand)}: everyone learns the cards
roll {sides, count} · flip_coin {count} · designate {key: "monarch" and the like, seat | null}
commander_damage {seat, commander: handle, amount | set}: only for damage the table did not count itself · eliminate {seat, reason}
extra_turn {seat?} · extra_combat · extra_step {step, count?} (this turn, yours) · end_turn · skip_step {step} · remove_from_stack {item: handle}
mana {add: "RRG", until?: "step" | "end_of_combat" | "end_of_turn" | "kept", seat?}: mana made and not spent at once goes into \
your mana pool, which everyone sees; spend it with `pool` in a payment. It empties as the step ends unless `until` says the \
effect keeps it longer. `remove` takes mana out; `keep` (with `colors`?) makes what is in your pool last: "until end of turn, \
you don't lose unspent red mana" is {keep: "end_of_turn", colors: "R"}.
delay {step, text, whose?: "mine" | seat}: a delayed trigger ("return it at the beginning of the next end step"); the table \
puts it in front of you when that step next begins, on anyone's turn unless `whose` says otherwise. Steps: upkeep, draw, main1, \
begin_combat, end_combat, main2, end.
request_choice {seats, prompt, options?}: asks other players what an effect makes them choose. It must be last in its list; \
you are woken again with the answers.
Use annotate for effects that live on no card ("gets +3/+3 until end of turn", expires "eot"). State-based actions are yours \
to carry out, except that the table destroys a creature with lethal damage or no toughness left when it knows the creature's \
numbers and nothing in play speaks of prevention, regeneration or indestructibility: look before you move a creature that may \
already have gone."""


def _tool(name: str, description: str, properties: dict | None = None, required: tuple[str, ...] = ()) -> dict:
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties or {}, "required": list(required)}}


_BATCH = {"type": "array", "items": {"type": "object"}, "description": "A list of mutations."}
_STEP = {"type": "string", "enum": ["draw", "main1", "begin_combat", "declare_attackers", "declare_blockers",
                                    "combat_damage", "end_combat", "main2", "end", "cleanup"]}
_HOLD = {"type": "boolean", "description": "Give false only to hold priority and put something more on the stack above this."}
_THEN_PASS = {"type": "boolean", "description": "Pass priority straight after."}
_THEN_UNTIL = {**_STEP, "description": "Pass priority straight after and keep passing until this step."}
_POLICIES = ["ask", "ask_everything", "pass_unless_targeted", "pass_always"]
_SCRIPT = ("counters {on, kind, delta}; life {who, delta}; draw {who, count}; mill {who, count}; create_token {token, count}; move {what, to}; "
           "tap {what}; untap {what}; delay {step, text, script}. `what` is \"self\"; `on` is \"self\", \"each_creature_you_control\", "
           "\"each_other_creature_you_control\" or a player; a player is \"you\", \"each_opponent\", \"each_player\" or \"that_player\" (whom the "
           "trigger was about); a count or delta may be \"that_many\"; `to` is battlefield, graveyard, exile, hand or command")
PLAYER_TOOLS = [
    _tool("get_view", "Everything you may see, as data: the turn, `pen` (whom the table waits for), each player's life and zones, the "
          "battlefield, the stack, your hand, triggers and questions waiting for you, continuing effects, warnings. Your briefing and each "
          "result already tell you this: call it only for what they do not show."),
    _tool("get_log", "What has happened, as the table saw it, with what was private to you.",
          {"since": {"type": "integer", "description": "First event number wanted; use the last `next`."}}),
    _tool("lookup_card", "Oracle text, type, cost and official rulings for a card by name.", {"name": {"type": "string"}}, ("name",)),
    _tool("lookup_rule", "The Comprehensive Rules by rule number (\"117.3c\"), glossary term or search phrase.", {"query": {"type": "string"}}, ("query",)),
    _tool("pass_priority", "Pass priority. When every player passes in succession the top of the stack resolves, or with an empty stack "
          "the game moves to the next step. `until` keeps passing for you up to that later step of this turn, stopping if anything goes "
          "on the stack (through combat it attacks with nothing); \"cleanup\" ends your turn.",
          {"until": _STEP,
           "notes": {"type": "string", "description": "Replace your notes first, as write_notes does."},
           "policy": {"type": "string", "enum": _POLICIES,
                      "description": "Set first how the table asks you about other players' spells, until your next turn begins. \"ask\" (the "
                      "default): every spell and activated ability, and a triggered ability that targets you or yours. \"ask_everything\": "
                      "every triggered ability too. \"pass_unless_targeted\": only what targets you or yours. \"pass_always\": nothing; use it "
                      "when you are tapped out or hold nothing to respond with. Blocks, triggers and questions always come to you."},
           "hold_for_end_step": {"type": "boolean", "description": "With `policy`: you hold an instant, a flash card or an ability for the end "
                                 "step of the turn before yours, and are given priority there."}}),
    _tool("play_land", "Play a land from your hand, or from anywhere else an effect lets you play it, with `because` naming that effect. "
          "It uses your land play for the turn.", {"card": _HANDLE, "enters": _ENTERS, "because": {"type": "string"}}, ("card",)),
    _tool("cast", "Cast a spell: it goes on the stack, and priority is passed for you so that it resolves if nobody responds. With "
          "`resolves` \"auto_permanent\" (only for a permanent that enters with nothing to decide: not tapped, no counters, choices or "
          "copy) it enters by itself; otherwise the table waits for you to `resolve` it. A spell an effect has you cast while it "
          "resolves (cascade) is cast with this too, during the resolution. Never move a card to the stack yourself.",
          {"card": _HANDLE, "targets": _TARGETS, "payment": _PAYMENT, "x": {"type": "integer"},
           "modes": {"type": "array", "items": {"type": "string"}},
           "text": {"type": "string", "description": "What the spell will do as cast, including how damage is divided."},
           "resolves": {"type": "string", "enum": ["auto_permanent"]}, "face_down": {"type": "boolean"}, "pass": _HOLD,
           "because": {"type": "string", "description": "Only for a cast the table would not expect: the effect that lets you cast a card "
                       "from anywhere but your hand or command zone (flashback, \"you may play it this turn\"), or a card that is no instant "
                       "and has no flash outside your own main phase or with something on the stack, or any spell while another resolves "
                       "(then the payment's `note` says what is or is not paid)."}}, ("card",)),
    _tool("activate", "Activate an ability of a permanent. A mana ability (`mana_ability` true) does not use the stack; anything else "
          "goes on the stack, and priority is passed for you so that it resolves if nobody responds.",
          {"source": _HANDLE, "ability": {"type": "string", "description": "The ability's text."}, **_AS_CAST,
           "x": {"type": "integer"}, "mana_ability": {"type": "boolean"}, "pass": _HOLD}, ("source", "ability")),
    _tool("add_trigger", "Put a triggered ability of yours on the stack. Once no other trigger of yours is waiting, priority is passed for "
          "you so that it resolves if nobody responds. For a trigger the table has waiting, give its handle in `pending`; one that says "
          "it triggered several times stands for that many, and each call puts one of them on the stack. For a trigger marked "
          "\"script: yes\", `script` gives its whole effect in the table's own operations and the table resolves it by itself: "
          + _SCRIPT + ".",
          {"source": _HANDLE, "text": {"type": "string"}, "targets": _AS_CAST["targets"], "pending": {"type": "string"},
           "script": {"type": "array", "items": {"type": "object"}}, "pass": _HOLD}),
    _tool("skip_trigger", "Decline a waiting trigger: a \"may\" you do not want, one whose condition is false, or all that remain of one "
          "that triggered several times. Say why.", {"pending": {"type": "string"}, "because": {"type": "string"}}, ("pending", "because")),
    _tool("resolve", "Carry out the effect of your spell or ability that is resolving, in one call or in several (draw, see the cards, "
          "then choose). With `finish` true the resolution ends once these mutations are made (give none if nothing is left to do): a "
          "spell's card goes to `card_to`, \"graveyard\" by default or \"battlefield\" for a permanent (with `enters`), and `pass` "
          "true then passes priority. " + MUTATIONS,
          {"mutations": _BATCH, "finish": {"type": "boolean"}, "card_to": {"type": "string"}, "enters": _ENTERS,
           "pass": {"type": "boolean", "description": "With `finish`: pass priority after, when you will let the rest of the stack resolve "
                    "or are done on another player's turn. With the stack empty on your own turn a pass ends the step."}}),
    _tool("act", "Change the table outside a resolution: a special action, a state-based action, a cost, a correction, a step the "
          "table handed you. `because` must name the rule or effect. The mutations are those of `resolve`.",
          {"mutations": _BATCH, "because": {"type": "string"}}, ("mutations", "because")),
    _tool("finish_step", "You have finished a step the table handed you (a held untap or draw, the cleanup discard, a correction)."),
    _tool("declare_attackers", "Declare attackers; an empty list attacks with nothing. From your main phase, priority is passed for you "
          "first to reach the step. Attackers are tapped unless `tap` is false (vigilance). A tapped creature, one with defender, and "
          "one that arrived this turn without haste are refused unless `because` names the effect that lets it attack. With `until` "
          "\"main2\" the whole combat is this one call: blocks are declared, the table deals the damage it works out, and you are stopped "
          "only if something goes on the stack or the damage needs a decision of yours.",
          {"pass": _THEN_PASS, "until": _THEN_UNTIL, "because": {"type": "string"}, "attacks": {"type": "array", "items": {"type": "object"},
                       "description": "Each is {\"attacker\": handle, \"target\": {\"seat\": n} or {\"object\": planeswalker handle}, \"tap\"?: false}."}}),
    _tool("declare_blockers", "Declare blockers; an empty list blocks nothing. A tapped blocker, and one without flying or reach against "
          "a flier, are refused unless `because` names the effect that allows it.",
          {"because": {"type": "string"}, "blocks": {"type": "array", "items": {"type": "object"}, "description": "Each is {\"blocker\": handle, \"attacker\": handle}."}}),
    _tool("combat_damage", "As the attacking player, deal this combat damage step's damage. The table shows what it worked out from each "
          "creature's power, toughness and keywords, and `as_proposed` true deals exactly that: it moves the creatures that die, gains "
          "lifelink life and handles a first-strike step. Give `assignments` yourself only when a card changes how this combat's damage "
          "works (prevention, protection, another division among blockers). The table updates life, marked damage and commander damage "
          "from them, so never repeat those as mutations; `then` is for what follows that the table did not do.",
          {"as_proposed": {"type": "boolean"}, "assignments": {"type": "array", "items": {"type": "object"},
                           "description": "Each is {\"source\": handle, \"target\": {\"seat\": n} or {\"object\": handle}, \"amount\": n}."},
           "then": _BATCH, "another_step": {"type": "boolean", "description": "After a first-strike step you dealt by hand."},
           "pass": _THEN_PASS, "until": _THEN_UNTIL}),
    _tool("answer", "Answer a question another player's effect asks you (from QUESTIONS FOR YOU).",
          {"request": {"type": "string"}, "answer": {}}, ("request", "answer")),
    _tool("say", "Say something to the table; everyone sees it. Deals are not binding. Players you name in `to` answer at once, in "
          "`replies`; a few times a turn at most.",
          {"text": {"type": "string"}, "to": {"type": "array", "items": {"type": "integer"}, "description": "Seats addressed."}}, ("text",)),
    _tool("contest", "Only when you have been woken to correct the table and are sure the auditor is wrong: say why, quoting the card "
          "or the rule. A judge rules, and the ruling is final: if it goes against you, you make the correction. Do not correct and "
          "contest both. After three lost contests or disputes you may raise no more.", {"reason": {"type": "string"}}, ("reason",)),
    _tool("dispute", "Say that another player broke the rules or carried an effect out wrongly: what and why, with the event number "
          "if you have it. The auditor answers at its next audit, in public; if it agrees, the player puts it right. For rules "
          "errors, not for strategy.", {"claim": {"type": "string"}, "event": {"type": "integer"}}, ("claim",)),
    _tool("write_notes", "Replace your private notes: your plans and your read of the table. Every briefing gives them back to you.",
          {"text": {"type": "string"}}, ("text",)),
    _tool("concede", "Leave the game."),
]
# The calls a step of a plan can be: everything that acts at the table. Looking something up is done before planning.
STEP_TOOLS = frozenset(t["name"] for t in PLAYER_TOOLS) - {"get_view", "get_log", "lookup_card", "lookup_rule", "contest", "dispute", "concede"}
PLAN = _tool("plan", "Everything you have decided to do, as one call: an ordered list of steps, each one of your other tools with its "
             "arguments, made for you one after another exactly as if you had called them. The plan stops, and says where and why, "
             "at a step the table refuses; when the table stops waiting for you (another player responds, the turn ends); and after a "
             "step that showed you something new (a card drawn, looked at, revealed, milled or searched for; a shuffle, a coin, a die; "
             "another player acting), because the later steps were written without knowing it. Nothing after the stop is made. The "
             "result gives what each step told you and the table as it now stands: go on from there with a new plan.",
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
                          "faces": [{k: v for k, v in vars(face).items() if v not in (None, "")} for face in card.faces],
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
        if name == "pass_priority":
            notes, policy, hold = arguments.pop("notes", None), arguments.pop("policy", None), arguments.pop("hold_for_end_step", None)
            if notes is not None and "error" in (done := call(":notes", "write_notes", {"text": str(notes)})):
                return done
            if policy is not None and "error" in (done := call(":policy", "set_response_policy",
                                                            {"policy": policy, **({"hold_for_end_step": hold} if hold is not None else {})})):
                return done
            return self._enriched(call("", name, arguments), before)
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
            if not asked and (pen.get("kind") != "priority" or self.seat not in (pen.get("seats") or [])):
                break  # passed by default only where a pass is what comes next: not inside a resolution, nor with triggers waiting
            then = call(suffix, tool, args)
            if "error" in then:
                result = {**result, "refused": f"`{tool}` was not made after it: {then['error'].get('message', '')}"} if asked else result
                break
            result = {**result, **{k: v for k, v in then.items() if k not in _LISTS}, **{k: [*result.get(k, []), *then.get(k, [])] for k in _LISTS
                                                                                     if k in result or k in then}}
        return self._enriched(result, before)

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


# The tools that can end with a pass of priority: by default, for what is put on the stack to resolve; or when asked.
_PASSES = {"cast": "default", "activate": "default", "add_trigger": "default",
           "resolve": "asked", "finish_resolution": "asked", "declare_attackers": "asked", "combat_damage": "asked"}
_LISTS = ("log", "private", "values", "lints", "shown")  # what each call of a chain told, told together
