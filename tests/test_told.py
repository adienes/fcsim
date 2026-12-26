"""What a seat and the auditor are told the table does by itself is what the table does: each clause of the system
prompts and of the `activate` tool that states it, held to the table with the card data's own reading of a card's text.

A sentence of a prompt is a promise nobody runs. The first whole game on the table's fourth round would have been
played by pilots told that an activated ability's cost was theirs to pay and that a commander another player bounced
went to the command zone, neither of which was so any longer."""

from __future__ import annotations

import json
import re

from fcsim.audit import SYSTEM_PROMPT
from fcsim.audit.auditor import record
from fcsim.audit.prompts import DESCRIBE_SYSTEM, HOOK_KINDS
from fcsim.audit.tabletext import describe
from fcsim.play.manual import SYSTEM
from fcsim.table import Table
from fcsim.tools import SeatTools
from fcsim.tools.player import PLAYER_TOOLS
from test_table import spell_in_hand
from test_table_activation import CLUE, FETCH, GUILD, MORE, PING, SEER, ZOMBIE, ZOMBIES, at, counters, graveyard
from test_table_commander import in_play as with_a_commander_in_play
from test_table_commander import where
from test_table_fixes import handle_of, with_tokens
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


AUDITOR = " ".join(SYSTEM_PROMPT.split())


def test_what_the_auditor_is_told_the_table_pays_and_does_is_in_the_record_as_the_tables_own_doing():
    assert ("The same holds for an activated ability's own cost, where the text the player gave names an ability printed on the card: the table taps or untaps the "
            "source, sacrifices or exiles it, discards the card, pays the life, takes the counters off it or puts them on (a planeswalker's loyalty too), and taps "
            "what the payment names for a cost that has its player tap something.") in AUDITOR
    assert "A cost or a part of one that the table did not pay it leaves to the player, and says so in a \"table warning\" line of that event" in AUDITOR
    table, runner = at(["Renewed Faith"], ["Scalding Tarn", "Cryptbreaker", "Swamp", "Swamp"], later=True)
    since = len(table.events)
    runner.step(0, "activate", {"source": "@Scalding Tarn", "ability": FETCH})
    runner.step(0, "activate", {"source": "@Cryptbreaker", "ability": "{1}{B}, {T}, Discard a card: Create a 2/2 black Zombie creature token.", "payment": {"tap": ["@Swamp", "@Swamp#2"]}})
    paid, owed = record(table, since)[0], record(table, since)[1:]
    assert "Scalding Tarn is tapped for it. Ann pays 1 life for Scalding Tarn's ability (39 life). Scalding Tarn is sacrificed." in paid
    assert "Cryptbreaker is tapped for it." in owed[0] and owed[1].startswith("    table warning: ") and "the payment names nothing to discard" in owed[1]
    # What else the table does by itself is in the record as its own doing, in the words the auditor is given for each.
    assert ("a planeswalker enters with its printed loyalty; a suspended card's time counter comes off in its owner's upkeep by a trigger the table puts on the stack "
            "and resolves, and when the last comes off a trigger waits for its owner, who casts the card or declines; a Class's level ability resolves by the table, "
            "which then knows the level.") in AUDITOR
    table, runner = at(["Tezzeret the Seeker"], [])
    entered = runner.step(0, "act", {"because": "A made-up effect puts it onto the battlefield.", "mutations": [{"op": "move", "obj": "@Tezzeret the Seeker", "to": "battlefield"}]})
    assert "Tezzeret the Seeker enters with 4 loyalty counter(s) (rule 306.5b)." in entered["log"]
    table, runner = suspended("Profane Tutor", 1)
    assert any("The table puts Ann's trigger on the stack: Suspend (rule 702.62a)" in line for line in to_upkeep(table, runner, 0))
    assert any("Profane Tutor (Ann) resolves by script: Profane Tutor now has 0 time counter(s)." in line for line in everyone_passes(table, runner))
    assert table.expected() == [(0, "triggers")] and "the last time counter came off Profane Tutor" in table.view(0)["waiting_triggers"][0]["text"]
    table, runner = position([], ["Tinkers' Guild", "Island"], cards={**MORE, **GUILD})
    runner.step(0, "activate", {"source": "@Tinkers' Guild", "ability": "{1}: Level 2", "payment": "auto"})
    for seat in (0, 1, 2):
        said = runner.step(seat, "pass_priority")
    assert "Tinkers' Guild (Ann) has resolved: it is now level 2 (rule 716.2a)." in said["log"]
    assert re.search(r"Tinkers' Guild \[c\d+\]; .*level 2", describe(table.view(None)))                 # and the board the auditor reads says which level it is


def test_the_judge_is_told_the_same_of_the_table_as_the_auditor_whose_findings_it_rules_on():
    """The judge reads the same record, and a second ruling of its decides whether a player leaves the game: what the
    table did by itself must not look to it like something a player left undone, or did twice."""
    from fcsim.audit import judge
    for prompt in (judge.SYSTEM, *(text for name, text in vars(judge).items() if name.isupper() and isinstance(text, str) and "How this table works" in text)):
        said = " ".join(prompt.split())
        assert ("An activated ability's own cost it pays as well, where the ability is one printed on the card (the tap or untap of its source, its sacrifice or exile, "
                "a discard, life, counters, a planeswalker's loyalty), and a part it did not pay is a \"table warning\" of that event.") in said
        assert ("A planeswalker's printed loyalty as it enters, a suspended card's time counter in its owner's upkeep and a Class's level as its level ability resolves "
                "are the table's own doing too; and a commander that another player's effect puts into its owner's hand or library goes there, with the table's "
                "question to its owner, and the answer, in the record.") in said


def test_a_commander_another_player_moves_is_in_the_record_with_the_tables_question_and_its_owners_answer_as_the_auditor_is_told():
    assert ("The table makes the move from a graveyard or from exile itself, and replaces a move to hand or library that the commander's own owner makes: it stays "
            "out of the command zone there only where its owner said so. Where another player's effect puts a commander into its owner's hand or library, the card "
            "goes there, and the record shows the table's question to its owner and the answer: either answer is legal.") in AUDITOR
    table, runner = with_a_commander_in_play()
    since = len(table.events)
    runner.step(0, "act", {"because": "A made-up bounce.", "mutations": [{"op": "move", "obj": "@Bob's Commander", "to": "hand"}]})
    runner.step(1, "answer", {"request": table.view(1)["questions"][-1]["handle"], "answer": "hand"})
    told = "\n".join(record(table, since))
    assert "Bob's Commander is Bob's commander: Bob may put it into the command zone instead (rule 903.9b), and is asked." in told and "Bob answers" in told and "'hand'" in told
    assert where(table) == "hand"


def test_the_patterns_the_auditor_is_given_for_a_target_and_for_a_level_are_patterns_the_table_matches():
    """The four examples are taken from the prompt as they are printed there, written into the ledger as hooks, and
    matched by the table against what it sees happen."""
    said = " ".join(HOOK_KINDS.split())
    assert "`targeted` (a spell or ability was put on the stack with a target, one event for each target:" in said and "`level` (a Class became a level: `nth` is the level)" in said
    ward = json.loads(re.search(r"Ward is (\{.*?\})\. ", said)[1])
    either = json.loads(re.search(r'"Whenever this creature attacks or becomes the target of a spell" is (\{.*?\]\})\. ', said)[1])
    dragons = json.loads(re.search(r'target of a spell or ability an opponent controls" is (\{.*?\})\. ', said)[1])
    level = json.loads(re.search(r'"When this Class becomes level 2" is (\{.*?\})\. ', said)[1])
    table, runner = with_tokens((0, "Sphinx"), (0, "Goldspan"), (1, "Tamer"))
    table.patch([{"op": "create_token", "controller": 1, "token": {"name": "Whelp", "types": "Creature — Dragon", "power": "1", "toughness": "1"}}], "a Dragon of Bob's")
    table.apply_hooks([{"kind": "event_trigger", "handle": handle_of(table, name), "text": text, "on": on} for name, text, on in (
        ("Sphinx", "Ward {2}", ward), ("Goldspan", "Whenever this creature attacks or becomes the target of a spell, create a Treasure token.", either),
        ("Tamer", "Whenever a Dragon you control becomes the target of a spell or ability an opponent controls, draw a card.", dragons))])
    spell = spell_in_hand(table, 0)
    runner.step(0, "cast", {"card": f"@{spell}", "targets": [{"object": "@Sphinx"}, {"object": "@Goldspan"}, {"object": "@Whelp"}, {"object": "@Tamer"}]})
    runner.step(0, "pass_priority")
    offered = sorted(t["text"].split(" (because ")[0] for t in table.view(None)["waiting_triggers"])
    # Her own spell at her own Sphinx is no opponent's: ward does not trigger. The Dragon's does, and Bob's Tamer sees his Dragon, and not himself, targeted by an opponent.
    assert offered == ["Whenever a Dragon you control becomes the target of a spell or ability an opponent controls, draw a card.",
                       "Whenever this creature attacks or becomes the target of a spell, create a Treasure token."]
    table, runner = with_tokens((1, "Mage"), (0, "Sphinx"))
    table.apply_hooks([{"kind": "event_trigger", "handle": handle_of(table, "Sphinx"), "text": "Ward {2}", "on": ward}])
    runner.step(0, "pass_priority")
    runner.step(1, "activate", {"source": "@Mage", "ability": "{0}: This creature deals 1 damage to any target.", "targets": [{"object": "@Sphinx"}]})
    runner.step(1, "pass_priority")
    assert [t["text"].split(" (because ")[0] for t in table.view(None)["waiting_triggers"]] == ["Ward {2}"]      # an opponent's ability at it: ward
    # A Class's level, and a hook whose text is a level's ability, which the table matches only at that level as both prompts say.
    assert "is matched only at that level, so write that `text` as the card prints the ability" in said
    assert "has the ability as the card prints it for its `text`, and the table then matches it only at that level" in " ".join(DESCRIBE_SYSTEM.split())
    table, runner = position([], ["Tinkers' Guild", "Island", "Island", "Island"], cards={**MORE, **GUILD})
    table.apply_hooks([{"kind": "event_trigger", "source": "Tinkers' Guild", "text": "When this Class becomes level 2, draw a card.", "on": level},
                       {"kind": "event_trigger", "source": "Tinkers' Guild", "on": {"event": "level", "self": True},
                        "text": "When this Class becomes level 3, create a 1/1 colorless Thopter artifact creature token with flying."}])
    runner.step(0, "activate", {"source": "@Tinkers' Guild", "ability": "{1}: Level 2", "payment": "auto"})
    for seat in (0, 1, 2):
        runner.step(seat, "pass_priority")
    assert [t["text"].split(" (because ")[0] for t in table.view(0)["waiting_triggers"]] == ["When this Class becomes level 2, draw a card."]   # the level 3 line is not its yet
