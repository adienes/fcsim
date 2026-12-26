"""What each card of a deck did for it, from when it was seen and how the game ended."""

from __future__ import annotations

import math
from collections import Counter

from ..batch.records import borda_scores, extract_finish_order


def _mh_cluster_se(
    strata: list[tuple[float, list[int], list[int], dict[str, float]]],
    records: list[dict],
    key: str,
    delta: float,
    w_sum: float,
) -> float:
    """SE of the Mantel-Haenszel difference ``delta``: the larger of a game-clustered sandwich and a pooled-variance one.

    Most strata hold one or two drawn games. In the sandwich, a drawn game's residual is taken against its stratum's
    control mean plus ``delta``, since a one-game arm centred on its own mean has residual 0 and its variance would drop
    out; each game's terms are summed across the strata it sits in before squaring, since one game is a control in many.
    With a handful of drawn games of a 0/1 outcome (all of them lost, say) the sandwich still comes out near zero, so the
    pooled one, every game's variance taken as the outcome's variance over all games, sets a floor: at 40 games the
    sandwich alone covered 80% under the null, the larger of the two 95 to 97%.
    """
    psi = [0.0] * len(records)
    coef = [0.0] * len(records)
    for wt, d_idx, c_idx, control_means in strata:
        ref = control_means[key]
        for gi in d_idx:
            psi[gi] += wt / len(d_idx) * (records[gi][key] - ref - delta)
            coef[gi] += wt / len(d_idx)
        for gi in c_idx:
            psi[gi] -= wt / len(c_idx) * (records[gi][key] - ref)
            coef[gi] -= wt / len(c_idx)
    n = len(records)
    robust = math.sqrt(n / (n - 1.0) * sum(v * v for v in psi)) / w_sum
    ys = [r[key] for r in records]
    mean_y = sum(ys) / n
    s2 = sum((y - mean_y) ** 2 for y in ys) / (n - 1.0)
    model = math.sqrt(s2 * sum(c * c for c in coef)) / w_sum
    return max(robust, model)


def stratified_card_attribution(
    games: list[dict],
    deck_name: str,
    *,
    early_pos_cutoff: int = 20,
) -> dict[str, dict]:
    """Compute card attribution for ``deck_name`` combining:

    1. **Randomized Initial Library Position ITT** (when ``card_initial_pos`` is emitted by ``CrnShuffler``):
       compares ``E[Win | initial_pos < early_pos_cutoff] - E[Win | initial_pos >= early_pos_cutoff]``.
       Because initial post-shuffle position is randomized before play begins, this estimand is
       strictly unconfounded by game length, draw velocity, or elimination timing. The comparison is made within each
       table (the same opponents) and pooled by Mantel-Haenszel weights, so games pooled from many tables do not add
       the tables' differences to the noise; for win and for Borda. Whether the card was seen at all is no exposure to
       compare on: a seat that lasts longer sees more of its deck, so every card, basic lands too, looks better seen.
    2. **Draw-Turn Stratified Attribution** (when ``card_first_seen_round`` is emitted by ``GameTracker``):
       within each turn stratum ``t = 0..T``, restricts to seats that survived to take turn ``t``
       (``seat_turns >= t``) and had not yet seen card ``c`` prior to turn ``t``, comparing
       ``DrawTurn_c == t`` vs ``DrawTurn_c != t``, pooled by Mantel-Haenszel weights with a
       game-level cluster-robust sandwich SE (accounting for repeated control appearances across strata).
       Note: residual draw-velocity confounding can still affect draw-turn stratification in decks with
       large draw engines; prefer ``pos_itt_wr_delta`` when ``card_initial_pos`` is available.
    3. **Opening-Hand WR** and **Dead-Card Turns** (turns held unplayed in hand from ``turns_log``).

    Skips both ``stopped`` and ``error`` (e.g. WatchdogTimeout) game records.
    """
    records: list[dict] = []
    all_cards: set[str] = set()

    for g in games:
        if g.get("stopped") or g.get("error"):
            continue
        winner = g.get("winner")
        is_draw = bool(g.get("is_draw")) or winner is None
        stats = g.get("stats") or {}
        fo = extract_finish_order(g)
        borda_map = borda_scores(fo)

        for seat in stats.get("seats") or []:
            if seat.get("name") != deck_name:
                continue
            won = 1.0 if ((not is_draw) and winner == deck_name) else 0.0
            borda = borda_map.get(deck_name, 0.5)
            # Seat's own turn count (survived to take turn t, avoiding death-before-own-draw-step bias)
            seat_turns = int(seat.get("turns") or 0)

            seen_set = {str(c) for c in (seat.get("cards_seen") or [])}
            played_set = {str(c) for c in (seat.get("cards_played") or [])}
            stuck_set = {str(c) for c in (seat.get("nonlands_in_hand_at_end") or [])}

            raw_first = seat.get("card_first_seen_round")
            has_first_seen = isinstance(raw_first, dict)
            first_seen = {str(k): int(v) for k, v in raw_first.items()} if has_first_seen else {}

            raw_open = seat.get("opening_hand")
            opening_hand: set[str] = (
                {str(c) for c in raw_open}
                if isinstance(raw_open, list)
                else ({c for c, r in first_seen.items() if r == 0} if has_first_seen else set())
            )
            has_opening = isinstance(raw_open, list) or has_first_seen

            raw_pos = seat.get("card_initial_pos")
            initial_pos = {str(k): int(v) for k, v in raw_pos.items()} if isinstance(raw_pos, dict) else {}

            table = tuple(sorted(str(o.get("name")) for o in stats.get("seats") or [] if o is not seat))
            turns_log = seat.get("turns_log") or []
            held = Counter(str(c) for row in turns_log for c in set(row.get("hand") or []))
            has_log = bool(turns_log)

            all_cards.update(seen_set | played_set | set(first_seen) | set(initial_pos))
            records.append(
                {
                    "won": won,
                    "borda": borda,
                    "seat_turns": seat_turns,
                    "seen": seen_set,
                    "played": played_set,
                    "stuck": stuck_set,
                    "has_first_seen": has_first_seen,
                    "first_seen": first_seen,
                    "has_opening": has_opening,
                    "opening": opening_hand,
                    "initial_pos": initial_pos,
                    "table": table,
                    "held": held,
                    "has_log": has_log,
                }
            )

    n_games = len(records)
    if n_games == 0:
        return {}

    base_wr = sum(r["won"] for r in records) / n_games
    fs_records = [r for r in records if r["has_first_seen"]]
    max_turn = max((r["seat_turns"] for r in fs_records), default=0)

    # Precompute per-turn alive indices for fast O(N) per-card stratification
    alive_indices_by_turn: list[list[int]] = [
        [i for i, r in enumerate(fs_records) if t == 0 or r["seat_turns"] >= t]
        for t in range(max_turn + 1)
    ]

    out: dict[str, dict] = {}
    for cname in sorted(all_cards):
        seen_n = 0
        played_n = 0
        won_seen = 0
        won_played = 0
        stuck_n = 0
        seen_logged = 0
        turns_held = 0
        dead_turns = 0

        open_n = 0
        open_wins = 0.0
        non_open_n = 0
        non_open_wins = 0.0

        pos_by_table: dict[tuple, tuple[list[int], list[int]]] = {}

        for ri, r in enumerate(records):
            in_seen = cname in r["seen"]
            in_played = cname in r["played"]
            if in_seen:
                seen_n += 1
                won_seen += int(r["won"])
                if r["has_log"]:
                    seen_logged += 1
                    h = r["held"][cname]
                    turns_held += h
                    dead_turns += h if not in_played else max(0, h - 1)
            if in_played:
                played_n += 1
                won_played += int(r["won"])
            if cname in r["stuck"]:
                stuck_n += 1

            if r["has_opening"]:
                if cname in r["opening"]:
                    open_n += 1
                    open_wins += r["won"]
                else:
                    non_open_n += 1
                    non_open_wins += r["won"]

            if cname in r["initial_pos"]:
                early, late = pos_by_table.setdefault(r["table"], ([], []))
                (early if r["initial_pos"][cname] < early_pos_cutoff else late).append(ri)

        # Randomized initial-position ITT (strictly unconfounded by velocity/survival), within each table and pooled by
        # Mantel-Haenszel weights; a table where the card started early in no game, or late in none, says nothing
        pos_itt_delta = pos_itt_se = pos_borda_delta = pos_borda_se = None
        pos_strata: list[tuple[float, list[int], list[int], dict[str, float]]] = []
        pos_w = pos_wr_num = pos_borda_num = 0.0
        n_early = sum(len(e) for e, _ in pos_by_table.values())
        n_late = sum(len(lt) for _, lt in pos_by_table.values())
        for early, late in pos_by_table.values():
            if not early or not late:
                continue
            wt = len(early) * len(late) / (len(early) + len(late))
            mean = {key: sum(records[i][key] for i in late) / len(late) for key in ("won", "borda")}
            pos_wr_num += wt * (sum(records[i]["won"] for i in early) / len(early) - mean["won"])
            pos_borda_num += wt * (sum(records[i]["borda"] for i in early) / len(early) - mean["borda"])
            pos_w += wt
            pos_strata.append((wt, early, late, mean))
        if n_early >= 2 and n_late >= 2 and pos_w > 0.0:
            pos_itt_delta, pos_borda_delta = pos_wr_num / pos_w, pos_borda_num / pos_w
            pos_itt_se = _mh_cluster_se(pos_strata, records, "won", pos_itt_delta, pos_w)
            pos_borda_se = _mh_cluster_se(pos_strata, records, "borda", pos_borda_delta, pos_w)

        # Draw-turn stratified attribution with game-level cluster-robust sandwich SE
        w_sum = 0.0
        wr_num = 0.0
        borda_num = 0.0
        strat_drawn_n = 0
        strata_used = 0
        n_fs = len(fs_records)
        strata: list[tuple[float, list[int], list[int], dict[str, float]]] = []

        for t in range(max_turn + 1):
            d_idx: list[int] = []
            c_idx: list[int] = []
            for gi in alive_indices_by_turn[t]:
                fs = fs_records[gi]["first_seen"].get(cname)
                if fs is not None and fs < t:
                    continue
                if fs == t:
                    d_idx.append(gi)
                else:
                    c_idx.append(gi)

            n1 = len(d_idx)
            n0 = len(c_idx)
            if n1 < 1 or n0 < 1:
                continue

            strata_used += 1
            strat_drawn_n += n1
            wt = (n1 * n0) / (n1 + n0)
            p1 = sum(fs_records[gi]["won"] for gi in d_idx) / n1
            p0 = sum(fs_records[gi]["won"] for gi in c_idx) / n0
            b1 = sum(fs_records[gi]["borda"] for gi in d_idx) / n1
            b0 = sum(fs_records[gi]["borda"] for gi in c_idx) / n0

            w_sum += wt
            wr_num += wt * (p1 - p0)
            borda_num += wt * (b1 - b0)
            strata.append((wt, d_idx, c_idx, {"won": p0, "borda": b0}))

        wr_seen = won_seen / seen_n if seen_n else 0.0
        open_wr = (open_wins / open_n) if open_n else None
        open_delta = (
            (open_wins / open_n - non_open_wins / non_open_n)
            if (open_n > 0 and non_open_n > 0)
            else None
        )
        strat_wr_delta = (wr_num / w_sum) if w_sum > 0.0 else None
        strat_borda_delta = (borda_num / w_sum) if w_sum > 0.0 else None
        if w_sum > 0.0 and n_fs > 1:
            strat_wr_se = _mh_cluster_se(strata, fs_records, "won", strat_wr_delta, w_sum)
            strat_borda_se = _mh_cluster_se(strata, fs_records, "borda", strat_borda_delta, w_sum)
        else:
            strat_wr_se = None
            strat_borda_se = None

        entry: dict = {
            "seen": seen_n,
            "played": played_n,
            "won_when_seen": won_seen,
            "won_when_played": won_played,
            "stuck_at_end": stuck_n,
            "naive_wr_delta": round(wr_seen - base_wr, 4) if seen_n else 0.0,
            "opening_hand_n": open_n,
            "opening_hand_wins": int(open_wins),
            "opening_hand_wr": round(open_wr, 4) if open_wr is not None else None,
            "opening_hand_delta": round(open_delta, 4) if open_delta is not None else None,
            "pos_early_n": n_early,
            "pos_itt_wr_delta": round(pos_itt_delta, 4) if pos_itt_delta is not None else None,
            "pos_itt_wr_se": round(pos_itt_se, 4) if pos_itt_se is not None else None,
            "pos_itt_borda_delta": round(pos_borda_delta, 4) if pos_borda_delta is not None else None,
            "pos_itt_borda_se": round(pos_borda_se, 4) if pos_borda_se is not None else None,
            "stratified_n": strat_drawn_n,
            "stratified_strata": strata_used,
            "stratified_wr_delta": round(strat_wr_delta, 4) if strat_wr_delta is not None else None,
            "stratified_wr_se": round(strat_wr_se, 4) if strat_wr_se is not None else None,
            "stratified_borda_delta": round(strat_borda_delta, 4) if strat_borda_delta is not None else None,
            "stratified_borda_se": round(strat_borda_se, 4) if strat_borda_se is not None else None,
        }
        if seen_logged:
            entry["seen_logged"] = seen_logged
            entry["turns_held"] = turns_held
            entry["dead_turns"] = dead_turns
            entry["avg_dead_turns"] = round(dead_turns / seen_logged, 2)
        out[cname] = entry

    return out
