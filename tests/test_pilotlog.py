"""The facts computed from a journal (pilot record, rubric, card record, report), over a small game written here:
three seats, a rewind in the middle, a filter land, a commander that makes mana only when it attacks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fcsim.cards.model import Card
from fcsim.cli import main
from fcsim.play.aggregate import HANDS, aggregate, compare, pooled, render_against
from fcsim.play.aggregate import render as render_report
from fcsim.play.cardlog import card_record
from fcsim.play.gamedir import GameDirectory
from fcsim.play.pilotlog import MEASURES, pilot_record, render_pilot
from fcsim.play.rubric import measure, render_turns
from fcsim.play.rubric import render as render_rubric
from fcsim.play.status import LAND_DROP_ROUNDS, status
from fcsim.play.status import render as render_status
from fcsim.table import ScriptedRunner, Table
from journals import dealt_in_order, main_phase, play_until, write_game

ANN, BOB, CAT = 0, 1, 2


def _card(name: str, type_line: str, text: str = "", cost: str = "", produced: str = "") -> Card:
    return Card.from_scryfall({"oracle_id": name, "name": name, "type_line": type_line, "oracle_text": text, "mana_cost": cost,
                               "cmc": cost.count("{"), "produced_mana": list(produced)})


CARDS = {card.name: card for card in (
    _card("Island", "Basic Land — Island", "({T}: Add {U}.)", produced="U"),
    _card("Skycloud Expanse", "Land", "{1}, {T}: Add {W}{U}.", produced="WU"),
    _card("Prairie Stream", "Land — Plains Island", "({T}: Add {W} or {U}.)\nThis land enters tapped unless you control two or more basic lands.", produced="WU"),
    _card("Resourceful Defense", "Enchantment", "Whenever a permanent you control leaves the battlefield, move its counters.", cost="{2}{W}"),
    _card("Fire Lord Zuko", "Legendary Creature — Human Noble Ally", "Firebending X, where X is Fire Lord Zuko's power. (Whenever this creature attacks, "
          "add X {R}. This mana lasts until end of combat.)", cost="{R}{W}{B}", produced="R"),
)}


def _pass_until(table: Table, runner: ScriptedRunner, turn: int, step: str = "main1") -> None:
    """Everyone passes until table turn `turn` reaches `step` with its player holding priority."""
    for _ in range(400):
        holder, kind = table.expected()[0]
        if kind == "priority" and (table.game.turn.number, table.game.turn.step, holder) == (turn, step, table.game.turn.active):
            return
        runner.step(holder, {"priority": "pass_priority", "declare_attackers": "declare_attackers", "combat_damage": "combat_damage",
                             "discard": "finish_step"}[kind])
    raise AssertionError(f"never reached turn {turn} {step}")


@pytest.fixture(scope="module")
def game(tmp_path_factory) -> Path:
    """Ann holds nothing but Islands and in her second turn plays none. Bob holds nothing but his commander: no land to
    play, ever. Cat ends her second turn with a filter land and a dual untapped beside a three-mana card. Ann's second
    turn was first played another way: she played a land, Bob's turn began, he cast a second Zuko and fell to 5 life,
    and then the table was rewound into Ann's turn. Bob is eliminated in his real second turn, and Ann in Cat's third."""
    seats = [{"name": "Ann", "commanders": [], "library": ["Island"] * 40},
             {"name": "Bob", "commanders": [], "library": ["Fire Lord Zuko"] * 40},
             {"name": "Cat", "commanders": [], "library": ["Skycloud Expanse"] * 14 + ["Prairie Stream"] * 13 + ["Resourceful Defense"] * 13}]
    table = Table(seats, seed=5, first=ANN, card_lookup=lambda name: CARDS[name].table_facts() if name in CARDS else None)
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB, CAT):
        runner.step(seat, "keep")
    _pass_until(table, runner, 1)
    runner.step(ANN, "play_land", {"card": "@Island"})
    _pass_until(table, runner, 2)
    runner.step(BOB, "cast", {"card": "@Fire Lord Zuko", "resolves": "auto_permanent"})
    _pass_until(table, runner, 3)
    runner.step(CAT, "play_land", {"card": "@Skycloud Expanse"})
    _pass_until(table, runner, 4)
    back = len(table.events) - 1
    runner.step(ANN, "play_land", {"card": "@Island"})                       # the line that will be taken back
    _pass_until(table, runner, 5)
    runner.step(BOB, "cast", {"card": "@Fire Lord Zuko", "resolves": "auto_permanent"})
    table.patch([{"op": "life", "seat": BOB, "set": 5}], "a line that will be taken back")
    table.rewind(back, "Ann's turn is played again")
    _pass_until(table, runner, 5)                                            # this time Ann plays no land, with a hand full of them
    table.patch([{"op": "eliminate", "seat": BOB, "reason": "struck down for the test"}], "Bob goes out from 40 life")
    _pass_until(table, runner, 6)
    runner.step(CAT, "play_land", {"card": "@Prairie Stream"})
    _pass_until(table, runner, 7)
    runner.step(ANN, "play_land", {"card": "@Island"})
    _pass_until(table, runner, 8)
    table.patch([{"op": "eliminate", "seat": ANN, "reason": "struck down for the test"}], "Ann goes out, and Cat has won")
    assert table.game.control.kind == "over" and table.game.winner == CAT

    path = tmp_path_factory.mktemp("games") / "2026-01-01_000000_pod-ann-bob-cat_0005"
    path.mkdir()
    (path / "config.json").write_text(json.dumps({"seats": ["Ann", "Bob", "Cat"], "table": table.config}), encoding="utf-8")
    (path / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in table.events), encoding="utf-8")
    (path / "cards.json").write_text(json.dumps({name: card.to_dict() for name, card in CARDS.items()}), encoding="utf-8")
    return path


def test_only_events_that_stand_are_read_and_never_the_table_a_rewind_abandoned(game):
    directory = GameDirectory.open(game)
    events = directory.events()
    rewind = next(e for e in events if e["tool"] == "rewind")
    kept = Table.standing(events)
    assert rewind in kept and len(kept) == len(events) - (rewind["n"] - rewind["args"]["to"] - 1)
    assert not any(rewind["args"]["to"] < e["n"] < rewind["n"] for e in kept)
    lives = []
    directory.replay(lambda table, event: lives.append((event["tool"], table.game.seats[BOB].life)))
    # The rewind is seen from the table it went back to: Bob at 5 life happened to nobody.
    assert [tool for tool, _ in lives].count("rewind") == 1 and 5 not in [life for _, life in lives] and len(lives) == len(kept) - 1


def test_the_rubric_and_the_card_record_do_not_count_a_line_that_was_rewound(game):
    scored = measure(game)
    ending = next(s for s in scored["scores"] if s["measure"] == "ending")
    assert ending["finding"] == "Bob went out in one turn from 40 life; Ann went out in one turn from 40 life"   # not from the 5 of the abandoned line
    assert [(t["turn"], t["seat"], t["land"]) for t in scored["turns"]] == [(1, ANN, True), (2, BOB, False), (3, CAT, True), (4, ANN, False),
                                                                            (5, BOB, False), (6, CAT, True), (7, ANN, True), (8, CAT, False)]
    bob = card_record(game)["seats"][BOB]["cards"]
    assert [row["played_round"] for row in bob if row["played_round"] is not None] == [1]   # the Zuko cast in the abandoned line was never played
    assert sum(row["ended_in"] == "battlefield" for row in bob) <= 1


def test_a_land_drop_is_missed_only_with_a_land_in_hand(game):
    record, scored = pilot_record(game), measure(game)
    ann, bob, cat = (seat["totals"] for seat in record["seats"])
    assert (ann["land_drops_missed_with_a_land_in_hand"], ann["turns_with_no_land_to_play"]) == (1, 0)
    assert (bob["land_drops_missed_with_a_land_in_hand"], bob["turns_with_no_land_to_play"]) == (0, 1)   # the turn he died in is not counted
    assert (cat["land_drops_missed_with_a_land_in_hand"], cat["turns_with_no_land_to_play"]) == (0, 0)
    # The rubric counts the same thing over the same window, and the report adds them up.
    assert [(s["land_drops_missed"], s["turns_with_no_land_to_play"]) for s in scored["seats"]] == [(1, 0), (0, 1), (0, 0)]
    assert LAND_DROP_ROUNDS == 6 and f"first {LAND_DROP_ROUNDS} turns" in render_rubric(scored)
    told = render_pilot(record, ANN)
    assert "round 2 (table turn 4)" in told and "NO LAND PLAYED with Island x8 in hand; cast nothing" in told and "1 land drop(s) missed with a land in hand" in told
    assert "      >> counted below: land drops missed with a land in hand" in told
    assert "no land to play (none in hand)" in render_pilot(record, BOB) and "NO LAND PLAYED" not in render_pilot(record, BOB)
    assert "no land though it held Island" in render_turns(scored, ANN) and "no land, having none in hand" in render_turns(scored, BOB)
    report = aggregate([game])
    assert report["unread"] == [] and (report["pilots"]["Ann"]["land_drops_missed"], report["pilots"]["Ann"]["no_land_to_play"]) == (1, 0)
    assert (report["pilots"]["Bob"]["land_drops_missed"], report["pilots"]["Bob"]["no_land_to_play"]) == (0, 1)
    assert "turns with no land in hand to play (the draw, not the pilot)  [0005]" in render_report(report)


def test_mana_left_untapped_is_counted_as_the_table_counts_it(game):
    record = pilot_record(game)
    second = next(t for t in record["seats"][CAT]["turns"] if t["round"] == 2)
    # Skycloud Expanse ({1}, {T}: Add {W}{U}) and Prairie Stream untapped are two mana, not three: nothing at {2}{W} could be cast.
    assert second["untapped_sources"] == 2 and second["castable_left"] == [] and "Resourceful Defense" in [
        o.name for o in GameDirectory.open(game).replay().game.objects.values() if o.zone == "hand" and o.owner == CAT]
    assert record["seats"][CAT]["totals"]["turns_ended_with_a_castable_card_and_the_mana_for_it"] == 0
    # A commander that adds mana when it attacks is no mana source on the battlefield.
    assert [t["other_sources"] for t in record["seats"][BOB]["turns"]] == [0, 0]


def test_the_last_turn_of_a_game_is_said_to_be_cut_short_and_nothing_is_said_of_what_it_left(game):
    """A turn the game ended in never ran its course. Its line once said what its player "could still have cast" and, in
    capitals, that no land was played with one in hand: of the turn a player won on."""
    record = pilot_record(game)
    last = record["seats"][CAT]["turns"][-1]
    assert last["cut_short"] == "the game ended on this turn" and not {"untapped_sources", "castable_left", "life_at_end"} & set(last)
    assert record["seats"][BOB]["turns"][-1]["cut_short"] == "it left the game during this turn"
    assert all("?" not in render_pilot(record, seat) for seat in (ANN, BOB, CAT))
    told = render_pilot(record, CAT).splitlines()
    last_turn = told[max(index for index, line in enumerate(told) if line.startswith("  round ")):told.index("  in all: 3 turns")]
    assert last_turn[1:] == ["      no land played; cast nothing", "      held, too little mana: Resourceful Defense", "      could attack with 0, attacked with 0",
                             "      the game ended on this turn"]                         # and nothing of what it left
    assert last["lands_it_could_have_played"] and not last["played_land"]                # she held a land and played none, on the turn she won
    assert record["seats"][CAT]["totals"]["turns_with_no_land_to_play"] == 0             # nor is the last turn counted for the land it did not play


def test_a_round_is_one_thing_in_the_rubric_and_in_the_pilot_record(game):
    """The round a seat left in is the table's round as it left: the active player's own turn number, not the leaver's.
    Bob goes out in Ann's second turn having begun one turn of his own; one record said round 2 and the other round 1."""
    record, scored = pilot_record(game), measure(game)
    left = [(seat["left"] or {}).get("round") for seat in record["seats"]]
    assert left == [s["left_in_round"] for s in scored["seats"]] == [3, 2, None]
    assert record["seats"][BOB]["left"] == {"turn": 5, "round": 2, "on_the_turn_of": "Bob"}
    assert "left the game in round 3 (table turn 8, Cat's turn)" in render_pilot(record, ANN)
    assert [t["round"] for t in record["seats"][CAT]["turns"]] == [t["round"] for t in scored["turns"] if t["seat"] == CAT] == [1, 2, 3]


def test_every_count_of_the_pilot_record_says_what_it_is_out_of(game):
    record = pilot_record(game)
    ann = record["seats"][ANN]
    assert set(ann["counted"]) == set(MEASURES) and ann["counted"]["land_drops_missed"] == {"count": 1, "of": 3}
    assert all(ann["totals"][m.total] == ann["counted"][name]["count"] for name, m in MEASURES.items())   # the same counts under their older names
    assert record["seats"][BOB]["counted"]["no_land_to_play"] == {"count": 1, "of": 1}                    # the turn he died in is out of the count altogether
    assert ann["kept"]["lands"] == 7 and ann["kept"]["cheap_mana"] == [] and record["seats"][CAT]["kept"]["mana_rocks"] == []


def test_the_report_counts_piloting_by_deck_with_the_games_it_is_from(game):
    report = aggregate([game, game])
    ann = report["pilots"]["Ann"]
    assert (ann["games"], ann["from"], ann["land_drops_missed"], ann["of"]["land_drops_missed"]) == (2, [game.name, game.name], 2, 6)
    assert list(ann["where"]["land_drops_missed"]) == [game.name] and ann["where"]["no_attack"] == {}
    assert [hand["group"] for hand in ann["hands"]] == ["five lands or more"] * 2 and ann["thin_keeps"] == 0
    assert sum(1 for label, fits in HANDS if fits({"lands": 2, "cheap_mana": ["Sol Ring"]})) == 1    # a hand is in one group
    bob = report["pilots"]["Bob"]
    assert [hand["group"] for hand in bob["hands"]] == ["one land or none"] * 2 and bob["thin_keeps"] == 2
    whole = pooled(report["pilots"])
    assert whole["games"] == 6 and whole["land_drops_missed"] == 2 and len(whole["hands"]) == 6 and whole["from"] == [game.name]
    told = render_report(report)
    assert "Ann: 2 seat-game(s) (0005, 0005)" in told and "land drops missed with a land in hand" in told and "kept: one land or none" in told


def test_two_sets_of_games_are_put_side_by_side_as_counts_with_their_sample_size(game, capsys):
    both = compare([game], [game, game])
    assert len(both["a"]["games"]) == 1 and len(both["b"]["games"]) == 2
    told = render_against(both)
    assert "A: 1 game(s), 3 seat-game(s): 0005 (3 rounds, won by Cat)" in told and "B: 2 game(s), 6 seat-game(s)" in told
    assert "from 3 seat-game(s) against 6" in told and "Nothing here tests whether a" in told
    row = next(line for line in told.splitlines() if line.startswith("  land drops missed with a land in hand"))
    assert "1 of 6 turns in a seat's first 6" in row and "2 of 12 turns in a seat's first 6" in row
    assert "  Ann: 1 seat-game(s) in A, 2 in B" in told
    assert "significan" not in told and "p =" not in told and "%" not in told           # counts, and what they are out of
    assert main(["report", str(game), "--against", str(game)]) == 0
    assert "PILOTING, A against B" in capsys.readouterr().out
    apart = render_against({"a": both["a"], "b": {**both["b"], "pilots": {"Dee": both["b"]["pilots"]["Ann"]}}})
    assert "No deck played in both sets" in apart


def test_a_long_seat_name_keeps_its_column_in_every_report(tmp_path):
    """A name longer than the eighteen characters its column had ran into the number or the word after it."""
    long = "A Commander with a Name of Forty Letters"
    table = dealt_in_order([{"name": long, "commanders": [], "library": ["Island"] * 30}, {"name": "Bob", "commanders": [], "library": ["Island"] * 30}], CARDS)
    runner = ScriptedRunner(table)
    for seat in (0, 1):
        runner.step(seat, "keep")
    main_phase(table, runner, 3)
    game = write_game(tmp_path, "long-names", table, CARDS, state_json=table.game.to_dict())
    for text in (render_rubric(measure(game)), render_report(aggregate([game])), render_status(status(game))):
        assert f"  {long}  " in text and f"  {'Bob':<{len(long)}}  " in text


def test_the_turn_a_capped_game_stopped_at_is_no_turn_of_its_players(tmp_path):
    """A game stopped at its cap has begun a turn with nothing played in it. The rubric counted it among its player's
    turns, and as a turn on which the seat did nothing."""
    table = dealt_in_order([{"name": name, "commanders": [], "library": ["Island"] * 40} for name in ("Ann", "Bob")], CARDS)
    runner = ScriptedRunner(table)
    for seat in (ANN, BOB):
        runner.step(seat, "keep")
    play_until(table, runner, lambda holder, kind: table.game.turn.number == 7)        # six turns passed through, and the seventh begun
    scored = measure(write_game(tmp_path, "capped", table, CARDS))
    assert scored["rounds"] == 3 and [turn["turn"] for turn in scored["turns"]] == [1, 2, 3, 4, 5, 6]
    assert [(seat["turns"], seat["turns_from_third"], seat["idle_turns"]) for seat in scored["seats"]] == [(3, 1, 1), (3, 1, 1)]   # Ann's fourth turn is none
    assert [len(seat["turns"]) for seat in pilot_record(tmp_path / "capped")["seats"]] == [3, 3]
    runner.step(ANN, "say", {"text": "Good game."})                                       # a word is nothing played: every reader counts the same rounds
    spoken = write_game(tmp_path, "spoken", table, CARDS)
    assert measure(spoken)["rounds"] == card_record(spoken)["rounds"] == 3
