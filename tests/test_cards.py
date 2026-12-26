from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.cards import (CardDatabase, CardsError, normalize_name, parse_decklist, resolve, validate_deck)
from fcsim.cli import main
from fcsim.workshop.check import check_deck, render
from fcsim.workshop.shuffle import SimCard, simulate
from fcsim.workshop.static import analyze, produced_colors, roles

FIXTURE = Path(__file__).parent / "data" / "cards.jsonl"
TALRAND = """1 Sol Ring
1 Counterspell
1 Opt
1 Rhystic Study
1 Cyclonic Rift
1 Arcane Signet
1 Halimar Depths
1 Mystic Sanctuary
1 Sea Gate Restoration
90 Island

1 Talrand, Sky Summoner
"""


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("cards") / "cards.sqlite"
    objects = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines()]
    assert CardDatabase.build(objects, path, source="fixture", updated_at="2026-09-20T00:00:00+00:00") == 40
    return CardDatabase(path)


def codes(text: str, database, **options) -> list[str]:
    return [issue.code for issue in validate_deck(resolve(parse_decklist(text, **options), database), database)]


def test_lookup_tolerates_spelling_variants_and_skips_tokens(database):
    assert database.get("sol ring").name == "Sol Ring"
    assert database.get("Lim-Dul's Vault").name == "Lim-Dûl's Vault"
    assert database.get("Fire/Ice") == database.get("Fire // Ice") == database.get("Fire")
    assert database.get("Sea Gate Restoration").layout == "modal_dfc"
    assert database.find("Treasure") is None  # the token, not a card
    with pytest.raises(CardsError, match="Did you mean: Rhystic Study"):
        database.get("Rystic Study")
    assert normalize_name("  Ætherize  ") == "aetherize"


def test_missing_database_says_how_to_get_one(tmp_path):
    with pytest.raises(CardsError, match="fcsim cards update"):
        CardDatabase(tmp_path / "absent.sqlite")


def test_failed_build_keeps_the_existing_database(database, tmp_path):
    path = tmp_path / "cards.sqlite"
    path.write_bytes(database.path.read_bytes())
    with pytest.raises(CardsError, match="no cards"):
        CardDatabase.build([], path, source="empty", updated_at="")
    assert CardDatabase(path).get("Island").is_basic


@pytest.mark.parametrize("text", [
    "1 Sol Ring\n98 Island\n\n1 Talrand, Sky Summoner\n",                               # MTGO
    "Commander\n1 Talrand, Sky Summoner\n\nDeck\n1x Sol Ring (C21) 263 *F*\n98 Island\n",  # Arena, Moxfield
    "1 Sol Ring [Ramp] ^Have,#37d67a^\n98 Island #land\nSB: 1 Talrand, Sky Summoner\n",  # Archidekt, SB:
    "// Sideboard\n1 Talrand, Sky Summoner\n\n// Deck\nSol Ring\n98 Island\n",          # headers, bare name
    "1 Sol Ring\n98 Island\n\nSIDEBOARD:\n1 Opt\n\n1 Talrand, Sky Summoner\n",           # Moxfield's MTGO export
])
def test_export_formats_parse_to_the_same_deck(text, database):
    decklist = parse_decklist(text)
    assert [(e.count, e.name) for e in decklist.commanders] == [(1, "Talrand, Sky Summoner")]
    assert sorted((e.count, e.name) for e in decklist.main) == [(1, "Sol Ring"), (98, "Island")]
    assert codes(text, database) == []


def test_commander_override_and_canonical_output(database):
    text = "1 Talrand, Sky Summoner\n1 Sol Ring\n98 Island\n"
    assert codes(text, database) == ["no_commander"]
    decklist = parse_decklist(text, commanders=["talrand, sky summoner"])
    assert decklist.to_mtgo() == "1 Sol Ring\n98 Island\n\n1 Talrand, Sky Summoner\n"
    assert validate_deck(resolve(decklist, database), database) == []
    with pytest.raises(CardsError, match="Line 1"):
        parse_decklist("3x\n")


def test_deck_construction_rules(database):
    base = "\n\n1 Talrand, Sky Summoner\n"
    assert codes("2 Sol Ring\n97 Island" + base, database) == ["singleton"]
    assert codes("1 Lightning Bolt\n98 Island" + base, database) == ["color_identity"]
    assert codes("1 Black Lotus\n98 Island" + base, database) == ["banned"]
    assert codes("97 Island" + base, database) == ["deck_size"]
    assert codes("1 Sol Rign\n98 Island" + base, database) == ["unknown_card"]
    assert codes("50 Island\n49 Snow-Covered Island" + base, database) == []
    swamps = "\n\n1 Tymna the Weaver\n1 Thrasios, Triton Hero\n"
    assert codes("40 Relentless Rats\n7 Seven Dwarves\n51 Forest" + swamps, database) == ["color_identity"]
    assert codes("8 Seven Dwarves\n91 Island" + base, database) == ["singleton", "color_identity"]
    assert "not_a_commander" in codes("99 Island\n\n1 Sol Ring\n", database)


@pytest.mark.parametrize(("pair", "expected"), [
    (("Tymna the Weaver", "Thrasios, Triton Hero"), []),
    (("Pir, Imaginative Rascal", "Toothy, Imaginary Friend"), []),
    (("Wilson, Refined Grizzly", "Raised by Giants"), []),
    (("Pir, Imaginative Rascal", "Thrasios, Triton Hero"), ["commander_pairing"]),
    (("Talrand, Sky Summoner", "Thrasios, Triton Hero"), ["commander_pairing"]),
])
def test_commander_pairs(pair, expected, database):
    text = "98 Forest\n\n" + "".join(f"1 {name}\n" for name in pair)
    assert [c for c in codes(text, database) if c != "color_identity"] == expected


def test_lone_background_and_vehicle_commanders(database):
    assert "not_a_commander" in codes("99 Forest\n\n1 Raised by Giants\n", database)
    assert "not_a_commander" not in codes("99 Island\n\n1 Shorikai, Genesis Engine\n", database)


def test_roles_and_mana_sources(database):
    blue = frozenset("U")
    assert roles(database.get("Cultivate")) == {"ramp"}
    assert roles(database.get("Demonic Tutor")) == {"tutor", "game_changer"}
    assert {"removal"} <= roles(database.get("Swords to Plowshares"))
    assert roles(database.get("Wrath of God")) == {"wipe"}
    assert roles(database.get("Armageddon")) == {"mass_land_denial"}
    assert roles(database.get("Time Warp")) == {"extra_turn"}
    assert roles(database.get("Sol Ring")) == {"ramp", "fast_mana"}
    assert roles(database.get("Polluted Delta")) == set()
    assert produced_colors(database.get("Command Tower"), blue) == {"U"}
    assert produced_colors(database.get("Polluted Delta"), blue) == {"U"}
    assert produced_colors(database.get("Evolving Wilds"), frozenset("UG")) == {"U", "G"}
    assert database.get("Sea Gate Restoration").land_face.name == "Sea Gate, Reborn"
    assert database.get("Growing Rites of Itlimoc").land_face is None  # transforms; not playable as a land
    assert SimCard.of(database.get("Halimar Depths"), blue).tapped
    assert not SimCard.of(database.get("Mystic Sanctuary"), blue).tapped  # conditional counts as untapped
    assert SimCard.of(database.get("Sol Ring"), blue).amount == 2
    assert SimCard.of(database.get("Llanowar Elves"), frozenset("G")).kind == "dork"


def test_analysis_and_simulation_of_a_deck(database):
    deck = resolve(parse_decklist(TALRAND), database)
    analysis = analyze(deck)
    assert analysis["cards"] == 100 and analysis["color_identity"] == ["U"]
    assert analysis["lands"] == {"lands": 92, "modal_land_faces": 1, "colorless_only": 0}
    assert analysis["curve"]["1"] == 2 and sum(analysis["curve"].values()) == 8
    assert analysis["power_signals"]["game_changer"]["cards"] == ["Cyclonic Rift", "Rhystic Study"]
    assert any("lands is high" in note for note in analysis["notes"])

    first = simulate(deck, trials=300, turns=6, seed=7)
    assert first == simulate(deck, trials=300, turns=6, seed=7)  # reproducible
    assert first != simulate(deck, trials=300, turns=6, seed=8)
    assert first["by_turn"][3]["made_land_drop"] > 0.99  # 92 lands do not miss drops
    assert first["commanders"][0]["castable_by_turn"]["4"] > 0.95
    assert first["flooded"]["rate"] > 0.9
    with pytest.raises(ValueError, match="too few"):
        simulate(resolve(parse_decklist("9 Island\n\n1 Talrand, Sky Summoner\n"), database), turns=10)


def test_check_report_and_cli(database, tmp_path, capsys, monkeypatch):
    good, bad = tmp_path / "talrand.txt", tmp_path / "bad.txt"
    good.write_text(TALRAND, encoding="utf-8")
    bad.write_text("1 Lightning Bolt\n1 Sol Rign\n\n1 Talrand, Sky Summoner\n", encoding="utf-8")

    result = check_deck(good, database, trials=50, seed=1)
    assert result["legal"] and "shuffle_simulation" in result
    assert "LEGALITY  legal" in render(result) and "policy:" in render(result, verbose=True)
    broken = check_deck(bad, database, trials=50)
    assert not broken["legal"] and "shuffle_simulation" not in broken
    assert "Did you mean: Sol Ring" in render(broken)

    monkeypatch.setenv("FCSIM_DATA", str(tmp_path / "data"))
    assert main(["deck", "check", str(good)]) == 2  # no card data yet: says how to get it
    assert "fcsim cards update" in json.loads(capsys.readouterr().err)["error"]["message"]
    (tmp_path / "data" / "scryfall").mkdir(parents=True)
    (tmp_path / "data" / "scryfall" / "cards.sqlite").write_bytes(database.path.read_bytes())
    assert main(["deck", "check", str(good), "--trials", "20", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["analysis"]["commanders"] == ["Talrand, Sky Summoner"]
    assert main(["deck", "check", str(bad), "--trials", "0"]) == 1
    assert "3 problems" in capsys.readouterr().out
    assert main(["cards", "show", "opt"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "Opt"


def test_an_alternate_printed_name_is_read_from_the_alias_file_and_typos_are_not(database, tmp_path):
    path = tmp_path / "cards.sqlite"
    path.write_bytes(database.path.read_bytes())
    (tmp_path / "aliases.json").write_text(json.dumps({"bayo, irritable instructor": "Opt", "nobody": None}))
    local = CardDatabase(path)
    assert local.alias("Bayo, Irritable Instructor").name == "Opt" and local.alias("Nobody") is None
    assert local.alias("Sol Rign", online=True) is None   # close to a real name: reported as a typo, never asked about
    deck = resolve(parse_decklist("1 Bayo, Irritable Instructor\n98 Island\n\n1 Talrand, Sky Summoner\n"), local)
    assert deck.aliases == (("Bayo, Irritable Instructor", "Opt"),) and not deck.unknown and validate_deck(deck, local) == []


def test_two_copies_of_the_commander_are_counted_and_refused(database):
    assert codes("99 Island\n\n2 Talrand, Sky Summoner\n", database) == ["deck_size", "singleton"]


def test_mana_spent_on_ramp_is_not_spent_again_on_the_commander(database):
    from fcsim.workshop import shuffle
    deck = resolve(parse_decklist("1 Sol Ring\n98 Island\n\n1 Talrand, Sky Summoner\n"), database)   # Talrand costs four
    cards = [shuffle.SimCard.of(card, deck.identity) for card in deck.library()]
    ring, island = next(c for c in cards if c.name == "Sol Ring"), next(c for c in cards if c.name == "Island")
    assert shuffle._payable(4, (), [island, island, ring], spent=0)
    assert not shuffle._payable(4, (), [island, island, ring], spent=1)     # 4 mana in play, 1 already used on the ring
    assert shuffle.simulate(deck, trials=50, turns=4, seed=2)["commanders"][0]["mana_value"] == 4


def test_an_edhrec_average_deck_page_becomes_an_mtgo_list(database, tmp_path):
    from fcsim.cards import edhrec
    page = {"deck": {"commander": ["Talrand, Sky Summoner"], "cards": {"Artifact": [["Sol Ring", 1]], "Basic": [["Island", 98]]}}}
    (tmp_path / "talrand-sky-summoner.json").write_text(json.dumps(page))
    text = edhrec.average_deck("Talrand, Sky Summoner", cache_dir=tmp_path)       # from the cache: no network
    assert text == "98 Island\n1 Sol Ring\n\n1 Talrand, Sky Summoner\n" and codes(text, database) == []
    assert edhrec.slug("Lim-Dûl's Vault") == "lim-duls-vault"
    with pytest.raises(CardsError, match="no deck"):
        edhrec.deck_text({"deck": {}})


def test_random_opponents_are_drawn_from_the_popular_list_without_the_excluded(tmp_path):
    from fcsim.cards.edhrec import average_deck, popular_commanders, random_commanders

    views = [{"name": name, "sanitized": slug, "num_decks": 1000 - index} for index, (name, slug) in enumerate(
        [("Fire Lord Zuko", "fire-lord-zuko"), ("Krenko, Mob Boss", "krenko-mob-boss"), ("Edgar Markov", "edgar-markov"),
         ("Ojer Axonil, Deepest Might // Temple of Power", "ojer-axonil-deepest-might"), ("The Ur-Dragon", "the-ur-dragon")])]
    (tmp_path / "popular-year.json").write_text(json.dumps({"container": {"json_dict": {"cardlists": [{"cardviews": views}]}}}))
    assert [c["name"] for c in popular_commanders(cache_dir=tmp_path)][:2] == ["Fire Lord Zuko", "Krenko, Mob Boss"]
    drawn = random_commanders(3, seed=1, exclude=("Fire Lord Zuko", "Edgar Markov"), cache_dir=tmp_path)
    assert len({c["name"] for c in drawn}) == 3 and not {"Fire Lord Zuko", "Edgar Markov"} & {c["name"] for c in drawn}
    assert drawn == random_commanders(3, seed=1, exclude=("Fire Lord Zuko", "Edgar Markov"), cache_dir=tmp_path)   # a seed repeats the draw
    # A two-faced commander's page goes by EDHREC's own name for it, not by the card's full name.
    (tmp_path / "ojer-axonil-deepest-might.json").write_text(json.dumps({"deck": {"cards": {"lands": [["Mountain", 99]]},
                                                                                  "commander": ["Ojer Axonil, Deepest Might // Temple of Power"]}}))
    assert average_deck("Ojer Axonil, Deepest Might // Temple of Power", cache_dir=tmp_path, page_slug="ojer-axonil-deepest-might").startswith("99 Mountain")


def test_cards_are_searched_in_scryfalls_syntax_over_the_local_data(database, capsys):
    from fcsim.cards.search import render, search

    def names(query, **options):
        return [card["name"] for card in search(query, database, **options)["cards"]]
    assert names("o:counter t:instant id<=u") == ["Counterspell"]
    assert names('o:"draw a card" mv<=1') == ["Opt"] and set(names("t:instant -o:counter id<=u mv<=2")) == {"Opt", "Cyclonic Rift"}
    assert set(names("kw:partner")) >= {"Thrasios, Triton Hero", "Tymna the Weaver"} and names("id=gu is:commander") == ["Thrasios, Triton Hero"]
    assert names("o:/search your library for (a|up to two) basic/") == ["Cultivate", "Evolving Wilds"] or "Cultivate" in names("o:/search your library for/")
    assert "Shorikai, Genesis Engine" in names("is:commander t:vehicle") and "Raised by Giants" not in names("is:commander")   # who may lead a deck, as `deck check` has it
    assert "Black Lotus" not in names("lotus") and names("lotus include:illegal") == ["Black Lotus"] and names("banned:commander include:illegal") == ["Black Lotus"]
    assert names("t:land produces:u -t:basic order:name")[0] == "Command Tower"
    assert names("wrath or armageddon order:name") == ["Armageddon", "Wrath of God"]
    ranked = search("t:creature", database)["cards"]
    assert [c["edhrec_rank"] for c in ranked if c["edhrec_rank"]] == sorted(c["edhrec_rank"] for c in ranked if c["edhrec_rank"])   # most played first
    assert "card(s) for `o:counter`" in render(search("o:counter", database)) and "Counter target spell." in render(search("o:counter", database))
    for wrong in ("foo:bar", "mv<=cheap", "id:purple", "is:pretty", "order:beauty t:land"):
        with pytest.raises(CardsError):
            search(wrong, database)   # a term it does not understand is refused, never ignored
    with pytest.raises(CardsError, match="every card"):
        search("order:name", database)


def test_a_search_for_a_deck_stays_in_its_colours_and_leaves_out_what_it_runs(database, tmp_path, capsys, monkeypatch):
    from fcsim.cli import main
    deck = tmp_path / "talrand.txt"
    deck.write_text("98 Island\n1 Opt\n\n1 Talrand, Sky Summoner\n", encoding="utf-8")
    monkeypatch.setenv("FCSIM_DATA", str(tmp_path / "data"))   # put back afterwards as it was, set or not: later tests may need it
    (tmp_path / "data" / "scryfall").mkdir(parents=True)
    import shutil
    shutil.copy(database.path, tmp_path / "data" / "scryfall" / "cards.sqlite")
    assert main(["cards", "search", "t:instant", "--deck", str(deck), "--names"]) == 0
    listed = capsys.readouterr().out.split()
    assert "Counterspell" in listed and "Opt" not in listed and "Swords" not in listed      # blue only, and not what it already has
    assert main(["cards", "search", "t:instant or t:sorcery", "--deck", str(deck), "--limit", "1", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    blue = {card.name for card in database.all_cards() if card.legality == "legal" and {"Instant", "Sorcery"} & set(card.types) and set(card.color_identity) <= {"U"}}
    assert found["total"] == len(blue - {"Opt"}) and len(found["cards"]) == 1               # on both sides of an `or`, and counted without what it runs


def test_a_second_search_does_not_parse_every_card_again(database, monkeypatch):
    from fcsim.cards import model
    from fcsim.cards.search import search
    fresh, parsed = CardDatabase(database.path), []
    real = model.Card.from_dict.__func__
    monkeypatch.setattr(model.Card, "from_dict", classmethod(lambda cls, data: parsed.append(data["name"]) or real(cls, data)))
    first = search("t:instant", fresh)
    assert len(parsed) == 40
    assert search("t:instant", fresh) == first and search("o:counter", fresh)["total"] >= 1 and len(parsed) == 40   # parsed once per database


def _card(name, text, *, type_line="Artifact", cost="", produced=(), **more):
    from fcsim.cards.model import Card
    return Card.from_scryfall({"oracle_id": name, "name": name, "oracle_text": text, "type_line": type_line, "mana_cost": cost,
                               "cmc": sum(int(s) if s.isdigit() else 1 for s in cost.strip("{}").split("}{") if s),
                               "produced_mana": list(produced), **more})


@pytest.mark.parametrize(("name", "text", "type_line", "produced", "expected"), [
    # A filter land and a Signet turn one mana into two: a net of one, where counting the symbols after "Add" said two.
    ("Skycloud Expanse", "{1}, {T}: Add {W}{U}.", "Land", "WU", ("UW", 1)),
    ("Izzet Signet", "{1}, {T}: Add {U}{R}.", "Artifact", "UR", ("RU", 1)),
    ("Sol Ring", "{T}: Add {C}{C}.", "Artifact", "C", ("C", 2)),
    ("Simic Growth Chamber", "This land enters tapped.\nWhen this land enters, return a land you control to its owner's hand.\n{T}: Add {G}{U}.", "Land", "GU", ("GU", 2)),
    ("Gilded Lotus", "{T}: Add three mana of any one color.", "Artifact", "WUBRG", ("BGRUW", 3)),
    ("Prairie Stream", "({T}: Add {W} or {U}.)\nThis land enters tapped unless you control two or more basic lands.", "Land — Plains Island", "WU", ("UW", 1)),
    ("Dryad Arbor", '(This land isn\'t a spell, it\'s affected by summoning sickness, and it has "{T}: Add {G}.")', "Land Creature — Forest Dryad", "G", ("G", 1)),
    ("Talisman of Conviction", "{T}: Add {C}.\n{T}: Add {R} or {W}. This artifact deals 1 damage to you.", "Artifact", "CRW", ("CRW", 1)),
    # "If this creature has a +1/+1 counter on it, add three mana of that type instead" is not what tapping it gives as it stands.
    ("Incubation Druid", "{T}: Add one mana of any type that a land you control could produce. If this creature has a +1/+1 counter on it, "
                         "add three mana of that type instead.\n{3}{G}{G}: Adapt 3.", "Creature — Elf Druid", "WUBRG", ("BGRUW", 1)),
    ("Marwyn, the Nurturer", "Whenever another Elf you control enters, put a +1/+1 counter on Marwyn.\n{T}: Add an amount of {G} equal to Marwyn's power.",
     "Legendary Creature — Elf Druid", "G", ("G", 1)),
    ("Temple of the False God", "{T}: Add {C}{C}. Activate only if you control five or more lands.", "Land", "C", ("C", 1)),
    ("Urborg, Tomb of Yawgmoth", "Each land is a Swamp in addition to its other land types.", "Legendary Land", "B", ("B", 1)),
    ("Opal Palace", "{T}: Add {C}.\n{1}, {T}: Add one mana of any color in your commander's color identity.", "Land", "WUBRGC", ("C", 1)),
    # Mana that comes from a trigger, a sacrifice, another permanent's tapping, or an ability the card grants is not a source to tap.
    ("Fire Lord Zuko", "Firebending X, where X is Fire Lord Zuko's power. (Whenever this creature attacks, add X {R}. This mana lasts until end of combat.)",
     "Legendary Creature — Human Noble Ally", "R", None),
    ("Savage Ventmaw", "Flying\nWhenever this creature attacks, add {R}{R}{R}{G}{G}{G}.", "Creature — Dragon", "RG", None),
    ("Lotus Petal", "{T}, Sacrifice this artifact: Add one mana of any color.", "Artifact", "WUBRG", None),
    ("Springleaf Drum", "{T}, Tap an untapped creature you control: Add one mana of any color.", "Artifact", "WUBRG", None),
    ("Cryptolith Rite", 'Creatures you control have "{T}: Add one mana of any color."', "Enchantment", "WUBRG", None),
    ("Big Score", 'Draw two cards and create two Treasure tokens. (They\'re artifacts with "{T}, Sacrifice this token: Add one mana of any color.")', "Instant", "WUBRG", None),
    ("Evolving Wilds", "{T}, Sacrifice this land: Search your library for a basic land card, put it onto the battlefield tapped, then shuffle.", "Land", "", None),
])
def test_what_a_card_taps_for_is_read_from_its_abilities(name, text, type_line, produced, expected):
    card = _card(name, text, type_line=type_line, produced=produced)
    source, facts = card.tap_source, card.table_facts()
    assert (source and ("".join(source["colors"]), source["amount"])) == expected
    assert (facts["produces"], facts["mana_amount"]) == ((list(expected[0]), expected[1]) if expected else ([], 1))   # what the table is told


@pytest.mark.parametrize(("name", "text", "type_line", "produced", "amount", "unrestricted", "restriction", "free_colors", "spells"), [
    ("Myr Reservoir", "{T}: Add {C}{C}. Spend this mana only to cast Myr spells or activate abilities of Myr.\n{3}, {T}: Return target Myr card from your "
                      "graveyard to your hand.", "Artifact", "C", 2, 0, "Spend this mana only to cast Myr spells or activate abilities of Myr.", "", [["Myr"]]),
    ("Jegantha, the Wellspring", "{T}: Add {W}{U}{B}{R}{G}. This mana can't be spent to pay generic mana costs.", "Legendary Creature — Elemental Elk", "WUBRG",
     5, 0, "This mana can't be spent to pay generic mana costs.", "", []),
    # One ability for anything and a bigger one for Lessons alone: two at most, one that pays for whatever is cast.
    ("Hermitic Herbalist", "{T}: Add one mana of any color.\n{T}: Add two mana in any combination of colors. Spend this mana only to cast Lesson spells.",
     "Creature — Human Druid", "WUBRG", 2, 1, "Spend this mana only to cast Lesson spells.", "BGRUW", [["Lesson"]]),
    # One mana either way, but only the colorless pays for anything: the colors are for one creature type, which no type line shows.
    ("Unclaimed Territory", "As this land enters, choose a creature type.\n{T}: Add {C}.\n{T}: Add one mana of any color. Spend this mana only to cast a creature "
                            "spell of the chosen type.", "Land", "WUBRGC", 1, 1, "Spend this mana only to cast a creature spell of the chosen type.", "C", []),
    ("Brass Infiniscope", "{T}: Add {C}{C}. When you next cast a spell with {X} in its mana cost this turn, you draw a card and gain half X life, rounded down.",
     "Artifact", "C", 2, 2, None, "C", []),
    ("Sol Ring", "{T}: Add {C}{C}.", "Artifact", "C", 2, 2, None, "C", []),
])
def test_mana_that_pays_only_for_some_things_is_said_to(name, text, type_line, produced, amount, unrestricted, restriction, free_colors, spells):
    card = _card(name, text, type_line=type_line, produced=produced)
    source, told = card.tap_source, card.table_facts()
    assert (source["amount"], source["unrestricted"], source["restriction"]) == (amount, unrestricted, restriction)
    assert ("".join(source["unrestricted_colors"]), source["restricted_to"]) == (free_colors, spells)
    assert told["mana_amount"] == amount                                                                      # generous still, and now it says so, as data
    # The table is given the abilities themselves, each saying whether its mana is restricted, in which words, and to which kinds of spell.
    assert told["mana"] == card.mana_abilities and [(a["restriction"], a["spells"]) for a in told["mana"] if a["restricted"]] == ([(restriction, spells)] if restriction else [])
    free = [a for a in told["mana"] if not a["restricted"]]
    assert max([0, *(len(a["makes"]) for a in free)]) == unrestricted and {color for a in free for color in a["colors"]} == set(free_colors)
    # The shuffle, which asks whether a deck's cards can be cast, counts a rock for the mana that pays for any of them.
    sim = SimCard.of(card, frozenset("WUBRG"))
    assert (sim.kind, sim.amount) == (("other", 1) if not unrestricted else (sim.kind, unrestricted if "Land" not in type_line else amount))


def test_a_mana_abilitys_cost_is_parted_at_its_commas_and_not_inside_the_cards_own_name_and_energy_is_no_mana():
    """Two things the reader of an activated ability's cost had right and the reader of a mana ability's had not: a
    cost was split at the comma in "Sacrifice Zed, the Lamp", which left two parts nobody could pay, and {E} in "Pay
    {E}" was counted as one mana put in, so that Aether Hub's coloured mana came to a net of none."""
    from fcsim.cards.model import mana_abilities
    hub = mana_abilities("{T}: Add {C}.\n{T}, Pay {E}: Add one mana of any color.", "Land", ("W", "U", "B", "R", "G", "C"), name="Aether Hub")[1]
    assert (hub["mana_in"], hub["net"], hub["owed"], hub["steady"]) == (0, 1, ["Pay {E}"], False) and hub["price"]["owed"] == ["Pay {E}"]
    paid = mana_abilities("{E}{E}, {T}: Add {G}{G}.", "Artifact", ("G",), name="A Made-Up Engine")[0]      # energy written as symbols alone is still no mana
    assert (paid["mana_in"], paid["owed"], paid["steady"], paid["price"]["mana"]) == (0, ["{E}{E}"], False, "")
    lamp = mana_abilities("{1}, {T}, Sacrifice Zed, the Lamp: Add {C}{C}{C}.", "Legendary Artifact", ("C",), name="Zed, the Lamp")[0]
    assert (lamp["sacrifice"], lamp["owed"], lamp["mana_in"], lamp["net"]) == (True, [], 1, 2) and lamp["price"]["sacrifice"] and lamp["price"]["owed"] == []
    short = mana_abilities("{T}, Sacrifice Zed: Add {C}.", "Legendary Artifact", ("C",), name="Zed, the Lamp")[0]   # a card's short name for itself
    assert short["sacrifice"] and short["owed"] == [] and short["price"]["sacrifice"]
    signet = mana_abilities("{1}, {T}: Add {U}{R}.", "Artifact", ("U", "R"), name="Izzet Signet")[0]
    assert (signet["mana_in"], signet["net"], signet["owed"], signet["steady"]) == (1, 1, [], True)


def test_the_shuffle_reads_mana_the_same_way_and_not_an_opponents(database):
    from fcsim.workshop.static import is_mana_source, produced_colors
    wub = frozenset("WUB")
    expanse = _card("Skycloud Expanse", "{1}, {T}: Add {W}{U}.", type_line="Land", produced="WU")
    assert SimCard.of(expanse, wub).amount == 1 and SimCard.of(database.get("Sol Ring"), wub).amount == 2
    palace = _card("Opal Palace", "{T}: Add {C}.\n{1}, {T}: Add one mana of any color in your commander's color identity.", type_line="Land", produced="WUBRGC")
    assert produced_colors(palace, wub) == {"W", "U", "B", "C"} and SimCard.of(palace, wub).amount == 1   # a filter: another color, no more mana
    zuko = _card("Fire Lord Zuko", "Firebending X, where X is Fire Lord Zuko's power. (Whenever this creature attacks, add X {R}.)",
                 type_line="Legendary Creature — Human Noble Ally", cost="{R}{W}{B}", produced="R")
    assert not is_mana_source(zuko) and SimCard.of(zuko, frozenset("RWB")).kind == "other" and "ramp" not in roles(zuko)


def test_ramp_is_mana_for_the_caster_and_a_thriving_land_enters_tapped(database):
    from fcsim.workshop import shuffle
    wub = frozenset("WUB")
    # Path to Exile and An Offer You Can't Refuse give their land and their Treasures to an opponent.
    path = _card("Path to Exile", "Exile target creature. Its controller may search their library for a basic land card, put that card onto the "
                                  "battlefield tapped, then shuffle.", type_line="Instant", cost="{W}")
    offer = _card("An Offer You Can't Refuse", 'Counter target noncreature spell. Its controller creates two Treasure tokens. (They\'re artifacts with '
                                               '"{T}, Sacrifice this token: Add one mana of any color.")', type_line="Instant", cost="{U}", produced="WUBRG")
    score = _card("Big Score", "As an additional cost to cast this spell, discard a card.\nDraw two cards and create two Treasure tokens.",
                  type_line="Instant", cost="{3}{R}", produced="WUBRG")
    assert "ramp" not in roles(path) and "ramp" not in roles(offer) and "ramp" in roles(score) and roles(database.get("Cultivate")) == {"ramp"}
    assert [SimCard.of(card, wub).kind for card in (path, offer, score, database.get("Cultivate"))] == ["other", "other", "other", "ramp_spell"]
    # A Thriving land always enters tapped: "As it enters, choose a color" is no condition on that. A shock land's is.
    thriving = _card("Thriving Isle", "This land enters tapped. As it enters, choose a color other than blue.\n{T}: Add {U} or one mana of the chosen color.",
                     type_line="Land", produced="WUBRG")
    shock = _card("Hallowed Fountain", "({T}: Add {W} or {U}.)\nAs this land enters, you may pay 2 life. If you don't, it enters tapped.",
                  type_line="Land — Plains Island", produced="WU")
    reveal = _card("Port Town", "As this land enters, you may reveal a Plains or Island card from your hand. If you don't, this land enters tapped.\n"
                                "{T}: Add {W} or {U}.", type_line="Land", produced="WU")
    assert SimCard.of(thriving, wub).tapped and not SimCard.of(shock, wub).tapped and not SimCard.of(reveal, wub).tapped
    # A hybrid symbol is paid by either of its colors, not by one source of each.
    hybrid = SimCard.of(_card("Kitchen Finks", "Persist", type_line="Creature — Ouphe", cost="{1}{G/W}{G/W}"), frozenset("GW"))
    plains = SimCard.of(_card("Plains", "({T}: Add {W}.)", type_line="Basic Land — Plains", produced="W"), frozenset("GW"))
    assert shuffle._payable(3, hybrid.pips, [plains] * 3, 0) and not shuffle._payable(3, hybrid.pips, [SimCard.of(database.get("Island"), wub)] * 3, 0)
    # What the policy says of the last hand kept is what the code does: three mulligans, the first of them free, leave five cards.
    assert shuffle._keeps([], 3) and not shuffle._keeps([], 2) and len(shuffle._bottom([plains] * 7, 3 - 1)) == 5 and "always keep at 5 cards" in shuffle.POLICY[0]


@pytest.mark.parametrize(("sentence", "kinds"), [
    ("Spend this mana only to cast Dwarf, Equipment, and Saga spells.", [["Dwarf"], ["Equipment"], ["Saga"]]),
    ("Spend this mana only to cast an Elf creature spell.", [["Elf", "creature"]]),
    ("Spend this mana only to cast instant and/or sorcery spells.", [["instant"], ["sorcery"]]),
    ("Spend this mana only to cast an Elemental spell or a Chandra planeswalker spell.", [["Elemental"], ["Chandra", "planeswalker"]]),
    ("Spend this mana only to foretell a card from your hand or cast an instant or sorcery spell.", [["instant"], ["sorcery"]]),
    ("Spend this mana only to cast a creature spell of the chosen type or a legendary creature spell.", [["legendary", "creature"]]),
    # Narrowed by something no type line shows, or not about casting at all: nothing is certain.
    ("Spend this mana only to cast creature spells with mana value 4 or greater or creature spells with {X} in their mana costs.", []),
    ("Spend this mana only to cast noncreature spells.", []), ("Spend this mana only to cast spells from your graveyard.", []),
    ("Spend this mana only to cast colorless Eldrazi spells or activate abilities of colorless Eldrazi.", []),
    ("Spend this mana only to activate abilities.", []), ("This mana can't be spent to cast nonartifact spells.", []),
])
def test_the_kinds_of_spell_a_restriction_is_certain_to_allow_are_read_as_type_line_words(sentence, kinds):
    from fcsim.cards.model import restricted_to
    assert restricted_to(sentence) == kinds


@pytest.mark.parametrize(("text", "ways"), [
    ("As an additional cost to cast this spell, sacrifice a creature.\nSearch your library for two cards.", [{"sacrifice": 1, "types": [["creature"]]}]),
    ("As an additional cost to cast this spell, sacrifice an artifact or creature.", [{"sacrifice": 1, "types": [["artifact"], ["creature"]]}]),
    ("As an additional cost to cast this spell, sacrifice a creature or pay {3}{B}.", [{"sacrifice": 1, "types": [["creature"]]}, {"unknown": True}]),
    ("As an additional cost to cast this spell, sacrifice a creature or discard a card.", [{"sacrifice": 1, "types": [["creature"]]}, {"discard": 1, "types": []}]),
    ("As an additional cost to cast this spell, sacrifice two Goblins.", [{"sacrifice": 2, "types": [["Goblin"]]}]),
    ("As an additional cost to cast this spell, sacrifice a permanent.", [{"sacrifice": 1, "types": []}]),
    ("As an additional cost to cast this spell, discard two cards.", [{"discard": 2, "types": []}]),
    ("As an additional cost to cast this spell, discard a land card.", [{"discard": 1, "types": [["land"]]}]),
    ("As an additional cost to cast this spell, pay 4 life.", [{"life": 4}]),
    ("As an additional cost to cast this spell, discard X cards.", [{"discard": 0, "types": []}]),                  # X can be none
    # Not something a board shows: a graveyard, a kind told by more than its types.
    ("As an additional cost to cast this spell, exile a creature card from your graveyard.", [{"unknown": True}]),
    ("As an additional cost to cast this spell, sacrifice a creature that dealt damage this turn.", [{"unknown": True}]),
    ("As an additional cost to cast this spell, sacrifice a nonland permanent.", [{"unknown": True}]),
])
def test_an_additional_cost_is_read_as_ways_a_board_can_be_checked_for(text, ways):
    from fcsim.cards.model import additional_cost
    cost = additional_cost(text)
    assert cost["ways"] == ways and text.startswith(f"As an additional cost to cast this spell, {cost['text']}.")
    assert _card("Intent", text, type_line="Sorcery").table_facts()["additional_cost"] == cost


def test_a_card_with_no_additional_cost_or_an_optional_one_has_none():
    from fcsim.cards.model import additional_cost
    assert additional_cost("Draw two cards.") is None and additional_cost("As an additional cost to cast this spell, you may sacrifice an artifact.") is None
    assert _card("Sol Ring", "{T}: Add {C}{C}.", type_line="Artifact").table_facts()["additional_cost"] is None


STATION = "Station (Tap another creature you control: Put charge counters equal to its power on this Spacecraft. Station only as a sorcery. It's an artifact creature at {n}+.)"
# Each as `fcsim cards show` gives it.
STRIATED = {
    "Hearthhull, the Worldseed": dict(text=STATION.format(n=8) + "\n2+ | {1}, {T}, Sacrifice a land: Draw two cards. You may play an additional land this turn.\n8+ | Flying, vigilance, "
                                      "haste\nWhenever you sacrifice a land, each opponent loses 2 life.", type_line="Legendary Artifact — Spacecraft", keywords=["Station"], power="6", toughness="7"),
    "Exploration Broodship": dict(text=STATION.format(n=8) + "\n3+ | You may play an additional land on each of your turns.\n8+ | Flying\nOnce during each of your turns, you may cast a "
                                  "permanent spell from your graveyard by sacrificing a land in addition to paying its other costs.", type_line="Artifact — Spacecraft", keywords=["Station"]),
    "The Seriema": dict(text="When The Seriema enters, search your library for a legendary creature card, reveal it, put it into your hand, then shuffle.\n" + STATION.format(n=7)
                        + "\n7+ | Flying\nOther tapped legendary creatures you control have indestructible.", type_line="Legendary Artifact — Spacecraft", keywords=["Station"]),
    "Uthros Research Craft": dict(text=STATION.format(n=12) + "\n3+ | Whenever you cast an artifact spell, draw a card. Put a charge counter on this Spacecraft.\n12+ | Flying\nThis "
                                  "Spacecraft gets +1/+0 for each artifact you control.", type_line="Artifact — Spacecraft", keywords=["Station"]),
    "Student of Warfare": dict(text="Level up {W} ({W}: Put a level counter on this. Level up only as a sorcery.)\nLEVEL 2-6\n3/3\nFirst strike\nLEVEL 7+\n4/4\nDouble strike",
                               type_line="Creature — Human Knight", keywords=["First strike", "Level Up", "Double strike"], power="1", toughness="1"),
    "Joraga Treespeaker": dict(text="Level up {1}{G} ({1}{G}: Put a level counter on this. Level up only as a sorcery.)\nLEVEL 1-4\n1/2\n{T}: Add {G}{G}.\nLEVEL 5+\n1/4\nElves you "
                               "control have \"{T}: Add {G}{G}.\"", type_line="Creature — Elf Druid", keywords=["Level Up"], produced="G", power="1", toughness="1"),
    "Hada Spy Patrol": dict(text="Level up {2}{U} ({2}{U}: Put a level counter on this. Level up only as a sorcery.)\nLEVEL 1-2\n2/2\nThis creature can't be blocked.\nLEVEL 3+\n3/3\n"
                            "Shroud (This creature can't be the target of spells or abilities.)\nThis creature can't be blocked.", type_line="Creature — Human Rogue",
                            keywords=["Shroud", "Level Up"], power="1", toughness="1"),
    "Stormchaser's Talent": dict(text="(Gain the next level as a sorcery to add its ability.)\nWhen this Class enters, create a 1/1 blue and red Otter creature token with prowess.\n"
                                 "{3}{U}: Level 2\nWhen this Class becomes level 2, return target instant or sorcery card from your graveyard to your hand.\n{5}{U}: Level 3\n"
                                 "Whenever you cast an instant or sorcery spell, create a 1/1 blue and red Otter creature token with prowess.", type_line="Enchantment — Class"),
    "Diviner's Portent": dict(text="Roll a d20 and add the number of cards in your hand.\n1—14 | Draw X cards.\n15+ | Scry X, then draw X cards.", type_line="Instant", keywords=["Scry"]),
}


def striated(name: str):
    return _card(name, **STRIATED[name])


def test_a_levels_abilities_are_read_under_the_level_so_that_none_can_be_taken_for_one_the_card_always_has():
    """In one game the auditor read Hearthhull's last line, printed after its 8+ station symbol, as an ability it always had
    (rules 721.2 and 721.4 make it part of that level), and the finding decided the game, became a lesson and a hook."""
    hearthhull = striated("Hearthhull, the Worldseed")
    assert hearthhull.reading() == [
        STATION.format(n=8), "With 2 or more charge counters on it, it has: \"{1}, {T}, Sacrifice a land: Draw two cards. You may play an additional land this turn.\"",
        "With 8 or more charge counters on it, it has: \"Flying, vigilance, haste\" and \"Whenever you sacrifice a land, each opponent loses 2 life.\""]
    assert hearthhull.read == " ".join(hearthhull.reading()) and "\n8+ | Flying, vigilance, haste\nWhenever" in hearthhull.text      # the text code parses is as it was
    assert striated("Exploration Broodship").reading()[1:] == [
        "With 3 or more charge counters on it, it has: \"You may play an additional land on each of your turns.\"",
        "With 8 or more charge counters on it, it has: \"Flying\" and \"Once during each of your turns, you may cast a permanent spell from your graveyard by sacrificing a land in "
        "addition to paying its other costs.\""]
    seriema = striated("The Seriema").reading()        # what is printed before the first station symbol is treated normally (rule 721.4)
    assert seriema[0].startswith("When The Seriema enters, search your library") and seriema[1] == STATION.format(n=7) and len(seriema) == 3
    assert seriema[2] == "With 7 or more charge counters on it, it has: \"Flying\" and \"Other tapped legendary creatures you control have indestructible.\""
    assert striated("Uthros Research Craft").reading()[1:] == [
        "With 3 or more charge counters on it, it has: \"Whenever you cast an artifact spell, draw a card. Put a charge counter on this Spacecraft.\"",
        "With 12 or more charge counters on it, it has: \"Flying\" and \"This Spacecraft gets +1/+0 for each artifact you control.\""]
    # A leveler's level has its power and toughness too (rule 711.2), and a Class's level its bar (rule 716.2a).
    assert striated("Student of Warfare").reading()[1:] == ["With 2 to 6 level counters on it, it is 3/3 and has: \"First strike\".",
                                                            "With 7 or more level counters on it, it is 4/4 and has: \"Double strike\"."]
    assert striated("Stormchaser's Talent").reading()[2:] == [
        "{3}{U}: Level 2. At level 2 or greater, it has: \"When this Class becomes level 2, return target instant or sorcery card from your graveyard to your hand.\"",
        "{5}{U}: Level 3. At level 3 or greater, it has: \"Whenever you cast an instant or sorcery spell, create a 1/1 blue and red Otter creature token with prowess.\""]
    portent = striated("Diviner's Portent")            # a die's table has lines that begin like a station symbol, and is no station card
    assert portent.reading() == portent.text.splitlines() and "levels" not in portent.table_facts()


def test_what_a_card_has_only_at_a_level_is_told_to_the_table_by_level_and_not_as_what_it_always_has():
    student = striated("Student of Warfare").table_facts()
    assert student["keywords"] == ["Level Up"] and (student["power"], student["toughness"]) == ("1", "1")
    assert [(level["counter"], level["min"], level["max"], level["keywords"], level["power"], level["toughness"]) for level in student["levels"]] == [
        ("level", 2, 6, ["First strike"], "3", "3"), ("level", 7, None, ["Double strike"], "4", "4")]
    joraga = striated("Joraga Treespeaker")
    assert joraga.mana_abilities == [] and joraga.tap_source is None and [a["text"] for a in joraga.table_facts()["levels"][0]["mana"]] == ["{T}: Add {G}{G}."]
    patrol = striated("Hada Spy Patrol").table_facts()
    assert not patrol["combat"]["unblockable"] and [level["combat"]["unblockable"] for level in patrol["levels"]] == [True, True] and patrol["keywords"] == ["Level Up"]
    hearthhull = striated("Hearthhull, the Worldseed").table_facts()
    assert [(level["counter"], level["min"], level["keywords"]) for level in hearthhull["levels"]] == [("charge", 2, []), ("charge", 8, ["Flying", "Vigilance", "Haste"])]
    assert [level["counter"] for level in striated("Stormchaser's Talent").table_facts()["levels"]] == [None, None]      # a Class's level is no counter the table can count


def test_legality_error_identifies_its_snapshot(database):
    from dataclasses import replace
    from fcsim.cards.validate import Deck

    newer = replace(database.get("Opt"), legality="not_legal")
    deck = Deck((database.get("Talrand, Sky Summoner"),), ((newer, 1), (database.get("Island"), 98)))
    issue, = validate_deck(deck, database)
    assert issue.code == "not_legal" and "2026-09-20" in issue.message and "fcsim cards update" in issue.message


def test_one_database_answers_several_threads_at_once(database):
    """Batches played at once load their decks from one database: lookups from several threads must not share a
    statement on its one connection, which failed decks at random as unrecognized."""
    import threading

    fresh = CardDatabase(database.path)
    names = sorted({card.name for card in database.all_cards()})[:200]
    wrong: list[str] = []
    start = threading.Barrier(8)

    def look(part: list[str]) -> None:
        start.wait()
        for _ in range(5):
            wrong.extend(name for name in part if (card := fresh.find(name)) is None or card.name != name)
            fresh._cache.clear()

    threads = [threading.Thread(target=look, args=(names[i::8],)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert wrong == []
