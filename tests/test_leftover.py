"""What a turn left undone, as the pilot record and the rubric count it, over a small game written here. Every case is a line
the record once printed of a recorded game and the journal did not bear out: a land drawn in the end step, mana from a creature
that had just arrived, a card an end step drew, a spell with X paid for at nothing, a card with no mana cost, a spell with no
target to be had."""

from __future__ import annotations

from pathlib import Path

import pytest
from journals import card, dealt_in_order, in_play, main_phase, play_until, write_game

from fcsim.play.aggregate import aggregate
from fcsim.play.pilotlog import MEASURES, asks_for_a_target, pilot_record, render_pilot
from fcsim.play.rubric import measure, render_turns
from fcsim.table import ScriptedRunner, Table

ANN, BOB = 0, 1
CARDS = {made.name: made for made in (
    card("Forest", "Basic Land — Forest", text="({T}: Add {G}.)", produced="G"), card("Island", "Basic Land — Island", text="({T}: Add {U}.)", produced="U"),
    card("Elf", "Creature — Elf Druid", "{G}", text="{T}: Add {G}.", power="1", produced="G"), card("Cub", "Creature — Bear", "{1}{G}", power="2"),
    card("Late Cub", "Creature — Bear", "{G}", power="1"), card("Growth", "Instant", "{G}", text="Target creature gets +3/+3 until end of turn."),
    card("Denial", "Instant", "{U/P}", text="Counter target spell with mana value 1."),
    card("Raise", "Sorcery", "{G}", text="Return target creature card from your graveyard to the battlefield."),
    card("Sprout", "Sorcery", "{X}{G}", text="Create X 1/1 green Saproling creature tokens."),
    card("Vision", "Sorcery", "", text="Suspend 4—{U}\nTarget player draws three cards."))}


def _end_step(table: Table, runner: ScriptedRunner, seat: int) -> None:
    """Play on until `seat` has priority in the end step of its own turn."""
    play_until(table, runner, lambda holder, kind: kind == "priority" and holder == seat == table.game.turn.active and table.game.turn.step == "end")


@pytest.fixture(scope="module")
def game(tmp_path_factory) -> Path:
    """Turn 1, Ann: a Forest, and an Elf that taps for mana, paid for with the Forest. She ends with the Forest tapped and
    the Elf untapped beside a one-mana instant and a one-mana sorcery. Turn 2, Bob: he holds no land in his main phase, and
    draws an Island in his end step. Turn 3, Ann: she holds a Forest and plays no land; with the Forest in play and the Elf she
    has two mana, and casts nothing. Turn 4, Bob plays the Island. Turn 5, Ann plays her Forest, casts nothing, and draws Late
    Cub in her end step. The game stops as turn 7 begins."""
    seats = [{"name": "Ann", "commanders": [], "library": ["Forest", "Forest", "Elf", "Cub", "Growth", "Raise", "Vision", "Sprout", "Denial", "Forest", "Late Cub"] + ["Forest"] * 30},
             {"name": "Bob", "commanders": [], "library": ["Cub"] * 8 + ["Island"] + ["Cub"] * 30}]
    table = dealt_in_order(seats, CARDS, first=ANN)
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB):
        runner.step(seat, "keep")
    main_phase(table, runner, 1)
    runner.step(ANN, "play_land", {"card": "@Forest"})
    runner.step(ANN, "cast", {"card": "@Elf", "payment": {"tap": [in_play(table, ANN, "Forest")]}, "resolves": "auto_permanent"})
    main_phase(table, runner, 2)
    _end_step(table, runner, BOB)
    runner.step(BOB, "act", {"mutations": [{"op": "draw", "seat": BOB, "count": 1}], "because": "an end step trigger of the test's: draw a card"})
    main_phase(table, runner, 4)
    runner.step(BOB, "play_land", {"card": "@Island"})
    main_phase(table, runner, 5)
    runner.step(ANN, "play_land", {"card": "@Forest"})
    _end_step(table, runner, ANN)
    runner.step(ANN, "act", {"mutations": [{"op": "draw", "seat": ANN, "count": 1}], "because": "an end step trigger of the test's: draw a card"})
    play_until(table, runner, lambda holder, kind: table.game.turn.number == 7)
    return write_game(tmp_path_factory.mktemp("games"), "2026-01-01_000000_pod-ann-bob_0011", table, CARDS)


def test_a_land_drop_is_missed_with_a_land_in_hand_when_a_land_could_be_played(game):
    record, scored = pilot_record(game), measure(game)
    ann, bob = (seat["turns"] for seat in record["seats"])
    # Bob drew his Island in the end step of a turn he had no land to play in: the record said NO LAND PLAYED with Island in hand.
    assert (bob[0]["played_land"], bob[0]["lands_it_could_have_played"]) == (False, []) and "Island" in [o.name for o in _hand(game, BOB, 3)]
    assert "      no land to play (none in hand); cast nothing" in render_pilot(record, BOB).splitlines() and "NO LAND PLAYED" not in render_pilot(record, BOB)
    # Ann held a Forest through her second turn and played none: that is a land drop missed.
    assert (ann[1]["played_land"], ann[1]["lands_it_could_have_played"]) == (False, ["Forest"]) and "NO LAND PLAYED with Forest in hand" in render_pilot(record, ANN)
    assert record["seats"][ANN]["counted"]["land_drops_missed"] == {"count": 1, "of": 3} and record["seats"][BOB]["counted"]["land_drops_missed"] == {"count": 0, "of": 3}
    assert record["seats"][BOB]["counted"]["no_land_to_play"] == {"count": 2, "of": 3}
    # The rubric counts the same thing at the same moment.
    assert [(seat["land_drops_missed"], seat["turns_with_no_land_to_play"]) for seat in scored["seats"]] == [(1, 0), (0, 2)]
    assert "no land, having none in hand" in render_turns(scored, BOB).splitlines()[1] and "no land though it held Forest" in render_turns(scored, ANN)


def _hand(game: Path, seat: int, turn: int) -> list:
    """The cards in `seat`'s hand as table turn `turn` began."""
    from fcsim.play.gamedir import GameDirectory
    found: list = []

    def see(table: Table, event: dict) -> None:
        if table.game.turn.number == turn and not found:
            found.extend(table.game.objects[i] for i in table.game.seats[seat].hand)
    GameDirectory.open(game).replay(see)
    return found


def test_mana_from_a_creature_that_arrived_this_turn_is_no_mana_left(game):
    """Read as the next turn began, the Elf was a source like any other: the turn had "mana open beside an instant" and
    a sorcery it "could still have cast", with its one land tapped."""
    first = pilot_record(game)["seats"][ANN]["turns"][0]
    assert (first["untapped_sources"], first["castable_left"], first["castable_left_at_instant_speed"], first["castable_given_a_target"]) == (0, [], [], [])
    assert not MEASURES["mana_held_for_an_instant"].shows(first) and not MEASURES["castable_left"].shows(first)


def test_what_could_still_be_cast_takes_mana_was_in_hand_in_time_and_does_something(game):
    record = pilot_record(game)
    second, third = record["seats"][ANN]["turns"][1:]
    # Two mana, the Forest and the Elf. Cub is a card left with the mana for it; Sprout can be paid for at X = 1; Growth is an
    # instant the mana is open beside. Denial takes no mana, so no mana is held for it; Vision has no cost to pay; Raise asks
    # for a creature card in a graveyard, and whether one lay there is not the table's to know: it is told apart.
    assert (second["untapped_sources"], second["castable_left"], second["castable_left_at_instant_speed"], second["castable_given_a_target"]) == \
        (2, ["Cub", "Sprout"], ["Growth"], ["Raise"])
    assert MEASURES["mana_held_for_an_instant"].shows(second) and not MEASURES["castable_left"].shows(second)
    assert "      ended with 2 mana source(s) untapped and could still have cast Cub; Sprout (held at instant speed: Growth) (the mana for Raise, which asks for a " \
           "target the journal cannot show was there)" in render_pilot(record, ANN).splitlines()
    # With one mana, as the first turn stood before the Elf was cast, Sprout is short: the table asks about a spell with X at X = 1.
    first = record["seats"][ANN]["turns"][0]["in_hand"]
    assert (first["Sprout"], first["Elf"], first["Growth"], first["Cub"]) == ("short", "cast", "payable", "short") and "Vision" not in first
    # Late Cub came in the end step, when no main phase was left to cast it in: it is not a card the turn could still have cast.
    assert third["untapped_sources"] == 3 and "Late Cub" not in third["castable_left"] and "Cub" in third["castable_left"]
    assert "Late Cub" in [o.name for o in _hand(game, ANN, 6)]
    held = aggregate([game])["held"]["Ann"]
    assert "Vision" not in held and (held["Sprout"]["short"], held["Sprout"]["payable"]) == (1, 2)


def test_whether_a_spell_asks_for_a_target_is_read_from_its_type_and_text():
    assert asks_for_a_target("Sorcery", "Return target creature card from your graveyard to the battlefield.")
    assert asks_for_a_target("Enchantment — Aura", "Enchant creature\nEnchanted creature gets +2/+2.")
    assert not asks_for_a_target("Creature — Elf", "When this creature enters, destroy target artifact.")           # the creature is cast all the same
    assert not asks_for_a_target("Sorcery", "Destroy up to X target artifacts and/or enchantments. Create twice X 1/1 Pest creature tokens.")
    assert not asks_for_a_target("Instant", "This spell deals 3 damage to any target.") and not asks_for_a_target("Sorcery", "Target player draws three cards.")
    assert not asks_for_a_target("Sorcery", "Choose one —\n• Destroy target creature.\n• Draw two cards.")           # one mode needs none
    assert asks_for_a_target("Instant", "Choose one —\n• Destroy target creature.\n• Counter target spell.")
    assert not asks_for_a_target("Sorcery", "Draw two cards. (You may target nothing at all.)")                       # reminder text asks for nothing


def test_mana_an_effect_kept_is_said_to_be_floating():
    turn = {"turn": 3, "round": 1, "life": 40, "hand": 5, "lands": 3, "other_sources": 0, "played_land": True, "cast": [], "could_attack": [], "attacked_with": 0,
            "untapped_blockers": {}, "untapped_sources": 0, "mana_floating": 4, "castable_left": ["Cub"], "castable_left_at_instant_speed": []}
    totals = {"turns": 1, **{m.total: 0 for m in MEASURES.values()}, "life_lost_after_such_turns": 0}
    told = render_pilot({"seats": [{"name": "Ann", "kept": None, "turns": [turn], "left": None, "totals": totals}]}, 0)
    assert "ended with 0 mana source(s) untapped and 4 mana floating and could still have cast Cub" in told
    # Mana that floats is mana open: beside an instant it could pay for, the turn is one that held mana for it, with no source untapped.
    held = {**turn, "castable_left": [], "castable_left_at_instant_speed": ["Growth"]}
    assert MEASURES["mana_held_for_an_instant"].shows(held) and not MEASURES["mana_held_for_an_instant"].shows({**held, "mana_floating": 0})
    assert "      >> counted below: turns ended with mana open beside an instant" in render_pilot({"seats": [{"name": "Ann", "kept": None, "turns": [held], "left": None, "totals": totals}]}, 0)


@pytest.mark.parametrize(("mechanics", "held"), [(13, ["Rot"]), (12, [])])
def test_a_treasure_is_mana_a_turn_was_left_with_where_the_table_counts_it(tmp_path, mechanics, held):
    """One recorded turn ended with a Forest, a Swamp and a Treasure untapped beside a three-mana instant, and the record
    did not say the instant was held up: the table offered no Treasure as mana before it sacrificed them itself (rules
    version 13). The record asks the table, so it reads as the game's own rules have it."""
    cards = {**CARDS, **{made.name: made for made in (card("Swamp", "Basic Land — Swamp", text="({T}: Add {B}.)", produced="B"),
                                                      card("Rot", "Instant", "{1}{B}{G}", text="Destroy target artifact or creature."))}}
    seats = [{"name": "Ann", "commanders": [], "library": ["Forest", "Swamp", "Rot"] + ["Forest"] * 30}, {"name": "Bob", "commanders": [], "library": ["Cub"] * 30}]
    table = dealt_in_order(seats, cards, first=ANN, mechanics=mechanics)
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB):
        runner.step(seat, "keep")
    main_phase(table, runner, 1)
    runner.step(ANN, "play_land", {"card": "@Forest"})
    main_phase(table, runner, 3)
    runner.step(ANN, "play_land", {"card": "@Swamp"})
    runner.step(ANN, "act", {"mutations": [{"op": "create_token", "token": {"name": "Treasure", "types": "Artifact — Treasure"}}], "because": "a made-up effect makes a Treasure"})
    play_until(table, runner, lambda holder, kind: table.game.turn.number == 5)
    turn = pilot_record(write_game(tmp_path, "2026-01-01_000000_pod-ann-bob_0013", table, cards))["seats"][ANN]["turns"][1]
    assert turn["castable_left_at_instant_speed"] == held and MEASURES["mana_held_for_an_instant"].shows(turn) == bool(held)
    assert turn["in_hand"]["Rot"] == ("payable" if held else "short") and turn["untapped_sources"] == (3 if held else 2)
