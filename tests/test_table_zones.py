"""Countering is first class, and no accepted call leaves a card in no zone. From the game in which Unwind countered
Delayed Blast Fireball with `remove_from_stack` and the card was nowhere until the auditor had it put in a graveyard."""

from __future__ import annotations

import pytest

from fcsim.table import ScriptedRunner, Table, mutations
from test_table import pass_until, seats, spell_in_hand
from test_table_fixes import replays
from test_table_rules import at_main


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


def test_a_graveyard_is_named_whole_by_place_and_needs_no_reason_since_everyone_sees_it():
    """"Exile target player's graveyard" was a look at the table and a list of handles, or a card at a time by name."""
    table, runner = at_main()
    for seat, count in ((0, 2), (1, 3)):
        table.patch([{"op": "mill", "seat": seat, "count": count}], "set up")
    assert [len(seat.graveyard) for seat in table.game.seats[:2]] == [2, 3]
    told = runner.step(0, "act", {"because": "A made-up effect: exile target player's graveyard.", "mutations": [{"op": "move", "from": {"seat": 1, "zone": "graveyard"}, "to": "exile"}]})
    assert (len(table.game.seats[1].graveyard), len(table.game.seats[1].exile), len(table.game.seats[0].graveyard)) == (0, 3, 2) and len(told["log"]) == 4
    runner.step(0, "act", {"because": "A made-up effect: shuffle your graveyard into your library.",
                           "mutations": [{"op": "move", "from": {"zone": "graveyard"}, "to": "library", "position": "bottom"}, {"op": "shuffle"}]})    # one's own, where no seat is named
    assert not table.game.seats[0].graveyard
    refused = runner.step(0, "act", {"because": "x", "mutations": [{"op": "move", "from": {"seat": 1, "zone": "graveyard", "count": 1}, "to": "exile"}]}, error="bad_position")
    assert "A graveyard named by place is all of it" in refused["error"]["message"]
    assert runner.step(0, "act", {"because": "x", "mutations": [{"op": "move", "from": {"seat": 1, "zone": "exile"}, "to": "graveyard"}]}, error="bad_position")
    # A place in a hidden zone of another player's still needs the effect that reaches into it, and one's own names no seat.
    assert runner.step(0, "act", {"because": "x", "mutations": [{"op": "mill", "seat": 1, "count": 0}, {"op": "look", "from": {"seat": 1, "zone": "library", "count": 1}}]},
                       error="because_required")
    assert "ok" in runner.step(0, "act", {"because": "A made-up effect: look at the top card of your library.", "mutations": [{"op": "look", "from": {"zone": "library", "count": 1}}]})


def test_a_journal_from_before_a_place_could_name_a_card_replays_with_the_top_card_taken():
    """A key of a place that the table did not read was dropped without a word, and some journals hold a `name` there: they
    replay as they were played, with the top card taken, and a live call under those rules is refused as it came to be."""
    table, runner = at_main(mechanics=15)
    top = table.game.objects[table.game.seats[0].library[0]].name
    table.patch([{"op": "move", "from": {"seat": 0, "zone": "library", "name": "No Such Card"}, "to": "exile"}], "as a journal of then holds it")
    assert [table.game.objects[i].name for i in table.game.seats[0].exile] == [top] and replays(table)
    refused = runner.step(0, "act", {"because": "x", "mutations": [{"op": "move", "from": {"seat": 0, "zone": "library", "name": top}, "to": "hand"}]}, error="bad_position")
    assert "A place has no `name`" in refused["error"]["message"]


def test_a_spell_on_the_stack_is_copied_with_its_targets_and_the_copy_has_no_card():
    """An unknown `copy` was tried in one game. A copy is put on the stack above what it copies, with its targets, its X and
    its modes unless new targets are chosen; it is not cast, so no "whenever you cast" sees it, and it has no card to put
    anywhere when it has resolved (rule 707.10)."""
    table, runner = at_main()
    bolt, answer = spell_in_hand(table, 0), spell_in_hand(table, 1)
    runner.step(0, "cast", {"card": f"@{bolt}", "targets": [{"seat": 1}], "x": 3, "text": "Deals X damage to any target."})
    runner.step(0, "pass_priority")
    runner.step(1, "cast", {"card": f"@{answer}", "targets": [{"stack_item": f"${bolt}"}], "text": "Copy target instant or sorcery spell. You may choose new targets for the copy."})
    for seat in (1, 2, 0):
        runner.step(seat, "pass_priority")
    casts = table.game.turn.casts.copy()
    told = runner.step(1, "resolve", {"mutations": [{"op": "copy", "item": f"${bolt}", "targets": [{"seat": 0}]}]})
    assert told["log"] == [f"Bob copies {bolt} (Ann): the copy is on the stack targeting Ann."] and table.game.turn.casts == casts
    runner.step(1, "finish_resolution")
    original, copy = table.game.stack
    assert (copy.kind, copy.controller, copy.obj, copy.x, copy.targets, copy.text) == ("spell", 1, None, 3, [{"seat": 0}], original.text) and original.targets == [{"seat": 1}]
    assert "card" not in table.view(1)["stack"][1] and "card" in table.view(1)["stack"][0]
    assert [(f["event"], f["to_player"], f["controller"]) for f in table.events[-2]["facts"]] == [("targeted", 0, 1)]   # a fact a trigger can wait on, as a cast's target is
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.expected() == [(1, "resolution")]                                  # the copy is its controller's to resolve
    runner.step(1, "resolve", {"mutations": [{"op": "life", "seat": 0, "delta": -3}]})
    runner.step(1, "finish_resolution")
    assert [item.id for item in table.game.stack] == [original.id] and table.game.seats[0].life == 37 and not mutations.misplaced(table.game) and replays(table)
    # Without new targets it has the original's; and what is no longer on the stack cannot be copied.
    again = runner.step(table.expected()[0][0], "act", {"because": "A made-up effect copies it.", "mutations": [{"op": "copy", "item": f"${bolt}"}]})
    assert "targeting Bob" in again["log"][-1] and table.game.stack[-1].targets == [{"seat": 1}]
    assert "copy {item: stack handle" in __import__("fcsim.table.ops", fromlist=["x"]).manual()
