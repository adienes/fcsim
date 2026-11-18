"""The one place the pilot suite touches the game driver.

A scenario must put to a pilot exactly what a game puts to it: the same system prompt, briefing, questions and tools.
So nothing of those is written here. The driver has an entry point for this, `fcsim.play.play_decision`: given a table
that stands somewhere and a seat, it asks that seat what a game would ask it there and plays the turn out, and it is
all the suite uses of the driver. What the suite adds is what a scenario says of the other seats (the blocks they have
ready) and the reading of what the pilot did (`checks.Observer`).

No auditor sits behind a scenario. A rules audit is another measurement (`fcsim audit suite`), a scenario is a turn
long, and the checks read what the pilot chose, not whether every effect was carried out to the letter.
"""

from __future__ import annotations

from pathlib import Path

from ..cards import CardDatabase
from ..play import play_decision
from ..play.gamedir import GameDirectory
from .checks import Observer
from .scenario import Position


def _blocks(position: Position, seat: int, kind: str) -> bool:
    """What the scenario says another seat does when the table waits for it: the blocks it has ready for the attackers
    that came. Returns whether it acted."""
    if kind != "declare_blockers":
        return False
    table = position.table
    game, view = table.game, table.view(seat)
    mine = {c["name"]: c["handle"] for c in view["battlefield"] if c["controller"] == seat and not c["tapped"]}
    coming = {}
    for attack in view["turn"]["attackers"]:
        obj = game.objects[table.handles[seat].resolve("c", attack["attacker"])]
        if attack["target"].get("seat") == seat:
            coming.setdefault(obj.name, attack["attacker"])
    blocks = [{"blocker": mine[b["blocker"]], "attacker": coming[b["attacker"]]} for b in position.scenario.get("blocks", [])
              if b["blocker"] in mine and b["attacker"] in coming]
    return bool(blocks) and "error" not in table.act(seat, "declare_blockers", {"blocks": blocks})


def play(position: Position, runners: list, database: CardDatabase, out_root: str | Path, *, quick: list | None = None, generic: str = "",
         rules=None, stop=lambda: False, max_wakes: int = 8, server=None) -> dict:
    """Put the position's decision to its pilot and play the turn out: what the table then shows and what the pilot
    did, as the checks read it (`Observer.outcome`), with its sessions counted and its own words kept. `runners[i]`
    answers for seat i; only the pilot's is ever given tools. `quick[i]`, if given, answers the questions a game asks
    seat i at lower effort: whether it responds while holding nothing it could cast, whether it acts in a window, what
    its waiting triggers do. `server` is a tool server lent for the run (`fcsim.play.tool_server`)."""
    table, pilot = position.table, position.pilot
    turns = position.scenario.get("turns", 1)
    last_turn = table.game.turn.number + turns - 1
    observer = Observer(table, pilot)
    decision = play_decision(table, pilot, position.names, position.decks, runners, database,
                             GameDirectory(out_root, "pilot_" + position.scenario["id"], position.scenario.get("seed", 1)),
                             quick=quick, others=lambda seat, kind: _blocks(position, seat, kind), news_from=position.news_from, generic=generic,
                             rules=rules, on_event=observer.see, stop=stop, max_wakes=max_wakes, turns=turns, server=server)
    if decision.turn_over and table.game.seats[pilot].turn_began == last_turn:
        observer.turn_ended()
    return {**observer.outcome(tool_calls=sum(w["tool_calls"] for w in decision.wakes), errors=sum(len(w["tool_errors"]) for w in decision.wakes)),
            "complete": position.scenario["decision"] == "opening" or decision.turn_over,
            "wakes": len(decision.wakes), "forced": [w["forced"] for w in decision.wakes if w["forced"]],
            # The pilot's own words, for whoever reads why a run failed: what it said of each question and at the end of each session.
            "said": [asked["why"] for asked in decision.questions if asked.get("why")] + [w["summary"] for w in decision.wakes if w["summary"]]}
