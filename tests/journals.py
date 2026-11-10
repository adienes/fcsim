"""Small games written by hand, for the tests of what reads a journal: cards made up for the purpose, a table whose
libraries are dealt in the order written, a way to play it on until something is true, and a game directory made of
what it left. No model, no card data and no recorded game is needed."""

from __future__ import annotations

import json
import re
from pathlib import Path

from fcsim.cards.model import Card
from fcsim.table import ScriptedRunner, Table
from fcsim.table.model import MECHANICS

_LEAST = {"priority": "pass_priority", "declare_attackers": "declare_attackers", "declare_blockers": "declare_blockers", "discard": "finish_step"}


def card(name: str, type_line: str, cost: str = "", *, text: str = "", power: str | None = None, toughness: str | None = None, keywords: tuple[str, ...] = (),
         produced: str = "") -> Card:
    """A card as the card data would have it: its mana value is worked out from its cost."""
    value = sum(int(symbol) if symbol.isdigit() else 1 for symbol in re.findall(r"\{([^}]+)\}", cost) if symbol != "X")
    return Card.from_scryfall({"oracle_id": name, "name": name, "type_line": type_line, "oracle_text": text, "mana_cost": cost, "cmc": value, "power": power,
                               "toughness": toughness if toughness is not None else power, "keywords": list(keywords), "produced_mana": list(produced)})


def dealt_in_order(seats: list[dict], cards: dict[str, Card], *, first: int = 0, gated: bool | str = False, mechanics: int = MECHANICS) -> Table:
    """A table whose libraries lie in the order written, top card first: a journal of one event, the setup, replayed
    with shuffles that moved nothing. The first seven of each library are that seat's opening hand. `mechanics` is the
    version of the table's own rules the game is played under, for a journal as an earlier table would have left it."""
    setup = {"n": 0, "tool": "setup", "args": {}, "random": [list(range(len(seat["library"]))) for seat in seats]}
    return Table.replay({"seats": seats, "seed": 1, "first": first, "gated": gated, "mechanics": mechanics}, [setup],
                        card_lookup=lambda name: cards[name].table_facts() if name in cards else None)


def play_until(table: Table, runner: ScriptedRunner, wanted) -> None:
    """Everyone does the least the table asks of them, and an audit is waved through, until `wanted(holder, kind)` is true
    of the seat the table waits for. The least is a pass, no attack, no block, the damage the table works out."""
    for _ in range(800):
        if table.awaiting_audit:
            table.release()
            continue
        holder, kind = table.expected()[0]
        if wanted(holder, kind):
            return
        runner.step(holder, "combat_damage", {"as_proposed": True}) if kind == "combat_damage" else runner.step(holder, _LEAST[kind])
    raise AssertionError("the table never came to it")


def main_phase(table: Table, runner: ScriptedRunner, turn: int) -> None:
    """Play on until the player of table turn `turn` has priority in its first main phase."""
    play_until(table, runner, lambda holder, kind: kind == "priority" and (table.game.turn.number, table.game.turn.step, holder) == (turn, "main1", table.game.turn.active))


def in_play(table: Table, seat: int, name: str) -> str:
    """`seat`'s handle for the permanent of that name. `@Name` finds a card in hand first, and a hand may hold another."""
    return next(found["handle"] for found in table.view(seat)["battlefield"] if found.get("name") == name)


def write_game(root: Path, name: str, table: Table, cards: dict[str, Card], *, events: list[dict] | None = None, **files) -> Path:
    """A game directory of what `table` left (or of `events`, a journal of its that stops earlier). Each of `files` is one
    more file: `report_json={...}` is report.json, and a string is written as it is."""
    path = root / name
    path.mkdir()
    for file, content in {"config_json": {"seats": [seat["name"] for seat in table.config["seats"]], "table": table.config},
                          "cards_json": {known: made.to_dict() for known, made in cards.items()}, **files}.items():
        (path / file.replace("_", ".", 1)).write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    (path / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in (table.events if events is None else events)), encoding="utf-8")
    return path
