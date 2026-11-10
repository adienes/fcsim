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
from ..table import Table
from ..tools import STEP_TOOLS, SeatTools
from ..tools import plan as plans
from . import briefing as brief
from .briefing import WHY, arithmetic, correction
from .questions import Questions
from .scheduler import Scheduler, default_action
from .sitting import Sitting

_REPLIES_PER_WAKE = 3


class Sessions:
    def __init__(self, sitting: Sitting, scheduler: Scheduler, questions: Questions) -> None:
        self.sitting, self.scheduler, self.questions = sitting, scheduler, questions
        self.current: dict = {}  # the wake that is open: its tools, its token, its seat, what its session has been shown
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
        tools, me = self.current["tools"], self.current["seat"]
        first = _comes_first(self.sitting.table, me, name)
        if first is not None:
            # Asked for a step early: the call that brings its moment is made first, as an explicit call of its own.
            led, back = self.one(f"{request_id}:first", *first, within=within or name)
            if "error" in led or self.current["ended"] or self.sitting.table.game.control.detail.get("action") != name:
                return {**led, "refused": f"`{name}` was not made: `{first[0]}` was made first to reach it, and the table did not come to it."}, back
            result, back = self.one(request_id, name, arguments, within=within)
            return {**result, **({"log": [*led.get("log", []), *result.get("log", [])]} if "log" in result else {})}, back
        result = tools.call(request_id, name, arguments, within=within)
        if name == "say" and result.get("ok") and arguments.get("to") and self.current["replies"] < _REPLIES_PER_WAKE:
            self.current["replies"] += 1
            try:
                result = {**result, "replies": self.questions.table_talk(me, str(arguments.get("text", "")), arguments["to"])}
            except RunnerError:
                pass  # talk is a courtesy: a failed question must not cost the speaker its turn
        back = False
        if not self.sitting.holds_pen(me) and not self.current["ended"]:
            # The pen has left this seat. A new session costs seconds of start-up and a fresh read of
            # everything, so first do what needs no other player's full attention: if nobody responds
            # and the pen comes straight back, this wake simply carries on.
            try:
                back = self.scheduler.settle(me) == "yours"
            except RunnerError:
                back = False  # a failed respond-or-pass question; the main loop will meet it again and report it
            if not back:
                self.sitting.table.close_wake(self.current["wake"])
                self.current["ended"] = True
        return result, back

    def told(self, result: dict, back: bool, *, planned: bool = False) -> dict:
        """A result as the player reads it: with the table as it now stands when the wake carries on (after a plan, or
        when the pen left and came straight back), and with the word to stop when the table is no longer waiting."""
        me = self.current["seat"]
        if self.current["ended"]:
            # Ended by the driver with the pen still in this seat's hand only where a loss decides the game (`Scheduler.settle`).
            why = "The game stops here to be checked, because the losses the table has still to apply decide it." if self.sitting.holds_pen(me) \
                else "The table is no longer waiting for you."
            return {**result, "wake": f"{why} Stop calling tools and give your summary."} if "pen" in result or planned else result
        if not (back or planned):
            return result
        control = self.sitting.table.game.control
        why = control.detail.get("action", control.kind)
        result = {**result, "pen": {"kind": why, "seats": control.seats},
                  "carry_on": ("The table is waiting for you: " if planned else "Nobody else acted and the table is waiting for you again: ")
                              + f"{WHY.get(why, why)}{arithmetic(self.sitting.table, me)} Here is the table as it now stands.", "news": self.sitting.news(me),
                  "table": self.sitting.briefing(me, known=self.current["shown"])}  # the cards it was briefed on are in its session already
        self.current["shown"] |= self.sitting.shown(me)
        self.sitting.seen[me] = len(self.sitting.table.events)
        return result

    def plan(self, request_id: str, arguments: dict) -> dict:
        """A list of calls made one after another for the seat whose wake this is (see `tools.plan`)."""
        tools, me = self.current["tools"], self.current["seat"]
        record, steps = tools.begin_plan(arguments), arguments.get("steps")
        wrong = plans.problem(steps, STEP_TOOLS)
        if wrong is not None:
            record["error"] = "bad_plan"
            return {"error": {"code": "bad_plan", "message": f"That is not a plan: {wrong}. Nothing was done."}}
        result = plans.run(self.sitting.table, me, steps, lambda index, tool, args: self.one(f"{request_id}:{index}", tool, args, within="plan")[0],
                           lambda: not self.current["ended"])
        record["plan"] = result["plan"]
        return self.told(result, False, planned=True)

    def wake(self, seat: int, kind: str, extra: str = "") -> None:
        """One session of this seat: its briefing, its tools, and the record of what it did. `kind` is why the table is
        waiting for it; `extra` replaces the usual sentence about that. A seat that stops while the table still waits for it
        has the default made for it, so that the game moves on."""
        at, table = self.sitting, self.sitting.table
        token, handle = secrets.token_hex(16), table.open_wake(seat, kind)
        self.current.update(tools=SeatTools(table, seat, handle, database=at.database, rules=at.rules, opening=kind == "mulligan"), token=token, wake=handle,
                       seat=seat, ended=False, replies=0, shown=at.shown(seat), plans={})
        game = table.game
        self.scheduler.windows.get((game.turn.number, game.turn.step), set()).discard(seat)
        if kind == "correction" and not extra:
            extra = correction(game.control.detail)
        if kind == "priority" and not extra and self.scheduler.arrived.get(seat):
            extra = brief.arrival(self.scheduler.arrived.pop(seat))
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


def _comes_first(table: Table, seat: int, name: str) -> tuple[str, dict] | None:
    """The call that must be made before this one, where a player asks for something a step early and means both. An
    attack declared from a main phase is the one case the games show: seven of one game's eight calls refused for the pen
    were `declare_attackers` made while the player still had priority in its main phase."""
    game = table.game
    if name == "declare_attackers" and game.control.kind == "priority" and game.control.seats == [seat] and game.turn.active == seat \
            and not game.stack and game.turn.step in ("main1", "begin_combat"):
        return "pass_priority", {"until": "declare_attackers"}
    return None
