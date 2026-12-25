"""The drawn table shows what the player to move may see, all of it, and nothing that gives the puzzle away."""
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("draw_puzzle", ROOT / "scripts/draw_puzzle.py")
draw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(draw)

PUZZLES = sorted((ROOT / "puzzles").glob("*.json"))


class NoPictures:
    """Every card drawn as text: no network, no card data."""

    def of(self, card):
        return "", None


@pytest.mark.parametrize("path", PUZZLES, ids=lambda p: p.stem)
def test_everything_in_view_is_drawn_and_nothing_else(path):
    puzzle = json.loads(path.read_text(encoding="utf-8"))
    view = puzzle["view"]
    page = draw.Board(puzzle, NoPictures(), 1600).page()
    said = re.sub(r"<style>.*?</style>", "", page, flags=re.S)
    shown = []
    for player in view["players"]:
        assert f'<div class="life">{player["life"]}<small>' in said
        if not player.get("alive", True):
            continue
        shown += (names := [c["name"] for c in player["battlefield"] + (player.get("command_zone") or [])] + (player.get("known_hand") or []) + (player.get("exile") or []))
        for name in names:
            assert draw.html.escape(name) in said
    # each pile counts for as many as it says, and none is lost
    assert sum(int(n) for n in re.findall(r'data-permanents="(\d+)"', said)) == sum(len(p["battlefield"]) for p in view["players"] if p.get("alive", True))
    for secret in (puzzle["scored"], puzzle.get("theme"), path.stem):
        assert not secret or secret in shown or secret not in said  # "Bludgeon Brawl" is a puzzle's name and a card in it


def test_alike_permanents_are_one_pile_and_others_are_not():
    board = draw.Board({"view": {"players": [{}, {}]}}, NoPictures(), 1600)
    island = {"name": "Island", "types": "Basic Land - Island"}
    row = board.row([{"id": 1, **island}, {"id": 2, **island}, {"id": 3, **island, "tapped": True}], 1300, 150)
    assert row.count('<div class="card') == 2 and "×2" in row and row.count("TAPPED") == 1
