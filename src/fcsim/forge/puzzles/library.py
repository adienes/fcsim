"""What goes into the library: every candidate proved again on the build of today and with other shuffles, none twice."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from ...files import read_lines
from ..engine.install import pinned_build
from ..engine.worker import ForgeWorker
from .answers import TooWide, played_card
from .book import adapted, along, check_book, played_out
from .measure import measure
from .play import how_won, naive_wins
from .position import commander_of
from .runs import end_if_it_grows, in_parallel, say
from .search import OutOfBudget, Search

ALIKE = 0.6  # two puzzles with more than this of their played cards in common are one puzzle twice


def proved_again(worker: ForgeWorker, row: Mapping, seconds: float = 150) -> tuple[dict | None, str]:
    """The proof of a position proved before, perhaps on an older build: tried first as it is, then found again along its lines,
    then from the beginning."""
    position = row["position"]
    sure, *checked = check_book(worker, position, 0, row["book"])
    if sure:
        return {"book": row["book"], "measure": row.get("measure") or {}, "checked": checked}, ""
    try:
        search, why = along(worker, position, row["book"], seconds)
        if search is None:
            return None, why
        search.allow(60)
        found = measure(search, None)
    except (TooWide, OutOfBudget) as exc:
        return None, f"{type(exc).__name__} {exc}"
    sure, *checked = check_book(worker, position, 0, found.book)
    return ({"book": found.book, "measure": found.told(), "checked": checked}, "") if sure else (None, f"the strategy fails: {checked[0]}")


def gather(candidates: Iterable[Mapping], out: Path, *, held: Iterable[dict] = (), workers: int = 3, echo: Callable[[str], None] = say) -> list[dict]:
    """The suite, out of {"key", "name", "position", "book", "source"}, with "other_draws" where there are any: each proved again
    on the build of today and with other shuffles (`out`/admitted.jsonl). Whatever people published stays. A generated one stays
    if what it plays is not mostly what one already there plays, so they are to come in order, the best first. `held`: puzzles that
    stay as they are; no candidate of one of these positions is looked at."""
    end_if_it_grows()
    chosen = list(held)
    there = [p["position"] for p in chosen]
    build = pinned_build().name

    def look(worker: ForgeWorker, row: Mapping) -> dict:
        proof, why = proved_again(worker, row)
        puzzle = None
        if proof:
            puzzle, why = admit(worker, {"theme": row["name"], "commander": commander_of(row["position"]), "position": row["position"], "source": row["source"], "other_draws": row.get("other_draws")} | proof)
        return {"result": f"{row['key']}: {why}"} | ({"puzzle": puzzle} if puzzle else {})

    rows = {f"{row['key']} {hashlib.sha1(json.dumps([row['position'], row['book']]).encode()).hexdigest()[:6]} on {build}": row for row in candidates if row["position"] not in there}
    in_parallel(list(rows.items()), out / "admitted.jsonl", look, workers=workers, echo=echo)
    admitted = {row["key"]: row["puzzle"] for row in read_lines(out / "admitted.jsonl") if "puzzle" in row}
    puzzles = [admitted[key] for key in rows if key in admitted]
    chosen += [p for p in puzzles if "published" in p["source"]]
    for puzzle in puzzles:
        if "published" not in puzzle["source"] and all(alike(puzzle, other) <= ALIKE for other in chosen):
            chosen.append(puzzle)
    return chosen


def write_suite(chosen: list[dict], library: Path) -> None:
    """Puts these puzzles into the library in the place of those there."""
    library.mkdir(exist_ok=True)
    for path in library.glob("*.json"):
        path.unlink()
    for puzzle in chosen:
        (library / f"{puzzle['id']}.json").write_text(json.dumps(puzzle, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def played_cards(book: list[dict]) -> set[str]:
    """The cards a strategy plays, on either side: what a puzzle is made of, for telling two apart."""
    words = [p["say"] for p in book if "say" in p and p["ask"][0] == "choose_action"] + [w for p in book if p["ask"][0] == "choose_action" for w in p.get("if", ())]
    return {card for word in words if (card := played_card(word))}


def alike(one: Mapping, other: Mapping) -> float:
    """How much two puzzles have in common, 0 to 1: the cards their solutions play."""
    a, b = set(one["proof"]["cards"]), set(other["proof"]["cards"])
    return len(a & b) / len(a | b) if a | b else 1.0


def admit(worker: ForgeWorker, made: Mapping) -> tuple[dict | None, str]:
    """A composed position as a puzzle of the library, or why it is not one: it has to be won after other shuffles too, by its
    strategy or, where that depends on what is drawn after one, by another ("other_draws", by the seed of the shuffle)."""
    position, book = made["position"], made["book"]
    known, others = made.get("other_draws") or {}, {}
    survive = position.get("goal") == "survive"
    games = 0
    for seed, most in ((1, 1500), (2, 80), (3, 80)):
        try:
            sure, why, n = check_book(worker, position, 0, book, most=most, seed=seed)
            if not sure and seed > 1:
                sure, why, n, others[str(seed)] = adapted(worker, position, book, seed, most=most, known=known.get(str(seed)))
        except (TooWide, OutOfBudget):
            return None, "too deep to check"
        games += n
        if not sure:
            return None, ("needs luck: " if seed > 1 else "") + why[:160]
    plan: list[int] = []  # the opponents do something wherever they can
    while (game := played_out(Search(worker, position, 0), book, plan)).void:  # their last play was none: the next they have then
        at = max(n for n, ways in enumerate(game.ways) if game.given[n] + 1 < ways)
        plan = [*game.given[:at], game.given[at] + 1]
    lean, line = game.result, [words for decision, _, words in game.told if decision in ("choose_action", "declare_attackers")]
    shown = worker.run_puzzle({"state": position, "solver": 0, "seed": 1, "show_hands": True, "show_library": True}, lambda _: {"end_game": True})
    if not lean["won"] or "views" not in shown:
        return None, f"does not play through: {lean.get('error') or shown.get('error') or game.lost_its_place}"
    names = position["names"]
    view = shown["views"][0]
    naive = naive_wins(worker, position, 0)
    cards = sorted(played_cards(book))
    slug = re.sub(r"[^a-z]+", "-", made["theme"].lower()).strip("-")
    return {
        "id": f"{slug}-{hashlib.sha1(json.dumps(position).encode()).hexdigest()[:5]}",
        "scored": "won if the player to move is alive when its next turn begins" if survive else
                  "won if the game is won before an opponent takes a turn, or by its draw from an empty library" if position.get("turns", 1) == 1 else
                  f"won if the game is won within {position['turns']} turns of the player to move",
        "to_move": names[0], "commander": [made["commander"]], "theme": made["theme"], "shown": {"hands": True, "library": True}, "view": view,
        "kind": {"opponents": len(names) - 1, "their_life": {p["name"]: p["life"] for p in view["players"] if p["name"] != names[0]},
                 "won_by": ["living through their turn"] if survive else how_won(lean, names[0]),
                 "plays": sum(not w.startswith("Pass") for w in line), "questions": len(line), "extra_turns": lean["extra_turns"], "shuffles": lean["shuffles"],
                 "attack_wins": "unopposed" if naive["attack_with_everything"] else "no", "forge_ai_wins_unopposed": naive["forge_ai"], "random_wins_unopposed": naive["random"]},
        "measure": made.get("measure") or {},
        "proof": {"book": book, "cards": cards, "library": "shown", "runs": games, "opponents_questions": sum(len(p.get("if", ())) > 1 for p in book),
                  "whole": made["checked"][0] == "every defence loses"} | ({"other_draws": others} if others else {}),
        "source": made.get("source") or {"composed": made["theme"], "seed": made["seed"]}, "position": position}, "admitted"
