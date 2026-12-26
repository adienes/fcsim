"""The report on games counted together (`aggregate`), for a terminal."""

from __future__ import annotations

from .significance import p_text
from .strength import pl_difference

_PILOTS = {"ai": "Forge's AI", "llm": "an LLM", "random": "a random pilot", "search": "a search pilot"}


def pilot_line(summary: dict) -> str:
    pilots = sorted(summary["pilots"].items(), key=lambda kv: -kv[1])
    return "Seats by pilot: " + ", ".join(f"{_PILOTS.get(pilot, pilot)} ({pilot}) {n}" for pilot, n in pilots)


def _best_first(rows: dict[str, dict], count: str = "games") -> list[tuple[str, dict]]:
    return sorted(rows.items(), key=lambda kv: (-kv[1]["win_rate"], -kv[1]["avg_borda"], -kv[1][count], kv[0]))


def _or_dash(value: float | None, form: str) -> str:
    """The value as `form` says, or a dash in as much room."""
    return format(value, form) if value is not None else "-".rjust(len(format(0.0, form)))


def render_report(summary: dict, *, deck: str | None = None, by_tag: bool = False) -> str:
    """The decks; the archetypes with `by_tag`; and with `deck`, part of a deck's name, its matchups and its cards."""
    left_out = [f"{summary['errors']} errored or watchdog-killed game(s) left out"] if summary["errors"] else []
    left_out += [f"{summary['stopped']} more stopped part way, left out"] if summary["stopped"] else []
    if not summary["games"]:
        return "No Forge game results found." + (f" ({'; '.join(left_out)}.)" if left_out else "")
    wanted = [name for name in summary["decks"] if deck and deck.casefold() in name.casefold()]
    parts = [_head(summary, left_out), _decks(summary), _elo_differences(summary, wanted), _tags(summary) if by_tag else []]
    for name in wanted:
        parts += [_matchups(summary, name), _cards(summary, name)]
    return "\n\n".join("\n".join(part) for part in parts if part)


def _head(summary: dict, left_out: list[str]) -> list[str]:
    n = summary["games"]
    lines = [
        "; ".join([f"FORGE SIM REPORT  {n} game(s) ({summary['decided']} decided, {summary['draws']} draw/cap)", *left_out]),
        f"  Avg rounds: {summary['avg_rounds']:.1f} (decided wins: {summary['avg_win_round'] or '-'}) | "
        f"Engine time: {summary['elapsed_seconds']:.1f}s ({summary['avg_seconds_per_game']:.2f}s/game)",
        "  " + pilot_line(summary),
    ]
    if summary["llm_calls"] or summary["estimated_cost_usd"] or summary["unpriced_games"]:
        lines.append(f"  LLM telemetry: {summary['llm_calls']} call(s) ({summary['llm_calls'] / n:.1f}/game), "
                     f"{summary['auto_passes']} auto-passes, {summary['ai_fallbacks']} AI fallbacks, "
                     f"${summary['estimated_cost_usd']:.2f} est. (${summary['estimated_cost_usd'] / n:.2f}/game)"
                     + (f", not counting {summary['unpriced_games']} game(s) with unpriced calls" if summary["unpriced_games"] else ""))
    for counts, what in ((summary["fallback_reasons"], "Fallbacks to Forge AI, by reason (the 5 most common):"),
                         (summary["dropped_casts"], f"Casts from effects the bridge did not make ({sum(summary['dropped_casts'].values())}; the 5 most common):"),
                         (summary["unasked"], "Decided for the pilots without a question, by reason:")):
        if counts:
            shown = list(counts.items())[:None if counts is summary["unasked"] else 5]
            lines += [f"  {what}", *(f"    {count:>5}  {why[:150]}" for why, count in shown)]
    return lines


def _decks(summary: dict) -> list[str]:
    lines = ["DECKS                            pilot      games  wins    win%     95% CI         borda  PL-Elo  ±SE  spells  cmd  lands  winR  elimR"]
    for name, d in _best_first(summary["decks"], "wins"):
        low, high = d["ci95"]
        interval = f"[{low * 100:4.1f}-{high * 100:4.1f}%]"
        lines.append(f"  {name[:30]:<30} {d['pilot'][:10]:<10} {d['games']:>5}  {d['wins']:>4}  {d['win_rate'] * 100:5.1f}%  {interval:<13} "
                     f"{d['avg_borda'] * 100:5.1f}%  {d['pl_elo']:6.0f}  {d['pl_elo_se']:3.0f}  {d['avg_spells']:>6.1f}  {d['avg_commander_casts']:>3.1f}  "
                     f"{d['avg_lands']:>5.1f}  {_or_dash(d['avg_win_round'], '4.1f')}  {_or_dash(d['avg_elim_round'], '5.1f')}")
    return lines


def _elo_differences(summary: dict, wanted: list[str]) -> list[str]:
    pairs = [(a, b, pl_difference(summary["pl"], a, b)) for i, a in enumerate(wanted) for b in wanted[i + 1:]] if summary["pl"] else []
    if not pairs:
        return []
    return ["PL-ELO DIFFERENCES (same fit; SE from its covariance, as the ratings share games)",
            *(f"  {a} - {b}: {diff[0]:+.0f} ± {diff[1]:.0f}" for a, b, diff in pairs if diff is not None)]


def _tags(summary: dict) -> list[str]:
    if not summary["by_tag"]:
        return []
    whose = f"opponent seats only: {', '.join(summary['under_test'])} left out" if summary["under_test"] else "every seat (no deck under test)"
    lines = [f"ARCHETYPE TAGS ({whose}; win% against the game's own expectation, tests over games, Holm-adjusted p)",
             "  tag                    pilot    decks  games  seats  wins    win%   exp%    borda  PL-Elo  z(bor)   p-val  Holm-p  winR"]
    for _, t in _best_first(summary["by_tag"]):
        lines.append(f"  {t['tag'][:22]:<22} {t['pilot'][:8]:<8} {len(t['decks']):>5}  {t['games']:>5}  {t['seats']:>5}  {t['wins']:>4}  "
                     f"{t['win_rate'] * 100:5.1f}%  {t['expected_win_rate'] * 100:5.1f}%  {t['avg_borda'] * 100:5.1f}%  {t['pl_elo']:6.0f}  "
                     f"{_or_dash(t['borda_z'], '+6.2f')}  {p_text(t['borda_pvalue'])}  {p_text(t['borda_pvalue_holm'])}  {_or_dash(t['avg_win_round'], '4.1f')}")
    return lines


def _matchups(summary: dict, target: str) -> list[str]:
    row, matchups = summary["decks"][target], summary["vs_tag"].get(target)
    if not matchups:
        return []
    lines = [f"MATCHUPS BY OPPONENT TAG FOR {target} (overall {row['win_rate'] * 100:.1f}% WR, {row['avg_borda'] * 100:.1f}% borda; Holm-adjusted p):",
             "  opp_tag                games  wins    win%    delta   borda  t-stat   p-val  Holm-p"]
    for tag, m in _best_first(matchups):
        lines.append(f"  {tag[:22]:<22} {m['games']:>5}  {m['wins']:>4}  {m['win_rate'] * 100:5.1f}%  {m['delta_wr'] * 100:+6.1f}%  "
                     f"{m['avg_borda'] * 100:5.1f}%  {_or_dash(m['tstat'], '+6.2f')}  {p_text(m['pvalue'])}  {p_text(m['pvalue_holm'])}")
    return lines


def _cards(summary: dict, target: str) -> list[str]:
    """The deck's cards, each delta with its SE beside it, most reliable signal first (delta over SE, not the delta:
    sorting by the delta alone puts the noisiest cards at the top)."""
    rows, ses = [], []
    base_wr = summary["decks"][target]["win_rate"]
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
