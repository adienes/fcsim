"""What a seat is told the table does by itself is what the table does: each clause of the system prompt and of the
`activate` tool that states it, held to the table with the card data's own reading of a card's text.

A sentence of a prompt is a promise nobody runs. The first whole game on the table's fourth round would have been
played by pilots told that an activated ability's cost was theirs to pay and that a commander another player bounced
went to the command zone, neither of which was so any longer."""

from __future__ import annotations

from fcsim.play.manual import SYSTEM
from fcsim.table import Table
from fcsim.tools import SeatTools
from fcsim.tools.player import PLAYER_TOOLS
from test_table_activation import CLUE, FETCH, GUILD, MORE, PING, SEER, ZOMBIE, ZOMBIES, at, counters, graveyard
from test_table_commander import in_play as with_a_commander_in_play
from test_table_commander import where
from test_table_payment import in_play, position, tapped
from test_table_suspend import everyone_passes, suspended, time, to_upkeep

SAID = " ".join(SYSTEM.split())
ACTIVATE = next(tool for tool in PLAYER_TOOLS if tool["name"] == "activate")["description"]


def tools_of(table: Table) -> SeatTools:
    return SeatTools(table, 0, table.open_wake(0))


def handle(table: Table, name: str, number: int = 1) -> str:
    return [card["handle"] for card in table.view(0)["battlefield"] if card.get("name") == name and card["controller"] == 0][number - 1]


def test_an_activated_abilitys_own_cost_is_paid_by_the_table_as_a_seat_is_told():
    assert ("The table pays an activated ability's own cost as its card states it (the tap, a sacrifice, life, counters, loyalty), and what a mana ability costs beside "
            "the tap: never pay that by hand as well, and read the result for any part it names as yours.") in SAID
    assert ("The table pays its own cost as the card states it (the tap or untap, the sacrifice, exile or discard of its source, life, counters, loyalty): never pay that "
            "by hand as well.") in ACTIVATE
    # The tap, the life and the sacrifice of its source: a fetch land.
    table, _ = at([], ["Scalding Tarn"], later=True)
    result = tools_of(table).call("r1", "activate", {"source": handle(table, "Scalding Tarn"), "ability": FETCH, "pass": False})
    assert result["ok"] and not result.get("lints") and table.game.seats[0].life == 39 and graveyard(table) == ["Scalding Tarn"]
    assert [line for line in result["log"][1:]] == ["Scalding Tarn is tapped for it.", "Ann pays 1 life for Scalding Tarn's ability (39 life).", "Scalding Tarn is sacrificed."]
    # Counters taken off it, and a planeswalker's loyalty.
    table, runner = at([], ["Walking Ballista", "Tezzeret the Seeker"])
    runner.step(0, "act", {"because": "as it entered", "mutations": [{"op": "counters", "obj": "@Walking Ballista", "kind": "+1/+1", "set": 2}]})
    tools = tools_of(table)
    assert tools.call("r1", "activate", {"source": handle(table, "Walking Ballista"), "ability": PING, "targets": [{"seat": 1}], "pass": False})["ok"]
    assert tools.call("r2", "activate", {"source": handle(table, "Tezzeret the Seeker"), "ability": "+1: Untap up to two target artifacts.", "pass": False})["ok"]
    assert counters(table, "Walking Ballista") == {"+1/+1": 1} and counters(table, "Tezzeret the Seeker") == {"loyalty": 5}
    # What a mana ability costs beside the tap, in a payment and activated by itself; the mana of one activated by itself is its player's to add.
    assert "A mana ability (`mana_ability` true) does not use the stack, and adding its mana (the `mana` mutation) is yours." in ACTIVATE
    table, _ = position([], ["Mana Confluence"], treasures=1)
    tools = tools_of(table)
    result = tools.call("r1", "activate", {"source": handle(table, "Mana Confluence"), "ability": "{T}, Pay 1 life: Add one mana of any color.", "mana_ability": True})
    assert result["ok"] and table.game.seats[0].life == 39 and tapped(table) == ["Mana Confluence"] and not table.game.stack and not table.game.seats[0].pool
    assert tools.call("r2", "act", {"because": "Mana Confluence's mana.", "mutations": [{"op": "mana", "add": "G"}]})["ok"] and table.game.seats[0].pool == [["G", "step"]]
    # A part the table does not pay is named in the result as its player's.
    table, _ = at(["Renewed Faith"], ["Cryptbreaker", "Swamp", "Swamp"], later=True)
    result = tools_of(table).call("r1", "activate", {"source": handle(table, "Cryptbreaker"), "ability": "{1}{B}, {T}, Discard a card: Create a 2/2 black Zombie creature token.",
                                                     "payment": {"tap": [handle(table, "Swamp"), handle(table, "Swamp", 2)]}, "pass": False})
    assert result["ok"] and "Cryptbreaker" in tapped(table) and any("the payment names nothing to discard" in line for line in result["lints"])


def test_what_a_cost_has_its_player_choose_goes_in_the_payment_as_the_tool_says():
    assert "What the cost has you choose goes in the payment: `sacrifice`, `discard`, and in `tap` what it has you tap." in ACTIVATE
    table, runner = at(["Renewed Faith"], ["Viscera Seer", "Cryptbreaker", "Swamp", "Swamp", "Grizzly Bears"], later=True)
    table.patch([{"op": "create_token", "controller": 0, "token": ZOMBIE, "count": 2}, {"op": "create_token", "controller": 0, "token": CLUE}], "two Zombies beside Cryptbreaker")
    tools = tools_of(table)
    assert tools.call("r1", "activate", {"source": handle(table, "Viscera Seer"), "ability": SEER, "payment": {"sacrifice": [handle(table, "Grizzly Bears")]}, "pass": False})["ok"]
    assert "Grizzly Bears" in graveyard(table) and "Grizzly Bears" not in in_play(table)
    zombies = [handle(table, "Zombie"), handle(table, "Zombie", 2), handle(table, "Cryptbreaker")]
    assert tools.call("r2", "activate", {"source": handle(table, "Cryptbreaker"), "ability": ZOMBIES, "payment": {"tap": zombies}, "pass": False})["ok"]
    assert tapped(table).count("Zombie") == 2 and "Cryptbreaker" in tapped(table)
    table, _ = at(["Renewed Faith", "Opt"], ["Cryptbreaker", "Swamp", "Swamp"], later=True)
    faith = next(card["handle"] for card in table.view(0)["seats"][0]["hand"]["cards"] if card["name"] == "Renewed Faith")
    done = tools_of(table).call("r3", "activate", {"source": handle(table, "Cryptbreaker"), "ability": "{1}{B}, {T}, Discard a card: Create a 2/2 black Zombie creature token.",
                                                   "payment": {"auto": True, "discard": [faith]}, "pass": False})
    assert done["ok"] and graveyard(table) == ["Renewed Faith"] and not done.get("lints")


def test_a_class_level_ability_resolves_by_itself_as_the_tool_says():
    assert "a Class's level ability resolves by itself." in ACTIVATE
    table, runner = position([], ["Tinkers' Guild", "Island", "Island", "Island"], cards={**MORE, **GUILD})
    result = tools_of(table).call("r1", "activate", {"source": handle(table, "Tinkers' Guild"), "ability": "{1}: Level 2", "payment": "auto"})
    assert result["ok"] and table.expected() == [(1, "priority")]                                 # and priority was passed for it, as for any ability on the stack
    for seat in (1, 2):
        runner.step(seat, "pass_priority")
    assert table.expected() == [(0, "priority")] and not table.game.stack and next(c["level"] for c in table.view(0)["battlefield"] if c["name"] == "Tinkers' Guild") == 2


def test_what_the_table_does_itself_among_the_state_based_actions_is_what_a_seat_is_told():
    told = SAID.split("- State-based actions are yours to carry out, except what the table does itself: ")[1].split(" An effect set up for later")[0]
    assert told == ("a player at 0 life, 10 poison or 21 commander damage is removed; a creature with lethal damage marked on it dies when the table knows its numbers; "
                    "a planeswalker enters with its printed loyalty; a suspended card's time counter comes off in its owner's upkeep, and a waiting trigger says how to "
                    "cast it when the last has; and a commander goes to the command zone from a graveyard or from exile, and in place of your hand or library when you "
                    "move your own there (\"stay\": true leaves it where it went). One that another player puts into your hand or library goes there, and you are asked "
                    "at once whether it goes to the command zone instead.")
    # A planeswalker enters with its printed loyalty.
    table, runner = at(["Tezzeret the Seeker"], [])
    runner.step(0, "act", {"because": "A made-up effect puts it onto the battlefield.", "mutations": [{"op": "move", "obj": "@Tezzeret the Seeker", "to": "battlefield"}]})
    assert counters(table, "Tezzeret the Seeker") == {"loyalty": 4}
    # A suspended card's time counter comes off in its owner's upkeep, and a waiting trigger says how to cast it when the last has.
    table, runner = suspended("Profane Tutor", 2)
    to_upkeep(table, runner, 0)
    everyone_passes(table, runner)
    assert time(table, "Profane Tutor") == 1 and not table.view(0)["waiting_triggers"]
    to_upkeep(table, runner, 0)
    everyone_passes(table, runner)
    waiting = table.view(0)["waiting_triggers"]
    assert time(table, "Profane Tutor") == 0 and len(waiting) == 1 and "You may cast it now without paying its mana cost" in waiting[0]["text"] and "call `cast`" in waiting[0]["text"]
    # A commander: from a graveyard or from exile; in place of its owner's hand when its owner moves it there, unless it says "stay"; and asked where another player does.
    for zone in ("graveyard", "exile"):
        table, runner = with_a_commander_in_play()
        runner.step(0, "act", {"because": "A made-up effect.", "mutations": [{"op": "move", "obj": "@Bob's Commander", "to": zone}]})
        runner.step(0, "pass_priority")
        assert where(table) == "command"
    for stay, ends in ((False, "command"), (True, "hand")):
        table, runner = with_a_commander_in_play()
        runner.step(0, "pass_priority")
        runner.step(1, "act", {"because": "My own bounce.", "mutations": [{"op": "move", "obj": "@Bob's Commander", "to": "hand", **({"stay": True} if stay else {})}]})
        assert where(table) == ends and table.expected() == [(1, "priority")]
    table, runner = with_a_commander_in_play()
    runner.step(0, "act", {"because": "A made-up bounce.", "mutations": [{"op": "move", "obj": "@Bob's Commander", "to": "hand"}]})
    assert where(table) == "hand" and table.expected() == [(1, "request")] and "You may put it into the command zone instead" in table.view(1)["questions"][-1]["prompt"]
