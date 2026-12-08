"""The questions a seat is asked without tools: one prompt, one structured answer, seconds where a session is minutes.

Most of what a game asks of a player is a yes or a no: respond or pass, act in this window or not, keep this hand, take
this fix. Each is asked here, of several seats at once where several are concerned, and what the answer does at the
table is done here too, as that seat's own explicit calls. A seat whose answer needs a session after all is woken by
whoever asked.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from ..audit import fixes
from ..table.model import Game, StackItem
from ..tools import scripting
from ..tools.player import own_part_and_answer
from . import moments
from .options import Options, options
from .sitting import Sitting

_TRIAGE = {"type": "object", "additionalProperties": False, "required": ["respond", "ask_again", "why"],
           "properties": {"respond": {"type": "boolean"}, "ask_again": {"type": "boolean"},
                          "policy": {"type": "string", "enum": ["ask", "ask_everything", "pass_unless_targeted", "pass_always"]},
                          "why": {"type": "string", "description": "One short sentence."}}}
_OPENING = {"type": "object", "additionalProperties": False, "required": ["keep", "bottom", "why"],
            "properties": {"keep": {"type": "boolean"}, "why": {"type": "string", "description": "One short sentence."},
                           "bottom": {"type": "array", "items": {"type": "string"},
                                      "description": "Handles of the cards to put on the bottom of your library, if you keep after more than one mulligan."}}}
_REPLY = {"type": "object", "additionalProperties": False, "required": ["reply"],
          "properties": {"reply": {"type": "string", "description": "What you say back, in a sentence or two; empty to stay silent."}}}
_TRIGGERS = {"type": "object", "additionalProperties": False, "required": ["triggers"], "properties": {"triggers": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["pending", "action", "because"],
    "properties": {"pending": {"type": "string", "description": "The waiting trigger's handle, such as t12."},
                   "action": {"type": "string", "enum": ["decline", "script", "wake"]},
                   "because": {"type": "string", "description": "One short sentence."},
                   "times": {"type": "integer", "description": "For a trigger that triggered several times: how many to put on the stack. The rest are declined."},
                   "script": {"type": "array", "items": {"type": "object"}}}}}}}
_FIX = {"type": "object", "additionalProperties": False, "required": ["accept", "why"],
        "properties": {"accept": {"type": "boolean"}, "why": {"type": "string", "description": "One short sentence; your objection, if you contest."},
                       "contest": {"type": "boolean", "description": "true, with accept false, if the finding itself is wrong: a judge rules on `why` at once."}}}
_WINDOW = {"type": "object", "additionalProperties": False, "required": ["act", "why"],
           "properties": {"act": {"type": "boolean"}, "why": {"type": "string", "description": "One short sentence."}}}
_REQUEST = {"type": "object", "additionalProperties": False, "required": ["answer", "why"],
            "properties": {"answer": {"type": "string", "description": "What you choose: one of the options, where options are given."},
                           "mana_sources": {"type": "array", "items": {"type": "string"}, "description": "Optional permanents available to a pay answer, plus floating mana."},
                           "mutations": {"type": "array", "items": {"type": "object"}, "description": "What your choice has you do with what is yours: the table makes them as your own `act`, then answers."},
                           "wake": {"type": "boolean", "description": "true, with an empty answer, if you need your tools to decide or to carry it out."},
                           "why": {"type": "string", "description": "One short sentence."}}}


def aimed_at(game: Game, item: StackItem, seat: int) -> bool:
    """Whether a spell or ability on the stack targets this seat or something it controls."""
    return any(t.get("seat") == seat or (t.get("obj") in game.objects and game.objects[t["obj"]].controller == seat) for t in item.targets)


def _same_ability(game: Game, item: StackItem) -> tuple | None:
    """What makes an activation the same ability used again: the turn, the permanent it is of and the cost its player gave."""
    if item.kind != "activated" or item.source is None:
        return None
    return game.turn.number, item.source, " ".join(item.text.partition(":")[0].casefold().split())


class Questions:
    def __init__(self, sitting: Sitting) -> None:
        self.sitting = sitting
        self.waived: list[set] = [set() for _ in range(sitting.count)]  # per seat, the stack items it has said it will let resolve
        self.overridden: set[int] = set()  # seats about to be asked despite their standing policy, in somebody's big turn
        # (seat, what it was asked about): another player's question, or its own waiting triggers, put to a seat that then wanted its tools
        self.put: set[tuple[int, str]] = set()
        self.let_by: dict[tuple, set[int]] = {}  # an ability (`_same_ability`) -> the seats that let it resolve and did not ask to be asked again
        self.found: dict[int, tuple[int, Options]] = {}  # per seat, what it could do, with the table's revision it was worked out at
        self.intentions: dict[int, tuple[tuple, str]] = {}
        self.sessions = None  # set by the driver: a seat whose opening hand the table refused is given a session
        self.corrections = None  # set by `Corrections`: which waiting triggers a finding put there, and the judge for one that is declined

    def could(self, seat: int) -> Options:
        """What this seat could do now at instant speed, by the table and the card data (`options`), worked out once for
        the table as it stands."""
        if self.found.get(seat, (None,))[0] != self.sitting.table.rev:
            self.found[seat] = (self.sitting.table.rev, options(self.sitting.table, self.sitting.database, seat))
        return self.found[seat][1]

    def spared(self, seat: int) -> str | None:
        """Why this seat is not asked whether it responds to the top of the stack, or acts with the stack empty, though
        its policy would have it asked; None if it is to be asked. A question costs seconds and a model call: none is put
        to a seat the table shows nothing it could do (`options`, which asks wherever it cannot tell), and one is enough
        for an ability its player activates again and again in a turn, unless the seat asked to be asked again or the
        ability is now aimed at it. Of 146 questions in one game 23 went to a seat with nothing it could have done, and 13
        were the second to ninth activations of one ability; nobody answered any of them with a response."""
        game = self.sitting.table.game
        if not self.could(seat):
            return "nothing it could do"
        again = _same_ability(game, game.stack[-1]) if game.stack else None
        if again is not None and seat in self.let_by.get(again, ()) and not aimed_at(game, game.stack[-1], seat):
            return "an ability it let resolve, activated again"
        return None

    def forget(self) -> None:
        """What seats said of a line of play that a rewind has taken back counts for nothing in the game that goes on."""
        self.waived, self.overridden = [set() for _ in range(self.sitting.count)], set()
        self.put.clear()
        self.let_by.clear()
        self.intentions.clear()
        self.found.clear()

    def _moment(self) -> tuple:
        game = self.sitting.table.game
        return game.turn.number, game.turn.step, tuple(item.id for item in game.stack)

    def take_intention(self, seat: int) -> str:
        """Give the fresh tool session its own decision, once and only at the moment it was made for."""
        pending = self.intentions.pop(seat, None)
        return pending[1] if pending and pending[0] == self._moment() else ""

    def spare(self, why: str) -> None:
        """Count a question that was not asked, and why: the report says how many each rule spared."""
        counts = self.sitting.report["spared"]
        counts[why] = counts.get(why, 0) + 1


    def ask_all(self, prompts: dict[int, str], schema: dict, *, quick: bool = False, thorough: frozenset[int] | set[int] = frozenset()) -> list:
        """One question, no tools, to several seats at the same time: (seat, reply) for each. Every such
        question in a game comes through here. The caller builds the prompts, in this thread: the card
        database is not for several threads at once. `quick` asks the seats' triage runners,
        except for the seats in `thorough`, whose answer matters enough to be thought through."""
        if not prompts:
            return []

        def runner(seat: int):
            return self.sitting.roles.of("triage" if quick and seat not in thorough else "seat", seat)
        with ThreadPoolExecutor(max_workers=len(prompts)) as pool:
            return list(pool.map(lambda seat: (seat, runner(seat).ask(self.sitting.systems[seat], prompts[seat], schema=schema)), prompts))

    def triage(self, seats: list[int], moment: dict[int, str] | None = None) -> dict[int, bool]:
        """Ask several seats at once, each with one question and no tools, whether they want to
        respond to what is on the stack. Most answers are no, and a no costs seconds, not a wake.
        One answer can cover the whole stack, and the rest of the turn, so that a chain of
        triggers is one question and not one per trigger. `moment` says, for the seats it names, what else
        this moment is (attackers have just been declared), which the question then begins with."""
        game = self.sitting.table.game
        top = game.stack[-1]
        # A seat that holds an answer it could cast is asked to think it through, not at the triage runner's low effort.
        # Miirym's pilot, holding Chaos Warp, said no ten times in a row during Obeka's 122-action turn, "holding it for a
        # real threat", while Obeka's extra upkeeps stole the Dragons that killed Miirym three turns later.
        held = {seat: self.could(seat).cast for seat in seats}
        again = _same_ability(game, top)

        def weigh(seat: int) -> str:
            if not held[seat]:
                return ""
            active = game.turn.active
            despite = (" The table asks you despite your standing policy, because this is a big turn and you hold an answer."
                       if seat in self.overridden else "")
            return (f"\nYou could cast now: {', '.join(held[seat])}.{despite} It is {self.sitting.names[active]}'s turn, and they have cast "
                    f"{game.turn.casts.get(active, 0)} spell(s) in it so far. Before you pass, ask who is winning if this resolves and the "
                    "rest of this turn goes the way it is going. An answer saved \"for a real threat\" is wasted if the real threat is "
                    "this turn.")

        def question(seat: int) -> str:
            items = [f"  {n}. {self.sitting.names[item.controller]}'s {item.source_name}" + (f": {item.text}" if item.text else "")
                     + ("" if item.id in self.waived[seat] else "  (new since you were last asked)")
                     for n, item in enumerate(reversed(game.stack), 1)]
            return ((moment or {}).get(seat, "") + " " if (moment or {}).get(seat) else "") + (
                    f"{self.sitting.names[top.controller]}'s {top.source_name} is on top of the stack and you have priority. The stack, top first:\n"
                    + "\n".join(items) + "\nDo you want to respond now, before the top item resolves, by casting a spell or "
                    "activating an ability? Answer respond=false to pass; answer respond=true only if you would actually act "
                    "now, and you will then be woken to do it. If you pass, `ask_again` says what happens as this stack "
                    "resolves: false means you will let everything now on the stack resolve, and the table passes for you "
                    "until something new is added; true means you want to be asked again before each lower item resolves. "
                    "If you would respond to nothing at all before your next turn (you are tapped out, or hold nothing you "
                    "could use), also set `policy` to \"pass_always\", or to \"pass_unless_targeted\" to be asked only "
                    "about things that target you or what you control."
                    + (" This is an activated ability: if you pass with `ask_again` false and it is activated again this turn, the table "
                       "passes for you again unasked, unless it is then aimed at you or yours." if again is not None else "") + weigh(seat))
        prompts = {seat: f"{self.sitting.when()} {question(seat)}\n\n"
                         f"{self.sitting.news(seat)}\n\n{self.sitting.briefing(seat)}" for seat in seats}

        self.overridden -= set(seats)
        at = len(self.sitting.table.events)
        replies = self.ask_all(prompts, _TRIAGE, quick=True, thorough={seat for seat in seats if held[seat]})
        answers = {}
        for seat, reply in replies:
            data = reply.data or {}
            answers[seat] = bool(data.get("respond"))
            if answers[seat]:
                self.intentions[seat] = self._moment(), f"You chose to respond to {top.source_name}: {data.get('why', '')}"
            if not answers[seat]:  # asked again by default: a player who says nothing about the rest has only passed once
                self.waived[seat] = {top.id} if data.get("ask_again", True) else {item.id for item in game.stack}
                if again is not None and not data.get("ask_again", True):
                    self.let_by.setdefault(again, set()).add(seat)
                if data.get("policy") in ("ask_everything", "pass_unless_targeted", "pass_always"):
                    self.sitting.table.act(seat, "set_response_policy", {"policy": data["policy"]})
            self.asked(seat, "stack", top.source_name, reply, respond=answers[seat], why=data.get("why", ""), event=at, ask_again=bool(data.get("ask_again", True)),
                       policy=data.get("policy"), **({"holding": held[seat]} if held[seat] else {}))
        self.sitting.echo(f"turn {game.turn.number} {game.turn.step}: response to {top.source_name}: "
             + ", ".join(f"{self.sitting.names[s]} {'RESPONDS' if a else 'passes'}" for s, a in answers.items()))
        return answers

    def opening_hands(self) -> None:
        """Every seat decides on its opening hand at the same time, with one question and no tools:
        the decisions are independent, and four sessions one after another took minutes before turn 1.
        A seat whose answer the table refuses gets an ordinary wake instead."""
        while self.sitting.table.game.control.kind == "setup":
            for seat in [s for s in self.sitting.table.game.control.seats if s in self.sitting.passive]:
                self.sitting.table.act(seat, "keep")
            deciding = list(self.sitting.table.game.control.seats) if self.sitting.table.game.control.kind == "setup" else []

            def question(seat: int) -> str:
                taken = self.sitting.table.game.seats[seat].mulligans
                return (f"The game is about to begin. You are number {self.sitting.table.game.turn_order_from(self.sitting.table.game.turn.active).index(seat) + 1} of "
                        f"{self.sitting.count} in turn order. This is your opening hand, after {taken} mulligan(s). Keep it (keep=true) or mulligan "
                        "(keep=false): a mulligan shuffles it away and draws seven new cards. The first mulligan is free; for each one "
                        f"after that you put a card on the bottom when you keep. If you keep this hand you owe {max(0, taken - 1)}: list "
                        f"exactly that many handles in `bottom`. {self.sitting.hand_facts(seat)}\n\n{self.sitting.briefing(seat)}")
            prompts = {seat: question(seat) for seat in deciding}  # built here: the card database is not for several threads at once

            replies = self.ask_all(prompts, _OPENING)
            for seat, reply in replies:
                data, started = reply.data or {}, len(self.sitting.table.events)
                result = self.sitting.table.act(seat, "mulligan") if data.get("keep") is False else self.sitting.table.act(seat, "keep", {"bottom": data.get("bottom") or []})
                self.sitting.echo(f"turn 0 setup: {self.sitting.names[seat]} {'mulligans' if data.get('keep') is False else 'keeps'}: {data.get('why', '')}")
                entry = {"seat": seat, "turn": 0, "kind": "mulligan", "summary": data.get("why", ""), "events": [started, len(self.sitting.table.events)],
                         "tool_calls": 0, "tool_errors": [], "forced": None, "seconds": round(reply.seconds, 1),
                         "estimated_cost_usd": reply.estimated_cost_usd}
                self.sitting.report["wakes"].append(entry)
                self.sitting.directory.append(f"transcript-seat-{seat}.jsonl", {**entry, "calls": []})
                if "error" in result:
                    self.sessions.wake(seat, "mulligan")
                    if seat in self.sitting.table.game.control.seats and len(self.sitting.table.events) == started:
                        # Still undecided, and nothing it tried was accepted: keep for it, so that a game always starts.
                        hand = self.sitting.table.view(seat)["seats"][seat]["hand"]["cards"]
                        self.sitting.table.act(seat, "keep", {"bottom": [c["handle"] for c in hand[:max(0, self.sitting.table.game.seats[seat].mulligans - 1)]]})
                        self.sitting.report["wakes"][-1]["forced"] = "the driver kept the hand and chose what went on the bottom"
                self.sitting.seen[seat] = len(self.sitting.table.events)

    def table_talk(self, speaker: int, text: str, to: list) -> list[dict]:
        """A player has spoken to others by name. Each is asked at once, with no tools, what it says
        back, so that a deal can be struck before the speaker acts and not a round later."""
        game = self.sitting.table.game
        asked = [s for s in dict.fromkeys(to) if isinstance(s, int) and 0 <= s < self.sitting.count and s != speaker and game.seats[s].status == "alive"
                 and s not in self.sitting.passive]
        prompts = {seat: (f"{self.sitting.when()} {self.sitting.names[speaker]} has just said to you, at the table: \"{text}\" You are not acting now, only "
                          "talking. Say what serves you: agree, refuse, bargain, bluff, point at the real threat. Deals are not "
                          f"binding. Leave `reply` empty to stay silent.\n\n{self.sitting.news(seat)}\n\n{self.sitting.briefing(seat)}") for seat in asked}

        answers = self.ask_all(prompts, _REPLY)
        said = []
        for seat, reply in answers:
            words = str((reply.data or {}).get("reply", "")).strip()
            record = {"turn": game.turn.number, "seat": seat, "to": speaker, "asked": text, "reply": words, "seconds": round(reply.seconds, 1)}
            self.sitting.report["talk"].append(record)
            self.sitting.directory.append(f"transcript-seat-{seat}.jsonl", {"kind": "reply", **record})
            if words and "error" not in self.sitting.table.act(seat, "say", {"text": words, "to": [speaker]}):
                said.append({"from": self.sitting.names[seat], "seat": seat, "text": words})
        self.sitting.echo(f"turn {game.turn.number} {game.turn.step}: {self.sitting.names[speaker]} spoke to {', '.join(self.sitting.names[s] for s in asked)}; "
             f"{len(said)} answered")
        return said

    def waiting_triggers(self, seat: int) -> bool:
        """The table is waiting for this seat's triggers and the seat has no session open. Most triggers need no
        session: they do not apply, or what they do can be said in the few operations the table carries out
        itself. One question, no tools: decline it, give its effect as a script, or ask to be woken. Returns
        False when a wake is needed after all (a target, a choice, an answer the table refused).

        A trigger that an audit's finding put in front of the seat is asked about at the seat's own effort, and the seat
        is told that declining it puts the finding to the judge (`Corrections.declined`): one pilot, right to have declined
        a trigger its card did not have, was asked about it again at low effort for the auditor's reason, and gave in."""
        table = self.sitting.table

        def waiting() -> list[dict]:
            return [t for t in table.view(seat)["waiting_triggers"] if t["seat"] == seat]

        def woken() -> bool:
            """A wake is needed after all, and the seat is not asked about these triggers again before it has had one: a seat
            that answered "wake" inside another player's session was asked the same question again by the main loop."""
            self.put.add((seat, "+".join(t["handle"] for t in waiting())))
            return False
        mine = waiting()
        if (seat, "+".join(t["handle"] for t in mine)) in self.put:
            self.spare("its waiting triggers, which it had asked its tools for")
            return False
        found = [t["handle"] for t in mine if self.corrections is not None and self.corrections.found(table.handles[seat].resolve("t", t["handle"])) is not None]
        listed = "\n".join([*(scripting.line(t) for t in mine), moments.set_off(table), *([moments.found_missed(found)] if found else [])])
        question = (f"{self.sitting.when()} The table is waiting for your triggered abilities:\n{listed}\nFor each, answer with its handle in `pending` and "
                    "one `action`. \"decline\": it did not really trigger (check its own text against what happened: the table offers a trigger "
                    "on what it saw, and cannot read a condition), or it is a \"may\" you do not want; say why in `because`. "
                    "\"script\": only for a trigger marked \"script: yes\", when it applies, leaves nothing to choose, and these "
                    "operations say ALL it does; give them in "
                    f"`script` and the table puts it on the stack and resolves it for you: {scripting.VOCABULARY}. "
                    "A script that turns out to do nothing is handed back to you to resolve by hand. \"wake\": anything else "
                    "(a target, a choice, a card to look at, an effect these operations cannot say): you are woken to do it by hand. If "
                    "in doubt, \"wake\". For a trigger that says it triggered several times, `times` says how many go on the stack.")
        at = len(table.events)
        (_, reply), = self.ask_all({seat: f"{question}\n\n{self.sitting.news(seat)}\n\n{self.sitting.briefing(seat)}"}, _TRIGGERS, quick=not found)
        answers = {a.get("pending"): a for a in (reply.data or {}).get("triggers", []) if isinstance(a, dict)}
        self.asked(seat, "triggers", "its waiting triggers", reply, respond=False, event=at,
                   why="; ".join(f"{a.get('action')}: {a.get('because', '')}" for a in answers.values())[:300], only_in_transcript={"answers": list(answers.values())})
        self.sitting.echo(f"turn {table.game.turn.number} {table.game.turn.step}: {self.sitting.names[seat]}'s triggers: "
             + (", ".join(str(a.get("action")) for a in answers.values()) or "no answer"))
        for trigger in mine:
            answer = answers.get(trigger["handle"], {})
            if answer.get("action") == "decline":
                because = answer.get("because") or "declined"
                if trigger["handle"] in found and self.corrections.declined(seat, table.handles[seat].resolve("t", trigger["handle"]), because) not in (None, "overrule"):
                    return woken()  # the judge has ruled that it triggered: its controller puts it on the stack, in a session
                result = table.act(seat, "skip_trigger", {"pending": trigger["handle"], "because": because})
            elif answer.get("action") == "script" and answer.get("script") and scripting.refusal(trigger["text"], answer["script"]) is None:
                result = {}
                for _ in range(max(1, min(int(answer.get("times") or 1), trigger.get("count", 1)))):
                    result = table.act(seat, "add_trigger", {"pending": trigger["handle"], "script": answer["script"]})
                    if "error" in result:
                        break
                still = next((t for t in table.view(seat)["waiting_triggers"] if t["handle"] == trigger["handle"]), None)
                if "error" not in result and still is not None and table.game.control.kind == "triggers":
                    result = table.act(seat, "skip_trigger", {"pending": trigger["handle"], "because": "the rest of them do nothing more"})
            else:
                return woken()
            if "error" in result:
                return woken()
        self.sitting.seen[seat] = len(table.events)
        return True

    def request(self, seat: int) -> bool:
        """The table is waiting for this seat's answer to a question another player's effect asks it, and the seat has no
        session open. One question, no tools: what it chooses, and with it what the choice has it do with what is its own,
        which the table commits with its answer (`own_part_and_answer`). Two such answers were
        two sessions of half a minute, each a single `answer` call. Returns False when a wake is needed after all: the
        seat asks for its tools, or the table refuses what it said."""
        table = self.sitting.table
        question = next((q for q in table.view(seat)["questions"] if q["waiting"][:1] == [seat]), None)
        if question is None or (seat, question["handle"]) in self.put:
            return False  # nothing to ask; or asked once already, and it wanted its tools
        self.put.add((seat, question["handle"]))
        asked = (f"{self.sitting.when()} {moments.asked(table, self.sitting.names, seat)} Answer wake=true, with an empty answer, if you need "
                 "your tools to decide or to carry it out.")
        at = len(table.events)
        (_, reply), = self.ask_all({seat: f"{asked}\n\n{self.sitting.news(seat)}\n\n{self.sitting.briefing(seat)}"}, _REQUEST)
        data = reply.data or {}
        said = not data.get("wake") and data.get("answer") not in (None, "")
        result = own_part_and_answer(lambda _, tool, args: table.act(seat, tool, args), table, seat,
                                     {"request": question["handle"], "answer": data["answer"], **{k: data[k] for k in ("mutations", "mana_sources") if k in data}}) if said else {}
        record = self.asked(seat, "request", f"a question from {self.sitting.names[question['from']]}", reply, respond=False, event=at, why=str(data.get("why", ""))[:300],
                            answer=data.get("answer"), **({"refused": result["error"].get("code")} if "error" in result else {}), **({"wake": True} if not said else {}),
                            only_in_transcript={"mutations": data["mutations"]} if data.get("mutations") else None)
        self.sitting.echo(f"turn {table.game.turn.number} {table.game.turn.step}: {self.sitting.names[seat]} answers {self.sitting.names[question['from']]}: "
                          + ("asks for its tools" if not said else f"refused ({record['refused']})" if "error" in result else str(data["answer"])[:120]))
        if not said or "error" in result:
            return False
        self.sitting.seen[seat] = len(table.events)
        return True

    def window(self, seats: list[int], situation: str) -> set[int]:
        """Ask several seats at once whether they would act now, with the stack empty on another player's
        turn. Without this nobody could ever kill an attacker, play a combat trick after blocks, or
        flash something in at the end of turn: the driver passes for everyone when nothing is on the stack."""
        game = self.sitting.table.game
        question = (f"It is {self.sitting.names[game.turn.active]}'s {game.turn.step} step, the stack is empty, and you have priority. {situation} Do you "
                    "want to act now, at instant speed: cast an instant or a card with flash, or activate an ability? Answer "
                    "act=false to pass. Answer act=true only if you would actually do it now; you will then be woken to do it.")
        prompts = {seat: f"{self.sitting.when()} {question}\n\n{self.sitting.news(seat)}\n\n{self.sitting.briefing(seat)}" for seat in seats}

        replies = self.ask_all(prompts, _WINDOW, quick=True)
        acting = set()
        for seat, reply in replies:
            data = reply.data or {}
            if data.get("act"):
                acting.add(seat)
                self.intentions[seat] = self._moment(), f"{situation} You chose to act now: {data.get('why', '')}"
            self.asked(seat, "window", f"{game.turn.step} window", reply, respond=bool(data.get("act")), why=data.get("why", ""))
        self.sitting.echo(f"turn {game.turn.number} {game.turn.step}: a chance to act: "
             + ", ".join(f"{self.sitting.names[s]} {'ACTS' if s in acting else 'passes'}" for s, _ in replies))
        return acting

    def offer_fix(self, seat: int, exact: list[tuple[str, dict]], of: dict) -> tuple[bool, str]:
        """Put the auditor's fixes to the seat they are for, with one question and no tools. Accepted, the table makes them
        as that seat's correction (`make_fix`), which the journal lays to those findings (`of`: `Corrections.of`). Not accepted, the seat either objects to the finding itself, and its reason
        goes to the judge at once (`Corrections.contest`), or it is woken to correct the table by hand. Returns whether
        they were accepted, and the objection if one was made. A correction left open is one the table refused part of."""
        if seat in self.sitting.passive:  # nobody plays the seat to accept or object: the fix the auditor wrote is made
            self.sitting.table.open_correction(seat, " | ".join(text for text, _ in exact), of=of)
            return self.make_fix(seat, exact), ""
        listed = "\n".join(f"- {text}\n  The fix, as changes to the table: {json.dumps(finding['fix_mutations'], ensure_ascii=False)}" for text, finding in exact)
        question = (f"{self.sitting.when()} The rules auditor found a problem with what you did, and has written down exactly how to put the table right:\n"
                    f"{listed}\nAnswer accept=true and the table makes exactly these changes for you, at once. Answer accept=false only if you "
                    "are sure the auditor is wrong, or that these changes are not what should happen. If the finding itself is wrong, also answer "
                    "contest=true and give your objection in `why`, quoting the card or the rule: a judge rules on it at once, and finally. If "
                    "there is a problem and only the fix is wrong, leave `contest` out: you are woken to correct the table yourself. The auditor "
                    "does raise false alarms, and a wrong correction damages the game as much as a missed one.")
        (_, reply), = self.ask_all({seat: f"{question}\n\n{self.sitting.news(seat)}\n\n{self.sitting.briefing(seat)}"}, _FIX)
        data = reply.data or {}
        accepted = bool(data.get("accept"))
        objection = str(data.get("why", "")).strip() if data.get("contest") and not accepted else ""
        self.asked(seat, "fix", "the auditor's fix", reply, respond=not accepted, why=data.get("why", ""), **({"contest": True} if objection else {}),
                   only_in_transcript={"fixes": [finding["fix_mutations"] for _, finding in exact]})
        self.sitting.echo(f"         {self.sitting.names[seat]} {'accepts' if accepted else 'contests' if objection else 'does not accept'} the auditor's fix: "
                          f"{data.get('why', '')[:120]}")
        if accepted:
            self.sitting.table.open_correction(seat, " | ".join(text for text, _ in exact), of=of)
            self.make_fix(seat, exact)
        return accepted, objection

    def make_fix(self, seat: int, exact: list[tuple[str, dict]]) -> bool:
        """Make the auditor's fixes as the correction that is open for this seat, each an `act` with the finding as its
        reason, and finish it. Returns whether all of it was made; if not, the correction stays open, to be made by hand
        (the fixes were tried on a copy a moment ago, so this is not expected)."""
        table = self.sitting.table
        for _, finding in exact:
            made = table.act(seat, "act", {"mutations": fixes.for_seat(table, seat, finding["fix_mutations"]),
                                           "because": f"the auditor's fix, accepted: {finding['summary']}"[:400]})
            if "error" in made:
                return False
        table.act(seat, "finish_step")
        self.sitting.seen[seat] = len(table.events)
        return True

    def asked(self, seat: int, question: str, about: str, reply, *, respond: bool, why: str = "", event: int | None = None,
              only_in_transcript: dict | None = None, **more) -> dict:
        """The record of one question without tools, in the report and in the seat's transcript: what it was about, what
        was answered and how long it took. `question` is the kind of question as data ("stack": something on the stack;
        "window": a chance to act with the stack empty; "triggers": its own waiting triggers; "fix": the auditor's fix;
        "request": another player's question), and `event` the number the journal's next event had when it was asked
        (the table stood as its event `event` - 1 left it), so that nobody has to read either from the wording of `about`
        or from the order of the rows."""
        game = self.sitting.table.game
        record = {"turn": game.turn.number, "seat": seat, "respond": respond, "why": why, "about": about, "stack": len(game.stack),
                  "seconds": round(reply.seconds, 1), "question": question, "event": len(self.sitting.table.events) if event is None else event, **more}
        self.sitting.report["triage"].append(record)
        self.sitting.directory.append(f"transcript-seat-{seat}.jsonl", {"kind": "triage", **record, **(only_in_transcript or {})})
        return record
