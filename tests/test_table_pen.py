"""Who may call what, and on what: a seat under a question, a trigger that is none of the waiting ones, the host's own
actions, mutations that name several objects, and what a view shows of a card outside the battlefield."""

from __future__ import annotations

from fcsim.table import Table
from test_table import hand, pass_until, spell_in_hand, started
from test_table_fixes import replays


def asked(prompt: str = "Sacrifice a nonland permanent, discard a card or lose 3 life.") -> tuple[Table, object]:
    """Ann's spell is resolving and has asked Bob a question."""
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}"})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "resolve", {"mutations": [{"op": "request_choice", "seats": [1], "prompt": prompt}]})
    assert table.expected() == [(1, "request")]
    return table, runner


def test_a_seat_that_is_asked_a_question_may_give_up_what_is_its_own_before_it_answers():
    """Game 0104, events 1745 to 1750: under Torment of Hailfire a seat chose to discard a card, could only say so in its
    answer, and the player who asked could not name a card in a hand it cannot see. The discard was made 100 events later."""
    table, runner = asked()
    assert table.refusal(1, "act") is None and table.refusal(1, "answer") is None                        # the driver asks before it offers the tool
    assert table.refusal(2, "act")["code"] == "not_your_pen" and table.refusal(1, "cast")["code"] == "not_your_pen"
    mine, anns = spell_in_hand(table, 1), next(c["handle"] for c in table.view(1)["seats"][0]["command"])
    done = runner.step(1, "act", {"because": "I discard for Ann's spell", "mutations": [{"op": "move", "obj": f"@{mine}", "to": "graveyard"},
                                                                                     {"op": "life", "seat": 1, "delta": -3}]})
    assert f"Bob moves {mine} from Bob's hand to Bob's graveyard." in done["log"] and table.game.seats[1].life == 37
    assert table.expected() == [(1, "request")]                                                          # and still has the question to answer
    for mutation, why in (({"op": "move", "obj": anns, "to": "graveyard"}, "Commander is not yours"), ({"op": "life", "seat": 0, "delta": -3}, "names another player"),
                          ({"op": "extra_turn"}, "`extra_turn` is not something done to one's own cards alone"),
                          ({"op": "move", "from": {"seat": 0, "zone": "library", "position": "top"}, "to": "graveyard", "because": "x"}, "names another player")):
        refused = runner.step(1, "act", {"because": "x", "mutations": [mutation]}, error="not_yours")
        assert why in refused["error"]["message"] and "you may change only what is your own" in refused["error"]["message"]
    question = table.view(1)["questions"][0]["handle"]
    runner.step(1, "answer", {"request": question, "answer": "discarded a card"})
    assert table.expected() == [(0, "resolution")] and replays(table)


def test_the_table_says_whether_a_seat_may_call_a_tool_now_and_a_seat_has_no_host_actions():
    table, runner = started()
    pass_until(table, runner, "main1")
    assert table.refusal(0, "cast") is None and table.refusal(0, "get_view") is None and table.refusal(1, "get_log") is None
    assert table.refusal(1, "cast") == {"code": "not_your_pen", "message": table.act(1, "cast", {})["error"]["message"]}   # the refusal the call would get
    assert table.refusal(0, "declare_blockers")["code"] == "not_your_pen" and table.refusal(7, "cast")["code"] == "bad_seat"
    assert table.refusal(0, "fly")["code"] == "unknown_tool" and len(table.events) == len(Table.replay(table.config, table.events).events)   # asking changes nothing
    # What the host, the auditor and the judge do is no seat's to call: a seat could release an audit checkpoint by naming the tool.
    gated = Table(table.config["seats"], seed=5, first=0, gated=True)
    for seat in range(3):
        gated.act(seat, "keep")
    gated.act(0, "act", {"because": "x", "mutations": [{"op": "life", "seat": 0, "delta": 1}]})
    gated.act(0, "pass_priority")
    assert gated.awaiting_audit
    for tool in ("release", "hooks", "computed", "rule", "checkpoint", "mechanics"):
        assert gated.act(0, tool, {})["error"]["code"] == "unknown_tool" and gated.refusal(0, tool)["code"] == "unknown_tool"
    assert gated.awaiting_audit and gated.release()["ok"]
    table.act(1, "concede")
    assert table.refusal(1, "say")["code"] == "not_playing" and table.refusal(1, "get_view") is None


def test_a_trigger_that_is_none_of_the_waiting_ones_goes_on_the_stack_beside_them():
    """With one trigger waiting, any `add_trigger` without `pending` was taken to be it and used it up, whatever it said."""
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "set-up", "mutations": [{"op": "create_token", "token": {"name": "Soul Warden", "types": "Creature — Human Cleric"}},
                                                             {"op": "create_token", "token": {"name": "Impact Tremors", "types": "Enchantment"}}]})
    table.apply_hooks([{"kind": "event_trigger", "source": "Soul Warden", "on": {"event": "enters", "other": True, "type": "Creature"}, "text": "Whenever another creature enters, you gain 1 life."}])
    runner.step(0, "act", {"because": "set-up", "mutations": [{"op": "create_token", "token": {"name": "Bear", "types": "Creature — Bear"}}]})
    runner.step(0, "pass_priority")
    assert table.expected() == [(0, "triggers")] and len(table.view(0)["waiting_triggers"]) == 1
    # Another permanent's trigger, which the table did not know to offer: it goes on beside, and the waiting one still waits.
    beside = runner.step(0, "add_trigger", {"source": "@Impact Tremors", "text": "Whenever a creature you control enters, Impact Tremors deals 1 damage to each opponent."})
    assert "(Impact Tremors)" in beside["log"][0] and table.expected() == [(0, "triggers")] and len(table.view(0)["waiting_triggers"]) == 1
    assert table.events[-1]["args"]["pending"] is False                                              # said in the journal, so that a replay does not judge it again
    # Saying nothing, or naming the permanent that waits, still means the one that waits.
    runner.step(0, "add_trigger", {"source": "@Soul Warden"})
    assert table.expected() == [(0, "priority")] and [item["source"] for item in table.view(0)["stack"]] == ["Impact Tremors", "Soul Warden"] and replays(table)
    # A waiting trigger with no permanent of its own is still the one meant by a call that names the card its text names, or uses its words.
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "set-up", "mutations": [{"op": "create_token", "token": {"name": "Rhystic Study", "types": "Enchantment"}}]})
    for call in ({"source": "@Rhystic Study", "text": "draw unless they pay"}, {"text": "Rhystic Study trigger: you may draw a card"}, {}):
        table.queue_trigger(0, "Rhystic Study: Bob cast a spell, and you may draw a card unless Bob pays {1}.")
        runner.step(0, "pass_priority")
        assert table.expected() == [(0, "triggers")]
        runner.step(0, "add_trigger", call)
        assert table.expected() == [(0, "priority")] and not table.view(0)["waiting_triggers"]
        while table.expected() != [(0, "resolution")]:
            runner.step(table.expected()[0][0], "pass_priority")
        runner.step(0, "finish_resolution")


def test_a_mutation_that_names_several_objects_changes_each_of_them():
    """`counters` and seven more took the first of the handles in `objs` and said nothing of the rest."""
    def with_bears(mechanics: int | None = None) -> tuple[Table, object, list[str]]:
        table, runner = started()
        if mechanics is not None:
            table = Table(table.config["seats"], seed=5, first=0, mechanics=mechanics)
            for seat in range(3):
                table.act(seat, "keep")
        while table.game.turn.step != "main1":
            table.act(table.expected()[0][0], "pass_priority")
        table.act(0, "act", {"because": "set-up", "mutations": [{"op": "create_token", "count": 3, "token": {"name": "Bear", "types": "Creature — Bear", "power": "2", "toughness": "2"}}]})
        return table, runner, [c["handle"] for c in table.view(0)["battlefield"]]
    table, _, bears = with_bears()
    done = table.act(0, "act", {"because": "an anthem's counters", "mutations": [
        {"op": "counters", "objs": bears, "kind": "+1/+1", "delta": 1}, {"op": "annotate", "objs": bears[:2], "text": "gets +2/+2", "expires": "eot"},
        {"op": "damage", "objs": bears[1:], "amount": 1}, {"op": "phase", "objs": bears[2:]}, {"op": "set_controller", "objs": bears[:2], "controller": 1}]})
    shown = table.view(0)["battlefield"]
    assert [c["counters"] for c in shown] == [{"+1/+1": 1}] * 3 and [len(c.get("annotations", [])) for c in shown] == [1, 1, 0]
    assert [c.get("damage", 0) for c in shown] == [0, 1, 1] and [c["controller"] for c in shown] == [1, 1, 0] and shown[2]["phased_out"]
    assert sum("now has 1 +1/+1 counter(s)" in line for line in done["log"]) == 3 and replays(table)   # and each is said
    old, _, bears = with_bears(mechanics=12)                                                       # a journal of before replays as it was played
    old.act(0, "act", {"because": "x", "mutations": [{"op": "counters", "objs": bears, "kind": "+1/+1", "delta": 1}]})
    assert [c.get("counters") for c in old.view(0)["battlefield"]] == [{"+1/+1": 1}, None, None] and replays(old)


def test_counters_and_notes_are_shown_wherever_a_card_has_them():
    """A suspended card's time counters were in no view: counters and notes were shown for the battlefield alone."""
    table, runner = started()
    pass_until(table, runner, "main1")
    card = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "suspend 3", "mutations": [{"op": "move", "obj": f"@{card}", "to": "exile"}]})
    runner.step(0, "act", {"because": "suspend 3", "mutations": [{"op": "counters", "obj": f"@{card}", "kind": "time", "delta": 3},
                                                                {"op": "annotate", "obj": f"@{card}", "text": "suspended"}]})
    for viewer in (0, 1, None):
        exiled = table.view(viewer)["seats"][0]["exile"][0]
        assert exiled["counters"] == {"time": 3} and exiled["annotations"][0]["text"] == "suspended"
    held = spell_in_hand(table, 0)                                                                 # in a hand, only for those who know the card
    runner.step(0, "act", {"because": "x", "mutations": [{"op": "counters", "obj": f"@{held}", "kind": "charge", "delta": 1}]})
    assert next(c for c in table.view(0)["seats"][0]["hand"]["cards"] if c["name"] == held)["counters"] == {"charge": 1}
    assert "cards" not in table.view(1)["seats"][0]["hand"] and hand(table, 0)


def test_a_delayed_trigger_remembers_the_card_it_is_about():
    """Game 0104, event 1798: Nine-Lives Familiar's return was delayed with no card to its name, and the script written for
    it when the end step came ("move self to the battlefield") moved nothing."""
    def died(mechanics: int | None = None) -> tuple[Table, str]:
        table = Table(started()[0].config["seats"], seed=5, first=0, mechanics=mechanics)
        for seat in range(3):
            table.act(seat, "keep")
        while table.game.turn.step != "main1":
            table.act(table.expected()[0][0], "pass_priority")
        familiar = spell_in_hand(table, 0)
        handle = next(c["handle"] for c in table.view(0)["seats"][0]["hand"]["cards"] if c["name"] == familiar)
        table.act(0, "act", {"because": "it died", "mutations": [{"op": "move", "obj": handle, "to": "graveyard"}]})
        in_yard = table.view(0)["seats"][0]["graveyard"][0]["handle"]
        table.act(0, "act", {"because": "its dies trigger", "mutations": [{"op": "delay", "step": "end", "whose": "mine", "source": in_yard,
                                                                         "text": f"Return {familiar} to the battlefield with a revival counter."}]})
        for _ in range(40):
            seat, kind = table.expected()[0]
            if kind == "triggers":
                break
            table.act(seat, {"priority": "pass_priority"}.get(kind, kind))
        return table, familiar
    table, familiar = died()
    put = table.act(0, "add_trigger", {"script": [{"op": "move", "what": "self", "to": "battlefield"}, {"op": "counters", "on": "self", "kind": "revival", "delta": 1}]})
    assert f"({familiar})" in put["log"][0]                                                         # and the stack names it
    for seat in (0, 1, 2):
        table.act(seat, "pass_priority")
    back = next(c for c in table.view(0)["battlefield"] if c["name"] == familiar)
    assert back["counters"] == {"revival": 1} and replays(table)
    old, familiar = died(mechanics=12)                                                             # as it was: the script finds nothing, and its player resolves by hand
    old.act(0, "add_trigger", {"script": [{"op": "move", "what": "self", "to": "battlefield"}]})
    for seat in (0, 1, 2):
        old.act(seat, "pass_priority")
    assert old.expected() == [(0, "resolution")] and replays(old)


def _cast_with_a_trigger(mechanics: int | None = None):
    """Ann has cast a spell and passed, and a "whenever you cast" trigger of hers is found at the pass."""
    from fcsim.table import ScriptedRunner
    from test_table import seats
    table = Table(seats(), seed=5, first=0, mechanics=mechanics)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "set-up", "mutations": [{"op": "create_token", "token": {"name": "Chronicler", "types": "Creature — Human"}}]})
    table.apply_hooks([{"kind": "event_trigger", "source": "Chronicler", "on": {"event": "cast", "who": "you"}, "text": "Whenever you cast a spell, you gain 1 life."}])
    runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}"})
    runner.step(0, "pass_priority")
    assert table.expected() == [(0, "triggers")]
    return table, runner


def test_a_player_whose_pass_found_its_triggers_has_priority_again_once_one_is_on_the_stack():
    """Game 0211, event 972: a spell's "whenever you cast" triggers were found when its caster had passed, and the last of
    them, put on the stack with the caster asking to hold priority, handed priority to the next player; the trigger the
    caster meant to put on the stack beside them waited for a later turn of priority. What set them off happened before
    the pass, and they go on the stack before the caster would have received the priority it passed (rules 117.3c and
    603.3b): with one on the stack the caster has priority again, and where every one is declined the pass stands."""
    table, runner = _cast_with_a_trigger()
    assert table.game.control.detail == {"then": 1, "again": 0}
    runner.step(0, "add_trigger", {"pending": table.view(0)["waiting_triggers"][0]["handle"]})
    assert table.expected() == [(0, "priority")] and len(table.game.stack) == 2
    runner.step(0, "add_trigger", {"source": "@Chronicler", "text": "An ability the table does not list: draw a card."})     # beside it, before anyone else has priority
    assert table.expected() == [(0, "priority")] and len(table.game.stack) == 3 and replays(table)
    runner.step(0, "pass_priority")
    assert table.expected() == [(1, "priority")]
    # Declined, nothing is new on the stack, and the pass stands.
    table, runner = _cast_with_a_trigger()
    runner.step(0, "skip_trigger", {"pending": table.view(0)["waiting_triggers"][0]["handle"], "because": "a may"})
    assert table.expected() == [(1, "priority")] and len(table.game.stack) == 1 and replays(table)
    # A journal from before replays as it was played: priority went on to the next player.
    table, runner = _cast_with_a_trigger(mechanics=15)
    assert table.game.control.detail == {"then": 1}
    runner.step(0, "add_trigger", {"pending": table.view(0)["waiting_triggers"][0]["handle"]})
    assert table.expected() == [(1, "priority")] and replays(table)
