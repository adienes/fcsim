"""Regressions for faults found by reading the table's code against twelve recorded games."""

from __future__ import annotations

import pytest
from test_table import combat_table, hand, pass_until, seats, spell_in_hand, started, to_damage

from fcsim.table import ScriptedRunner, Table, mana
from fcsim.table.model import MECHANICS


def replays(table: Table) -> bool:
    return Table.replay(table.config, table.events, card_lookup=table.card_lookup).game.to_dict() == table.game.to_dict()


def handle_of(table: Table, name: str, viewer: int | None = None) -> str:
    return next(c["handle"] for c in table.view(viewer)["battlefield"] if c.get("name") == name)


def with_tokens(*tokens: tuple[int, str], mechanics: int | None = None) -> tuple[Table, ScriptedRunner]:
    """A game at Ann's first main phase with a creature token for each (controller, name)."""
    table = Table(seats(), seed=5, first=0, mechanics=mechanics, card_lookup=lambda name: None)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    table.patch([{"op": "create_token", "controller": seat, "token": {"name": name, "types": "Creature", "power": "2", "toughness": "2"}}
                 for seat, name in tokens], "set up")
    return table, runner


@pytest.mark.parametrize("how", ["act", "resolve"])
def test_a_permanent_sacrificed_by_hand_still_has_its_dies_trigger(how):
    table, runner = with_tokens((0, "Martyr"), (0, "Mourner"), (0, "Bystander"))
    table.apply_hooks([{"kind": "event_trigger", "handle": handle_of(table, "Martyr"), "text": "When this dies, draw a card.",
                        "on": {"event": "dies", "self": True}},
                       {"kind": "event_trigger", "handle": handle_of(table, "Mourner"), "text": "Whenever another creature dies, gain 1.",
                        "on": {"event": "dies", "other": True}}])
    wrath = [{"op": "move", "obj": "@Martyr", "to": "graveyard"}, {"op": "move", "obj": "@Mourner", "to": "graveyard"},
             {"op": "create_token", "token": {"name": "Latecomer", "types": "Creature"}}]
    if how == "act":
        runner.step(0, "act", {"because": "sacrificed", "mutations": wrath})
        runner.step(0, "pass_priority")
    else:
        runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}"})
        for seat in (0, 1, 2):
            runner.step(seat, "pass_priority")
        runner.step(0, "resolve", {"mutations": wrath})
        assert table.view(0)["ledger"] == []           # the hooks went with their permanents
        runner.step(0, "finish_resolution")
    assert table.expected() == [(0, "triggers")]
    assert sorted(t["text"] for t in table.view(0)["waiting_triggers"]) == [
        "When this dies, draw a card. (because Martyr died)", "Whenever another creature dies, gain 1. (because Martyr died)"]
    assert replays(table)
    # A game recorded before the table did this replays as it was played: nothing was offered.
    old, runner = with_tokens((0, "Martyr"), mechanics=9)
    old.apply_hooks([{"kind": "event_trigger", "handle": handle_of(old, "Martyr"), "text": "dies", "on": {"event": "dies", "self": True}}])
    runner.step(0, "act", {"because": "sacrificed", "mutations": [{"op": "move", "obj": "@Martyr", "to": "graveyard"}]})
    runner.step(0, "pass_priority")
    assert old.expected() == [(1, "priority")] and MECHANICS >= 10 and replays(old)
