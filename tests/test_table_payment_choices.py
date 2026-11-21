"""Payment choices through the normal spell, priority, resolution and answer calls."""

import pytest

from test_table_fixes import replays
from test_table_payment import position, tapped


def position_with_tax(source="Rhystic Study", *, cost="{1}", spell="a spell", optional=True, mechanics=None):
    table, runner = position(["Opt", "Ornithopter"], ["Island", source], treasures=1, mechanics=mechanics)
    obj = next(o for o in table.game.objects.values() if o.zone == "battlefield" and o.name == source)
    table.patch([{"op": "set_controller", "obj": obj.id, "controller": 1}], "Bob controls the enchantment")
    on = {"event": "cast", "who": "opponent", **({"not_type": "Creature"} if spell == "a noncreature spell" else {})}
    text = f"Whenever an opponent casts {spell}, {'you may ' if optional else ''}draw a card unless that player pays {cost}."
    table.apply_hooks([{"kind": "event_trigger", "source": source, "on": on, "text": text}])
    return table, runner


def passes(table, runner):
    while (expected := table.expected())[0][1] == "priority":
        runner.step(expected[0][0], "pass_priority")


def answer(table, runner, seat, value, *, error=None, **more):
    q = next(q for q in table.view(seat)["questions"] if q["waiting"][:1] == [seat])
    return runner.step(seat, "answer", {"request": q["handle"], "answer": value, **more}, error=error)


def test_promising_a_treasure_in_chat_does_not_skip_the_choice_at_resolution():
    table, runner = position_with_tax()
    hand = len(table.game.seats[1].hand)
    runner.step(0, "cast", {"card": "Opt", "payment": "auto"})
    runner.step(0, "say", {"text": "I'll pay with my Treasure."})
    runner.step(0, "pass_priority")
    assert [i.source_name for i in table.game.stack] == ["Opt", "Rhystic Study"] and not table.game.requests
    # Remove both the original spell and the enchantment in response. The trigger still remembers the caster.
    seat = table.expected()[0][0]
    runner.step(seat, "act", {"because": "remove the sources", "mutations": [{"op": "counter", "item": "$Opt"},
                {"op": "move", "obj": "@Rhystic Study", "to": "graveyard"}]})
    passes(table, runner)
    assert table.expected() == [(0, "request")] and table.view(0)["questions"][0]["mana_cost"] == "{1}"
    before, count = table.game.to_dict(), len(table.events)
    answer(table, runner, 0, "pay", mana_sources=["Island"], error="cannot_pay")
    answer(table, runner, 0, "pay", payment={"note": "I paid"}, error="bad_answer")
    runner.step(0, "act", {"because": "pay by hand", "mutations": [{"op": "tap", "obj": "@Treasure"}]}, error="bad_answer")
    assert table.game.to_dict() == before and len(table.events) == count
    q = table.view(0)["questions"][0]["handle"]
    token = table.open_wake(0)
    args = {"request": q, "answer": "pay", "mana_sources": ["Treasure"]}
    paid = table.call(token, "payment", "answer", args)
    assert paid["ok"] and table.call(token, "payment", "answer", args) == paid
    assert len(table.events) == count + 1 and "Treasure is sacrificed for its mana." in paid["log"]
    assert not table.game.requests and table.game.resolution is None and len(table.game.seats[1].hand) == hand and replays(table)


@pytest.mark.parametrize("choice", ["draw", "decline"])
def test_noncreature_tax_and_optional_draw_are_two_separate_decisions(choice):
    table, runner = position_with_tax("Mystic Remora", cost="{4}", spell="a noncreature spell")
    runner.step(0, "cast", {"card": "Ornithopter", "payment": "auto", "resolves": "auto_permanent"})
    while table.game.stack:
        runner.step(table.expected()[0][0], "pass_priority")
    assert not table.game.requests
    hand = len(table.game.seats[1].hand)
    runner.step(0, "cast", {"card": "Opt", "payment": "auto"})
    passes(table, runner)
    answer(table, runner, 0, "pay", error="cannot_pay")
    answer(table, runner, 0, "decline")
    assert len(table.game.seats[1].hand) == hand and table.expected() == [(1, "request")]
    assert table.view(1)["questions"][-1]["optional_draw"]
    result = answer(table, runner, 1, choice)
    assert len(table.game.seats[1].hand) == hand + (choice == "draw")
    assert bool(result.get("private")) == (choice == "draw") and replays(table)


def test_payer_who_leaves_does_not_strand_a_mandatory_draw():
    table, runner = position_with_tax("Unfamiliar enchantment", cost="{2}{G}", optional=False)
    hand = len(table.game.seats[1].hand)
    runner.step(0, "cast", {"card": "Opt", "payment": "auto"})
    passes(table, runner)
    runner.step(0, "concede")
    assert table.game.resolution is None and not table.game.requests and len(table.game.seats[1].hand) == hand + 1 and replays(table)
    assert "Drew " in table.events[-1]["private"]["1"][0] and "Bob draws 1 card(s)." in table.events[-1]["public"]


def test_a_generic_payment_request_charges_each_payer_and_returns_control_to_the_effect():
    table, runner = position([], ["Island"], treasures=1)
    runner.step(0, "add_trigger", {"text": "A separate effect asks each player to pay."})
    passes(table, runner)
    for cost in ("3", "{X}", "{U} or {R}"):
        runner.step(0, "resolve", {"mutations": [{"op": "request_choice", "seats": [0, 1], "prompt": "Pay?", "mana_cost": cost}]}, error="bad_request")
    runner.step(0, "resolve", {"mutations": [{"op": "request_choice", "seats": [0, 1], "prompt": "Pay?", "mana_cost": "{1}{U}"}]})
    answer(table, runner, 0, "pay")
    assert tapped(table) == ["Island"] and table.expected() == [(1, "request")]
    answer(table, runner, 1, "pay", error="cannot_pay")
    answer(table, runner, 1, "decline")
    assert table.game.requests[-1]["answers"] == {"0": "pay", "1": "decline"} and table.expected() == [(0, "resolution")]
    runner.step(0, "finish_resolution")
    assert replays(table)


def test_a_version_18_journal_still_offers_the_original_trigger():
    table, runner = position_with_tax(mechanics=18)
    runner.step(0, "cast", {"card": "Opt", "payment": "auto"})
    runner.step(0, "pass_priority")
    assert table.expected() == [(1, "triggers")] and replays(table)


def test_payment_uses_only_mana_that_can_be_produced_and_floats_the_change():
    table, runner = position([], ["Izzet Signet", "Mountain", "Forest"])

    def ask(cost):
        runner.step(0, "act", {"because": "mana payment", "mutations": [{"op": "request_choice", "seats": [0], "prompt": "Pay?", "mana_cost": cost}]})

    ask("{U}")
    answer(table, runner, 0, "pay", mana_sources=["Izzet Signet"], error="cannot_pay")
    assert not tapped(table)
    answer(table, runner, 0, "pay", mana_sources=["Mountain", "Izzet Signet"])
    assert tapped(table) == ["Izzet Signet", "Mountain"] and table.game.seats[0].pool == [["R", "step"]]
    ask("{R}")
    answer(table, runner, 0, "pay", mana_sources=[])  # spend floating mana only
    assert not table.game.seats[0].pool and tapped(table) == ["Izzet Signet", "Mountain"] and replays(table)


def test_countering_the_trigger_creates_no_question_or_charge():
    table, runner = position_with_tax()
    runner.step(0, "cast", {"card": "Opt", "payment": "auto"})
    runner.step(0, "pass_priority")
    runner.step(table.expected()[0][0], "act", {"because": "counter the trigger", "mutations": [{"op": "counter", "item": "$Rhystic Study"}]})
    passes(table, runner)
    assert not table.game.requests and table.game.resolution["item"].source_name == "Opt"
    assert any(o.name == "Treasure" and o.zone == "battlefield" for o in table.game.objects.values()) and replays(table)


def test_a_copied_trigger_cannot_spend_the_same_treasure_twice():
    table, runner = position_with_tax()
    runner.step(0, "cast", {"card": "Opt", "payment": "auto"})
    runner.step(0, "pass_priority")
    runner.step(table.expected()[0][0], "act", {"because": "copy the ability", "mutations": [{"op": "copy", "item": "$Rhystic Study", "controller": 2}]})
    passes(table, runner)
    answer(table, runner, 0, "pay")
    passes(table, runner)
    answer(table, runner, 0, "pay", error="cannot_pay")
    answer(table, runner, 0, "decline")
    assert table.expected() == [(1, "request")]  # Bob controls the original, Cat controlled the paid copy
    answer(table, runner, 1, "draw")
    assert replays(table)


def test_an_unread_draw_replacement_returns_the_unpaid_draw_to_its_controller():
    table, runner = position_with_tax()
    table.apply_hooks([{"kind": "replacement", "source": "Island", "text": "If a player would draw a card, do something else instead."}])
    hand = len(table.game.seats[1].hand)
    runner.step(0, "cast", {"card": "Opt", "payment": "auto"})
    passes(table, runner)
    answer(table, runner, 0, "decline")
    result = answer(table, runner, 1, "draw")
    assert any("Resolve its draw by hand" in line for line in result["log"])
    assert table.expected() == [(1, "resolution")] and len(table.game.seats[1].hand) == hand and replays(table)


@pytest.mark.parametrize("choice", ["pay", "decline"])
@pytest.mark.parametrize("clause", ["that player may pay {2}. If the player doesn't, you create a Treasure token.",
                                     "you create a Treasure token unless that player pays {2}."])
def test_drawer_chooses_before_the_unpaid_effect(choice, clause):
    table, runner = position([], ["Island", "Island", "Unfamiliar enchantment"])
    source = next(o for o in table.game.objects.values() if o.name == "Unfamiliar enchantment")
    table.patch([{"op": "set_controller", "obj": source.id, "controller": 1}], "Bob controls it")
    table.apply_hooks([{"kind": "event_trigger", "source": source.name, "on": {"event": "drawn", "who": "opponent"},
                        "text": "Whenever an opponent draws a card, " + clause}])
    # Putting a searched card into hand is a zone change with the same endpoints as a draw.
    table.patch([{"op": "move", "obj": table.game.seats[0].library[0], "to": "hand"}, {"op": "draw", "seat": 0, "count": 1}], "search, then draw")
    passes(table, runner)
    assert table.expected() == [(0, "request")] and not table.game.stack
    answer(table, runner, 0, choice)
    if choice == "pay":
        assert tapped(table) == ["Island", "Island"] and table.game.resolution is None
    else:
        assert not tapped(table) and table.game.resolution is None
    treasures = [obj for obj in table.game.objects.values() if obj.name == "Treasure" and obj.zone == "battlefield"]
    assert [obj.controller for obj in treasures] == ([1] if choice == "decline" else [])
    assert replays(table)


def test_unknown_unpaid_effect_returns_to_controller_and_a_script_cannot_bypass_the_payer():
    table, runner = position(["Opt"], ["Island", "Other enchantment"])
    source = next(o for o in table.game.objects.values() if o.name == "Other enchantment")
    table.patch([{"op": "set_controller", "obj": source.id, "controller": 1}], "Bob controls it")
    text = "Whenever a player casts a spell, that player may pay {2}. If the player doesn't, you gain 3 life."
    runner.step(0, "add_trigger", {"text": text, "script": [{"op": "life", "who": "you", "delta": 3}]}, error="bad_script")
    table.apply_hooks([{"kind": "event_trigger", "source": source.name, "on": {"event": "cast"}, "text": text}])
    runner.step(0, "cast", {"card": "Opt", "payment": "auto"})
    passes(table, runner)
    answer(table, runner, 0, "decline")
    assert table.expected() == [(1, "resolution")] and table.game.seats[1].life == 40
    runner.step(1, "resolve", {"mutations": [{"op": "life", "seat": 1, "delta": 3}]})
    runner.step(1, "finish_resolution")
    assert table.game.seats[1].life == 43 and replays(table)


def test_single_seat_and_redundant_payment_options():
    table, runner = position([], ["Island"])
    runner.step(0, "add_trigger", {"text": "The controller asks a player to pay."})
    passes(table, runner)
    ask = {"op": "request_choice", "seat": 1, "prompt": "Pay?", "mana_cost": "{2}"}
    runner.step(0, "resolve", {"mutations": [{**ask, "options": ["yes", "no"]}]}, error="bad_request")
    runner.step(0, "resolve", {"mutations": [{**ask, "options": ["pay", "decline"]}]})
    answer(table, runner, 1, "decline")
    assert table.expected() == [(0, "resolution")] and replays(table)
