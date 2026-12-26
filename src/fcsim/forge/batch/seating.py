"""Who sits where, game by game."""

from __future__ import annotations

import random


def seat_order(seed: int, n: int) -> list[int]:
    """Who sits where in the game of this seed: the decks, by their place in the pod as given, in turn order."""
    order = list(range(n))
    random.Random(f"forge-seating-{seed}").shuffle(order)
    return order


_WILLIAMS_LATIN_4 = (
    (0, 1, 2, 3),
    (1, 3, 0, 2),
    (2, 0, 3, 1),
    (3, 2, 1, 0),
)


def latin_square_schedule(n_seats: int, seeds: list[int]) -> list[dict]:
    """Generate a seat-balanced Latin-Square schedule across pod seeds.

    For 4-player Commander pods, uses the 4x4 Williams Latin square so each deck occupies every
    seat ``0..3`` exactly once per pod seed and linear adjacency is balanced (note: exact cyclic
    neighbour balance is mathematically impossible in 4 rows since 16 cyclic adjacencies cannot
    divide evenly across 12 ordered pairs).
    """
    if n_seats < 2:
        raise ValueError("n_seats must be >= 2")
    if n_seats == 4:
        square = [list(row) for row in _WILLIAMS_LATIN_4]
    else:
        square = [[(r + c) % n_seats for c in range(n_seats)] for r in range(n_seats)]

    schedule: list[dict] = []
    game_num = 0
    for block_idx, seed in enumerate(seeds):
        for rot_idx, order in enumerate(square):
            game_num += 1
            schedule.append(
                {
                    "game_num": game_num,
                    "block_idx": block_idx,
                    "rotation": rot_idx,
                    "seed": seed,
                    "seat_order": list(order),
                }
            )
    return schedule
