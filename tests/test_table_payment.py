"""A payment: what the table offers and makes by itself, and what the mana abilities used in one cost beside the tap.

The cards are read from their text by the card data's own reader, so each test runs from oracle text to the table."""

from __future__ import annotations

import pytest

from fcsim.cards.model import Card
from fcsim.table import ScriptedRunner, Table, mana
from fcsim.table.told import PREDEFINED
from test_table import pass_until
from test_table_fixes import replays


def facts(name: str, text: str = "", *, type_line: str = "Artifact", cost: str = "", produced: str = "", **more) -> dict:
    return Card.from_scryfall({"oracle_id": name, "name": name, "oracle_text": text, "type_line": type_line, "mana_cost": cost,
                               "produced_mana": list(produced), **more}).table_facts()


CARDS = {
    **{name: facts(name, f"({{T}}: Add {{{color}}}.)", type_line=f"Basic Land — {name}", produced=color)
       for name, color in (("Forest", "G"), ("Plains", "W"), ("Island", "U"), ("Swamp", "B"), ("Mountain", "R"))},
    "Centaur Courser": facts("Centaur Courser", type_line="Creature — Centaur Warrior", cost="{2}{G}"),
    "Grizzly Bears": facts("Grizzly Bears", type_line="Creature — Bear", cost="{1}{G}"),
    "Sink into Stupor": facts("Sink into Stupor", type_line="Instant", cost="{1}{U}{U}"),
    "Snap": facts("Snap", type_line="Instant", cost="{1}{U}"),
    "Opt": facts("Opt", type_line="Instant", cost="{U}"),
    "Dig Through Time": facts("Dig Through Time", "Delve", type_line="Instant", cost="{6}{U}{U}", keywords=["Delve"]),
    "Made-up Rite": facts("Made-up Rite", "As an additional cost to cast this spell, exile a creature card from your graveyard.\nDraw a card.", type_line="Sorcery", cost="{B}"),
    "Profane Tutor": facts("Profane Tutor", "Suspend 2—{1}{B}\nSearch your library for a card, put that card into your hand, then shuffle.", type_line="Sorcery"),
    "Blue Sun's Zenith": facts("Blue Sun's Zenith", "Target player draws X cards. Shuffle Blue Sun's Zenith into its owner's library.", type_line="Instant", cost="{X}{U}{U}{U}"),
    "Llanowar Elves": facts("Llanowar Elves", "{T}: Add {G}.", type_line="Creature — Elf Druid", cost="{G}", produced="G") | {"power": "1", "toughness": "1"},
    "Ornithopter": facts("Ornithopter", type_line="Artifact Creature — Thopter", cost="{0}"),
    "Talisman of Creativity": facts("Talisman of Creativity", "{T}: Add {C}.\n{T}: Add {U} or {R}. This artifact deals 1 damage to you.", cost="{2}", produced="CUR"),
    "Talisman of Indulgence": facts("Talisman of Indulgence", "{T}: Add {C}.\n{T}: Add {B} or {R}. This artifact deals 1 damage to you.", cost="{2}", produced="CBR"),
    "Sunken Hollow": facts("Sunken Hollow", "({T}: Add {U} or {B}.)\nThis land enters tapped unless you control two or more basic lands.", type_line="Land — Island Swamp", produced="UB"),
    "Mana Confluence": facts("Mana Confluence", "{T}, Pay 1 life: Add one mana of any color.", type_line="Land", produced="WUBRG"),
    "Lotus Petal": facts("Lotus Petal", "{T}, Sacrifice this artifact: Add one mana of any color.", cost="{0}", produced="WUBRG"),
    "Cabal Coffers": facts("Cabal Coffers", "{2}, {T}: Add {B} for each Swamp you control.", type_line="Land", produced="B"),
    "Springleaf Drum": facts("Springleaf Drum", "{T}, Tap an untapped creature you control: Add one mana of any color.", cost="{1}", produced="WUBRG"),
    "The Great Henge": facts("The Great Henge", "{T}: Add {G}{G}. You gain 2 life.", type_line="Legendary Artifact", cost="{7}{G}{G}", produced="G"),
    "Izzet Signet": facts("Izzet Signet", "{1}, {T}: Add {U}{R}.", cost="{2}", produced="UR"),
    "Simic Growth Chamber": facts("Simic Growth Chamber", "{T}: Add {G}{U}.", type_line="Land", produced="GU"),
    "Rest in Peace": facts("Rest in Peace", type_line="Enchantment", cost="{1}{W}"),
    "Diabolic Intent": facts("Diabolic Intent", "As an additional cost to cast this spell, sacrifice a creature.\nSearch your library for a card, put that card into your "
                             "hand, then shuffle.", type_line="Sorcery", cost="{1}{B}"),
    "Tormenting Voice": facts("Tormenting Voice", "As an additional cost to cast this spell, discard a card.\nDraw two cards.", type_line="Sorcery", cost="{1}{R}"),
    "Toxic Deluge": facts("Toxic Deluge", "As an additional cost to cast this spell, pay X life.\nAll creatures get -X/-X until end of turn.", type_line="Sorcery", cost="{2}{B}"),
    "Path of Ancestry": facts("Path of Ancestry", "This land enters tapped.\n{T}: Add one mana of any color in your commander's color identity. When that mana is spent to cast a "
                              "creature spell that shares a creature type with your commander, scry 1.", type_line="Land", produced="WUBRG"),
}
TREASURE = {"name": "Treasure", "types": "Artifact — Treasure"}


def position(hand: list[str], battlefield: list[str], *, mechanics: int | None = None, treasures: int = 0, cards: dict | None = None) -> tuple[Table, ScriptedRunner]:
    """Ann in her first main phase holding exactly `hand`, with `battlefield` untapped and that many Treasure tokens in play."""
    filler, known = [f"Filler {n}" for n in range(30)], {**CARDS, **(cards or {})}
    table = Table([{"name": "Ann", "commanders": [], "library": [*hand, *battlefield, *filler]}, {"name": "Bob", "commanders": [], "library": filler},
                   {"name": "Cat", "commanders": [], "library": filler}], seed=5, first=0, mechanics=mechanics, card_lookup=known.get)
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    mine, moves = [o for o in table.game.objects.values() if o.owner == 0], []
    for zone, names in (("battlefield", battlefield), ("hand", hand)):
        for name in names:
            moves.append({"op": "move", "obj": next(o.id for o in mine if o.name == name and o.id not in [m["obj"] for m in moves]), "to": zone,
                          **({"enters": {"tapped": False}} if zone == "battlefield" else {})})
    kept = [m["obj"] for m in moves]
    table.patch([{"op": "move", "obj": i, "to": "library", "position": "bottom"} for i in table.game.seats[0].hand if i not in kept] + moves
                + ([{"op": "create_token", "controller": 0, "token": TREASURE, "count": treasures}] if treasures else []), "the position")
    return table, runner


def cast(table: Table, runner: ScriptedRunner, card: str, payment) -> dict:
    """Ann casts a permanent and everyone lets it resolve."""
    result = runner.step(0, "cast", {"card": card, "payment": payment, "resolves": "auto_permanent"})
    while table.game.stack:
        runner.step(table.expected()[0][0], "pass_priority")
    return result


def names(table: Table, handles: list[str]) -> list[str]:
    return sorted(table.game.objects[table.handles[0].resolve("c", handle)].name for handle in handles)


def in_play(table: Table) -> list[str]:
    return sorted(c["name"] for c in table.view(0)["battlefield"])


def tapped(table: Table) -> list[str]:
    return sorted(c["name"] for c in table.view(0)["battlefield"] if c["tapped"])


def delve_position(*battlefield: str, mechanics: int | None = None):
    table, runner = position(["Dig Through Time", "Opt"], list(battlefield), mechanics=mechanics)
    mine = [f"Filler {n}" for n in range(7)]
    buried = [obj for obj in table.game.objects.values() if (obj.name in mine and obj.owner == 0) or (obj.name == "Filler 9" and obj.owner == 1)]
    table.patch([{"op": "move", "obj": o.id, "to": "graveyard"} for o in buried], "graveyards before the cast")
    return table, runner, mine


def test_delve_exiles_the_chosen_cards_as_a_cast_cost_and_preserves_the_rest():
    from fcsim.play.briefing import _payable

    table, runner, mine = delve_position("Island", "Island", "Forest")
    dig = next(c for c in table.payability(0) if c["name"] == "Dig Through Time")
    assert (dig["can"], dig["delve"], dig["needs"]) == ("payable", 5, 3)
    assert any("at least 5 graveyard cards in payment.delve" in line for line in _payable(table, 0))
    before = table.game.to_dict()
    note_only = {"tap": ["@Island", "@Island#2", "Forest"], "note": "Delve exiles five cards from my graveyard"}
    result = runner.step(0, "cast", {"card": "Dig Through Time", "payment": note_only}, error="cannot_pay")
    assert "payment.delve" in result["error"]["message"] and table.game.to_dict() == before
    result = runner.step(0, "cast", {"card": "Dig Through Time", "payment": {"auto": True, "delve": mine[:5]}})
    exiles = [f for f in table.events[-1]["facts"] if f.get("to") == "exile"]
    assert [f["name"] for f in exiles] == mine[:5]
    assert all(f["from"] == "graveyard" and f["cause"]["item"] == table.game.stack[-1].id and f["cause"]["kind"] == "cost" for f in exiles)
    assert {table.game.objects[i].name for i in table.game.seats[0].graveyard} == set(mine[5:])
    assert tapped(table) == ["Forest", "Island", "Island"] and not result.get("lints") and replays(table)


def test_invalid_delve_leaves_graveyards_mana_and_the_stack_unchanged():
    table, runner, mine = delve_position("Island", "Forest")
    assert not table.delve_options(0)  # enough graveyard cards and enough lands, but only one blue
    before, events = table.game.to_dict(), len(table.events)
    for spell, chosen in [("Opt", mine[:1]), ("Dig Through Time", ["Filler 9"]), ("Dig Through Time", ["Forest"]),
                          ("Dig Through Time", mine[:1] * 2), ("Dig Through Time", mine), ("Dig Through Time", mine[:6])]:
        runner.step(0, "cast", {"card": spell, "payment": {"auto": True, "delve": chosen}}, error="cannot_pay")
    runner.step(0, "cast", {"card": "Dig Through Time", "payment": {"delve": mine[:6]}}, error="cannot_pay")
    runner.step(0, "cast", {"card": "Dig Through Time", "payment": {"tap": ["Forest"], "delve": mine[:6]}}, error="cannot_pay")
    assert table.game.to_dict() == before and len(table.events) == events


def test_delve_and_a_separately_declared_cost_reduction_share_one_cast():
    table, runner, mine = delve_position("Island", "Island", "Goblin Electromancer")
    payment = {"tap": ["@Island", "@Island#2"], "delve": mine[:5]}
    runner.step(0, "cast", {"card": "Dig Through Time", "payment": payment}, error="cannot_pay")
    # The cost reduction, as in game 6833, is the auditor's to verify. Exiling the five cards is the table's.
    runner.step(0, "cast", {"card": "Dig Through Time", "payment": {**payment, "note": "Goblin Electromancer reduces the cost by one."}})
    assert [table.game.objects[i].name for i in table.game.seats[0].exile] == mine[:5]
    assert replays(table)


def test_old_delve_note_replays_and_upgrade_applies_only_to_future_casts():
    table, runner, mine = delve_position("Island", "Island", mechanics=17)
    args = {"card": "Dig Through Time", "payment": {"tap": ["@Island", "@Island#2"], "note": "Delve six cards."}}
    assert not table.delve_options(0)
    runner.step(0, "cast", args)
    table.upgrade()
    assert len(table.game.seats[0].graveyard) == len(mine) and not table.game.seats[0].exile and replays(table)


def test_a_payment_offered_for_one_card_leaves_the_other_its_color():
    """The pilot suite's `spend-the-mana`: Forest, Forest, Forest, Plains, Plains, with Centaur Courser {2}{G} and Grizzly
    Bears {1}{G} in hand. The table offered three Forests for the Courser and called the two payable together; the pilot
    took the offer, and the Bears could then only be paid for with two Plains."""
    table, runner = position(["Centaur Courser", "Grizzly Bears"], ["Forest", "Forest", "Forest", "Plains", "Plains"])
    offered = {a["name"]: a for a in table.affordable(0)}
    assert names(table, offered["Centaur Courser"]["tap"]) == ["Forest", "Plains", "Plains"]        # generic is paid with what the Bears do not want
    assert names(table, offered["Grizzly Bears"]["tap"]) == ["Forest", "Plains"]
    assert table.payable_together(0) == [["Centaur Courser", "Grizzly Bears"]]
    both = table.payments_together(0, ["Centaur Courser", "Grizzly Bears"])
    assert [a["name"] for a in both] == ["Centaur Courser", "Grizzly Bears"] and not set(both[0]["tap"]) & set(both[1]["tap"])
    assert table.payments_together(0, ["Grizzly Bears", "Centaur Courser", "Grizzly Bears"]) is None and table.affordable(0) == list(offered.values())   # the same answer each time
    cast(table, runner, offered["Centaur Courser"]["card"], {"tap": offered["Centaur Courser"]["tap"]})
    after = {a["name"]: a for a in table.affordable(0)}                                                # the offer taken as it stood, the Bears are still paid for
    assert names(table, after["Grizzly Bears"]["tap"]) == ["Forest", "Forest"]
    cast(table, runner, after["Grizzly Bears"]["card"], {"tap": after["Grizzly Bears"]["tap"]})
    assert len(tapped(table)) == 5


def test_payments_for_cards_together_can_be_made_one_after_another():
    table, runner = position(["Centaur Courser", "Grizzly Bears"], ["Forest", "Forest", "Forest", "Plains", "Plains"])
    for payment in table.payments_together(0, ["Grizzly Bears", "Centaur Courser"]):
        cast(table, runner, payment["card"], {"tap": payment["tap"]})
    assert len(tapped(table)) == 5 and replays(table)


def test_the_table_makes_a_payment_itself_and_the_journal_holds_what_was_tapped():
    table, runner = position(["Centaur Courser", "Grizzly Bears", "Sink into Stupor"], ["Forest", "Forest", "Forest", "Plains", "Plains"])
    done = runner.step(0, "cast", {"card": "@Centaur Courser", "payment": "auto", "resolves": "auto_permanent"})
    assert "tapping Forest, Plains, Plains" in done["log"][0] and tapped(table) == ["Forest", "Plains", "Plains"]
    made = table.events[-1]["args"]["payment"]                                           # the payment as made: a replay never chooses again
    assert made["auto"] is True and len(made["tap"]) == 3 and all(isinstance(i, int) for i in made["tap"])
    while table.game.stack:
        runner.step(table.expected()[0][0], "pass_priority")
    cast(table, runner, "@Grizzly Bears", "auto")
    assert len(tapped(table)) == 5 and replays(table)
    refused = runner.step(0, "cast", {"card": "@Sink into Stupor", "payment": "auto"}, error="cannot_pay")
    assert "cannot pay {1}{U}{U}" in refused["error"]["message"]
    runner.step(0, "cast", {"card": "@Sink into Stupor", "payment": "tap my lands"}, error="bad_arguments")
    # Floating mana is spent before anything is tapped, and a card the table knows no cost for is not paid for by guessing.
    table, runner = position(["Opt"], ["Island"])
    runner.step(0, "act", {"because": "a ritual", "mutations": [{"op": "mana", "add": "U"}]})
    assert "spending {U} from their mana pool" in runner.step(0, "cast", {"card": "@Opt", "payment": "auto"})["log"][0] and tapped(table) == []
    table, runner = position(["Filler 0"], ["Island"])
    assert "does not know what Filler 0 costs" in runner.step(0, "cast", {"card": "@Filler 0", "payment": "auto"}, error="cannot_pay")["error"]["message"]


def test_a_treasure_tapped_in_a_payment_is_sacrificed():
    """Game 0104: a Treasure tapped for Snap stayed on the battlefield and was sacrificed again for another spell."""
    table, runner = position(["Snap"], ["Island"], treasures=2)
    done = runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Island", "@Treasure"]}})
    assert "Treasure is sacrificed for its mana." in done["log"] and in_play(table) == ["Island", "Treasure"]
    assert table.events[-1]["args"]["payment"]["paid"] == [{"obj": table.events[-1]["args"]["payment"]["tap"][1], "sacrifice": True}]
    assert replays(table)
    # Under the rules a game of before was played with, the Treasure is its player's to sacrifice, and a journal of then replays so.
    old, runner = position(["Snap"], ["Island"], treasures=2, mechanics=12)
    done = runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Island", "@Treasure"]}})
    assert done["log"] == ["Ann casts Snap from Ann's hand, tapping Island, Treasure."] and in_play(old) == ["Island", "Treasure", "Treasure"] and replays(old)
    assert "paid" not in old.events[-1]["args"]["payment"]


def test_a_treasure_is_counted_as_mana_once_and_offered_last():
    table, runner = position(["Snap", "Opt"], ["Island"], treasures=1)
    ready = table.mana_ready(0)
    assert [(s["amount"], s.get("costs")) for s in ready] == [(1, None), (1, ["{W}{U}{B}{R}{G}: it is sacrificed"])]
    offered = {a["name"]: a for a in table.affordable(0)}
    assert names(table, offered["Opt"]["tap"]) == ["Island"] and "costs" not in offered["Opt"]                  # the land first: the Treasure is kept
    assert names(table, offered["Snap"]["tap"]) == ["Island", "Treasure"] and offered["Snap"]["costs"] == ["Treasure: it is sacrificed"]
    assert table.payable_together(0) == [["Snap"], ["Opt"]]                                                    # two mana in all: the Treasure is counted once
    runner.step(0, "cast", {"card": "@Snap", "payment": "auto"})
    assert in_play(table) == ["Island"] and table.mana_ready(0) == []
    old, _ = position(["Snap"], ["Island"], treasures=1, mechanics=12)                                       # before the table sacrificed it, it offered none
    assert [a["name"] for a in old.affordable(0)] == []


def test_a_talisman_deals_its_damage_when_the_payment_needed_its_color():
    """Game 0104, event 905: Sink into Stupor {1}{U}{U} paid with Sunken Hollow and two Talismans, of which only Talisman
    of Creativity makes blue. The auditor found the damage a turn later."""
    table, runner = position(["Sink into Stupor", "Snap"], ["Sunken Hollow", "Talisman of Creativity", "Talisman of Indulgence", "Island", "Swamp"])
    done = runner.step(0, "cast", {"card": "@Sink into Stupor", "payment": {"tap": ["@Sunken Hollow", "@Talisman of Creativity", "@Talisman of Indulgence"]}})
    assert done["log"][1] == "Talisman of Creativity deals 1 damage to Ann (39 life): the payment needed the mana of the ability that says so."
    assert table.game.seats[0].life == 39 and "lints" not in done and replays(table)
    assert [f for f in table.game.facts if f["event"] == "damage"][0] | {"name": "Talisman of Creativity", "amount": 1, "combat": False, "to_player": 0} \
        == [f for f in table.game.facts if f["event"] == "damage"][0]                                          # a trigger on damage sees it
    # Tapped where colorless does, it deals none; and the table offers the payment that costs no life.
    table, runner = position(["Snap"], ["Island", "Talisman of Creativity"])
    assert table.affordable(0)[0].get("costs") is None
    runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Island", "@Talisman of Creativity"]}})
    assert table.game.seats[0].life == 40
    # With a note the table does not know what was owed, and says what it left.
    table, runner = position(["Snap"], ["Island", "Talisman of Creativity"])
    done = runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Talisman of Creativity"], "note": "a cost reducer"}})
    assert table.game.seats[0].life == 40 and "Talisman of Creativity has more than one mana ability" in done["lints"][-1] and "it deals 1 damage" in done["lints"][-1]


def test_two_talismans_of_which_one_must_hurt_deal_one_damage():
    told = dict(CARDS)
    table, runner = position(["Sink into Stupor"], ["Island", "Talisman of Creativity", "Talisman of Creativity"])
    runner.step(0, "cast", {"card": "@Sink into Stupor", "payment": {"tap": ["@Island", "@Talisman of Creativity", "@Talisman of Creativity#2"]}})
    assert table.game.seats[0].life == 39 and told == CARDS


def test_life_is_paid_and_a_card_is_sacrificed_for_mana():
    table, runner = position(["Snap", "Opt"], ["Mana Confluence", "Lotus Petal", "Island"])
    assert [s.get("costs") for s in table.mana_ready(0)] == [["{W}{U}{B}{R}{G}: 1 life is paid"], ["{W}{U}{B}{R}{G}: it is sacrificed"], None]
    done = runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Mana Confluence", "@Lotus Petal"]}})
    assert done["log"][1:] == ["Ann pays 1 life for Mana Confluence's mana (39 life).", "Lotus Petal is sacrificed for its mana."]
    assert table.game.seats[0].life == 39 and in_play(table) == ["Island", "Mana Confluence"] and replays(table)
    assert [table.game.objects[i].name for i in table.game.seats[0].graveyard] == ["Lotus Petal"]


def test_a_cost_the_table_cannot_pay_and_an_effect_it_cannot_carry_out_are_named():
    table, runner = position(["Snap", "Opt"], ["Springleaf Drum", "The Great Henge", "Island"])
    assert [a["name"] for a in table.affordable(0)] == ["Snap", "Opt"]
    assert all("Springleaf Drum" not in names(table, a["tap"]) for a in table.affordable(0))               # never offered: only its player can pay for it
    done = runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Springleaf Drum", "@The Great Henge"]}})
    assert done["lints"] == ["Springleaf Drum: the ability also costs \"Tap an untapped creature you control\", which the table has not paid: it is yours to pay.",
                             "The Great Henge: the ability also says \"You gain 2 life.\" That is yours to carry out."]
    assert table.game.seats[0].life == 40 and replays(table) and table.events[-1]["lints"] == done["lints"]
    assert Table.replay(table.config, table.events, card_lookup=table.card_lookup).events[-1]["lints"] == done["lints"]    # the journal's own words, not worked out again


def test_a_sacrifice_is_left_to_the_player_while_an_effect_speaks_of_where_cards_go():
    table, runner = position(["Snap"], ["Lotus Petal", "Island", "Rest in Peace"], treasures=1)
    table.apply_hooks([{"kind": "replacement", "source": "Rest in Peace", "text": "If a card or token would be put into a graveyard from anywhere, exile it instead."}])
    done = runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Lotus Petal", "@Treasure"]}})
    assert "Lotus Petal is sacrificed for its mana, and the table has not moved it" in done["lints"][0] and "Rest in Peace" in done["lints"][0]
    assert in_play(table) == ["Island", "Lotus Petal", "Rest in Peace"]                                     # the token ceases to exist wherever it would go


def test_cabal_coffers_is_tapped_when_it_is_activated_and_counts_for_what_it_nets():
    """Game 0104, events 1182 and 1408: Cabal Coffers was activated for {2} from two Swamps and stayed untapped."""
    table, runner = position(["Snap"], ["Cabal Coffers", "Swamp", "Swamp", "Swamp", "Swamp", "Island"])
    coffers = next(s for s in table.mana_ready(0) if names(table, [s["card"]]) == ["Cabal Coffers"])
    assert (coffers["amount"], coffers["colors"]) == (2, ["B"])                                           # four Swamps, less the {2} it takes
    text = "{2}, {T}: Add {B} for each Swamp you control."
    runner.step(0, "activate", {"source": "@Cabal Coffers", "ability": text, "mana_ability": True, "payment": {"tap": ["@Swamp"]}}, error="cannot_pay")
    done = runner.step(0, "activate", {"source": "@Cabal Coffers", "ability": text, "mana_ability": True, "payment": {"tap": ["@Swamp", "@Swamp#2"]}})
    assert done["log"][1] == "Cabal Coffers is tapped for it." and tapped(table) == ["Cabal Coffers", "Swamp", "Swamp"] and replays(table)
    again = runner.step(0, "activate", {"source": "@Cabal Coffers", "ability": text, "mana_ability": True, "payment": "auto"}, error="already_tapped")
    assert "already tapped, and this ability taps it" in again["error"]["message"]
    old, runner = position([], ["Cabal Coffers", "Swamp", "Swamp"], mechanics=12)
    runner.step(0, "activate", {"source": "@Cabal Coffers", "ability": text, "mana_ability": True, "payment": {"tap": ["@Swamp", "@Swamp#2"]}})
    assert tapped(old) == ["Swamp", "Swamp"] and replays(old)


def test_a_mana_ability_activated_by_itself_pays_its_own_costs():
    table, runner = position([], ["Talisman of Creativity", "Mana Confluence", "Izzet Signet", "Island"], treasures=1)
    done = runner.step(0, "activate", {"source": "@Treasure", "ability": PREDEFINED["Treasure"], "mana_ability": True})
    assert done["log"][1:] == ["Treasure is tapped for it.", "Treasure is sacrificed."] and "Treasure" not in in_play(table)
    runner.step(0, "activate", {"source": "@Mana Confluence", "ability": "{T}, Pay 1 life: Add one mana of any color.", "mana_ability": True})
    assert table.game.seats[0].life == 39
    hurt = runner.step(0, "activate", {"source": "@Talisman of Creativity", "ability": "{T}: Add {U} or {R}. This artifact deals 1 damage to you.", "mana_ability": True})
    assert table.game.seats[0].life == 38 and "Talisman of Creativity deals 1 damage to Ann (38 life)" in hurt["log"][2]
    # The table pays the {1} of a Signet from what is ready, and never with the Signet itself.
    signet = runner.step(0, "activate", {"source": "@Izzet Signet", "ability": "{1}, {T}: Add {U}{R}.", "mana_ability": True, "payment": "auto"})
    assert "tapping Island" in signet["log"][0] and tapped(table) == ["Island", "Izzet Signet", "Mana Confluence", "Talisman of Creativity"] and replays(table)
    # Said in words that fit two abilities, the table cannot tell which, and says so: it pays the cost they share, and deals no damage.
    table, runner = position([], ["Talisman of Creativity"])
    vague = runner.step(0, "activate", {"source": "@Talisman of Creativity", "ability": "{T}: Add mana", "mana_ability": True})
    assert "more than one mana ability that costs \"{T}\"" in vague["lints"][0] and tapped(table) == ["Talisman of Creativity"] and table.game.seats[0].life == 40
    old, runner = position([], ["Talisman of Creativity"], mechanics=14)                       # as it was: nothing of it paid
    vague = runner.step(0, "activate", {"source": "@Talisman of Creativity", "ability": "{T}: Add mana", "mana_ability": True})
    assert "more than one mana ability, and the table cannot tell" in vague["lints"][0] and tapped(old) == [] and replays(old)


def test_mana_is_counted_as_the_abilities_make_it():
    """A Signet is one of each color for one mana in; a land that adds {G}{U} never pays {G}{G}."""
    table, runner = position(["Grizzly Bears", "Snap"], ["Simic Growth Chamber", "Izzet Signet", "Mountain"])
    chamber = table.game.objects[table.handles[0].resolve("c", runner.handle(0, "@Simic Growth Chamber"))]
    cost = mana.parse_cost
    assert not mana.settle(table.game, cost("{G}{U}"), [chamber], [], table.card_lookup).short and mana.settle(table.game, cost("{G}{G}"), [chamber], [], table.card_lookup).short
    assert [a["name"] for a in table.affordable(0)] == ["Grizzly Bears", "Snap"]
    runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Izzet Signet"]}}, error="cannot_pay")          # nothing pays the Signet's own {1}
    runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Izzet Signet", "@Mountain"]}})                # the Mountain does: {U}{R} for {1}{U}
    assert tapped(table) == ["Izzet Signet", "Mountain"]


def test_a_token_makes_the_mana_its_definition_or_the_card_it_copies_says():
    """No card is known by its name: a Treasure is what rule 111.10a says, a token with text is read like a card, and a copy is the card it copies."""
    table, runner = position([], ["Mana Confluence"])
    runner.step(0, "act", {"because": "tokens", "mutations": [
        {"op": "create_token", "token": {"name": "Treasure"}}, {"op": "create_token", "token": {"name": "Loot", "types": "Artifact — Treasure"}},
        {"op": "create_token", "token": {"name": "Eldrazi Spawn", "types": "Creature — Eldrazi Spawn", "power": "0", "toughness": "1", "text": "Sacrifice this token: Add {C}."}},
        {"op": "create_token", "token": {"name": "Powerstone", "types": "Artifact — Powerstone"}}, {"op": "create_token", "copy_of": "@Mana Confluence"},
        {"op": "create_token", "token": {"name": "Treasure", "types": "Artifact", "text": "A keepsake with no ability."}}]})
    made = [(o.name, source and (sorted(source["colors"]), source["amount"])) for o in table.game.objects.values() if o.token is not None
            for source in [mana.source(table.game, o, table.card_lookup)]]
    assert made == [("Treasure", (list("BGRUW"), 1)), ("Loot", (list("BGRUW"), 1)), ("Eldrazi Spawn", (["C"], 1)), ("Powerstone", (["C"], 1)),
                    ("Mana Confluence", (list("BGRUW"), 1)), ("Treasure", None)]                       # text of its own is taken at its word
    assert sum(1 for s in table.mana_ready(0) if s.get("costs")) == 5 and [s["amount"] for s in table.mana_ready(0)] == [1, 1, 1, 1, 0, 1]   # the Powerstone's is for artifacts


@pytest.mark.parametrize(("name", "text"), list(PREDEFINED.items()))
def test_a_predefined_token_is_what_the_rules_define(name, text):
    """Rule 111.10: checked against the pinned rules text, so that the table's copy cannot drift from it."""
    from fcsim.rules import RulesReference
    defined = next(rule["text"] for rule in (RulesReference().get_rule(f"111.10{letter}")["rule"] for letter in "abcdefghijkmnpqrstuvw") if f" {name} token is " in rule["text"])
    for sentence in text.replace("Indestructible\n", "").split("\n"):
        assert sentence.replace("'", "’") in defined
    assert ("indestructible" in defined) == text.startswith("Indestructible")


def test_what_a_card_says_of_its_mana_once_spent_is_told_and_is_no_warning():
    """Path of Ancestry is in 23 of the 38 lists played: a warning on every tap of it would have every such turn audited."""
    table, runner = position(["Grizzly Bears"], ["Path of Ancestry", "Forest"])
    done = cast(table, runner, "@Grizzly Bears", {"tap": ["@Path of Ancestry", "@Forest"]})
    assert done["log"][1] == ("Path of Ancestry's mana: When that mana is spent to cast a creature spell that shares a creature type with your commander, scry 1.")
    assert "lints" not in done and replays(table)
    assert Table.replay(table.config, table.events, card_lookup=table.card_lookup).events[len(table.events) - 4]["public"] == done["log"]


def test_a_payment_with_a_note_is_settled_where_it_makes_the_printed_cost_and_takes_no_key_it_does_not_know():
    """Game 0104, event 432: "Lounge R, Talisman of Creativity U (1 damage to me)" was a note that changed nothing."""
    table, runner = position(["Sink into Stupor"], ["Sunken Hollow", "Talisman of Creativity", "Talisman of Indulgence"])
    done = runner.step(0, "cast", {"card": "@Sink into Stupor", "payment": {"tap": ["@Sunken Hollow", "@Talisman of Creativity", "@Talisman of Indulgence"],
                                                                         "note": "Hollow U, Creativity U (1 damage to me), Indulgence colorless"}})
    assert table.game.seats[0].life == 39 and "lints" not in done
    table, runner = position(["Snap"], ["Island", "Lotus Petal"])
    refused = runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Island", "@Lotus Petal"], "life": 2}}, error="bad_arguments")
    assert "it has no `life`" in refused["error"]["message"]
    runner.step(0, "cast", {"card": "@Snap", "payment": {"tap": ["@Island", "@Lotus Petal"], "paid": [], "owed": []}}, error="bad_arguments")   # the table's own record is not a player's to write
    runner.step(0, "cast", {"card": "@Snap", "payment": {"auto": True, "tap": ["@Island"]}}, error="bad_arguments")
    runner.step(0, "cast", {"card": "@Snap", "payment": {"auto": True}})
    assert in_play(table) == ["Island"] and replays(table)


def test_an_additional_cost_named_in_the_payment_is_carried_out_and_held_to_the_card():
    """Game 0104, event 1655: Deadly Dispute was cast with "additional cost: sacrifice Nine-Lives Familiar c206" in a note,
    and the sacrifice was a second call. The card data gives the cost as ways a board can be checked for, so the table
    can take the permanent its caster names and hold it to the kind and the number the card asks for."""
    table, runner = position(["Diabolic Intent", "Tormenting Voice", "Opt", "Toxic Deluge"], ["Swamp", "Swamp", "Mountain", "Mountain", "Swamp", "Swamp", "Swamp", "Ornithopter", "Lotus Petal"])
    refused = runner.step(0, "cast", {"card": "@Diabolic Intent", "payment": {"tap": ["@Swamp", "@Swamp#2"], "sacrifice": ["@Lotus Petal"]}}, error="cannot_pay")
    assert "costs \"sacrifice a creature\" beside its mana" in refused["error"]["message"]
    runner.step(0, "cast", {"card": "@Diabolic Intent", "payment": {"tap": ["@Swamp", "@Swamp#2"], "sacrifice": ["@Ornithopter", "@Lotus Petal"]}}, error="cannot_pay")
    done = runner.step(0, "cast", {"card": "@Diabolic Intent", "payment": {"tap": ["@Swamp", "@Swamp#2"], "sacrifice": ["@Ornithopter"]}})
    assert done["log"] == ["Ann casts Diabolic Intent from Ann's hand, tapping Swamp, Swamp; sacrificing Ornithopter.", "Ornithopter is sacrificed."] and "lints" not in done
    assert "Ornithopter" not in in_play(table) and [f["name"] for f in table.game.facts if f.get("from") == "battlefield"] == ["Ornithopter"]   # a "dies" trigger sees it
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "finish_resolution")
    # A card discarded is another card in hand, and "pay X life" is the X declared.
    runner.step(0, "cast", {"card": "@Tormenting Voice", "payment": {"tap": ["@Mountain", "@Mountain#2"], "discard": ["@Tormenting Voice"]}}, error="not_yours")
    done = runner.step(0, "cast", {"card": "@Tormenting Voice", "payment": {"tap": ["@Mountain", "@Mountain#2"], "discard": ["@Opt"]}})
    assert done["log"][1] == "Ann discards Opt." and "discarding 1 card(s)" in done["log"][0] and table.game.objects[table.game.seats[0].graveyard[0]].name == "Opt"
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    runner.step(0, "finish_resolution")
    done = runner.step(0, "cast", {"card": "@Toxic Deluge", "x": 3, "payment": "auto"})
    assert done["log"][1] == "Ann pays 3 life (37 life)." and table.game.seats[0].life == 37 and replays(table)


def test_an_additional_cost_the_payment_does_not_name_is_left_to_the_player_and_said():
    table, runner = position(["Diabolic Intent"], ["Swamp", "Swamp", "Ornithopter"])
    done = runner.step(0, "cast", {"card": "@Diabolic Intent", "payment": {"tap": ["@Swamp", "@Swamp#2"], "note": "sacrificing Ornithopter"}})
    assert done["lints"] == ["Diabolic Intent also costs \"sacrifice a creature\", and the payment names nothing that pays it: name what you sacrifice or discard in the "
                             "payment (`sacrifice`, `discard`), or carry the cost out yourself."] and "Ornithopter" in in_play(table)
    # Before the table carried a cost out, a payment had no such keys; and an activation's cost is carried out the same way.
    old, runner = position(["Diabolic Intent"], ["Swamp", "Swamp", "Ornithopter"], mechanics=12)
    assert "it has no `sacrifice`" in runner.step(0, "cast", {"card": "@Diabolic Intent", "payment": {"tap": ["@Swamp", "@Swamp#2"], "sacrifice": ["@Ornithopter"]}},
                                                  error="bad_arguments")["error"]["message"]
    table, runner = position([], ["Swamp", "Ornithopter"])
    done = runner.step(0, "activate", {"source": "@Swamp", "ability": "Sacrifice a creature: Draw a card.", "payment": {"sacrifice": ["@Ornithopter"]}})
    assert done["log"] == ["Ann activates Swamp: Sacrifice a creature: Draw a card. (sacrificing Ornithopter).", "Ornithopter is sacrificed."] and replays(table)


def test_a_creature_is_summoning_sick_until_its_controllers_own_next_turn_begins_wherever_the_table_asks():
    """Rule 302.6 counts from when its controller's most recent turn began. The table asked whether a creature had arrived
    this turn: an Elf cast on its player's turn was mana on the next player's turn, and a payment that tapped it was taken."""
    from fcsim.table import mechanics
    table, runner = position(["Llanowar Elves", "Opt", "Opt"], ["Forest", "Island", "Island"])
    cast(table, runner, "@Llanowar Elves", {"tap": ["@Forest"]})
    elves = lambda: next(o for o in table.game.objects.values() if o.name == "Llanowar Elves")
    ready = lambda: sum(source["amount"] for source in table.mana_ready(0))
    assert mechanics.summoning_sick(table.game, elves(), table.card_lookup) and ready() == 2                 # its own turn: the two Islands
    pass_until(table, runner, "end"), pass_until(table, runner, "main1")
    assert table.game.turn.active == 1 and mechanics.summoning_sick(table.game, elves(), table.card_lookup) and ready() == 2    # Bob's turn: still not the Elves
    runner.step(1, "pass_priority"), runner.step(2, "pass_priority")
    assert table.expected() == [(0, "priority")]
    tapping = {"tap": [runner.handle(0, "@Llanowar Elves")]}
    refused = table.act(0, "cast", {"card": runner.handle(0, "@Opt"), "payment": tapping})["error"]
    assert refused["code"] == "summoning_sick" and "rule 302.6" in refused["message"] and "`note`" in refused["message"]
    assert "ok" in table.act(0, "cast", {"card": runner.handle(0, "@Opt"), "payment": {**tapping, "note": "A made-up effect gives it haste."}})
    while table.game.stack or table.game.resolution:
        holder, kind = table.expected()[0]
        runner.step(holder, "finish_resolution" if kind == "resolution" else "pass_priority")
    while table.game.turn.active != 0 or table.game.turn.number == 1:                                         # round to Ann's next turn
        pass_until(table, runner, "end"), pass_until(table, runner, "main1")
    assert not mechanics.summoning_sick(table.game, elves(), table.card_lookup) and ready() == 4
    assert mechanics.attack_problem(table.game, elves(), table.card_lookup) is None


def test_a_card_with_no_mana_cost_is_not_payable_and_a_spell_with_x_is_offered_only_where_one_can_be_paid_for_x():
    """A card that can only be suspended has no mana cost, which is a cost nobody can pay (rule 202.1b), and was offered as
    castable for nothing; a spell with X in its cost was offered at X = 0, on every turn its other symbols were there."""
    from fcsim.table import mana
    assert mana.cost_of(CARDS["Profane Tutor"]) is None and mana.cost_of(CARDS["Forest"]) is None and mana.cost_of(CARDS["Ornithopter"]) == (0, [])
    assert mana.cost_of(CARDS["Blue Sun's Zenith"]) == (1, [{"U"}] * 3) and mana.cost_of(CARDS["Blue Sun's Zenith"], 2, x=0) == (2, [{"U"}] * 3)
    table, runner = position(["Profane Tutor", "Blue Sun's Zenith", "Opt"], ["Island", "Island", "Island"])
    assert [a["name"] for a in table.affordable(0)] == ["Opt"] and table.payable_together(0) == [["Opt"]]             # three Islands pay {U}{U}{U}, and X is then 0
    refused = table.act(0, "cast", {"card": runner.handle(0, "@Profane Tutor"), "payment": "auto"})["error"]
    assert refused["code"] == "cannot_pay" and "does not know what Profane Tutor costs" in refused["message"]
    table, runner = position(["Blue Sun's Zenith", "Opt"], ["Island", "Island", "Island", "Island"])
    assert [a["name"] for a in table.affordable(0)] == ["Blue Sun's Zenith", "Opt"] and len(table.affordable(0)[0]["tap"]) == 4       # with a fourth, X is 1
    done = runner.step(0, "cast", {"card": "@Blue Sun's Zenith", "x": 0, "payment": "auto"})                          # what is cast is paid at the X its player says
    assert "ok" in done and sum(1 for i in table.game.battlefield if table.game.objects[i].tapped) == 3


def test_the_table_says_whether_a_seat_could_play_a_land_now():
    table, runner = position(["Forest", "Opt"], ["Island"])
    assert table.land_play_open(0) and not table.land_play_open(1)                 # Ann's main phase, the stack empty, no land played: hers to play, and nobody else's
    runner.step(0, "cast", {"card": "@Opt", "payment": "auto"})
    assert not table.land_play_open(0)                                             # with a spell on the stack, not now
    while table.game.stack or table.game.resolution:
        holder, kind = table.expected()[0]
        runner.step(holder, "finish_resolution" if kind == "resolution" else "pass_priority")
    assert table.land_play_open(0)
    runner.step(0, "play_land", {"card": "@Forest"})
    assert not table.land_play_open(0)                                             # one land a turn (rule 305.2), as far as the table can tell
    pass_until(table, runner, "end"), pass_until(table, runner, "main1")
    assert table.land_play_open(1) and not table.land_play_open(0)


def test_the_table_says_how_each_card_held_stands_to_being_paid_for():
    """What the pilot record asks of every card a seat held: the table's own answer, where the record had worked it out
    from the cost, the count of mana and the additional cost, each by its own reading."""
    from fcsim.table.table import PAYABILITY
    table, _ = position(["Diabolic Intent", "Opt", "Sink into Stupor", "Centaur Courser", "The Great Henge", "Profane Tutor", "Made-up Rite", "Blue Sun's Zenith"],
                        ["Swamp", "Swamp", "Island"])
    said = {entry["name"]: (entry["can"], entry["needs"]) for entry in table.payability(0)}
    assert said == {"Opt": ("payable", 1), "Made-up Rite": ("mana_alone", 1),             # its mana, and a cost the table cannot check
                    "Diabolic Intent": ("extra_cost", 2),                                # two mana and a black one, and no creature to sacrifice
                    "Sink into Stupor": ("colours", 3), "Centaur Courser": ("colours", 3),   # three mana: one Island for {U}{U}, and no green
                    "Blue Sun's Zenith": ("short", 4),                                   # asked at X = 1
                    "The Great Henge": ("short", 9)}                                     # and Profane Tutor, with no mana cost, is asked about nowhere
    assert set(PAYABILITY) == {can for can, _ in said.values()} and {a["name"] for a in table.affordable(0)} == {"Opt", "Made-up Rite"}


def test_the_mana_ready_is_counted_by_colour_as_each_source_can_make_it():
    """A land that makes {G}{U} is two mana, one of them green: the briefing had said "of which could be U 2, G 2"."""
    table, _ = position([], ["Simic Growth Chamber", "Izzet Signet", "Island"])
    ready = {table.game.objects[table.handles[0].resolve("c", source["card"])].name: (source["amount"], source["of_each"]) for source in table.mana_ready(0)}
    assert ready == {"Simic Growth Chamber": (2, {"U": 1, "G": 1}), "Izzet Signet": (1, {"U": 1, "R": 1}), "Island": (1, {"U": 1})}


def test_a_name_in_a_payment_is_the_payers_own_permanent_where_several_players_have_one():
    """"Sol Ring" in a payment's `tap` was called ambiguous while two players each had one, and the plan it was a step of was
    refused: what a payment taps or sacrifices is its player's own. Anywhere else a name several cards share is nobody's to guess."""
    table, runner = position(["Llanowar Elves", "Diabolic Intent"], ["Swamp", "Swamp", "Grizzly Bears"], treasures=1)
    table.patch([{"op": "create_token", "controller": 1, "token": TREASURE}, {"op": "create_token", "controller": 1, "token": {"name": "Grizzly Bears", "types": "Creature — Bear"}}],
                "another player has one of each")
    assert sum(1 for c in table.view(0)["battlefield"] if c["name"] == "Treasure") == 2
    cast(table, runner, "@Llanowar Elves", {"tap": ["Treasure"]})
    assert [(c["name"], c["controller"]) for c in table.view(0)["battlefield"] if c["name"] == "Treasure"] == [("Treasure", 1)]     # Ann's was tapped and sacrificed, Bob's is there
    result = runner.step(0, "cast", {"card": "@Diabolic Intent", "payment": {"tap": ["@Swamp", "@Swamp#2"], "sacrifice": ["grizzly bears"]}})
    assert any("Grizzly Bears is sacrificed" in line for line in result["log"])
    assert [(c["name"], c["controller"]) for c in table.view(0)["battlefield"] if c["name"] == "Grizzly Bears"] == [("Grizzly Bears", 1)]
    # Bob's is the only one left, and no payment of Ann's taps it; and a name two cards share is refused wherever it is no payment.
    table.patch([{"op": "create_token", "controller": 0, "token": TREASURE, "count": 2}], "two more of Ann's")
    assert runner.step(0, "activate", {"source": "@Llanowar Elves", "ability": "{T}: Add {G}.", "mana_ability": True, "payment": {"tap": ["Treasure"]}},
                       error="unknown_handle")["error"]["message"].startswith("2 cards you can point at are called 'Treasure'")   # two of her own: which, she says
    assert "3 cards you can point at" in runner.step(0, "resolve", {"mutations": [{"op": "tap", "obj": "Treasure"}]}, error="unknown_handle")["error"]["message"]


@pytest.mark.parametrize("countered", [False, True])
def test_split_spell_charges_its_chosen_half_and_aftermath_exiles_on_any_exit(countered):
    card = Card.from_scryfall({"name": "Cut // Ribbons", "oracle_id": "split", "cmc": 4, "layout": "split", "card_faces": [
        {"name": "Cut", "type_line": "Sorcery", "mana_cost": "{1}{R}"},
        {"name": "Ribbons", "type_line": "Sorcery", "mana_cost": "{X}{B}{B}", "oracle_text": "Aftermath (Cast this spell only from your graveyard.)"}]})
    table, runner = position([card.name], ["Mountain", "Island"], treasures=19, cards={card.name: card.table_facts()})
    before = table.game.to_dict()
    runner.step(0, "cast", {"card": card.name, "half": "Ribbons", "payment": "auto"}, error="bad_half")
    assert table.game.to_dict() == before
    first = runner.step(0, "cast", {"card": card.name, "half": "Cut", "payment": {"tap": ["@Mountain", "@Island"]}})
    assert table.game.stack[-1].source_name == "Cut" and not first.get("lints")
    from test_table_payment_choices import passes
    passes(table, runner)
    runner.step(0, "finish_resolution")
    before = table.game.to_dict()
    runner.step(0, "cast", {"card": card.name, "half": "Ribbons", "x": 18, "payment": "auto"}, error="cannot_pay")
    assert table.game.to_dict() == before
    runner.step(0, "cast", {"card": card.name, "half": "Ribbons", "x": 17, "payment": "auto"})
    item = table.game.stack[-1]
    assert (item.source_name, item.x) == ("Ribbons", 17) and "Treasure" not in in_play(table)
    if countered:
        runner.step(0, "act", {"because": "counter and return to hand", "mutations": [{"op": "counter", "item": "$Ribbons", "to": "hand"}]})
    else:
        passes(table, runner)
        runner.step(0, "finish_resolution")
    assert [table.game.objects[i].name for i in table.game.seats[0].exile] == [card.name] and replays(table)
