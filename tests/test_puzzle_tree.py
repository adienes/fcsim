"""The search of the puzzles on small games made up at random, in which who wins can be worked out: with circles in them, which
Forge's positions have too (an ability that costs nothing, a creature that goes and comes back)."""

import random

import pytest

from fcsim.forge.puzzles.search import Search


class _Game:
    """Positions 0, 1, ...: whose each is, and where each answer leads: to a position, or to the end, won or lost."""

    def __init__(self, mine: list[bool], then: list[list[int | bool]]) -> None:
        self.mine, self.then = mine, then

    @classmethod
    def at_random(cls, seed: int) -> "_Game":
        rng = random.Random(seed)
        n = rng.randint(2, 14)
        return cls([rng.random() < 0.5 for _ in range(n)],
                   [[rng.choice([True, False]) if rng.random() < 0.25 else rng.randrange(n) for _ in range(rng.randint(1, 3))] for _ in range(n)])

    def won(self) -> set[int]:
        """The positions that are won in some number of moves, however the opponent answers: to go round for ever is no win."""
        found: set[int] = set()
        while True:
            more = {k for k, then in enumerate(self.then) if (any if self.mine[k] else all)(t is True or t is not False and t in found for t in then)}
            if more == found:
                return found
            found = more

    def run_puzzle(self, cmd: dict, answer, **_) -> dict:
        at: int | bool = 0
        while not isinstance(at, bool):
            last = len(self.then[at]) - 1
            options = [{"index": i, "label": f"Cast {i}"} if i < last else {"index": i, "label": "Pass priority", "action": "pass"} for i in range(last + 1)]
            reply = answer({"decision": "choose_action", "key": str(at), "title": str(at), "seat": 0 if self.mine[at] else 1, "options": options, "min": 1, "max": 1})
            if "end_game" in reply:
                return {"won": False, "ended": "broken off"}
            at = self.then[at][reply["choices"][0]]
        return {"won": at, "ended": "over"}


def test_a_position_that_led_back_on_one_way_is_not_lost_on_another():
    """The opponent begins, with 1 or 2. From 1 one may win, or go by 3 back to 1; from 2 only by 3 to 1, and win there."""
    assert Search(_Game([False, True, True, True], [[1, 2], [3, True], [3], [1]]), {"board": []}, 0).solve()


@pytest.mark.parametrize("part", range(4))
def test_a_position_is_won_if_and_only_if_there_is_a_way_through_whatever_circles_there_are(part: int):
    for seed in range(part * 1000, (part + 1) * 1000):
        game = _Game.at_random(seed)
        search = Search(game, {"board": []}, 0, max_seconds=5)
        assert search.solve() == (0 in game.won()), seed
        for node in search.tree.nodes.values():
            assert node.value is None or node.value == (int(node.frame["title"]) in game.won()), (seed, node.frame["title"])
