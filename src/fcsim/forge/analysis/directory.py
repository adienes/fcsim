"""A batch's directory: what is written there as its games are played, and the games read back from any number of them.

`batch.json` says what was played (the decks, their seats and lists, the settings); `report.md` what came of it. The games are
kept in one of two shapes: a folder each under `games/`, to look into; or, for games in number, a line each in
`results-000.jsonl`, with the logs and the decisions of the pilots in folders beside it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from ...files import add_line, new_directory, read_json, read_lines, write_json, write_whole


class BatchDirectory:
    def __init__(self, path: Path, *, compact: bool) -> None:
        self.path, self.compact = path, compact

    @classmethod
    def new(cls, root: str | Path, names: Sequence[str], seed: int, *, compact: bool) -> BatchDirectory:
        return cls(new_directory(root, "forge_" + "-".join(names), seed), compact=compact)

    @classmethod
    def begun(cls, root: str | Path, facts: Mapping) -> BatchDirectory | None:
        """The directory under `root` in which the batch of these facts was begun, if it was: of several (until 2026-12-25 each
        attempt at a game had its own), the one that got furthest."""
        found = [cls(file.parent, compact=facts["compact_jsonl"]) for file in Path(root).glob("*/batch.json") if _same_games(read_json(file)) == _same_games(facts)]
        return max(found, key=cls._how_far, default=None)

    def _how_far(self) -> tuple[int, int]:
        logs = [*self.path.glob("decisions/*.jsonl"), *self.path.glob("games/*/decisions.jsonl")]
        return len(self.finished()), sum(log.read_bytes().count(b"\n") for log in logs)

    def finished(self) -> dict[str, dict]:
        """The games in it that came to an end, by their id."""
        return {game["game_id"]: game for file in _results(self.path) for game in _games_in(file) if not game.get("stopped")}

    def go_on(self) -> dict[str, dict]:
        """The finished games, those alone being kept: one that a limit stopped is to be saved again when it ends."""
        done = self.finished()
        if self.compact and (self.path / "results-000.jsonl").is_file():
            write_whole(self.path / "results-000.jsonl", "".join(json.dumps(game, ensure_ascii=False) + "\n" for game in done.values()))
        return done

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


def _same_games(facts: Mapping) -> tuple:
    """What tells a batch's games from another's under the same directory."""
    return facts.get("base_seed"), facts.get("games_requested"), [(seat["name"], seat["mode"]) for seat in facts.get("seats") or []]


def _games_in(file: Path) -> list[dict]:
    found = read_lines(file) if file.suffix == ".jsonl" else [read_json(file)]
    return [game for game in found if game.get("kind", "game_result") == "game_result"]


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
            games += [{"_batch": facts[batch], **game} for game in _games_in(file)]
    return games
