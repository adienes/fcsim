"""A batch's directory: what is written there as its games are played, and the games read back from any number of them.

`batch.json` says what was played (the decks, their seats and lists, the settings); `report.md` what came of it. The games are
kept in one of two shapes: a folder each under `games/`, to look into; or, for games in number, a line each in
`results-000.jsonl`, with the logs and the decisions of the pilots in folders beside it.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from ...files import add_line, read_json, read_lines, write_json
from ...play.gamedir import slug


class BatchDirectory:
    def __init__(self, root: str | Path, names: Sequence[str], seed: int, *, compact: bool) -> None:
        self.compact = compact
        self.path = Path(root) / f"{datetime.now():%Y-%m-%d_%H%M%S}_{slug('forge_' + '-'.join(names))}_{seed % 10000:04d}"
        self.path.mkdir(parents=True, exist_ok=True)

    def decisions(self, game_id: str) -> Path:
        """Where the pilots of a game write what they answered."""
        log = self.path / "decisions" / f"{game_id}.jsonl" if self.compact else self.path / "games" / game_id / "decisions.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        return log

    def save(self, game: dict, log: Sequence[str]) -> None:
        folder = self.path / "games" / game["game_id"]
        if log:
            text = self.path / "logs" / f"{game['game_id']}.txt" if self.compact else folder / "log.txt"
            text.parent.mkdir(parents=True, exist_ok=True)
            text.write_text("\n".join(log) + "\n", encoding="utf-8")
        if self.compact:
            add_line(self.path / "results-000.jsonl", game)
        else:
            write_json(folder / "result.json", game)

    def describe(self, facts: dict) -> None:
        write_json(self.path / "batch.json", facts)

    def report(self, text: str) -> None:
        (self.path / "report.md").write_text(text + "\n", encoding="utf-8")


def decisions_of(game: dict) -> Path | None:
    """The log of what the pilots answered in a game that was read back, if there is one."""
    batch, game_id = Path(game["_batch"].get("dir", ".")), game["game_id"]
    return next((log for log in (batch / "games" / game_id / "decisions.jsonl", batch / "decisions" / f"{game_id}.jsonl") if log.is_file()), None)


def _facts(batch: Path) -> dict:
    """What `batch.json` says of how the games were played: the pilot, and each seat's deck path and mode, by its name.
    Empty where there is none (a directory made by hand, games from before it was written)."""
    try:
        said = read_json(batch / "batch.json")
    except (OSError, ValueError):
        return {}
    return {"dir": str(batch), "pilot": said.get("pilot"),
            "seats": {str(s.get("name")): s for s in said.get("seats") or [] if isinstance(s, dict)}}


def _batch_of(result: Path) -> Path:
    return result.parents[2] if result.name == "result.json" and result.parent.parent.name == "games" else result.parent


def _results(path: Path) -> list[Path]:
    """The files that hold results at `path`: a batch, a directory of batches, a game's own folder, or such a file itself."""
    if path.is_file():
        return [path]
    if (path / "result.json").is_file():
        return [path / "result.json"]
    return [*sorted(path.rglob("results*.jsonl")), *sorted(path.rglob("games/*/result.json"))]


def load_games(paths: Sequence[str | Path]) -> list[dict]:
    """The games at these paths, whatever shape they are kept in, each once. With each goes, as `_batch`, what its batch
    says of how it was played, so that seats of different lists or pilots that share a commander's name are told apart."""
    games: list[dict] = []
    read: set[Path] = set()
    facts: dict[Path, dict] = {}
    for path in paths:
        for file in _results(Path(path)):
            if (known := file.resolve()) in read:
                continue
            read.add(known)
            batch = _batch_of(file)
            if batch not in facts:
                facts[batch] = _facts(batch)
            found = read_lines(file) if file.suffix == ".jsonl" else [read_json(file)]
            games += [{"_batch": facts[batch], **game} for game in found if game.get("kind", "game_result") == "game_result"]
    return games
