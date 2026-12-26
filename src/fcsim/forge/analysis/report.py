"""The report on any number of games: decks, matchups, archetypes, seats, pilots and cards."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from ...workshop.tags import build_tag_registry, lookup_deck_tags, normalize_tags
from .attribution import stratified_card_attribution
from .directory import load_games
from .records import borda_scores, deck_labels, errored, extract_finish_order, finish_ranks, relabeled, seat_list, seat_pilot
from .significance import holm, one_sample_t, p_text, welch_t, wilson_ci, within_game_z
from .strength import fit_plackett_luce, pl_difference


def aggregate_forge(
    paths: list[str | Path],
    *,
    tag_registry: Mapping[str, list[str]] | None = None,
    focus: str | None = None,
    pool_lists: bool = False,
) -> dict:
    """Aggregate win rates, turn lengths, deck metrics, tag analytics, card impact, and LLM/runtime telemetry.

    A row is one deck as one pilot played it: seats are keyed by name, pilot and list (see ``seat_list``), so two
    lists of one commander, or one list played by Forge's AI and by an LLM, are never pooled; labels say which is which.
    A game a pilot's halt stopped part way (`stopped`: a subscription limit, a spent budget, an API refusing every
    request) and a game the engine broke off (an error, or the watchdog) are counted apart and in nothing else: neither
    was won, drawn or lost. ``focus`` names the deck under test (a substring of its label); its seats are left out of the
    archetype-tag rows (``by_tag``), which then describe the opponents. Without it, any deck that sat in every game (but
    not every deck) is taken as under test.
    """
    loaded = load_games(paths)
    played = [g for g in loaded if not g.get("stopped")]
    stopped = len(loaded) - len(played)
    games_raw = [g for g in played if not errored(g)]
    errors = len(played) - len(games_raw)
    total_games = len(games_raw)

    # Who played each seat, from what list: decides the rows (pass 1), then every game is told in row labels (pass 2)
    identities: dict[tuple[str, str, str | None], str | None] = {}
    seat_keys: list[dict[str, tuple[str, str, str | None]]] = []
    for g in games_raw:
        batch = g.get("_batch") or {}
        keys = {}
        for seat in (g.get("stats") or {}).get("seats") or []:
            list_id, path = seat_list(seat, batch)
            # `pool_lists`: the lists of one name are one row (a tuning run's variants), so a card is measured over
            # every list that ran it
            key = (str(seat["name"]), seat_pilot(seat, batch), None if pool_lists else list_id)
            identities.setdefault(key, path)
            keys[str(seat["name"])] = key
        seat_keys.append(keys)
    labels = deck_labels(identities)
    games = [relabeled(g, {n: labels[k] for n, k in keys.items()}) for g, keys in zip(games_raw, seat_keys, strict=True)]
    pilot_of = {labels[k]: k[1] for k in identities}

    draws = 0
    rounds_list: list[int] = []
    win_rounds: list[int] = []
    elapsed_ms_total = 0
    total_llm_calls = 0
    total_llm_fallbacks = 0
    total_auto_passes = 0
    total_cost_usd = 0.0
    unpriced_games = 0  # games whose model calls had no price: left out of the total, and said so
    win_conditions: Counter[str] = Counter()
    fallback_reasons: Counter[str] = Counter()
    dropped_casts: Counter[str] = Counter()  # casts from effects the bridge did not make: not fallbacks, no AI played

    registry: Mapping[str, list[str]] = build_tag_registry() if tag_registry is None else tag_registry

    decks: dict[str, dict] = {}
    all_finish_orders: list[list[list[str]]] = []
    # one entry per game for the tag tables and for pairing two batches game by game
    per_game: list[dict] = []

    for g, raw in zip(games, games_raw, strict=True):
        elapsed_ms_total += int(g.get("elapsed_ms") or 0)
        winner = g.get("winner")
        is_draw = bool(g.get("is_draw")) or winner is None
        if is_draw:
            draws += 1
        win_conditions[str(g.get("win_condition") or "unknown")] += 1
        stats = g.get("stats") or {}
        rounds = int(stats.get("rounds") or 0)
        if rounds:
            rounds_list.append(rounds)
            if not is_draw:
                win_rounds.append(rounds)

        fo = extract_finish_order(g)
        if fo:
            all_finish_orders.append(fo)
        borda_map = borda_scores(fo)
        rank_map = finish_ranks(fo)

        llm_meta = g.get("llm") or {}
        if llm_meta.get("calls") and llm_meta.get("estimated_cost_usd") is None:
            unpriced_games += 1
        total_cost_usd += float(llm_meta.get("estimated_cost_usd") or 0.0)
        for seat_llm in (llm_meta.get("by_seat") or {}).values():
            fallback_reasons.update(seat_llm.get("fallback_reasons") or {})

        seats = stats.get("seats") or []
        n_seats = len(seats)
        default_rank = (n_seats + 1) / 2.0 if n_seats else 2.5
        game_seats: list[dict] = []
        raw_seats = (raw.get("stats") or {}).get("seats") or []

        for seat, raw_seat in zip(seats, raw_seats, strict=True):
            name = seat["name"]
            won = (not is_draw) and (winner == name)
            borda_val = borda_map.get(name, 0.5)
            rank_val = rank_map.get(name, default_rank)
            raw_tags = seat.get("tags")
            if isinstance(raw_tags, list) and raw_tags:
                stags = normalize_tags(str(t) for t in raw_tags)
            else:
                stags = lookup_deck_tags(str(raw_seat["name"]), registry, commanders=seat.get("commanders"))
            game_seats.append({"deck": name, "name": str(raw_seat["name"]), "pilot": pilot_of[name], "tags": stags,
                               "won": 1.0 if won else 0.0, "borda": borda_val})
            d = decks.setdefault(
                name,
                {
                    "games": 0,
                    "wins": 0,
                    "borda_sum": 0.0,
                    "rank_sum": 0.0,
                    "modes": Counter(),
                    "turns": 0,
                    "spells": 0,
                    "commander_casts": 0,
                    "lands": 0,
                    "win_rounds": [],
                    "elim_rounds": [],
                    "llm_calls": 0,
                    "ai_fallbacks": 0,
                    "auto_passes": 0,
                    "tags": set(),
                },
            )
            d["games"] += 1
            d["wins"] += int(won)
            d["borda_sum"] += borda_val
            d["rank_sum"] += rank_val
            d["modes"][pilot_of[name]] += 1
            d["turns"] += int(seat.get("turns") or 0)
            d["spells"] += int(seat.get("spells_cast") or 0)
            d["commander_casts"] += int(seat.get("commander_casts") or 0)
            d["lands"] += int(seat.get("lands_played") or 0)
            d["tags"].update(stags)
            if won and rounds:
                d["win_rounds"].append(rounds)
            elim = int(seat.get("eliminated_round") or 0)
            if elim > 0 and not won:
                d["elim_rounds"].append(elim)
            llm_c = int(seat.get("llm_calls") or 0)
            ai_fb = int(seat.get("ai_fallbacks") or 0)
            fallback_reasons.update(seat.get("fallback_reasons") or {})  # the bridge's own: an answer it could not carry out
            dropped_casts.update({f"{name}: {why}": n for why, n in (seat.get("dropped_casts") or {}).items()})
            auto_p = int(seat.get("auto_passes") or 0)
            d["llm_calls"] += llm_c
            d["ai_fallbacks"] += ai_fb
            d["auto_passes"] += auto_p
            total_llm_calls += llm_c
            total_llm_fallbacks += ai_fb
            total_auto_passes += auto_p

        per_game.append({"seed": g.get("seed"), "rounds": rounds, "decided": not is_draw, "seats": game_seats})

    # Fit L2-penalized Plackett-Luce model across all games' full finish orders (pattern-compressed Newton-Raphson)
    pl_ratings = fit_plackett_luce(all_finish_orders)

    # Card attribution per deck (initial-position ITT + draw-turn stratified with cluster-robust SE)
    cards: dict[str, dict[str, dict]] = {
        name: stratified_card_attribution(games, name) for name in decks
    }

    deck_summary = {}
    for name, d in decks.items():
        lo, hi = wilson_ci(d["wins"], d["games"])
        pl = pl_ratings.get(name) or {}
        deck_summary[name] = {
            "games": d["games"],
            "wins": d["wins"],
            "win_rate": round(d["wins"] / d["games"], 4) if d["games"] else 0.0,
            "ci95": [round(lo, 4), round(hi, 4)],
            "avg_borda": round(d["borda_sum"] / d["games"], 4) if d["games"] else 0.0,
            "avg_finish_rank": round(d["rank_sum"] / d["games"], 2) if d["games"] else 0.0,
            "pl_elo": pl.get("elo", 1500.0),
            "pl_elo_se": pl.get("elo_se", 0.0),
            "pl_log_worth": pl.get("log_worth", 0.0),
            "pl_se": pl.get("se", 0.0),
            "pl_implied_wr4p": pl.get("implied_win_prob_4p", 0.25),
            "tags": sorted(d["tags"]),
            "pilot": pilot_of[name],
            "modes": dict(d["modes"]),
            "avg_spells": round(d["spells"] / d["games"], 2) if d["games"] else 0.0,
            "avg_commander_casts": round(d["commander_casts"] / d["games"], 2) if d["games"] else 0.0,
            "avg_lands": round(d["lands"] / d["games"], 2) if d["games"] else 0.0,
            "avg_win_round": round(sum(d["win_rounds"]) / len(d["win_rounds"]), 2) if d["win_rounds"] else None,
            "avg_elim_round": round(sum(d["elim_rounds"]) / len(d["elim_rounds"]), 2) if d["elim_rounds"] else None,
            "llm_calls": d["llm_calls"],
            "ai_fallbacks": d["ai_fallbacks"],
            "auto_passes": d["auto_passes"],
        }

    if focus:
        under_test = sorted(n for n in decks if focus.casefold() in n.casefold())
    else:
        everywhere = [n for n in decks if decks[n]["games"] == total_games]
        under_test = sorted(everywhere) if len(everywhere) < len(decks) else []

    by_tag = _tag_rows(per_game, set(under_test), pl_ratings, deck_summary)
    vs_tag = {name: _matchup_rows(per_game, name, deck_summary[name]) for name in decks}

    return {
        "games": total_games,
        "decided": total_games - draws,
        "draws": draws,
        "errors": errors,
        "stopped": stopped,
        "avg_rounds": round(sum(rounds_list) / len(rounds_list), 2) if rounds_list else 0.0,
        "avg_win_round": round(sum(win_rounds) / len(win_rounds), 2) if win_rounds else None,
        "win_conditions": dict(win_conditions),
        "elapsed_seconds": round(elapsed_ms_total / 1000.0, 2),
        "avg_seconds_per_game": round((elapsed_ms_total / 1000.0) / total_games, 2) if total_games else 0.0,
        "llm_calls": total_llm_calls,
        "ai_fallbacks": total_llm_fallbacks,
        "fallback_reasons": dict(fallback_reasons.most_common()),
        "dropped_casts": dict(dropped_casts.most_common()),
        "auto_passes": total_auto_passes,
        "estimated_cost_usd": round(total_cost_usd, 4),
        "unpriced_games": unpriced_games,
        "pilots": dict(Counter(pilot_of[s["deck"]] for g in per_game for s in g["seats"])),
        "decks": deck_summary,
        "pl": {n: {"log_worth": r["log_worth"], "se": r["se"], "cov": r["cov"]} for n, r in pl_ratings.items()},
        "under_test": under_test,
        "by_tag": by_tag,
        "vs_tag": vs_tag,
        "per_game": per_game,
        "cards": cards,
    }


def _tag_rows(per_game: list[dict], under_test: set[str], pl_ratings: dict, deck_summary: dict) -> dict[str, dict]:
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
    elo_scale = 400.0 / math.log(10.0)
    rows: dict[str, dict] = {}
    for (tag, pilot), a in sorted(acc.items()):
        wr_t, wr_p = within_game_z(a["won_terms"])
        borda_t, borda_p = within_game_z(a["borda_terms"])
        lo, hi = wilson_ci(int(a["wins"]), a["seats"])
        # Precision-weighted pooled Plackett-Luce log-worth / Elo across decks with this tag
        wt_sum = theta_wt_sum = prec_sum = 0.0
        for d_name in a["decks"]:
            pl = pl_ratings.get(d_name)
            if not pl:
                continue
            se = float(pl.get("se") or 0.0)
            wt = 1.0 / (se * se) if se > 1e-6 else float(deck_summary[d_name]["games"])
            prec_sum += wt if se > 1e-6 else 0.0
            wt_sum += wt
            theta_wt_sum += wt * float(pl.get("log_worth") or 0.0)
        pooled_theta = (theta_wt_sum / wt_sum) if wt_sum > 0.0 else 0.0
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
            "pl_elo": round(1500.0 + elo_scale * pooled_theta, 1),
            "pl_se": round(1.0 / math.sqrt(prec_sum), 4) if prec_sum > 0.0 else 0.0,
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


def _pilot_line(summary: dict) -> str:
    pilots = summary.get("pilots") or {}
    named = {"ai": "Forge's AI", "llm": "an LLM", "random": "a random pilot", "search": "a search pilot"}
    return "  Seats by pilot: " + ", ".join(f"{named.get(p, p)} ({p}) {n}" for p, n in sorted(pilots.items(), key=lambda kv: -kv[1]))


def render_report(summary: dict, *, deck: str | None = None, by_tag: bool = False) -> str:
    """Render an aggregated Forge sim summary for terminal display."""
    n = summary["games"]
    stopped = summary.get("stopped") or 0
    errors = summary.get("errors") or 0
    left_out = (f"; {errors} errored or watchdog-killed game(s) left out" if errors else "") + (
        f"; {stopped} more stopped part way, left out" if stopped else "")
    if n == 0:
        return "No Forge game results found." + (f" ({left_out.lstrip('; ')}.)" if left_out else "")
    lines = [
        f"FORGE SIM REPORT  {n} game(s) ({summary['decided']} decided, {summary['draws']} draw/cap){left_out}",
        f"  Avg rounds: {summary['avg_rounds']:.1f} (decided wins: {summary['avg_win_round'] or '-'}) | "
        f"Engine time: {summary['elapsed_seconds']:.1f}s ({summary['avg_seconds_per_game']:.2f}s/game)",
    ]
    if summary.get("pilots"):
        lines.append(_pilot_line(summary))
    if summary["llm_calls"] or summary["estimated_cost_usd"] or summary.get("unpriced_games"):
        lines.append(
            f"  LLM telemetry: {summary['llm_calls']} call(s) ({summary['llm_calls'] / n:.1f}/game), "
            f"{summary['auto_passes']} auto-passes, {summary['ai_fallbacks']} AI fallbacks, "
            f"${summary['estimated_cost_usd']:.2f} est. (${summary['estimated_cost_usd'] / n:.2f}/game)"
            + (f", not counting {summary['unpriced_games']} game(s) with unpriced calls" if summary.get("unpriced_games") else "")
        )
    reasons = summary.get("fallback_reasons") or {}
    if reasons:
        lines.append("  Fallbacks to Forge AI, by reason (the 5 most common):")
        lines.extend(f"    {count:>5}  {reason[:150]}" for reason, count in list(reasons.items())[:5])
    dropped = summary.get("dropped_casts") or {}
    if dropped:
        lines.append(f"  Casts from effects the bridge did not make ({sum(dropped.values())}; the 5 most common):")
        lines.extend(f"    {count:>5}  {why[:150]}" for why, count in list(dropped.items())[:5])
    lines.append("")
    lines.append("DECKS                            pilot      games  wins    win%     95% CI         borda  PL-Elo  ±SE  spells  cmd  lands  winR  elimR")
    for name, d in sorted(summary["decks"].items(), key=lambda kv: (-kv[1]["win_rate"], -kv[1].get("avg_borda", 0.0), -kv[1]["wins"], kv[0])):
        lo, hi = d["ci95"]
        wr = f"{d['win_rate'] * 100:5.1f}%"
        ci = f"[{lo * 100:4.1f}-{hi * 100:4.1f}%]"
        borda = f"{d.get('avg_borda', 0.5) * 100:5.1f}%"
        elo = f"{d.get('pl_elo', 1500.0):6.0f}  {d.get('pl_elo_se', 0.0):3.0f}"
        winr = f"{d['avg_win_round']:.1f}" if d["avg_win_round"] is not None else "-"
        elmr = f"{d['avg_elim_round']:.1f}" if d["avg_elim_round"] is not None else "-"
        pilot = str(d.get("pilot") or "/".join(d["modes"]))
        lines.append(
            f"  {name[:30]:<30} {pilot[:10]:<10} {d['games']:>5}  {d['wins']:>4}  {wr}  {ci:<13} "
            f"{borda}  {elo}  {d['avg_spells']:>6.1f}  {d['avg_commander_casts']:>3.1f}  {d['avg_lands']:>5.1f}  {winr:>4}  {elmr:>5}"
        )

    matched = [name for name in summary["decks"] if deck and deck.casefold() in name.casefold()]
    ratings = summary.get("pl") or {}
    if len(matched) >= 2 and ratings:
        lines.append("")
        lines.append("PL-ELO DIFFERENCES (same fit; SE from its covariance, as the ratings share games)")
        for i, a in enumerate(matched):
            for b in matched[i + 1:]:
                diff = pl_difference(ratings, a, b)
                if diff is not None:
                    lines.append(f"  {a} - {b}: {diff[0]:+.0f} ± {diff[1]:.0f}")

    tag_summary = summary.get("by_tag") or {}
    if by_tag and tag_summary:
        lines.append("")
        under_test = summary.get("under_test") or []
        whose = (f"opponent seats only: {', '.join(under_test)} left out" if under_test else "every seat (no deck under test)")
        lines.append(f"ARCHETYPE TAGS ({whose}; win% against the game's own expectation, tests over games, Holm-adjusted p)")
        lines.append(
            "  tag                    pilot    decks  games  seats  wins    win%   exp%    borda  PL-Elo  z(bor)   p-val  Holm-p  winR"
        )
        for tag, t in sorted(
            tag_summary.items(),
            key=lambda kv: (-kv[1]["win_rate"], -kv[1].get("avg_borda", 0.0), -kv[1]["games"], kv[0]),
        ):
            tstat = f"{t['borda_z']:+6.2f}" if t.get("borda_z") is not None else "     -"
            winr = f"{t['avg_win_round']:4.1f}" if t.get("avg_win_round") is not None else "   -"
            lines.append(
                f"  {t.get('tag', tag)[:22]:<22} {t.get('pilot', '')[:8]:<8} {len(t.get('decks') or []):>5}  {t['games']:>5}  "
                f"{t.get('seats', t['games']):>5}  {t['wins']:>4}  {t['win_rate'] * 100:5.1f}%  "
                f"{t.get('expected_win_rate', 0.25) * 100:5.1f}%  {t.get('avg_borda', 0.5) * 100:5.1f}%  "
                f"{t.get('pl_elo', 1500.0):6.0f}  {tstat}  {p_text(t.get('borda_pvalue'))}  "
                f"{p_text(t.get('borda_pvalue_holm'))}  {winr}"
            )

    for target in matched:
        base_wr = summary["decks"][target]["win_rate"]
        base_borda = summary["decks"][target].get("avg_borda", 0.5)
        matchups = (summary.get("vs_tag") or {}).get(target) or {}
        if matchups:
            lines.append("")
            lines.append(
                f"MATCHUPS BY OPPONENT TAG FOR {target} (overall {base_wr * 100:.1f}% WR, {base_borda * 100:.1f}% borda; Holm-adjusted p):"
            )
            lines.append("  opp_tag                games  wins    win%    delta   borda  t-stat   p-val  Holm-p")
            for opp_tag, m in sorted(
                matchups.items(),
                key=lambda kv: (-kv[1]["win_rate"], -kv[1].get("avg_borda", 0.0), -kv[1]["games"], kv[0]),
            ):
                tstat = f"{m['tstat']:+6.2f}" if m.get("tstat") is not None else "     -"
                lines.append(
                    f"  {opp_tag[:22]:<22} {m['games']:>5}  {m['wins']:>4}  {m['win_rate'] * 100:5.1f}%  "
                    f"{m['delta_wr'] * 100:+6.1f}%  {m.get('avg_borda', 0.5) * 100:5.1f}%  {tstat}  "
                    f"{p_text(m.get('pvalue'))}  {p_text(m.get('pvalue_holm'))}"
                )

        if target in summary.get("cards", {}):
            lines.extend(_card_table(summary, target, base_wr))
    return "\n".join(lines)


def _card_table(summary: dict, target: str, base_wr: float) -> list[str]:
    """The deck's cards, each delta with its SE beside it, most reliable signal first (delta over SE, not the delta:
    sorting by the delta alone puts the noisiest cards at the top)."""
    rows = []
    ses = []
    for cname, c in summary["cards"][target].items():
        if c["seen"] < 2:
            continue
        play_pct = c["played"] / c["seen"] if c["seen"] else 0.0
        wr_seen = c["won_when_seen"] / c["seen"] if c["seen"] else 0.0
        strat_d, strat_se = c.get("stratified_wr_delta"), c.get("stratified_wr_se")
        pos_d, pos_se = c.get("pos_itt_wr_delta"), c.get("pos_itt_wr_se")
        best = (pos_d, pos_se) if pos_d is not None and pos_se else (strat_d, strat_se)
        z = best[0] / best[1] if best[0] is not None and best[1] else 0.0
        if best[1]:
            ses.append(best[1])
        strat_s = f"{strat_d * 100:+6.1f}% ±{strat_se * 100:4.1f}" if strat_d is not None and strat_se is not None else "             -"
        pos_s = f"{pos_d * 100:+6.1f}% ±{pos_se * 100:4.1f}" if pos_d is not None and pos_se is not None else "             -"
        pb_d, pb_se = c.get("pos_itt_borda_delta"), c.get("pos_itt_borda_se")
        pos_s += f"  {pb_d * 100:+6.1f} ±{pb_se * 100:4.1f}" if pb_d is not None and pb_se is not None else "              -"
        open_wr = c.get("opening_hand_wr")
        open_s = f"{open_wr * 100:5.1f}%" if open_wr is not None else "     -"
        # turns it began in hand, per game it was seen in (games that logged hands only)
        held = f"{c['turns_held'] / c['seen_logged']:5.1f}" if c.get("seen_logged") else "    -"
        dead = f"{c['avg_dead_turns']:5.1f}" if c.get("avg_dead_turns") is not None else "    -"
        rows.append((z, c["seen"], cname, play_pct, strat_s, pos_s, open_s, wr_seen, c["stuck_at_end"], dead, held))
    rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
    games = summary["decks"][target]["games"]
    # How far the games a card was seen in run above the baseline, on the average card: survival, not any card
    seen_lift = [c["won_when_seen"] / c["seen"] - base_wr for c in summary["cards"][target].values() if c["seen"] >= 2]
    ses.sort()
    floor = (f"a typical SE here is ±{ses[len(ses) // 2] * 100:.0f} points, so single-card deltas at {games} games are "
             "below the noise floor: read them as leads, not results" if ses else
             f"no card has an SE yet at {games} games")
    lines = [
        "",
        f"CARDS FOR {target} (baseline win rate {base_wr * 100:.1f}%, min 2 seen, sorted by delta / SE: posΔ where defined, else stratΔ)",
        f"  Note: {floor}.",
        *([f"  win%|seen runs {sum(seen_lift) / len(seen_lift) * 100:+.1f} points off the baseline on the average card: games "
           "that see more cards last longer, so it measures survival, not the card; posΔ (the card's place in the "
           "shuffled library, within each table) does not"] if seen_lift else []),
        "  card                                      seen  play%   stratΔ ±SE      posΔ ±SE   posΔBorda ±SE     z   openWR  win%|seen  stuck   dead   held",
    ]
    for z, seen, cname, play_pct, strat_s, pos_s, open_s, wr_seen, stuck, dead, held in rows:
        lines.append(
            f"  {cname[:40]:<40} {seen:>5}  {play_pct * 100:4.0f}%  {strat_s}  {pos_s}  {z:+5.1f}   {open_s}    {wr_seen * 100:5.1f}%  {stuck:>5}  {dead}  {held}"
        )
    return lines
