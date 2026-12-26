"""What a run leaves on disk: files written whole, JSON lines added one at a time and readable after a kill, and names for them."""

from __future__ import annotations

import itertools
import json
import os
import re
import sys
import threading
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any


def slug(text: str) -> str:
    """A name as part of a path, and as EDHREC writes one in an address: "Lim-Dûl's Vault" is "lim-duls-vault"."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain.replace("'", "")).strip("-")


def new_directory(root: str | Path, label: str, seed: int) -> Path:
    """A new directory for what is played, named by the second it is made in, the label (no more of a long one than tells it
    from the others) and the seed. A second one of the same name in the same second (a scripted game takes less) is numbered
    after the time; the seed stays last."""
    when, rest = f"{datetime.now():%Y-%m-%d_%H%M%S}", f"{slug(label)[:40]}_{seed % 10000:04d}"
    for number in itertools.count(1):
        path = Path(root) / (f"{when}_{rest}" if number == 1 else f"{when}-{number}_{rest}")
        try:
            path.mkdir(parents=True)
            return path
        except FileExistsError:
            continue
    raise AssertionError("itertools.count ends nowhere")


def read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_whole(path: Path, text: str) -> None:
    """The file as it was or as it is to be, for whoever reads it meanwhile and whenever this is stopped. What is half
    written is this thread's of this process: the main thread has the same number in every process, and two games that
    write the hook library at once would have written one file between them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{os.getpid()}-{threading.get_ident()}.partial")
    partial.write_text(text, encoding="utf-8")
    os.replace(partial, path)


def write_json(path: Path, data: Any, *, indent: int | None = 2) -> None:
    write_whole(path, json.dumps(data, indent=indent, ensure_ascii=False) + "\n")


def add_line(path: Path, record: Any) -> None:
    """One more JSON line. A line that a kill cut short is ended first, or this one would be lost with it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab+") as file:
        cut = False
        if file.seek(0, os.SEEK_END):
            file.seek(-1, os.SEEK_END)
            cut = file.read(1) != b"\n"
        file.write((b"\n" if cut else b"") + json.dumps(record, ensure_ascii=False).encode() + b"\n")


def read_lines(path: Path) -> list[Any]:
    """The records of a file of JSON lines, none where there is no file. What a kill cut short is left out, and said.

    A line ends at a newline and nowhere else: `str.splitlines` also breaks at U+2028 and others, which JSON leaves as
    they are inside a string, and what a model says goes into these files."""
    if not path.is_file():
        return []
    records = []
    for number, line in enumerate(path.read_bytes().split(b"\n"), start=1):
        if line.strip():
            try:
                records.append(json.loads(line))
            except ValueError:
                print(f"{path}: line {number} was cut short and is left out", file=sys.stderr)
    return records
