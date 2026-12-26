"""What every test module is given without asking: the card data most of them play with.

A fixture defined here needs no import, so no test has to import one by name from another test module and silence the
linter about it at every use.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from fcsim.cards import CardDatabase

# A test's Forge lives a minute or less: the quick compiler alone does the same work for three quarters of the processor time
os.environ.setdefault("JAVA_TOOL_OPTIONS", "-XX:TieredStopAtLevel=1")


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    """A card database built from tests/data/cards.jsonl, one for each test module. A module that wants other cards
    defines a `database` of its own, which is then the one its tests are given."""
    path = tmp_path_factory.mktemp("cards") / "cards.sqlite"
    fixture = Path(__file__).parent / "data" / "cards.jsonl"
    CardDatabase.build([json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()], path, source="fixture", updated_at="")
    return CardDatabase(path)
