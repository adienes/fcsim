"""JSON on disk: what a kill leaves is read back, and nothing after it is lost."""

import json
from pathlib import Path

from fcsim.files import add_line, read_json, read_lines, write_json


def test_a_line_cut_short_by_a_kill_costs_only_itself(tmp_path: Path, capsys):
    rows = tmp_path / "deep" / "rows.jsonl"
    assert read_lines(rows) == []
    add_line(rows, {"n": 1})
    with rows.open("a") as file:
        file.write('{"n": 2, "why": "cut sho')
    assert read_lines(rows) == [{"n": 1}] and "line 2 was cut short" in capsys.readouterr().err
    add_line(rows, {"n": 3})
    assert read_lines(rows) == [{"n": 1}, {"n": 3}]


def test_a_line_ends_only_at_a_newline(tmp_path: Path):
    said = {"why": "one\u2028two\x85three\x0bfour\nfive"}
    add_line(tmp_path / "said.jsonl", said)
    add_line(tmp_path / "said.jsonl", said)
    assert read_lines(tmp_path / "said.jsonl") == [said, said]


def test_a_file_is_replaced_whole(tmp_path: Path):
    write_json(tmp_path / "state.json", {"games": 1})
    write_json(tmp_path / "state.json", {"games": 2, "deck": "Nazgûl"})
    assert read_json(tmp_path / "state.json") == {"games": 2, "deck": "Nazgûl"}
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"] and "Nazgûl" in (tmp_path / "state.json").read_text()
    assert json.loads((tmp_path / "state.json").read_text())["games"] == 2
