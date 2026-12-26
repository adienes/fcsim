"""What a decklist says of itself before a card is drawn: the roles guessed from card text, over cards written here,
and what the deck check says when it runs no shuffle."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.cards import CardDatabase
from fcsim.workshop.check import check_deck, render
from fcsim.workshop.static import roles
from journals import card

FIXTURE = Path(__file__).parent / "data" / "cards.jsonl"


def _roles(text: str, type_line: str = "Sorcery") -> set[str]:
    return roles(card("A card of the test's own", type_line, "{2}{R}", text=text))


@pytest.mark.parametrize("text", [
    "Exile the top two cards of your library. You may play them this turn.",
    "Exile the top X cards of your library. Until the end of your next turn, you may play those cards.",
    "Haste\nWhenever this creature attacks, exile the top card of your library. You may play that card this turn.",
    "At the beginning of your upkeep, exile the top card of your library face down. You may look at and play that card this turn.",
    # A sentence between the exile and the permission: they are one ability, in one paragraph.
    "At the beginning of your upkeep, exile the top card of your library. This creature gets +X/+0 until end of turn, where X is that card's mana value. "
    "You may play that card this turn.",
    "At the beginning of your first main phase, you may discard a card. If you do, exile the top two cards of your library, then choose one of them. You may play that card this turn.",
    "Exile the top three cards of your library. You may cast spells from among them this turn.",
    "Choose one —\n• Exile the top two cards of your library. You may play those cards until your next end step.\n• Target creature gets +2/+0 until end of turn.",
])
def test_cards_exiled_from_the_top_of_your_library_to_be_played_are_card_draw(text):
    assert "draw" in _roles(text)


@pytest.mark.parametrize("text", [
    "Exile the top card of your library. If it's a land card, put it onto the battlefield.",          # nothing may be played
    "Exile the top card of target opponent's library. You may cast it this turn.",                   # another player's library: theft, and not counted here
    "Whenever this creature attacks, exile the top card of each player's library, then you may cast any number of spells from among those cards.",
    "Exile the top card of your library.\nYou may play an additional land on each of your turns.",   # the permission is another ability's
    "Exile target creature. Its controller may search their library for a basic land card.",
    "Look at the top card of your library. You may put it into your graveyard.",
    "Foretell {2}{R} (During your turn, you may pay {2} and exile this card from your hand face down. Cast it on a later turn for its foretell cost.)",
])
def test_what_is_not_a_card_of_your_own_made_playable_is_no_card_draw(text):
    assert "draw" not in _roles(text)


def test_the_word_draw_still_counts_and_a_land_with_such_an_ability_counts_as_one_does():
    assert "draw" in _roles("Draw two cards.") and "draw" in _roles("Whenever you cast a spell, you may pay {1}. If you do, draw a card.", "Enchantment")
    land = "{T}: Add {R}.\n{3}{R}, {T}: Exile the top card of your library. Until the end of your next turn, you may play that card."
    assert "draw" in roles(card("A land of the test's own", "Land", text=land, produced="R"))


@pytest.fixture(scope="module")
def database(tmp_path_factory) -> CardDatabase:
    path = tmp_path_factory.mktemp("cards") / "cards.sqlite"
    CardDatabase.build([json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines()], path, source="fixture", updated_at="2026-09-20T00:00:00+00:00")
    return CardDatabase(path)


def test_a_deck_check_that_runs_no_shuffle_says_why(database, tmp_path):
    """Asked for no trials, the check said the shuffle was "skipped until every card is recognized and a commander is
    set" of a list that had both."""
    good, unknown, headless = tmp_path / "talrand.txt", tmp_path / "unknown.txt", tmp_path / "headless.txt"
    good.write_text("1 Sol Ring\n1 Opt\n97 Island\n\n1 Talrand, Sky Summoner\n", encoding="utf-8")
    unknown.write_text("1 Sol Rign\n98 Island\n\n1 Talrand, Sky Summoner\n", encoding="utf-8")
    headless.write_text("1 Sol Ring\n98 Island\n", encoding="utf-8")
    asked = check_deck(good, database, trials=0)
    assert asked["shuffle_simulation_skipped"] == "no trials were asked for (--trials 0)" and "shuffle_simulation" not in asked
    assert "SHUFFLE SIMULATION  skipped: no trials were asked for (--trials 0)" in render(asked)
    assert "shuffle_simulation" in check_deck(good, database, trials=20, seed=1) and "skipped" not in render(check_deck(good, database, trials=20, seed=1))
    assert "SHUFFLE SIMULATION  skipped: 1 card(s) are not recognized" in render(check_deck(unknown, database, trials=20))
    assert "SHUFFLE SIMULATION  skipped: no commander is set" in render(check_deck(headless, database, trials=20))
    assert "too small to draw seven cards and 95 turns" in render(check_deck(good, database, trials=20, turns=95))
