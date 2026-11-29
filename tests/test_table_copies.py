"""A permanent that enters as a copy of another, and a permanent spell whose resolution is finished by hand."""

from __future__ import annotations

from fcsim.play.gamedir import table_lookup
from fcsim.table import ScriptedRunner, Table, told
from test_table import pass_until
from test_table_fixes import replays


def at_main(database, mechanics: int | None = None) -> tuple[Table, ScriptedRunner]:
    """Ann's first main phase, with Spark Double and Herald's Horn in her hand and Seven Dwarves on her battlefield."""
    library = ["Island"] * 30 + ["Spark Double", "Herald's Horn", "Seven Dwarves"]
    table = Table([{"name": name, "commanders": [], "library": library} for name in ("Ann", "Bob", "Cat")], seed=5, first=0,
                  mechanics=mechanics, card_lookup=table_lookup(database))
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    ann = table.game.seats[0]
    find = {table.game.objects[i].name: i for i in ann.library + ann.hand}
    table.patch([{"op": "move", "obj": find["Spark Double"], "to": "hand"}, {"op": "move", "obj": find["Herald's Horn"], "to": "hand"},
                 {"op": "move", "obj": find["Seven Dwarves"], "to": "battlefield"}], "the test's cards")
    return table, runner


def resolve_by_hand(table: Table, runner: ScriptedRunner, name: str, **finish) -> None:
    runner.step(0, "cast", {"card": f"@{name}", "payment": {"note": "a test"}})
    for seat in range(3):
        runner.step(seat, "pass_priority")
    runner.step(0, "finish_resolution", finish)


def on_battlefield(table: Table, name: str):
    return next((table.game.objects[i] for i in table.game.battlefield if table.game.objects[i].name == name), None)


def test_a_permanent_that_enters_as_a_copy_is_what_it_copies_until_it_leaves(database):
    """Glasspool Mimic entered as a copy of Harmonic Prodigy, its player said so, and the table buried it as a 0/0."""
    table, runner = at_main(database)
    dwarves = next(c["handle"] for c in table.view(0)["battlefield"] if c.get("name") == "Seven Dwarves")
    resolve_by_hand(table, runner, "Spark Double", card_to="battlefield", enters={"copy_of": dwarves, "counters": {"+1/+1": 1}})
    double = on_battlefield(table, "Spark Double")
    facts = told.known(double, table.card_lookup)
    assert double is not None and (facts["power"], facts["toughness"]) == ("2", "2") and double.type_line == "Creature — Dwarf"
    assert any("A copy of Seven Dwarves" in a["text"] for a in double.annotations)
    table.patch([{"op": "move", "obj": double.id, "to": "hand"}], "bounced")
    back = next(table.game.objects[i] for i in table.game.seats[0].hand if table.game.objects[i].name == "Spark Double")
    assert back.copying is None and back.type_line == "Creature — Illusion" and replays(table)
    old, runner = at_main(database, mechanics=26)                          # a journal of before replays as it was played
    dwarves = next(c["handle"] for c in old.view(0)["battlefield"] if c.get("name") == "Seven Dwarves")
    resolve_by_hand(old, runner, "Spark Double", card_to="battlefield", enters={"copy_of": dwarves})
    assert on_battlefield(old, "Spark Double") is None and replays(old)


def test_a_permanent_spell_finished_with_nowhere_named_enters_the_battlefield(database):
    """Roaming Throne was resolved by hand, its resolution finished with no `card_to`, and it went to the graveyard."""
    table, runner = at_main(database)
    resolve_by_hand(table, runner, "Herald's Horn")
    assert on_battlefield(table, "Herald's Horn") is not None and replays(table)
    old, runner = at_main(database, mechanics=26)
    resolve_by_hand(old, runner, "Herald's Horn")
    assert on_battlefield(old, "Herald's Horn") is None and replays(old)   # a journal of before replays as it was played
