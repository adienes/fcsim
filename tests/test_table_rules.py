"""The table's versioned rules: each is asked for by name, and an old journal replays under the rules of its day."""

from __future__ import annotations

import re
from pathlib import Path

from test_table import hand, pass_until, seats
from test_table_fixes import replays

from fcsim.table import ScriptedRunner, Table, rules
from fcsim.table.model import MECHANICS, Game, Seat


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
    # A card is named by where it is or by its handle, never by a `name` the table would have ignored.
    assert "names cards by where they are" in refused({"op": "move", "from": {"seat": 0, "zone": "library", "name": "Island"}, "to": "hand"})["message"]
    manual = ops.manual()
    assert all(any(line.startswith(name) for line in manual.splitlines()) for name in ops.MUTATIONS)
    assert "life {seat, delta?, set?}" in manual and "extra_combat\n" in manual
    assert {a.name for m in ops.MUTATIONS.values() for a in m.args} <= set(re.findall(r"[a-z_]+", manual))
