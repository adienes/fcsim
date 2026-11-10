"""The README's command lines are ones the command line takes, and what it says is counted is counted so."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from fcsim.cli import _COMMANDS, _parser
from fcsim.pilot import load_scenarios

README = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
LINES = [line.split("#")[0].strip() for line in README.splitlines() if line.startswith("uv run fcsim ")]


@pytest.mark.parametrize("line", LINES)
def test_every_fcsim_command_line_in_the_readme_parses(line):
    words = [re.sub(r"<[^>]+>", "x", word) for word in shlex.split(line)[3:]]
    args = _parser().parse_args(words)     # an option or a command that is not there exits here
    assert args.command in _COMMANDS


def test_the_readme_names_every_command_and_counts_the_pilot_suite_as_it_is():
    assert len(LINES) >= 20
    for command in _COMMANDS:
        assert f"fcsim {command}" in README, command
    scenarios = load_scenarios()
    said = re.search(r"(\d+) scenarios in (\w+) tiers", README)
    assert int(said[1]) == len(scenarios) and said[2] == {4: "four", 5: "five", 6: "six"}[len({s["tier"] for s in scenarios})]
    assert re.search(r"pilot-suite show (\S+)", README)[1] in {s["id"] for s in scenarios}
    planned = re.search(r"(\w+) right lines are\s+played a second time as a single `plan`", README)
    assert planned[1] == {5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}[sum(1 for s in scenarios if s.get("as_plan"))]
    assert "not built yet" not in README.lower() and "kept awake by default" not in README.lower()
