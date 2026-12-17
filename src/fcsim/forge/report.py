"""Bulk simulation aggregation and reporting for Forge + LLM Commander pods."""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path


def wilson_ci(wins: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score 95% confidence interval for a win proportion."""
    if total <= 0:
        return 0.0, 0.0
    p = wins / total
    denom = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total) / denom
    return max(0.0, center - half), min(1.0, center + half)


def load_games(paths: list[str | Path]) -> list[dict]:
    """Load Forge game results from any mix of batch directories, single game directories, or JSON files."""
    found: list[dict] = []
    seen_paths: set[Path] = set()
    for raw in paths:
        p = Path(raw)
        if p.is_file() and p.suffix == ".json":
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
        # Batch directory containing games/*/result.json
        for child in sorted(p.glob("games/*/result.json")):
            if child.resolve() not in seen_paths:
                seen_paths.add(child.resolve())
                found.append(json.loads(child.read_text(encoding="utf-8")))
    return found


def aggregate_forge(paths: list[str | Path]) -> dict:
    """Aggregate win rates, turn lengths, deck metrics, card impact, and LLM/runtime telemetry. A game a subscription limit
    stopped part way (`stopped`) is counted apart and in nothing else: it was neither won nor drawn."""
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
    hybrid_handled = 0
    hybrid_escalated = 0
    hybrid_agreements = 0
    hybrid_disagreements = 0
    hybrid_reasons: Counter[str] = Counter()
    win_conditions: Counter[str] = Counter()
    fallback_reasons: Counter[str] = Counter()
    dropped_casts: Counter[str] = Counter()  # casts from effects the bridge did not make: not fallbacks, no AI played

    decks: dict[str, dict] = {}
    cards: dict[str, dict[str, dict]] = {}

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

        llm_meta = g.get("llm") or {}
        total_cost_usd += float(llm_meta.get("estimated_cost_usd") or 0.0)
        for seat_llm in (llm_meta.get("by_seat") or {}).values():
            fallback_reasons.update(seat_llm.get("fallback_reasons") or {})

        for seat in stats.get("seats") or []:
            name = seat["name"]
            won = (not is_draw) and (winner == name)
            d = decks.setdefault(
                name,
                {
                    "games": 0,
                    "wins": 0,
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
                },
            )
            d["games"] += 1
            d["wins"] += int(won)
            d["modes"][seat.get("mode", "ai")] += 1
            d["turns"] += int(seat.get("turns") or 0)
            d["spells"] += int(seat.get("spells_cast") or 0)
            d["commander_casts"] += int(seat.get("commander_casts") or 0)
            d["lands"] += int(seat.get("lands_played") or 0)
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
            hyb = seat.get("hybrid")
            if isinstance(hyb, dict):
                hybrid_handled += int(hyb.get("handled_locally") or 0)
                hybrid_escalated += int(hyb.get("escalated") or 0)
                hybrid_agreements += int(hyb.get("agreements") or 0)
                hybrid_disagreements += int(hyb.get("disagreements") or 0)
                hybrid_reasons.update(hyb.get("escalation_reasons") or {})

            seen_set = set(seat.get("cards_seen") or [])
            played_set = set(seat.get("cards_played") or [])
            stuck_set = set(seat.get("nonlands_in_hand_at_end") or [])
            turns_log = seat.get("turns_log") or []  # games from 2026-12-13 on: the hand at the start of each of the seat's turns
            held = Counter(c for row in turns_log for c in set(row.get("hand") or []))
            deck_cards = cards.setdefault(name, {})
            for cname in seen_set | played_set:
                c = deck_cards.setdefault(cname, {"seen": 0, "played": 0, "won_when_seen": 0, "won_when_played": 0, "stuck_at_end": 0})
                if cname in seen_set:
                    c["seen"] += 1
                    c["won_when_seen"] += int(won)
                    if turns_log:
                        c["seen_logged"] = c.get("seen_logged", 0) + 1
                        c["turns_held"] = c.get("turns_held", 0) + held[cname]
                if cname in played_set:
                    c["played"] += 1
                    c["won_when_played"] += int(won)
                if cname in stuck_set:
                    c["stuck_at_end"] += 1

    # Serialize Counter objects
    deck_summary = {}
    for name, d in decks.items():
        lo, hi = wilson_ci(d["wins"], d["games"])
        deck_summary[name] = {
            "games": d["games"],
            "wins": d["wins"],
            "win_rate": round(d["wins"] / d["games"], 4) if d["games"] else 0.0,
            "ci95": [round(lo, 4), round(hi, 4)],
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
        **({"hybrid": {
            "handled_locally": hybrid_handled,
            "escalated": hybrid_escalated,
            "local_rate": round(hybrid_handled / (hybrid_handled + hybrid_escalated), 4),
            "agreements": hybrid_agreements,
            "disagreements": hybrid_disagreements,
            "escalation_reasons": dict(hybrid_reasons.most_common()),
        }} if (hybrid_handled + hybrid_escalated) > 0 else {}),
        "decks": deck_summary,
        "cards": cards,
    }


def render_report(summary: dict, *, deck: str | None = None) -> str:
    """Render an aggregated Forge sim summary for terminal display."""
    n = summary["games"]
    stopped = summary.get("stopped") or 0
    if n == 0:
        return "No Forge game results found." + (f" ({stopped} stopped by a subscription limit.)" if stopped else "")
    lines = [
        f"FORGE SIM REPORT  {n} game(s) ({summary['decided']} decided, {summary['draws']} draw/cap, {summary['errors']} error(s))"
        + (f"; {stopped} more stopped by a subscription limit, left out" if stopped else ""),
        f"  Avg rounds: {summary['avg_rounds']:.1f} (decided wins: {summary['avg_win_round'] or '-'}) | "
        f"Engine time: {summary['elapsed_seconds']:.1f}s ({summary['avg_seconds_per_game']:.2f}s/game)",
    ]
    if summary["llm_calls"] or summary["estimated_cost_usd"]:
        lines.append(
            f"  LLM telemetry: {summary['llm_calls']} call(s) ({summary['llm_calls'] / n:.1f}/game), "
            f"{summary['auto_passes']} auto-passes, {summary['ai_fallbacks']} AI fallbacks, "
            f"${summary['estimated_cost_usd']:.2f} est. (${summary['estimated_cost_usd'] / n:.2f}/game)"
        )
    hyb = summary.get("hybrid")
    if hyb:
        tot = hyb["handled_locally"] + hyb["escalated"]
        lines.append(
            f"  Hybrid telemetry: {hyb['handled_locally']}/{tot} local ({hyb['local_rate'] * 100:.1f}%), "
            f"{hyb['escalated']} escalated, {hyb['agreements']} agreements, {hyb['disagreements']} disagreements"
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
    lines.append("DECKS                    mode       games  wins    win%     95% CI      spells  cmd  lands  winR  elimR")
    for name, d in sorted(summary["decks"].items(), key=lambda kv: (-kv[1]["win_rate"], -kv[1]["wins"], kv[0])):
        modes = "/".join(f"{k}:{v}" for k, v in d["modes"].items())
        lo, hi = d["ci95"]
        wr = f"{d['win_rate'] * 100:5.1f}%"
        ci = f"[{lo * 100:4.1f}-{hi * 100:4.1f}%]"
        winr = f"{d['avg_win_round']:.1f}" if d["avg_win_round"] is not None else "-"
        elmr = f"{d['avg_elim_round']:.1f}" if d["avg_elim_round"] is not None else "-"
        lines.append(
            f"  {name[:22]:<22} {modes[:10]:<10} {d['games']:>5}  {d['wins']:>4}  {wr}  {ci:<13} "
            f"{d['avg_spells']:>6.1f}  {d['avg_commander_casts']:>3.1f}  {d['avg_lands']:>5.1f}  {winr:>4}  {elmr:>5}"
        )

    if deck:
        matched = [name for name in summary["cards"] if deck.casefold() in name.casefold()]
        for target in matched:
            base_wr = summary["decks"][target]["win_rate"]
            lines.append("")
            lines.append(f"CARDS FOR {target} (baseline win rate {base_wr * 100:.1f}%, sorted by win% delta when seen, min 2 seen):")
            lines.append("  card                                      seen  played  play%  win%|seen   delta  stuck   held")
            rows = []
            for cname, c in summary["cards"][target].items():
                if c["seen"] < 2:
                    continue
                play_pct = c["played"] / c["seen"] if c["seen"] else 0.0
                wr_seen = c["won_when_seen"] / c["seen"] if c["seen"] else 0.0
                delta = wr_seen - base_wr
                # turns it began in hand, per game it was seen in (games that logged hands only)
                held = f"{c['turns_held'] / c['seen_logged']:5.1f}" if c.get("seen_logged") else "    -"
                rows.append((delta, c["seen"], cname, c["played"], play_pct, wr_seen, c["stuck_at_end"], held))
            rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
            for delta, seen, cname, played, play_pct, wr_seen, stuck, held in rows:
                lines.append(
                    f"  {cname[:40]:<40} {seen:>5}  {played:>6}  {play_pct * 100:4.0f}%   {wr_seen * 100:5.1f}%  {delta * 100:+5.1f}%  {stuck:>5}  {held}"
                )
    return "\n".join(lines)


def render_against(a: dict, b: dict) -> str:
    """Side-by-side comparison of two Forge sim batches (A vs B)."""
    lines = [
        f"FORGE A/B COMPARISON  A: {a['games']} game(s)  vs  B: {b['games']} game(s)",
        f"  Avg win round: A={a['avg_win_round'] or '-'}  B={b['avg_win_round'] or '-'} | "
        f"Draws: A={a['draws']}  B={b['draws']} | Sec/game: A={a['avg_seconds_per_game']:.2f}s  B={b['avg_seconds_per_game']:.2f}s",
        "",
        "DECK                     A win% (W/N)        B win% (W/N)        delta   A spells  B spells",
    ]
    all_decks = list(dict.fromkeys([*a["decks"], *b["decks"]]))
    for name in all_decks:
        da = a["decks"].get(name)
        db = b["decks"].get(name)
        sa = f"{da['win_rate'] * 100:5.1f}% ({da['wins']}/{da['games']})" if da else "-"
        sb = f"{db['win_rate'] * 100:5.1f}% ({db['wins']}/{db['games']})" if db else "-"
        delta = f"{(da['win_rate'] - db['win_rate']) * 100:+5.1f}%" if da and db else "-"
        spa = f"{da['avg_spells']:>6.1f}" if da else "     -"
        spb = f"{db['avg_spells']:>6.1f}" if db else "     -"
        lines.append(f"  {name[:22]:<22} {sa:<19} {sb:<19} {delta:>6}   {spa}    {spb}")
    return "\n".join(lines)
