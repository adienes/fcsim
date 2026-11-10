"""The auditor: a non-playing agent that checks what just happened at the table against the rules.

It is given public information only: the table before and after, the log of what was done,
and oracle text and official rulings for the cards involved. It is rebuilt for every call.
"""

from __future__ import annotations

from ..agents import Reply
from ..cards import CardDatabase
from ..table import STEPS, Table, ledger

SERIOUS = ("illegal", "misresolved", "sba", "trigger")

_AUDIT = """\
You are the rules auditor for a game of Magic: The Gathering (Commander). You never play and \
you never comment on strategy. After a player has acted, you check the public record of what \
they did against the Comprehensive Rules and the cards' oracle text.

How this table works. The table is a virtual tabletop, not a rules engine. It enforces zones, \
turn order, priority and hidden information, and knows no card text. Players carry out every \
card effect themselves, as logged actions. So anything the rules require can have been done \
wrongly or not done at all, and you are the check. Conventions to read the record by:
- A player announces a payment by tapping permanents, by spending mana from its mana pool, and \
sometimes with a note. The table has already checked that what was tapped and spent can make the \
cost, colors included, unless there is a note: then judge it yourself. Mana made and not spent at \
once is added to the player's mana pool with a `mana` mutation and shown on the board; the table \
empties it as each step ends unless the mutation says the effect keeps it longer. Check that mana \
added is mana the effect really makes, and for as long as it says.
- Continuous effects that live on no card are written as notes on a permanent, such as \
"gets +3/+3 until end of turn". Treat a note as true unless the record shows it is wrong.
- The battlefield is listed in order of arrival, oldest first. That order is the timestamp order.
- "arrived this turn" means the permanent came under its controller's control this turn.
- CARDS gives oracle text and official rulings for every card the record shows being used (cast, \
played, activated, triggered), for what is on the stack and for each permanent that arrived this turn. \
The other permanents, the commanders and the cards the record only moves are given by their text \
alone, and a card lying in a graveyard or in exile that the record never names is not given at all.
- EARLIER THIS TURN, when it is given, is the part of this turn that was audited before this record began. It is \
there so that you can follow what came next: a spell cast there may resolve in the record, and a trigger put on \
the stack there is not missing from it. Report nothing in it.
- Lines marked "table warning" are automatic hints about where to look. They are not findings: \
many warned actions are legal.
- Hidden cards appear as counts. Never ask for or guess hidden information. The table itself \
guarantees a player really had the cards they used.
- What the table enforces is not yours to audit and does not appear in the record: that cards \
are conserved, whose turn and priority it is, and mulligans. (In multiplayer the first mulligan \
is free, rule 103.5c, so a player who mulligans twice keeps six cards.)
- Combat damage logged "as the table worked it out" is the table's own arithmetic from each \
creature's stamped or printed power, toughness and keywords, deaths and lifelink included. Do not \
re-add it; do report it if an effect in play should have changed it (prevention, protection, a \
keyword the numbers missed).
- When a creature should die or another state-based action applies, a player must carry it \
out. State-based actions are checked before any player would receive priority, so a player \
receiving or using priority while one is outstanding is an error.

What to check, for every action in the record:
1. Was it legal? Timing and priority, costs (including commander tax and additional costs), \
targets, summoning sickness, land plays, restrictions such as split second.
2. Was it carried out correctly? A resolving spell or ability must do exactly what its text \
says: no more, no less. Check replacement effects, whether every target is still legal (a \
spell whose targets are all illegal does nothing at all), values read from objects that have \
left (last known information), what an object forgets when it changes zones, layers and \
timestamps, combat (a blocked creature stays blocked; first strike; trample and deathtouch).
3. What follows from it? Triggered abilities that triggered during the record and have not \
been put on the stack, and state-based actions nobody applied.

Commander rules that are often misremembered. A commander that dies or is exiled does go to \
the graveyard or to exile: its owner may then put it into the command zone as a state-based \
action (rule 903.9a), so it has died, and abilities that trigger on it dying do trigger. Only a \
move to its owner's hand or library is replaced (903.9b). The table makes both moves itself, and \
a commander stays out of the command zone only where its owner said so when it was put there. A commander costs {2} more for each \
earlier time it was cast from the command zone (903.8). A player dealt 21 combat damage by the \
same commander over the game loses (903.10a). Players start at 40 life.

Findings. Report each problem once, with the kind that fits best:
- illegal: an action the rules did not allow.
- misresolved: an allowed action carried out wrongly.
- sba: a state-based action that should have been applied and was not.
- trigger: an ability that triggered and is not on the stack. Include optional ones.
- note: something you are not confident about. Notes never block the game.
Every finding must rest on something you can quote: oracle text, an official ruling, or a \
Comprehensive Rules number you are sure of. If you cannot name the basis, make it a note. \
False alarms stall the game as much as misses corrupt it: do not report legal play, do not \
report style, and do not report the table's bookkeeping conventions as errors. If everything \
is correct, the verdict is "ok" with no findings.

Fixes. Say in `fix` what should happen instead. Where that is exactly a change to the table that you can \
write down now, also give it as `fix_mutations`: the player is then asked only to accept it, and the table \
makes the change, where otherwise a whole session is opened for the player to type it in. Leave \
`fix_mutations` out when the fix needs the player to choose something, depends on cards that are hidden or \
not yet seen (what a mill will turn over, which card goes back), or is anything you are not certain of; and \
never give them for a missed trigger, which goes on the stack. They are made all together, as if the seat \
the finding names had made them, and must be the whole of the fix. Name objects by the handles under THE \
TABLE NOW and always give `seat`. Each is an object with `op`: move {obj | objs, to, controller?, enters?} \
(`to` is library, hand, graveyard, exile, command or battlefield; cards go to their owner's zones); tap / \
untap {objs}; counters {obj | seat, kind, delta | set}; life {seat, delta | set}; damage {obj, amount}; \
create_token {token: {name, types, power, toughness, text}, count, controller}; attach {obj, host}; annotate \
{obj, text, expires?: "eot"}; clear_annotations {obj}; set_controller {obj, controller}; draw {seat, count}; \
mill {seat, count}; commander_damage {seat, commander: handle, set}; mana {seat, add | remove}; \
counter {item: handle, to?: where a spell's card goes if not its owner's graveyard}. Example, a Lightning Bolt \
resolved for 2 at seat 1: [{"op": "life", "seat": 1, "delta": -1}].

Hooks. For each permanent that entered the battlefield during the record, write the hooks \
the card-blind table needs in order to act correctly later when no agent is looking. Name the \
permanent by its handle, the code in brackets after its name under THE TABLE NOW, because two \
permanents can share a name:
"""

HOOK_KINDS = """\
- hold: a mechanical step the table must not perform by itself. step is "draw", "untap" or \
"cleanup"; seat is the player whose step it is. Example: a permanent that replaces draws. Use \
step "loss" for an effect that stops a player losing the game (Platinum Angel): the table \
otherwise removes a player at 0 life, 10 poison, 21 commander damage or a draw from an empty library.
- step_trigger: an ability that triggers at the beginning of a step. step is one of upkeep, \
draw, main1, begin_combat, end_combat, main2, end; whose is "each" or a seat number.
- event_trigger: an ability that triggers on something happening, described in `text`. Also give \
`on`, a pattern over what the table sees happen, so that it can put the trigger in front of its \
controller the moment it does. The table sees only these things, and every condition is a pattern \
over them: `moved` (a card or token changes zones: give `from` and `to`, each one of library, hand, \
battlefield, graveyard, exile, stack, command), `cast`, `attacks`, `blocks`, `damage` (`combat` true \
or false; `to` is "player" or "permanent"), `life` and `counters` (`sign` is "gain" or "loss"; \
`kind` names the counter), `tapped`, `untapped`. Common patterns have names you may use as `event` \
instead: enters, leaves, dies, milled, discarded, drawn, exiled, returned_to_hand, \
deals_combat_damage, gains_life, loses_life, counters_added, counters_removed. Narrow a pattern \
with: `who`, "you" (the permanent's controller did it, or controlled the object), "opponent" or \
"any"; `whom`, the same for the player who was dealt damage; `type`, a word that must be in the \
object's type line (Creature, Dragon, Instant), and `not_type`, one that must not; `nontoken`; \
`nonland`; `min`, the least amount of damage or life; `nth`, for a cast, which spell of its \
caster's turn it is ("their second spell each turn" is `nth` 2), and for a card drawn, which card its \
drawer has drawn in that step; `step`, the step it happens in (upkeep, draw, main1, ...); `active`, true \
if the one who does it is the player whose turn it is, false if it is not; `self`, true if the ability triggers only on \
the permanent itself ("whenever this creature attacks", "when The Wise Mothman enters"), without \
which the table offers it every time anything does; `attached`, true if it triggers on what the \
permanent is attached to ("whenever equipped creature attacks", "when enchanted creature dies"); \
`other`, true if it says "another"; `once`, \
true if it says "one or more", so that it triggers once for everything that happened together; \
`except`, a narrower pattern for what the text leaves out: its keys are added to the pattern's own, and \
what fits them does not trigger. "Whenever an opponent draws a card except the first one they draw in \
each of their draw steps" (Orcish Bowmasters) is {"event": "drawn", "who": "opponent", "except": {"step": \
"draw", "active": true, "nth": 1}}. \
Always give `on` when a pattern fits, and leave it out only when none can ("whenever you \
become the monarch"): then the text alone stands, and you check it after the fact as now.
- replacement: an effect that changes something as it happens: "If ... would ..., ... instead". Give \
`text`, the card's own sentence. Where the effect only changes how much happens, also give `on` and \
`adjust`, and the table then applies it to everything it does by itself (the draw for the turn, a \
scripted trigger's mill, combat damage, lifelink) and says so. `on` is a pattern as for an \
event_trigger, over the event that would happen, and only these can be adjusted: drawn, milled, \
gains_life, loses_life, counters_added and counters_removed (`kind` names the counter), enters with \
`token` true (tokens that would be created), deals_damage (`combat` true or false). `who` is the player \
it would happen to: who would draw, mill, gain or lose, whose permanent would get the counters, who \
would get the tokens; for damage it is the controller of the source. `adjust` is exactly one of {"plus": \
n}, {"times": n}, {"set": n}, or {"instead": "nothing"} where the event does not happen at all (damage \
that is prevented, life that is not gained). "If an opponent would mill one or more cards, they mill \
that many cards plus four instead" (The Water Crystal) is {"kind": "replacement", "text": that sentence, \
"on": {"event": "milled", "who": "opponent"}, "adjust": {"plus": 4}}; "If you would gain life, you gain \
twice that much life instead" is "on": {"event": "gains_life", "who": "you"}, "adjust": {"times": 2}. A \
replacement that does anything else (it changes where a card goes or what happens, depends on a \
choice, or has a condition no pattern states) gets `text` alone, with no `on` and no `adjust`: the \
table then leaves every event that sentence speaks of to the players, which is right.
- static: a continuous effect that changes other objects, players or the rules while the \
permanent stays: "other Zombie creatures you control get +1/+1", "spells cost {1} less", \
"players can't gain life". Players will read it at the top of their view, so state it exactly.
Scripts. If a triggered ability is mandatory, has no target and leaves nothing to choose, and its \
whole effect can be written with the operations below, also give the hook a `script`: the table then \
puts the trigger on the stack and resolves it by itself, with nobody woken. Write one only when you \
are certain; an ability with "may", "target", "choose", "up to", "if", "unless", X or "for each" gets \
none, and nor does one whose effect needs any other operation. Operations, each an object with `op`: \
counters {on, kind, delta}; life {who, delta}; draw {who, count}; mill {who, count}; create_token \
{token: {name, types, power, toughness, text}, count}; move {what, to}; tap {what}; untap {what}; \
delay {step, text, script} for "at the beginning of the next end step, ..." (its script may not \
delay again; add "whose": "mine" for "your next ..."). `what` is "self" (this permanent) or "it" (the \
object that caused the trigger); `on` is one of those, "each_creature_you_control", \
"each_other_creature_you_control", or a player; a player (`who`) is "you", "each_opponent", \
"each_player", "its_controller" or "that_player" (whoever the trigger was about: the player who lost \
the life, was dealt the damage, cast the spell); a `count` may be "that_many", and a `delta` \
"that_many" or "minus_that_many", for the amount the trigger was about (Mindcrank: [{"op": "mill", \
"who": "that_player", "count": "that_many"}]); `to` is battlefield, graveyard, exile, hand or command. Example, \
Norin the Wary: [{"op": "move", "what": "self", "to": "exile"}, {"op": "delay", "step": "end", "text": \
"Return Norin the Wary to the battlefield under its owner's control.", "script": [{"op": "move", \
"what": "self", "to": "battlefield"}]}]. A scripted resolution appears in the record as "resolves by \
script": check it like any other play, and report it if the script got the card wrong.

"""

_AUDIT_REST = """\
One hook for one ability. An ability with two triggers ("whenever a player casts a spell or a \
creature attacks") is one hook whose `on` lists the alternatives under `any_of`, each a complete \
pattern of its own with its own `event` and filters; the `event` written beside `any_of` is ignored, \
and filters written beside it apply to every alternative. What you write for a permanent replaces everything the ledger held for it, so give all of \
its hooks together; a permanent marked "(hooks written)" needs none from you unless what it has is \
wrong. One marked "(a trigger of this was missed: write its hooks again)" has a trigger written as text \
alone, which the table therefore never offered its controller: write all its hooks again, with an `on` \
for every trigger a pattern fits. One marked "(its hooks are incomplete ...)" has fewer triggers or replacement \
effects written than its text has, by the table's count of its ability lines: write all its hooks again, each \
triggered ability as a hook of its own, "when this enters" included, and each "If ... would ..., ... instead" as a \
hook of kind replacement. Write a hook's `text` in the card's own words ("At the beginning of your end step, you may ..."), never with a \
seat number or a player's name: it is kept and used again for other copies of the card, in other \
games. Write no hook for a permanent that needs none.

Characteristics. Under `computed`, list every creature on the battlefield whose current power or \
toughness differs from what is printed on it, with the values after all continuous effects, \
counters and notes, and the reason. List all of them each time: the list replaces the last one. \
The table stamps these on the permanents, so that players do not each have to work out that a \
3/3 Zombie beside Lord of the Undead is a 4/4.

Disputes and rulings. A line in the record where a player disputes something is a request to \
check it with particular care. Answer each under `disputes`: whether the player is right, and why, \
in a sentence the table will read. If the player is right, also report the finding. RULINGS ALREADY \
MADE IN THIS GAME are a judge's decisions on appeal: they bind you, so never report again what a \
ruling has settled.

Answer in the required JSON form. Seats are numbered from 0 in the order listed."""

SYSTEM = _AUDIT + HOOK_KINDS + _AUDIT_REST

CHARACTERISTICS_SYSTEM = """\
You work out the current power and toughness of the creatures in a game of Magic: The Gathering \
(Commander), for players who are about to declare blockers. You never play and you never comment \
on strategy or on whether earlier play was legal.

How this table works. The table is a virtual tabletop that knows no card text, so it shows what \
is printed on each card and nothing that other cards do to it. Conventions to read it by:
- Effects that live on no card are written as notes on a permanent, such as "gets +3/+3 until \
end of turn". Treat a note as true.
- The battlefield is listed in order of arrival, oldest first. That order is the timestamp order.
- CONTINUOUS EFFECTS lists the static abilities found at the last audit. Permanents that arrived \
since then may have others: read the card texts you are given.
- THIS TURN SO FAR is what has been done this turn. An effect that lasts until end of turn and \
appears there still applies even if nobody wrote it as a note.

List every creature on the battlefield whose current power, toughness or combat keywords differ \
from what is printed on it (for a token, from what it was created with), and every creature whose \
printed value is not a number. Under `keywords` give all the combat keywords the creature has now, \
from this list only: flying, reach, first strike, double strike, deathtouch, trample, lifelink, \
vigilance, menace, haste, defender, indestructible. The table does the arithmetic of combat from \
your numbers, so an Equipment's or an anthem's keyword matters as much as its +1/+1. Apply continuous effects in layer order (rule 613.4: characteristic-defining \
abilities, effects that set values, then modifications and counters, then switching), and use \
timestamps within a layer. Give the values and, briefly, the reason. A creature you do not list is \
taken at its printed values, and your list replaces the last one entirely.

Answer in the required JSON form."""

_ZONES = ["library", "hand", "battlefield", "graveyard", "exile", "stack", "command"]
VERDICT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["verdict", "findings", "hooks"],
    "properties": {
        "verdict": {"type": "string", "enum": ["ok", "findings"]},
        "findings": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["kind", "summary", "basis", "fix"],
            "properties": {
                "kind": {"type": "string", "enum": [*SERIOUS, "note"]},
                "event": {"type": "integer", "description": "The number of the log event at fault, if one is."},
                "seat": {"type": "integer", "description": "The seat that must act on this: the controller of a trigger, "
                                                           "or the player whose action was wrong."},
                "summary": {"type": "string", "description": "One or two sentences: what is wrong."},
                "basis": {"type": "string", "description": "The quoted oracle text, ruling or rule number it rests on."},
                "fix": {"type": "string", "description": "What should happen instead, concretely."},
                "fix_mutations": {"type": "array", "items": {"type": "object"},
                                  "description": "Only where the fix is exactly this change to the table: the whole of it, as mutations."}}}},
        "hooks": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["kind", "handle", "source", "text"],
            "properties": {
                "kind": {"type": "string", "enum": list(ledger.KINDS)},
                "handle": {"type": "string", "description": "The permanent's handle, such as c12."},
                "source": {"type": "string", "description": "The card's name."},
                "text": {"type": "string", "description": "What happens, in a sentence."},
                "step": {"type": "string"},
                "seat": {"type": "integer", "description": "For a hold: whose step is held."},
                "whose": {"anyOf": [{"type": "string", "enum": ["each"]}, {"type": "integer"}],
                          "description": "For a step_trigger: \"each\" or a seat number."},
                "controller": {"type": "integer"},
                "script": {"type": "array", "items": {"type": "object"},
                           "description": "Only for a mandatory ability with no target and nothing to choose: its whole effect, in the table's operations."},
                "on": {"type": "object", "additionalProperties": False, "required": ["event"], "properties": {
                    "event": {"type": "string", "description": "What the table sees (moved, cast, attacks, blocks, damage, life, counters, "
                              "tapped, untapped) or the name of a common pattern (enters, dies, milled, gains_life, ...)."},
                    "from": {"type": "string", "enum": _ZONES}, "to": {"type": "string", "enum": [*_ZONES, "player", "permanent"]},
                    "who": {"type": "string", "enum": ["you", "opponent", "any"]}, "whom": {"type": "string", "enum": ["you", "opponent", "any"]},
                    "type": {"type": "string"}, "not_type": {"type": "string"}, "kind": {"type": "string"},
                    "sign": {"type": "string", "enum": ["gain", "loss"]}, "combat": {"type": "boolean"}, "min": {"type": "integer"},
                    "nth": {"type": "integer"}, "step": {"type": "string", "enum": [s for s in STEPS if s not in ("untap", "cleanup")]},
                    "active": {"type": "boolean"},
                    "nontoken": {"type": "boolean"}, "nonland": {"type": "boolean"}, "other": {"type": "boolean"},
                    "self": {"type": "boolean"}, "attached": {"type": "boolean"}, "once": {"type": "boolean"},
                    "token": {"type": "boolean", "description": "For a replacement on `enters`: tokens that would be created."},
                    "except": {"type": "object", "description": "A narrower pattern: its keys are added to this one's, and what fits them is left out."},
                    "any_of": {"type": "array", "description": "Alternative patterns for one ability, each with its own `event` and filters.",
                               "items": {"type": "object"}}}},
                "adjust": {"type": "object", "additionalProperties": False, "minProperties": 1, "maxProperties": 1,
                           "description": "Only for a replacement that changes an amount, with `on`: exactly one of these.",
                           "properties": {**{how: {"type": "integer", "minimum": 0} for how in ledger.ADJUSTMENTS},
                                          "instead": {"type": "string", "enum": ["nothing"]}}}}}},
        "disputes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["event", "upheld", "answer"],
            "properties": {"event": {"type": "integer", "description": "The number of the event in which the player raised the dispute."},
                           "upheld": {"type": "boolean"}, "answer": {"type": "string"}}}},
        "computed": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["handle", "power", "toughness", "because"],
            "properties": {"handle": {"type": "string", "description": "The creature's handle, such as c12."},
                           "power": {"type": "string"}, "toughness": {"type": "string"},
                           "keywords": {"type": "array", "items": {"type": "string"},
                                        "description": "Every combat keyword it has now, if that differs from what is printed."},
                           "because": {"type": "string", "description": "What changes it, briefly."}}}},
    },
}


DESCRIBE_SYSTEM = """\
You write down what a card-blind game table needs to know about Magic: The Gathering cards, before a game is \
played. The table is a virtual tabletop: it knows zones, turns and priority, and no card text. For each \
permanent in play it keeps hooks, written once for a card and used again for every copy of it in every game. \
Without them the table performs a step a card forbids, and never puts a card's trigger in front of its controller.

For each card you are given, write every hook it needs while it is on the battlefield. The kinds of hook:
""" + HOOK_KINDS + """\
Write for the card, not for a game. Say "you" and "your" as the card does, never a player's name or a seat \
number; where a hook takes a seat (a hold's `seat`, a step_trigger's `whose`), write "you" for the permanent's \
controller, or "each". One hook for one ability: an ability with two triggers is one hook whose `on` lists the \
alternatives under `any_of`. Every triggered ability of the card gets a hook of its own, "when this enters" \
included, with an `on` wherever a pattern fits, and its `text` in the card's own words; every "If ... would ..., \
... instead" gets a hook of kind replacement. Activated abilities, \
keywords that are not triggers, and how the card itself enters get no hook. A card that needs none gets an \
empty list. Answer in the required JSON form, with every card you were given and no other."""

_HOOK = VERDICT_SCHEMA["properties"]["hooks"]["items"]
DESCRIBE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["cards"], "properties": {"cards": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["name", "hooks"],
    "properties": {"name": {"type": "string", "description": "The card's name, as given."}, "hooks": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["kind", "text"],
        "properties": {**{k: v for k, v in _HOOK["properties"].items() if k not in ("handle", "source", "controller", "seat", "whose")},
                       "seat": {"type": "string", "enum": ["you"], "description": "For a hold: whose step is held."},
                       "whose": {"type": "string", "enum": ["you", "each"], "description": "For a step_trigger."}}}}}}}}}


COMPUTED_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["computed"],
                   "properties": {"computed": VERDICT_SCHEMA["properties"]["computed"]}}


def _object_line(obj: dict, names: dict[str, str], combat: dict[str, str], database: CardDatabase | None = None) -> str:
    parts = [obj.get("name", "a face-down permanent") + f" [{obj['handle']}]"]
    card = database.find(obj["name"]) if database is not None and obj.get("name") and not obj.get("token") else None
    if card is not None:  # what is printed on it, so nobody has to look the card up to read the board
        face = card.front
        parts.append(face.type_line + (f" {face.power}/{face.toughness} printed" if face.power is not None else ""))
    if obj.get("computed"):
        now = obj["computed"]
        parts.append(f"NOW {now['power']}/{now['toughness']} ({now['because']}; worked out {now['as_of']})")
    token = obj.get("token")
    if token:
        parts.append("token " + ", ".join(f"{k}: {v}" for k, v in token.items() if k != "name"))
    parts += [word for word, on in (("tapped", obj.get("tapped")), ("arrived this turn", obj.get("entered_this_turn")),
                                    ("commander", obj.get("is_commander")), ("phased out", obj.get("phased_out")),
                                    ("transformed", obj.get("transformed"))) if on]
    if obj["handle"] in combat:
        parts.append(combat[obj["handle"]])
    if obj.get("counters"):
        parts.append("counters: " + ", ".join(f"{n} {kind}" for kind, n in obj["counters"].items()))
    if obj.get("damage"):
        parts.append(f"{obj['damage']} damage marked")
    if obj.get("attached_to"):
        parts.append(f"attached to {names.get(obj['attached_to'], 'something')} [{obj['attached_to']}]")
    parts += [f"note: \"{a['text']}\"" + (f" (until {a['expires']})" if a.get("expires") else "")
              for a in obj.get("annotations", [])]
    if obj.get("owner") != obj.get("controller"):
        parts.append(f"owned by seat {obj['owner']}")
    return "; ".join(parts)


def describe(view: dict, database: CardDatabase | None = None, incomplete: dict[str, str] | None = None) -> str:
    """A public view as text: shorter than the JSON and easier to read a board from. With a card
    database, each permanent shows its printed type line and power and toughness. `incomplete` names, by handle,
    the permanents whose hooks are known to be fewer than their card's triggers, and says what is missing."""
    incomplete = incomplete or {}
    seats = {seat["seat"]: seat for seat in view["seats"]}
    who = lambda index: f"{seats[index]['name']} (seat {index})"  # noqa: E731
    names = {obj["handle"]: obj.get("name", "a face-down permanent") for obj in view["battlefield"]}
    turn, pen = view["turn"], view["pen"]
    waiting = ", ".join(who(s) for s in pen["seats"]) or "nobody"
    lines = [f"Round {turn.get('round', '?')}, {who(turn['active'])}'s turn (table turn {turn['number']}). Step: {turn['step']}. "
             f"Lands played this turn: {turn['land_plays']}. The table is waiting for {waiting} "
             f"({pen.get('action') or pen.get('step') or pen['kind']})."]

    def target(t: dict) -> str:
        if "seat" in t:
            return who(t["seat"])
        return "a target that is gone" if t.get("gone") else f"{t.get('name') or 'an object'} [{t.get('object') or t.get('stack_item')}]"

    lines.append("Stack, top first:" if view["stack"] else "Stack: empty.")
    for item in [*reversed(view["stack"])] + ([view["resolving"]] if view.get("resolving") else []):
        label = " (resolving now)" if item is view.get("resolving") else ""
        aims = f" targeting {', '.join(target(t) for t in item['targets'])}" if item["targets"] else ""
        extra = "".join(f"; {key}: {item[key]}" for key in ("x", "modes", "payment") if item.get(key))
        lines.append(f"  - [{item['handle']}] {item['kind']} {item['source']} controlled by {who(item['controller'])}"
                     f"{aims}{label}{(': ' + item['text']) if item['text'] else ''}{extra}")

    combat = {a["attacker"]: f"attacking {target(a['target'])}" for a in turn["attackers"]}
    combat |= {b["blocker"]: f"blocking {names.get(b['attacker'], 'an attacker')} [{b['attacker']}]" for b in turn["blockers"]}
    for index, seat in seats.items():
        extras = [f"{n} {kind} counters" for kind, n in seat["counters"].items()]
        extras += [f"{n} commander damage from {source}" for source, n in seat["commander_damage"].items()]
        extras += [f"has cast {name} from the command zone {n} time(s)" for name, n in seat["commander_casts"].items()]
        extras += [f"mana pool: {seat['mana_pool']}"] if seat.get("mana_pool") else []
        lines.append(f"{who(index)}: {seat['status']}, {seat['life']} life, {seat['hand']['count']} cards in hand, "
                     f"{seat['library']['count']} in library" + "".join(f"; {e}" for e in extras) + ".")
        for zone in ("command", "graveyard", "exile"):
            if seat[zone]:
                order = " (top first)" if zone == "graveyard" else ""
                lines.append(f"  {zone}{order}: " + ", ".join(o.get("name", "a face-down card") for o in seat[zone]))
        for zone in ("hand", "library"):
            if seat[zone].get("known"):
                lines.append(f"  revealed in {zone}: " + ", ".join(o.get("name", "?") for o in seat[zone]["known"]))
        mine = [obj for obj in view["battlefield"] if obj.get("controller") == index]
        lines.append("  controls, in order of arrival:" if mine else "  controls nothing.")
        # A permanent whose script is still waiting for a second opinion is not marked: the auditor describes it
        # again without seeing the first description, and only agreement makes the script trusted.
        unsure = {e.get("source") for e in view["ledger"] if e.get("script") and not e.get("scripted")}
        # Nor is one whose trigger, written as text alone, the table has failed to offer: The Wise Mothman's mill trigger was
        # missed four times in one game, each a finding and a late trigger, while the mark kept anyone from giving it a pattern.
        missed = {e.get("source") for e in view["ledger"] if e.get("missed")}
        described = {e.get("source") for e in view["ledger"] if e.get("kind") != "delayed"} - unsure - missed - set(incomplete)
        lines += [f"    - {_object_line(obj, names, combat, database)}" + (" (hooks written)" if obj["handle"] in described else "")
                  + (" (a trigger of this was missed: write its hooks again)" if obj["handle"] in missed else "")
                  + (f" (its hooks are incomplete, {incomplete[obj['handle']]}: write its hooks again)" if obj["handle"] in incomplete else "")
                  for obj in mine]
    effects = [e for e in view["ledger"] if e.get("kind") in ("static", "replacement")]
    if effects:
        lines = ["CONTINUOUS EFFECTS IN PLAY (they change what is printed on other cards, or what happens as it happens)",
                 *(f"  - {names.get(e.get('source'), 'a permanent')} [{e.get('source')}], {who(e['controller'])}: {e.get('text', '')}"
                   + (" (the table applies this to what it does by itself; in what a player carries out, it is the player's to apply)" if ledger.expressed(e) else "")
                   for e in effects), ""] + lines
    others = [e for e in view["ledger"] if e.get("kind") not in ("static", "replacement")]
    if others:
        lines.append("Ledger: " + "; ".join(f"{e.get('kind')}: {e.get('text', '')}" for e in others))
    lines += [f"Table warning: {warning}" for warning in view.get("warnings", [])]
    return "\n".join(lines)


def _names(view: dict) -> list[str]:
    found = [obj.get("name") for obj in view["battlefield"]]
    found += [item["source"] for item in view["stack"]] + ([view["resolving"]["source"]] if view.get("resolving") else [])
    for seat in view["seats"]:
        found += [obj.get("name") for zone in ("command", "graveyard", "exile") for obj in seat[zone]]
    return [name for name in found if name]


def card_reference(names: list[str], database: CardDatabase, *, rulings_per_card: int = 6) -> str:
    lines = []
    for name in sorted(set(names)):
        card = database.find(name)
        if card is None:
            continue
        for face in card.faces:
            stats = f" {face.power}/{face.toughness}" if face.power is not None else \
                f" loyalty {face.loyalty}" if face.loyalty else ""
            lines.append(f"{face.name} {face.mana_cost} — {face.type_line}{stats}")
            lines += [f"    {text}" for text in face.oracle_text.splitlines()]
        rulings = database.rulings(card)
        lines += [f"    ruling {r['date']}: {r['text']}" for r in (rulings[-rulings_per_card:] if rulings_per_card else [])]
    return "\n".join(lines)


# The calls by which a player uses a card, as against moving one: the cards these name are the ones whose rulings matter.
_USES = ("cast", "play_land", "activate", "add_trigger", "skip_trigger", "pass_priority", "dispute", "contest")


def reference(table: Table, view: dict, database: CardDatabase, since_event: int, until_event: int | None = None,
              before_names: list[str] = (), also: str = "") -> str:
    """The cards a reader of this stretch of play needs, and no more. With rulings: every card the record shows being used
    (cast, played, activated, triggered, or named in `also`), what is on the stack, and each permanent that arrived this
    turn. Text alone: the rest of the battlefield, the command zones, and a card the record only moves (milled, discarded,
    sacrificed). A card in a graveyard or in exile that nothing in the record names is left out: six rulings for each of
    177 such cards were half of a 27,000-token prompt."""
    gone = table.undone(table.events)
    events = [e for e in table.events[since_event:until_event] if e["n"] not in gone]
    used = also + "\n".join(line for e in events if e["tool"] in _USES for line in e["public"])
    moved = "\n".join(line for e in events for line in e["public"])
    known = list(dict.fromkeys(name for name in [*before_names, *_names(view)] if name))
    involved = {name for name in known if name in used} | {item["source"] for item in view["stack"]} \
        | ({view["resolving"]["source"]} if view.get("resolving") else set()) | {obj.get("name") for obj in view["battlefield"] if obj.get("entered_this_turn")}
    there = [obj.get("name") for obj in view["battlefield"]] + [obj.get("name") for seat in view["seats"] for obj in seat["command"]]
    plain = card_reference([name for name in [*there, *(n for n in known if n in moved)] if name and name not in involved], database, rulings_per_card=0)
    return (card_reference([name for name in involved if name], database) or "(none)") + (f"\n\nOTHER CARDS (text only)\n{plain}" if plain else "")


def materials(table: Table, before: str, since_event: int, database: CardDatabase, before_names: list[str],
              until_event: int | None = None, *, incomplete: dict[str, str] | None = None) -> str:
    """The prompt for one audit: the table before, what was done, the table after, the cards."""
    after_view = table.view(None)
    rulings = [f"- (turn {r['turn']}) {r['text']}" for r in table.game.rulings]
    # A turn audited in two stretches (one before a player was removed, one after) had its second read without its first: the
    # auditor saw a spell resolve, never saw its copy trigger go on the stack, and reported the trigger missed. It was put on
    # the stack a second time and three players lost 9 life they did not owe.
    turn = table.events[since_event]["turn"] if since_event < len(table.events) else None
    began = next((e["n"] for e in table.events if e["turn"] == turn), since_event) if turn else since_event
    earlier = record(table, began, since_event)[-80:] if began < since_event else []
    return "\n\n".join([
        *(["RULINGS ALREADY MADE IN THIS GAME\n" + "\n".join(rulings)] if rulings else []),
        *(["EARLIER THIS TURN (audited already; not yours to judge)\n" + "\n".join(earlier)] if earlier else []),
        "THE TABLE BEFORE\n" + before,
        "WHAT WAS DONE\n" + "\n".join(record(table, since_event, until_event)),
        "THE TABLE NOW\n" + describe(after_view, database, incomplete),
        "CARDS\n" + reference(table, after_view, database, since_event, until_event, before_names, also="\n".join(earlier) + "\n"),
        "Audit the record. Judge only the events listed under WHAT WAS DONE."])


def record(table: Table, since_event: int, until_event: int | None = None) -> list[str]:
    """The public record of a stretch of play, as the auditor and the judge read it."""
    lines, passing = [], []

    def flush_passes() -> None:
        if passing:  # a run of passes is one line: who passed matters, a line each does not
            lines.append(f"events {passing[0][0]}-{passing[-1][0]} (during {passing[-1][2]}): "
                          + ", ".join(dict.fromkeys(name for _, name, _ in passing)) + " passed priority.")
            passing.clear()

    gone = table.undone(table.events)
    for event in table.events[since_event:until_event]:
        if event["n"] in gone or (not event["public"] and not event["lints"]) or event["tool"] in ("setup", "mulligan", "keep", "write_notes"):
            continue  # the table's own bookkeeping, private notes, and the mulligans it enforces itself
        if event["tool"] == "pass_priority" and not event["lints"] and len(event["public"]) <= 1:
            passing.append((event["n"], table.game.seats[event["seat"]].name, event["step"]))
            continue
        flush_passes()
        actor = table.game.seats[event["seat"]].name if event["seat"] is not None else "the table"
        lines.append(f"event {event['n']} ({actor}, {event['tool']}, during {event['step']}): " + " ".join(event["public"]))
        lines += [f"    table warning: {lint}" for lint in event["lints"]]
    flush_passes()
    return lines


class Auditor:
    def __init__(self, runner, database: CardDatabase, *, context: str = ""):
        """`context` says what kind of game this is, where that changes a ruling."""
        self.runner, self.database, self.context = runner, database, context

    def snapshot(self, table: Table) -> tuple[str, list[str], int]:
        """Take this before the actions to be audited: the board, its card names, the next event number."""
        view = table.view(None)
        return describe(view, self.database), _names(view), len(table.events)

    def audit(self, table: Table, snapshot: tuple[str, list[str], int], until_event: int | None = None, *, note: str = "",
              incomplete: dict[str, str] | None = None) -> tuple[dict, Reply]:
        """`note` says what the driver is about to do once the audit is over, so that it is not reported as left undone.
        `incomplete` is `describe`'s: the permanents whose hooks are to be written again, by handle."""
        return self.ask(self.prompt(table, snapshot, until_event, note=note, incomplete=incomplete))

    def prompt(self, table: Table, snapshot: tuple[str, list[str], int], until_event: int | None = None, *, note: str = "",
               incomplete: dict[str, str] | None = None) -> str:
        """Everything the audit reads, as the table stands now. Built on the caller's thread: the card database is not for
        several threads at once, and the table goes on changing while a deferred audit is asked."""
        before, names, since = snapshot
        return ((f"ABOUT THIS GAME\n{self.context}\n\n" if self.context else "") + (f"WHY YOU ARE ASKED NOW\n{note}\n\n" if note else "")
                + materials(table, before, since, self.database, names, until_event, incomplete=incomplete))

    def ask(self, prompt: str) -> tuple[dict, Reply]:
        """The audit's model call, on any thread."""
        reply = self.runner.ask(SYSTEM, prompt, schema=VERDICT_SCHEMA)
        verdict = reply.data
        serious = [f for f in verdict.get("findings", []) if f.get("kind") in SERIOUS]
        verdict["verdict"] = "findings" if serious else "ok"  # the findings decide, whatever the label says
        return verdict, reply

    def describe(self, names: list[str]) -> tuple[dict[str, list[dict]], Reply]:
        """Hooks for these cards, written outside any game: by card name, each hook as the hook library keeps it, with the
        permanent's controller as "its controller". A card the auditor left out is not in the answer."""
        reply = self.runner.ask(DESCRIBE_SYSTEM, "CARDS\n" + card_reference(names, self.database, rulings_per_card=3)
                                + "\n\nWrite the hooks for each of these cards: " + "; ".join(names) + ".", schema=DESCRIBE_SCHEMA)
        asked, found = set(names), {}
        for entry in (reply.data or {}).get("cards") or []:
            if isinstance(entry, dict) and entry.get("name") in asked:
                found[entry["name"]] = [{"controller": "its controller", **{k: ("its controller" if k in ("seat", "whose") and v == "you" else v)
                                                                             for k, v in hook.items()}}
                                        for hook in entry.get("hooks") or [] if isinstance(hook, dict)]
        return found, reply

    def characteristics(self, table: Table) -> tuple[list[dict], Reply]:
        """Current power and toughness only, for the moment before blocks: audits are a turn apart,
        and what was cast this turn has changed the numbers since the last one."""
        view, turn = table.view(None), table.game.turn.number
        done = [f"[{e['step']}] " + " ".join(e["public"]) for e in table.events
                if e["turn"] == turn and e["public"] and e["tool"] not in ("pass_priority", "say")]
        reply = self.runner.ask(CHARACTERISTICS_SYSTEM, "\n\n".join([
            "THE TABLE NOW\n" + describe(view, self.database), "THIS TURN SO FAR\n" + ("\n".join(done) or "(nothing)"),
            "CARDS\n" + card_reference([o.get("name") for o in view["battlefield"] if o.get("name")], self.database, rulings_per_card=3),
            "Work out the creatures' current power and toughness."]), schema=COMPUTED_SCHEMA)
        return list((reply.data or {}).get("computed") or []), reply
