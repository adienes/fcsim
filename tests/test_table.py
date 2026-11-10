from __future__ import annotations

import copy
import json

import pytest

from fcsim.table import ScriptedRunner, Table, mutations, ops
from fcsim.table.runner import ScriptError


def seats(prefix: str = "") -> list[dict]:
    """Three seats whose libraries are 12 Islands and 28 distinct spells, named by seat."""
    return [{"name": name, "commanders": [f"{name}'s Commander"],
             "library": ["Island"] * 12 + [f"{prefix if index else ''}{name} spell {i}" for i in range(28)]}
            for index, name in enumerate(("Ann", "Bob", "Cat"))]


def started(first: int = 0, seed: int = 5, prefix: str = "") -> tuple[Table, ScriptedRunner]:
    table = Table(seats(prefix), seed=seed, first=first)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    return table, runner


def pass_until(table: Table, runner: ScriptedRunner, step: str, seat: int | None = None) -> None:
    """Everyone passes until the game reaches `step` with `seat` (default: the active seat) holding priority."""
    for _ in range(200):
        holder, kind = table.expected()[0]
        if kind == "priority" and table.game.turn.step == step and holder == (table.game.turn.active if seat is None else seat):
            return
        runner.step(holder, {"priority": "pass_priority", "declare_attackers": "declare_attackers",
                             "combat_damage": "combat_damage", "discard": "finish_step"}[kind])
    raise AssertionError(f"never reached {step}")


def hand(table: Table, seat: int) -> list[str]:
    return [card["name"] for card in table.view(seat)["seats"][seat]["hand"]["cards"]]


def spell_in_hand(table: Table, seat: int) -> str:
    return next(name for name in hand(table, seat) if "spell" in name)


def test_setup_mulligans_and_the_first_turn():
    table = Table(seats(), seed=1, first=2)
    runner = ScriptedRunner(table)
    assert table.expected() == [(0, "mulligan"), (1, "mulligan"), (2, "mulligan")]
    runner.step(1, "mulligan")
    runner.step(1, "keep")                      # the first mulligan is free
    runner.step(0, "mulligan")
    runner.step(0, "mulligan")
    runner.step(0, "keep", error="bad_bottom")  # the second one costs a card
    runner.step(0, "keep", {"bottom": [table.view(0)["seats"][0]["hand"]["cards"][0]["handle"]]})
    runner.step(1, "pass_priority", error="not_your_pen")
    runner.step(2, "keep")
    view = table.view(0)
    assert [seat["hand"]["count"] for seat in view["seats"]] == [6, 7, 7]
    assert view["turn"] == {**view["turn"], "number": 1, "active": 2, "step": "upkeep"} and table.expected() == [(2, "priority")]
    pass_until(table, runner, "main1")
    assert table.view(2)["seats"][2]["hand"]["count"] == 8  # drew for the turn, in multiplayer too


def test_priority_the_stack_and_a_counterspell():
    table, runner = started()
    pass_until(table, runner, "main1")
    threat, answer = spell_in_hand(table, 0), spell_in_hand(table, 1)
    runner.step(0, "play_land", {"card": "@Island"})
    assert runner.step(0, "play_land", {"card": "@Island"})["lints"] == ["This is land number 2 this turn."]
    runner.step(0, "cast", {"card": f"@{threat}", "payment": {"tap": ["@Island"]}, "resolves": "auto_permanent"})
    assert table.expected() == [(0, "priority")]             # the caster keeps priority
    runner.step(1, "cast", {"card": f"@{answer}"}, error="not_your_pen")
    runner.step(0, "pass_priority")
    runner.step(1, "cast", {"card": f"@{answer}", "targets": [{"stack_item": f"${threat}"}], "text": "Counter target spell."})
    assert "targeting " + threat in runner.results[-1]["log"][0]
    for seat in (1, 2, 0):
        runner.step(seat, "pass_priority")
    assert table.expected() == [(1, "resolution")] and table.view(2)["resolving"]["source"] == answer
    runner.step(0, "pass_priority", error="not_your_pen")     # nobody has priority during a resolution
    runner.step(1, "resolve", {"mutations": [{"op": "move", "obj": f"@{threat}", "to": "graveyard"}]})
    runner.step(1, "finish_resolution")
    view = table.view(2)
    assert view["stack"] == [] and table.expected() == [(0, "priority")]  # the active player, after a resolution
    assert [c["name"] for c in view["seats"][0]["graveyard"]] == [threat]
    assert [c["name"] for c in view["seats"][1]["graveyard"]] == [answer]


def test_a_resolution_can_draw_then_choose_and_can_ask_other_seats():
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}", "text": "Draw two, discard one; each opponent chooses."})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    drew = runner.step(0, "resolve", {"mutations": [{"op": "draw", "count": 2}]})
    assert len(drew["shown"]) == 2 and drew["private"][0].startswith("Drew ")  # sees them before choosing
    runner.step(0, "resolve", {"mutations": [{"op": "move", "obj": drew["shown"][0]["handle"], "to": "graveyard"}]})
    runner.step(0, "resolve", {"mutations": [{"op": "request_choice", "seats": [2, 1], "prompt": "Pay 2 life?",
                                               "options": ["yes", "no"]}, {"op": "shuffle"}]}, error="bad_batch")
    runner.step(0, "resolve", {"mutations": [{"op": "request_choice", "seats": [2, 1], "prompt": "Pay 2 life?",
                                               "options": ["yes", "no"]}]})
    assert table.expected() == [(1, "request")] and table.game.resolution["status"] == "suspended"  # APNAP order
    question = table.view(1)["questions"][0]["handle"]
    runner.step(1, "answer", {"request": question, "answer": "maybe"}, error="bad_answer")
    runner.step(1, "answer", {"request": question, "answer": "yes"})
    runner.step(2, "answer", {"request": table.view(2)["questions"][0]["handle"], "answer": "no"})
    assert table.expected() == [(0, "resolution")] and table.view(0)["questions"][0]["answers"] == {"1": "yes", "2": "no"}
    runner.step(0, "resolve", {"mutations": [{"op": "life", "seat": 1, "delta": -2}]})
    runner.step(0, "finish_resolution")
    assert table.view(0)["seats"][1]["life"] == 38 and table.view(0)["questions"] == []


def play_a_little(table: Table, runner: ScriptedRunner) -> None:
    pass_until(table, runner, "main1")
    runner.step(0, "play_land", {"card": "@Island"})
    runner.step(0, "write_notes", {"text": "Bob looks dangerous."})
    runner.step(0, "act", {"because": "test", "mutations": [
        {"op": "roll", "sides": 20, "count": 3}, {"op": "flip_coin"}, {"op": "discard_random", "seat": 1, "because": "Mind Twist"},
        {"op": "create_token", "token": {"name": "Bird", "power": 1, "toughness": 1}, "count": 2},
        {"op": "draw", "seat": 2, "count": 2}, {"op": "shuffle", "seat": 2}]})
    runner.step(2, "say", {"text": "Truce until Bob is dealt with?", "to": [0]})


def test_replaying_the_log_rebuilds_the_same_game():
    table, runner = started()
    play_a_little(table, runner)
    copy = Table.replay(table.config, json.loads(json.dumps(table.events)))   # survives a trip through JSON
    assert copy.game.to_dict() == table.game.to_dict() and copy.notes == table.notes and copy.rev == table.rev
    assert [e["public"] for e in copy.events] == [e["public"] for e in table.events]


def test_rewind_restores_the_past_reshuffles_the_unknown_and_kills_wakes():
    table, runner = started()
    pass_until(table, runner, "main1")
    before, hand_before, kept = len(table.events) - 1, sorted(hand(table, 0)), runner.handle(0, "@Island")
    library_before = [table.game.objects[i].name for i in table.game.seats[0].library]
    play_a_little(table, runner)
    wake, handle = table.open_wake(0), runner.handle(0, "@Bird")   # a handle from the line about to be abandoned
    table.rewind(before, "Ann played a land she did not have")
    assert sorted(hand(table, 0)) == hand_before and table.view(0)["battlefield"] == [] and table.notes[0] == ""
    assert table.call(wake, "1", "pass_priority")["error"]["code"] == "stale_wake"
    assert table.act(0, "act", {"mutations": [{"op": "tap", "objs": [handle]}], "because": "x"})["error"]["code"] == "gone"
    assert table.act(0, "play_land", {"card": kept})["ok"]   # a handle from before the rewind point still means that card
    library_after = [table.game.objects[i].name for i in table.game.seats[0].library]
    assert sorted(library_after) == sorted(library_before) and library_after != library_before
    copy = Table.replay(table.config, table.events)
    assert copy.game.to_dict() == table.game.to_dict()
    table.patch([{"op": "life", "seat": 0, "set": 30}], "missed trigger")
    assert table.view(0)["seats"][0]["life"] == 30 and Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_a_repeated_call_acts_once_and_a_closed_wake_cannot_act():
    table, runner = started()
    pass_until(table, runner, "main1")
    wake, count = table.open_wake(0), len(table.events)
    island = runner.handle(0, "@Island")
    first = table.call(wake, "call-1", "play_land", {"card": island})
    assert first["ok"] and table.call(wake, "call-1", "play_land", {"card": island}) is first  # a retry
    assert len(table.events) == count + 1
    said = table.call(wake, "call-1", "say", {"text": "an id used again for another call is another call"})
    assert said["ok"] and said is not first and len(table.events) == count + 2
    assert table.call(wake, "call-1", "say", {"text": "and so are other words"})["rev"] == said["rev"] + 1
    count += 2
    table.close_wake(wake)
    assert table.call(wake, "call-2", "pass_priority")["error"]["code"] == "stale_wake"
    assert table.act(0, "cast", {"card": 12})["error"]["code"] == "unknown_handle"
    assert table.act(0, "combat_damage", {"assignments": "nonsense"})["error"]["code"] == "bad_arguments"
    assert table.act(0, "combat_damage", {"assignments": []})["error"]["code"] == "not_your_pen"
    assert table.act(0, "act", {"mutations": [{"op": "life"}], "because": "x"})["error"]["code"] == "bad_arguments"
    assert len(table.events) == count + 1  # rejected calls change nothing


def test_scripts_fail_loudly():
    table, runner = started()
    with pytest.raises(ScriptError, match="cannot see a card named"):
        runner.step(0, "play_land", {"card": "@Black Lotus"})
    with pytest.raises(ScriptError, match="expected success"):
        runner.step(1, "pass_priority")


def test_passing_until_a_step_skips_the_steps_between_and_stops_when_something_happens():
    table, runner = started()
    assert table.game.turn.step == "upkeep"
    runner.step(0, "pass_priority", {"until": "sometime"}, error="bad_step")
    count = len(table.events)
    runner.step(0, "pass_priority", {"until": "main1"})
    runner.step(1, "pass_priority"), runner.step(2, "pass_priority")     # upkeep ends; Ann's draw step passes by itself
    runner.step(1, "pass_priority"), runner.step(2, "pass_priority")
    assert table.game.turn.step == "main1" and table.expected() == [(0, "priority")] and len(table.events) == count + 5
    assert table.game.seats[0].yield_to is None                         # reached: the request is spent
    runner.step(0, "pass_priority", {"until": "end"})
    runner.step(1, "cast", {"card": f"@{spell_in_hand(table, 1)}"})     # something happens: Ann is asked again
    runner.step(1, "pass_priority"), runner.step(2, "pass_priority")
    assert table.expected() == [(0, "priority")] and table.game.turn.step == "main1" and table.game.stack
    runner.step(0, "pass_priority")                                     # everyone has now passed: Bob's spell resolves
    runner.step(1, "finish_resolution")
    runner.step(0, "pass_priority", {"until": "end"})                   # through combat: attacks with nothing
    for _ in range(12):
        if table.game.turn.step == "end":
            break
        holder = table.expected()[0][0]
        assert holder != 0
        runner.step(holder, "pass_priority")
    assert table.game.turn.step == "end" and table.game.turn.attackers == [] and table.expected() == [(0, "priority")]
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_a_mutation_written_with_its_name_as_the_key_is_understood():
    table, runner = started()
    pass_until(table, runner, "main1")
    result = runner.step(0, "act", {"mutations": [{"life": {"seat": 1, "delta": -3}}], "because": "test"})
    assert result["log"][-1] == "Bob is at 37 life."


def test_a_wrong_commander_damage_total_can_be_corrected():
    table, runner = started()
    pass_until(table, runner, "main1")
    commander = "@Ann's Commander"
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "commander_damage", "seat": 1, "commander": commander, "amount": 16}]})
    runner.step(0, "act", {"because": "double-counted", "mutations": [{"op": "commander_damage", "seat": 1, "commander": commander, "set": 8}]})
    assert table.view(2)["seats"][1]["commander_damage"] == {"Ann's Commander (Ann)": 8}
    runner.step(0, "act", {"because": "x", "mutations": [{"op": "commander_damage", "seat": 1, "commander": commander, "amount": -8}]},
                error="bad_count")


def test_a_rejected_call_uses_no_randomness_and_a_replayed_table_rolls_on_as_the_original_would():
    def rolls(table: Table) -> list:
        return table.act(0, "act", {"because": "x", "mutations": [{"op": "roll", "sides": 100, "count": 6}]})["values"]

    table, runner = started()
    pass_until(table, runner, "main1")
    other, other_runner = started()
    pass_until(other, other_runner, "main1")
    runner.step(0, "act", {"because": "x", "mutations": [{"op": "roll", "sides": 100, "count": 9}, {"op": "nonsense"}]},
                error="unknown_op")
    assert rolls(table) == rolls(other)                     # the rejected batch consumed nothing
    copy = Table.replay(table.config, table.events)
    assert rolls(copy) == rolls(table)                      # and a replay continues with the same dice


def test_the_turn_goes_on_without_its_active_player():
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "pass_priority")
    bolt = spell_in_hand(table, 1)
    runner.step(1, "cast", {"card": f"@{bolt}", "targets": [{"seat": 2}]})
    runner.step(0, "concede")                               # Ann leaves during her own turn, with Bob's spell on the stack
    view = table.view(2)
    assert [item["source"] for item in view["stack"]] == [bolt] and view["turn"]["active"] == 0 and view["turn"]["number"] == 1
    assert table.expected() == [(1, "priority")]
    runner.step(1, "pass_priority"), runner.step(2, "pass_priority")
    assert table.expected() == [(1, "resolution")]
    runner.step(1, "finish_resolution")
    assert table.expected() == [(1, "priority")]            # the next player in turn order, in place of the missing active player
    for _ in range(40):                                     # the turn runs to its end with no attack and no discard
        if table.game.turn.number == 2:
            break
        runner.step(table.expected()[0][0], "pass_priority")
    assert table.game.turn.number == 2 and table.game.turn.active == 1 and table.game.turn.step == "upkeep"
    assert all(obj.zone != "stack" for obj in table.game.objects.values())


def combat_table(facts: dict) -> tuple[Table, ScriptedRunner, dict]:
    """Ann and Bob each get two creatures from their hands onto the battlefield on Ann's first main
    phase; `facts` maps A1, A2, B1, B2 to what the table is told about them. Returns their names too."""
    told: dict[str, dict] = {}
    table = Table(seats(), seed=5, first=0, card_lookup=lambda name: told.get(name))
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    names = {}
    for seat, keys in ((0, ("A1", "A2")), (1, ("B1", "B2"))):
        spells = [n for n in hand(table, seat) if "spell" in n][:2]
        for key, name in zip(keys, spells, strict=True):
            names[key] = name
            told[name] = {"types": ["Creature"], "keywords": [], **facts.get(key, {"power": "1", "toughness": "1"})}
            handle = next(c["handle"] for c in table.view(seat)["seats"][seat]["hand"]["cards"] if c["name"] == name)
            if seat == 0:
                assert "error" not in table.act(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": handle, "to": "battlefield"}]})
            else:  # Bob's hand is hidden from Ann, who holds the pen: the test reaches into the state directly
                mutations.move(table.game, next(o for o in table.game.objects.values() if o.name == name), "battlefield", controller=seat)
    for obj in table.game.objects.values():
        if obj.zone == "battlefield":
            obj.entered_turn = 0  # they have been here a while
    return table, runner, names


def to_damage(table: Table, runner: ScriptedRunner, attacks: list[tuple[str, int]], blocks: list[tuple[str, str]]) -> None:
    pass_until(table, runner, "begin_combat")
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "declare_attackers", {"attacks": [{"attacker": f"@{name}", "target": {"seat": seat}} for name, seat in attacks]})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    if table.expected() == [(1, "declare_blockers")]:
        runner.step(1, "declare_blockers", {"blocks": [{"blocker": f"@{b}", "attacker": f"@{a}"} for b, a in blocks]})
        for seat in (0, 1, 2):
            runner.step(seat, "pass_priority")
    assert table.expected() == [(0, "combat_damage")]


def test_a_mutation_named_by_a_key_is_understood():
    table, runner = started()
    pass_until(table, runner, "main1")
    before = table.view(0)["seats"][0]["library"]["count"]
    for shape in ({"mill": {}, "seat": 0, "count": 1}, {"mill": {"seat": 0, "count": 1}}, {"op": "mill", "seat": 0, "count": 1}):
        assert "error" not in table.act(0, "act", {"because": "test", "mutations": [shape]})
    assert table.view(0)["seats"][0]["library"]["count"] == before - 3
    assert "error" not in table.act(0, "act", {"because": "test", "mutations": [{"move": True, "from": {"seat": 0, "zone": "library", "position": "top", "count": 2}, "to": "exile"}]})
    assert "error" not in table.act(0, "act", {"because": "test", "mutations": [{"life": {"seat": 0}, "delta": -1}]}) and table.view(0)["seats"][0]["life"] == 39
    assert table.act(0, "act", {"because": "test", "mutations": [{"tap": {}, "untap": {}}]})["error"]["code"] == "unknown_op"   # two names: no single meaning


def test_a_slip_with_one_possible_meaning_is_understood_and_a_stale_handle_says_where_its_card_went():
    table, runner = started()
    pass_until(table, runner, "main1")
    spell = spell_in_hand(table, 0)
    old = next(c["handle"] for c in table.view(0)["seats"][0]["hand"]["cards"] if c["name"] == spell)
    assert "error" not in table.act(0, "act", {"because": "test", "mutations": [{"op": "move", "obj": spell, "to": "exile"}]})   # a name, where a handle belongs
    bobs = table.view(1)["seats"][0]["exile"][0]["handle"]
    followed = table.act(0, "cast", {"card": old, "because": "exiled: I may play it"})
    assert followed["ok"] and list(followed["renamed"]) == [old]   # her own card, somewhere she can see: the handle still means it
    stale = table.act(1, "act", {"because": "test", "mutations": [{"op": "move", "obj": bobs, "to": "graveyard"}]})
    now = table.view(1)["stack"][0]["card"]                        # another player's card is not followed, only pointed to
    assert stale["error"]["code"] == "gone" and f"It is now {now}, in the stack." in stale["error"]["message"]
    several = table.act(0, "play_land", {"card": "Island"})
    assert several["error"]["code"] == "unknown_handle" and "cards you can point at are called 'Island'" in several["error"]["message"]
    assert table.act(0, "play_land", {"card": "An Island nobody has"})["error"]["code"] == "unknown_handle"


def test_a_commander_goes_to_the_command_zone_however_it_left_play_unless_its_owner_says_it_stays():
    """Rule 903.9. The table sent a commander home only from deaths it applied itself; one sacrificed by a player stayed in its
    owner's graveyard, and the pilot never cast its commander again."""
    table, runner = started()
    pass_until(table, runner, "main1")
    commander = table.view(0)["seats"][0]["command"][0]["handle"]
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": commander, "to": "battlefield"}]})
    on_board = lambda: next(o["handle"] for o in table.view(0)["battlefield"] if o.get("is_commander"))
    runner.step(0, "act", {"because": "sacrificed to Fleshbag Marauder", "mutations": [{"op": "move", "obj": on_board(), "to": "graveyard"}]})
    runner.step(0, "pass_priority")                                    # the state-based action, before anyone has priority
    assert table.view(0)["seats"][0]["command"] and not table.view(0)["seats"][0]["graveyard"]
    assert any("goes from Ann's graveyard to the command zone (rule 903.9a)" in line for e in table.events for line in e["public"])
    pass_until(table, runner, "main1", seat=0)
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": table.view(0)["seats"][0]["command"][0]["handle"], "to": "battlefield"}]})
    runner.step(0, "act", {"because": "bounced", "mutations": [{"op": "move", "obj": on_board(), "to": "hand"}]})     # replaced, not moved and then fixed
    assert table.view(0)["seats"][0]["command"] and "its owner puts it into the command zone instead of hand (rule 903.9b)" in table.events[-1]["public"][-1]
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": table.view(0)["seats"][0]["command"][0]["handle"], "to": "battlefield"}]})
    runner.step(0, "act", {"because": "airbent by my own Appa, to recast for {2}", "mutations": [{"op": "move", "obj": on_board(), "to": "exile", "stay": True}]})
    runner.step(0, "pass_priority")
    assert not table.view(0)["seats"][0]["command"] and table.view(0)["seats"][0]["exile"][0].get("is_commander")   # its owner's choice
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()
    old = Table(seats(), seed=5, first=0, mechanics=7)                 # a journal from before replays as it was played
    before = ScriptedRunner(old)
    for seat in range(3):
        before.step(seat, "keep")
    pass_until(old, before, "main1")
    before.step(0, "act", {"because": "x", "mutations": [{"op": "move", "obj": old.view(0)["seats"][0]["command"][0]["handle"], "to": "graveyard"}]})
    before.step(0, "pass_priority")
    assert old.view(0)["seats"][0]["graveyard"] and not old.view(0)["seats"][0]["command"]


def test_the_calls_pilots_make_one_after_another_can_be_one_call_and_the_journal_does_not_change():
    """cast then pass, resolve then finish_resolution, and notes and policy then pass: each a round trip to the model."""
    from fcsim.tools import SeatTools
    table, runner = started()
    pass_until(table, runner, "main1")
    wake = table.open_wake(0)
    tools = SeatTools(table, 0, wake)
    spell = next(c["handle"] for c in table.view(0)["seats"][0]["hand"]["cards"] if "spell" in c["name"])
    before = len(table.events)
    cast = tools.call("r1", "cast", {"card": spell, "pass": True})
    assert "error" not in cast and [e["tool"] for e in table.events[before:before + 2]] == ["cast", "pass_priority"]
    assert "passes priority" in " ".join(cast["log"]) and cast["pen"]["seats"] == [1]
    for seat in (1, 2):
        runner.step(seat, "pass_priority")
    assert table.expected() == [(0, "resolution")]
    done = tools.call("r2", "resolve", {"mutations": [{"op": "life", "seat": 1, "delta": -2}], "finish": True})
    assert "error" not in done and [e["tool"] for e in table.events[-2:]] == ["resolve", "finish_resolution"] and table.game.resolution is None
    assert tools.call("r2", "resolve", {"mutations": [{"op": "life", "seat": 1, "delta": -2}], "finish": True}) == done     # a repeated call acts once
    end = tools.call("r3", "pass_priority", {"until": "cleanup", "notes": "Bob is at 38.", "policy": "pass_unless_targeted"})
    assert "error" not in end and table.notes[0] == "Bob is at 38." and table.game.seats[0].response_policy == "pass_unless_targeted"
    refused = tools.call("r4", "cast", {"card": "c999", "pass": True})
    assert refused["error"]["code"] in ("unknown_handle", "gone", "not_your_pen") and table.events[-1]["tool"] != "cast"
    assert [c["tool"] for c in tools.calls] == ["cast", "resolve", "resolve", "pass_priority", "cast"]
    viewed = tools.call("r5", "get_view", {})
    assert viewed == table.view(0) or viewed.get("you") == 0                       # a view is passed through as it is
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_a_mutation_key_the_table_would_ignore_is_refused_and_nothing_is_applied():
    """Zuko wrote firebending mana with annotate's `expires`; the pool took it for this step's, and five red emptied before blocks."""
    table, runner = started()
    pass_until(table, runner, "main1")
    refused = table.act(0, "act", {"because": "firebending 5", "mutations": [{"op": "life", "seat": 1, "delta": -1},
                                                                             {"mana": {"add": "RRRRR", "expires": "end_combat"}}]})
    assert refused["error"]["code"] == "unknown_field" and "`expires`" in refused["error"]["message"] and "until" in refused["error"]["message"]
    assert "mana_pool" not in table.view(0)["seats"][0] and table.view(0)["seats"][1]["life"] == 40   # the whole batch, not just the bad op
    runner.step(0, "act", {"because": "firebending 5", "mutations": [{"mana": {"add": "RRRRR", "until": "end_of_combat"}, "because": "Zuko"}]})
    assert table.view(0)["seats"][0]["mana_pool"] == "{R}{R}{R}{R}{R}"
    told = ops.apply_batch(copy.deepcopy(table.game), table.dice, 0, [{"op": "life", "seat": 1, "delta": -1, "expires": "eot"}], replaying=True)
    assert told.public                                                                                   # a journal that holds one still replays
