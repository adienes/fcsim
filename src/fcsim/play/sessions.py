"""A seat's sessions: a wake, the tools it is given, and what happens after each call it makes.

A wake is one session of a seat's model with the table's tools, opened because the table is waiting for that seat. Every
call the session makes comes through `one`: the call itself, then whatever needs no other player's full attention, so
that a seat whose spell nobody answers simply carries on. A plan is several such calls in one round trip.
"""

from __future__ import annotations

import contextlib
import secrets
import time

from ..agents import RunnerError
from ..agents.runner import Reply, transient
from ..mcp import McpServer
from ..table import STEPS, Table
from ..tools import STEP_TOOLS, SeatTools
from ..tools import plan as plans
from . import briefing as brief
from .briefing import WHY, arithmetic, correction
from .questions import Questions
from .scheduler import Scheduler, default_action, wants_asking
from .sitting import Sitting

_REPLIES_PER_WAKE = 3
_PASSES_ON = 12  # the most passes the driver makes again after one call: a turn has no more steps than that


class Sessions:
    def __init__(self, sitting: Sitting, scheduler: Scheduler, questions: Questions) -> None:
        self.sitting, self.scheduler, self.questions = sitting, scheduler, questions
        self.current: dict = {}  # the wake that is open: its tools, its token, its seat, what its session has been shown
        self.heard: set[int] = set()  # the questions whose answers the seat that asked has been told
        self.server: McpServer | None = None

    @contextlib.contextmanager
    def serving(self, server: McpServer | None = None):
        """The tool server, up for as long as wakes are to be opened. A `server` that is already up is borrowed instead:
        it answers for this game until the block ends, and is left running for whoever lent it."""
        if server is None:
            with McpServer(self.tools_for) as started, self.serving(started):
                yield started
            return
        lent, server.tools_for, self.server = server.tools_for, self.tools_for, server
        try:
            yield server
        finally:
            server.tools_for, self.server = lent, None

    def tools_for(self, token: str):
        tools = self.current.get("tools")
        if tools is None or token != self.current.get("token"):
            return None

        def call(request_id: str, name: str, arguments: dict) -> dict:
            if name != "plan":
                return self.told(*self.one(request_id, name, arguments))
            answered = self.current["plans"]  # a request repeated (a retry over the wire) is answered as it was, and acts once
            if request_id not in answered:
                answered[request_id] = self.plan(request_id, arguments)
            return answered[request_id]
        return tools.definitions, call

    def one(self, request_id: str, name: str, arguments: dict, *, within: str | None = None) -> tuple[dict, bool]:
        """One call of the seat whose wake this is, and what needs no other player's full attention after it. Returns the
        result, and whether the pen left this seat and came straight back (nobody responded). Every call a player makes
        comes through here, a step of a plan included."""
        tools, me, table = self.current["tools"], self.current["seat"], self.sitting.table
        first = _comes_first(table, me, name)
        if first is not None:
            return self.early(request_id, name, arguments, first, within)
        if name == "skip_trigger" and (upheld := self.declined(me, arguments)) is not None:
            return upheld, False
        # What it asks to be passed through, as the table stands before the call: remembered only from a seat's last call.
        asked = {"until": arguments["until"], "turn": table.game.turn.number, "stack": {item.id for item in table.game.stack},
                 "known": plans.known(table, me), "since": len(table.events)} if isinstance(arguments.get("until"), str) else None
        result = tools.call(request_id, name, arguments, within=within)
        self.current["passing"] = asked if "error" not in result and not result.get("refused") else None
        if name == "say" and result.get("ok") and arguments.get("to") and self.current["replies"] < _REPLIES_PER_WAKE:
            self.current["replies"] += 1
            try:
                result = {**result, "replies": self.questions.table_talk(me, str(arguments.get("text", "")), arguments["to"])}
            except RunnerError:
                pass  # talk is a courtesy: a failed question must not cost the speaker its turn
        back = self.settled(me)
        for again in range(_PASSES_ON):
            if self.current["ended"] or not self.sitting.holds_pen(me) or (until := self.passing_on(me)) is None:
                break
            # The pass it asked for lapsed at something it has already answered for, and nothing new is there to decide: the
            # pass is made again, as the explicit call it would have made. A second "pass until cleanup" was a round trip.
            passed = table.call(self.current["wake"], f"{request_id}:on{again}", "pass_priority", {"until": until} if until else {})
            if "error" in passed:
                break
            result, back = {**result, "log": [*result.get("log", []), *passed.get("log", [])], "pen": passed["pen"]}, True
            self.settled(me)
        return result, back

    def declined(self, me: int, arguments: dict) -> dict | None:
        """A seat declines a waiting trigger in its session. One that an audit's finding put in front of it goes to the
        judge first, with the seat's reason as its objection (`Corrections.declined`). Returns None where the decline is
        to be made as asked, and otherwise what the seat is told in its place: the judge upheld the finding, and the
        trigger still waits."""
        table, corrections = self.sitting.table, self.scheduler.audits.corrections
        pending = table.handles[me].resolve("t", arguments.get("pending"))
        if pending is None or corrections.declined(me, pending, str(arguments.get("because") or "declined")) in (None, "overrule"):
            return None
        ruling = self.sitting.report["rulings"][-1]
        return {"ok": True, "pen": {"kind": table.game.control.waits_for, "seats": table.game.control.seats},
                "refused": f"The trigger was not declined. The auditor's finding put it in front of you, your reason went to the judge as your objection, and the "
                           f"judge did not agree: {ruling['explanation']} The ruling is final: put the trigger on the stack with add_trigger."}

    def settled(self, me: int) -> bool:
        """After a call of the seat whose wake this is: if the pen has left it, do what needs no other player's full
        attention. Returns whether the pen left and came straight back (nobody responded), so that the wake carries on;
        if it did not come back, the wake is over."""
        if self.sitting.holds_pen(me) or self.current["ended"]:
            return False
        # A new session costs seconds of start-up and a fresh read of everything: if nobody responds and the pen comes
        # straight back, this wake simply carries on.
        try:
            back = self.scheduler.settle(me, stays=self.current.get("ahead") not in (None, *_FOR_A_MAIN_PHASE)) == "yours"
        except RunnerError:
            back = False  # a failed respond-or-pass question; the main loop will meet it again and report it
        if not back:
            self.sitting.table.close_wake(self.current["wake"])
            self.current["ended"] = True
        return back

    def passing_on(self, me: int) -> str | None:
        """The pen has come back to a seat whose last call asked to pass until a later step: that step, if the pass should
        be made again without asking; "" for a single pass, where another player's spell or ability is on the stack and the
        seat's own standing policy says it is not asked about such; None if the seat has something to decide. The table
        drops an `until` as soon as anything is on the stack. What was there when the seat asked, it asked to pass
        through; what another player has put there since, its policy answers for, as it does when no wake is open; a card
        it had not seen, a random outcome, or something new of its own, it decides."""
        asked, table = self.current.get("passing"), self.sitting.table
        game = table.game
        if asked is None or game.control.kind != "priority" or game.control.seats != [me] or game.turn.number != asked["turn"] \
                or asked["until"] not in STEPS or STEPS.index(game.turn.step) >= STEPS.index(asked["until"]):
            return None
        if plans.known(table, me) - asked["known"] or plans.chance(table.events[asked["since"]:]):
            return None
        new = [item for item in game.stack if item.id not in asked["stack"]]
        if not new:
            return asked["until"]
        return "" if all(item.controller != me for item in new) and not wants_asking(table, me) else None

    def early(self, request_id: str, name: str, arguments: dict, first: tuple[str, dict], within: str | None) -> tuple[dict, bool]:
        """A call asked for a moment early (`_comes_first`): the call that brings its moment is made first, as an explicit
        call of its own, and then the call itself. Where the driver deals the combat damage on the way, because nothing has
        happened since the attack, damage asked for as the table proposes it has been dealt, and what is left of the call
        is its pass."""
        table, me, before = self.sitting.table, self.current["seat"], len(self.sitting.table.events)
        led, back = self.one(f"{request_id}:first", *first, within=within or name)
        control, rest = table.game.control, None
        came = (control.kind == "resolution" and control.seats == [me]) if name == "resolve" else control.detail.get("action") == name
        if "error" not in led and not self.current["ended"] and came:
            rest = name, arguments
        elif arguments.get("as_proposed") and any(e["tool"] == name and e["seat"] == me for e in table.events[before:]):
            onward = {"until": arguments["until"]} if arguments.get("until") else {} if arguments.get("pass") else None
            if onward is None or self.current["ended"] or not self.sitting.holds_pen(me):
                return led, back
            rest = "pass_priority", onward
        if rest is None:
            return {**led, "refused": f"`{name}` was not made: `{first[0]}` was made first to reach it, and the table did not come to it."}, back
        result, back = self.one(request_id, *rest, within=within)
        return {**result, **({"log": [*led.get("log", []), *result.get("log", [])]} if "log" in result else {})}, back

    def told(self, result: dict, back: bool, *, planned: bool = False) -> dict:
        """A result as the player reads it: with the table as it now stands when the wake carries on (after a plan, or
        when the pen left and came straight back), and with the word to stop when the table is no longer waiting."""
        me = self.current["seat"]
        if self.current["ended"]:
            # Ended by the driver with the pen still in this seat's hand only where a loss decides the game (`Scheduler.settle`).
            why = "The game stops here to be checked, because the losses the table has still to apply decide it." if self.sitting.holds_pen(me) \
                else self.gone(me)
            return {**result, "wake": f"{why} Stop calling tools and give your summary."} if "pen" in result or planned else result
        if not (back or planned):
            return result
        control = self.sitting.table.game.control
        why = control.detail.get("action", control.kind)
        heard = self.heard_back(me) if why == "resolution" else ""
        lead = "The table is waiting for you: " if planned else "The table is waiting for you again: " if heard else "Nobody else acted and the table is waiting for you again: "
        result = {**result, "pen": {"kind": why, "seats": control.seats},
                  "carry_on": f"{lead}{WHY.get(why, why)}{' ' + heard if heard else ''}{arithmetic(self.sitting.table, me)} Here is the table as it now stands.",
                  "news": self.sitting.news(me),
                  "table": self.sitting.briefing(me, known=self.current["shown"])}  # the cards it was briefed on are in its session already
        self.current["shown"] |= self.sitting.shown(me)
        self.sitting.seen[me] = len(self.sitting.table.events)
        return result

    def heard_back(self, me: int) -> str:
        """What the players this seat asked have answered and done, said once, as it goes on resolving (`briefing.answered`)."""
        new = {r["id"] for r in self.sitting.table.game.requests if r["from"] == me and r["status"] == "answered"} - self.heard
        self.heard |= new
        return brief.answered(self.sitting.table, self.sitting.names, new) if new else ""

    def plan(self, request_id: str, arguments: dict) -> dict:
        """A list of calls made one after another for the seat whose wake this is (see `tools.plan`)."""
        tools, me = self.current["tools"], self.current["seat"]
        record, steps = tools.begin_plan(arguments), arguments.get("steps")
        wrong = plans.problem(steps, STEP_TOOLS)
        if wrong is not None:
            record["error"] = "bad_plan"
            return {"error": {"code": "bad_plan", "message": f"That is not a plan: {wrong}. Nothing was done."}}
        def step(index: int, tool: str, args: dict) -> dict:
            self.current["ahead"] = steps[index + 1]["tool"] if index + 1 < len(steps) else None  # what the plan does next, for `settled`
            return self.one(f"{request_id}:{index}", tool, args, within="plan")[0]
        result = plans.run(self.sitting.table, me, steps, step, lambda: not self.current["ended"])
        self.current["ahead"] = None
        record["plan"] = result["plan"]
        if self.current["ended"] and (kept := self.left_undone(request_id, steps, len(result["results"]))):
            result = {**result, "kept": kept}
        return self.told(result, False, planned=True)

    def gone(self, me: int) -> str:
        """What a seat is told when the table has stopped waiting for it: whom it waits for now, and that an attack of its
        own is not over. One pilot's pass to its combat damage ended its wake at the blocks, and it wrote that its "last
        step, dealing combat damage, didn't happen ... probably because an opponent got priority during combat"."""
        game = self.sitting.table.game
        control = game.control
        who = " and ".join(self.sitting.names[seat] for seat in control.seats)
        attack = game.turn.active == me and game.turn.attackers and game.turn.step in ("declare_attackers", "declare_blockers")
        return ("The table is no longer waiting for you" + (f": it is waiting for {who}{_WAITS.get(control.waits_for, '')}" if who else "") + "."
                + (" Your attack is not over: you will be woken again for its damage, or once the table has dealt it." if attack else ""))

    def left_undone(self, request_id: str, steps: list[dict], made: int) -> str:
        """The wake is over and its plan has steps that were not made. What they said that needs no pen is done all the
        same, and the result says so: the notes and the response policy of a last pass are recorded, as a player's last
        act is often to save its notes; and a trigger of its own that it was about to put on the stack beside the ones the
        table listed is put in front of it again, to be dealt with before anyone next receives priority. In one game a
        plan that stopped at the blocks left its player without notes or a policy, twice, and one whose last listed trigger
        took the pen with it left a trigger to be added a wake later, "at my next chance"."""
        table, me, wake = self.sitting.table, self.current["seat"], self.current["wake"]
        undone, kept = [(number, step["tool"], step.get("args") or {}) for number, step in enumerate(steps[made:], made + 1)], []
        notes = next((args["text" if tool == "write_notes" else "notes"] for _, tool, args in reversed(undone)
                      if tool in ("write_notes", "pass_priority") and isinstance(args.get("text" if tool == "write_notes" else "notes"), str)), None)
        policy = next((args for _, tool, args in reversed(undone) if tool == "pass_priority" and args.get("policy")), None)
        if notes is not None and "error" not in table.call(wake, f"{request_id}:notes", "write_notes", {"text": notes}):
            kept.append("your notes were written")
        if policy is not None and "error" not in table.call(wake, f"{request_id}:policy", "set_response_policy", {
                "policy": policy["policy"], **({"hold_for_end_step": policy["hold_for_end_step"]} if "hold_for_end_step" in policy else {})}):
            kept.append(f"your response policy was set to \"{policy['policy']}\"")
        answered = made and steps[made - 1]["tool"] in ("add_trigger", "skip_trigger")
        for number, tool, args in undone if answered and table.game.control.kind != "over" else ():
            if tool != "add_trigger" or args.get("pending") is not None or not str(args.get("text") or "").strip():
                break
            source = table.game.objects.get(table.handles[me].resolve("c", args.get("source")) or -1)
            table.queue_trigger(me, brief.planned_trigger(str(args["text"]).strip(), source.name if source is not None else "", number))
            kept.append(f"the trigger of step {number} is put in front of you again, and the table waits for it before anyone next receives priority")
        return "Of the steps not made: " + "; ".join(kept) + "." if kept else ""

    def wake(self, seat: int, kind: str, extra: str = "") -> None:
        """One session of this seat: its briefing, its tools, and the record of what it did. `kind` is why the table is
        waiting for it; `extra` replaces the usual sentence about that. A seat that stops while the table still waits for it
        has the default made for it, so that the game moves on."""
        at, table = self.sitting, self.sitting.table
        token, handle = secrets.token_hex(16), table.open_wake(seat, kind)
        self.current.update(tools=SeatTools(table, seat, handle, database=at.database, rules=at.rules, opening=kind == "mulligan"), token=token, wake=handle,
                       seat=seat, ended=False, replies=0, shown=at.shown(seat), plans={}, passing=None, ahead=None)
        game = table.game
        self.scheduler.windows.get((game.turn.number, game.turn.step), set()).discard(seat)
        if kind == "correction" and not extra:
            extra = correction(game.control.detail)
        if kind == "priority" and not extra and self.scheduler.arrived.get(seat):
            extra = brief.arrival(self.scheduler.arrived.pop(seat))
        if kind == "request" and not extra:
            extra = brief.asked(table, at.names, seat)
        if kind == "triggers" and not extra:
            corrections = self.scheduler.audits.corrections
            found = [t["handle"] for t in table.view(seat)["waiting_triggers"] if t["seat"] == seat and corrections.found(table.handles[seat].resolve("t", t["handle"]))]
            # One the judge has already ruled on is the seat's to put on the stack, and it is told so.
            ruled = [handle for handle in found if table.handles[seat].resolve("t", handle) in corrections.final]
            extra = " ".join([WHY[kind], *([brief.found_missed([h for h in found if h not in ruled])] if set(found) - set(ruled) else []),
                              *([f"The judge has ruled on [{'], ['.join(ruled)}], and the ruling is final: put it on the stack."] if ruled else [])])
        if kind == "resolution" and not extra and (heard := self.heard_back(seat)):
            extra = f"{WHY[kind]} {heard}"
        prompt = f"{at.when()} {extra or WHY.get(kind, 'The table is waiting for you.')}{arithmetic(table, seat)}\n\n{at.news(seat)}\n\n{at.briefing(seat)}"
        at.echo(f"turn {game.turn.number} {game.turn.step}: {at.names[seat]} ({kind}) ...")
        started = len(table.events)
        failed = None
        for pause in (30, 90, 180, None):
            try:
                reply = at.roles.wake(seat, kind).ask(at.systems[seat], prompt, tools=self.server.connection(
                    token, tuple(t["name"] for t in self.current["tools"].definitions)))
                break
            except RunnerError as error:
                if not transient(str(error)) or pause is None:
                    raise
                if any(not c["error"] and c["tool"] not in ("get_view", "get_log", "lookup_card", "lookup_rule", "plan")
                       for c in self.current["tools"].calls):
                    # It acted before the session failed. Asked again with the same prompt it would act from a board that has
                    # moved; so the wake ends as it stands, and the table, still waiting for this seat, wakes it with a fresh briefing.
                    failed = str(error)
                    reply = Reply(data=None, text=f"(The session failed after {len(self.current['tools'].calls)} tool call(s): {failed[:160]})")
                    at.echo(f"         {at.names[seat]}'s session failed on the API's side after acting; it will be woken again")
                    break
                at.echo(f"         {at.names[seat]}'s session failed on the API's side before acting ({str(error)[:100]}); again in {pause} s")
                time.sleep(pause)
        table.close_wake(handle)
        forced = None
        if failed is None and not self.current["ended"] and at.holds_pen(seat):
            # It stopped while the table still waited for it. Not so where the driver ended the wake: in one game the two
            # wakes "the driver had to finish" were the two in which a seat had just killed a player, stopped by the driver
            # for the audit and then passed for, as if it had walked away.
            forced = default_action(table, seat)
        at.seen[seat] = len(table.events)
        entry = {"seat": seat, "turn": game.turn.number, "kind": kind, "summary": reply.text, "events": [started, len(table.events)],
                 "tool_calls": self.current["tools"].round_trips, "calls_made": sum(1 for c in self.current["tools"].calls if c["tool"] != "plan"),
                 "tool_errors": [c for c in self.current["tools"].calls if c["error"]],
                 "forced": forced, "seconds": round(reply.seconds, 1), "estimated_cost_usd": reply.estimated_cost_usd}
        at.report["wakes"].append(entry)
        at.directory.append(f"transcript-seat-{seat}.jsonl", {**entry, "calls": self.current["tools"].calls})
        at.directory.write(f"notes-seat-{seat}.md", table.notes[seat])
        self.current.update(tools=None, token=None, wake=None)


# The turn actions a seat may ask for a step early, each with the steps of its own turn it may be asked from.
_EARLY = {"declare_attackers": ("main1", "begin_combat"), "combat_damage": ("declare_attackers", "declare_blockers")}
# The steps of a plan that are never made in an upkeep or a draw step: with one of them next, the driver passes on to the main phase as ever.
_FOR_A_MAIN_PHASE = ("play_land", "declare_attackers")
# What the table is waiting for another player to do, as a seat whose wake has ended is told it.
_WAITS = {"priority": ", who has priority", "declare_blockers": " to declare blockers", "triggers": " to put a trigger on the stack",
          "resolution": " to resolve a spell or ability", "request": " to answer a question", "combat_damage": " to deal combat damage"}


def _comes_first(table: Table, seat: int, name: str) -> tuple[str, dict] | None:
    """The call that must be made before this one, where a player asks for something a moment early and means both: an
    attack declared from a main phase (seven of one game's eight calls refused for the pen were that); the damage of
    an attack that something interrupted, asked for while its player still has priority before or after blocks (a pass
    "until main2" stopped there for the damage, and the plan it was a step of went on into a refusal); and the resolution
    of its own spell or ability, asked for while it is on top of the stack and its player has priority, which the pass
    that lets it resolve comes before (three of one game's seven such refusals, each followed by that pass)."""
    game = table.game
    mine = game.control.kind == "priority" and game.control.seats == [seat]
    if name in _EARLY and mine and game.turn.active == seat and not game.stack and game.turn.step in _EARLY[name] and (name == "declare_attackers" or game.turn.attackers):
        return "pass_priority", {"until": name}
    if name == "resolve" and mine and game.stack and game.stack[-1].controller == seat:
        return "pass_priority", {}
    return None
