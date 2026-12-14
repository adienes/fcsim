"""MTG Forge + LLM hybrid Commander playtesting engine and bulk simulator."""

from .agent import Pilot, RandomPilot, SeatAgent, build_system_prompt, format_decision_prompt, format_state
from .pod import play_forge_batch, resolve_llm_seats
from .report import aggregate_forge, load_games, render_against, render_report
from .runtime import (
    ForgeError,
    ForgeWorker,
    default_forge_dir,
    ensure_bridge_compiled,
    find_java_bin,
    forge_dir,
    forge_jar,
    forge_workdir,
)

__all__ = [
    "ForgeError",
    "ForgeWorker",
    "Pilot",
    "RandomPilot",
    "SeatAgent",
    "aggregate_forge",
    "build_system_prompt",
    "default_forge_dir",
    "ensure_bridge_compiled",
    "find_java_bin",
    "forge_dir",
    "forge_jar",
    "forge_workdir",
    "format_decision_prompt",
    "format_state",
    "load_games",
    "play_forge_batch",
    "render_against",
    "render_report",
    "resolve_llm_seats",
]
