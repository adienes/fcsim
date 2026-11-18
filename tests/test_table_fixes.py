"""Regressions for faults found by reading the table's code against twelve recorded games."""

from __future__ import annotations

import json

import pytest

from fcsim.table import ScriptedRunner, Table, mana, mechanics
from fcsim.table.model import MECHANICS
from test_table import combat_table, hand, pass_until, seats, spell_in_hand, started, to_damage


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


def test_ring_protection_lasts_until_the_named_seats_next_turn_even_when_the_ring_leaves():
    from fcsim.audit.tabletext import describe

    table, runner = with_tokens((0, "Ring"))
    ring = "@Ring"
    stale = {"op": "annotate", "obj": ring, "text": "Ann has protection from everything until Ann's next turn."}
    runner.step(0, "act", {"because": "ETB", "mutations": [stale]}, error="bad_duration")
    runner.step(0, "act", {"because": "ETB", "mutations": [
        {"op": "annotate", "seat": 0, "text": "Protection from everything", "expires": {"next_turn": 0}},
        {"op": "move", "obj": ring, "to": "graveyard"}]})
    assert "Ann (seat 0): Protection from everything (until Ann (seat 0)'s next turn)" in describe(table.view(1))
    assert table.bearing("combat")
    pass_until(table, runner, "end")
    pass_until(table, runner, "upkeep")
    assert table.game.turn.active == 1 and table.bearing("combat")
    # An extra turn for Ann brings the expiry forward, before her upkeep.
    runner.step(1, "act", {"because": "extra turn", "mutations": [{"op": "extra_turn", "seat": 0}]})
    pass_until(table, runner, "end")
    pass_until(table, runner, "upkeep")
    assert table.game.turn.active == 0 and not table.bearing("combat")
    assert "Protection from everything" not in describe(table.view(1))
    assert replays(table)
    old, runner = with_tokens((0, "Ring"), mechanics=16)
    runner.step(0, "act", {"because": "ETB", "mutations": [stale]})
    assert replays(old)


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


@pytest.mark.parametrize("resolves", ["auto_permanent", "by hand"])
def test_a_spell_cast_face_down_stays_a_secret_from_the_other_seats(resolves):
    told = {"type_line": "Creature — Dragon", "types": ["Creature"], "keywords": [], "mana_value": 6, "mana_cost": "{4}{R}{R}"}
    table = Table(seats(), seed=5, first=0, card_lookup=lambda name: told if "spell" in name else {"type_line": "Land", "produces": ["U"]})
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    table.patch([{"op": "create_token", "controller": 1, "token": {"name": "Watcher", "types": "Artifact"}}], "set up")
    table.apply_hooks([{"kind": "event_trigger", "handle": handle_of(table, "Watcher"), "text": "Whenever a Dragon enters, gain 1.",
                        "on": {"event": "enters", "type": "Dragon"}},
                       {"kind": "event_trigger", "handle": handle_of(table, "Watcher"), "text": "Whenever a creature enters, gain 1.",
                        "on": {"event": "enters", "type": "Creature"}}])
    runner.step(0, "play_land", {"card": "@Island"})
    secret = spell_in_hand(table, 0)
    cast = runner.step(0, "cast", {"card": f"@{secret}", "face_down": True, "payment": {"tap": [handle_of(table, "Island", 0)]},
                                   **({"resolves": "auto_permanent"} if resolves == "auto_permanent" else {})})
    assert "lints" not in cast                       # "<name> has mana value 6" was a lint, and lints are in everyone's log
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    if resolves == "by hand":
        runner.step(0, "finish_resolution", {"card_to": "battlefield"})
    assert table.expected() == [(1, "triggers")]     # a face-down 2/2 is a creature entering, and no Dragon
    assert [t["text"] for t in table.view(1)["waiting_triggers"]] == ["Whenever a creature enters, gain 1. (because a face-down card entered)"]
    mine, theirs = table.view(0)["battlefield"][-1], table.view(1)["battlefield"][-1]
    assert mine["name"] == secret and mine["face_down"] and theirs["face_down"] and "name" not in theirs
    assert all(secret not in json.dumps([table.act(viewer, "get_log"), table.view(viewer)]) for viewer in (1, 2))
    assert secret not in json.dumps(table.view(None)) and replays(table)


def test_moving_a_card_within_a_library_shows_it_to_nobody():
    table, runner = started()
    pass_until(table, runner, "main1")
    top = table.game.objects[table.game.seats[1].library[0]].name
    moved = runner.step(0, "act", {"because": "an effect", "mutations": [{"op": "move", "because": "to the bottom", "to": "library", "position": "bottom",
                                                                         "from": {"seat": 1, "zone": "library", "position": "top"}}]})
    assert table.game.objects[table.game.seats[1].library[-1]].name == top
    assert "shown" not in moved and "private" not in moved and "known" not in table.view(0)["seats"][1]["library"]
    assert all(top not in json.dumps([table.view(viewer), table.act(viewer, "get_log")]) for viewer in (0, 1, 2)) and replays(table)
    # Whoever looked at a card still knows it when it is put back somewhere else.
    runner.step(0, "act", {"because": "scry", "mutations": [{"op": "look", "from": {"seat": 0, "zone": "library", "count": 1}}]})
    runner.step(0, "act", {"because": "scry", "mutations": [{"op": "move", "from": {"seat": 0, "zone": "library"}, "to": "library", "position": "bottom"}]})
    assert table.view(0)["seats"][0]["library"]["known"][0]["from_top"] == 31 and "known" not in table.view(1)["seats"][0]["library"]


def test_a_stolen_permanents_hooks_follow_it_to_its_new_controller():
    def stolen(mechanics: int | None) -> Table:
        table, runner = with_tokens((0, "Sentinel"), mechanics=mechanics)
        table.apply_hooks([{"kind": "event_trigger", "handle": handle_of(table, "Sentinel"), "text": "Whenever an opponent casts a spell, draw.",
                            "on": {"event": "cast", "who": "opponent"}}])
        runner.step(0, "act", {"because": "Bob steals it", "mutations": [{"op": "set_controller", "obj": "@Sentinel", "controller": 1}]})
        runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}"})
        runner.step(0, "pass_priority")
        assert replays(table)
        return table
    table = stolen(None)
    assert table.view(0)["ledger"][0]["controller"] == 1 and table.expected() == [(1, "triggers")]   # Ann is now the opponent
    assert stolen(9).expected() == [(1, "priority")]                                                  # as it was played


def test_arguments_of_the_wrong_shape_are_refused_in_words_and_never_raise():
    table, runner = started()
    pass_until(table, runner, "main1")
    island, events = runner.handle(0, "@Island"), len(table.events)

    def refused(tool: str, args) -> str:
        error = table.act(0, tool, args)["error"]
        assert error["code"] == "bad_arguments" and "Error(" not in error["message"], error
        return error["message"]
    assert "`payment` must be an object like {\"tap\"" in refused("cast", {"card": island, "payment": "tap my lands"})
    assert "`tap` must be a list of handles" in refused("cast", {"card": island, "payment": {"tap": island}})
    assert "`from` must be a place, like {\"seat\": 0" in refused(
        "act", {"because": "x", "mutations": [{"op": "move", "from": "library", "to": "hand"}]})
    assert "`mutations` must be a list of mutations" in refused("act", {"because": "x", "mutations": {"op": "draw"}})
    assert "`mutations` must be a list of mutations" in refused("act", {"because": "x", "mutations": ["draw a card"]})
    assert "it needs `card`, which is missing" in refused("play_land", {})
    assert "`life.delta` must be a whole number" in refused("act", {"because": "x", "mutations": [{"op": "life", "seat": 0, "delta": "two"}]})
    refused("cast", "my best spell")
    assert len(table.events) == events
    odd = [None, "x", 5, [1], {"x": 1}, [{"x": [1]}], {"seat": "Bob"}, True]
    for tool in ("cast", "play_land", "act", "activate", "add_trigger", "declare_attackers", "declare_blockers", "combat_damage", "answer",
                 "resolve", "keep", "say", "get_log", "set_response_policy", "skip_trigger", "finish_resolution", "pass_priority"):
        for key in ("card", "payment", "mutations", "targets", "attacks", "blocks", "assignments", "then", "source", "script", "pending",
                    "bottom", "to", "since", "until", "x", "enters"):
            for value in odd:
                result = table.act(0, tool, {"because": "x", "text": "x", key: value})
                assert "error" in result or result.get("ok") or "events" in result
    for value in odd:   # and inside a mutation
        for op in ("move", "tap", "counters", "life", "create_token", "attach", "mana", "look", "damage", "commander_damage", "request_choice"):
            for key in ("obj", "objs", "from", "to", "seat", "kind", "delta", "token", "host", "add", "amount", "commander", "seats", "count"):
                if table.game.control.kind == "priority":
                    table.act(table.game.control.seats[0], "act", {"because": "x", "mutations": [{"op": op, key: value}]})


def test_keeping_mana_copes_with_mana_the_table_is_already_holding():
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "a ritual", "mutations": [{"op": "mana", "add": "RR"}]})
    table.game.seats[0].pool[0][1] = "held"       # as the table marks mana it left alone for a permanent that speaks of unspent mana
    kept = runner.step(0, "act", {"because": "a spell keeps it", "mutations": [{"op": "mana", "keep": "end_of_turn"}]})
    assert "keeps the mana in their pool" in kept["log"][1] and sorted(m[1] for m in table.game.seats[0].pool) == ["end_of_turn", "held"]


@pytest.mark.parametrize("cost, sources, payable", [
    ("{2/W}", ["W"], True), ("{2/W}", ["U", "U"], True), ("{2/W}", ["U"], False), ("{2/W}{2/W}", ["W", "U", "B"], True),
    ("{2/W}{2/W}", ["U", "B", "R"], False), ("{1}{2/W}", ["U", "U", "U"], True),
    ("{S}", ["U"], True), ("{S}{S}", ["U"], False), ("{G/W}", ["W"], True), ("{G/W}", ["U"], False),
    ("{W/P}", [], True), ("{G/W/P}", [], True), ("{C/W}", ["C"], True), ("{C/W}", ["W"], True), ("{C/W}", ["U"], False),
    ("{C}", ["C"], True), ("{C}", ["W"], False), ("{1}{U}", ["U", "C"], True), ("{U}{U}", ["U", "WUBRG"], True)])
def test_hybrid_snow_and_colorless_costs_are_understood(cost, sources, payable):
    made = [mana.Use.plain(index + 1, colors) for index, colors in enumerate(sources)]
    assert mana.pays(mana.parse_cost(cost), made) is payable
    assert (mana.plan([mana.parse_cost(cost)], made) is not None) is payable
    assert mana.parse_cost("{HW}") is None and mana.parse_cost("{X}{2}{U}", x=3) == (5, [{"U"}])


def test_only_the_player_attacked_blocks_unless_an_effect_says_otherwise():
    table, runner, n = combat_table({})
    pass_until(table, runner, "begin_combat")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "declare_attackers", {"attacks": [{"attacker": f"@{n['A1']}", "target": {"seat": 1}}, {"attacker": f"@{n['A2']}", "target": {"seat": 2}}]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    wrong = {"blocks": [{"blocker": f"@{n['B1']}", "attacker": f"@{n['A2']}"}]}
    refused = runner.step(1, "declare_blockers", wrong, error="say_why")["error"]["message"]
    assert refused.startswith(f"{n['A2']} is attacking Cat, not you")
    runner.step(1, "declare_blockers", {**wrong, "because": "an effect lets Bob block for Cat"})
    assert table.game.turn.blockers and table.expected() == [(2, "declare_blockers")]


@pytest.mark.parametrize("first", [0, 2])
def test_a_player_who_concedes_before_keeping_is_not_waited_for_and_no_turn_is_skipped(first):
    table = Table(seats(), seed=1, first=first)
    runner = ScriptedRunner(table)
    runner.step(0, "keep")
    runner.step(2, "concede")              # still deciding, and gone: the table waits for Bob alone
    assert table.expected() == [(1, "mulligan")]
    runner.step(1, "concede" if first == 0 else "keep")
    if first == 0:
        assert table.game.control.kind == "over" and table.game.winner == 0
        return
    turn = table.game.turn                 # Cat was to go first: the first turn is Ann's, the next player still in the game
    assert (turn.number, turn.active, turn.step) == (1, 0, "upkeep") and table.expected() == [(0, "priority")] and replays(table)
    # The last player still deciding concedes: the first player's turn begins, and is not skipped.
    table = Table(seats(), seed=1, first=0)
    runner = ScriptedRunner(table)
    runner.step(0, "keep"), runner.step(1, "keep"), runner.step(2, "concede")
    turn = table.game.turn
    assert (turn.number, turn.active, turn.step) == (1, 0, "upkeep") and table.expected() == [(0, "priority")] and replays(table)


def test_a_cast_that_pays_nothing_is_remarked_on_and_a_spell_that_resolves_by_itself_is_logged():
    told = {"Ann spell": {"types": ["Instant"], "mana_value": 3, "mana_cost": "{2}{U}"}, "Free": {"types": ["Instant"], "mana_value": 0, "mana_cost": "{0}"}}
    table = Table(seats(), seed=5, first=0, card_lookup=lambda name: told["Free" if name.endswith("0") else "Ann spell"] if "spell" in name else None)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    costly = next(name for name in hand(table, 0) if "spell" in name and not name.endswith("0"))
    cast = runner.step(0, "cast", {"card": f"@{costly}", "resolves": "auto_permanent"})
    assert len(cast["lints"]) == 1 and cast["lints"][0].startswith(f"{costly} costs {{2}}{{U}}, and this cast paid nothing")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert f"{costly} (Ann) has resolved and is on the battlefield." in table.act(1, "get_log")["events"][-1]["text"]
    other = next(name for name in hand(table, 0) if "spell" in name and not name.endswith("0"))
    assert "lints" not in runner.step(0, "cast", {"card": f"@{other}", "payment": {"note": "cast for free by Omniscience"}})
    table.game.objects[table.game.seats[0].hand[0]].name = "Ann spell 0"      # a spell that costs {0}
    assert "lints" not in runner.step(0, "cast", {"card": "@Ann spell 0"})


def test_a_dead_handle_for_ones_own_card_is_followed_to_where_the_card_went():
    table = Table(seats(), seed=5, first=0, card_lookup=lambda name: {"type_line": "Land", "types": ["Land"], "produces": ["U"]} if name == "Island" else None)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    in_hand, spell = runner.handle(0, "@Island"), runner.handle(0, f"@{spell_in_hand(table, 0)}")
    runner.step(0, "play_land", {"card": in_hand})
    in_play = handle_of(table, "Island", 0)
    cast = runner.step(0, "cast", {"card": spell, "payment": {"tap": [in_hand]}, "resolves": "auto_permanent"})   # as the briefing printed it
    assert cast["renamed"] == {in_hand: in_play} and table.view(0)["battlefield"][0]["tapped"]
    assert table.events[-1]["args"]["payment"]["tap"] == [table.game.battlefield[0]] and replays(table)   # the journal has the card itself
    # Another player's card is a target, not followed; and nothing is followed into a library.
    theirs = handle_of(table, "Island", 1)
    runner.step(0, "pass_priority")
    runner.step(1, "act", {"because": "returned to its owner's hand", "mutations": [{"op": "move", "obj": theirs, "to": "hand"}]})
    refused = runner.step(1, "act", {"because": "destroy it", "mutations": [{"op": "move", "obj": theirs, "to": "graveyard"}]}, error="gone")
    assert "It is now" in refused["error"]["message"]
    runner.step(1, "pass_priority"), runner.step(2, "pass_priority")
    tucked = runner.step(0, "act", {"because": "tucked", "mutations": [{"op": "move", "obj": in_play, "to": "library", "position": "bottom"}]})
    assert list(tucked["renamed"]) == [in_play]          # from her hand, where it had gone, to the bottom of her library
    runner.step(0, "act", {"because": "x", "mutations": [{"op": "tap", "objs": [in_play]}]}, error="gone")


def test_an_unknown_mutation_is_answered_with_the_ones_there_are_and_the_nearest():
    table, runner = started()
    pass_until(table, runner, "main1")

    def refused(mutation: dict) -> str:
        return runner.step(0, "act", {"because": "x", "mutations": [mutation]}, error="unknown_op")["error"]["message"]
    assert "Did you mean `mana`?" in refused({"op": "add_mana", "add": "RR"})
    assert "`extra_step`" in refused({"op": "extra_upkeep"}) and "The mutations are: annotate, attach," in refused({"op": "extra_upkeep"})
    assert "names what it does under `op`" in refused({"add_mana": "RR"}) and "`mana`" in refused({"add_mana": "RR"})
    assert "Did you mean" not in refused({"op": "zzz"})


def test_an_additional_step_comes_after_this_step_or_after_this_phase():
    table, runner = started()
    pass_until(table, runner, "begin_combat")
    table.patch([{"op": "create_token", "controller": 0, "token": {"name": "Clock"}}], "set up")
    table.apply_hooks([{"kind": "step_trigger", "handle": handle_of(table, "Clock"), "step": "upkeep", "text": "upkeep trigger"}])
    runner.step(0, "act", {"because": "Obeka", "mutations": [{"op": "extra_step", "step": "upkeep", "count": 2, "seat": 0}]})
    runner.step(0, "act", {"because": "x", "mutations": [{"op": "extra_step", "step": "upkeep", "seat": 1}]}, error="bad_step")
    runner.step(0, "act", {"because": "x", "mutations": [{"op": "extra_step", "step": "declare_attackers"}]}, error="bad_step")
    assert table.game.turn.remaining[:7] == ["declare_attackers", "declare_blockers", "combat_damage", "end_combat", "upkeep", "upkeep", "main2"]
    for _ in range(2):
        while not (table.expected() == [(0, "triggers")] and table.game.turn.step == "upkeep"):
            seat, kind = table.expected()[0]
            runner.step(seat, {"priority": "pass_priority"}.get(kind, kind))
        assert table.view(0)["waiting_triggers"][0]["text"] == "upkeep trigger"     # the step does what an upkeep does
        runner.step(0, "skip_trigger", {"pending": table.view(0)["waiting_triggers"][0]["handle"]})
        runner.step(0, "pass_priority")
    pass_until(table, runner, "end")
    runner.step(0, "act", {"because": "an additional end step", "mutations": [{"extra_step": {"step": "end"}}]})
    assert table.game.turn.remaining == ["end", "cleanup"] and replays(table)
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.game.turn.step == "end" and table.game.turn.remaining == ["cleanup"] and table.expected() == [(0, "priority")]
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.game.turn.step == "cleanup"


def test_a_seat_refused_the_pen_is_told_what_it_can_do_now():
    table, runner = with_tokens((0, "Bear"))
    table.apply_hooks([{"kind": "event_trigger", "handle": handle_of(table, "Bear"), "text": "Whenever a creature enters, scry 1.", "on": {"event": "enters"}}])

    def refused(seat: int, tool: str, args: dict | None = None) -> str:
        return runner.step(seat, tool, args, error="not_your_pen")["error"]["message"]
    assert "waiting for Ann (priority). There is nothing for you to do until you are woken again: stop here." in refused(1, "pass_priority")
    runner.step(0, "act", {"because": "x", "mutations": [{"op": "create_token", "token": {"name": "Cub", "types": "Creature"}}]})
    runner.step(0, "pass_priority")
    assert refused(0, "pass_priority").endswith("What you hold the pen for is triggers: use `add_trigger` or `skip_trigger`.")
    runner.step(0, "skip_trigger", {"pending": table.view(0)["waiting_triggers"][0]["handle"]})
    pass_until(table, runner, "begin_combat")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert refused(0, "pass_priority").endswith("What you hold the pen for is declare_attackers: use `act` or `declare_attackers`.")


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
