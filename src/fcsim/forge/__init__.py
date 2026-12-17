"""MTG Forge + LLM hybrid Commander playtesting engine and bulk simulator."""

from .agent import Pilot, RandomPilot, SeatAgent, build_system_prompt, format_decision_prompt, format_state
from .counterfact import (
    parse_swap_spec,
    render_counterfactual_report,
    run_counterfactual_batch,
    summarize_counterfactuals,
)
from .pod import play_forge_batch, resolve_llm_seats
from .report import aggregate_forge, load_games, render_against, render_report
from .runtime import (
    ForgeError,
    ForgeTimeoutError,
    ForgeWorker,
    default_forge_dir,
    ensure_bridge_compiled,
    find_java_bin,
    forge_dir,
    forge_jar,
    forge_workdir,
)
from .stats import (
    align_deck_slots,
    analyze_plackett_burman,
    borda_scores,
    extract_finish_order,
    finish_ranks,
    fit_plackett_luce,
    latin_square_schedule,
    msprt_paired,
    plackett_burman_design,
    sprt_trinomial,
    stratified_card_attribution,
)

__all__ = [
    "ForgeError",
    "ForgeTimeoutError",
    "ForgeWorker",
    "Pilot",
    "RandomPilot",
    "SeatAgent",
    "aggregate_forge",
    "align_deck_slots",
    "analyze_plackett_burman",
    "borda_scores",
    "build_system_prompt",
    "default_forge_dir",
    "ensure_bridge_compiled",
    "extract_finish_order",
    "find_java_bin",
    "finish_ranks",
    "fit_plackett_luce",
    "forge_dir",
    "forge_jar",
    "forge_workdir",
    "format_decision_prompt",
    "format_state",
    "latin_square_schedule",
    "load_games",
    "msprt_paired",
    "parse_swap_spec",
    "plackett_burman_design",
    "play_forge_batch",
    "render_against",
    "render_counterfactual_report",
    "render_report",
    "resolve_llm_seats",
    "run_counterfactual_batch",
    "sprt_trinomial",
    "stratified_card_attribution",
    "summarize_counterfactuals",
]
