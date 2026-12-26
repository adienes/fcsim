"""A game's directory: its journal is the game, and is read whole or not at all."""

import json

import pytest
from journals import card, dealt_in_order, play_until, write_game

from fcsim.play.gamedir import GameDirectory
from fcsim.table import ScriptedRunner, Table

CARDS = {"Forest": card("Forest", "Basic Land — Forest", produced="G")}


@pytest.fixture
def table() -> Table:
    table = dealt_in_order([{"name": name, "library": ["Forest"] * 20} for name in ("Ann", "Bob")], CARDS)
    runner = ScriptedRunner(table)
    runner.step(0, "keep")
    runner.step(1, "keep")
    runner.step(0, "say", {"text": "one line\u2028and, to a reader of lines, another"})
    play_until(table, runner, lambda holder, kind: table.game.turn.number == 3)
    return table


def test_what_a_player_says_does_not_break_the_journal(table, tmp_path):
    directory = GameDirectory(tmp_path, "said", 1)
    for event in table.events:
        directory.journal(event)
    assert directory.events() == table.events


def test_an_event_a_kill_cut_short_is_not_missed_and_the_game_goes_on(table, tmp_path):
    """The table is taken up again from the event before it, and what is played next has its number."""
    game = write_game(tmp_path, "killed", table, CARDS, events=table.events[:-1])
    with (game / "events.jsonl").open("a", encoding="utf-8") as journal:
        journal.write(json.dumps(table.events[-1])[:40])
    directory = GameDirectory.open(game)
    assert directory.events() == table.events[:-1]
    directory.append("events.jsonl", table.events[-1])
    assert directory.events() == table.events and directory.replay().game.to_dict() == table.game.to_dict()


def test_a_journal_that_lost_an_event_is_refused(table, tmp_path):
    """What is replayed without the event is another game: this one stopped on a message about whose turn it was."""
    game = write_game(tmp_path, "damaged", table, CARDS)
    lines = (game / "events.jsonl").read_bytes().split(b"\n")
    for damaged in ([*lines[:5], *lines[6:]], [*lines[:5], lines[5][:20], *lines[6:]]):  # a line gone, and one that cannot be read
        (game / "events.jsonl").write_bytes(b"\n".join(damaged))
        with pytest.raises(ValueError, match="is damaged: event 6 stands where event 5 should"):
            GameDirectory.open(game).replay()
