"""Tests for the official December 14, 2026 WotC Commander Brackets rules and Game Changers list."""

from __future__ import annotations

import pytest

from fcsim.cards import (
    BRACKET_NAMES,
    BRACKET_RULES_DATE,
    GAME_CHANGERS,
    GAME_CHANGERS_BY_CATEGORY,
    PERMANENT_FAST_MANA,
    Card,
    Deck,
    Face,
    classify_bracket,
    fits_bracket,
    game_changer_category,
    is_game_changer,
    is_permanent_fast_mana,
)
from fcsim.workshop.static import analyze, roles


def _make_card(
    name: str,
    *,
    type_line: str = "Sorcery",
    mana_cost: str = "{2}",
    mana_value: float = 2.0,
    oracle_text: str = "",
    color_identity: tuple[str, ...] = (),
    game_changer: bool = False,
) -> Card:
    return Card(
        oracle_id=f"test-{name.lower().replace(' ', '-')}",
        name=name,
        layout="normal",
        mana_cost=mana_cost,
        mana_value=mana_value,
        type_line=type_line,
        color_identity=color_identity,
        keywords=(),
        produced_mana=(),
        legality="legal",
        game_changer=game_changer,
        faces=(Face(name=name, mana_cost=mana_cost, type_line=type_line, oracle_text=oracle_text),),
    )


def test_official_dec_14_2026_constants_and_counts():
    assert BRACKET_RULES_DATE == "2026-12-14"
    assert BRACKET_NAMES == {
        1: "Exhibition",
        2: "Battlecruiser",
        3: "Clash",
        4: "High-Power",
        5: "Unlimited",
    }
    expected_counts = {
        "disruption": 17,
        "tutors": 15,
        "resource_advantage": 11,
        "permanent_fast_mana": 12,
        "combo_pieces": 4,
    }
    assert set(GAME_CHANGERS_BY_CATEGORY) == set(expected_counts)
    for category, count in expected_counts.items():
        assert len(GAME_CHANGERS_BY_CATEGORY[category]) == count

    # All categories are mutually disjoint and sum to exactly 59 cards.
    all_listed = [card for cards in GAME_CHANGERS_BY_CATEGORY.values() for card in cards]
    assert len(all_listed) == 59
    assert len(GAME_CHANGERS) == 59
    assert PERMANENT_FAST_MANA == GAME_CHANGERS_BY_CATEGORY["permanent_fast_mana"]
    assert len(PERMANENT_FAST_MANA) == 12


@pytest.mark.parametrize(("name", "expected_category"), [
    # Spot-check every category, especially Dec 14, 2026 additions.
    ("Cyclonic Rift", "disruption"),
    ("Tergrid, God of Fright", "disruption"),
    ("The Tabernacle at Pendrell Vale", "disruption"),
    ("Entomb", "tutors"),
    ("Demonic Consultation", "tutors"),
    ("Tainted Pact", "tutors"),
    ("Griselbrand", "resource_advantage"),
    ("Sylvan Primordial", "resource_advantage"),
    ("Mana Drain", "resource_advantage"),
    ("Rhystic Study", "resource_advantage"),
    ("Ancient Tomb", "permanent_fast_mana"),
    ("Gemstone Caverns", "permanent_fast_mana"),
    ("Mox Amber", "permanent_fast_mana"),
    ("Mox Opal", "permanent_fast_mana"),
    ("Displacer Kitten", "combo_pieces"),
    ("Thassa's Oracle", "combo_pieces"),
    ("Underworld Breach", "combo_pieces"),
    ("Ad Nauseam", "combo_pieces"),
])
def test_game_changer_categories(name: str, expected_category: str):
    assert game_changer_category(name) == expected_category
    assert is_game_changer(name) is True
    assert is_permanent_fast_mana(name) is (expected_category == "permanent_fast_mana")


@pytest.mark.parametrize("name", [
    # Explicitly NOT on the list or removed on Dec 14, 2026.
    "Sol Ring",
    "Biorhythm",
    "Coalition Victory",
    "Consecrated Sphinx",
    "Panoptic Mirror",
    "Island",
    "Arcane Signet",
    "",
    "   ",
])
def test_non_game_changers_and_dec_14_removals(name: str):
    assert game_changer_category(name) is None
    assert is_game_changer(name) is False
    assert is_permanent_fast_mana(name) is False


def test_lookup_is_case_insensitive_handles_quotes_and_dfc_names():
    assert game_changer_category("rhystic study") == "resource_advantage"
    assert game_changer_category("  DEMONIC   TUTOR  ") == "tutors"
    assert game_changer_category("Teferi’s Protection") == "disruption"
    assert game_changer_category("Bolas’s Citadel") == "resource_advantage"
    assert game_changer_category("Tergrid, God of Fright // Tergrid's Lantern") == "disruption"
    assert is_game_changer("tergrid, god of fright // tergrid's lantern") is True
    assert is_permanent_fast_mana("mox diamond") is True
    assert is_permanent_fast_mana("ANCIENT TOMB") is True


def test_classify_bracket_clean_exhibition_and_battlecruiser():
    clean = classify_bracket(["Sol Ring", "Command Tower", "Consecrated Sphinx", "Biorhythm", "Island"])
    assert clean["min_bracket"] == 1
    assert clean["bracket_name"] == "Exhibition"
    assert clean["rules_date"] == "2026-12-14"
    assert clean["game_changers"] == []
    assert clean["gc_count"] == 0
    assert clean["permanent_fast_mana"] == []
    assert clean["pfm_count"] == 0
    assert clean["by_category"] == {}
    assert clean["reasons"] == []

    # "No intent to take multiple extra turns": one extra-turn card is allowed even in Bracket 1
    one_extra_turn = classify_bracket(["Sol Ring", "Island"], extra_turn_count=1)
    assert one_extra_turn["min_bracket"] == 1
    assert one_extra_turn["reasons"] == []
    # combos are not found from card text, so they are reported as unchecked until a deck says
    assert clean["unchecked"] == ["two-card combos"]
    assert classify_bracket(["Island"], has_two_card_combo=False)["unchecked"] == []


def test_classify_bracket_clash_up_to_three_non_pfm_gcs():
    for cards in (
        ["Rhystic Study"],
        ["Rhystic Study", "Cyclonic Rift"],
        ["Rhystic Study", "Cyclonic Rift", "Demonic Tutor"],
    ):
        res = classify_bracket(cards)
        assert res["min_bracket"] == 3
        assert res["bracket_name"] == "Clash"
        assert res["gc_count"] == len(cards)
        assert res["pfm_count"] == 0

    # Duplicates and mixed-case / DFC names are canonicalized and deduplicated.
    dedup = classify_bracket([
        "rhystic study",
        "Rhystic Study",
        "Tergrid, God of Fright // Tergrid's Lantern",
        "tergrid, god of fright",
    ])
    assert dedup["min_bracket"] == 3
    assert dedup["gc_count"] == 2
    assert dedup["game_changers"] == ["Rhystic Study", "Tergrid, God of Fright"]
    assert dedup["by_category"] == {
        "disruption": ["Tergrid, God of Fright"],
        "resource_advantage": ["Rhystic Study"],
    }


def test_classify_bracket_high_power_boundaries():
    # Even a SINGLE Permanent Fast Mana card pushes a deck out of Bracket 3 into Bracket 4.
    single_pfm = classify_bracket(["Ancient Tomb", "Sol Ring"])
    assert single_pfm["min_bracket"] == 4
    assert single_pfm["bracket_name"] == "High-Power"
    assert single_pfm["gc_count"] == 1
    assert single_pfm["pfm_count"] == 1
    assert single_pfm["permanent_fast_mana"] == ["Ancient Tomb"]

    # Up to 6 total GCs with up to 3 PFM still fits Bracket 4.
    six_gcs_three_pfm = classify_bracket([
        "Ancient Tomb", "Chrome Mox", "Mox Diamond",
        "Demonic Tutor", "Rhystic Study", "Cyclonic Rift",
    ])
    assert six_gcs_three_pfm["min_bracket"] == 4
    assert six_gcs_three_pfm["bracket_name"] == "High-Power"
    assert six_gcs_three_pfm["gc_count"] == 6
    assert six_gcs_three_pfm["pfm_count"] == 3

    # 4 non-PFM GCs -> Bracket 4.
    four_gcs = classify_bracket(["Demonic Tutor", "Vampiric Tutor", "Rhystic Study", "Cyclonic Rift"])
    assert four_gcs["min_bracket"] == 4
    assert four_gcs["pfm_count"] == 0

    # 2-card combos and more than one extra-turn card require Bracket 4+; mass land denial is barred through Bracket 4.
    assert classify_bracket(["Island"], has_two_card_combo=True)["min_bracket"] == 4
    assert classify_bracket(["Island"], has_mld=True)["min_bracket"] == 5
    assert classify_bracket(["Island"], extra_turn_count=2)["min_bracket"] == 4


def test_classify_bracket_unlimited_boundaries():
    # 7 non-PFM GCs -> Bracket 5.
    seven_gcs = classify_bracket([
        "Cyclonic Rift", "Force of Will", "Fierce Guardianship",
        "Demonic Tutor", "Vampiric Tutor", "Rhystic Study", "The One Ring",
    ])
    assert seven_gcs["min_bracket"] == 5
    assert seven_gcs["bracket_name"] == "Unlimited"
    assert seven_gcs["gc_count"] == 7
    assert seven_gcs["pfm_count"] == 0

    # 4 Permanent Fast Mana cards -> Bracket 5 even though total GCs (4) <= 6!
    four_pfm = classify_bracket(["Ancient Tomb", "Chrome Mox", "Mana Vault", "Mox Diamond"])
    assert four_pfm["min_bracket"] == 5
    assert four_pfm["bracket_name"] == "Unlimited"
    assert four_pfm["gc_count"] == 4
    assert four_pfm["pfm_count"] == 4


@pytest.mark.parametrize(("cards", "kwargs"), [
    (["Island", "Sol Ring"], {}),
    (["Island"], {"extra_turn_count": 1}),
    (["Rhystic Study", "Demonic Tutor"], {}),
    (["Rhystic Study", "Demonic Tutor", "Cyclonic Rift"], {"extra_turn_count": 1}),
    (["Ancient Tomb"], {}),
    (["Ancient Tomb", "Chrome Mox", "Mox Opal", "Demonic Tutor", "Rhystic Study", "Force of Will"], {"has_two_card_combo": True, "has_mld": True, "extra_turn_count": 3}),
    (["Ancient Tomb", "Chrome Mox", "Mox Opal", "Mana Vault"], {}),
    (["Cyclonic Rift", "Force of Will", "Demonic Tutor", "Vampiric Tutor", "Rhystic Study", "Smothering Tithe", "Ad Nauseam"], {}),
])
def test_fits_bracket_matches_classify_bracket_monotonically(cards: list[str], kwargs: dict):
    classified = classify_bracket(cards, **kwargs)
    min_b = classified["min_bracket"]
    for target in range(1, 6):
        fits, violations = fits_bracket(cards, target, **kwargs)
        assert fits is (min_b <= target)
        if fits:
            assert violations == []
        else:
            assert len(violations) >= 1


def test_fits_bracket_reports_all_violations_and_validates_target():
    fits, violations = fits_bracket(
        ["Ancient Tomb", "Chrome Mox", "Mox Diamond", "Demonic Tutor"],
        3,
        has_two_card_combo=True,
        has_mld=True,
        extra_turn_count=2,
    )
    assert fits is False
    assert len(violations) == 5
    joined = "\n".join(violations)
    assert "Game Changers" in joined
    assert "Permanent Fast Mana" in joined
    assert "2-card" in joined
    assert "mass land denial" in joined
    assert "extra-turn" in joined

    with pytest.raises(ValueError, match="Unknown Commander bracket"):
        fits_bracket(["Island"], 0)
    with pytest.raises(ValueError, match="Unknown Commander bracket"):
        fits_bracket(["Island"], 6)


def test_card_from_scryfall_and_from_dict_use_dec_14_2026_list():
    def scry(name: str, stale_flag: bool) -> dict:
        return {
            "oracle_id": f"id-{name}",
            "name": name,
            "layout": "normal",
            "mana_cost": "{2}",
            "cmc": 2.0,
            "type_line": "Artifact",
            "oracle_text": "",
            "color_identity": [],
            "keywords": [],
            "produced_mana": [],
            "legalities": {"commander": "legal"},
            "game_changer": stale_flag,
        }

    # Newly added Dec 14, 2026 GCs must be True even if Scryfall cache says False.
    for added in (
        "Griselbrand", "Sylvan Primordial", "Mana Drain", "Displacer Kitten",
        "Mox Opal", "Mox Amber", "Gemstone Caverns", "Entomb",
        "Demonic Consultation", "Tainted Pact",
        "Tergrid, God of Fright // Tergrid's Lantern",
    ):
        card = Card.from_scryfall(scry(added, stale_flag=False))
        assert card.game_changer is True, added
        # Stale serialized dict from a pre-Dec-14 SQLite cache also resolves to True.
        stale_dict = {**card.to_dict(), "game_changer": False}
        assert Card.from_dict(stale_dict).game_changer is True, added

    # Removed Dec 14, 2026 cards and Sol Ring must be False even if Scryfall cache says True.
    for removed in ("Consecrated Sphinx", "Biorhythm", "Coalition Victory", "Panoptic Mirror", "Sol Ring"):
        card = Card.from_scryfall(scry(removed, stale_flag=True))
        assert card.game_changer is False, removed
        stale_dict = {**card.to_dict(), "game_changer": True}
        assert Card.from_dict(stale_dict).game_changer is False, removed


def test_static_roles_and_analyze_include_bracket_classification():
    # roles() uses is_game_changer(card.name) regardless of stale flag.
    assert "game_changer" in roles(_make_card("Mana Drain", type_line="Instant", oracle_text="Counter target spell.", game_changer=False))
    assert "game_changer" not in roles(_make_card("Consecrated Sphinx", type_line="Creature — Sphinx", game_changer=True))

    commander = _make_card("Talrand, Sky Summoner", type_line="Legendary Creature — Merfolk Wizard", color_identity=("U",))
    island = _make_card("Island", type_line="Basic Land — Island", mana_cost="", mana_value=0.0)
    sol_ring = _make_card("Sol Ring", type_line="Artifact", mana_cost="{1}", mana_value=1.0, oracle_text="{T}: Add {C}{C}.")
    rift = _make_card("Cyclonic Rift", type_line="Instant", mana_cost="{1}{U}", mana_value=2.0)
    study = _make_card("Rhystic Study", type_line="Enchantment", mana_cost="{2}{U}", mana_value=3.0)
    tomb = _make_card("Ancient Tomb", type_line="Land", mana_cost="", mana_value=0.0, oracle_text="{T}: Add {C}{C}. Ancient Tomb deals 2 damage to you.")
    armageddon = _make_card("Armageddon", type_line="Sorcery", mana_cost="{3}{W}", mana_value=4.0, oracle_text="Destroy all lands.")
    time_warp = _make_card("Time Warp", type_line="Sorcery", mana_cost="{3}{U}{U}", mana_value=5.0, oracle_text="Target player takes an extra turn after this one.")
    temporal_manipulation = _make_card("Temporal Manipulation", type_line="Sorcery", mana_cost="{3}{U}{U}", mana_value=5.0, oracle_text="Take an extra turn after this one.")

    # Bracket 3 deck: 2 non-PFM GCs + Sol Ring.
    clash_deck = Deck(commanders=(commander,), cards=((sol_ring, 1), (rift, 1), (study, 1), (island, 96)))
    clash_analysis = analyze(clash_deck)
    bracket = clash_analysis["bracket"]
    assert bracket["min_bracket"] == 3
    assert bracket["bracket_name"] == "Clash"
    assert bracket["rules_date"] == "2026-12-14"
    assert bracket["gc_count"] == 2
    assert bracket["pfm_count"] == 0
    assert bracket["by_category"] == {"disruption": ["Cyclonic Rift"], "resource_advantage": ["Rhystic Study"]}
    assert bracket["reasons"]
    assert clash_analysis["power_signals"]["game_changer"]["cards"] == ["Cyclonic Rift", "Rhystic Study"]

    # Adding Ancient Tomb bumps it to Bracket 4 due to Permanent Fast Mana.
    hp_pfm_deck = Deck(commanders=(commander,), cards=((tomb, 1), (rift, 1), (island, 97)))
    hp_pfm_bracket = analyze(hp_pfm_deck)["bracket"]
    assert hp_pfm_bracket["min_bracket"] == 4
    assert hp_pfm_bracket["bracket_name"] == "High-Power"
    assert hp_pfm_bracket["pfm_count"] == 1
    assert hp_pfm_bracket["permanent_fast_mana"] == ["Ancient Tomb"]

    # Mass land denial is barred through Bracket 4.
    mld_deck = Deck(commanders=(commander,), cards=((armageddon, 1), (island, 98)))
    assert analyze(mld_deck)["bracket"]["min_bracket"] == 5

    # 1 extra turn is allowed everywhere; 2 extra turns -> Bracket 4.
    one_turn_deck = Deck(commanders=(commander,), cards=((time_warp, 1), (island, 98)))
    assert analyze(one_turn_deck)["bracket"]["min_bracket"] == 1
    two_turn_deck = Deck(commanders=(commander,), cards=((time_warp, 1), (temporal_manipulation, 1), (island, 97)))
    assert analyze(two_turn_deck)["bracket"]["min_bracket"] == 4


def test_declared_combos_decide_the_two_card_combo_rule(tmp_path):
    """Combos are the deck's to declare: undeclared stays unchecked, a whole two-card combo needs Bracket 4."""
    from fcsim.forge.tuning.rules import classify_deck_bracket
    from fcsim.workshop.tags import read_deck_combos

    (tmp_path / "deck.toml").write_text('schema = 1\ncombos = [["Surge to Victory", "Savage Beating"], '
                                        '["Alania, Divergent Storm", "Narset\'s Reversal", "Temporal Manipulation"]]\n')
    combos = read_deck_combos(tmp_path / "current.txt")
    assert combos is not None and len(combos) == 2
    both = classify_deck_bracket(["Surge to Victory", "Savage Beating", "Island"], combos=combos)
    assert both["min_bracket"] == 4 and both["unchecked"] == []
    one = classify_deck_bracket(["Surge to Victory", "Island"], combos=combos)  # a piece alone is no combo
    assert one["min_bracket"] == 1 and one["unchecked"] == []
    three = classify_deck_bracket(["Alania, Divergent Storm", "Narset's Reversal", "Temporal Manipulation"], combos=combos)
    assert three["min_bracket"] == 1  # the rule is about two-card combos
    assert read_deck_combos(tmp_path / "missing" / "current.txt") is None
    assert classify_deck_bracket(["Island"])["unchecked"] == ["two-card combos"]
