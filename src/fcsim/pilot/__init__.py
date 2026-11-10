"""The pilot scenario suite: positions with one right answer, put to a pilot as a game would put them."""

from .checks import CHECKS, failed
from .scenario import build, load_scenarios, problems
from .driver import Switchboard
from .suite import check_written, render, run_line, run_scenario, run_suite, show

__all__ = ["CHECKS", "Switchboard", "build", "check_written", "failed", "load_scenarios", "problems", "render", "run_line", "run_scenario", "run_suite", "show"]
