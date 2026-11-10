"""The one place the pilot suite touches the game driver.

A scenario must put to a pilot exactly what a game puts to it: the same system prompt, briefing, questions and tools.
So nothing of those is written here. The driver that plays pods is built over the scenario's table and asked to do what
it does in a game: decide opening hands, settle whatever needs no full session, wake a seat. This module is the whole
of what the suite needs from it, so that when the driver is restructured there is one file to bring into line:

    _Pod(directory, table, names, decks, runners, auditor_runner, database, cycles, rules, echo, *, triage_runners, primers,
         generic, refresh_before_blocks, background_audits, hook_library)   the driver over a table that already exists
    pod.opening_hands(server)     every undecided seat is asked to keep or mulligan, until all have kept
    pod.settle() -> str           "wake", "audit", "loss", "over", "stuck" or "dispute": why the driver stopped
    pod.wake(server, seat, kind)  one session with tools for the seat the table waits for
    pod.tools_for(token)          what the MCP server serves a wake's token
    pod.cleared, pod.seen         the journal's length when a pending loss was last cleared; each seat's place in the log
    pod.report["wakes"]           one record a wake: seat, kind, tool_calls, tool_errors, forced, summary
    pod.report["triage"]          one record a tool-less question: seat, why
    _default_action(table, seat)  what the driver does for a seat that stopped while the table still waited for it

and of the table (`Table`): `expected`, `act`, `view`, `release`, `events`, `on_event`, `game`.

No auditor sits behind a scenario. A rules audit is another measurement (`fcsim audit suite`), a scenario is a turn
long, and the checks read what the pilot chose, not whether every effect was carried out to the letter. Where the
driver would stop for an audit the table is released, and a player the rules say has lost is removed as the driver
removes one.
"""

from __future__ import annotations

from pathlib import Path

from ..agents import Budget, Reply, RunnerError
from ..cards import CardDatabase
from ..mcp import McpServer
from ..play.gamedir import GameDirectory
from ..play.pod import _default_action, _Pod
from .checks import Observer
from .scenario import Position


class NoAuditor:
    """Stands where the auditor's runner would. Nothing in a scenario is audited, so being asked is a bug."""
    backend, model, effort = "none", "none", None

    def __init__(self) -> None:
        self.budget = Budget(max_calls=1, max_cost_usd=None)

    def ask(self, *_, **__) -> Reply:
        raise RunnerError("A pilot scenario has no auditor, and the driver asked for one.")


class Switchboard:
    """One MCP server for all the scenarios of a run: a wake's token is answered by the driver of whichever scenario is
    being played. Starting and stopping a server for each cost half a second a scenario, most of what a scripted line takes."""

    def __init__(self) -> None:
        self.session: Session | None = None
        self.server = McpServer(lambda token: self.session.pod.tools_for(token) if self.session else None)
        self.held = 0

    def __enter__(self) -> Switchboard:  # entered by a run and again by each scenario in it: the server lives as long as the outermost
        if not self.held:
            self.server.start()
        self.held += 1
        return self

    def __exit__(self, *exc) -> None:
        self.held -= 1
        if not self.held:
            self.server.stop()


class Session:
    """One scenario being played: the driver over its table, and the loop a game's `run` makes around it, cut to the
    scenario's length. `runners[i]` answers for seat i; only the pilot's is ever given tools. `quick[i]`, if given,
    answers the questions a game asks seat i at lower effort: whether it responds while holding nothing it could cast,
    whether it acts in a window, what its waiting triggers do."""

    def __init__(self, position: Position, runners: list, database: CardDatabase, out_root: str | Path, *, quick: list | None = None,
                 generic: str = "", rules=None, echo=lambda line: None):
        self.position, self.table, self.pilot = position, position.table, position.pilot
        self.own = self.table.game.turn.active == self.pilot   # whether the turn the scenario is about is the pilot's own
        directory = GameDirectory(out_root, "pilot_" + position.scenario["id"], position.scenario.get("seed", 1))
        self.pod = _Pod(directory, self.table, position.names, position.decks, runners, NoAuditor(), database, 10 ** 6, rules, echo,
                        triage_runners=quick, primers=None, generic=generic, refresh_before_blocks=False, background_audits=False, hook_library=None)
        self.pod.seen = [position.news_from] * len(position.names)  # what the script had the others do is news; the setting up is not
        self.observer = Observer(self.table, self.pilot)
        journal = self.table.on_event

        def committed(event: dict) -> None:
            journal(event)
            self.observer.see(event)
        self.table.on_event = committed

    def play(self, switchboard: Switchboard, *, stop=lambda: False, max_wakes: int = 8) -> None:
        """Until the turn the scenario began in is over, the game is, or `stop` says so. The pilot is woken whenever the
        table waits for it; another seat does what the scenario says of it, or what the driver would do for a seat that
        had nothing to say."""
        table, pod, server = self.table, self.pod, switchboard.server
        switchboard.session = self
        turn, own = table.game.turn.number, self.own
        if table.game.control.kind == "setup":
            pod.opening_hands(server)
            return
        for _ in range(200):
            if stop() or self.wakes() >= max_wakes:
                return
            why = pod.settle()
            game = table.game
            if game.turn.number != turn or (why == "audit" and game.control.detail["resume"]["do"] == "next_turn"):
                if own:
                    self.observer.turn_ended()
                return
            if why == "audit":
                table.release()
            elif why == "loss":
                pod.cleared = len(table.events)  # nothing is audited here: the loss stands, and the driver applies it
            elif why != "wake":
                return
            else:
                seat, kind = table.expected()[0]
                before = len(table.events)
                if seat == self.pilot:
                    pod.wake(server, seat, kind)
                elif not self.others(seat, kind):
                    _default_action(table, seat)
                if len(table.events) == before:
                    return  # nobody could act: never spin

    def others(self, seat: int, kind: str) -> bool:
        """What the scenario says another seat does at this point: the blocks it has ready for the attackers that came."""
        if kind != "declare_blockers":
            return False
        game, view = self.table.game, self.table.view(seat)
        mine = {c["name"]: c["handle"] for c in view["battlefield"] if c["controller"] == seat and not c["tapped"]}
        coming = {}
        for attack in view["turn"]["attackers"]:
            obj = game.objects[self.table.handles[seat].resolve("c", attack["attacker"])]
            if attack["target"].get("seat") == seat:
                coming.setdefault(obj.name, attack["attacker"])
        blocks = [{"blocker": mine[b["blocker"]], "attacker": coming[b["attacker"]]} for b in self.position.scenario.get("blocks", [])
                  if b["blocker"] in mine and b["attacker"] in coming]
        return bool(blocks) and "error" not in self.table.act(seat, "declare_blockers", {"blocks": blocks})

    def wakes(self) -> int:
        return sum(1 for wake in self.pod.report["wakes"] if wake["seat"] == self.pilot and wake["kind"] != "mulligan")

    def outcome(self) -> dict:
        mine = [wake for wake in self.pod.report["wakes"] if wake["seat"] == self.pilot]
        if self.table.game.control.kind == "over" and self.own:
            self.observer.turn_ended()
        return {**self.observer.outcome(tool_calls=sum(w["tool_calls"] for w in mine), errors=sum(len(w["tool_errors"]) for w in mine)),
                "wakes": len(mine), "forced": [w["forced"] for w in mine if w["forced"]],
                # The pilot's own words, for whoever reads why a run failed: what it said of each question and at the end of each session.
                "said": [t["why"] for t in self.pod.report["triage"] if t["seat"] == self.pilot and t.get("why")] + [w["summary"] for w in mine if w["summary"]]}
