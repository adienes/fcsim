"""Any number of games counted together: decks, matchups, archetypes, pilots and cards, as the reports and `--json` tell them."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ...decks.tags import build_tag_registry, lookup_deck_tags, normalize_tags
from .attribution import stratified_card_attribution
from .directory import load_games
from .records import borda_scores, deck_labels, errored, extract_finish_order, finish_ranks, relabeled, seat_list, seat_pilot, winner_of
from .significance import holm, one_sample_t, welch_t, wilson_ci, within_game_z
from .strength import fit_plackett_luce


@dataclass(frozen=True)
class _Seat:
    """A seat of one game, for the row of its deck."""

    stats: Mapping  # as the bridge recorded them
    told: dict  # its entry in `per_game`
    rank: float
    rounds: int


def _average(values: Iterable[float], digits: int = 2) -> float | None:
    values = list(values)
    return round(sum(values) / len(values), digits) if values else None


def _total(seats: Iterable[Mapping], key: str) -> int:
    return sum(int(seat.get(key) or 0) for seat in seats)


def _in_rows(games: Sequence[dict], *, pool_lists: bool) -> tuple[list[dict], dict[str, str]]:
    """The games with each seat named for its row, and each row's pilot. A row is one deck as one pilot played it: seats are
    keyed by name, pilot and list (`seat_list`), so two lists of one commander, or one list played by Forge's AI and by a
    model, are never pooled. With `pool_lists` the lists of one name are one row (a tuning run's variants), so that a card is
    measured over every list that ran it."""
    paths: dict[tuple[str, str, str | None], str | None] = {}
    keys_of: list[dict[str, tuple[str, str, str | None]]] = []
    for game in games:
        batch, keys = game.get("_batch") or {}, {}
        for seat in (game.get("stats") or {}).get("seats") or []:
            listed, path = seat_list(seat, batch)
            key = keys[str(seat["name"])] = (str(seat["name"]), seat_pilot(seat, batch), None if pool_lists else listed)
            paths.setdefault(key, path)
        keys_of.append(keys)
    labels = deck_labels(paths)
    return ([relabeled(game, {name: labels[key] for name, key in keys.items()}) for game, keys in zip(games, keys_of, strict=True)],
            {labels[key]: key[1] for key in paths})


def _deck_row(seats: list[_Seat], rating: Mapping) -> dict:
    n = len(seats)
    stats = [seat.stats for seat in seats]
    wins = sum(int(seat.told["won"]) for seat in seats)
    out = [(int(seat.stats.get("eliminated_round") or 0), seat.told["won"]) for seat in seats]
    return {
        "games": n,
        "wins": wins,
        "win_rate": round(wins / n, 4),
        "ci95": [round(end, 4) for end in wilson_ci(wins, n)],
        "avg_borda": _average((seat.told["borda"] for seat in seats), 4),
        "avg_finish_rank": _average(seat.rank for seat in seats),
        "pl_elo": rating.get("elo", 1500.0),
        "pl_elo_se": rating.get("elo_se", 0.0),
        "pl_log_worth": rating.get("log_worth", 0.0),
        "pl_se": rating.get("se", 0.0),
        "pl_implied_wr4p": rating.get("implied_win_prob_4p", 0.25),
        "tags": sorted({tag for seat in seats for tag in seat.told["tags"]}),
        "pilot": seats[0].told["pilot"],
        "avg_spells": round(_total(stats, "spells_cast") / n, 2),
        "avg_commander_casts": round(_total(stats, "commander_casts") / n, 2),
        "avg_lands": round(_total(stats, "lands_played") / n, 2),
        "avg_win_round": _average(seat.rounds for seat in seats if seat.told["won"] and seat.rounds),
        "avg_elim_round": _average(round_ for round_, won in out if round_ > 0 and not won),
        **{key: _total(stats, key) for key in ("llm_calls", "ai_fallbacks", "auto_passes")},
    }


def aggregate_forge(paths: Sequence[str | Path], *, tag_registry: Mapping[str, list[str]] | None = None, focus: str | None = None,
                    pool_lists: bool = False) -> dict:
    """What the games under `paths` came to. A row is one deck as one pilot played it (`_in_rows`).

    A game a pilot's halt stopped part way (`stopped`: a subscription limit, a spent budget, an API refusing every
    request) and a game the engine broke off (an error, or the watchdog) are counted apart and in nothing else: neither
    was won, drawn or lost. `focus` names the deck under test (part of its label); its seats are left out of the
    archetype-tag rows (`by_tag`), which then describe the opponents. Without it, any deck that sat in every game (but
    not every deck) is taken as under test."""
    loaded = load_games(paths)
    played = [game for game in loaded if not game.get("stopped")]
    given = [game for game in played if not errored(game)]
    games, pilot_of = _in_rows(given, pool_lists=pool_lists)
    registry = build_tag_registry() if tag_registry is None else tag_registry

    per_game: list[dict] = []  # for the tag tables, and for pairing two batches game by game
    rows: dict[str, list[_Seat]] = {}
    orders: list[list[list[str]]] = []
    fallback_reasons: Counter[str] = Counter()
    unasked: Counter[str] = Counter()  # what the bridge decided for a pilot without a question
    dropped_casts: Counter[str] = Counter()  # casts from effects the bridge did not make: not fallbacks, no AI played
    for game, before in zip(games, given, strict=True):
        stats = game.get("stats") or {}
        rounds, winner, order = int(stats.get("rounds") or 0), winner_of(game), extract_finish_order(game)
        borda, ranks = borda_scores(order), finish_ranks(order)
        if order:
            orders.append(order)
        for asked in ((game.get("llm") or {}).get("by_seat") or {}).values():
            fallback_reasons.update(asked.get("fallback_reasons") or {})
        seats = stats.get("seats") or []
        told = []
        for seat, as_named in zip(seats, (before.get("stats") or {}).get("seats") or [], strict=True):
            row, name = seat["name"], str(as_named["name"])
            tags = normalize_tags(map(str, seat["tags"])) if seat.get("tags") else lookup_deck_tags(name, registry, commanders=seat.get("commanders"))
            told.append({"deck": row, "name": name, "pilot": pilot_of[row], "tags": tags, "won": float(winner == row), "borda": borda.get(row, 0.5)})
            rows.setdefault(row, []).append(_Seat(seat, told[-1], ranks.get(row, (len(seats) + 1) / 2.0), rounds))
            fallback_reasons.update(seat.get("fallback_reasons") or {})  # the bridge's own: an answer it could not carry out
            unasked.update(seat.get("unasked") or {})
            dropped_casts.update({f"{row}: {why}": n for why, n in (seat.get("dropped_casts") or {}).items()})
        per_game.append({"seed": game.get("seed"), "rounds": rounds, "decided": winner is not None, "seats": told})

    ratings = fit_plackett_luce(orders)
    decks = {name: _deck_row(seats, ratings.get(name) or {}) for name, seats in rows.items()}
    if focus:
        under_test = sorted(name for name in decks if focus.casefold() in name.casefold())
    else:
        everywhere = sorted(name for name, row in decks.items() if row["games"] == len(games))
        under_test = everywhere if len(everywhere) < len(decks) else []

    asked = [game.get("llm") or {} for game in games]
    decided = sum(game["decided"] for game in per_game)
    seconds = sum(int(game.get("elapsed_ms") or 0) for game in games) / 1000.0
    return {
        "games": len(games),
        "decided": decided,
        "draws": len(games) - decided,
        "errors": len(played) - len(given),
        "stopped": len(loaded) - len(played),
        "avg_rounds": _average(game["rounds"] for game in per_game if game["rounds"]) or 0.0,
        "avg_win_round": _average(game["rounds"] for game in per_game if game["rounds"] and game["decided"]),
        "win_conditions": dict(Counter(str(game.get("win_condition") or "unknown") for game in games)),
        "elapsed_seconds": round(seconds, 2),
        "avg_seconds_per_game": round(seconds / len(games), 2) if games else 0.0,
        **{key: sum(row[key] for row in decks.values()) for key in ("llm_calls", "ai_fallbacks", "auto_passes")},
        "fallback_reasons": dict(fallback_reasons.most_common()),
        "dropped_casts": dict(dropped_casts.most_common()),
        "unasked": dict(unasked.most_common()),
        "estimated_cost_usd": round(sum(float(llm.get("estimated_cost_usd") or 0.0) for llm in asked), 4),
        # Games whose model calls had no price: left out of the total, and said so
        "unpriced_games": sum(bool(llm.get("calls")) and llm.get("estimated_cost_usd") is None for llm in asked),
        "pilots": dict(Counter(seat["pilot"] for game in per_game for seat in game["seats"])),
        "decks": decks,
        "pl": {name: {key: rating[key] for key in ("log_worth", "se", "cov")} for name, rating in ratings.items()},
        "under_test": under_test,
        "by_tag": _tag_rows(per_game, set(under_test), ratings),
        "vs_tag": {name: _matchup_rows(per_game, name, row) for name, row in decks.items()},
        "per_game": per_game,
        "cards": {name: stratified_card_attribution(games, name) for name in decks},
    }


def _tag_rows(per_game: list[dict], under_test: set[str], pl_ratings: dict) -> dict[str, dict]:
    """One row per archetype tag and pilot, over every seat but those of the decks under test.

    The null is that a tag does not matter among the seats counted: in each game, a counted seat's expected win and
    Borda are the counted seats' mean in that game. That takes draws (no winner) and the deck under test's own result
    out of the expectation, which a fixed 1/n did not. Seats of one game are not independent, so each game gives one
    term and the test is over games (``within_game_z``); a game where every counted seat or none has the tag says
    nothing about it and is left out of the test (``games``). p-values are Holm-adjusted across the rows.
    """
    acc: dict[tuple[str, str], dict] = {}
    for g in per_game:
        counted = [s for s in g["seats"] if s["deck"] not in under_test]
        for pilot in {s["pilot"] for s in counted}:
            group = [s for s in counted if s["pilot"] == pilot]
            mean_won = sum(s["won"] for s in group) / len(group)
            mean_borda = sum(s["borda"] for s in group) / len(group)
            for tag in {t for s in group for t in s["tags"]}:
                tagged = [s for s in group if tag in s["tags"]]
                a = acc.setdefault((tag, pilot), {"seats": 0, "wins": 0.0, "borda": 0.0, "expected": 0.0, "win_rounds": [],
                                                  "decks": set(), "won_terms": [], "borda_terms": []})
                a["seats"] += len(tagged)
                a["wins"] += sum(s["won"] for s in tagged)
                a["borda"] += sum(s["borda"] for s in tagged)
                a["expected"] += mean_won * len(tagged)
                a["win_rounds"] += [g["rounds"] for s in tagged if s["won"] and g["rounds"]]
                a["decks"].update(s["deck"] for s in tagged)
                k, m = len(tagged), len(group)
                if k < m:
                    share = k * (m - k) / (m * (m - 1.0))
                    a["won_terms"].append((sum(s["won"] - mean_won for s in tagged),
                                           share * sum((s["won"] - mean_won) ** 2 for s in group)))
                    a["borda_terms"].append((sum(s["borda"] - mean_borda for s in tagged),
                                             share * sum((s["borda"] - mean_borda) ** 2 for s in group)))
    pilots = {pilot for _, pilot in acc}
    rows: dict[str, dict] = {}
    for (tag, pilot), a in sorted(acc.items()):
        wr_t, wr_p = within_game_z(a["won_terms"])
        borda_t, borda_p = within_game_z(a["borda_terms"])
        lo, hi = wilson_ci(int(a["wins"]), a["seats"])
        worth, worth_se = _pooled_worth([pl_ratings[name] for name in a["decks"] if name in pl_ratings])
        rows[tag if len(pilots) == 1 else f"{tag} ({pilot})"] = {
            "tag": tag,
            "pilot": pilot,
            "games": len(a["won_terms"]),
            "seats": a["seats"],
            "wins": int(a["wins"]),
            "win_rate": round(a["wins"] / a["seats"], 4),
            "expected_win_rate": round(a["expected"] / a["seats"], 4),
            "ci95": [round(lo, 4), round(hi, 4)],
            "avg_borda": round(a["borda"] / a["seats"], 4),
            "pl_elo": round(1500.0 + 400.0 / math.log(10.0) * worth, 1),
            "pl_se": round(worth_se, 4),
            "wr_z": wr_t,
            "wr_pvalue": wr_p,
            "borda_z": borda_t,
            "borda_pvalue": borda_p,
            "avg_win_round": round(sum(a["win_rounds"]) / len(a["win_rounds"]), 2) if a["win_rounds"] else None,
            "decks": sorted(a["decks"]),
        }
    for metric in ("wr", "borda"):
        for row, adj in zip(rows.values(), holm([r[f"{metric}_pvalue"] for r in rows.values()]), strict=True):
            row[f"{metric}_pvalue_holm"] = adj
    return rows


def _matchup_rows(per_game: list[dict], deck: str, summary: dict) -> dict[str, dict]:
    """How ``deck`` did with each opponent tag at the table against how it did without it (Welch), one observation per
    game (the deck's one seat). An opponent tag played by more than one kind of pilot is split by pilot. Where every
    game had the tag, the deck's results are tested against the game's own expectation (a share of the decided games'
    win, half the Borda), which keeps draws out of the null. p-values are Holm-adjusted across the deck's rows."""
    obs = []
    for g in per_game:
        mine = [s for s in g["seats"] if s["deck"] == deck]
        if not mine:
            continue
        others = [s for s in g["seats"] if s["deck"] != deck]
        n_seats = len(g["seats"])
        obs.append((mine[0]["won"], mine[0]["borda"], (1.0 / n_seats) if g["decided"] else 0.0,
                    {(t, s["pilot"]) for s in others for t in s["tags"]}))
    pilots = {p for o in obs for _, p in o[3]}
    rows: dict[str, dict] = {}
    for opp_tag, opp_pilot in sorted({t for o in obs for t in o[3]}):
        with_obs = [o for o in obs if (opp_tag, opp_pilot) in o[3]]
        without_obs = [o for o in obs if (opp_tag, opp_pilot) not in o[3]]
        n_with = len(with_obs)
        wins_with = [o[0] for o in with_obs]
        borda_with = [o[1] for o in with_obs]
        exp_with = sum(o[2] for o in with_obs) / n_with
        lo, hi = wilson_ci(int(sum(wins_with)), n_with)
        if n_with >= 2 and len(without_obs) >= 2:
            t_val, p_val = welch_t(borda_with, [o[1] for o in without_obs], null_var=5.0 / 36.0)
            wr_t, wr_p = welch_t(wins_with, [o[0] for o in without_obs], null_var=max(exp_with * (1.0 - exp_with), 1e-6))
            test_kind = "welch_two_sample"
        elif n_with >= 2:
            t_val, p_val = one_sample_t(borda_with, 0.5, null_var=5.0 / 36.0)
            wr_t, wr_p = one_sample_t([o[0] - o[2] for o in with_obs], 0.0, null_var=max(exp_with * (1.0 - exp_with), 1e-6))
            test_kind = "one_sample"
        else:
            t_val = p_val = wr_t = wr_p = None
            test_kind = "insufficient_n"
        rows[opp_tag if len(pilots) <= 1 else f"{opp_tag} ({opp_pilot})"] = {
            "games": n_with,
            "wins": int(sum(wins_with)),
            "win_rate": round(sum(wins_with) / n_with, 4),
            "ci95": [round(lo, 4), round(hi, 4)],
            "delta_wr": round(sum(wins_with) / n_with - summary["win_rate"], 4),
            "avg_borda": round(sum(borda_with) / n_with, 4),
            "delta_borda": round(sum(borda_with) / n_with - summary["avg_borda"], 4),
            "tstat": t_val,
            "pvalue": p_val,
            "wr_tstat": wr_t,
            "wr_pvalue": wr_p,
            "test": test_kind,
        }
    for key in ("pvalue", "wr_pvalue"):
        for row, adj in zip(rows.values(), holm([r[key] for r in rows.values()]), strict=True):
            row[f"{key}_holm"] = adj
    return rows


def _pooled_worth(ratings: list[dict]) -> tuple[float, float]:
    """The decks' log-worth weighted by its precision, and its error."""
    weights = [1.0 / rating["se"] ** 2 for rating in ratings if rating["se"] > 1e-6]
    if not weights:
        return 0.0, 0.0
    worth = sum(weight * rating["log_worth"] for weight, rating in zip(weights, (r for r in ratings if r["se"] > 1e-6), strict=True))
    return worth / sum(weights), 1.0 / math.sqrt(sum(weights))
