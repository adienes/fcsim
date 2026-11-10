"""The player's tools: one call does what the pilot would do next anyway, and says what handles are new."""

from __future__ import annotations

import json

from test_hooks import database  # noqa: F401 - the fixture

from fcsim.audit import build
from fcsim.table import Table
from fcsim.tools import SeatTools
from fcsim.tools.player import OPENING_TOOLS, PLAN, PLAYER_TOOLS

BOARD = {"id": "tools", "about": "", "battlefield": {"Ann": [{"card": "Forest", "count": 4}, "Grizzly Bears"]},
         "hand": {"Ann": ["Runeclaw Bear", "Rampant Growth"]}, "script": [], "expect": {}}


def seat_tools(scenario: dict = BOARD) -> tuple[Table, SeatTools, dict]:
    table, runner = build(scenario)
    tools = SeatTools(table, 0, table.open_wake(0))
    return table, tools, {name: runner.handle(0, f"@{name}") for name in ("Forest", "Forest#2", "Forest#3", "Forest#4", "Grizzly Bears",
                                                                          "Runeclaw Bear", "Rampant Growth")}


def made(table: Table, since: int = 0) -> list[tuple]:
    return [(e["seat"], e["tool"]) for e in table.events[since:] if e["seat"] is not None]


def test_a_cast_passes_priority_by_default_and_the_journal_holds_both_calls():
    table, tools, at = seat_tools()
    start = len(table.events)
    result = tools.call("r1", "cast", {"card": at["Runeclaw Bear"], "payment": {"tap": [at["Forest"], at["Forest#2"]]}, "resolves": "auto_permanent"})
    assert result["ok"] and made(table, start) == [(0, "cast"), (0, "pass_priority")] and result["pen"]["seats"] == [1]
    assert table.events[start]["args"].get("pass") is None and table.events[start + 1]["args"] == {}       # two explicit calls, as made by hand
    assert [i["source"] for i in result["stack"]] == ["Runeclaw Bear"] and [c["name"] for c in result["hand"]] == ["Rampant Growth"]
    assert any("casts Runeclaw Bear" in line for line in result["log"]) and any("passes priority" in line for line in result["log"])
    assert tools.call("r1", "cast", {"card": at["Rampant Growth"]})["ok"] and len(table.events) == start + 2   # a repeated request acts once
    # Nothing in the journal says a call was chained, so it replays as any other (test_pod's games, cast this way, check that they do).


def test_a_cast_told_to_hold_priority_does_not_pass_and_a_mana_ability_never_does():
    table, tools, at = seat_tools()
    result = tools.call("r1", "cast", {"card": at["Runeclaw Bear"], "payment": {"tap": [at["Forest"], at["Forest#2"]]}, "pass": False})
    assert made(table, len(table.events) - 1) == [(0, "cast")] and result["pen"] == {"kind": "priority", "seats": [0]} and "refused" not in result
    start = len(table.events)
    tools.call("r2", "activate", {"source": at["Forest#3"], "ability": "{T}: Add {G}.", "mana_ability": True})
    assert made(table, start) == [(0, "activate")]
    tools.call("r3", "add_trigger", {"text": "A made-up trigger."})
    assert made(table, start) == [(0, "activate"), (0, "add_trigger"), (0, "pass_priority")]


def test_a_pass_by_default_is_made_only_where_a_pass_comes_next():
    """Inside a resolution a spell cast (cascade) waits on the stack: the table is still waiting for the resolution."""
    table, tools, at = seat_tools()
    tools.call("r1", "cast", {"card": at["Rampant Growth"], "payment": {"tap": [at["Forest"], at["Forest#2"]]}})
    table.act(1, "pass_priority")
    assert table.game.control.kind == "resolution"
    start = len(table.events)
    result = tools.call("r2", "cast", {"card": at["Runeclaw Bear"], "because": "a made-up effect has me cast it", "payment": {"note": "free"}})
    assert result["ok"] and made(table, start) == [(0, "cast")] and "refused" not in result and result["resolving"]["source"] == "Rampant Growth"
    # Finishing the resolution and passing is one call where three were made; what the table refuses of it is said, not hidden.
    result = tools.call("r4", "resolve", {"mutations": [{"op": "life", "seat": 0, "delta": 0}], "finish": True, "pass": True})
    assert made(table, start) == [(0, "cast"), (0, "resolve"), (0, "finish_resolution"), (0, "pass_priority")] and result["pen"]["seats"] == [1]
    assert any(m["name"] == "Rampant Growth" and m["zone"] == "graveyard" for m in result["moved"])       # where the card went, and its new handle
    assert tools.calls[-1] == {"tool": "resolve", "arguments": {"mutations": [{"op": "life", "seat": 0, "delta": 0}], "finish": True, "pass": True}, "error": None}


def test_a_later_call_of_a_chain_that_is_refused_leaves_the_first_done_and_says_so():
    table, tools, at = seat_tools()
    tools.call("r1", "cast", {"card": at["Rampant Growth"], "payment": {"tap": [at["Forest"], at["Forest#2"]]}})
    table.act(1, "pass_priority")
    result = tools.call("r2", "resolve", {"mutations": [{"op": "life", "seat": 0, "delta": 1}], "pass": True})   # a pass with no finish is no pass
    assert result["ok"] and table.game.control.kind == "resolution" and table.game.seats[0].life == 41
    result = tools.call("r3", "resolve", {"finish": True, "pass": True})                                      # nothing left to do but finish
    assert result["ok"] and made(table, len(table.events) - 2) == [(0, "finish_resolution"), (0, "pass_priority")]
    assert tools.call("r4", "cast", {"card": "c999"}).get("error")                                           # the first refusal is returned as it is


def test_an_attack_can_be_one_call_through_to_the_second_main_phase():
    table, tools, at = seat_tools()
    tools.call("r0", "pass_priority", {"until": "declare_attackers"})
    while table.game.control.seats == [1]:
        table.act(1, "pass_priority")
    assert table.game.control.detail.get("action") == "declare_attackers"
    start = len(table.events)
    result = tools.call("r1", "declare_attackers", {"attacks": [{"attacker": at["Grizzly Bears"], "target": {"seat": 1}}], "until": "main2"})
    assert result["ok"] and made(table, start) == [(0, "declare_attackers"), (0, "pass_priority")]
    assert table.events[start]["args"].get("until") is None and table.events[start + 1]["args"] == {"until": "main2"}
    assert table.game.seats[0].yield_to == {"turn": table.game.turn.number, "step": "main2"}


def test_the_tool_descriptions_say_what_is_passed_by_default():
    tools = {t["name"]: t for t in PLAYER_TOOLS}
    for name in ("cast", "activate", "add_trigger"):
        assert "priority is passed for you" in tools[name]["description"] and "false" in tools[name]["inputSchema"]["properties"]["pass"]["description"]
    for name in ("declare_attackers", "combat_damage"):
        assert {"pass", "until"} <= set(tools[name]["inputSchema"]["properties"])
    assert {"finish", "pass", "card_to", "enters"} <= set(tools["resolve"]["inputSchema"]["properties"])
    # What the games showed nobody calling is not offered: the notes come with every briefing, a resolution is finished by
    # `resolve`, and a response policy is given with a pass. The table still takes each as an explicit call of its own.
    assert not {"get_notes", "finish_resolution", "set_response_policy", "mulligan", "keep"} & set(tools)
    assert {t["name"] for t in OPENING_TOOLS} == {"get_view", "lookup_card", "mulligan", "keep"}
    # About 5,700 before, without `plan`. Of this, some 1,100 are the mutation manual, written by the table from the registry that
    # checks a mutation's arguments, so that it names every argument there is and none there is not.
    assert sum(len(json.dumps(t)) for t in [PLAN, *PLAYER_TOOLS]) // 4 < 5200


def test_the_payment_a_tool_describes_is_the_payment_the_table_takes(database):  # noqa: F811
    from fcsim.table import payment
    described = {t["name"]: t for t in PLAYER_TOOLS}["cast"]["inputSchema"]["properties"]["payment"]
    assert set(described["properties"]) == set(payment.WRITTEN) and described["type"] == ["string", "object"]
    assert all(f"`{key}`" in described["description"] for key in payment.WRITTEN) and '"auto": the table chooses what to tap' in described["description"]
    table, tools, at = seat_tools()
    refused = tools.call("r0", "cast", {"card": at["Runeclaw Bear"], "payment": "auto"})["error"]     # a table told nothing of the cards cannot choose, and says so
    assert refused["code"] == "cannot_pay" and "does not know what Runeclaw Bear costs" in refused["message"]
    table, runner = build({**BOARD, "hand": {"Ann": ["Arcane Signet"]}}, database)
    tools = SeatTools(table, 0, table.open_wake(0))
    result = tools.call("r1", "cast", {"card": runner.handle(0, "@Arcane Signet"), "payment": "auto", "resolves": "auto_permanent"})
    cast = next(e for e in table.events if e["tool"] == "cast")
    assert result["ok"] and len(cast["args"]["payment"]["tap"]) == 2 and cast["args"]["payment"]["auto"] is True      # the journal holds what was tapped
    assert sum(1 for i in table.game.battlefield if table.game.objects[i].tapped) == 2
    # What a mana ability costs beside the tap is the table's to pay, as the description says: `log` tells it, and nothing is left in `lints`.
    table, runner = build({**BOARD, "battlefield": {"Ann": ["Forest", {"token": {"name": "Treasure", "types": "Artifact — Treasure"}}]}, "hand": {"Ann": ["Arcane Signet"]}}, database)
    tools = SeatTools(table, 0, table.open_wake(0))
    result = tools.call("r1", "cast", {"card": runner.handle(0, "@Arcane Signet"), "resolves": "auto_permanent",
                                       "payment": {"tap": [runner.handle(0, "@Forest"), runner.handle(0, "@Treasure")]}})
    assert result["ok"] and any("Treasure is sacrificed" in line for line in result["log"]) and not result.get("lints")
    assert "Treasure" not in {table.game.objects[i].name for i in table.game.battlefield}


def test_the_mutation_manual_a_player_reads_is_the_tables_own_with_advice_after_it():
    from fcsim.table import ops
    from fcsim.tools import MUTATIONS
    assert MUTATIONS.startswith(ops.manual()) and MUTATIONS in next(t for t in PLAYER_TOOLS if t["name"] == "resolve")["description"]
    advice = MUTATIONS[len(ops.manual()):]
    assert "The table itself removes a player who has lost" in advice and "look before you move a creature that may already have gone" in advice
    assert '`from` is {"zone": "library", "name": NAME' in advice  # a search of one's own library, which `SeatTools._searched` makes
    assert "counter {item: stack handle, to?: graveyard | exile | hand | library | command" in MUTATIONS and "(also `remove_from_stack`)" in MUTATIONS
    assert "eliminate {seat, reason?} - only where a card says" in MUTATIONS and "move* {to: zone" in MUTATIONS and "A mutation marked * names objects" in MUTATIONS


def test_a_card_looked_up_is_given_as_a_reader_is_given_it_with_each_levels_abilities_under_the_level(tmp_path):
    from test_cards import STRIATED

    from fcsim.cards import CardDatabase
    card = {"oracle_id": "h", "name": "Hearthhull, the Worldseed", "oracle_text": STRIATED["Hearthhull, the Worldseed"]["text"], "type_line": "Legendary Artifact — Spacecraft",
            "mana_cost": "{1}{B}{R}{G}", "cmc": 4, "keywords": ["Station"], "legalities": {"commander": "legal"}}
    CardDatabase.build([card], tmp_path / "cards.sqlite", source="fixture", updated_at="")
    table, _ = build(BOARD)
    tools = SeatTools(table, 0, table.open_wake(0), database=CardDatabase(tmp_path / "cards.sqlite"))
    text = tools.call("r1", "lookup_card", {"name": "Hearthhull, the Worldseed"})["faces"][0]["oracle_text"]
    assert text.splitlines()[-1] == 'With 8 or more charge counters on it, it has: "Flying, vigilance, haste" and "Whenever you sacrifice a land, each opponent loses 2 life."'


def test_a_pass_that_is_refused_says_that_the_notes_and_the_policy_that_came_with_it_are_recorded():
    table, tools, _ = seat_tools()
    table.act(0, "pass_priority")                                                # the pen is with the next player
    result = tools.call("r1", "pass_priority", {"until": "cleanup", "notes": "Kept the Bear back.", "policy": "pass_always"})
    assert result["error"]["code"] == "not_your_pen" and result["kept"] == "Your notes and response policy had been recorded before the pass was refused."
    assert table.notes[0] == "Kept the Bear back." and table.game.seats[0].response_policy == "pass_always"
    assert "kept" not in tools.call("r2", "pass_priority", {})                    # refused, and nothing came with it


def test_a_card_searched_for_in_ones_own_library_is_named_and_the_look_that_finds_it_is_made_for_the_player():
    """A fetch land in one game: a `move` by name refused, a look at ninety cards, then the move by handle."""
    table, tools, at = seat_tools()
    library = len(table.game.seats[0].library)
    result = tools.call("r1", "act", {"because": "A made-up effect: search for a Wastes, put it onto the battlefield, then shuffle.",
                                      "mutations": [{"op": "move", "obj": "Wastes", "to": "battlefield", "enters": {"tapped": True}}, {"op": "shuffle"}]})
    assert result["ok"] and "looked through your library for Wastes" in result["searched"] and [c["name"] for c in result["shown"]] == ["Wastes"]   # not the library
    assert made(table, len(table.events) - 2) == [(0, "act"), (0, "act")]                    # the look, then the move: two explicit calls, as by hand
    assert "look(s) at" in table.events[-2]["public"][-1] and len(table.game.seats[0].library) == library - 1
    assert [table.game.objects[i].name for i in table.game.battlefield].count("Wastes") == 1
    assert not any(o.known_by for o in table.game.objects.values() if o.zone == "library")   # shuffled: nothing of the library is known
    # By place, which says the library where a card of the same name is somewhere in sight: two of them, into the hand.
    result = tools.call("r2", "act", {"because": "A made-up effect.", "mutations": [{"op": "move", "from": {"zone": "library", "name": "wastes", "count": 2}, "to": "hand"}]})
    assert result["ok"] and [c["name"] for c in result["hand"]].count("Wastes") == 2 and len(table.game.seats[0].library) == library - 3
    # A card that is not there is said to be, once the library has been looked through; and a name in sight stays the table's to read.
    start = len(table.events)
    missing = tools.call("r3", "act", {"because": "A made-up effect.", "mutations": [{"op": "move", "from": {"zone": "library", "name": "Sol Ring"}, "to": "hand"}]})
    assert missing["error"]["code"] == "not_in_library" and made(table, start) == [(0, "act")]
    assert tools.call("r4", "act", {"because": "A made-up effect.", "mutations": [{"op": "move", "obj": "Forest", "to": "graveyard"}]})["error"]["code"] == "unknown_handle"
