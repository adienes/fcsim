"""The table's versioned rules: each is asked for by name, and an old journal replays under the rules of its day."""

from __future__ import annotations

import re
from pathlib import Path

from fcsim.table import ScriptedRunner, Table, rules
from fcsim.table.model import MECHANICS, Game, Seat
from test_table import hand, pass_until, seats
from test_table_fixes import replays


def test_every_version_gate_is_a_named_rule_stated_once():
    table = Path(rules.__file__).parent
    compared = [f"{path.name}:{n}" for path in table.glob("*.py") if path.name != "rules.py"
                for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if re.search(r"mechanics\s*[<>]=?\s*\d", line)]
    assert compared == []
    assert max(rules.VERSIONS.values()) == MECHANICS
    old, new = Game(seats=[Seat(0, "Ann")], mechanics=7), Game(seats=[Seat(0, "Ann")], mechanics=MECHANICS)
    assert not rules.commander_goes_home(old) and rules.commander_goes_home(new)
    assert all(getattr(rules, name)(new) for name in rules.VERSIONS)
    assert any("commander" in line for line in rules.brought(8))


def test_a_hand_forgets_a_bounced_card_in_a_journal_from_before_it_remembered():
    def bounced(mechanics: int) -> Table:
        table = Table(seats(), seed=5, first=0, mechanics=mechanics)
        runner = ScriptedRunner(table)
        for seat in range(3):
            runner.step(seat, "keep")
        pass_until(table, runner, "main1")
        name = hand(table, 0)[0]
        runner.step(0, "act", {"because": "put into play and bounced", "mutations": [{"op": "move", "obj": f"@{name}", "to": "battlefield"}]})
        runner.step(0, "act", {"because": "bounced", "mutations": [{"op": "move", "obj": f"@{name}", "to": "hand"}]})
        assert replays(table)
        return table
    known = [c.get("name") for c in bounced(MECHANICS).view(1)["seats"][0]["hand"].get("known", [])]
    assert len(known) == 1
    assert "known" not in bounced(5).view(1)["seats"][0]["hand"]


def at_main(mechanics: int | None = None, **more) -> tuple[Table, ScriptedRunner]:
    table = Table(seats(), seed=5, first=0, mechanics=mechanics, **more)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    return table, runner


def test_a_journal_is_read_one_standing_event_at_a_time_with_the_table_before_and_after():
    table, runner = at_main()
    runner.step(0, "act", {"because": "kept", "mutations": [{"op": "life", "seat": 1, "delta": -1}]})
    kept = len(table.events) - 1
    runner.step(0, "act", {"because": "taken back", "mutations": [{"op": "life", "seat": 1, "delta": -10}]})
    table.rewind(kept, "that was a mistake")
    runner.step(0, "act", {"because": "after the rewind", "mutations": [{"op": "life", "seat": 1, "delta": -2}]})
    seen = [(m.event["tool"], m.event["n"], m.table.game.seats[1].life, m.after().game.seats[1].life)
            for m in Table.moments(table.config, table.events)]
    assert [n for _, n, _, _ in seen] == [e["n"] for e in Table.standing(table.events)][1:]      # all but the setup, and never the abandoned line
    assert seen[-3:] == [("act", kept, 40, 39), ("rewind", kept + 2, 39, 39), ("act", kept + 3, 39, 37)]   # a rewind is seen from where it went back to
    befores = []
    rebuilt = Table.replay(table.config, table.events, before=lambda t, e: befores.append((e["n"], t.game.seats[1].life)))
    assert befores == [(n, before) for _, n, before, _ in seen] and rebuilt.game.to_dict() == table.game.to_dict()
    assert not rebuilt._replaying and all(life != 29 for _, life in befores)


def test_a_journal_with_rewinds_in_it_is_played_through_once(monkeypatch):
    """The journal was played again from its start for every rewind, and for every rewind within that."""
    table, runner = at_main()
    marks = []
    for change in range(1, 7):
        runner.step(0, "act", {"because": "a change", "mutations": [{"op": "life", "seat": 1, "delta": -change}]})
        marks.append(len(table.events) - 1)
        if change % 2 == 0:
            table.rewind(marks[0] if change == 6 else marks[-2], "again")        # the last goes back past the two before it
    committed, commit = [], Table._commit
    monkeypatch.setattr(Table, "_commit", lambda self, seat, tool, *more: committed.append(tool) or commit(self, seat, tool, *more))
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()
    assert committed == [event["tool"] for event in table.events] and table.game.seats[1].life == 39


def test_the_pen_and_what_waits_on_it_are_built_by_constructors_and_stay_plain_dicts_on_disk():
    import pytest

    from fcsim.table.model import Control, resume
    assert Control.turn_action([1], "declare_blockers", waiting=[2]) == Control("turn_action", [1], {"action": "declare_blockers", "waiting": [2]})
    assert Control.turn_action([0], "discard").detail == {"action": "discard"} and Control.priority(2).waits_for == "priority"
    assert Control.audit(resume("give", 1)).detail == {"resume": {"do": "give", "seat": 1}}
    held = Control.held_step(0, "draw", "an effect replaces it")
    assert resume("restore", held=held) == {"do": "restore", "kind": "held_step", "seats": [0], "detail": {"step": "draw", "because": "an effect replaces it"}}
    for wrong in (("give",), ("advance", 1), ("restore",), ("sideways",)):
        with pytest.raises(ValueError):
            resume(*wrong)
    table, _ = at_main()
    waiting = table.game.wait_for_trigger(1, "At the beginning of your upkeep, draw a card.")
    assert waiting == {"id": waiting["id"], "seat": 1, "source": None, "text": "At the beginning of your upkeep, draw a card."}
    asked = table.game.ask(0, [1, 2], "Pay {1}?", ["yes", "no"])
    assert asked["return_to"] == {"kind": "priority", "seats": [0], "detail": {}} and asked["waiting"] == [1, 2] and asked["status"] == "pending"


def test_one_table_of_mutations_checks_arguments_suggests_names_and_writes_the_manual():
    from fcsim.table import ops
    table, _ = at_main()

    def refused(mutation: dict) -> dict:
        return table.act(0, "act", {"because": "x", "mutations": [mutation]})["error"]
    assert refused({"op": "life", "seat": 0, "delta": 1, "amount": 2})["code"] == "unknown_field"
    assert "needs `seat`" in refused({"op": "life", "delta": 1})["message"]
    assert "`draw.count` must be a whole number" in refused({"op": "draw", "count": "two"})["message"]
    assert "Did you mean `mana`" in refused({"op": "add_mana", "add": "R"})["message"]
    # A place has the keys the table reads and no other: one it would have ignored is refused.
    assert "A place has no `named`" in refused({"op": "move", "from": {"seat": 0, "zone": "library", "named": "Island"}, "to": "hand"})["message"]
    manual = ops.manual()
    assert all(any(line.startswith(name) for line in manual.splitlines()) for name in ops.MUTATIONS)
    assert "life {seat, delta?, set?}" in manual and "extra_combat\n" in manual
    assert {a.name for m in ops.MUTATIONS.values() for a in m.args} <= set(re.findall(r"[a-z_]+", manual))


BOWMASTERS = {"kind": "event_trigger", "text": "Whenever an opponent draws a card except the first one they draw in each of their draw steps, ...",
              "on": {"event": "drawn", "who": "opponent", "except": {"step": "draw", "active": True, "nth": 1}}}


def waiting_for(table: Table, seat: int) -> list[str]:
    return [t["text"] for t in table.view(seat)["waiting_triggers"] if t["seat"] == seat]


def with_bowmasters(mechanics: int | None = None) -> tuple[Table, ScriptedRunner]:
    """Ann's first main phase, with Cat controlling a permanent that triggers on an opponent's draws, the turn's own excepted."""
    from test_table_fixes import handle_of
    table, runner = at_main(mechanics)
    table.patch([{"op": "create_token", "controller": 2, "token": {"name": "Bowmasters", "types": "Creature"}}], "set up")
    table.apply_hooks([{**BOWMASTERS, "handle": handle_of(table, "Bowmasters")}])
    return table, runner


def test_a_pattern_can_except_the_first_card_of_a_players_own_draw_step():
    table, runner = with_bowmasters()
    assert table.game.ledger[0]["on"]["except"] == {"step": "draw", "active": True, "nth": 1}
    # A card drawn in a main phase is no draw-step draw: the trigger waits for Cat.
    runner.step(0, "act", {"because": "a cantrip", "mutations": [{"op": "draw", "count": 1}]})
    runner.step(0, "pass_priority")
    assert table.expected() == [(2, "triggers")] and "(because a card was drawn)" in waiting_for(table, 2)[0]
    from fcsim.tools import scripting
    offered = table.view(2)["waiting_triggers"][0]
    assert offered["excepted"] and "the table did not check" not in scripting.line(offered)        # the exception was the pattern's, and was checked
    assert 'the table did not check "except the first one they draw in each of their draw steps"' in scripting.line({**offered, "excepted": False})
    runner.step(2, "skip_trigger", {"pending": table.view(2)["waiting_triggers"][0]["handle"], "because": "tested"})
    # Bob's turn: the card he draws for the turn is the first of his draw step, and nothing is offered.
    pass_until(table, runner, "upkeep", 1)
    pass_until(table, runner, "draw", 1)
    assert table.game.turn.draws == {1: 1} and table.game.pending_triggers == [] and table.expected() == [(1, "priority")]
    # A second card in the same draw step is not the first, and another player's draw there is not "their" draw step.
    runner.step(1, "act", {"because": "an extra draw", "mutations": [{"op": "draw", "count": 1}, {"op": "draw", "seat": 0, "count": 1, "because": "everyone draws"}]})
    runner.step(1, "pass_priority")
    assert table.expected() == [(2, "triggers")] and "[triggered 2 times]" in waiting_for(table, 2)[0]
    assert replays(table)


def test_a_journal_from_before_patterns_knew_when_replays_with_the_turns_own_draw_offered():
    table, runner = with_bowmasters(mechanics=11)
    assert "except" not in table.game.ledger[0]["on"] and "step" not in table.game.facts[0] if table.game.facts else True
    pass_until(table, runner, "upkeep", 1)
    runner.step(1, "pass_priority"), runner.step(2, "pass_priority"), runner.step(0, "pass_priority")
    assert table.game.turn.step == "draw" and table.expected() == [(2, "triggers")] and table.game.turn.draws == {}     # as it was played then
    assert replays(table)


def test_a_spell_on_the_stack_is_named_by_its_stack_handle_or_its_card_and_a_dry_run_changes_nothing():
    table, runner = at_main()
    name = next(n for n in hand(table, 0) if "spell" in n)
    runner.step(0, "cast", {"card": f"@{name}"})
    item = table.view(0)["stack"][0]["handle"]
    # The spell is taken off the stack by moving it, named by its stack handle where a card's handle belongs. First tried, not made.
    events, before = len(table.events), table.game.to_dict()
    tried, refused = table.dry_run(0, [[{"op": "move", "obj": item, "to": "graveyard"}], [{"op": "life", "seat": 9, "delta": 1}]])
    assert refused[0] is None and "Seats are numbered" in refused[1] and tried.game.stack == [] and tried is not table
    assert len(table.events) == events and table.game.to_dict() == before and len(table.game.stack) == 1
    assert "ok" in table.act(0, "act", {"because": "it was countered", "mutations": [{"op": "move", "obj": item, "to": "graveyard"}]})
    assert table.game.stack == [] and name in [c["name"] for c in table.view(0)["seats"][0]["graveyard"]]
    # And the other way: a card's handle where the stack item is asked for.
    again = next(n for n in hand(table, 0) if "spell" in n)
    runner.step(0, "cast", {"card": f"@{again}"})
    card = table.view(0)["stack"][0]["card"]
    assert "ok" in table.act(0, "act", {"because": "Remand", "mutations": [{"op": "counter", "item": card, "to": "hand"}]}) and again in hand(table, 0)
    # An ability on the stack has no card: the refusal says what to use.
    runner.step(0, "add_trigger", {"text": "A made-up trigger."})
    ability = table.view(0)["stack"][0]["handle"]
    refusal = table.act(0, "act", {"because": "Stifle", "mutations": [{"op": "move", "obj": ability, "to": "graveyard"}]})["error"]
    assert refusal["code"] == "unknown_handle" and '{"op": "counter", "item": "' + ability in refusal["message"]
    assert replays(table)
