"""What the pilot record says of each card a seat held, and of the attacks it had, over a small game written here:
a hand that wants a colour its lands do not make, a spell that needs a creature to sacrifice, a mana creature with no
power, and an opponent left without an untapped blocker."""

from __future__ import annotations

from pathlib import Path

import pytest
from journals import card, dealt_in_order, in_play, main_phase, play_until, write_game

from fcsim.cli import main
from fcsim.play.aggregate import aggregate
from fcsim.play.aggregate import render as render_report
from fcsim.play.gamedir import GameDirectory
from fcsim.play.pilotlog import MEASURES, VERDICTS, pilot_record, render_pilot
from fcsim.table import ScriptedRunner

ANN, BOB, CAT = 0, 1, 2
COLOSSUS = "Colossus of a Name Longer than Thirty-Six Letters"
CARDS = {made.name: made for made in (
    card("Plains", "Basic Land — Plains", text="({T}: Add {W}.)", produced="W"), card("Mountain", "Basic Land — Mountain", text="({T}: Add {R}.)", produced="R"),
    card("Captain", "Legendary Creature — Human", "{2}{W}", power="3"), card("Lions", "Creature — Cat", "{W}", power="2", toughness="1"),
    card("Hawk", "Creature — Bird", "{1}{W}", power="1", keywords=("Flying",)), card("Helix", "Instant", "{R}{W}", text="Helix deals 3 damage to any target."),
    card(COLOSSUS, "Creature — Giant", "{5}{W}", power="6"),
    card("Offering", "Sorcery", "{W}", text="As an additional cost to cast this spell, sacrifice a creature.\nDraw two cards."),
    card("Bird", "Creature — Bird", "{R}", text="Flying\n{T}: Add {G}.", power="0", toughness="1", keywords=("Flying",), produced="G"),
    card("Bear", "Creature — Bear", "{1}{R}", power="2"))}


@pytest.fixture(scope="module")
def game(tmp_path_factory) -> Path:
    """Ann has only Plains. Turn 1: a Plains and Lions. Turn 4: a second Plains and Hawk; Lions could attack, and Bob's
    Bird and Cat's Bear could each block it. Turn 7: a third Plains; Cat's Bear is tapped from its attack on Bob, so Lions
    and Hawk each have an open attack at Cat, and Ann sends Lions alone. All game she holds Helix ({R}{W}), Colossus
    ({5}{W}) and Offering, which needs a creature to sacrifice; her commander waits in the command zone at {2}{W}. Bob's
    only creature is a 0/1 flier that taps for mana. The game stops as turn 8 begins, as a game stops at its cap."""
    seats = [{"name": "Ann", "commanders": ["Captain"], "library": ["Plains", "Plains", "Lions", "Helix", COLOSSUS, "Offering", "Hawk"] + ["Plains"] * 30},
             {"name": "Bob", "commanders": [], "library": ["Mountain"] * 3 + ["Bird"] + ["Mountain"] * 30},
             {"name": "Cat", "commanders": [], "library": ["Mountain"] * 3 + ["Bear"] + ["Mountain"] * 30}]
    table = dealt_in_order(seats, CARDS, first=ANN)
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB, CAT):
        runner.step(seat, "keep")
    main_phase(table, runner, 1)
    runner.step(ANN, "play_land", {"card": "@Plains"})
    runner.step(ANN, "cast", {"card": "@Lions", "payment": {"tap": [in_play(table, ANN, "Plains")]}, "resolves": "auto_permanent"})
    main_phase(table, runner, 2)
    runner.step(BOB, "cast", {"card": "@Bird", "resolves": "auto_permanent"})
    main_phase(table, runner, 3)
    runner.step(CAT, "cast", {"card": "@Bear", "resolves": "auto_permanent"})
    main_phase(table, runner, 4)
    runner.step(ANN, "play_land", {"card": "@Plains"})
    lands = [found["handle"] for found in table.view(ANN)["battlefield"] if found.get("name") == "Plains"]
    runner.step(ANN, "cast", {"card": "@Hawk", "payment": {"tap": lands}, "resolves": "auto_permanent"})
    main_phase(table, runner, 6)
    play_until(table, runner, lambda holder, kind: kind == "declare_attackers")
    runner.step(CAT, "declare_attackers", {"attacks": [{"attacker": in_play(table, CAT, "Bear"), "target": {"seat": BOB}}]})
    main_phase(table, runner, 7)
    runner.step(ANN, "play_land", {"card": "@Plains"})
    play_until(table, runner, lambda holder, kind: kind == "declare_attackers")
    runner.step(ANN, "declare_attackers", {"attacks": [{"attacker": in_play(table, ANN, "Lions"), "target": {"seat": CAT}}]})
    play_until(table, runner, lambda holder, kind: table.game.turn.number == 8)
    return write_game(tmp_path_factory.mktemp("games"), "2026-01-01_000000_pod-ann-bob-cat_0009", table, CARDS)


def test_each_card_held_as_a_main_phase_began_is_told_by_what_it_could_be_paid_with(game):
    first, second, third = (turn["in_hand"] for turn in pilot_record(game)["seats"][ANN]["turns"])
    # One Plains: Lions is cast. Offering has its mana and no creature to sacrifice; nothing else has the mana.
    assert first == {"Lions": "cast", "Helix": "short", COLOSSUS: "short", "Offering": "extra_cost", "Hawk": "short", "Captain": "short"}
    # Two Plains: Hawk is cast. Helix has two mana and no red; Offering could now be paid for, with Lions in play, and was not cast.
    assert second == {"Helix": "colours", COLOSSUS: "short", "Offering": "payable", "Hawk": "cast", "Captain": "short"}
    # Three Plains: the commander could be paid for from the command zone, and stayed there.
    assert third == {"Helix": "colours", COLOSSUS: "short", "Offering": "payable", "Captain": "payable"}
    assert set(first.values()) | set(second.values()) | set(third.values()) <= set(VERDICTS)
    told = render_pilot(pilot_record(game), ANN)
    # A turn is a few short lines: what was done, then what was held by what it came to, a kind a line, cards parted by a semicolon.
    assert "      played a land; cast Hawk\n      held, payable and not cast: Offering\n            the mana in number, not in colours: Helix\n" \
           "            too little mana: Colossus of a Name Longer than Thirty-Six Letters; Captain\n      could attack with 1" in told
    assert "the mana, and no way to pay its additional cost: Offering" in told and max(map(len, told.splitlines())) < 200


def test_the_report_adds_a_cards_turns_up_and_says_which_cards_wanted_a_colour(game, capsys):
    report = aggregate([game, game])
    held = report["held"]["Ann"]
    assert held["Helix"] == {"mana_cost": "{R}{W}", "turns": 6, "cast": 0, "payable": 0, "mana_alone": 0, "extra_cost": 0, "colours": 4, "short": 2}
    assert (held["Offering"]["turns"], held["Offering"]["extra_cost"], held["Offering"]["payable"]) == (6, 2, 4)
    assert (held["Lions"]["turns"], held["Lions"]["cast"], held["Captain"]["turns"], held["Captain"]["payable"]) == (2, 2, 6, 2)
    assert all(row["turns"] == sum(row[verdict] for verdict in VERDICTS) for row in held.values())                # every turn is in exactly one column
    assert "Plains" not in held and report["cards"]["Ann"]["Plains"] == {"seen": 10, "played": 6, "rounds_held": 8, "stuck_at_end": 0}   # a land is played, not paid for
    told = render_report(report)
    assert "COLOURS " in told and "  Ann: Helix {R}{W} 4 of 6 turns" in told and "  Bob: no card" in told and "CARDS Ann saw" not in told
    table = render_report(report, deck="ann")
    row = next(line for line in table.splitlines() if line.startswith("  Helix "))
    assert row.split() == ["Helix", "{R}{W}", "2", "0", "4", "6", "0", "0", "2", "4", "STUCK"]   # seen, played, held; then turns, cast, payable, short, colours
    assert "(and 2 the mana, and no way to pay its additional cost)" in next(line for line in table.splitlines() if line.startswith("  Offering "))
    long = next(line for line in table.splitlines() if line.startswith(f"  {COLOSSUS}"))            # a name longer than the column once ran into the numbers
    assert long.removeprefix(f"  {COLOSSUS}").split() == ["{5}{W}", "2", "0", "4", "6", "0", "0", "6", "0", "STUCK"]
    assert main(["report", str(game), "--deck", "ann"]) == 0 and "CARDS Ann saw" in capsys.readouterr().out


def test_an_open_attack_is_a_creature_with_power_and_a_player_who_cannot_block_it(game):
    record = pilot_record(game)
    ann, bob, cat = (seat["turns"] for seat in record["seats"])
    # Turn 4: Lions could attack, and each opponent has an untapped creature that could block it. That is no open attack, and no count.
    assert (ann[1]["could_attack"], ann[1]["open_attacks"], ann[1]["attacked_with"]) == (["Lions"], [], 0)
    # Turn 7: Cat's Bear is tapped. Lions and Hawk each have an open attack at Cat; Bob's flier could still block either. Lions went alone.
    assert ann[2]["open_attacks"] == [{"attacker": "Lions", "at": ["Cat"]}, {"attacker": "Hawk", "at": ["Cat"]}]
    assert (ann[2]["attacked"], ann[2]["stayed_home"], ann[2]["untapped_blockers"]) == (["Lions"], ["Hawk"], {"Bob": 1, "Cat": 0})
    assert record["seats"][ANN]["counted"]["no_attack"] == {"count": 0, "of": 1} and record["seats"][ANN]["counted"]["held_back"] == {"count": 1, "of": 1}
    # Bob's flier could be declared, and nothing of Ann's could block it; with no power it is no attack worth counting.
    assert (bob[1]["could_attack"], bob[1]["open_attacks"], bob[1]["untapped_blockers"]) == (["Bird"], [], {"Ann": 2, "Cat": 1})
    assert record["seats"][BOB]["counted"]["no_attack"] == {"count": 0, "of": 0}
    # Cat attacked into two players who could block: counted as an attack that left her no untapped creature, and as no open attack.
    assert (cat[1]["attacked"], cat[1]["open_attacks"]) == (["Bear"], []) and record["seats"][CAT]["counted"]["all_in"] == {"count": 1, "of": 1}
    told = render_pilot(record, ANN)
    assert "attacked with 1 (untapped blockers: Bob 1, Cat 0); open attacks: Lions at Cat; Hawk at Cat; stayed home: Hawk" in told
    # The turn says which of the counts below it is in.
    assert "      >> counted below: turns ended with a castable card, the mana for it and no instant to hold it for; turns a creature with an open attack stayed home" in told
    assert "of 1 turn(s) it had an open attack: 0 turn(s) with an open attack and no attack declared, 1 turn(s) a creature with an open attack stayed home" in told
    assert all(name in MEASURES for name in ("no_attack", "held_back")) and "open attack" in MEASURES["no_attack"].words


def test_the_turn_before_a_game_stopped_at_its_cap_ran_its_course_and_a_turn_it_stopped_in_did_not(game, tmp_path):
    """A capped game stops as the next turn begins, with no event in it: the journal's last event is the one that ended
    the turn before. That turn was marked as cut short, and left out of every count."""
    record = pilot_record(game)
    assert [turn.get("cut_short") for seat in record["seats"] for turn in seat["turns"]] == [None] * 7 and len(record["seats"][ANN]["turns"]) == 3
    assert record["seats"][ANN]["turns"][-1]["untapped_sources"] == 3 and record["seats"][ANN]["totals"]["turns_ended_with_a_castable_card_and_the_mana_for_it"] == 1
    # The same game stopped one event into Ann's attack: that turn says nothing of what she would have attacked with or cast.
    events = GameDirectory.open(game).events()
    declared = max(event["n"] for event in events if event["tool"] == "declare_attackers")
    inside = write_game(tmp_path, "stopped-inside", GameDirectory.open(game).replay(), CARDS, events=events[:declared])
    last = pilot_record(inside)["seats"][ANN]["turns"][-1]
    assert last["cut_short"] == "the game was stopped during this turn" and [attack["attacker"] for attack in last["open_attacks"]] == ["Lions", "Hawk"]
    assert not MEASURES["no_attack"].could(last) and pilot_record(inside)["seats"][ANN]["counted"]["no_attack"] == {"count": 0, "of": 0}
    assert aggregate([inside])["held"]["Ann"]["Helix"]["turns"] == 2 and "stopped-inside" in render_report(aggregate([inside])).splitlines()[3]


def test_a_card_played_from_exile_or_on_the_turn_the_game_ended_is_told_as_that(tmp_path):
    """Game 0211's table of cards had rows with no cost and no turns for cards that had been played: Hellkite Charger came
    from exile, and Crackle with Power was cast on the turn the game ended, which the count of turns left out whole."""
    seats = [{"name": "Ann", "commanders": [], "library": ["Lions"] * 8 + ["Hawk"] + ["Plains"] * 30}, {"name": "Bob", "commanders": [], "library": ["Mountain"] * 40}]
    table = dealt_in_order(seats, CARDS, first=ANN)
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB):
        runner.step(seat, "keep")
    main_phase(table, runner, 1)
    hawk = next(obj.id for obj in table.game.objects.values() if obj.name == "Hawk")
    table.patch([{"op": "move", "obj": hawk, "to": "exile"}], "a made-up effect exiles a card of Ann's library, and she may play it")
    exiled, = table.view(ANN)["seats"][ANN]["exile"]
    runner.step(ANN, "cast", {"card": exiled["handle"], "because": "she may play it from exile", "resolves": "auto_permanent"})
    main_phase(table, runner, 3)
    runner.step(ANN, "cast", {"card": "@Lions", "resolves": "auto_permanent"})
    table.patch([{"op": "eliminate", "seat": BOB, "reason": "struck down for the test"}], "the game ends on Ann's turn")
    assert table.game.control.kind == "over"
    report = aggregate([write_game(tmp_path, "2026-01-01_000000_pod-ann-bob_0211", table, CARDS)])
    assert report["card_facts"]["Ann"]["Hawk"] == {"mana_cost": "{1}{W}", "played_from_exile": 1} and report["cards"]["Ann"]["Hawk"]["played"] == 1
    assert "Hawk" not in report["held"]["Ann"]                                                    # it never began a turn in her hand
    # The turn the game ended in says nothing of what was not cast in it, and what was cast in it was cast: one of her Lions.
    assert (report["held"]["Ann"]["Lions"]["turns"], report["held"]["Ann"]["Lions"]["cast"]) == (2, 1)
    table_of_cards = render_report(report, deck="ann").splitlines()
    assert next(line for line in table_of_cards if line.startswith("  Hawk ")).split() == ["Hawk", "{1}{W}", "1", "1", "0", "0", "0", "0", "0", "0", "(played", "from", "exile)"]
    assert any("was played without beginning a turn in hand: 0 turns. A turn the game ended or stopped in counts only for what was cast in it." in line for line in table_of_cards)
