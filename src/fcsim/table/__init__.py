"""The game table: state, hidden information, the turn skeleton and an event log."""

import sys

from . import rules, runner
from .model import STEPS, Game, TableError
from .runner import ScriptedRunner, ScriptError
from .table import Moment, Table

# `runner` (a table driven from a written list of steps, for tests) was `script`, one letter from `scripts` (the scripted
# effects of triggers), which has nothing to do with it. The old name still imports, for callers outside the table.
sys.modules[__name__ + ".script"] = script = runner

__all__ = ["STEPS", "Game", "Moment", "ScriptError", "ScriptedRunner", "Table", "TableError", "rules"]
