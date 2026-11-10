"""The suspend tick is the table's (F38, rules version 15): rule 702.62a depends on no card's text.

In game 0023 a suspended Ancestral Vision's upkeep trigger was missed four upkeeps of four, and the pilot suite's
scenario for it was failed in both of its runs (it is now `the-tick-is-the-tables`: the tick is not to be made twice)."""

from __future__ import annotations

from fcsim.table import ScriptedRunner, Table
from test_table_fixes import replays
from test_table_payment import facts, position

CARDS = {
    "Profane Tutor": facts("Profane Tutor", "Suspend 2—{1}{B} (Rather than cast this card from your hand, pay {1}{B} and exile it with two time counters on it. At the beginning of "
                           "your upkeep, remove a time counter. When the last is removed, you may cast it without paying its mana cost.)\nSearch your library for a card, put that "
                           "card into your hand, then shuffle.", type_line="Sorcery", keywords=["Suspend"]),
    "Opt": facts("Opt", "Scry 1.\nDraw a card.", type_line="Instant", cost="{U}"),
}
STEP = {"priority": "pass_priority", "declare_attackers": "declare_attackers", "combat_damage": "combat_damage", "discard": "finish_step"}


def suspended(card: str, counters: int, *, mechanics: int | None = None, seat: int = 0) -> tuple[Table, ScriptedRunner]:
    """Ann in her first main phase with `card` in exile and that many time counters on it."""
    table, runner = position([card], [], mechanics=mechanics, cards=CARDS)
    runner.step(0, "act", {"because": "suspended", "mutations": [{"op": "move", "obj": f"@{card}", "to": "exile"}]})
    runner.step(0, "act", {"because": "suspended", "mutations": [{"op": "counters", "obj": f"@{card}", "kind": "time", "set": counters}]})
    return table, runner


def to_upkeep(table: Table, runner: ScriptedRunner, seat: int) -> list[str]:
    """Everyone passes until the upkeep of `seat`'s next turn begins; what the table said as it began."""
    turn = table.game.turn.number
    while not (table.game.turn.number > turn and table.game.turn.active == seat and table.game.turn.step == "upkeep"):
        holder, kind = table.expected()[0]
        said = runner.step(holder, STEP[kind])["log"]
    return said


def time(table: Table, card: str) -> int:
    return next(c.get("counters", {}).get("time", 0) for c in table.view(0)["seats"][0]["exile"] if c.get("name") == card)


def everyone_passes(table: Table, runner: ScriptedRunner) -> list[str]:
    said = []
    while table.game.stack and table.expected()[0][1] == "priority":
        said += runner.step(table.expected()[0][0], "pass_priority")["log"]
    return said


def test_a_suspended_card_loses_a_time_counter_in_its_owners_upkeep_by_the_tables_own_trigger():
    table, runner = suspended("Profane Tutor", 2)
    to_upkeep(table, runner, 1)
    assert time(table, "Profane Tutor") == 2 and not table.game.stack                               # another player's upkeep is not its owner's
    said = to_upkeep(table, runner, 0)
    assert "The table puts Ann's trigger on the stack: Suspend (rule 702.62a): remove a time counter from Profane Tutor, which has 2. (because their upkeep began)" in said
    assert [(item["source"], item.get("resolves_by_script")) for item in table.view(0)["stack"]] == [("Profane Tutor", True)] and table.expected() == [(0, "priority")]
    resolved = everyone_passes(table, runner)
    assert "Profane Tutor (Ann) resolves by script: Profane Tutor now has 1 time counter(s)." in resolved
    assert time(table, "Profane Tutor") == 1 and not table.view(0)["waiting_triggers"] and replays(table)
    old, runner = suspended("Profane Tutor", 2, mechanics=14)                                       # a game of before: the tick was its player's to remember
    to_upkeep(old, runner, 0)
    assert time(old, "Profane Tutor") == 2 and not old.game.stack and replays(old)


def test_the_cast_when_the_last_counter_comes_off_waits_for_its_owner_with_what_to_do():
    table, runner = suspended("Profane Tutor", 1)
    to_upkeep(table, runner, 0)
    everyone_passes(table, runner)
    assert time(table, "Profane Tutor") == 0 and table.expected() == [(0, "triggers")]
    waiting = table.view(0)["waiting_triggers"]
    assert len(waiting) == 1 and waiting[0]["text"].startswith("Suspend (rule 702.62a): the last time counter came off Profane Tutor. You may cast it now without paying its mana cost")
    assert "call `cast` for the card with \"because\": \"suspend\"" in waiting[0]["text"] and "decline the trigger" in waiting[0]["text"]
    runner.step(0, "add_trigger", {"pending": waiting[0]["handle"]})
    while table.expected()[0][1] == "priority":
        runner.step(table.expected()[0][0], "pass_priority")
    assert table.expected() == [(0, "resolution")]
    cast = runner.step(0, "cast", {"card": "@Profane Tutor", "because": "suspend", "payment": {"note": "suspend: its mana cost is not paid"}})
    assert "Ann casts Profane Tutor from Ann's exile" in cast["log"][0] and "lints" not in cast
    runner.step(0, "finish_resolution")
    assert [item["source"] for item in table.view(0)["stack"]] == ["Profane Tutor"] and replays(table)


def test_a_counter_taken_off_by_hand_is_seen_too_and_the_trigger_may_be_declined():
    table, runner = suspended("Profane Tutor", 1)
    runner.step(0, "act", {"because": "an effect removes a time counter", "mutations": [{"op": "counters", "obj": "@Profane Tutor", "kind": "time", "delta": -1}]})
    runner.step(0, "pass_priority")
    waiting = table.view(0)["waiting_triggers"]
    assert table.expected() == [(0, "triggers")] and "the last time counter came off Profane Tutor" in waiting[0]["text"]
    runner.step(0, "skip_trigger", {"pending": waiting[0]["handle"], "because": "not now"})
    assert not table.view(0)["waiting_triggers"] and [c["name"] for c in table.view(0)["seats"][0]["exile"]] == ["Profane Tutor"]


def test_a_card_in_exile_with_time_counters_that_is_not_known_to_have_suspend_is_its_owners_to_tick():
    """An effect may have given it suspend ("it gains suspend"), which no card data shows: the table offers, and does nothing itself."""
    table, runner = suspended("Opt", 3)
    to_upkeep(table, runner, 0)
    waiting = table.view(0)["waiting_triggers"]
    assert table.expected() == [(0, "triggers")] and not table.game.stack and time(table, "Opt") == 3
    assert waiting[0]["text"].startswith("Opt is in exile with 3 time counter(s), and the table does not know it to have suspend.")
    runner.step(0, "skip_trigger", {"pending": waiting[0]["handle"], "because": "it has no suspend"})
    assert time(table, "Opt") == 3 and replays(table)


def test_the_tick_is_its_owners_to_resolve_while_an_effect_the_table_cannot_apply_speaks_of_counters():
    table, runner = suspended("Profane Tutor", 2)
    table.patch([{"op": "create_token", "controller": 1, "token": {"name": "Clockwork", "types": "Artifact"}}], "a permanent")
    table.apply_hooks([{"kind": "static", "source": "Clockwork", "text": "If a time counter would be removed from a card, remove two instead."}])
    to_upkeep(table, runner, 0)
    said = everyone_passes(table, runner)
    assert any("The table does not resolve Profane Tutor (Ann) by itself" in line for line in said) and table.expected() == [(0, "resolution")] and time(table, "Profane Tutor") == 2


def test_an_additional_upkeep_step_ticks_again():
    table, runner = suspended("Profane Tutor", 3)
    to_upkeep(table, runner, 0)
    everyone_passes(table, runner)
    runner.step(0, "act", {"because": "an additional upkeep step", "mutations": [{"op": "extra_step", "step": "upkeep"}]})
    while not table.game.stack:
        runner.step(table.expected()[0][0], "pass_priority")
    everyone_passes(table, runner)
    assert time(table, "Profane Tutor") == 1 and table.game.turn.step == "upkeep" and replays(table)
