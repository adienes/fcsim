"""MTG Forge + LLM hybrid Commander playtesting engine and bulk simulator."""

from .agent import Pilot, RandomPilot, SeatAgent, build_system_prompt, format_decision_prompt, format_state
from .brain import (
    BRAIN_JSON_SCHEMA,
    BRAIN_SCHEMA_VERSION,
    brain_sha256,
    compile_brain,
    deck_card_catalog,
    deck_digest,
    load_brain,
    parse_brain_overrides,
    resolve_seat_brains,
    summarize_telemetry,
    validate_brain,
)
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
    "BRAIN_JSON_SCHEMA",
    "BRAIN_SCHEMA_VERSION",
    "ForgeError",
    "ForgeWorker",
    "Pilot",
    "RandomPilot",
    "SeatAgent",
    "aggregate_forge",
    "build_system_prompt",
    "compile_brain",
    "deck_card_catalog",
    "default_forge_dir",
    "ensure_bridge_compiled",
    "find_java_bin",
    "forge_dir",
    "forge_jar",
    "forge_workdir",
    "format_decision_prompt",
    "format_state",
    "load_brain",
    "load_games",
    "parse_brain_overrides",
    "play_forge_batch",
    "render_against",
    "render_report",
    "resolve_llm_seats",
    "resolve_seat_brains",
    "summarize_telemetry",
    "validate_brain",
]
