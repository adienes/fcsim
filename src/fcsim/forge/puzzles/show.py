"""The library, a puzzle, its solution and the attempts at it, as text."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from ..seat.prompt import card_texts, format_state


def render_library(puzzles: list[dict]) -> str:
    """The library as a table, the shortest lines first."""
    rows = [("puzzle", "foes", "plays", "extra turns", "won by", "library", "attacking wins", "random wins")]
    for p in sorted(puzzles, key=lambda p: (p["kind"]["plays"], p["kind"]["opponents"], p["id"])):
        k = p["kind"]
        rows.append((p["id"], str(k["opponents"]), str(k["plays"]), str(k["extra_turns"]), ", ".join(k["won_by"]),
                     "shown" if p["shown"]["library"] else "any order", k["attack_wins"], k["random_wins_unopposed"]))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip() for row in rows)


def render_attempts(rows: list[dict], puzzles: list[dict]) -> str:
    """How a model did: solved of attempted, all told and by what kind of puzzle it was."""
    kinds = {p["id"]: p["kind"] | {"they_can_answer": p["proof"]["opponents_questions"] > 0} for p in puzzles}
    rows = [r for r in rows if "solved" in r and r["id"] in kinds]

    def share(some: list[dict]) -> str:
        settled = [r for r in some if r["solved"] is not None]
        solved = sum(bool(r["solved"]) for r in settled)
        return f"{solved}/{len(settled)}" + (f" ({100 * solved / len(settled):.0f}%)" if settled else "")

    def by(name: str, of: Callable[[dict], str]) -> list[str]:
        groups: dict[str, list[dict]] = {}
        for r in rows:
            groups.setdefault(of(kinds[r["id"]]), []).append(r)
        return [f"  {name} {g}: {share(some)}" for g, some in sorted(groups.items())]

    lines = [f"Solved {share(rows)}; {sum(r['moves'] for r in rows)} moves asked, ${sum(r['cost_usd'] for r in rows):.2f}"]
    if unsettled := [r["id"] for r in rows if r["solved"] is None]:
        lines.append(f"Not settled, and not counted: {', '.join(unsettled)}")
    lines += by("opponents", lambda k: str(k["opponents"]))
    lines += by("plays", lambda k: "0-1" if k["plays"] < 2 else "2-3" if k["plays"] < 4 else "4-6" if k["plays"] < 7 else "7 or more")
    lines += by("extra turns", lambda k: "none" if not k["extra_turns"] else "some")
    lines += by("opponents' answers", lambda k: "matter" if k["they_can_answer"] else "none")
    return "\n".join(lines)


def render_book(book: list[dict]) -> list[str]:
    """A strategy to be read: what the solver does, and under each answer the opponents have, what it does then. A place come
    to twice is written out once."""
    lines: list[str] = []
    numbered: dict[int, int] = {}

    def walk(at: int, depth: int) -> None:
        pad = "  " * depth
        while at >= 0:
            if at in numbered:
                lines.append(f"{pad}and on as from ({numbered[at]})")
                return
            page = book[at]
            decision, source, _, phase = page["ask"]
            if "say" in page:
                passes = decision == "choose_action" and page["say"].startswith("Pass")
                if page["of"] > 1 and not passes:
                    numbered[at] = len(numbered) + 1
                    lines.append(f"{pad}({numbered[at]}) {phase.lower().replace('_', ' ')}: " + (f"{source}: " if source and decision != "choose_action" else "") + page["say"])
                at = page["then"]
                continue
            after: dict[int, list[str]] = {}
            for word, then in page["if"].items():
                after.setdefault(then, []).append(word)
            if len(after) == 1:
                at = next(iter(after))
                continue
            for then, words in sorted(after.items(), key=lambda x: x[1][0].startswith("Pass")):
                lines.append(f"{pad}they: {' | '.join(words[:3])}" + (f" and {len(words) - 3} more" if len(words) > 3 else ""))
                walk(then, depth + 1)
            return
        lines.append(f"{pad}won")

    walk(0, 0)
    return lines


def render_puzzle(puzzle: Mapping, *, solution: bool = False) -> str:
    """A puzzle as its player is shown it, and with `solution` the plays that win and how they were proved."""
    lines = [format_state(puzzle["view"], card_texts(puzzle["view"]))]
    if solution:
        proof = puzzle["proof"]
        how = f"Checked in {proof['runs']} games: " + ("every defence loses." if proof["whole"] else "as many defences, drawn at random, lose.")
        lines += ["", f"{puzzle['id']}, {puzzle['scored']}. A WAY TO WIN:", *render_book(proof["book"]), how]
    return "\n".join(lines)
