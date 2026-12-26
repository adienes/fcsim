"""What an evolution came to, for people."""

from __future__ import annotations


def render_best(state: dict, bracket: dict) -> str:
    """The best deck so far: where it was chosen, what it changed, and how it did against the base."""
    best, summary = state["best_candidate"], (state["confirmation"] or {}).get("summary")
    changed = best["diff_vs_base"]
    lines = [
        f"# Best Evolved Deck: {best['id']}",
        "",
        f"- **Commander(s):** {', '.join(state['commanders'])}",
        f"- **Chosen in generation:** {best['generation']} ({best['origin']}), the best of its finalists, all measured on the same games",
        f"- **Fitness where chosen:** {best['fitness']:.4f} (Borda {best['avg_borda'] * 100:.1f}%, WR {best['win_rate'] * 100:.1f}%, "
        f"{best['wins']}/{best['games']} games); biased upward, since it is the best of several on those games",
        f"- **Against the base on fresh games:** {summary['verdict'] if summary else 'not confirmed yet'}",
        f"- **Bracket:** {bracket['min_bracket']} ({bracket['bracket_name']}) (GCs: {bracket['gc_count']}, PFM: {bracket['pfm_count']})",
        f"- **Cards changed vs base:** {len(changed['removed'])}",
        "",
        "## Diff vs Base Deck",
        "",
        *(f"- `- {card}`" for card in changed["removed"]),
        *(f"- `+ {card}`" for card in changed["added"]),
    ]
    if not changed["removed"] and not changed["added"]:
        lines.append("_No changes from base deck._")
    return "\n".join(lines) + "\n"


def render_evolution_report(state: dict) -> str:
    """Render a crisp terminal summary report for an evolution state dict."""
    history = state.get("generations_history") or []
    best = state.get("best_candidate")
    cfg = state.get("config") or {}
    target_b = cfg.get("target_bracket")
    bracket_lbl = f"Bracket {target_b}" if target_b is not None else "Unrestricted"
    total_games = int(state.get("total_games") or 0)
    best_fit = f"{best['fitness']:.4f}" if best else "-"

    lines = [
        f"FORGE EVOLUTION REPORT  {len(history)} generation(s) | {total_games} game(s) | {bracket_lbl} | Best fitness: {best_fit}",
    ]
    if excluded := int(state.get("total_excluded_games") or 0):
        lines.append(f"  {excluded} game(s) left out of fitness: the deck under test fell back to Forge's AI in them")
    if state.get("halted"):
        lines.append(f"  STOPPED: {'; '.join(state['halted'])}")
    if state.get("total_llm_calls") or state.get("total_cost_usd"):
        lines.append(
            f"  LLM telemetry: {state.get('total_llm_calls', 0)} call(s), "
            f"${float(state.get('total_cost_usd', 0.0)):.2f} est. | Wall time: {float(state.get('wall_seconds', 0.0)):.1f}s"
        )

    if history:
        lines.append("")
        lines.append("GEN  cands  finalists  best_fit  best_borda  best_wr   mean_fit  best_id")
        for row in history:
            lines.append(
                f" {row['generation']:>2}  {row['population_size']:>5}  {row['finalists']:>9}  "
                f"{row['best_fitness']:>8.4f}  {row['best_borda'] * 100:>9.1f}%  {row['best_win_rate'] * 100:>6.1f}%  "
                f"{row['mean_fitness']:>8.4f}  {row['best_id']} ({row.get('best_origin', '')})"
            )

    summary = (state.get("confirmation") or {}).get("summary")
    if best:
        lines.append("")
        lines.append(f"BEST  {best['id']}, the best finalist of generation {best['generation']} on the games they shared "
                     f"(fitness {best['fitness']:.4f} there, biased upward by the choice)")
        if summary:
            lines.append(f"CONFIRMATION  {summary['verdict']}")
        elif int(cfg.get("confirm_games") or 0) > 0:
            lines.append("CONFIRMATION  not run yet: resume the run to play it")
    if best:
        diff = best.get("diff_vs_base") or {}
        removed = diff.get("removed") or []
        added = diff.get("added") or []
        lines.append("")
        lines.append(f"BEST DECK DIFF VS BASE ({best['id']}, {len(added)} swap(s)):")
        if not removed and not added:
            lines.append("  (identical to base deck)")
        else:
            for card in removed:
                lines.append(f"  - {card}")
            for card in added:
                lines.append(f"  + {card}")

    return "\n".join(lines)
