"""A question the table puts to one or more players, on the way to something: who is asked, in what order, and what they may answer.

Whoever asks, the pen goes to the first of them and what was being resolved waits. The answer is taken in `turn.answer`,
since the game goes on from it.
"""

from __future__ import annotations

import re

from . import mana, rules
from .model import Control, Game, Obj, Request, TableError

HOME = "command zone"  # the answer that takes a commander there (`ask_home`)


def ask(game: Game, requester: int, seats: list[int], prompt: str, options: list | None, *, mana_cost: str | None = None) -> Request:
    """Put a question to these seats, in turn order. With `mana_cost` the answers are to pay it or to decline."""
    order = [s for s in game.turn_order_from(game.turn.active) if s in seats]
    if not order:
        raise TableError("bad_request", "Name at least one living seat to ask.")
    if mana_cost is not None:
        if not rules.payment_choices(game) or not isinstance(mana_cost, str) or not re.fullmatch(mana.FIXED_COST, mana_cost):
            raise TableError("bad_request", "A payment question needs a fixed mana cost such as {2}{U} and rules version 19 or later.")
        if options is not None and not (rules.trigger_payments(game) and options in (["pay", "decline"], ["decline", "pay"])):
            raise TableError("bad_request", "A payment question supplies its own options, decline and pay.")
        options = ["decline", "pay"]
    request = game.ask(requester, order, prompt, options)
    if mana_cost is not None:
        request["mana_cost"] = mana_cost
    if game.resolution:
        game.resolution["status"] = "suspended"
    game.control = Control.request(order[0], request["id"])
    return request


def ask_home(game: Game, requester: int, commander: Obj) -> bool:
    """Rule 903.9b: "If a commander would be put into its owner's hand or library from anywhere, its owner may put it
    into the command zone instead." Another player's effect has put this commander into its owner's hand or library:
    its owner is asked, as an effect asks a player anything, and the table carries the answer out (`turn.answer`). False
    where there is nobody to ask."""
    if game.seats[commander.owner].status != "alive":
        return False
    where = commander.zone
    request = ask(game, requester, [commander.owner], f"{game.seats[requester].name} puts your commander {commander.name} into your {where}. You may put it "
                  f"into the command zone instead (rule 903.9b). Answer \"{HOME}\", or \"{where}\" to leave it there.", [HOME, where])
    request["commander"] = commander.uid
    return True
