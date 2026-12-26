"""JSON on disk: what a kill leaves is read back, and nothing after it is lost."""

import json
import subprocess
import sys
from pathlib import Path

from fcsim import files
from fcsim.files import add_line, new_directory, read_json, read_lines, write_json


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


def test_two_processes_that_write_one_file_do_not_share_what_is_half_written(tmp_path: Path, monkeypatch):
    """Games played side by side write one hook library, each from its main thread, which has the same number in all of them."""
    mine, replace = [], files.os.replace
    monkeypatch.setattr(files.os, "replace", lambda partial, path: (mine.append(partial.name), replace(partial, path)))
    write_json(tmp_path / "hooks.json", {})
    theirs = subprocess.run([sys.executable, "-c", "import os, pathlib, sys; from fcsim import files; os.replace = lambda partial, path: print(partial.name); "
                             "files.write_json(pathlib.Path(sys.argv[1]), {})", str(tmp_path / "hooks.json")], capture_output=True, text=True, check=True).stdout.strip()
    assert theirs and theirs != mine[0]


def test_two_runs_of_the_same_thing_in_the_same_second_have_a_directory_each(tmp_path):
    made = [new_directory(tmp_path / "games", "Forge: Lim-Dûl & " + "Yuriko " * 10, 12345) for _ in range(3)]
    assert len(set(made)) == 3 and all(path.is_dir() and path.name.endswith("_forge-lim-dul-yuriko-yuriko-yuriko-yurik_2345") for path in made)
