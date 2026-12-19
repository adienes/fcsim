"""Bulk simulation aggregation and reporting for Forge + LLM Commander pods."""

from __future__ import annotations

import json
import math
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from .stats import (
    _two_sided_t_p,
    borda_scores,
    extract_finish_order,
    finish_ranks,
    fit_plackett_luce,
    stratified_card_attribution,
)
from .tags import build_tag_registry, lookup_deck_tags, normalize_tags


def wilson_ci(wins: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score 95% confidence interval for a win proportion."""
    if total <= 0:
        return 0.0, 0.0
    p = wins / total
    denom = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total) / denom
    return max(0.0, center - half), min(1.0, center + half)


def _one_sample_t_test(
    values: list[float],
    mu0: float,
    *,
    null_var: float | None = None,
) -> tuple[float | None, float | None]:
    """One-sample Student-t test against `mu0`, returning `(t_stat, two_sided_p)`."""
    n = len(values)
    if n < 2:
        return None, None
    mean_v = sum(values) / n
    s2 = sum((x - mean_v) ** 2 for x in values) / (n - 1)
    if s2 > 1e-12:
        t_val = (mean_v - mu0) / math.sqrt(s2 / n)
        return round(t_val, 4), round(_two_sided_t_p(t_val, float(n - 1)), 6)
    if abs(mean_v - mu0) <= 1e-12:
        return 0.0, 1.0
    if null_var is not None and null_var > 0.0:
        t_val = (mean_v - mu0) / math.sqrt(null_var / n)
        return round(t_val, 4), round(_two_sided_t_p(t_val, float(n - 1)), 6)
    return None, None


def _welch_two_sample_t_test(
    xs: list[float],
    ys: list[float],
    *,
    null_var: float | None = None,
) -> tuple[float | None, float | None]:
    """Two-sample Welch t-test comparing `xs` vs `ys`, returning `(t_stat, two_sided_p)`."""
    n1, n2 = len(xs), len(ys)
    if n1 < 2 or n2 < 2:
        return None, None
    m1 = sum(xs) / n1
    m2 = sum(ys) / n2
    v1 = sum((x - m1) ** 2 for x in xs) / (n1 - 1)
    v2 = sum((y - m2) ** 2 for y in ys) / (n2 - 1)
    se2 = v1 / n1 + v2 / n2
    if se2 > 1e-12:
        t_val = (m1 - m2) / math.sqrt(se2)
        den = ((v1 / n1) ** 2) / (n1 - 1) + ((v2 / n2) ** 2) / (n2 - 1)
        df = (se2 * se2) / den if den > 1e-18 else float(n1 + n2 - 2)
        return round(t_val, 4), round(_two_sided_t_p(t_val, df), 6)
    if abs(m1 - m2) <= 1e-12:
        return 0.0, 1.0
    if null_var is not None and null_var > 0.0:
        t_val = (m1 - m2) / math.sqrt(null_var * (1.0 / n1 + 1.0 / n2))
        return round(t_val, 4), round(_two_sided_t_p(t_val, float(n1 + n2 - 2)), 6)
    return None, None


def _format_pval(p: float | None) -> str:
    if p is None:
        return "     -"
    if p < 0.001:
        return "<0.001"
    return f"{p:6.3f}"


def _load_jsonl_file(path: Path) -> list[dict]:
    records: list[dict] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for idx, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            if idx == len(lines) - 1:
                print(f"Warning: skipping truncated trailing JSONL line in {path}", file=sys.stderr)
                continue
            raise
        if isinstance(data, dict):
            records.append(data)
    return records


def load_games(paths: list[str | Path]) -> list[dict]:
    """Load Forge game results from batch directories, single game directories, JSON files, or compact JSONL files."""
    found: list[dict] = []
    seen_paths: set[Path] = set()
    for raw in paths:
        p = Path(raw)
        if p.is_file() and p.suffix == ".jsonl":
            rp = p.resolve()
            if rp not in seen_paths:
                seen_paths.add(rp)
                found.extend(g for g in _load_jsonl_file(p) if g.get("kind", "game_result") == "game_result")
            continue
        if p.is_file() and p.suffix == ".json":
            rp = p.resolve()
            if rp in seen_paths:
                continue
            seen_paths.add(rp)
            data = json.loads(p.read_text(encoding="utf-8"))
            if data.get("kind") == "game_result":
                found.append(data)
            elif "games" in data and isinstance(data["games"], list):
                found.extend(g for g in data["games"] if isinstance(g, dict))
            continue
        if not p.is_dir():
            continue
        # Direct single game dir
        res_file = p / "result.json"
        if res_file.is_file() and res_file.resolve() not in seen_paths:
            seen_paths.add(res_file.resolve())
            found.append(json.loads(res_file.read_text(encoding="utf-8")))
            continue
        # Compact JSONL shards in batch directory (including nested timestamped subdirs from run_batch.py)
        for jfile in sorted(p.rglob("results*.jsonl")):
            rp = jfile.resolve()
            if rp not in seen_paths:
                seen_paths.add(rp)
                found.extend(g for g in _load_jsonl_file(jfile) if g.get("kind", "game_result") == "game_result")
        # Legacy batch directory containing games/*/result.json (including nested timestamped batch dirs)
        for child in sorted(p.rglob("games/*/result.json")):
            if child.resolve() not in seen_paths:
                seen_paths.add(child.resolve())
                found.append(json.loads(child.read_text(encoding="utf-8")))
    return found


def aggregate_forge(
    paths: list[str | Path],
    *,
    tag_registry: Mapping[str, list[str]] | None = None,
) -> dict:
    """Aggregate win rates, turn lengths, deck metrics, tag analytics, card impact, and LLM/runtime telemetry. A game a
    pilot's halt stopped part way (`stopped`: a subscription limit, a spent budget, an API refusing every request) is counted
    apart and in nothing else: it was neither won nor drawn."""
    loaded = load_games(paths)
    games = [g for g in loaded if not g.get("stopped")]
    stopped = len(loaded) - len(games)
    total_games = len(games)
    draws = 0
    errors = 0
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
    # Tag-level & matchup-by-tag accumulators
    tag_obs: dict[str, dict] = {}
    deck_game_obs: dict[str, list[tuple[float, float, float, frozenset[str]]]] = {}

    for g in games:
        if g.get("error"):
            errors += 1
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

        seat_list = stats.get("seats") or []
        n_seats = len(seat_list)
        default_rank = (n_seats + 1) / 2.0 if n_seats else 2.5
        exp_wr = (1.0 / n_seats) if n_seats > 0 else 0.25

        # Resolve multi-label tags for each seat in this game (embedded tags first, falling back to registry)
        seat_tags_list: list[list[str]] = []
        for seat in seat_list:
            raw_tags = seat.get("tags")
            if isinstance(raw_tags, list) and raw_tags:
                resolved_tags = normalize_tags(str(t) for t in raw_tags)
            else:
                resolved_tags = lookup_deck_tags(
                    str(seat["name"]),
                    registry,
                    commanders=seat.get("commanders"),
                )
            seat_tags_list.append(resolved_tags)

        for seat_idx, seat in enumerate(seat_list):
            name = seat["name"]
            won = (not is_draw) and (winner == name)
            borda_val = borda_map.get(name, 0.5)
            rank_val = rank_map.get(name, default_rank)
            stags = seat_tags_list[seat_idx]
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
            d["modes"][seat.get("mode", "ai")] += 1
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

            # Accumulate per-tag seat-appearance stats
            for tag in stags:
                t_acc = tag_obs.setdefault(
                    tag,
                    {
                        "wins": [],
                        "borda": [],
                        "ranks": [],
                        "exp_wr": [],
                        "win_rounds": [],
                        "decks": set(),
                    },
                )
                t_acc["wins"].append(1.0 if won else 0.0)
                t_acc["borda"].append(borda_val)
                t_acc["ranks"].append(rank_val)
                t_acc["exp_wr"].append(exp_wr)
                if won and rounds:
                    t_acc["win_rounds"].append(rounds)
                t_acc["decks"].add(name)

            # Accumulate deck-vs-opponent-tag observations
            opp_tags: set[str] = set()
            for other_idx, other_tags in enumerate(seat_tags_list):
                if other_idx != seat_idx:
                    opp_tags.update(other_tags)
            deck_game_obs.setdefault(name, []).append(
                (1.0 if won else 0.0, borda_val, exp_wr, frozenset(opp_tags))
            )

    # Fit L2-penalized Plackett-Luce model across all games' full finish orders (pattern-compressed Newton-Raphson)
    pl_ratings = fit_plackett_luce(all_finish_orders)

    # Card attribution per deck (initial-position ITT + draw-turn stratified with cluster-robust SE)
    cards: dict[str, dict[str, dict]] = {
        name: stratified_card_attribution(games, name) for name in decks
    }

    # Serialize Counter objects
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
            "pl_log_worth": pl.get("log_worth", 0.0),
            "pl_se": pl.get("se", 0.0),
            "pl_implied_wr4p": pl.get("implied_win_prob_4p", 0.25),
            "tags": sorted(d["tags"]),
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

    # Tag-level summary (`by_tag`): precision-weighted PL-Elo + one-sample t-tests vs expected WR and 50% Borda
    elo_scale = 400.0 / math.log(10.0)
    by_tag: dict[str, dict] = {}
    for tag in sorted(tag_obs):
        acc = tag_obs[tag]
        n_tag = len(acc["wins"])
        w_tag = int(sum(acc["wins"]))
        lo, hi = wilson_ci(w_tag, n_tag)
        mu0_wr = sum(acc["exp_wr"]) / n_tag if n_tag else 0.25
        wr_t, wr_p = _one_sample_t_test(acc["wins"], mu0_wr, null_var=mu0_wr * (1.0 - mu0_wr))
        borda_t, borda_p = _one_sample_t_test(acc["borda"], 0.5, null_var=5.0 / 36.0)

        # Precision-weighted pooled Plackett-Luce log-worth / Elo across decks with this tag
        wt_sum = 0.0
        theta_wt_sum = 0.0
        prec_sum = 0.0
        for d_name in acc["decks"]:
            pl = pl_ratings.get(d_name)
            if not pl:
                continue
            se = float(pl.get("se") or 0.0)
            theta = float(pl.get("log_worth") or 0.0)
            if se > 1e-6:
                wt = 1.0 / (se * se)
                prec_sum += wt
            else:
                wt = float(decks[d_name]["games"])
            wt_sum += wt
            theta_wt_sum += wt * theta
        pooled_theta = (theta_wt_sum / wt_sum) if wt_sum > 0.0 else 0.0
        pooled_se = (1.0 / math.sqrt(prec_sum)) if prec_sum > 0.0 else 0.0
        pooled_elo = round(1500.0 + elo_scale * pooled_theta, 1)

        by_tag[tag] = {
            "games": n_tag,
            "wins": w_tag,
            "win_rate": round(w_tag / n_tag, 4) if n_tag else 0.0,
            "ci95": [round(lo, 4), round(hi, 4)],
            "avg_borda": round(sum(acc["borda"]) / n_tag, 4) if n_tag else 0.0,
            "avg_finish_rank": round(sum(acc["ranks"]) / n_tag, 2) if n_tag else 0.0,
            "pl_elo": pooled_elo,
            "pl_se": round(pooled_se, 4),
            "wr_tstat": wr_t,
            "wr_pvalue": wr_p,
            "borda_tstat": borda_t,
            "borda_pvalue": borda_p,
            "avg_win_round": round(sum(acc["win_rounds"]) / len(acc["win_rounds"]), 2) if acc["win_rounds"] else None,
            "decks": sorted(acc["decks"]),
        }

    # Deck-vs-opponent-tag matchup matrix (`vs_tag`)
    vs_tag: dict[str, dict[str, dict]] = {}
    for d_name, obs in deck_game_obs.items():
        base_wr = deck_summary[d_name]["win_rate"]
        base_borda = deck_summary[d_name]["avg_borda"]
        seen_opp_tags = sorted({t for _, _, _, otags in obs for t in otags})
        matchups: dict[str, dict] = {}
        for opp_tag in seen_opp_tags:
            with_obs = [o for o in obs if opp_tag in o[3]]
            without_obs = [o for o in obs if opp_tag not in o[3]]
            n_with = len(with_obs)
            wins_with_list = [o[0] for o in with_obs]
            borda_with_list = [o[1] for o in with_obs]
            exp_wr_with = sum(o[2] for o in with_obs) / n_with if n_with else 0.25
            w_with = int(sum(wins_with_list))
            wr_with = (w_with / n_with) if n_with else 0.0
            borda_with = (sum(borda_with_list) / n_with) if n_with else 0.0
            lo, hi = wilson_ci(w_with, n_with)

            if n_with >= 2 and len(without_obs) >= 2:
                t_val, p_val = _welch_two_sample_t_test(
                    borda_with_list, [o[1] for o in without_obs], null_var=5.0 / 36.0
                )
                wr_t_val, wr_p_val = _welch_two_sample_t_test(
                    wins_with_list, [o[0] for o in without_obs], null_var=exp_wr_with * (1.0 - exp_wr_with)
                )
                test_kind = "welch_two_sample"
            elif n_with >= 2:
                t_val, p_val = _one_sample_t_test(borda_with_list, 0.5, null_var=5.0 / 36.0)
                wr_t_val, wr_p_val = _one_sample_t_test(
                    wins_with_list, exp_wr_with, null_var=exp_wr_with * (1.0 - exp_wr_with)
                )
                test_kind = "one_sample"
            else:
                t_val, p_val = None, None
                wr_t_val, wr_p_val = None, None
                test_kind = "insufficient_n"

            matchups[opp_tag] = {
                "games": n_with,
                "wins": w_with,
                "win_rate": round(wr_with, 4),
                "ci95": [round(lo, 4), round(hi, 4)],
                "delta_wr": round(wr_with - base_wr, 4),
                "avg_borda": round(borda_with, 4),
                "delta_borda": round(borda_with - base_borda, 4),
                "tstat": t_val,
                "pvalue": p_val,
                "wr_tstat": wr_t_val,
                "wr_pvalue": wr_p_val,
                "test": test_kind,
            }
        vs_tag[d_name] = matchups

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
        "decks": deck_summary,
        "by_tag": by_tag,
        "vs_tag": vs_tag,
        "cards": cards,
    }


def render_report(summary: dict, *, deck: str | None = None, by_tag: bool = False) -> str:
    """Render an aggregated Forge sim summary for terminal display."""
    n = summary["games"]
    stopped = summary.get("stopped") or 0
    if n == 0:
        return "No Forge game results found." + (f" ({stopped} stopped part way.)" if stopped else "")
    lines = [
        f"FORGE SIM REPORT  {n} game(s) ({summary['decided']} decided, {summary['draws']} draw/cap, {summary['errors']} error(s))"
        + (f"; {stopped} more stopped part way, left out" if stopped else ""),
        f"  Avg rounds: {summary['avg_rounds']:.1f} (decided wins: {summary['avg_win_round'] or '-'}) | "
        f"Engine time: {summary['elapsed_seconds']:.1f}s ({summary['avg_seconds_per_game']:.2f}s/game)",
    ]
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
    lines.append("DECKS                    mode       games  wins    win%     95% CI         borda  PL-Elo  spells  cmd  lands  winR  elimR")
    for name, d in sorted(summary["decks"].items(), key=lambda kv: (-kv[1]["win_rate"], -kv[1].get("avg_borda", 0.0), -kv[1]["wins"], kv[0])):
        modes = "/".join(f"{k}:{v}" for k, v in d["modes"].items())
        lo, hi = d["ci95"]
        wr = f"{d['win_rate'] * 100:5.1f}%"
        ci = f"[{lo * 100:4.1f}-{hi * 100:4.1f}%]"
        borda = f"{d.get('avg_borda', 0.5) * 100:5.1f}%"
        elo = f"{d.get('pl_elo', 1500.0):6.0f}"
        winr = f"{d['avg_win_round']:.1f}" if d["avg_win_round"] is not None else "-"
        elmr = f"{d['avg_elim_round']:.1f}" if d["avg_elim_round"] is not None else "-"
        lines.append(
            f"  {name[:22]:<22} {modes[:10]:<10} {d['games']:>5}  {d['wins']:>4}  {wr}  {ci:<13} "
            f"{borda}  {elo}  {d['avg_spells']:>6.1f}  {d['avg_commander_casts']:>3.1f}  {d['avg_lands']:>5.1f}  {winr:>4}  {elmr:>5}"
        )

    tag_summary = summary.get("by_tag") or {}
    if by_tag and tag_summary:
        lines.append("")
        lines.append(
            "ARCHETYPE TAGS           decks  games  wins    win%     95% CI        borda  PL-Elo  t-stat   p-val  winR"
        )
        for tag, t in sorted(
            tag_summary.items(),
            key=lambda kv: (-kv[1]["win_rate"], -kv[1].get("avg_borda", 0.0), -kv[1]["games"], kv[0]),
        ):
            lo, hi = t["ci95"]
            wr = f"{t['win_rate'] * 100:5.1f}%"
            ci = f"[{lo * 100:4.1f}-{hi * 100:4.1f}%]"
            borda = f"{t.get('avg_borda', 0.5) * 100:5.1f}%"
            elo = f"{t.get('pl_elo', 1500.0):6.0f}"
            tstat = f"{t['borda_tstat']:+6.2f}" if t.get("borda_tstat") is not None else "     -"
            pval = _format_pval(t.get("borda_pvalue"))
            winr = f"{t['avg_win_round']:4.1f}" if t.get("avg_win_round") is not None else "   -"
            lines.append(
                f"  {tag[:22]:<22} {len(t.get('decks') or []):>5}  {t['games']:>5}  {t['wins']:>4}  "
                f"{wr}  {ci:<13} {borda}  {elo}  {tstat}  {pval}  {winr}"
            )

    if deck:
        matched = [name for name in summary["decks"] if deck.casefold() in name.casefold()]
        for target in matched:
            base_wr = summary["decks"][target]["win_rate"]
            base_borda = summary["decks"][target].get("avg_borda", 0.5)
            matchups = (summary.get("vs_tag") or {}).get(target) or {}
            if matchups:
                lines.append("")
                lines.append(
                    f"MATCHUPS BY OPPONENT TAG FOR {target} (overall {base_wr * 100:.1f}% WR, {base_borda * 100:.1f}% borda):"
                )
                lines.append("  opp_tag                games  wins    win%    delta   borda  t-stat   p-val")
                for opp_tag, m in sorted(
                    matchups.items(),
                    key=lambda kv: (-kv[1]["win_rate"], -kv[1].get("avg_borda", 0.0), -kv[1]["games"], kv[0]),
                ):
                    wr = f"{m['win_rate'] * 100:5.1f}%"
                    delta = f"{m['delta_wr'] * 100:+6.1f}%"
                    borda = f"{m.get('avg_borda', 0.5) * 100:5.1f}%"
                    tstat = f"{m['tstat']:+6.2f}" if m.get("tstat") is not None else "     -"
                    pval = _format_pval(m.get("pvalue"))
                    lines.append(
                        f"  {opp_tag[:22]:<22} {m['games']:>5}  {m['wins']:>4}  {wr}  {delta}  {borda}  {tstat}  {pval}"
                    )

            if target not in summary.get("cards", {}):
                continue
            lines.append("")
            lines.append(
                f"CARDS FOR {target} (baseline win rate {base_wr * 100:.1f}%, sorted by pos/stratified WR delta, min 2 seen):"
            )
            lines.append(
                "  card                                      seen  play%   stratΔ    ±SE    posΔ    openWR  win%|seen  stuck   dead   held"
            )
            rows = []
            for cname, c in summary["cards"][target].items():
                if c["seen"] < 2:
                    continue
                play_pct = c["played"] / c["seen"] if c["seen"] else 0.0
                wr_seen = c["won_when_seen"] / c["seen"] if c["seen"] else 0.0
                strat_d = c.get("stratified_wr_delta")
                strat_se = c.get("stratified_wr_se")
                pos_d = c.get("pos_itt_wr_delta")
                sort_key = pos_d if pos_d is not None else (strat_d if strat_d is not None else (wr_seen - base_wr))
                strat_s = f"{strat_d * 100:+6.1f}%" if strat_d is not None else "      -"
                se_s = f"{strat_se * 100:4.1f}%" if strat_se is not None else "    -"
                pos_s = f"{pos_d * 100:+6.1f}%" if pos_d is not None else "      -"
                open_wr = c.get("opening_hand_wr")
                open_s = f"{open_wr * 100:5.1f}%" if open_wr is not None else "     -"
                # turns it began in hand, per game it was seen in (games that logged hands only)
                held = f"{c['turns_held'] / c['seen_logged']:5.1f}" if c.get("seen_logged") else "    -"
                dead = f"{c['avg_dead_turns']:5.1f}" if c.get("avg_dead_turns") is not None else "    -"
                rows.append((sort_key, c["seen"], cname, play_pct, strat_s, se_s, pos_s, open_s, wr_seen, c["stuck_at_end"], dead, held))
            rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
            for _sk, seen, cname, play_pct, strat_s, se_s, pos_s, open_s, wr_seen, stuck, dead, held in rows:
                lines.append(
                    f"  {cname[:40]:<40} {seen:>5}  {play_pct * 100:4.0f}%  {strat_s}  {se_s}  {pos_s}   {open_s}    {wr_seen * 100:5.1f}%  {stuck:>5}  {dead}  {held}"
                )
    return "\n".join(lines)


def render_against(a: dict, b: dict) -> str:
    """Side-by-side comparison of two Forge sim batches (A vs B)."""
    lines = [
        f"FORGE A/B COMPARISON  A: {a['games']} game(s)  vs  B: {b['games']} game(s)",
        f"  Avg win round: A={a['avg_win_round'] or '-'}  B={b['avg_win_round'] or '-'} | "
        f"Draws: A={a['draws']}  B={b['draws']} | Sec/game: A={a['avg_seconds_per_game']:.2f}s  B={b['avg_seconds_per_game']:.2f}s",
        "",
        "DECK                     A win% (W/N)        B win% (W/N)        delta   A borda  B borda  A spells  B spells",
    ]
    all_decks = list(dict.fromkeys([*a["decks"], *b["decks"]]))
    for name in all_decks:
        da = a["decks"].get(name)
        db = b["decks"].get(name)
        sa = f"{da['win_rate'] * 100:5.1f}% ({da['wins']}/{da['games']})" if da else "-"
        sb = f"{db['win_rate'] * 100:5.1f}% ({db['wins']}/{db['games']})" if db else "-"
        delta = f"{(da['win_rate'] - db['win_rate']) * 100:+5.1f}%" if da and db else "-"
        ba = f"{da.get('avg_borda', 0.5) * 100:5.1f}%" if da else "     -"
        bb = f"{db.get('avg_borda', 0.5) * 100:5.1f}%" if db else "     -"
        spa = f"{da['avg_spells']:>6.1f}" if da else "     -"
        spb = f"{db['avg_spells']:>6.1f}" if db else "     -"
        lines.append(f"  {name[:22]:<22} {sa:<19} {sb:<19} {delta:>6}   {ba}   {bb}  {spa}    {spb}")
    return "\n".join(lines)
