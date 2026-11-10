"""Countering is first class, and no accepted call leaves a card in no zone. From the game in which Unwind countered
Delayed Blast Fireball with `remove_from_stack` and the card was nowhere until the auditor had it put in a graveyard."""

from __future__ import annotations

import pytest

from fcsim.table import ScriptedRunner, Table, mutations
from test_table import pass_until, seats, spell_in_hand
from test_table_fixes import replays


def countering(mechanics: int | None = None, **how) -> tuple[Table, ScriptedRunner, str]:
    """Ann casts a spell and Bob counters it with one of his own, by the mutation `how`."""
    table = Table(seats(), seed=5, first=0, mechanics=mechanics)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    threat, answer = spell_in_hand(table, 0), spell_in_hand(table, 1)
    runner.step(0, "cast", {"card": f"@{threat}"})
    runner.step(0, "pass_priority")
    runner.step(1, "cast", {"card": f"@{answer}", "targets": [{"stack_item": f"${threat}"}], "text": "Counter target spell."})
    for seat in (1, 2, 0):
        runner.step(seat, "pass_priority")
    runner.step(1, "resolve", {"mutations": [{"item": f"${threat}", **how}]})
    runner.step(1, "finish_resolution")
    return table, runner, threat


@pytest.mark.parametrize(("how", "zone"), [({"op": "counter"}, "graveyard"), ({"op": "remove_from_stack"}, "graveyard"),
                                           ({"counter": {}, "to": "exile"}, "exile"), ({"op": "counter", "to": "hand"}, "hand")])
def test_a_countered_spell_goes_to_its_owners_graveyard_unless_its_player_says_where(how, zone):
    table, _, threat = countering(**how)
    ann = table.view(0)["seats"][0]
    held = ann[zone]["cards"] if zone == "hand" else ann[zone]
    assert threat in [c.get("name") for c in held] and table.view(0)["stack"] == [] and not mutations.misplaced(table.game)
    assert any(f"Bob counters {threat} (Ann): it goes to Ann's {zone}." in line for e in table.events for line in e["public"])
    assert replays(table)


def test_a_journal_from_before_replays_with_the_card_where_it_was_left():
    table, _, threat = countering(mechanics=10, op="remove_from_stack")
    assert mutations.misplaced(table.game) == [f"{threat} is in no zone (on the stack with no spell)"] and replays(table)


def test_a_countered_commander_and_an_ability_and_a_wrong_destination():
    table = Table(seats(), seed=5, first=0)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    runner.step(0, "cast", {"card": "@Ann's Commander"})
    refused = runner.step(0, "act", {"because": "x", "mutations": [{"op": "counter", "item": "$Ann's Commander", "to": "battlefield"}]}, error="bad_zone")
    assert "graveyard, exile, hand, library, command" in refused["error"]["message"]
    runner.step(0, "act", {"because": "countered and returned to hand", "mutations": [{"op": "counter", "item": "$Ann's Commander", "to": "hand"}]})
    assert [c["name"] for c in table.view(1)["seats"][0]["command"]] == ["Ann's Commander"]      # rule 903.9b, as for any move to a hand
    runner.step(0, "cast", {"card": "@Ann's Commander"})
    runner.step(0, "act", {"because": "countered", "mutations": [{"op": "counter", "item": "$Ann's Commander"}]})
    assert [c["name"] for c in table.view(1)["seats"][0]["graveyard"]] == ["Ann's Commander"]
    land = runner.step(0, "play_land", {"card": "@Island"})["shown"][0]["handle"]
    runner.step(0, "activate", {"source": land, "ability": "an ability"})
    runner.step(0, "act", {"because": "countered", "mutations": [{"op": "counter", "item": "$Island"}]})
    assert table.view(0)["stack"] == [] and any("Ann counters Island (Ann): it leaves the stack." in line for line in table.events[-1]["public"])
    runner.step(0, "pass_priority")                                                                # it goes home when priority is next given
    assert [c["name"] for c in table.view(1)["seats"][0]["command"]] == ["Ann's Commander"]
    assert not mutations.misplaced(table.game) and replays(table)


def test_a_call_that_would_leave_a_card_in_no_zone_is_refused_whole():
    table = Table(seats(), seed=5, first=0)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    spell = spell_in_hand(table, 0)
    runner.step(0, "cast", {"card": f"@{spell}"})
    for seat in range(3):
        runner.step(seat, "pass_priority")
    events = len(table.events)
    refused = runner.step(0, "finish_resolution", {"card_to": "stack"}, error="lost_card")
    assert f"{spell} is in no zone" in refused["error"]["message"] and len(table.events) == events and table.expected() == [(0, "resolution")]
    with pytest.raises(Exception, match="in no zone"):                 # the driver's own repairs are held to it too
        table.patch([{"op": "move", "obj": table.game.seats[0].hand[0], "to": "stack"}], "a repair that loses a card")
    runner.step(0, "finish_resolution")
    assert not mutations.misplaced(table.game)


def test_a_leaving_players_spell_that_is_anothers_card_is_exiled():
    table = Table(seats(), seed=5, first=0)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    theirs = spell_in_hand(table, 1)
    table.patch([{"op": "move", "obj": next(i for i in table.game.seats[1].hand if table.game.objects[i].name == theirs), "to": "exile"}], "set up")
    runner.step(0, "cast", {"card": f"@{theirs}", "because": "an effect lets me cast it"})
    runner.step(0, "concede")
    assert not mutations.misplaced(table.game) and [c["name"] for c in table.view(1)["seats"][1]["exile"]] == [theirs]
    assert table.view(1)["stack"] == [] and replays(table)
