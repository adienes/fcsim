"""Who sits where, game by game."""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class Dealt:
    """A game as it is dealt: its number, its seed, and the decks in turn order, by their place in the pod as given."""

    number: int
    seed: int
    order: list[int]


def seat_order(seed: int, n: int) -> list[int]:
    """Who sits where in the game of this seed: the decks, by their place in the pod as given, in turn order."""
    order = list(range(n))
    random.Random(f"forge-seating-{seed}").shuffle(order)
    return order


_WILLIAMS_4 = ((0, 1, 2, 3), (1, 3, 0, 2), (2, 0, 3, 1), (3, 2, 1, 0))


def latin_square(n: int) -> list[list[int]]:
    """Seatings of `n` decks in which each sits once at every place. At four they are Williams' square: each deck also sits
    once right behind each other one."""
    return [list(row) for row in _WILLIAMS_4] if n == 4 else [[(row + place) % n for place in range(n)] for row in range(n)]


def deal(games: int, seed: int, n: int, *, shuffle: bool = True, latin: bool = False) -> list[Dealt]:
    """The games of a pod of `n` decks from `seed` on: a seed each, seated by it, or in the order given; or, with `latin`, a
    seed for each block of `n` games, in which every deck sits at every place."""
    if latin:
        square = latin_square(n)
        return [Dealt(i + 1, seed + i // n, square[i % n]) for i in range(games)]
    return [Dealt(i + 1, seed + i, seat_order(seed + i, n) if shuffle else list(range(n))) for i in range(games)]
