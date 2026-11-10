"""What a journal event says the table saw happen in it, and what each thing was the doing of (rules version 15).

`fcsim recap` worked both out again from the table before and after each event: the cause of a life change from
`game.resolution` and from differences in the stack, where several scripted abilities resolving in one event could
not be told apart, and a loss's reason by asking the table once more before the event."""

from __future__ import annotations

import json

from fcsim.table import ScriptedRunner, Table
from test_table import combat_table, pass_until, seats, spell_in_hand, started, to_damage
from test_table_activation import FETCH, at
from test_table_fixes import handle_of, replays, with_tokens


def facts(table: Table, event: int = -1, kind: str | None = None) -> list[dict]:
    return [fact for fact in table.events[event]["facts"] if kind is None or fact["event"] == kind]


def test_an_event_holds_what_happened_in_it_and_an_older_game_has_no_such_record():
    table, runner = started()
    dealt = facts(table, 0)                                                                        # the setup: seven cards a seat, the doing of nothing but the setup
    assert len(dealt) == 21 and {(f["event"], f["from"], f["to"], f["cause"]["kind"]) for f in dealt} == {("moved", "library", "hand", "setup")}
    pass_until(table, runner, "main1")
    drawn = [f for event in table.events for f in event["facts"] if f["cause"] == {"kind": "turn", "step": "draw"}]
    assert [(f["event"], f["controller"], f["to"], f["nth"]) for f in drawn] == [("moved", 0, "hand", 1)] and isinstance(drawn[0]["uid"], int)
    runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "life", "seat": 1, "delta": -3}]})
    assert facts(table) == [{**facts(table)[0], "event": "life", "name": "Bob", "controller": 1, "delta": -3, "cause": None}]    # None: the call itself, which the event names
    assert json.loads(json.dumps(table.events)) == table.events
    replayed = Table.replay(table.config, table.events)
    assert [event["facts"] for event in replayed.events] == [event["facts"] for event in table.events] and replays(table)
    old = Table(seats(), seed=5, first=0, mechanics=14)
    assert all("facts" not in event for event in old.events)


def test_what_a_spell_does_as_its_player_resolves_it_is_the_spells_doing():
    table, runner = started()
    pass_until(table, runner, "main1")
    spell = spell_in_hand(table, 0)
    runner.step(0, "cast", {"card": f"@{spell}", "x": 3, "text": "Each opponent loses X life."})
    assert [(f["event"], f["cause"]) for f in facts(table)] == [("moved", None), ("cast", None)]
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "resolve", {"mutations": [{"op": "life", "seat": 1, "delta": -3}, {"op": "life", "seat": 2, "delta": -3}]})
    cause = facts(table)[0]["cause"]
    assert cause == {"kind": "spell", "source": spell, "controller": 0, "item": cause["item"], "text": "Each opponent loses X life.", "x": 3}
    assert [(f["name"], f["delta"], f["cause"] == cause) for f in facts(table, kind="life")] == [("Bob", -3, True), ("Cat", -3, True)]
    runner.step(0, "finish_resolution")
    assert [(f["event"], f["from"], f["to"], f["cause"] == cause) for f in facts(table)] == [("moved", "stack", "graveyard", True)]


def test_what_a_scripted_ability_does_is_that_abilitys_doing_whichever_event_it_resolves_in():
    table, runner = with_tokens((0, "Drainer"), (1, "Healer"))
    table.apply_hooks([{"kind": "step_trigger", "handle": handle_of(table, "Drainer"), "step": "end", "whose": "each", "text": "At the beginning of each end step, each opponent "
                        "loses 1 life.", "script": [{"op": "life", "who": "each_opponent", "delta": -1}], "scripted": True},
                       {"kind": "step_trigger", "handle": handle_of(table, "Healer"), "step": "end", "whose": "each", "text": "At the beginning of each end step, you gain 2 life.",
                        "script": [{"op": "life", "who": "you", "delta": 2}], "scripted": True}])
    while table.game.turn.step != "end":
        runner.step(table.expected()[0][0], {"priority": "pass_priority", "declare_attackers": "declare_attackers"}[table.expected()[0][1]])
    began = len(table.events)
    assert len(table.game.stack) == 2
    while table.game.stack:
        runner.step(table.expected()[0][0], "pass_priority")
    changes = [(f["name"], f["delta"], f["cause"]["source"], f["cause"]["kind"], f["cause"].get("script")) for event in table.events[began:] for f in event["facts"] if f["event"] == "life"]
    assert sorted(changes) == sorted([("Bob", 2, "Healer", "triggered", True), ("Bob", -1, "Drainer", "triggered", True), ("Cat", -1, "Drainer", "triggered", True)])
    assert len({f["cause"]["item"] for event in table.events[began:] for f in event["facts"] if f["event"] == "life"}) == 2 and replays(table)


def test_combat_damage_names_the_creature_that_dealt_it_and_what_died_of_the_combat():
    table, runner, names = combat_table({"A1": {"power": "3", "toughness": "3"}, "B1": {"power": "1", "toughness": "1"}})
    to_damage(table, runner, [(names["A1"], 1), (names["A2"], 1)], [(names["B1"], names["A1"])])
    runner.step(0, "combat_damage", {"as_proposed": True})
    fought = {"kind": "combat", "attackers": [names["A1"], names["A2"]]}
    hits = {f["name"]: f["cause"] for f in facts(table, kind="damage")}
    assert hits[names["A2"]] == {**fought, "source": names["A2"], "controller": 0, "commander": False} and hits[names["B1"]]["controller"] == 1
    assert [(f["name"], f["delta"], f["cause"]["source"]) for f in facts(table, kind="life")] == [("Bob", -1, names["A2"])]
    assert [(f["name"], f["to"], f["cause"]) for f in facts(table, kind="moved")] == [(names["B1"], "graveyard", fought)]


def test_a_cost_a_state_based_action_and_a_loss_each_say_what_they_were():
    table, runner = at([], ["Scalding Tarn"])
    runner.step(0, "activate", {"source": "@Scalding Tarn", "ability": FETCH})
    item = table.game.stack[-1]
    paid = {"kind": "cost", "for": "ability", "source": "Scalding Tarn", "controller": 0, "item": item.id, "text": FETCH}
    assert [(f["event"], f.get("delta"), f.get("to"), f["cause"]) for f in facts(table)] == [("tapped", None, None, paid), ("life", -1, None, paid), ("moved", None, "graveyard", paid)]
    # A player at no life leaves by a state-based action, and the event says which rule and that they left.
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "life", "seat": 1, "set": 0}]})
    runner.step(0, "pass_priority")
    assert facts(table, kind="left") == [{"event": "left", "name": "Bob", "controller": 1, "status": "eliminated", "reason": "0 life, rule 704.5a", "uid": None,
                                          "cause": {"kind": "state_based", "rule": "704.5a"}}]
    runner.step(2, "concede")
    assert [(f["name"], f["status"], f["reason"], f["cause"]) for f in facts(table, kind="left")] == [("Cat", "conceded", "conceded", None)] and replays(table)


def test_what_is_given_up_to_cast_a_spell_is_laid_to_that_spell_by_the_number_its_resolution_carries():
    from test_table_payment import position
    table, runner = position(["Diabolic Intent"], ["Swamp", "Swamp", "Ornithopter"])
    runner.step(0, "cast", {"card": "@Diabolic Intent", "payment": {"tap": ["@Swamp", "@Swamp#2"], "sacrifice": ["@Ornithopter"]}})
    spell = table.game.stack[-1]
    given, put, cast = facts(table)
    assert (given["name"], given["to"], given["cause"]) == ("Ornithopter", "graveyard", {"kind": "cost", "for": "spell", "source": "Diabolic Intent", "controller": 0, "item": spell.id})
    assert (put["to"], put["cause"], cast["event"], cast["cause"]) == ("stack", None, "cast", None)
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "resolve", {"mutations": [{"op": "draw", "count": 1}]})
    assert facts(table)[0]["cause"]["item"] == spell.id and facts(table)[0]["cause"]["kind"] == "spell" and replays(table)


def test_a_commanders_way_home_and_a_correction_say_what_they_were():
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "cast", {"card": "@Ann's Commander", "resolves": "auto_permanent"})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    entered = facts(table, kind="moved")[0]
    assert (entered["to"], entered["cause"]["kind"], entered["cause"]["source"]) == ("battlefield", "spell", "Ann's Commander")
    runner.step(0, "act", {"because": "destroyed", "mutations": [{"op": "move", "obj": "@Ann's Commander", "to": "graveyard"}]})
    runner.step(0, "pass_priority")
    assert [(f["from"], f["to"], f["cause"]) for f in facts(table, kind="moved")] == [("graveyard", "command", {"kind": "state_based", "rule": "903.9a"})]
    gated = Table(seats(), seed=5, first=0, gated=True)
    runner = ScriptedRunner(gated)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(gated, runner, "main1")
    runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "life", "seat": 0, "delta": 5}]})
    runner.step(0, "pass_priority")
    assert gated.awaiting_audit
    gated.open_correction(0, "Ann gained 5 life for nothing.")
    runner.step(0, "act", {"because": "putting it right", "mutations": [{"op": "life", "seat": 0, "delta": -5}]})
    assert [f["cause"] for f in facts(gated)] == [{"kind": "correction", "controller": 0, "finding": "Ann gained 5 life for nothing."}]
