"""What a seat's mana comes to and what it pays for together, asked of the table instead of worked out by its callers."""

from __future__ import annotations

import time

from test_table import hand, pass_until, seats

from fcsim.cards.model import tapped_for
from fcsim.table import ScriptedRunner, Table, mana

COSTS = ["{U}", "{1}{U}", "{2}", "{U}{U}", "{3}{U}", "{R}", "{1}", "{2}{U}"]


def table_with(lands: int, told: dict) -> tuple[Table, list[str]]:
    """Ann in her first main phase with `lands` Islands in play and her spells costed by `told` (or COSTS, in hand order)."""
    facts: dict[str, dict] = {"Island": {"types": ["Land"], "produces": ["U"], "mana_amount": 1}, **told}
    table = Table(seats(), seed=5, first=0, card_lookup=lambda name: facts.get(name))
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    spells = [name for name in hand(table, 0) if "spell" in name]
    for name, cost in zip(spells, COSTS, strict=False):
        facts.setdefault(name, {"types": ["Sorcery"], "mana_cost": cost})
    islands = [i for i in table.game.seats[0].library if table.game.objects[i].name == "Island"][:lands]
    if islands:
        table.patch([{"op": "move", "obj": i, "to": "battlefield"} for i in islands], "set up")
    return table, spells


def test_the_ready_mana_and_the_sets_of_cards_it_pays_for_together():
    table, spells = table_with(3, {})
    assert len(spells) >= 3
    ready = table.mana_ready(0)
    assert [(s["colors"], s["amount"]) for s in ready] == [(["U"], 1)] * 3 and all(s["card"] for s in ready)
    names = {a["name"] for a in table.affordable(0)}
    together = table.payable_together(0)
    assert together and all(set(chosen) <= names for chosen in together)
    cost = lambda name: mana.parse_cost(table.card_lookup(name)["mana_cost"])
    for chosen in together:
        assert sum(cost(n)[0] + len(cost(n)[1]) for n in chosen) <= 3                     # it fits in three Islands
        paid = table.payments_together(0, chosen)                                      # a payment each, and no Island in two of them
        assert [a["name"] for a in paid] == chosen and len({handle for a in paid for handle in a["tap"]}) == sum(len(a["tap"]) for a in paid)
        for other in names - set(chosen):                                              # and nothing more could be added to it
            assert table.payments_together(0, [*chosen, other]) is None
    assert not any(set(a) < set(b) for a in together for b in together)
    table.act(0, "act", {"because": "a ritual", "mutations": [{"op": "mana", "add": "RR"}]})
    assert [s.get("floating") for s in table.mana_ready(0)][-2:] == ["R", "R"]


def only(sentence: str, kinds: list) -> dict:
    """Two mana, colorless or blue, that may be spent only as the sentence says: an ability as the card data gives one."""
    return {**tapped_for(["C", "U"], 2), "restricted": True, "restriction": sentence, "spells": kinds}


MYR_ONLY = [only("Spend this mana only to cast Myr spells or activate abilities of Myr.", [["Myr"]])]
LESSONS = [tapped_for(["U"]), only("Spend this mana only to cast Lesson spells.", [["Lesson"]])]


def with_a_rock(abilities: list[dict], lands: int = 1) -> tuple[Table, list[str], object]:
    table, spells = table_with(lands, {"Reservoir": {"types": ["Artifact"], "mana": abilities}})
    table.patch([{"op": "create_token", "controller": 0, "token": {"name": "Reservoir", "types": "Artifact"}}], "set up")
    rock = next(o for o in table.game.objects.values() if o.name == "Reservoir")
    rock.token = None                                                                    # a card, as far as the table can tell
    return table, spells, rock


def test_mana_with_a_restriction_counts_only_toward_what_it_is_known_to_pay_for_and_is_not_refused_as_payment():
    table, spells, rock = with_a_rock(MYR_ONLY)
    one, other, two = (next(n for n in spells if table.card_lookup(n)["mana_cost"] == cost) for cost in ("{U}", "{1}{U}", "{2}"))
    told = table.mana_ready(0)
    assert {a["name"] for a in table.affordable(0)} == {one}                                           # an Island and mana for Myr alone: only {U} is paid
    assert [(s["amount"], s.get("restricted", {}).get("amount")) for s in told] == [(1, None), (0, 2)] and told[1]["restricted"]["text"] == MYR_ONLY[0]["restriction"]
    assert len(mana.uses(table.game, 0, table.card_lookup)) == 1 and not mana.settle(table.game, mana.parse_cost("{2}"), [rock], [], table.card_lookup).short
    # The card data says which kinds of spell the mana is certain to cast, and the table matches them against a type line: no sentence is read.
    table.card_lookup(two)["type_line"], table.card_lookup(other)["type_line"] = "Artifact Creature — Myr", "Sorcery"
    assert mana.fits(MYR_ONLY[0], table.card_lookup(two)) and not mana.fits(MYR_ONLY[0], table.card_lookup(other)) and not mana.fits({**MYR_ONLY[0], "spells": []}, table.card_lookup(two))
    paid = next(a for a in table.affordable(0) if a["name"] == two)
    assert paid["tap"] == [table.handles[0].of("c", rock.id)] and {a["name"] for a in table.affordable(0)} == {one, two}   # the Island is kept for something else
    # Together: the Myr on the Reservoir and the one-drop on the Island; never the Reservoir toward a card it cannot be spent on.
    assert table.payable_together(0) == [[one, two]]


def test_a_source_with_some_mana_for_anything_is_counted_for_that_much():
    table, spells, rock = with_a_rock(LESSONS, lands=0)
    assert [(s["colors"], s["amount"], s["restricted"]["amount"]) for s in table.mana_ready(0)] == [(["U"], 1, 2)]
    one, two = (next(n for n in spells if table.card_lookup(n)["mana_cost"] == cost) for cost in ("{U}", "{1}{U}"))
    assert {one} <= {a["name"] for a in table.affordable(0)} and two not in {a["name"] for a in table.affordable(0)}
    table.card_lookup(two)["type_line"] = "Sorcery — Lesson"
    assert two in {a["name"] for a in table.affordable(0)}


def test_the_search_for_sets_is_bounded():
    facts = {f"Ann spell {i}": {"types": ["Sorcery"], "mana_cost": "{1}"} for i in range(28)}
    table, _ = table_with(12, facts)
    table.patch([{"op": "draw", "seat": 0, "count": 20}], "a full grip")
    began = time.perf_counter()
    together = table.payable_together(0)
    assert together and time.perf_counter() - began < 2


def test_a_card_whose_additional_cost_the_board_cannot_pay_is_not_called_castable():
    """Diabolic Intent ("As an additional cost to cast this spell, sacrifice a creature") was reported castable, in the pilot
    record and in the briefing, on turns its player controlled no creature."""
    table, spells = table_with(3, {})
    intent, pact, plain = (next(n for n in spells if table.card_lookup(n)["mana_cost"] == cost) for cost in ("{1}{U}", "{2}", "{U}"))
    table.card_lookup(intent)["additional_cost"] = {"text": "sacrifice a creature", "ways": [{"sacrifice": 1, "types": [["creature"]]}]}
    table.card_lookup(pact)["additional_cost"] = {"text": "exile a creature card from your graveyard", "ways": [{"unknown": True}]}
    by_name = lambda: {a["name"]: a for a in table.affordable(0)}
    assert intent not in by_name() and plain in by_name() and not any(intent in chosen for chosen in table.payable_together(0))
    assert by_name()[pact]["also"] == "exile a creature card from your graveyard" and by_name()[pact]["unchecked"]      # by its mana alone
    table.patch([{"op": "create_token", "controller": 1, "token": {"name": "Bear", "types": "Creature — Bear"}}], "another player's creature")
    assert intent not in by_name()
    table.patch([{"op": "create_token", "controller": 0, "token": {"name": "Bear", "types": "Creature — Bear"}}], "one of its own")
    assert by_name()[intent]["also"] == "sacrifice a creature" and "unchecked" not in by_name()[intent] and any(intent in chosen for chosen in table.payable_together(0))
    # A card to discard is another card in hand; life is paid from the life there is; and of two ways, one is enough.
    lookup = table.card_lookup(intent)
    lookup["additional_cost"] = {"text": "discard two cards", "ways": [{"discard": 2, "types": []}]}
    assert intent in by_name()
    lookup["additional_cost"]["ways"] = [{"discard": len(table.game.seats[0].hand), "types": []}]                      # every card in hand, itself included
    assert intent not in by_name()
    lookup["additional_cost"]["ways"] = [{"life": 41}]
    assert intent not in by_name()
    lookup["additional_cost"]["ways"] = [{"life": 41}, {"sacrifice": 1, "types": [["creature"]]}]
    assert intent in by_name()
    lookup["additional_cost"]["ways"] = [{"life": 41}, {"unknown": True}]
    assert by_name()[intent]["unchecked"]
