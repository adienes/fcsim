"""Two batches that played the same seeds, game against game."""

from __future__ import annotations

import math

from .report import _pilot_line
from .significance import mean_and_var


def paired(a: dict, b: dict) -> dict[tuple[str, str], list[tuple[float, float, float, float]]]:
    """Per (deck name, pilot), the (A win, B win, A Borda, B Borda) of each game the two batches share: the same seed,
    and the same seats (name and pilot) in the same order, so that common random numbers pair them."""
    def index(summary: dict) -> dict[tuple, dict]:
        out = {}
        for g in summary.get("per_game") or []:
            if g.get("seed") is None:
                continue
            pod = tuple((s["name"], s["pilot"]) for s in g["seats"])
            out.setdefault((g["seed"], pod), g)
        return out

    ia, ib = index(a), index(b)
    pairs: dict[tuple[str, str], list[tuple[float, float, float, float]]] = {}
    for key in sorted(ia.keys() & ib.keys(), key=str):
        for sa, sb in zip(ia[key]["seats"], ib[key]["seats"], strict=True):
            pairs.setdefault((sa["name"], sa["pilot"]), []).append((sa["won"], sb["won"], sa["borda"], sb["borda"]))
    return pairs


def render_against(a: dict, b: dict) -> str:
    """Side-by-side comparison of two Forge sim batches (A vs B): unpaired, and paired game by game where the two
    batches played the same seeds with the same seats (the shuffle uses common random numbers, so a paired difference
    cancels the luck both games shared). Rows are matched by deck label and pilot: never across pilots."""
    lines = [
        f"FORGE A/B COMPARISON  A: {a['games']} game(s)  vs  B: {b['games']} game(s)",
        f"  Avg win round: A={a['avg_win_round'] or '-'}  B={b['avg_win_round'] or '-'} | "
        f"Draws: A={a['draws']}  B={b['draws']} | Sec/game: A={a['avg_seconds_per_game']:.2f}s  B={b['avg_seconds_per_game']:.2f}s",
    ]
    for side, s in (("A", a), ("B", b)):
        if s.get("errors"):
            lines.append(f"  {side}: {s['errors']} errored or watchdog-killed game(s) left out")
        if s.get("pilots"):
            lines.append(f"  {side}:" + _pilot_line(s)[1:])
    lines += [
        "",
        "DECK                     pilot      A win% (W/N)        B win% (W/N)        delta  ±SE    A borda  B borda  A spells  B spells",
    ]

    def key(name: str, d: dict) -> tuple[str, str]:
        return name, str(d.get("pilot") or "/".join(d.get("modes") or {}))

    rows_a = {key(n, d): d for n, d in a["decks"].items()}
    rows_b = {key(n, d): d for n, d in b["decks"].items()}
    for k in dict.fromkeys([*rows_a, *rows_b]):
        da, db = rows_a.get(k), rows_b.get(k)
        sa = f"{da['win_rate'] * 100:5.1f}% ({da['wins']}/{da['games']})" if da else "-"
        sb = f"{db['win_rate'] * 100:5.1f}% ({db['wins']}/{db['games']})" if db else "-"
        if da and db:
            pa, pb = da["win_rate"], db["win_rate"]
            se = math.sqrt(pa * (1 - pa) / max(1, da["games"] - 1) + pb * (1 - pb) / max(1, db["games"] - 1))
            delta = f"{(pa - pb) * 100:+5.1f}% {se * 100:4.1f}"
        else:
            delta = "-"
        ba = f"{da.get('avg_borda', 0.5) * 100:5.1f}%" if da else "     -"
        bb = f"{db.get('avg_borda', 0.5) * 100:5.1f}%" if db else "     -"
        spa = f"{da['avg_spells']:>6.1f}" if da else "     -"
        spb = f"{db['avg_spells']:>6.1f}" if db else "     -"
        lines.append(f"  {k[0][:22]:<22} {k[1][:10]:<10} {sa:<19} {sb:<19} {delta:>11}   {ba}   {bb}  {spa}    {spb}")

    by_deck = paired(a, b)
    lines.append("")
    if not by_deck:
        lines.append("PAIRED: no game shares a seed and the same seats in both batches; only the unpaired deltas above apply.")
        return "\n".join(lines)
    n_pairs = max(len(v) for v in by_deck.values())
    lines.append(f"PAIRED  {n_pairs} game(s) with the same seed and seats in both batches: A minus B, per game, ± its SE")
    lines.append("  deck                     pilot      pairs   Δwin%  ±SE     Δborda  ±SE     (unpaired Δwin% ±SE on the same games)")
    for (name, pilot), pairs in sorted(by_deck.items()):
        n = len(pairs)
        if n < 2:
            continue
        dw, dw_var = mean_and_var([p[0] - p[1] for p in pairs])
        dbo, dbo_var = mean_and_var([p[2] - p[3] for p in pairs])
        # the same games taken as two independent samples: the SE the pairing improves on
        unpaired = math.sqrt((mean_and_var([p[0] for p in pairs])[1] + mean_and_var([p[1] for p in pairs])[1]) / n)
        lines.append(
            f"  {name[:22]:<22} {pilot[:10]:<10} {n:>5}  {dw * 100:+6.1f}% {math.sqrt(dw_var / n) * 100:4.1f}   "
            f"{dbo * 100:+6.1f}% {math.sqrt(dbo_var / n) * 100:4.1f}   ({dw * 100:+.1f}% {unpaired * 100:.1f})"
        )
    return "\n".join(lines)
