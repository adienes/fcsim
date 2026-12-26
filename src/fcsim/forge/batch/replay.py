"""A recorded game played again on Forge at no cost, every pilot giving the answers it gave.

The game is dealt from its seed, so it is the same game as long as Forge, the bridge and the lists are what they were: where
one of them has changed, it stops at the first question that is another. It is for looking into a game after the fact: at a
question as its pilot saw it, or, with logging added to the bridge, at what no record of the game shows. A game of the
2026-12-19 suite was explained this way: Surge to Victory's free copies had been refused because God-Pharaoh's Statue made
each cost {2}.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ...agents import Halt
from ...cards import CardDatabase
from ...files import read_json
from ..analysis.directory import decisions_of, load_games
from ..engine.pool import WorkerPool
from .pod import play_batch
from .seating import deal
from .settings import PlaySettings


class _RecordEnds:
    """In the place of a model, once all its answers have been given again."""

    def ask(self, *_: object, **__: object) -> None:
        raise Halt("its record ends here")


def the_game(path: str | Path, game_id: str | None = None) -> dict:
    """The one game at a path: its own folder, or a batch's, with the game's id where there are several."""
    found = [game for game in load_games([path]) if game_id in (None, game["game_id"])]
    if len(found) != 1:
        raise ValueError(f"{path} has {len(found)} games" + (f" called {game_id}." if game_id else ": say which with --game, by its id: "
                                                            + ", ".join(sorted(game["game_id"] for game in found)[:12]) + "." if found else "."))
    return found[0]


def replay(path: str | Path, *, game_id: str | None = None, out: str | Path, watch: Callable[[int, dict], None] | None = None,
           forge_root: Path | None = None, pool: WorkerPool | None = None, echo: Callable[[str], None] = lambda line: print(line, flush=True)) -> dict:
    """Plays the game again into a directory under `out`; returns that batch's summary, with the game as it was (`recorded`)
    and as it came out now (`replayed`). `watch` is shown each question with its number, which is that of its line in the
    game's decisions log, from 0. `pool`: the JVMs to play on, if not one of its own."""
    recorded = the_game(path, game_id)
    batch = read_json(Path(recorded["_batch"]["dir"]) / "batch.json")
    log = decisions_of(recorded)
    if log is None and batch["pilot"] == "llm" and any(seat["mode"] == "llm" for seat in batch["seats"]):
        raise ValueError(f"{path} has no decisions log to play the game from.")
    decks, piloted, how = [seat["path"] for seat in batch["seats"]], [i for i, seat in enumerate(batch["seats"]) if seat["mode"] == "llm"], {}
    if batch.get("latin_square"):  # the game's seat order went by its number in the batch, not by its seed
        number = int(recorded["game_id"].rpartition("-")[2])
        order = deal(number, batch["base_seed"], len(decks), latin=True)[-1].order
        decks, piloted, how = [decks[i] for i in order], [place for place, i in enumerate(order) if i in piloted], {"shuffle_seats": False}
    settings = PlaySettings(pilot=batch["pilot"], llm_seats=",".join(map(str, piloted)) or "none", max_rounds=batch["max_rounds"], allow_illegal=True, save_logs=True,
                            ai_simulation=bool(batch.get("ai_simulation")), forge_root=forge_root, **{"shuffle_seats": batch.get("shuffle_seats", True), **how})
    asked = iter(range(10**9))
    summary = play_batch(decks, CardDatabase(), settings, seed=recorded["seed"], out_root=out, takes=batch.get("takes"), pool=pool, echo=echo,
                         recorded=log if batch["pilot"] == "llm" and piloted else None, runners=lambda _: _RecordEnds(),
                         watch=(lambda frame: watch(next(asked), frame)) if watch else None)
    return summary | {"recorded": _ending(recorded), "replayed": _ending(the_game(summary["directory"]))}


def _ending(game: dict) -> dict:
    stats = game.get("stats") or {}
    return {"winner": game.get("winner"), "rounds": stats.get("rounds"), "win_condition": game.get("win_condition"), **({"stopped": game["stopped"]} if game.get("stopped") else {}),
            "life": {seat["name"]: seat.get("life") for seat in stats.get("seats") or []}}


def render_replay(summary: dict) -> str:
    was, now = summary["recorded"], summary["replayed"]
    if was == now:
        return f"The same game: {now['winner'] or 'nobody'} won in round {now['rounds']}. Saved to {summary['directory']}"
    if now.get("stopped"):
        return f"Played as far as its record goes with today's code: {now['stopped']}. Saved to {summary['directory']}"
    return f"Another game than was recorded: then {was}, now {now}. Saved to {summary['directory']}"
