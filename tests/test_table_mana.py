"""What a seat's mana comes to and what it pays for together, asked of the table instead of worked out by its callers."""

from __future__ import annotations

import time

from fcsim.cards import Card
from fcsim.cards.model import tapped_for
from fcsim.table import ScriptedRunner, Table, mana
from test_table import hand, pass_until, seats, spell_in_hand, started

COSTS = ["{U}", "{1}{U}", "{2}", "{U}{U}", "{3}{U}", "{R}", "{1}", "{2}{U}"]


def test_printed_tapped_entry_spans_land_plays_moves_and_token_copies():
    from test_table_fixes import replays
    from test_table_payment import facts, position

    bog = "Bojuka Bog"
    cards = {bog: facts(bog, "This land enters tapped.\nWhen this land enters, exile target player's graveyard.\n{T}: Add {B}.", type_line="Land", produced="B")}
    table, runner = position([bog, "Opt"], [], cards=cards)
    played = runner.step(0, "play_land", {"card": bog})
    assert f"{bog} enters tapped." in played["log"] and not table.mana_ready(0)
    runner.step(0, "act", {"because": "copy the land", "mutations": [{"op": "create_token", "copy_of": f"@{bog}"}]})
    assert all(c["tapped"] for c in table.view(0)["battlefield"])
    land = next(o for o in table.game.objects.values() if o.name == bog and not o.token)
    for enters, face_down, tapped in [({}, True, False), ({"counters": {"charge": 1}}, False, True), ({"tapped": False}, False, False)]:
        # Return it face down, then face up with counters, then with a replacement that lets it enter untapped.
        table.patch([{"op": "move", "obj": land.id, "to": "graveyard"}], "remove the land")
        land = next(o for o in table.game.objects.values() if o.name == bog and not o.token)
        result = table.patch([{"op": "move", "obj": land.id, "to": "battlefield", "face_down": face_down, "enters": enters}], "return the land")
        land = next(o for o in table.game.objects.values() if o.name == bog and not o.token)
        assert land.tapped == tapped and land.counters == enters.get("counters", {})
        assert (f"{bog} enters tapped." in result["log"]) == tapped
        if face_down:
            table.patch([{"op": "create_token", "copy_of": land.id}], "copy the face-down permanent")
            assert not table.view(0)["battlefield"][-1]["tapped"]
    assert replays(table)


def test_entry_with_counters_also_taps_the_permanent():
    from test_table_payment import facts, position

    land = "Peat Bog"
    cards = {land: facts(land, "This land enters tapped with two depletion counters on it.", type_line="Land")}
    table, runner = position([land], [], cards=cards)
    runner.step(0, "play_land", {"card": land, "enters": {"counters": {"depletion": 2}}})
    permanent, = table.view(0)["battlefield"]
    assert permanent["tapped"] and permanent["counters"] == {"depletion": 2}


def test_modal_tapped_entry_applies_to_the_chosen_face_and_only_to_new_entries_after_upgrade():
    from test_table_fixes import replays
    from test_table_payment import position

    witch = Card.from_scryfall({"oracle_id": "witch", "name": "Witch Enchanter // Witch-Blessed Meadow", "layout": "modal_dfc",
                                "card_faces": [{"name": "Witch Enchanter", "type_line": "Creature — Human Warlock", "mana_cost": "{3}{W}"},
                                               {"name": "Witch-Blessed Meadow", "type_line": "Land", "oracle_text": "This land enters tapped.\n{T}: Add {W}."}]})
    for version in (19, None):
        table, runner = position([witch.name, witch.name], [], cards={witch.name: witch.table_facts()}, mechanics=version)
        first, second = table.view(0)["seats"][0]["hand"]["cards"]
        runner.step(0, "play_land", {"card": first["handle"]})
        runner.step(0, "act", {"because": "put the front face into play", "mutations": [{"op": "move", "obj": second["handle"], "to": "battlefield"}]})
        table.upgrade()
        land, creature = table.view(0)["battlefield"]
        assert land["tapped"] == (version is None) and not creature["tapped"]
        runner.step(0, "act", {"because": "copy the land face", "mutations": [{"op": "create_token", "copy_of": land["handle"]}]})
        assert table.view(0)["battlefield"][-1]["tapped"] and replays(table)


def test_modal_land_mana_depends_on_the_face_played_and_survives_upgrade(database):
    witch = Card.from_scryfall({"oracle_id": "witch", "name": "Witch Enchanter // Witch-Blessed Meadow", "layout": "modal_dfc",
                                "card_faces": [{"name": "Witch Enchanter", "type_line": "Creature — Human Warlock", "power": "2", "toughness": "2", "mana_cost": "{3}{W}"},
                                               {"name": "Witch-Blessed Meadow", "type_line": "Land", "oracle_text": "{T}: Add {W}."}]})
    lookup = {witch.name: witch.table_facts(), "Sol Ring": database.get("Sol Ring").table_facts()}.get
    players = seats()
    players[0].update(library=[witch.name] * 20, commanders=["Sol Ring"])
    for version in (16, None):
        table = Table(players, first=0, seed=5, mechanics=version, card_lookup=lookup)
        runner = ScriptedRunner(table)
        for seat in range(3):
            runner.step(seat, "keep")
        pass_until(table, runner, "main1")
        cards = table.view(0)["seats"][0]["hand"]["cards"]
        runner.step(0, "play_land", {"card": cards[0]["handle"]})
        runner.step(0, "act", {"because": "return the creature to play", "mutations": [{"op": "move", "obj": cards[1]["handle"], "to": "battlefield"}]})
        if version == 16:
            assert [obj["type_line"] for obj in table.view(0)["battlefield"]] == [witch.front.type_line] * 2
            table.upgrade()
        land, creature = table.view(0)["battlefield"]
        assert land["type_line"] == "Land" and creature["type_line"] == witch.front.type_line
        assert [(source["card"], source["colors"]) for source in table.mana_ready(0)] == [(land["handle"], ["W"])]
        runner.step(0, "cast", {"card": "@Sol Ring", "payment": {"tap": [creature["handle"]]}}, error="cannot_pay")
        runner.step(0, "cast", {"card": "@Sol Ring", "payment": {"tap": [land["handle"]]}})
        runner.step(0, "act", {"because": "bounce the land", "mutations": [{"op": "move", "obj": land["handle"], "to": "hand"}]})
        assert all(card["type_line"] == witch.front.type_line for card in table.view(0)["seats"][0]["hand"]["cards"])
        assert Table.replay(table.config, table.events, card_lookup=lookup).game.to_dict() == table.game.to_dict()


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


def test_the_table_checks_that_what_was_tapped_can_pay_the_cost():
    told: dict[str, dict] = {"Island": {"types": ["Land"], "produces": ["U"], "mana_amount": 1, "mana_cost": ""}}
    table = Table(seats(), seed=5, first=0, card_lookup=lambda name: told.get(name))
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    green, blue = [name for name in hand(table, 0) if "spell" in name][:2]
    told[green] = {"types": ["Creature"], "keywords": [], "mana_cost": "{1}{G}", "produces": [], "mana_amount": 1}
    told[blue] = {"types": ["Creature"], "keywords": [], "mana_cost": "{U}{U}", "produces": [], "mana_amount": 1}
    for _ in range(2):
        runner.step(0, "play_land", {"card": "@Island"})
    offered = table.affordable(0)                                                     # what the briefing will say
    assert [a["name"] for a in offered] == [blue] and len(offered[0]["tap"]) == 2 and offered[0]["card"].startswith("c")
    from fcsim.table.mana import Use, parse_cost, pays, plan
    rainbow, forest, swamp = Use.plain(1, "WUBRG"), Use.plain(2, "G"), Use.plain(3, "B")
    assert [use.id for use in plan([parse_cost("{1}{G}")], [rainbow, forest, swamp])[0]] == [2, 3]    # the land that makes any color is kept back
    assert plan([parse_cost("{G}{G}")], [forest, swamp]) is None
    refused = table.act(0, "cast", {"card": next(c["handle"] for c in table.view(0)["seats"][0]["hand"]["cards"] if c["name"] == green),
                                    "payment": {"tap": [c["handle"] for c in table.view(0)["battlefield"]]}})
    assert refused["error"]["code"] == "cannot_pay" and "{1}{G} cannot be paid with what you tapped (U, U)" in refused["error"]["message"]
    assert not any(c["tapped"] for c in table.view(0)["battlefield"])                 # a refused call changes nothing
    runner.step(0, "cast", {"card": f"@{green}", "payment": {"tap": ["@Island", "@Island#2"], "note": "Chromatic Lantern makes my lands any color"}})
    assert pays(parse_cost("{2}{G}{G}"), [Use.plain(1, "G"), Use.plain(2, "BG"), Use.plain(3, "C", 2)])
    assert not pays(parse_cost("{2}{G}{G}"), [Use.plain(1, "B"), Use.plain(2, "B"), Use.plain(3, "C"), Use.plain(4, "G")])
    assert pays(parse_cost("{R/W}{X}", x=2), [Use.plain(1, "W"), Use.plain(2, "C", 2)])
    assert parse_cost("{Q}") is None


def test_floating_mana_lives_in_a_pool_that_payments_spend_and_steps_empty():
    told: dict[str, dict] = {"Island": {"types": ["Land"], "produces": ["U"], "mana_amount": 1, "mana_cost": ""}}
    table = Table(seats(), seed=5, first=0, card_lookup=lambda name: told.get(name))
    runner = ScriptedRunner(table)
    for seat in range(3):
        runner.step(seat, "keep")
    pass_until(table, runner, "main1")
    red, big = [name for name in hand(table, 0) if "spell" in name][:2]
    told[red] = {"types": ["Creature"], "keywords": [], "mana_cost": "{R}{R}", "produces": [], "mana_amount": 1}
    told[big] = {"types": ["Instant"], "keywords": [], "mana_cost": "{2}{R}", "produces": [], "mana_amount": 1}   # castable over the first spell
    runner.step(0, "play_land", {"card": "@Island"})
    added = runner.step(0, "act", {"because": "firebending 3", "mutations": [{"op": "mana", "add": "RRR", "until": "end_of_combat"}]})
    assert added["log"][-1] == "Ann adds {R}{R}{R} (until end of combat) (firebending 3); their mana pool holds {R}{R}{R}." or "holds {R}{R}{R}" in added["log"][-1]
    assert table.view(1)["seats"][0]["mana_pool"] == "{R}{R}{R}"                                  # everyone can see a mana pool
    offered = {a["name"]: a for a in table.affordable(0)}
    assert offered[red]["pool"] == "RR" and offered[red]["tap"] == [] and set(offered) == {red, big}   # the briefing's ready-made payment spends it
    refused = table.act(0, "cast", {"card": next(c["handle"] for c in table.view(0)["seats"][0]["hand"]["cards"] if c["name"] == red), "payment": {"pool": "RG"}})
    assert refused["error"]["code"] in ("cannot_pay", "not_in_pool") and table.view(0)["seats"][0]["mana_pool"] == "{R}{R}{R}"   # nothing was spent
    cast = runner.step(0, "cast", {"card": f"@{red}", "payment": {"pool": "RR"}, "resolves": "auto_permanent"})
    assert "spending {R}{R} from their mana pool" in cast["log"][0] and table.view(0)["seats"][0]["mana_pool"] == "{R}"
    assert table.act(0, "cast", {"card": next(c["handle"] for c in table.view(0)["seats"][0]["hand"]["cards"] if c["name"] == big),
                                 "payment": {"pool": "RR", "tap": [table.view(0)["battlefield"][0]["handle"]]}})["error"]["code"] == "not_in_pool"   # spent twice: the old error
    pass_until(table, runner, "main2")                                                             # combat is over
    assert "mana_pool" not in table.view(0)["seats"][0]
    assert any("Ann's unspent {R} empties from their mana pool." in line for e in table.events for line in e["public"])
    keeper = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == red)
    table.apply_hooks([{"kind": "static", "handle": keeper, "text": "You don't lose unspent mana as steps and phases end."}])
    runner.step(0, "act", {"because": "a ritual", "mutations": [{"op": "mana", "add": "{R}{R}"}, {"mana": {"add": "B", "until": "kept"}}]})
    runner.step(0, "pass_priority", {"until": "end"})
    while table.game.turn.step != "end":
        seat, kind = table.expected()[0]
        runner.step(seat, "pass_priority")
    assert table.view(0)["seats"][0]["mana_pool"] == "{R}{R}{B}"                                  # while a permanent says unspent mana is not lost, the table holds all of it
    assert table.act(0, "act", {"because": "x", "mutations": [{"op": "mana", "add": "purple"}]})["error"]["code"] == "bad_mana"
    assert Table.replay(table.config, table.events, card_lookup=table.card_lookup).game.to_dict() == table.game.to_dict()


def test_a_pool_is_left_alone_while_its_owners_own_effect_speaks_of_unspent_mana():
    table, runner = started()
    pass_until(table, runner, "main1")
    ozai = spell_in_hand(table, 0)
    runner.step(0, "act", {"because": "test set-up", "mutations": [{"op": "move", "obj": f"@{ozai}", "to": "battlefield"}]})
    handle = next(o["handle"] for o in table.view(None)["battlefield"] if o["name"] == ozai)
    table.apply_hooks([{"kind": "static", "handle": handle, "text": "If you would lose unspent mana, that mana becomes red instead."}])
    runner.step(0, "act", {"because": "firebending", "mutations": [{"op": "mana", "add": "RRG", "until": "end_of_combat"}, {"op": "mana", "seat": 1, "add": "U"}]})
    pass_until(table, runner, "main2")
    said = [line for e in table.events for line in e["public"] if "unspent" in line and not line.startswith("Ledger:")]
    assert table.view(1)["seats"][0]["mana_pool"] == "{R}{R}{G}" and "mana_pool" not in table.view(0)["seats"][1]      # Bob has no such effect
    assert len(said) == 2 and f"would empty now, but {ozai} speaks of unspent mana" in said[1] and "Bob's unspent {U} empties" in said[0]
    runner.step(0, "act", {"because": "Ozai: it becomes red", "mutations": [{"op": "mana", "remove": "G"}, {"op": "mana", "add": "R", "until": "kept"}]})
    runner.step(0, "act", {"because": "test", "mutations": [{"op": "move", "obj": f"@{ozai}", "to": "graveyard"}]})
    pass_until(table, runner, "end")
    assert "mana_pool" not in table.view(0)["seats"][0]                # the effect is gone: held and "kept" alike went with the step, since no mana is kept for ever
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()
    old = Table(seats(), seed=5, first=0, mechanics=6)                 # under the rules before, "kept" meant for ever
    before = ScriptedRunner(old)
    for seat in range(3):
        before.step(seat, "keep")
    pass_until(old, before, "main1")
    before.step(0, "act", {"because": "as it was", "mutations": [{"op": "mana", "add": "R", "until": "kept"}]})
    pass_until(old, before, "end")
    assert old.view(0)["seats"][0]["mana_pool"] == "{R}"


def test_a_spell_that_keeps_unspent_mana_until_end_of_turn_says_so_for_what_is_already_in_the_pool():
    """The Last Agni Kai: "until end of turn, you don't lose unspent red mana". No permanent the table could see keeps it."""
    table, runner = started()
    pass_until(table, runner, "main1")
    runner.step(0, "act", {"because": "firebending", "mutations": [{"op": "mana", "add": "RRG", "until": "end_of_combat"}]})
    runner.step(0, "act", {"because": "The Last Agni Kai resolved", "mutations": [{"op": "mana", "keep": "end_of_turn", "colors": "R"}]})
    assert "keeps the mana in their pool (until end of turn)" in table.events[-1]["public"][-1]
    pass_until(table, runner, "main2")
    assert table.view(0)["seats"][0]["mana_pool"] == "{R}{R}"                    # the green went at end of combat; the red stays
    pass_until(table, runner, "end")
    assert table.view(0)["seats"][0]["mana_pool"] == "{R}{R}"
    assert table.act(0, "act", {"because": "x", "mutations": [{"op": "mana", "keep": "for ever"}]})["error"]["code"] == "bad_mana"
    assert Table.replay(table.config, table.events).game.to_dict() == table.game.to_dict()
