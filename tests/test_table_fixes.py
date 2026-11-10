"""Regressions for faults found by reading the table's code against twelve recorded games."""

from __future__ import annotations

import pytest
from test_table import combat_table, hand, pass_until, seats, spell_in_hand, started, to_damage

from fcsim.table import ScriptedRunner, Table, mana, mechanics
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


def test_the_regular_damage_step_follows_a_first_strike_step_that_left_no_first_striker():
    # Knight (first strike) blocks Bear and kills it, and is then sacrificed. Ogre, unblocked beside Bear, still strikes.
    facts = {"A1": {"power": "2", "toughness": "2"}, "A2": {"power": "3", "toughness": "3"},
             "B1": {"power": "2", "toughness": "2", "keywords": ["First strike"]}}
    table, runner, n = combat_table(facts)
    to_damage(table, runner, [(n["A1"], 1), (n["A2"], 1)], [(n["B1"], n["A1"])])
    assert table.proposed_damage(0)["lines"] == [f"{n['B1']} deals 2 to {n['A1']}", f"{n['A1']} dies"]
    runner.step(0, "combat_damage", {"as_proposed": True})
    runner.step(0, "act", {"because": "the Knight is sacrificed", "mutations": [{"op": "move", "obj": f"@{n['B1']}", "to": "graveyard"}]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.expected() == [(0, "combat_damage")] and table.proposed_damage(0)["lines"] == [f"{n['A2']} deals 3 to Bob"]
    runner.step(0, "combat_damage", {"as_proposed": True})
    assert table.view(0)["seats"][1]["life"] == 37 and table.game.turn.struck_first
    for _ in range(3):
        runner.step(table.expected()[0][0], "pass_priority")
    assert table.game.turn.step == "end_combat"
    # Dealt by hand in two steps, the second is the table's to work out too, and after it there is nothing left to propose.
    table, runner, n = combat_table(facts)
    to_damage(table, runner, [(n["A1"], 1), (n["A2"], 1)], [(n["B1"], n["A1"])])
    runner.step(0, "combat_damage", {"assignments": [{"source": f"@{n['B1']}", "target": {"obj": f"@{n['A1']}"}, "amount": 2}], "another_step": True})
    for _ in range(3):
        runner.step(table.expected()[0][0], "pass_priority")
    assert f"{n['A2']} deals 3 to Bob" in table.proposed_damage(0)["lines"]


def test_counters_put_on_after_the_auditors_stamp_move_its_numbers():
    table, runner = with_tokens((0, "Bear"), (0, "Cub"))
    table.apply_computed([{"handle": handle_of(table, name), "power": "2", "toughness": "2", "because": "as printed"} for name in ("Bear", "Cub")])
    runner.step(0, "act", {"because": "a pump spell and a burn spell", "mutations": [
        {"op": "counters", "obj": "@Bear", "kind": "+1/+1", "delta": 3}, {"op": "damage", "obj": "@Bear", "amount": 2},
        {"op": "counters", "obj": "@Cub", "kind": "-1/-1", "delta": 1}, {"op": "damage", "obj": "@Cub", "amount": 1}]})
    runner.step(0, "pass_priority")
    assert [c["name"] for c in table.view(1)["battlefield"]] == ["Bear"]      # a 5/5 with 2 damage lives; a 1/1 with 1 does not
    assert table.view(1)["battlefield"][0]["computed"] == {"power": "5", "toughness": "5", "as_of": "turn 1, main1",
                                                           "because": "as printed; +3/+3 from counters since"}
    def power() -> int:
        return mechanics.stats(table.game, next(o for o in table.game.objects.values() if o.name == "Bear"), None)["power"]
    assert power() == 5 and replays(table)
    table.apply_computed([{"handle": handle_of(table, "Bear"), "power": "6", "toughness": "6", "because": "an anthem, counters and all"}])
    assert power() == 6                                                       # a new stamp has counted them
    # A stamp made under the older rules is read alone, as it was when the game was played.
    old, runner = with_tokens((0, "Bear"), mechanics=9)
    old.apply_computed([{"handle": handle_of(old, "Bear"), "power": "2", "toughness": "2", "because": "as printed"}])
    runner.step(0, "act", {"because": "pump and burn", "mutations": [{"op": "counters", "obj": "@Bear", "kind": "+1/+1", "delta": 3},
                                                                    {"op": "damage", "obj": "@Bear", "amount": 2}]})
    runner.step(0, "pass_priority")
    assert old.view(1)["battlefield"] == [] and replays(old)


def test_a_question_asked_as_combat_damage_is_dealt_ends_the_step_when_it_is_answered():
    table, runner, n = combat_table({})
    to_damage(table, runner, [(n["A1"], 1)], [])
    table.game.turn.damage_steps = 1
    refused = table.act(0, "combat_damage", {"as_proposed": True})["error"]
    assert refused["code"] == "no_proposal" and "dealt already" in refused["message"] and "lacks" not in refused["message"]
    table.game.turn.damage_steps = 0
    runner.step(0, "combat_damage", {"assignments": [{"source": f"@{n['A1']}", "target": {"seat": 1}, "amount": 1}],
                                     "then": [{"op": "request_choice", "seats": [1], "prompt": "Discard a card or lose 2 life?", "options": ["discard", "life"]}]})
    assert table.expected() == [(1, "request")] and table.view(1)["seats"][1]["life"] == 39
    runner.step(1, "answer", {"request": table.view(1)["questions"][0]["handle"], "answer": "life"})
    assert table.expected() == [(0, "priority")] and table.game.turn.step == "combat_damage"   # not back to deal the damage again
    assert table.view(0)["questions"][0]["answers"] == {"1": "life"}
    runner.step(0, "act", {"because": "Bob chose life", "mutations": [{"op": "life", "seat": 1, "delta": -2}]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.game.turn.step == "end_combat"
