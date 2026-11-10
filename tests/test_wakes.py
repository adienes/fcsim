"""Where a wake ends, and who ends it: scripted seats through the real MCP server, on a small table."""

from __future__ import annotations

import re

from test_briefing import _place
from test_hooks import anyone_could_act, database, pod_by_hand  # noqa: F401 - `database` and `anyone_could_act` are fixtures
from test_plan import Scripted, main_phase, play, the_turn

from fcsim.play.briefing import SYSTEM
from fcsim.table import ledger
from fcsim.tools.player import PLAYER_TOOLS

DRAIN = {"text": "Whenever you sneeze, each opponent loses 1 life.", "script": [{"op": "life", "who": "each_opponent", "delta": -1}]}


def at_one_life(pod, *seats: int) -> None:
    pod.sitting.table.patch([{"op": "life", "seat": seat, "set": 1} for seat in seats], "set up")


def test_a_seat_whose_play_kills_a_player_plays_on_and_is_not_passed_for(database, tmp_path):  # noqa: F811
    """The two wakes of one game that "the driver had to finish" were the two in which a seat had just killed a player: the
    driver ended the wake for the audit, told the seat the table no longer waited for it, and then passed priority for it
    as for a player who had walked away."""
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    victim = (me + 1) % 3
    at_one_life(pod, victim)
    land = table.view(me)["seats"][me]["hand"]["cards"][0]["handle"]
    runner = Scripted(lambda tool, _: [tool("add_trigger", **DRAIN), tool("play_land", card=land), tool("pass_priority", until="cleanup")])
    wake = play(pod, me, runner)
    drained, played, passed = runner.results
    assert table.game.seats[victim].life == 0 and table.pending_losses() == [(victim, "0 life, rule 704.5a")]
    # The trigger resolved while the others passed, the pen came back, and the wake went on with the table as it stood.
    assert "Nobody else acted and the table is waiting for you again" in drained["carry_on"] and "wake" not in drained
    assert f"{pod.sitting.names[victim]} has lost the game" in drained["table"] and "play as if they had gone" in drained["table"]
    assert played["ok"] and table.game.turn.land_plays == 1 and "Stop calling tools" in passed["wake"]
    assert wake["forced"] is None and not wake["tool_errors"]
    # Nobody has gone yet: the turn is over, and the checkpoint between turns is where the loss is audited and applied.
    assert table.game.seats[victim].status == "alive" and pod.scheduler.settle() == "audit"
    pod.audits.release()
    assert table.game.seats[victim].status == "eliminated"


def test_a_loss_that_decides_the_game_ends_the_wake_and_the_driver_makes_no_move_for_the_winner(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    at_one_life(pod, (me + 1) % 3, (me + 2) % 3)
    runner = Scripted(lambda tool, _: tool("add_trigger", **DRAIN))
    wake = play(pod, me, runner)
    told = runner.results[0]
    assert "The game stops here to be checked" in told["wake"] and "Stop calling tools" in told["wake"] and "table" not in told
    assert wake["forced"] is None and pod.sitting.holds_pen(me)                 # the pen is where it was, and nothing was done with it
    assert [e["tool"] for e in table.events if e["seat"] == me][-2:] == ["add_trigger", "pass_priority"]   # its own pass after the trigger, and no other
    assert pod.scheduler.settle() == "audit" and table.awaiting_audit           # the main loop calls the checkpoint and stops for the audit
    pod.audits.release()
    assert table.game.control.kind == "over" and table.game.winner == me


def test_a_seat_that_stops_while_the_table_waits_for_it_still_has_the_default_made(database, tmp_path):  # noqa: F811
    pod = pod_by_hand(database, tmp_path)
    me = pod.sitting.table.game.turn.active
    wake = play(pod, me, Scripted(lambda tool, _: None))
    assert wake["forced"] == "the driver chose `priority` by default"


def test_a_pass_until_a_later_step_is_made_again_for_what_was_on_the_stack_when_it_was_asked(database, tmp_path):  # noqa: F811
    """`until` lapses at the table as soon as anything is on the stack, the seat's own spell and trigger too: with two of
    them there, "pass until end" resolved one and came back, and the same call made again was a round trip that decided nothing."""
    pod, me, at, lands = main_phase(database, tmp_path)
    table = pod.sitting.table
    runner = Scripted(lambda tool, _: [
        tool("play_land", card=at["land"]),
        tool("cast", card=at["Arcane Signet"], payment={"tap": [lands[1], lands[2]]}, resolves="auto_permanent"),
        tool("cast", card=at["Sol Ring"], payment={"tap": [lands[0]]}, resolves="auto_permanent", **{"pass": False}),
        tool("add_trigger", **DRAIN, **{"pass": False}),
        tool("pass_priority", until="cleanup")])
    wake = play(pod, me, runner)
    assert wake["tool_calls"] == 5 and wake["forced"] is None and not wake["tool_errors"] and "Stop calling tools" in runner.results[-1]["wake"]
    assert {"Sol Ring", "Arcane Signet"} <= {table.game.objects[i].name for i in table.game.battlefield} and table.game.seats[(me + 1) % 3].life == 39
    assert table.awaiting_audit and table.game.control.detail["resume"]["do"] == "next_turn"          # one call, and the turn is over
    mine = [e["args"] for e in table.events if e["seat"] == me and e["tool"] == "pass_priority" and e["step"] == "main1"][-2:]
    assert mine == [{"until": "cleanup"}] * 2      # each an explicit call in the journal: the one the seat made, and the one made again for its spell


def another_players_trigger_at_the_end_step(pod, me: int, at: dict, lands: list[str], policy: str):
    """Seat `me` plays its turn and ends it with one pass; at its end step another seat's delayed trigger goes on the stack by script."""
    table, other = pod.sitting.table, (me + 1) % 3
    table.game.ledger.append(ledger.delayed(step="end", whose="any", controller=other, text="At the beginning of the next end step, you gain 1 life."))
    scripted = {"triggers": lambda prompt: {"triggers": [{"pending": re.search(r"^- \[(t\d+)\]", prompt, re.M)[1], "action": "script", "because": "it applies",
                                                         "script": [{"op": "life", "who": "you", "delta": 1}]}]}}
    runner = Scripted(lambda tool, _: [tool("plan", steps=the_turn(at, lands, other)[:3]), tool("pass_priority", until="cleanup", policy=policy)])
    return play(pod, me, runner, Scripted(answers=scripted)), runner.results[-1], other


def test_what_another_player_puts_on_the_stack_meanwhile_is_answered_by_the_seats_own_policy(database, tmp_path):  # noqa: F811
    pod, me, at, lands = main_phase(database, tmp_path / "quiet")
    wake, told, other = another_players_trigger_at_the_end_step(pod, me, at, lands, "ask")
    table = pod.sitting.table
    # An untargeted trigger of another player's is nothing a seat is asked about by default: the pass is made for it, as it
    # is when no wake is open, and its turn ends with the one pass it made.
    assert table.game.seats[other].life == 41 and wake["tool_calls"] == 2 and wake["forced"] is None and "Stop calling tools" in told["wake"]
    assert table.awaiting_audit and table.game.control.detail["resume"]["do"] == "next_turn"
    assert [e["args"] for e in table.events if e["seat"] == me and e["tool"] == "pass_priority"][-3:] == [{"until": "cleanup"}, {}, {"until": "cleanup"}]
    pod, me, at, lands = main_phase(database, tmp_path / "asked")
    wake, told, other = another_players_trigger_at_the_end_step(pod, me, at, lands, "ask_everything")
    table = pod.sitting.table
    # A seat that wants to be asked about everything is: the pen is back with it, the trigger still on the stack.
    assert "wake" not in told and "Nobody else acted and the table is waiting for you again" in told["carry_on"]
    assert [item.controller for item in table.game.stack] == [other] and table.game.turn.step == "end" and table.game.seats[other].life == 40


def test_a_card_in_a_graveyard_is_named_by_its_name_as_the_pilot_is_told(database, tmp_path):  # noqa: F811
    """Two of three `get_view` calls in the last turns of one game were made to find the handle of a card in the caller's own
    graveyard, after a move "from the top of the graveyard" had been refused: the briefing names such cards and gives no handle."""
    pod, me, _, _ = main_phase(database, tmp_path)
    table = pod.sitting.table
    _place(table, me, "graveyard", "Counterspell")
    told = pod.sitting.briefing(me)
    assert "graveyard (top first): Counterspell" in told and not re.search(r"Counterspell \[c\d+\]", told)
    assert "A card in a graveyard or in exile has no handle in your briefing: name it by its name" in " ".join(SYSTEM.split())
    runner = Scripted(lambda tool, _: tool("act", because="A made-up effect returns it.", mutations=[{"op": "move", "obj": "Counterspell", "to": "hand"}]))
    wake = play(pod, me, runner)
    assert runner.results[0]["ok"] and not wake["tool_errors"] and "Counterspell" in {table.game.objects[i].name for i in table.game.seats[me].hand}


def test_a_trigger_the_table_does_not_list_goes_on_beside_the_listed_ones_as_the_pilot_is_told(database, tmp_path):  # noqa: F811
    """One pilot, with three listed triggers waiting, could not add a fourth the table had not listed ("add_trigger without
    pending refused"), and the ability was missed. What the system prompt and the tool say of it is held here to what the
    table does, clause by clause."""
    said, tool = " ".join(SYSTEM.split()), next(t for t in PLAYER_TOOLS if t["name"] == "add_trigger")["description"]
    assert "naming its `source` and its text: it goes on beside the listed ones, which still wait for you" in said
    assert "a call without one that names a listed trigger's permanent, uses its words or says nothing is taken for that listed trigger, and refused where two could be meant" in said
    assert "goes on beside the waiting ones" in tool and "give its handle in `pending`" in tool
    pod, me, at, lands = main_phase(database, tmp_path)
    table = pod.sitting.table
    table.act(me, "cast", {"card": at["Sol Ring"], "payment": {"tap": [lands[0]]}, "resolves": "auto_permanent"})
    table.act(me, "pass_priority")
    table.act((me + 1) % 3, "pass_priority")
    table.queue_trigger(me, "A listed ability: you gain 1 life.")              # as if the permanent's arrival set three abilities off
    table.queue_trigger(me, "Whenever Sol Ring enters, you gain 2 life.")
    table.queue_trigger(me, "A third trigger: scry 1.")
    table.act((me + 2) % 3, "pass_priority")
    assert table.expected() == [(me, "triggers")]                # the spell has resolved, and the listed triggers wait before its player has priority
    waiting = lambda: [t["handle"] for t in table.view(me)["waiting_triggers"]]  # noqa: E731
    first, second, third = waiting()
    unlisted = {"text": "Something the table did not see: draw a card."}
    assert "ok" in table.act(me, "add_trigger", unlisted)                                     # other words: a trigger of its own, beside the listed ones
    assert len(table.game.stack) == 1 and waiting() == [first, second, third] and table.expected() == [(me, "triggers")]
    assert table.events[-1]["args"]["pending"] is False                                       # and the journal says it was none of them
    assert table.act(me, "add_trigger", {})["error"]["code"] == "pending_required"            # says nothing, and three could be meant: refused
    sol_ring = next(o["handle"] for o in table.view(me)["battlefield"] if o.get("name") == "Sol Ring")
    assert "ok" in table.act(me, "add_trigger", {"source": sol_ring})                         # names the permanent a listed trigger is about: that one
    assert waiting() == [first, third] and len(table.game.stack) == 2
    assert "ok" in table.act(me, "add_trigger", {"text": "The listed ability: I gain 1 life."})   # uses a listed trigger's words: that one
    assert waiting() == [third] and len(table.game.stack) == 3
    assert "ok" in table.act(me, "add_trigger", {})                                           # says nothing, and one waits: that one
    assert not table.game.pending_triggers and table.expected() == [(me, "priority")] and len(table.game.stack) == 4
    assert "ok" in table.act(me, "add_trigger", unlisted) and len(table.game.stack) == 5     # with none waiting, it goes on as itself


def attack(at: dict, victim: int) -> dict:
    return {"attacks": [{"attacker": at["Llanowar Elves"], "target": {"seat": victim}}]}


def test_a_seat_is_asked_about_an_attack_while_a_trigger_of_the_attack_is_still_on_the_stack(database, tmp_path, anyone_could_act):  # noqa: F811
    """One pilot at 4 life planned to kill a creature "in response to the attack trigger". The trigger targeted nothing of
    its own, so the table passed for it while the trigger was on the stack, and asked it about the attack only when the
    trigger had resolved and put another creature into play: the removal came one window late, and it lost."""
    pod, me, at, _ = main_phase(database, tmp_path)
    table, victim = pod.sitting.table, (me + 1) % 3
    others = Scripted(answers={"respond": {"respond": True, "ask_again": True, "why": "before that trigger resolves"}})
    runner = Scripted(lambda tool, _: [tool("declare_attackers", **attack(at, victim)), tool("add_trigger", text="Whenever this creature attacks, draw a card.")])
    play(pod, me, runner, others)
    asked = pod.sitting.report["triage"]
    assert len(asked) == 2 and {r["seat"] for r in asked} == {victim, (me + 2) % 3} and all(r["stack"] == 1 and r["respond"] for r in asked)
    assert all("Attackers have been declared: Llanowar Elves at " in prompt and "is on top of the stack and you have priority" in prompt for prompt in others.prompts)
    assert [item.kind for item in table.game.stack] == ["triggered"] and table.expected() == [(victim, "priority")] and "Stop calling tools" in runner.results[-1]["wake"]
    assert pod.scheduler.at_attack == {(table.game.turn.number, victim), (table.game.turn.number, (me + 2) % 3)}       # once for this attack, not for each trigger of it


def interrupted(tool, at: dict, me: int, victim: int) -> list[dict]:
    """An attack, and then something that happens before blocks: the table's sums are no longer dealt unasked."""
    return [tool("declare_attackers", **attack(at, victim)),
            tool("act", because="A made-up attack trigger that changes nothing.", mutations=[{"op": "life", "seat": me, "delta": 0}])]


def test_the_damage_of_an_attack_that_something_interrupted_is_one_call_from_wherever_combat_stands(database, tmp_path):  # noqa: F811
    """A pass "until main2" after an attack trigger had resolved stopped at the damage step, and the plan it was a step of
    went on into a refusal; the plan after it dealt the damage and was told that was "made only in part"."""
    pod, me, at, _ = main_phase(database, tmp_path / "early")
    table, victim = pod.sitting.table, (me + 1) % 3
    runner = Scripted(lambda tool, _: [*interrupted(tool, at, me, victim), tool("combat_damage", as_proposed=True, until="main2")])
    wake = play(pod, me, runner)
    dealt = runner.results[-1]
    assert dealt["ok"] and "refused" not in dealt and not wake["tool_errors"] and table.game.seats[victim].life == 39
    assert table.game.turn.step == "main2" and dealt["pen"] == {"kind": "priority", "seats": [me]} and "the table is waiting for you again" in dealt["carry_on"]
    made = [(e["tool"], e["args"].get("until")) for e in table.events if e["seat"] == me and e["step"] in ("declare_attackers", "declare_blockers", "combat_damage")]
    assert made == [("declare_attackers", None), ("act", None), ("pass_priority", "combat_damage"), ("combat_damage", None), ("pass_priority", "main2")]

    # The pass first and the damage after it, as the pilot of that game made them: the second pass has nothing left to do, and is no refusal.
    pod, me, at, _ = main_phase(database, tmp_path / "late")
    table, victim = pod.sitting.table, (me + 1) % 3
    runner = Scripted(lambda tool, _: [*interrupted(tool, at, me, victim), tool("pass_priority", until="main2"),
                                       tool("plan", steps=[{"tool": "combat_damage", "args": {"as_proposed": True, "until": "main2"}},
                                                           {"tool": "play_land", "args": {"card": at["land"]}}])])
    wake = play(pod, me, runner)
    stopped, planned = runner.results[-2:]
    assert stopped["pen"] == {"kind": "combat_damage", "seats": [me]} and "THE TABLE'S ARITHMETIC" in stopped["carry_on"]
    assert planned["plan"] == {"steps": 2, "made": 2} and "refused" not in planned["results"][0] and not wake["tool_errors"]
    assert table.game.seats[victim].life == 39 and table.game.turn.step == "main2" and table.game.turn.land_plays == 1


def test_a_seat_that_stops_at_its_combat_damage_has_the_tables_damage_dealt_for_it(database, tmp_path):  # noqa: F811
    """The default made for a seat that walked away there was a damage step with no damage in it: its attackers hit nobody."""
    pod, me, at, _ = main_phase(database, tmp_path)
    table, victim = pod.sitting.table, (me + 1) % 3
    wake = play(pod, me, Scripted(lambda tool, _: [*interrupted(tool, at, me, victim), tool("pass_priority", until="main2")]))
    assert wake["forced"] == "the driver chose `combat_damage` by default" and table.game.seats[victim].life == 39
    assert [e["args"].get("as_proposed") for e in table.events if e["tool"] == "combat_damage"] == [True]


def test_no_default_is_made_at_a_damage_step_the_table_cannot_work_out_and_a_plan_step_that_says_nothing_is_refused(database, tmp_path):  # noqa: F811
    """The table refuses a damage step that does not say what is dealt while attackers stand. The driver's default is held
    to that: where the table has sums it deals them, and where it has none it makes no call at all."""
    from fcsim.play.scheduler import default_action
    pod, me, at, _ = main_phase(database, tmp_path)
    table, victim = pod.sitting.table, (me + 1) % 3
    table.patch([{"op": "create_token", "controller": me, "token": {"name": "Shape", "types": "Creature — Shapeshifter", "power": "*", "toughness": "*"}}], "set up")
    shape = next(o["handle"] for o in table.view(me)["battlefield"] if o.get("name") == "Shape")
    runner = Scripted(lambda tool, _: [tool("declare_attackers", attacks=[{"attacker": shape, "target": {"seat": victim}}], because="A made-up effect gives it haste."),
                                       tool("plan", steps=[{"tool": "combat_damage", "args": {"until": "main2"}}])])
    wake = play(pod, me, runner)
    said = runner.results[-1]
    assert said["results"][0]["error"]["code"] == "no_damage" and "an empty list if no damage at all is dealt" in said["results"][0]["error"]["message"]
    assert table.proposed_damage(me) is None and table.expected() == [(me, "combat_damage")]
    assert wake["forced"] is None and default_action(table, me) is None and not [e for e in table.events if e["tool"] == "combat_damage"]
    assert "ok" in table.act(me, "combat_damage", {"assignments": []}) and table.game.seats[victim].life == 40      # no damage is dealt where its player says so


def test_damage_asked_for_early_that_the_driver_deals_on_the_way_is_not_said_to_be_refused(database, tmp_path):  # noqa: F811
    pod, me, at, _ = main_phase(database, tmp_path)
    table, victim = pod.sitting.table, (me + 1) % 3
    runner = Scripted(lambda tool, _: [tool("declare_attackers", **attack(at, victim)), tool("combat_damage", as_proposed=True, until="main2")])
    wake = play(pod, me, runner)
    dealt = runner.results[-1]
    assert "refused" not in dealt and not wake["tool_errors"] and table.game.seats[victim].life == 39 and table.game.turn.step == "main2"
    assert sum(1 for e in table.events if e["tool"] == "combat_damage") == 1                    # nothing had happened since the attack: the table's sums, dealt once
