"""`fcsim report A... --against B...`: how each set of games ran, each rate with the sums it is out of, and under which
rules version and by which models. Two small games are written here with the records a driver leaves beside a journal."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from journals import card, dealt_in_order, main_phase, write_game

from fcsim.cli import main
from fcsim.play.aggregate import compare, render_against, runs
from fcsim.play.status import played_by, status
from fcsim.table import ScriptedRunner
from fcsim.table.model import MECHANICS

CARDS = {made.name: made for made in (card("Island", "Basic Land — Island"),)}
ROLES = {"seats": [{"backend": "claude", "model": "opus", "effort": "medium"}] * 2, "triage": [{"backend": "claude", "model": "opus", "effort": "low"}] * 2,
         "auditor": {"backend": "claude", "model": "opus", "effort": "medium"}}


def _wake(seat: int, turn: int, seconds: float, trips: int, calls: int, forced: str | None = None) -> dict:
    return {"seat": seat, "turn": turn, "kind": "priority", "summary": "", "tool_errors": [], "forced": forced, "seconds": seconds, "tool_calls": trips, "calls_made": calls,
            "calls": [{"tool": "play_land", "arguments": {}, "error": None}]}


def _asked(seat: int, turn: int, about: str, respond: bool = False) -> dict:
    return {"kind": "triage", "seat": seat, "turn": turn, "about": about, "respond": respond, "seconds": 3.0}


def _game(root: Path, name: str, turns: int, *, config: dict, transcripts: list[list[dict]], findings: list[str], cost: float | None) -> Path:
    table = dealt_in_order([{"name": "Ann", "commanders": [], "library": ["Island"] * 40}, {"name": "Bob", "commanders": [], "library": ["Island"] * 40}], CARDS, gated="turn")
    runner = ScriptedRunner(table)
    for seat in (0, 1):
        runner.step(seat, "keep")
    main_phase(table, runner, turns)
    audits = json.dumps({"turn": 1, "events": [1, 5], "seconds": 20.0, "findings": [{"kind": kind, "seat": 0, "summary": f"A {kind} finding."} for kind in findings]}) + "\n"
    usage = {"calls": 9, "seconds": 90.0, "estimated_cost_usd": cost, "reported_cost_usd": cost or 0.0, "unpriced_calls": 0 if cost is not None else 9}
    return write_game(root, name, table, CARDS, config_json={"seats": ["Ann", "Bob"], "table": table.config, **config}, audits_jsonl=audits, usage_json=usage, **{
        f"transcript-seat-{seat}_jsonl": "".join(json.dumps(row) + "\n" for row in rows) for seat, rows in enumerate(transcripts)})


@pytest.fixture(scope="module")
def sets(tmp_path_factory) -> dict[str, Path]:
    root = tmp_path_factory.mktemp("games")
    new = _game(root, "2026-11-10_000000_pod-ann-bob_0211", 4, config={"roles": ROLES}, findings=["illegal", "note"], cost=4.0, transcripts=[
        [_wake(0, 1, 10.0, 1, 3), _asked(0, 2, "Opt"), _asked(0, 2, "end window", respond=True), _wake(0, 2, 6.0, 1, 1)], [_wake(1, 2, 14.0, 2, 4), _asked(1, 3, "Opt")]])
    old = _game(root, "2026-09-25_000000_pod-ann-bob_0061", 2, config={"models": ["opus-old", "opus-old"], "auditor_model": "opus-old"}, findings=["misresolved", "misresolved", "trigger"],
                cost=6.0, transcripts=[[_wake(0, 1, 40.0, 9, 9, forced="the driver passed for it")], [_wake(1, 2, 20.0, 5, 5)]])
    unpriced = _game(root, "2026-09-25_000001_pod-ann-bob_0062", 2, config={}, findings=[], cost=None, transcripts=[[_wake(0, 1, 30.0, 4, 4)], []])
    # The third game was taken up again under newer rules: the change is an event of its journal.
    events = [json.loads(line) for line in (unpriced / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    upgrade = {**events[-1], "n": len(events), "seat": None, "tool": "mechanics", "args": {"to": MECHANICS + 1}, "public": [], "private": {}, "lints": []}
    (unpriced / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in [*events, upgrade]), encoding="utf-8")
    return {"new": new, "old": old, "unpriced": unpriced}


def test_a_game_says_which_rules_it_was_played_under_and_who_played_each_role(sets):
    assert status(sets["new"])["rules_versions"] == [MECHANICS] and status(sets["new"])["played_by"] == {"seats": "opus at medium", "triage": "opus at low", "auditor": "opus at medium"}
    assert status(sets["old"])["played_by"] == {"seats": "opus-old", "auditor": "opus-old"} and status(sets["unpriced"])["played_by"] == {}   # a record from before roles, and one with neither
    mixed = {"roles": {"seats": [{"model": "a", "effort": "low"}, {"model": "b", "effort": None}, {"model": "a", "effort": "low"}], "auditor": {"backend": "codex", "model": None}}}
    assert played_by(mixed) == {"seats": "a at low, b", "auditor": "codex"}
    # A game brought up to newer rules when it was taken up again says both, in order.
    assert status(sets["old"])["rules_versions"] == [MECHANICS] and status(sets["unpriced"])["rules_versions"] == [MECHANICS, MECHANICS + 1]


def test_how_each_set_ran_is_given_as_rates_with_the_sums_they_are_out_of(sets, capsys):
    both = compare([sets["new"]], [sets["old"], sets["unpriced"]])
    new, old = runs(both["a"]), runs(both["b"])
    assert {key: new[key] for key in ("games", "table_turns", "wakes", "wake_seconds", "round_trips", "calls_made", "wakes_the_driver_finished", "questions", "questions_yes",
                                      "questions_then_nothing", "audits", "findings", "estimated_cost_usd", "priced_games")} == \
        {"games": 1, "table_turns": 4, "wakes": 3, "wake_seconds": 30, "round_trips": 4, "calls_made": 8, "wakes_the_driver_finished": 0, "questions": 3, "questions_yes": 1,
         "questions_then_nothing": 0, "audits": 1, "findings": 1, "estimated_cost_usd": 4.0, "priced_games": 1}
    assert new["findings_by_kind"] == {"illegal": 1} and old["findings_by_kind"] == {"misresolved": 2, "trigger": 1}        # a note is no finding held against play
    assert (old["games"], old["wakes"], old["wakes_the_driver_finished"], old["priced_games"], old["estimated_cost_usd"], old["priced_table_turns"]) == (2, 3, 1, 1, 6.0, 2)
    assert old["played_by"] == {"seats": {"opus-old": ["0061"]}, "auditor": {"opus-old": ["0061"]}}
    text = render_against(both)
    assert f"  A: rules version {MECHANICS} (0211)" in text and "     seats: opus at medium" in text and "     triage: opus at low" in text
    assert f"  B: rules version {MECHANICS} (0061); {MECHANICS} then {MECHANICS + 1} (0062)" in text and "     auditor: opus-old" in text
    assert "This is no controlled comparison" in text and text.index("THE SETS") < text.index("HOW THEY RAN") < text.index("PILOTING, A against B")
    rows = {line[2:].split("  ")[0]: " ".join(line.split()) for line in text.splitlines() if line.startswith("  ") and "  " in line[2:]}
    assert rows["model time a wake"] == "model time a wake 10.0 s (30 s in 3 wakes) 30.0 s (90 s in 3 wakes)"
    assert rows["round trips a wake"] == "round trips a wake 1.33 (4 in 3 wakes) 6.00 (18 in 3 wakes)"
    assert rows["calls made at the table a wake"] == "calls made at the table a wake 2.67 (8 in 3 wakes) 6.00 (18 in 3 wakes)"
    assert rows["wakes the driver had to finish"] == "wakes the driver had to finish 0 of 3 wakes 1 of 3 wakes"
    assert rows["questions without tools a table turn"] == "questions without tools a table turn 0.75 (3 in 4 table turns, 9 s) 0.00 (0 in 4 table turns, 0 s)"
    assert rows["questions answered respond or act"] == "questions answered respond or act 1 of 3 questions 0 of 0 questions"
    assert rows["findings held against play a game"] == "findings held against play a game 1.0 (1 in 1 games: illegal 1) 1.5 (3 in 2 games: misresolved 2, trigger 1)"
    assert rows["estimated cost a table turn"] == "estimated cost a table turn $1.00 ($4.00 in 4 table turns) $3.00 ($6.00 in 2 table turns; 1 game(s) record no estimate and are not in it)"
    assert main(["report", str(sets["new"]), "--against", str(sets["old"])]) == 0 and "HOW THEY RAN, A against B" in capsys.readouterr().out
    assert "no game records an estimate" in render_against(compare([sets["unpriced"]], [sets["new"]]))
