"""One decision, put to one seat as a game puts it.

A game is the driver's loop round a table from the opening hands to the last turn. `play_decision` is the same driver
over a table that already stands somewhere (a written position), for as long as one decision takes: the seat is asked
what a game would ask it there (its opening hand; whether it responds or acts; a session with tools whenever the table
waits for it), with the system prompt, briefing, questions and tools of a game, until the turn the position is in is
over. Nothing of what the seat is shown is made here: it is the driver's own, so a measurement taken this way is a
measurement of what a pilot meets in a game.

Nobody audits a decision. Where a game would stop for an audit the table goes on, and a player the rules say has lost
leaves there: at once when the loss is seen between two sessions, and no later than the end of the turn.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..agents import Nobody, Roles, Runner
from ..cards import CardDatabase
from ..mcp import McpServer
from ..rules import RulesReference
from ..table import Table
from .gamedir import GameDirectory
from .pod import Pod
from .scheduler import default_action


@dataclass
class Decision:
    """What a seat did with a decision, as the driver recorded it. What happened at the table is in the table's events."""
    wakes: list[dict]        # its sessions with tools, as a game's report has them: kind, tool_calls, calls_made, tool_errors, forced, summary
    questions: list[dict]    # what it was asked without tools, and what it said: about, respond, why
    turn_over: bool          # the turn the position was in ran to its end, or the game did


def tool_server() -> McpServer:
    """A tool server to lend to several decisions, one after another (`server=`): starting one for each cost half a
    second, most of what a scripted line takes. Use it as a context manager; it answers nobody between decisions."""
    return McpServer(lambda token: None)


def play_decision(table: Table, seat: int, names: list[str], decks: list, runners: list[Runner], database: CardDatabase,
                  directory: GameDirectory, *, quick: list[Runner] | None = None, others: Callable[[int, str], bool] | None = None,
                  news_from: int = 0, generic: str = "", rules: RulesReference | None = None, on_event: Callable[[dict], None] | None = None,
                  stop: Callable[[], bool] = lambda: False, max_wakes: int = 8, turns: int = 1, server: McpServer | None = None,
                  echo: Callable[[str], None] = lambda line: None) -> Decision:
    """Play on from where `table` stands until `turns` table turns end, the game ends, `stop()` says so, or `seat` has
    had `max_wakes` sessions. `seat` is woken whenever the table waits for it; of the seats, only it is ever given tools.

    `runners[i]` answers for seat i, and `quick[i]`, if given, answers the questions a game asks seat i without tools at
    lower effort (a pod's triage role). When the table waits for another seat, `others(seat, kind)` may act for it and
    say that it did; otherwise the driver does what it does for a player who stopped with the table still waiting.
    Events up to `news_from` are how the position was set up, and are news to nobody. `on_event` is given each event
    as the table commits it, after the journal has it. The game directory is written as a game's is, under `directory`."""
    pod = Pod(directory, table, names, decks, Roles(seats=list(runners), auditor=Nobody(), triage=quick), database, 10 ** 6, rules, echo,
              generic=generic, refresh_before_blocks=False, background_audits=False)
    pod.sitting.seen = [news_from] * len(names)
    if on_event is not None:
        journal = table.on_event

        def committed(event: dict) -> None:
            journal(event)
            on_event(event)
        table.on_event = committed
    report, last_turn = pod.sitting.report, table.game.turn.number + turns - 1

    def woken() -> int:
        return sum(1 for wake in report["wakes"] if wake["seat"] == seat and wake["kind"] != "mulligan")

    def turn_played() -> bool:
        """Run the game's scheduler through the final turn, including its end-of-turn checkpoint."""
        for _ in range(200):
            if table.game.turn.number > last_turn or table.game.control.kind == "over":
                return True
            if stop():
                return False
            why = pod.scheduler.settle()
            if why == "over":
                return True
            if why == "audit":
                # Nothing is audited here, so every checkpoint is released as a game releases it once its audit is done,
                # the one between turns too: that is where the table removes a player who has lost. A pilot that dealt the
                # last damage and passed to the end of its turn in the same session left its opponent in the game at 0 life.
                pod.audits.release()
            elif why != "wake":
                return False
            else:
                who, kind = table.expected()[0]
                before = len(table.events)
                if who == seat:
                    if woken() >= max_wakes:
                        return False
                    pod.sessions.wake(who, kind)
                elif not (others is not None and others(who, kind)):
                    default_action(table, who)
                if len(table.events) == before:
                    return False  # nobody could act: never spin
        return False

    with pod.sessions.serving(server):
        if table.game.control.kind == "setup":
            pod.questions.opening_hands()  # the opening hand is the whole decision
            over = False
        else:
            over = turn_played()
    directory.flush_log()
    return Decision(wakes=[wake for wake in report["wakes"] if wake["seat"] == seat],
                    questions=[asked for asked in report["triage"] if asked["seat"] == seat], turn_over=over)
