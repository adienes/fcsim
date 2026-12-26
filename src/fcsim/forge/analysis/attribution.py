"""What each card of a deck did for it, from when it was seen and how the game ended.

1. By its place in the shuffled library (`pos_itt_*`): games in which the card began among the first twenty against those
   in which it began later. The shuffle settles that before play begins, so neither how long the game went nor how much the
   deck drew can decide it. Compared within each table (the same opponents), so that games pooled from many tables do not add
   the tables' differences to the noise. Whether the card was seen at all is nothing to compare on: a seat that lasts longer
   sees more of its deck, so every card, basic lands too, looks better seen.
2. By the turn it was drawn (`stratified_*`): within each turn, the seats that were still alive and had not seen the card
   before, those that drew it then against those that did not. A deck that draws many cards still confounds it: `pos_itt_*` is
   the better one where the bridge recorded the library's order.
3. The win rate with it in the opening hand, and the turns it was held in hand unplayed.

The first two are pooled over their strata by Mantel-Haenszel weights, with an error clustered by game.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from .records import borda_scores, extract_finish_order, winner_of
from .significance import mean_and_var

_EARLY = 20  # a card this near the top of the shuffled library is seen in most games

Stratum = tuple[list[int], list[int]]  # the games that had it, and the games they are compared with


@dataclass(frozen=True)
class _Game:
    """One game of the deck."""

    won: float
    borda: float
    turns: int  # the seat's own: how long it lived
    seen: frozenset[str]
    played: frozenset[str]
    stuck: frozenset[str]
    first_seen: dict[str, int] | None  # None where the bridge did not record it, and so for the next
    opening: frozenset[str] | None
    place: dict[str, int]
    table: tuple[str, ...]
    held: Counter[str] | None  # turns in hand, by card


def _cards(seat: dict, key: str) -> frozenset[str]:
    return frozenset(map(str, seat.get(key) or ()))


def _games_of(games: list[dict], deck: str) -> list[_Game]:
    found = []
    for game in games:
        if game.get("stopped") or game.get("error"):
            continue
        borda = borda_scores(extract_finish_order(game))
        seats = (game.get("stats") or {}).get("seats") or []
        for seat in seats:
            if seat.get("name") != deck:
                continue
            first = seat.get("card_first_seen_round")
            opening = _cards(seat, "opening_hand") if isinstance(seat.get("opening_hand"), list) else (
                frozenset(card for card, turn in first.items() if turn == 0) if first is not None else None)
            log = seat.get("turns_log")
            found.append(_Game(float(winner_of(game) == deck), borda.get(deck, 0.5), int(seat.get("turns") or 0), _cards(seat, "cards_seen"),
                               _cards(seat, "cards_played"), _cards(seat, "nonlands_in_hand_at_end"), first, opening, seat.get("card_initial_pos") or {},
                               tuple(sorted(str(other.get("name")) for other in seats if other is not seat)),
                               Counter(card for turn in log for card in set(turn.get("hand") or ())) if log else None))
    return found


def _pooled(outcomes: list[float], strata: list[Stratum]) -> tuple[float | None, float | None]:
    """The difference within strata, pooled by Mantel-Haenszel weights, and its error: the larger of a game-clustered sandwich
    and a pooled-variance one.

    Most strata hold one or two games that had the card. In the sandwich, such a game's residual is taken against its
    stratum's control mean plus the difference, since a one-game arm centred on its own mean has residual 0 and its variance
    would drop out; each game's terms are summed across the strata it sits in before squaring, since one game is a control in
    many. With a handful of games of a 0/1 outcome (all of them lost, say) the sandwich still comes out near zero, so the
    pooled one, every game's variance taken as the outcome's variance over all games, sets a floor: at 40 games the sandwich
    alone covered 80% under the null, the larger of the two 95 to 97%."""
    if not strata:
        return None, None

    def mean(games: list[int]) -> float:
        return sum(outcomes[i] for i in games) / len(games)

    weights = [len(had) * len(others) / (len(had) + len(others)) for had, others in strata]
    controls = [mean(others) for _, others in strata]
    total = sum(weights)
    delta = sum(weight * (mean(had) - control) for weight, control, (had, _) in zip(weights, controls, strata, strict=True)) / total
    n = len(outcomes)
    if n < 2:
        return delta, None
    residual, share = [0.0] * n, [0.0] * n
    for weight, control, (had, others) in zip(weights, controls, strata, strict=True):
        for i in had:
            residual[i] += weight / len(had) * (outcomes[i] - control - delta)
            share[i] += weight / len(had)
        for i in others:
            residual[i] -= weight / len(others) * (outcomes[i] - control)
            share[i] -= weight / len(others)
    clustered = math.sqrt(n / (n - 1.0) * sum(r * r for r in residual)) / total
    pooled = math.sqrt(mean_and_var(outcomes)[1] * sum(s * s for s in share)) / total
    return delta, max(clustered, pooled)


def _rounded(value: float | None) -> float | None:
    return round(value, 4) if value is not None else None


def _effects(name: str, games: list[_Game], strata: list[Stratum]) -> dict:
    out = {}
    for outcome, values in (("wr", [g.won for g in games]), ("borda", [g.borda for g in games])):
        delta, error = _pooled(values, strata)
        out |= {f"{name}_{outcome}_delta": _rounded(delta), f"{name}_{outcome}_se": _rounded(error)}
    return out


def _by_place(games: list[_Game], card: str) -> list[Stratum]:
    """For each table, the games that had the card early in the library and those that had it late."""
    tables: dict[tuple, Stratum] = {}
    for i, game in enumerate(games):
        if card in game.place:
            early, late = tables.setdefault(game.table, ([], []))
            (early if game.place[card] < _EARLY else late).append(i)
    return list(tables.values())


def _by_turn(games: list[_Game], card: str, alive: list[list[int]]) -> list[Stratum]:
    """For each turn, the games that first saw the card then and those that had not yet, of the ones still going."""
    strata = []
    for turn, here in enumerate(alive):
        first = [(i, games[i].first_seen.get(card)) for i in here]
        drew, waiting = [i for i, seen in first if seen == turn], [i for i, seen in first if seen is None or seen > turn]
        if drew and waiting:
            strata.append((drew, waiting))
    return strata


def stratified_card_attribution(games: list[dict], deck: str) -> dict[str, dict]:
    """Each card's figures for the seat named `deck`, over the games that ended."""
    records = _games_of(games, deck)
    if not records:
        return {}
    base = sum(game.won for game in records) / len(records)
    logged = [game for game in records if game.first_seen is not None]
    alive = [[i for i, game in enumerate(logged) if turn == 0 or game.turns >= turn] for turn in range(max((g.turns for g in logged), default=0) + 1)]
    out: dict[str, dict] = {}
    for card in sorted(set().union(*(game.seen | game.played | set(game.first_seen or ()) | set(game.place) for game in records))):
        seen = [game for game in records if card in game.seen]
        played = [game for game in records if card in game.played]
        opened = [game.won for game in records if game.opening is not None and card in game.opening]
        without = [game.won for game in records if game.opening is not None and card not in game.opening]
        by_place, by_turn = _by_place(records, card), _by_turn(logged, card, alive)
        early, late = sum(len(e) for e, _ in by_place), sum(len(rest) for _, rest in by_place)
        told = out[card] = {
            "seen": len(seen),
            "played": len(played),
            "won_when_seen": int(sum(game.won for game in seen)),
            "won_when_played": int(sum(game.won for game in played)),
            "stuck_at_end": sum(card in game.stuck for game in records),
            "naive_wr_delta": round(sum(game.won for game in seen) / len(seen) - base, 4) if seen else 0.0,
            "opening_hand_n": len(opened),
            "opening_hand_wins": int(sum(opened)),
            "opening_hand_wr": round(sum(opened) / len(opened), 4) if opened else None,
            "opening_hand_delta": round(sum(opened) / len(opened) - sum(without) / len(without), 4) if opened and without else None,
            "pos_early_n": early,
            # A table where the card began early in no game, or late in none, says nothing
            **_effects("pos_itt", records, [s for s in by_place if all(s)] if early >= 2 and late >= 2 else []),
            "stratified_n": sum(len(drew) for drew, _ in by_turn),
            "stratified_strata": len(by_turn),
            **_effects("stratified", logged, by_turn),
        }
        if held := [(game.held[card], card in game.played) for game in seen if game.held is not None]:
            dead = sum(max(0, turns - 1) if used else turns for turns, used in held)
            told |= {"seen_logged": len(held), "turns_held": sum(turns for turns, _ in held), "dead_turns": dead,
                     "avg_dead_turns": round(dead / len(held), 2)}
    return out
