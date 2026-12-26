"""The rules auditor and the scenario suite that measures it."""

from . import fixes
from .auditor import Auditor, materials
from .judge import DECISION_SCHEMA, Judge
from .prompts import SERIOUS, VERDICT_SCHEMA
from .prompts import SYSTEM as SYSTEM_PROMPT
from .suite import build, load_scenarios, play, problems, render, run_suite, score
from .tabletext import describe

__all__ = ["DECISION_SCHEMA", "SERIOUS", "SYSTEM_PROMPT", "VERDICT_SCHEMA", "Auditor", "Judge", "build", "describe", "fixes", "load_scenarios", "materials",
           "play", "problems", "render", "run_suite", "score"]
