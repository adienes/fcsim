"""Casting spells and playing lands: from where, when, and what the record keeps of it."""

from __future__ import annotations

from fcsim.table import ScriptedRunner, Table
from test_table import hand, pass_until, seats, spell_in_hand, started


def test_the_record_keeps_what_was_declared_when_a_spell_was_cast():
    logs = []
    for x in (1, 5):
        table, runner = started()
        pass_until(table, runner, "main1")
        runner.step(0, "cast", {"card": f"@{spell_in_hand(table, 0)}", "x": x, "modes": ["second"], "targets": [{"seat": 1}],
                                "text": "X damage divided as I choose"})
        logs.append(" ".join(table.events[-1]["public"]))
    assert logs[0] != logs[1] and "[X=5; modes: second; announced: \"X damage divided as I choose\"]" in logs[1]


def test_a_land_is_played_only_in_ones_own_main_phase_but_an_old_journal_still_replays():
    table, runner = started()
    assert table.game.turn.step == "upkeep"
    land = next(c["handle"] for c in table.view(0)["seats"][0]["hand"]["cards"] if c["name"] == "Island")
    refused = table.act(0, "play_land", {"card": land})
    assert refused["error"]["code"] == "not_now" and 'pass priority until "main1"' in refused["error"]["message"]
    # A journal written before the table checked this holds such a play, and must still rebuild its game.
    table._replaying = True
    assert "error" not in table.act(0, "play_land", {"card": land})
    table._replaying = False
    assert table.events[-1]["lints"] == ["A land is normally played in your own main phase with an empty stack."]
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_casting_from_an_unusual_zone_needs_the_player_to_say_what_allows_it():
    table, runner = started()
    pass_until(table, runner, "main1")
    spell = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "move", "obj": f"@{spell}", "to": "exile"}]})
    refused = table.act(0, "cast", {"card": table.view(0)["seats"][0]["exile"][0]["handle"]})
    assert refused["error"]["code"] == "say_why" and "Ann's exile" in refused["error"]["message"]      # a slip of a handle changes nothing
    assert "error" not in table.act(0, "cast", {"card": table.view(0)["seats"][0]["exile"][0]["handle"], "because": "Exiled with Prosper: I may play it."})
    assert "(allowed by: Exiled with Prosper: I may play it.)" in table.events[-1]["public"][0]
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_a_card_that_is_not_an_instant_needs_a_reason_to_be_cast_off_its_timing():
    kinds: dict[str, dict] = {}
    table = Table(seats(), seed=5, first=0, card_lookup=lambda name: kinds.get(name))
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    creature, instant, flash = [name for name in hand(table, 0) if "spell" in name][:3]
    kinds.update({creature: {"types": ["Creature"], "keywords": []}, instant: {"types": ["Instant"], "keywords": []},
                  flash: {"types": ["Creature"], "keywords": ["Flash"]}})
    pass_until(table, runner, "begin_combat", seat=0)

    def cast(name: str, **more) -> dict:
        return table.act(0, "cast", {"card": next(c["handle"] for c in table.view(0)["seats"][0]["hand"]["cards"] if c["name"] == name), **more})
    refused = cast(creature)
    assert refused["error"]["code"] == "say_why" and "begin_combat step of Ann's turn" in refused["error"]["message"]
    assert "error" not in cast(instant) and "error" not in cast(flash)             # an instant; a creature with flash, even with a spell on the stack
    assert "error" not in cast(creature, because="Vedalken Orrery gives my spells flash.")
    assert "(allowed by: Vedalken Orrery gives my spells flash.)" in table.events[-1]["public"][0]


def test_a_land_can_be_played_from_exile_when_the_player_names_what_allows_it():
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "test: exile the top card, you may play it", "mutations": [{"op": "move", "obj": "@Island", "to": "exile"}]})
    exiled = table.view(0)["seats"][0]["exile"][0]["handle"]
    assert table.act(0, "play_land", {"card": exiled})["error"]["code"] == "say_why"
    assert "error" not in table.act(0, "play_land", {"card": exiled, "because": "Exiled with Prosper: I may play it this turn."})
    assert table.events[-1]["public"][0] == "Ann plays Island from Ann's exile (allowed by: Exiled with Prosper: I may play it this turn.)."
    assert table.view(0)["turn"]["land_plays"] == 1


def test_a_spell_cast_while_another_resolves_waits_on_the_stack_and_no_card_is_moved_there_by_hand():
    """Goliath Daydreamer had Fire Lord Zuko's pilot cast Hex Magic from exile during its trigger. The table allowed no
    cast then, so the card was moved to the stack by hand, with no spell to go with it, and was in no zone at all."""
    table, runner = started()
    pass_until(table, runner, "main1")
    first, second = [name for name in hand(table, 0) if "spell" in name][:2]
    runner.step(0, "cast", {"card": f"@{first}"})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.expected() == [(0, "resolution")]
    runner.step(0, "resolve", {"because": "test", "mutations": [{"op": "move", "obj": f"@{second}", "to": "stack"}]}, error="cast_it")
    runner.step(0, "cast", {"card": f"@{second}"}, error="say_why")
    runner.step(0, "cast", {"card": f"@{second}", "because": f"{first}: cast a spell from your hand without paying its mana cost",
                            "payment": {"note": "without paying its mana cost"}})
    assert table.expected() == [(0, "resolution")] and [i.source_name for i in table.game.stack] == [second]   # still resolving the first
    runner.step(0, "finish_resolution")
    assert table.expected() == [(0, "priority")] and [i.source_name for i in table.game.stack] == [second]
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert table.expected() == [(0, "resolution")] and table.game.resolution["item"].source_name == second
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_a_copy_of_a_card_is_cast_and_the_card_stays_where_it_was():
    """Game 5778: Mizzix's Mastery and Surge to Victory each have their player cast a copy of an exiled card. With no way
    to say so, the cards themselves were cast, went to the graveyard as they resolved, and Surge to Victory exiled one
    from there."""
    kinds: dict[str, dict] = {}
    table = Table(seats(), seed=5, first=0, card_lookup=lambda name: kinds.get(name))
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    sorcery, creature = [name for name in hand(table, 0) if "spell" in name][:2]
    kinds.update({sorcery: {"types": ["Sorcery"], "keywords": []}, creature: {"types": ["Creature"], "keywords": []}})
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "test: exiled by Surge to Victory", "mutations": [
        {"op": "move", "obj": f"@{sorcery}", "to": "exile"}, {"op": "move", "obj": f"@{creature}", "to": "exile"}]})
    exiled = {c["name"]: c["handle"] for c in table.view(0)["seats"][0]["exile"]}
    runner.step(0, "cast", {"card": exiled[sorcery], "copy": True}, error="say_why")
    runner.step(0, "cast", {"card": exiled[creature], "copy": True, "because": "Surge to Victory"}, error="bad_copy")
    runner.step(0, "cast", {"card": exiled[sorcery], "copy": True, "because": "Surge to Victory: cast a copy of the exiled card",
                            "payment": {"note": "without paying its mana cost"}})
    assert "casts a copy of" in table.events[-1]["public"][0]
    assert [i.source_name for i in table.game.stack] == [sorcery] and table.game.stack[0].obj is None
    assert [c["name"] for c in table.view(0)["seats"][0]["exile"]] == [sorcery, creature]   # the card never left exile
    assert table.game.facts[-1]["event"] == "cast" and table.game.facts[-1]["copy"] and table.game.facts[-1]["id"] is None
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "finish_resolution")
    assert not table.game.stack and sorcery in [c["name"] for c in table.view(0)["seats"][0]["exile"]]
    assert sorcery not in [table.game.objects[i].name for i in table.game.seats[0].graveyard]
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()


def test_an_aura_is_attached_to_a_card_and_a_player_given_instead_is_refused():
    """Game 9705: Trespasser's Curse resolved "attached to" {"seat": 2}. The table kept the seat as the Aura's host, and
    every call after that, a look at the game included, failed with an internal error."""
    table, runner = started()
    pass_until(table, runner, "main1")
    spell = spell_in_hand(table, 0)
    runner.step(0, "cast", {"card": f"@{spell}"})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    refused = table.act(0, "finish_resolution", {"enters": {"attached_to": {"seat": 2}}})
    assert refused["error"]["code"] == "bad_arguments" and "annotate the Aura" in refused["error"]["message"]
    assert "error" not in table.act(0, "finish_resolution", {"enters": {}})
    assert "error" not in table.act(0, "get_view", {})
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()
