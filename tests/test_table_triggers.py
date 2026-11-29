"""Triggers, hooks and scripts: what the ledger is told of the permanents in play, what the table then offers, and what it resolves itself."""

from __future__ import annotations

import json

import pytest

from fcsim.audit.auditor import record
from fcsim.table import ScriptedRunner, Table
from test_table import hand, pass_until, seats, spell_in_hand, started
from test_table_fixes import replays


def test_holds_and_step_triggers_hand_mechanical_steps_to_a_seat():
    table, runner = started()
    table.game.ledger += [{"kind": "hold", "step": "draw", "seat": 1, "text": "Bob's draws are replaced"},
                          {"kind": "step_trigger", "step": "upkeep", "whose": 1, "controller": 2, "text": "Cat's upkeep trigger"}]
    pass_until(table, runner, "end")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.expected() == [(0, "discard")]   # eight cards in hand at cleanup
    assert runner.step(0, "finish_step")["lints"] == ["Ann ends the turn with 8 cards in hand."]
    assert table.game.turn.active == 1 and table.expected() == [(2, "triggers")]  # before anyone has priority
    runner.step(2, "add_trigger", {})   # the only trigger waiting: no need to say which
    assert table.expected() == [(1, "priority")] and table.view(0)["stack"][0]["text"] == "Cat's upkeep trigger"
    for seat in (1, 2, 0):
        runner.step(seat, "pass_priority")
    runner.step(2, "finish_resolution")
    for seat in (1, 2, 0):
        runner.step(seat, "pass_priority")
    assert table.expected() == [(1, "held_step")] and table.view(1)["seats"][1]["hand"]["count"] == 7  # no automatic draw
    runner.step(1, "act", {"mutations": [{"op": "mill", "count": 2}], "because": "the replacement"})
    runner.step(1, "finish_step")
    assert table.expected() == [(1, "priority")] and table.game.turn.step == "draw"


def test_auditor_hooks_hold_a_step_until_their_source_leaves():
    table, runner = started()
    pass_until(table, runner, "main1")
    vault = spell_in_hand(table, 0)
    runner.step(0, "cast", {"card": f"@{vault}", "resolves": "auto_permanent"})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    hook = {"kind": "hold", "source": vault, "step": "untap", "text": "does not untap during its controller's untap step"}
    assert table.apply_hooks([hook, hook])["log"] == [f"Ledger: {vault}: {hook['text']}"]   # a repeat adds nothing
    assert table.view(1)["ledger"][0]["seat"] == 0 and table.view(1)["ledger"][0]["source"].startswith("c")
    with pytest.raises(Exception, match="0 permanents on the battlefield are called 'Not Here'"):
        table.apply_hooks([{"kind": "hold", "source": "Not Here", "step": "draw"}])
    runner.step(0, "act", {"mutations": [{"op": "tap", "objs": [f"@{vault}"]}], "because": "for mana"})
    for _ in range(3):   # round the table to Ann's next untap step
        pass_until(table, runner, "end")
        for seat in table.game.turn_order_from(table.game.turn.active):
            runner.step(seat, "pass_priority")
        if table.expected()[0][1] == "discard":
            runner.step(table.expected()[0][0], "finish_step")
    assert table.expected() == [(0, "held_step")] and table.view(0)["pen"]["step"] == "untap"
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()
    runner.step(0, "finish_step")                      # Ann untaps nothing: the vault stays tapped
    assert table.view(0)["battlefield"][0]["tapped"] and table.game.turn.step == "upkeep"
    runner.step(0, "act", {"mutations": [{"op": "move", "obj": f"@{vault}", "to": "graveyard"}], "because": "sacrificed"})
    assert table.view(0)["ledger"] == []               # the hook left with its source


def test_a_hook_binds_to_one_permanent_even_when_two_share_a_name():
    table, runner = started()
    pass_until(table, runner, "main1")
    for seat in (0, 1):
        table.patch([{"op": "create_token", "controller": seat, "token": {"name": "Howling Mine"}}], "set up")
    anns, bobs = [c["handle"] for c in table.view(None)["battlefield"]]
    hook = {"kind": "step_trigger", "source": "Howling Mine", "step": "draw", "whose": "each", "text": "draws an additional card"}
    with pytest.raises(Exception, match="2 permanents"):
        table.apply_hooks([hook])                                   # the name alone is ambiguous
    with pytest.raises(Exception, match="is not Sol Ring"):
        table.apply_hooks([{**hook, "handle": anns, "source": "Sol Ring"}])
    table.apply_hooks([{**hook, "handle": anns}])
    assert [e["controller"] for e in table.game.ledger] == [0]
    table.patch([{"op": "move", "obj": table.handles[None].resolve("c", bobs), "to": "graveyard"}], "Bob's is destroyed")
    assert len(table.game.ledger) == 1                              # Ann's hook does not leave with Bob's permanent
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_at_a_checkpoint_a_trigger_can_be_queued_and_a_finding_corrected():
    table = Table(seats(), seed=5, first=0, gated=True)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    for _ in range(12):
        if table.game.turn.step == "main1":
            break
        runner.step(table.expected()[0][0], "pass_priority")
    runner.step(0, "act", {"because": "a spell's effect", "mutations": [{"op": "life", "seat": 1, "delta": -5}]})
    runner.step(0, "pass_priority")
    assert table.awaiting_audit
    table.open_correction(0, "Bob should have lost 3 life, not 5.")
    assert table.expected() == [(0, "correction")] and table.act(1, "act", {"mutations": [], "because": "x"})["error"]["code"] == "not_your_pen"
    runner.step(0, "pass_priority", error="not_your_pen")               # a correction is not a chance to play
    runner.step(0, "act", {"because": "correction", "mutations": [{"op": "life", "seat": 1, "delta": 2}]})
    runner.step(0, "finish_step")
    assert table.awaiting_audit and table.view(2)["seats"][1]["life"] == 37
    table.queue_trigger(2, "Soul Warden: you gain 1 life")
    table.release()
    assert table.expected() == [(2, "triggers")]                        # before anyone receives priority
    runner.step(2, "add_trigger", {"pending": table.view(2)["waiting_triggers"][0]["handle"], "script": []})   # an empty script is no script
    assert table.awaiting_audit and table.game.stack[-1].script is None  # putting a trigger on the stack is auditable too
    table.release()
    assert table.expected() == [(0, "priority")]                        # it was found at Ann's pass, and she has priority again with it on the stack
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_the_table_queues_a_trigger_the_moment_its_event_happens():
    lookup = {"Ann spell 0": "Creature — Zombie", "Blood Artist": "Creature — Vampire"}
    table = Table(seats(), seed=5, first=0, card_lookup=lambda name: {"type_line": lookup.get(name, "Instant")})
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    table.patch([{"op": "create_token", "controller": 1, "token": {"name": "Blood Artist", "types": "Creature — Vampire"}},
                 {"op": "create_token", "controller": 0, "token": {"name": "Zombie", "types": "Creature — Zombie"}, "count": 2},
                 {"op": "create_token", "controller": 0, "token": {"name": "Treasure", "types": "Artifact — Treasure"}}], "set up")
    artist = next(c["handle"] for c in table.view(None)["battlefield"] if c["name"] == "Blood Artist")
    table.apply_hooks([{"kind": "event_trigger", "handle": artist, "source": "Blood Artist", "text": "Target player loses 1 life and you gain 1.",
                        "on": {"event": "dies", "type": "Creature", "who": "any"}},
                       {"kind": "event_trigger", "handle": artist, "source": "Blood Artist", "text": "a made-up cast trigger",
                        "on": {"event": "cast", "who": "opponent", "type": "Instant"}}])
    assert table.view(0)["ledger"][0]["on"] == {"event": "dies", "type": "Creature", "who": "any"}

    runner.step(0, "act", {"because": "sacrificed", "mutations": [{"op": "move", "obj": "@Treasure", "to": "graveyard"}]})
    runner.step(0, "pass_priority")
    assert table.expected() == [(1, "priority")]                       # an artifact leaving is not a creature dying
    runner.step(1, "pass_priority"), runner.step(2, "pass_priority")

    runner.step(0, "act", {"because": "sacrificed", "mutations": [{"op": "move", "obj": "@Zombie", "to": "graveyard"}]})
    runner.step(0, "pass_priority")
    assert table.expected() == [(1, "triggers")]                       # Bob is asked before anyone receives priority
    waiting = table.view(1)["waiting_triggers"]
    assert len(waiting) == 1 and waiting[0]["text"] == "Target player loses 1 life and you gain 1. (because Zombie died)"
    runner.step(1, "add_trigger", {"pending": waiting[0]["handle"], "targets": [{"seat": 0}]})
    assert table.expected() == [(0, "priority")] and table.view(0)["stack"][0]["controller"] == 1   # Ann, whose pass it was found at, sees it on the stack first
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(1, "finish_resolution")

    runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}"})     # "Ann spell N": an Instant to the lookup, cast by Bob's opponent
    runner.step(0, "pass_priority")
    assert table.expected() == [(1, "triggers")] and "made-up cast trigger" in table.view(1)["waiting_triggers"][0]["text"]
    runner.step(1, "skip_trigger", {"pending": table.view(1)["waiting_triggers"][0]["handle"], "because": "does not apply"})
    assert table.expected() == [(1, "priority")]
    # Game 5177: a reason can speak of a hand, so the table hears only that it was declined; the auditor and the seat hear why.
    assert "does not apply" not in json.dumps([table.act(0, "get_log"), table.act(2, "get_log")])
    assert "does not apply" in json.dumps(table.act(1, "get_log"))
    assert any("does not put a trigger on the stack" in line and "does not apply" in line for line in record(table, 0))
    assert Table.replay(table.config, table.events, card_lookup=table.card_lookup).game.to_dict() == table.game.to_dict()


def test_a_trigger_put_on_the_stack_by_hand_is_not_asked_for_again():
    table, runner = started()
    pass_until(table, runner, "main1")
    table.patch([{"op": "create_token", "controller": 0, "token": {"name": "Lozhan", "types": "Creature — Dragon"}}], "set up")
    lozhan = table.view(None)["battlefield"][0]["handle"]
    table.apply_hooks([{"kind": "event_trigger", "handle": lozhan, "source": "Lozhan", "text": "deals damage equal to its mana value",
                        "on": {"event": "cast", "who": "you"}}])
    runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}"})
    runner.step(0, "add_trigger", {"source": "@Lozhan", "text": "Lozhan deals 5 damage", "targets": [{"seat": 1}]})
    runner.step(0, "pass_priority")
    assert table.expected() == [(1, "priority")] and len(table.view(0)["stack"]) == 2 and table.game.pending_triggers == []


def test_reporting_an_automatic_trigger_keeps_each_occurrence_and_its_bound_amount():
    from test_table_fixes import with_tokens

    table, runner = with_tokens((0, "Observer"))
    ability = "Whenever an opponent loses life and whenever you gain life, put that many charge counters on this creature."
    report = "Whenever an opponent loses life, put that many charge counters on this creature."
    script = [{"op": "counters", "on": "self", "kind": "charge", "delta": "that_many"}]
    table.apply_hooks([{"kind": "event_trigger", "source": "Observer", "text": ability, "on": {"any_of": [
        {"event": "loses_life", "who": "opponent"}, {"event": "gains_life", "who": "you"}]}, "scripted": True, "script": script}])
    for seat, amount in [(1, 2), (2, 3)]:
        runner.step(0, "act", {"because": "life loss", "mutations": [{"op": "life", "seat": seat, "delta": -amount}]})
        for _ in range(2):  # the same report again while holding priority
            reply = runner.step(0, "add_trigger", {"source": "@Observer", "text": f"{report} ({table.game.seats[seat].name} lost life)"})
            assert "already on the stack" in reply["log"][0]
    assert [item.bound["amount"] for item in table.game.stack] == [2, 3]
    while table.game.stack:
        runner.step(table.expected()[0][0], "pass_priority")
    assert table.view(0)["battlefield"][0]["counters"] == {"charge": 5} and replays(table)


def test_another_ability_source_or_explicit_extra_trigger_can_share_the_automatic_effect():
    from test_table_fixes import with_tokens

    table, runner = with_tokens((0, "Observer"), (0, "Companion"))
    text = "Whenever an opponent loses life, you gain 1 life."
    script = [{"op": "life", "who": "you", "delta": 1}]
    table.apply_hooks([{"kind": "event_trigger", "source": "Observer", "text": text, "on": {"event": "loses_life", "who": "opponent"}, "scripted": True, "script": script}])
    runner.step(0, "act", {"because": "life loss", "mutations": [{"op": "life", "seat": 1, "delta": -1}]})
    args = {"source": "@Observer", "text": text, "script": script}
    runner.step(0, "add_trigger", args)
    runner.step(0, "add_trigger", {**args, "text": "Whenever you draw a card, you gain 1 life."})
    runner.step(0, "add_trigger", {**args, "source": "@Companion"})
    runner.step(0, "add_trigger", {**args, "additional": "An effect makes this ability trigger an additional time."})
    assert len(table.game.stack) == 4
    while table.game.stack:
        runner.step(table.expected()[0][0], "pass_priority")
    assert table.game.seats[0].life == 44 and replays(table)


def test_reporting_a_stacked_trigger_leaves_its_sources_other_pending_occurrences_for_the_player():
    from test_table_fixes import with_tokens

    table, runner = with_tokens((0, "Observer"))
    automatic = "Whenever an opponent loses life, you gain 1 life."
    manual = "Whenever an opponent loses life, you may draw a card."
    hook = {"kind": "event_trigger", "source": "Observer", "on": {"event": "loses_life", "who": "opponent"}}
    table.apply_hooks([{**hook, "text": automatic, "scripted": True, "script": [{"op": "life", "who": "you", "delta": 1}]},
                       {**hook, "text": manual}])
    runner.step(0, "act", {"because": "each opponent loses 1 life", "mutations": [{"op": "life", "seat": s, "delta": -1} for s in (1, 2)]})
    runner.step(0, "add_trigger", {"source": "@Observer", "text": automatic})
    waiting, = table.view(0)["waiting_triggers"]
    assert waiting["count"] == 2 and len(table.game.stack) == 2
    runner.step(0, "add_trigger", {"source": "@Observer", "text": manual})
    assert len(table.game.stack) == 3 and table.game.pending_triggers[0]["count"] == 1
    runner.step(0, "pass_priority")
    assert table.expected() == [(0, "triggers")]
    runner.step(0, "add_trigger", {"source": "@Observer", "text": automatic})
    assert table.expected() == [(0, "triggers")] and len(table.game.stack) == 3
    runner.step(0, "add_trigger", {"pending": waiting["handle"]})
    assert len(table.game.stack) == 4 and not table.game.pending_triggers and replays(table)


def test_an_event_trigger_can_depend_on_where_the_spell_was_cast_from():
    table, runner = started()
    pass_until(table, runner, "main1")
    engine, first, second = [name for name in hand(table, 0) if "spell" in name][:3]
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{engine}", "to": "battlefield"},
                                                                  {"op": "move", "obj": f"@{second}", "to": "exile"}]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == engine)
    table.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "Whenever you cast a spell from exile, put a counter on each creature.",
                        "on": {"event": "cast", "who": "you", "from": "exile"}}])
    runner.step(0, "cast", {"card": f"@{first}"})
    runner.step(0, "pass_priority")
    assert table.view(0)["waiting_triggers"] == [] and table.expected() == [(1, "priority")]      # from hand: nothing to decline
    for seat in (1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "finish_resolution")
    runner.step(0, "cast", {"card": table.view(0)["seats"][0]["exile"][0]["handle"], "because": "exiled with Prosper"})
    runner.step(0, "pass_priority")                                                               # triggers go on before anyone gets priority
    assert table.expected() == [(0, "triggers")]
    assert [t["text"] for t in table.view(0)["waiting_triggers"]] == [f"Whenever you cast a spell from exile, put a counter on each creature. (because {second} was cast)"]


def test_a_trigger_on_the_permanent_itself_is_not_offered_when_something_else_enters_or_attacks():
    table, runner = started()
    pass_until(table, runner, "main1")
    moth, other = [name for name in hand(table, 0) if "spell" in name][:2]
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{moth}", "to": "battlefield"}]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == moth)
    table.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "Whenever this enters or attacks, each player gets a rad counter.",
                        "on": {"event": "enters", "who": "you", "self": True}}])
    runner.step(0, "play_land", {"card": "@Island"})
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{other}", "to": "battlefield"}]})
    runner.step(0, "pass_priority")
    # Its own arrival is its business, once; the land and the other creature that entered are not.
    assert [t["text"] for t in table.view(0)["waiting_triggers"]] == [f"Whenever this enters or attacks, each player gets a rad counter. (because {moth} entered)"]
    # Rewriting a permanent's hooks replaces what the ledger held for it, and nothing else.
    table.rewrite_hooks(handle, [{"kind": "event_trigger", "text": "Whenever a creature enters under your control, gain 1 life.", "on": {"event": "enters", "who": "you"}}])
    assert [e["text"] for e in table.game.ledger] == ["Whenever a creature enters under your control, gain 1 life."]
    assert Table.replay(table.config, table.events).game.ledger == table.game.ledger


def test_the_rad_counter_trigger_is_the_tables_and_an_older_journal_replays_without_it():
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "counters", "seat": 1, "kind": "rad", "delta": 2}]})
    pass_until(table, runner, "end", seat=0)
    for _ in range(40):  # on to Bob's turn: the table stops for his trigger as his first main phase begins
        seat, kind = table.expected()[0]
        if kind == "triggers":
            break
        runner.step(seat, {"priority": "pass_priority", "discard": "finish_step"}.get(kind, kind))
    assert table.expected() == [(1, "triggers")] and table.game.turn.step == "main1" and table.game.turn.active == 1
    assert table.view(1)["waiting_triggers"][0]["text"].startswith("Rad counters (rule 728.1): mill 2 card(s)")
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()
    old = Table(seats(), seed=5, first=0, mechanics=0)     # as a journal from before this rule was the table's would be rebuilt
    assert old.config["mechanics"] == 0 and table.config["mechanics"] >= 1


def test_mills_and_combat_damage_are_events_a_trigger_can_wait_for():
    table, runner = started()
    pass_until(table, runner, "main1")
    moth = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{moth}", "to": "battlefield"}]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == moth)
    table.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "Whenever one or more nonland cards are milled, put a counter on a creature.",
                        "on": {"event": "milled", "who": "any", "nonland": True, "once": True}},
                       {"kind": "event_trigger", "handle": handle, "text": "Whenever this creature deals combat damage to a player, they get four rad counters.",
                        "on": {"event": "deals_combat_damage", "self": True}}])
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "mill", "seat": 1, "count": 12}]})   # twelve cards, some of them spells
    runner.step(0, "pass_priority")
    milled = [t["text"] for t in table.view(0)["waiting_triggers"]]
    assert len(milled) == 1 and milled[0].startswith("Whenever one or more nonland cards are milled")            # once, not once a card
    table.game.objects[next(o.id for o in table.game.objects.values() if o.name == moth)].entered_turn = 0
    runner.step(0, "skip_trigger", {"pending": table.view(0)["waiting_triggers"][0]["handle"], "because": "test"})
    pass_until(table, runner, "begin_combat")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "declare_attackers", {"attacks": [{"attacker": f"@{moth}", "target": {"seat": 1}}]})
    while table.expected()[0][1] != "combat_damage":
        seat, kind = table.expected()[0]
        runner.step(seat, {"priority": "pass_priority"}.get(kind, kind))
    runner.step(0, "combat_damage", {"assignments": [{"source": f"@{moth}", "target": {"seat": 1}, "amount": 2}]})
    assert [t["text"] for t in table.view(0)["waiting_triggers"]] == [f"Whenever this creature deals combat damage to a player, they get four rad counters. (because {moth} dealt 2 combat damage to Bob)"]


def test_a_trigger_is_a_pattern_over_what_the_table_sees_so_new_conditions_need_no_new_code():
    from fcsim.table import triggers
    table, runner = started()
    pass_until(table, runner, "main1")
    watcher = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{watcher}", "to": "battlefield"}]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == watcher)
    table.apply_hooks([
        {"kind": "event_trigger", "handle": handle, "text": "Whenever an opponent discards a card, ...", "on": {"event": "moved", "from": "hand", "to": "graveyard", "who": "opponent"}},
        {"kind": "event_trigger", "handle": handle, "text": "Whenever you gain life, ...", "on": {"event": "gains_life", "who": "you"}},
        {"kind": "event_trigger", "handle": handle, "text": "Whenever an opponent loses 3 or more life, ...", "on": {"event": "life", "sign": "loss", "who": "opponent", "min": 3}},
        {"kind": "event_trigger", "handle": handle, "text": "Whenever a +1/+1 counter is put on this, ...", "on": {"event": "counters_added", "kind": "+1/+1", "self": True}},
        {"kind": "event_trigger", "handle": handle, "text": "Whenever you draw a card, ...", "on": {"event": "drawn", "who": "you"}},
        {"kind": "event_trigger", "handle": handle, "text": "Whenever this becomes tapped, ...", "on": {"event": "tapped", "self": True}}])
    runner.step(0, "pass_priority")   # its own arrival matched none of them
    assert table.expected() == [(1, "priority")]
    for seat in (1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "act", {"because": "test", "mutations": [
        {"op": "discard_random", "seat": 1, "count": 1}, {"op": "discard_random", "seat": 0, "count": 1},
        {"op": "life", "seat": 0, "delta": 2}, {"op": "life", "seat": 1, "delta": -2}, {"op": "life", "seat": 2, "delta": -4},
        {"op": "counters", "obj": f"@{watcher}", "kind": "+1/+1", "delta": 1}, {"op": "counters", "obj": f"@{watcher}", "kind": "stun", "delta": 1},
        {"op": "draw", "count": 1}, {"op": "tap", "objs": [f"@{watcher}"]}]})
    runner.step(0, "pass_priority")
    waiting = [t["text"] for t in table.view(0)["waiting_triggers"]]
    assert [w.split(",")[0] for w in waiting] == ["Whenever an opponent discards a card", "Whenever you gain life", "Whenever an opponent loses 3 or more life",
                                                  "Whenever a +1/+1 counter is put on this", "Whenever you draw a card", "Whenever this becomes tapped"]
    assert "(because a card was drawn)" in waiting[4] and "was discarded)" in waiting[0] and "(because Cat lost 4 life)" in waiting[2]   # a hidden card is not named
    assert triggers.pattern({"event": "dies", "type": "Zombie", "nonland": True}) == {"event": "moved", "from": "battlefield", "to": "graveyard",
                                                                                      "type": ["Creature", "Zombie"], "not_type": ["Land"], "nonland": True}


def test_a_delayed_trigger_comes_back_at_its_step_once():
    table, runner = started()
    pass_until(table, runner, "main1")
    norin = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "Norin the Wary's trigger resolves", "mutations": [
        {"op": "move", "obj": f"@{norin}", "to": "exile"},
        {"op": "delay", "step": "end", "text": f"Return {norin} to the battlefield under its owner's control."}]})
    assert "will have a trigger at the beginning of the next end step" in table.events[-1]["public"][-1]
    assert table.act(0, "act", {"because": "x", "mutations": [{"op": "delay", "step": "sometime", "text": "x"}]})["error"]["code"] == "bad_delay"
    for _ in range(40):
        seat, kind = table.expected()[0]
        if kind == "triggers":
            break
        runner.step(seat, {"priority": "pass_priority", "declare_attackers": "declare_attackers"}.get(kind, kind))
    assert table.expected() == [(0, "triggers")] and table.game.turn.step == "end"
    assert table.view(0)["waiting_triggers"][0]["text"].startswith(f"Return {norin} to the battlefield")
    assert not [e for e in table.game.ledger if e.get("kind") == "delayed"]                     # used up
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_one_ability_is_one_hook_and_triggers_that_happen_together_are_one_item():
    table, runner = started()
    pass_until(table, runner, "main1")
    norin, *attackers = [name for name in hand(table, 0) if "spell" in name][:4]
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{name}", "to": "battlefield"} for name in (norin, *attackers)]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == norin)
    table.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "When a creature attacks, exile Norin.", "on": {"event": "attacks", "who": "any"}}])
    table.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "Whenever a player casts a spell or a creature attacks, exile Norin.",
                        "on": {"who": "any", "any_of": [{"event": "cast"}, {"event": "attacks"}]}}])
    assert [e["text"] for e in table.game.ledger] == ["Whenever a player casts a spell or a creature attacks, exile Norin."]   # described again: replaced
    pass_until(table, runner, "begin_combat")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "declare_attackers", {"attacks": [{"attacker": f"@{name}", "target": {"seat": 1}} for name in attackers]})
    waiting = table.view(0)["waiting_triggers"]
    assert len(waiting) == 1 and waiting[0]["count"] == 3 and waiting[0]["text"].endswith("[triggered 3 times]")      # three attackers, one item
    runner.step(0, "add_trigger", {"pending": waiting[0]["handle"]})                                                   # one of them goes on the stack
    assert table.view(0)["waiting_triggers"][0]["count"] == 2 and table.expected() == [(0, "triggers")]
    runner.step(0, "skip_trigger", {"pending": table.view(0)["waiting_triggers"][0]["handle"], "because": "the first exiles Norin; the rest do nothing"})
    assert table.view(0)["waiting_triggers"] == [] and len(table.view(0)["stack"]) == 1                                # two calls, not six
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


NORIN = [{"op": "move", "what": "self", "to": "exile"},
         {"op": "delay", "step": "end", "text": "Return Norin to the battlefield under its owner's control.",
          "script": [{"op": "move", "what": "self", "to": "battlefield"}]}]


def test_a_trusted_script_puts_its_trigger_on_the_stack_and_resolves_it_with_nobody_woken():
    table, runner = started()
    pass_until(table, runner, "main1")
    norin, bobs = spell_in_hand(table, 0), spell_in_hand(table, 1)
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{norin}", "to": "battlefield"}]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == norin)
    table.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "When a player casts a spell or a creature attacks, exile Norin. Return it at the next end step.",
                        "on": {"who": "any", "any_of": [{"event": "cast"}, {"event": "attacks"}]}, "script": NORIN, "scripted": True}])
    runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}", "resolves": "auto_permanent"})
    runner.step(0, "pass_priority")
    stack = table.view(1)["stack"]
    assert [i.get("resolves_by_script", False) for i in stack] == [False, True] and table.expected() == [(1, "priority")]   # above the spell, and nobody asked to put it there
    for seat in (1, 2, 0):
        runner.step(seat, "pass_priority")
    assert any("resolves by script" in line and "to Ann's exile" in line for line in table.events[-1]["public"])
    assert norin in [c["name"] for c in table.view(1)["seats"][0]["exile"]] and [e["kind"] for e in table.game.ledger] == ["delayed"]
    seen = set()
    for _ in range(60):   # through to the end step: the return stacks and resolves by itself too
        seat, kind = table.expected()[0]
        seen.add(kind)
        if table.game.turn.number == 2:
            break
        runner.step(seat, {"priority": "pass_priority", "declare_attackers": "declare_attackers", "discard": "finish_step"}.get(kind, kind))
    assert norin in [o["name"] for o in table.view(1)["battlefield"]] and seen <= {"priority", "declare_attackers", "discard"}   # no trigger or resolution was anybody's to do
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_only_a_script_in_the_tables_own_words_is_kept_and_an_untrusted_one_waits_for_its_player():
    from fcsim.table import scripts
    assert scripts.problem(NORIN) is None and scripts.problem([{"op": "counters", "on": "each_player", "kind": "rad", "delta": 1}]) is None
    assert "is not one of" in scripts.problem([{"op": "shuffle"}]) and "takes only" in scripts.problem([{"op": "life", "who": "you", "delta": 1, "obj": "c1"}])
    assert "one of" in scripts.problem([{"op": "move", "what": "target creature", "to": "exile"}]) and scripts.problem([]) is not None
    assert "cannot delay again" in scripts.problem([{"op": "delay", "step": "end", "text": "x", "script": [{"op": "delay", "step": "end", "text": "y", "script": NORIN[:1]}]}])
    table, runner = started()
    pass_until(table, runner, "main1")
    norin = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{norin}", "to": "battlefield"}]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == norin)
    table.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "When a player casts a spell, exile Norin.", "on": {"event": "cast", "who": "any"},
                        "script": NORIN},                                        # a script, but nobody has vouched for it
                       {"kind": "event_trigger", "handle": handle, "text": "Something else.", "on": {"event": "attacks", "self": True},
                        "script": [{"op": "shuffle"}], "scripted": True}])       # vouched for, but not a script the table runs
    assert [(e.get("scripted"), "script" in e) for e in table.game.ledger] == [(False, True), (None, False)]
    runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}", "resolves": "auto_permanent"})
    runner.step(0, "pass_priority")
    assert table.expected() == [(0, "triggers")]                                 # as before: its controller puts it on the stack


def test_the_table_counts_each_players_spells_so_second_spell_triggers_can_be_a_pattern():
    table, runner = started()
    pass_until(table, runner, "main1")
    whale, first, second, third = [name for name in hand(table, 0) if "spell" in name][:4]
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{whale}", "to": "battlefield"}]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == whale)
    table.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "Whenever a player casts their second spell each turn, proliferate.",
                        "on": {"event": "cast", "who": "any", "nth": 2}}])
    offered = []
    for name in (first, second, third):
        runner.step(0, "cast", {"card": f"@{name}", "resolves": "auto_permanent"})
        runner.step(0, "pass_priority")
        offered.append(len(table.view(0)["waiting_triggers"]))
        if table.expected() == [(0, "triggers")]:
            runner.step(0, "skip_trigger", {"pending": table.view(0)["waiting_triggers"][0]["handle"], "because": "test"})
        while table.expected()[0] != (0, "priority") or table.view(0)["stack"]:
            seat, kind = table.expected()[0]
            runner.step(seat, "pass_priority")
    assert offered == [0, 1, 0]                                              # the second, and only the second


def test_a_player_can_say_what_its_trigger_does_and_the_table_resolves_it():
    table, runner = started()
    pass_until(table, runner, "main1")
    artist = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{artist}", "to": "battlefield"}]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == artist)
    table.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "Whenever you cast a spell, each opponent loses 1 life and you gain 1 life.",
                        "on": {"event": "cast", "who": "you"}}])
    runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}", "resolves": "auto_permanent"})
    runner.step(0, "pass_priority")
    pending = table.view(0)["waiting_triggers"][0]["handle"]
    assert table.act(0, "add_trigger", {"pending": pending, "script": [{"op": "shuffle"}]})["error"]["code"] == "bad_script"
    drain = [{"op": "life", "who": "each_opponent", "delta": -1}, {"op": "life", "who": "you", "delta": 1}]
    done = runner.step(0, "add_trigger", {"pending": pending, "script": drain})
    assert done["log"][0].endswith("to resolve by the script they gave.") and artist in done["log"][0]      # named from what the table knew triggered
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert [s["life"] for s in table.view(0)["seats"]] == [41, 39, 39] and table.expected() == [(0, "priority")]   # nobody was handed a resolution
    assert any("resolves by script" in line for line in table.events[-1]["public"])
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


MAKER = "At the beginning of combat on your turn, create a 2/1 red Elemental creature token with trample and haste. Sacrifice it at the beginning of the next end step."
ELEMENTAL = [{"op": "create_token", "token": {"name": "Elemental", "types": "Creature — Elemental", "power": "2", "toughness": "1", "text": "Trample, haste"},
              "enters": {"tapped": True, "counters": {"+1/+1": 1}}},
             {"op": "counters", "on": "token", "kind": "+1/+1", "delta": 1},
             {"op": "delay", "step": "end", "text": "Sacrifice the Elemental token.", "script": [{"op": "move", "what": "token", "to": "graveyard"}]}]


def _maker(mechanics: int | None = None) -> tuple[Table, ScriptedRunner, str]:
    table = Table(seats(), seed=5, first=0, mechanics=mechanics)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    maker = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{maker}", "to": "battlefield"}]})
    return table, runner, maker


@pytest.mark.parametrize("dies", [False, True])
def test_a_script_names_the_token_it_made_and_never_the_permanent_that_made_it(dies):
    """One pilot wrote "create a token; sacrifice it at the beginning of the next end step" as a delayed move of "self", the
    one word a script had for a permanent: the token died in combat, and at the end step the table put the creature that
    had made it into the graveyard. The token a script makes is "token", there and in what the script delays; the driver
    refused a script for every such ability until the table had the word."""
    from fcsim.table import scripts
    from fcsim.tools import scripting
    assert scripts.problem(ELEMENTAL) is None and scripting.refusal(MAKER, ELEMENTAL) is None and scripting.mark(MAKER) == "script: yes"
    table, runner, maker = _maker()
    done = runner.step(0, "add_trigger", {"source": f"@{maker}", "text": MAKER, "script": ELEMENTAL})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    token = next(c for c in table.view(0)["battlefield"] if c.get("name") == "Elemental")
    assert token["tapped"] and token["counters"] == {"+1/+1": 2} and done["ok"]                  # entered as the script said, and the script's next step found it
    assert [e["bound"]["tokens"] for e in table.game.ledger if e["kind"] == "delayed"] == [[table.game.objects[table.handles[0].resolve("c", token["handle"])].uid]]
    if dies:
        runner.step(0, "act", {"because": "A made-up effect destroys the token.", "mutations": [{"op": "move", "obj": token["handle"], "to": "graveyard"}]})
    for _ in range(60):
        seat, kind = table.expected()[0]
        if table.game.turn.number == 2:
            break
        runner.step(seat, {"priority": "pass_priority", "declare_attackers": "declare_attackers", "discard": "finish_step"}.get(kind, kind))
    names = [c.get("name") for c in table.view(0)["battlefield"]]
    assert "Elemental" not in names and maker in names                                         # the token is gone either way, and its maker never is
    assert replays(table)


def test_a_script_adds_mana_to_its_controllers_pool_for_as_long_as_it_says():
    """A firebending script with a `mana` operation was not a script, and its trigger was resolved by hand each attack."""
    from fcsim.table import scripts
    fire = [{"op": "mana", "add": "RR", "until": "end_of_combat"}]
    assert scripts.problem(fire) is None and scripts.problem(scripts.shaped([{"mana": {"add": "{R}{R}"}}])) is None
    assert "is mana" in scripts.problem([{"op": "mana", "add": "two red"}]) and "is one of: step, end_of_combat" in scripts.problem([{"op": "mana", "add": "R", "until": "forever"}])
    table, runner, bender = _maker()
    runner.step(0, "add_trigger", {"source": f"@{bender}", "text": "Firebending 2 (Whenever this creature attacks, add {R}{R}. This mana lasts until end of combat.)", "script": fire})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.view(1)["seats"][0]["mana_pool"] == "{R}{R}" and table.game.seats[0].pool == [["R", "end_of_combat"], ["R", "end_of_combat"]]
    assert any("resolves by script" in line and "adds {R}{R} (until end of combat)" in line for line in table.events[-1]["public"]) and replays(table)


def test_a_hook_of_a_journal_from_before_scripts_said_more_keeps_no_script_that_says_it():
    """A hook's script that the table could not run was not kept, and a journal of then holds such hooks: read under the
    rules of then, they are still not kept, or a trigger nobody resolved by script in the game would be on its replay."""
    for mechanics, kept in ((15, False), (None, True)):
        table, runner, maker = _maker(mechanics)
        handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == maker)
        table.apply_hooks([{"kind": "step_trigger", "handle": handle, "step": "begin_combat", "whose": 0, "text": MAKER, "script": ELEMENTAL, "scripted": True},
                           {"kind": "event_trigger", "handle": handle, "on": {"event": "attacks", "self": True}, "text": "Firebending 1", "script": [{"mana": {"add": "R"}}]}])
        assert ["script" in entry for entry in table.game.ledger] == [kept, kept] and replays(table)
    assert "is not one of" in __import__("fcsim.table.scripts", fromlist=["x"]).problem([{"op": "mana", "add": "R"}], says_more=False)


def test_alternatives_alone_decide_whatever_event_is_written_beside_them():
    from fcsim.table import triggers
    zuko = {"event": "cast", "any_of": [{"event": "cast", "from": "exile", "who": "you"}, {"event": "moved", "from": "exile", "to": "battlefield", "who": "you"}]}
    hook = {"controller": 0, "source": 7}
    from_hand = {"event": "cast", "from": "hand", "controller": 1, "was_controller": 1, "type_line": "", "id": 9, "old_id": None}
    mine_from_exile = {**from_hand, "from": "exile", "controller": 0, "was_controller": 0}
    assert not triggers.matches(zuko, from_hand, hook) and triggers.matches(zuko, mine_from_exile, hook)
    assert triggers.matches(zuko, from_hand, hook, alternatives_alone=False)        # how it was read, kept only to replay games recorded then
    shared = {"who": "you", "any_of": [{"event": "cast"}, {"event": "attacks"}]}     # a filter beside the alternatives narrows each of them
    assert triggers.matches(shared, mine_from_exile, hook) and not triggers.matches(shared, from_hand, hook)


def test_a_created_token_did_not_come_from_exile():
    """Game 0211, event 1081: two Treasures were created for Fire Lord Zuko's player, and the table put his "enters from exile" trigger on
    the stack twice. A move's fact always says where from; None is a token made from nothing, and fits no pattern that names a zone."""
    from fcsim.table import triggers
    zuko = {"any_of": [{"event": "cast", "from": "exile", "who": "you"}, {"event": "moved", "from": "exile", "to": "battlefield", "who": "you"}]}
    hook = {"controller": 0, "source": 7}
    created = {"event": "moved", "from": None, "to": "battlefield", "controller": 0, "was_controller": 0, "type_line": "Artifact — Treasure", "id": 9, "old_id": None, "token": True}
    assert not triggers.matches(zuko, created, hook) and triggers.matches(zuko, {**created, "from": "exile"}, hook)
    assert triggers.matches(zuko, created, hook, nowhere=False)                        # how it was read, kept only to replay games recorded then
    assert triggers.matches({"event": "moved", "to": "battlefield", "who": "you"}, created, hook)   # "whenever a permanent enters" still sees a token
    treasures = {"because": "an effect makes two Treasures", "mutations": [{"op": "create_token", "token": {"name": "Treasure", "types": "Artifact — Treasure"}, "count": 2}]}

    def asked_after_two_treasures(mechanics: int | None) -> list:
        table = Table(seats(), seed=5, first=0, mechanics=mechanics, card_lookup=lambda name: {"type_line": "Instant"})
        runner = ScriptedRunner(table)
        for seat in range(3):
            runner.step(seat, "keep")
        pass_until(table, runner, "main1")
        table.patch([{"op": "create_token", "controller": 0, "token": {"name": "Fire Lord", "types": "Creature — Human Noble"}}], "set up")
        lord = next(c["handle"] for c in table.view(None)["battlefield"] if c["name"] == "Fire Lord")
        table.apply_hooks([{"kind": "event_trigger", "handle": lord, "source": "Fire Lord", "text": "Whenever a permanent you control enters from exile, you gain 1 life.", "on": zuko}])
        runner.step(0, "act", treasures)
        runner.step(0, "pass_priority")
        return table.expected()

    assert asked_after_two_treasures(None) == [(1, "priority")]
    assert asked_after_two_treasures(13) == [(0, "triggers")]                        # a game recorded under the rules of the day before replays as it was played


def test_a_script_written_with_its_operation_as_a_key_is_understood():
    from fcsim.table import scripts
    wizard = {"name": "Wizard", "types": "Creature — Wizard", "power": 0, "toughness": 1, "text": "Black."}
    written = [{"life": {"who": "each_opponent", "delta": -2}}, {"counters": {"on": "each_creature_you_control", "kind": "+1/+1", "delta": 1}},
               {"create_token": {"token": wizard, "count": 1}}, {"create_token": wizard}, {"draw": {"who": "you", "count": 1}}, {"untap": {"what": "self"}}]
    meant = scripts.shaped(written)
    assert scripts.problem(written) is not None and scripts.problem(meant) is None
    assert meant[0] == {"op": "life", "who": "each_opponent", "delta": -2} and meant[3] == {"op": "create_token", "token": wizard}
    assert scripts.shaped([{"op": "delay", "step": "end", "text": "x", "script": [{"move": {"what": "self", "to": "battlefield"}}]}])[0]["script"] == \
        [{"op": "move", "what": "self", "to": "battlefield"}]
    table, runner = started()
    pass_until(table, runner, "main2")
    assert "error" not in table.act(0, "pass_priority", {"until": "main2"})       # already there: a pass, not an error


def test_a_trigger_on_what_a_permanent_is_attached_to_fires_for_that_and_nothing_else():
    table, runner = started()
    pass_until(table, runner, "main1")
    blade, bearer, bystander = [name for name in hand(table, 0) if "spell" in name][:3]
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{name}", "to": "battlefield"} for name in (blade, bearer, bystander)]})
    handles = {o["name"]: o["handle"] for o in table.view(None)["battlefield"]}
    table.apply_hooks([
        {"kind": "event_trigger", "handle": handles[blade], "text": "Whenever equipped creature becomes tapped, ...", "on": {"event": "tapped", "attached": True}},
        {"kind": "event_trigger", "handle": handles[blade], "text": "Whenever equipped creature dies, ...", "on": {"event": "moved", "from": "battlefield", "to": "graveyard", "attached": True}}])
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "tap", "objs": [f"@{bearer}"]}]})   # it lies unattached: Pip-Boy 3000 asked about every attack at the table
    runner.step(0, "pass_priority")
    assert table.expected() == [(1, "priority")] and not table.view(0)["waiting_triggers"]
    for seat in (1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "untap", "objs": [f"@{bearer}"]}, {"op": "attach", "obj": f"@{blade}", "host": f"@{bearer}"},
                                                            {"op": "tap", "objs": [f"@{bearer}", f"@{bystander}"]}]})
    runner.step(0, "pass_priority")
    waiting = table.view(0)["waiting_triggers"]
    assert [w["text"].split(",")[0] for w in waiting] == ["Whenever equipped creature becomes tapped"] and "triggered" not in waiting[0]["text"] and bystander not in waiting[0]["text"]
    runner.step(0, "skip_trigger", {"pending": waiting[0]["handle"], "because": "test"})
    pass_until(table, runner, "main1", seat=0)
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "move", "obj": f"@{bearer}", "to": "graveyard"}, {"op": "move", "obj": f"@{bystander}", "to": "graveyard"}]})
    runner.step(0, "pass_priority")   # the move let go of the blade, and still says what was attached
    waiting = table.view(0)["waiting_triggers"]
    assert [w["text"].split(",")[0] for w in waiting] == ["Whenever equipped creature dies"] and f"(because {bearer} " in waiting[0]["text"]
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_a_script_can_speak_of_the_player_and_the_amount_its_trigger_was_about():
    """Mindcrank: "Whenever an opponent loses life, that player mills that many cards." Its controller wrote a mill of
    nothing for everybody, having no word for either; the table counted it resolved, and the auditor put it right a turn later."""
    from fcsim.table import scripts
    assert scripts.problem([{"op": "mill", "who": "that_player", "count": "that_many"}]) is None
    assert scripts.problem([{"op": "life", "who": "that_player", "delta": "minus_that_many"}]) is None
    assert "must be int" in scripts.problem([{"op": "mill", "who": "you", "count": "minus_that_many"}])   # nobody mills a negative number
    table, runner = started()
    pass_until(table, runner, "main1")
    crank = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{crank}", "to": "battlefield"}]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == crank)
    table.apply_hooks([{"kind": "event_trigger", "handle": handle, "text": "Whenever an opponent loses life, that player mills that many cards.",
                        "on": {"event": "loses_life", "who": "opponent"}}])
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "life", "seat": 2, "delta": -3}]})
    runner.step(0, "pass_priority")
    waiting = table.view(0)["waiting_triggers"][0]
    before = table.view(None)["seats"][2]["library"]["count"]
    runner.step(0, "add_trigger", {"pending": waiting["handle"], "script": [{"op": "mill", "who": "that_player", "count": "that_many"}]})
    for _ in range(3):
        runner.step(table.expected()[0][0], "pass_priority")
    assert table.view(None)["seats"][2]["library"]["count"] == before - 3 and "Cat mills" in " ".join(table.events[-1]["public"])
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_a_script_its_player_gave_that_does_nothing_is_theirs_to_resolve_by_hand():
    table, runner = started()
    pass_until(table, runner, "main1")
    table.queue_trigger(0, "When the creature died, its counters go on The Ozolith.")
    runner.step(0, "pass_priority")
    assert table.expected() == [(0, "triggers")]
    gone = [{"op": "counters", "on": "it", "kind": "+1/+1", "delta": 1}]      # "it" is nothing the table knows here: the script will find nothing to do
    runner.step(0, "add_trigger", {"pending": table.view(0)["waiting_triggers"][0]["handle"], "script": gone})
    assert table.game.stack[-1].given
    for _ in range(3):
        runner.step(table.expected()[0][0], "pass_priority")
    assert table.expected() == [(0, "resolution")] and "does nothing as written, so it is theirs to resolve by hand" in " ".join(table.events[-1]["public"])
    runner.step(0, "resolve", {"because": "by hand", "mutations": [{"op": "life", "seat": 0, "delta": 1}]})
    runner.step(0, "finish_resolution")
    assert table.view(None)["seats"][0]["life"] == 41 and not table.game.stack
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()
    old = Table(seats(), seed=5, first=0, mechanics=5)     # a journal from before this was the rule replays as it was played
    assert old.config["mechanics"] == 5


def test_a_pilots_script_is_refused_for_an_ability_that_speaks_of_what_a_script_cannot_name():
    """Three of one game's five findings were pilots' scripts for abilities with targets or an enchanted player."""
    table, runner = started()
    pass_until(table, runner, "main1")
    table.queue_trigger(0, "Whenever one or more nonland cards are milled, put a +1/+1 counter on each of up to X target creatures.")
    runner.step(0, "pass_priority")
    pending = table.view(0)["waiting_triggers"][0]["handle"]
    refused = table.act(0, "add_trigger", {"pending": pending, "script": [{"op": "counters", "on": "self", "kind": "+1/+1", "delta": 1}]})
    assert refused["error"]["code"] == "bad_script" and '"target"' in refused["error"]["message"]
    runner.step(0, "add_trigger", {"pending": pending})                                  # by hand, as ever
    table.queue_trigger(0, "At the beginning of each end step, enchanted player mills X cards.")
    for seat in (0, 1, 2):
        if table.expected()[0] == (seat, "priority"):
            runner.step(seat, "pass_priority")
    waiting = [t for t in table.view(0)["waiting_triggers"] if "enchanted player" in t["text"]]
    assert waiting, table.view(0)["waiting_triggers"]
    assert table.act(0, "add_trigger", {"pending": waiting[0]["handle"], "script": [{"op": "mill", "who": "each_player", "count": 1}]})["error"]["code"] == "bad_script"
    table.queue_trigger(0, "When this enters, you gain 1 life.")
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_the_table_resolves_rad_counters_itself_when_it_knows_which_cards_are_lands():
    """In the 72nd game 19 of 30 wakes for triggers had rad counters in them, a choice-free mill and count."""
    lookup = lambda name: {"type_line": "Basic Land — Island"} if name == "Island" else {"type_line": "Sorcery"}
    table = Table(seats(), seed=5, first=0, card_lookup=lookup)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "counters", "seat": 1, "kind": "rad", "delta": 3}]})
    pass_until(table, runner, "end", seat=0)
    for _ in range(60):  # on to Bob's first main phase: nobody is asked about the trigger, which goes on the stack by itself
        seat, kind = table.expected()[0]
        assert kind != "triggers"
        if table.game.turn.active == 1 and table.game.turn.step == "main1" and not table.game.stack:
            break
        runner.step(seat, {"priority": "pass_priority", "discard": "finish_step"}.get(kind, kind))
    said = next(a for e in table.events for a in e["public"] if "resolves by script: Bob mills" in a)
    milled = said.split("Bob mills ")[1].split(".")[0].split(", ")
    nonland = sum(name != "Island" for name in milled)
    bob = table.game.seats[1]
    assert len(milled) == 3 and 0 < nonland < 3 and sorted(table.game.objects[i].name for i in bob.graveyard) == sorted(milled)
    assert bob.life == 40 - nonland and bob.counters.get("rad", 0) == 3 - nonland
    assert Table.replay(table.config, table.events, card_lookup=lookup).game.to_dict() == table.game.to_dict()
    old = Table(seats(), seed=5, first=0, card_lookup=lookup, mechanics=8)
    runner = ScriptedRunner(old)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(old, runner, "main1")
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "counters", "seat": 1, "kind": "rad", "delta": 3}]})
    pass_until(old, runner, "end", seat=0)
    for _ in range(60):
        seat, kind = old.expected()[0]
        if kind == "triggers":
            break
        runner.step(seat, {"priority": "pass_priority", "discard": "finish_step"}.get(kind, kind))
    assert old.expected() == [(1, "triggers")]                                                   # a game begun before still asks its player


TARGETED = [("Dragon", "Whenever this creature becomes the target of a spell, create a Treasure token.", {"event": "targeted", "self": True, "by": "spell"}),
            ("Warden", "Whenever a creature you control becomes the target of a spell or ability an opponent controls, draw a card.",
             {"event": "targeted", "to": "permanent", "type": "Creature", "whom": "you", "who": "opponent"}),
            ("Mage", "Whenever you become the target of a spell or ability, you gain 1 life.", {"event": "targeted", "to": "player", "whom": "you"})]


def _offered(table: Table) -> list[str]:
    return sorted(t["text"] for t in table.view(None)["waiting_triggers"])


def _targeting(mechanics: int | None = None) -> tuple[Table, ScriptedRunner]:
    """Ann with a Dragon and a Warden, Bob with a Mage and a Wand, the first three with the trigger of their name."""
    from test_table_fixes import handle_of, with_tokens
    table, runner = with_tokens((0, "Dragon"), (0, "Warden"), (1, "Mage"), (1, "Wand"), mechanics=mechanics)
    table.apply_hooks([{"kind": "event_trigger", "handle": handle_of(table, name), "text": text, "on": on} for name, text, on in TARGETED])
    return table, runner


def test_a_trigger_can_wait_on_a_permanent_or_a_player_becoming_the_target_of_a_spell_or_ability():
    """Game 0211, turn 20: Arcane Denial targeted Goldspan Dragon, and its "becomes the target of a spell" trigger was never offered."""
    table, runner = _targeting()
    spell = spell_in_hand(table, 0)
    runner.step(0, "cast", {"card": f"@{spell}", "targets": [{"object": "@Dragon"}, {"seat": 1}]})    # her own spell at her own Dragon, and at Bob
    runner.step(0, "pass_priority")
    assert _offered(table) == sorted([f"{TARGETED[0][1]} (because Dragon became the target of {spell} (Ann))", f"{TARGETED[2][1]} (because Bob became the target of {spell} (Ann))"])
    assert table.expected() == [(0, "triggers")] and replays(table)
    # An opponent's ability at the Dragon: no spell, so not the Dragon's own trigger; the Warden's is about any creature of Ann's.
    table, runner = _targeting()
    runner.step(0, "pass_priority")
    runner.step(1, "activate", {"source": "@Wand", "ability": "{T}: This deals 1 damage to any target.", "targets": [{"object": "@Dragon"}]})
    runner.step(1, "pass_priority")
    assert _offered(table) == [f"{TARGETED[1][1]} (because Dragon became the target of Wand (Bob), an ability)"] and table.expected() == [(0, "triggers")]
    # A triggered ability targets too, and the trigger it sets off goes on the stack above it.
    table, runner = _targeting()
    runner.step(0, "add_trigger", {"source": "@Warden", "text": "When this enters, target player mills a card.", "targets": [{"seat": 1}]})
    runner.step(0, "pass_priority")
    assert _offered(table) == [f"{TARGETED[2][1]} (because Bob became the target of Warden (Ann), an ability)"] and table.expected() == [(1, "triggers")]
    runner.step(1, "add_trigger", {})
    assert [item["source"] for item in table.view(None)["stack"]] == ["Warden", "Mage"] and replays(table)
    old, runner = _targeting(mechanics=14)                                                             # a journal of before: a target was no fact
    runner.step(0, "cast", {"card": f"@{spell_in_hand(old, 0)}", "targets": [{"object": "@Dragon"}]})
    runner.step(0, "pass_priority")
    assert _offered(old) == [] and replays(old)


def test_one_ability_that_waits_on_an_attack_or_on_being_targeted_is_one_hook_and_ward_is_a_pattern():
    """The words the auditor is given: Goldspan Dragon's "attacks or becomes the target of a spell" as alternatives, and ward (rule 702.21a) as a pattern."""
    from test_table_fixes import handle_of, with_tokens
    table, runner = with_tokens((0, "Dragon"), (1, "Sphinx"))
    gold, ward = "Whenever this creature attacks or becomes the target of a spell, create a Treasure token.", "Ward {2}"
    table.apply_hooks([{"kind": "event_trigger", "handle": handle_of(table, "Dragon"), "text": gold,
                        "on": {"event": "attacks", "any_of": [{"event": "attacks", "self": True}, {"event": "targeted", "self": True, "by": "spell"}]}},
                       {"kind": "event_trigger", "handle": handle_of(table, "Sphinx"), "text": ward, "on": {"event": "targeted", "self": True, "who": "opponent"}}])
    spell = spell_in_hand(table, 0)
    runner.step(0, "cast", {"card": f"@{spell}", "targets": [{"object": "@Dragon"}, {"object": "@Sphinx"}]})
    runner.step(0, "pass_priority")
    assert _offered(table) == sorted([f"{gold} (because Dragon became the target of {spell} (Ann))", f"{ward} (because Sphinx became the target of {spell} (Ann))"])
