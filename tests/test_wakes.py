"""Where a wake ends, and who ends it: scripted seats through the real MCP server, on a small table."""

from __future__ import annotations

import re

from test_briefing import _place
from test_hooks import anyone_could_act, database, pod_by_hand  # noqa: F401 - `database` and `anyone_could_act` are fixtures
from test_plan import Scripted, main_phase, play, the_turn

from fcsim.play.manual import SYSTEM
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


def test_what_a_seat_is_told_once_is_no_longer_than_it_was():
    """The system prompt opens every session of every seat, with the tools' descriptions after it. It was 1,820 tokens
    before it said how a library is searched, that the notes of a plan's last pass are kept, and where a seat is asked
    whether it responds at all: what it says now it says once, and in fewer words."""
    said = " ".join(SYSTEM.split())
    assert len(SYSTEM) // 4 < 1820
    for once in ("The shuffle after it is yours", "where the table sees something you could cast or activate", "are recorded all the same",
                 "say so with your reason, quoting the card or the rule"):
        assert said.count(once) == 1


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


NOTES = "Turn 1: Elves in. Holding nothing; the Signet next turn."


def test_a_plan_that_stops_at_the_blocks_keeps_its_notes_and_its_policy_and_says_the_attack_is_not_over(database, tmp_path):  # noqa: F811
    """"The plan stopped right after the attack, so my notes didn't get written and my response setting for other players'
    turns didn't get set. I'll need to do both at my next wake": twice in one game, and a third pilot took the end of its
    wake at the blocks for its combat damage not happening."""
    pod, me, at, _ = main_phase(database, tmp_path)
    table, victim = pod.sitting.table, (me + 1) % 3
    _place(table, victim, "battlefield", "Llanowar Elves")                      # something that could block: its player has to be woken to say
    steps = [{"tool": "declare_attackers", "args": {**attack(at, victim), "until": "main2"}},
             {"tool": "pass_priority", "args": {"until": "cleanup", "notes": NOTES, "policy": "pass_always", "hold_for_end_step": True}}]
    runner = Scripted(lambda tool, _: tool("plan", steps=steps))
    wake = play(pod, me, runner)
    told = runner.results[0]
    assert told["plan"] == {"steps": 2, "made": 1, "stopped": "after step 1 (`declare_attackers`) the table stopped waiting for you", "not_made": ["pass_priority"]}
    assert told["kept"] == 'Of the steps not made: your notes were written; your response policy was set to "pass_always".'
    assert table.notes[me] == NOTES and table.game.seats[me].response_policy == "pass_always" and table.game.seats[me].holds_for_end_step
    assert f"The table is no longer waiting for you: it is waiting for {pod.sitting.names[victim]} to declare blockers. Your attack is not over" in told["wake"]
    assert "Stop calling tools and give your summary." in told["wake"] and wake["forced"] is None and table.expected() == [(victim, "declare_blockers")]
    assert not [e for e in table.events if e["seat"] == me and e["tool"] == "pass_priority" and e["args"].get("until") == "cleanup"]     # the pass itself was not made
    # A plan that stops while the table still waits for its author keeps nothing: the author goes on, and says it again.
    pod, me, at, _ = main_phase(database, tmp_path / "refused")
    stopped = [{"tool": "cast", "args": {"card": "c9999"}}, {"tool": "pass_priority", "args": {"until": "cleanup", "notes": NOTES}}]
    runner = Scripted(lambda tool, _: tool("plan", steps=stopped))
    play(pod, me, runner)
    assert "kept" not in runner.results[0] and pod.sitting.table.notes[me] == ""


def test_a_plan_that_holds_priority_with_its_last_listed_trigger_adds_the_one_the_table_did_not_list(database, tmp_path, anyone_could_act):  # noqa: F811
    """"The Chulane draw from my last spell hasn't gone on the stack yet. The table stopped waiting for me before I could add
    it": the last trigger the table listed, put on the stack with "pass": false, took the pen with it all the same, to a
    player who responded, and the one the pilot was to add beside it waited for a later wake. The table found the listed
    trigger at the caster's pass; once it is on the stack the caster has priority again (`rules.pass_waits_for_triggers`),
    and what the `pass` of a tool says of holding priority is so."""
    assert "false: hold priority, to put something more on the stack above this" in next(t for t in PLAYER_TOOLS if t["name"] == "add_trigger")["inputSchema"]["properties"]["pass"]["description"]
    pod, me, at, _ = main_phase(database, tmp_path)
    table, other = pod.sitting.table, (me + 1) % 3
    table.queue_trigger(me, "Whenever you cast an artifact spell, you gain 1 life.")        # the trigger the table lists, once the cast has passed priority
    unlisted = "Whenever you cast an artifact spell, draw a card."
    steps = [{"tool": "cast", "args": {"card": at["Sol Ring"], "payment": "auto", "resolves": "auto_permanent"}},
             {"tool": "add_trigger", "args": {"pending": table.view(me)["waiting_triggers"][0]["handle"], "targets": [{"seat": other}], "pass": False}},
             {"tool": "add_trigger", "args": {"source": at["Llanowar Elves"], "text": unlisted, "targets": [{"seat": other}]}},
             {"tool": "pass_priority", "args": {"until": "cleanup", "notes": NOTES}}]
    runner = Scripted(lambda tool, _: tool("plan", steps=steps))
    responds = Scripted(answers={"respond": {"respond": True, "ask_again": True, "why": "before that resolves"}})
    play(pod, me, runner, responds)
    told = runner.results[0]
    assert told["plan"]["made"] == 3 and told["plan"]["stopped"] == "after step 3 (`add_trigger`) the table stopped waiting for you"
    assert [(item.kind, item.text) for item in table.game.stack][1:] == [("triggered", "Whenever you cast an artifact spell, you gain 1 life."), ("triggered", unlisted)]
    assert not table.game.pending_triggers and table.expected() == [(other, "priority")]         # both are on the stack before anyone else has priority
    assert [(e["seat"], e["tool"]) for e in table.events[-5:]] == [(me, "pass_priority"), (me, "add_trigger"), (me, "add_trigger"), (me, "pass_priority"), (me, "write_notes")]
    assert told["kept"] == "Of the steps not made: your notes were written." and table.notes[me] == NOTES


def test_a_resolution_asked_for_while_its_spell_is_still_on_the_stack_is_preceded_by_the_pass_that_lets_it_resolve(database, tmp_path):  # noqa: F811
    """Three of one game's seven calls refused for the pen were a `resolve` by a player with priority and its own spell or
    ability on top of the stack; each was followed by the pass, and then by the same `resolve`."""
    pod, me, at, _ = main_phase(database, tmp_path)
    table = pod.sitting.table
    runner = Scripted(lambda tool, _: [tool("cast", card=at["Sol Ring"], payment="auto", **{"pass": False}), tool("resolve", finish=True, card_to="battlefield")])
    wake = play(pod, me, runner)
    held, resolved = runner.results
    assert held["pen"] == {"kind": "priority", "seats": [me]} and resolved["ok"] and "refused" not in resolved and not wake["tool_errors"]
    assert "Sol Ring" in {table.game.objects[i].name for i in table.game.battlefield} and not table.game.stack
    assert [e["tool"] for e in table.events if e["seat"] == me][-4:-1] == ["cast", "pass_priority", "finish_resolution"]    # each an explicit call, as by hand
    # With nothing of its own to resolve the call is refused as ever, and nothing is passed for it.
    pod, me, at, _ = main_phase(database, tmp_path / "nothing")
    before = len(pod.sitting.table.events)
    play(pod, me, runner := Scripted(lambda tool, _: tool("resolve", finish=True)))
    assert runner.results[0]["error"]["code"] == "not_your_pen" and len(pod.sitting.table.events) == before + 1    # the default pass of a wake that did nothing


def upkeep_of(pod, seat: int, text: str) -> None:
    """Play on to `seat`'s next upkeep, where a trigger with this text waits for it."""
    from fcsim.play.scheduler import default_action
    table = pod.sitting.table
    for _ in range(200):
        if table.awaiting_audit:
            if table.game.control.detail["resume"]["do"] == "next_turn" and table.game.turn_order_from(table.game.turn.active)[1] == seat:
                table.queue_trigger(seat, text)
            table.release()
        elif table.expected() == [(seat, "triggers")]:
            return
        else:
            default_action(table, table.expected()[0][0])
    raise AssertionError("the table never came to that upkeep")


def test_a_step_of_a_plan_written_for_the_upkeep_is_made_in_the_upkeep(database, tmp_path):  # noqa: F811
    """One plan put its upkeep trigger on the stack with a script, and was passed for through its upkeep and its draw as the
    trigger resolved: the next step, written for the upkeep, was made in the main phase, "missed in upkeep, correcting"."""
    gain = {"text": "At the beginning of your upkeep, you gain 1 life.", "script": [{"op": "life", "who": "you", "delta": 1}]}
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, (pod.sitting.table.game.turn.active + 1) % 3
    upkeep_of(pod, me, gain["text"])
    steps = [{"tool": "add_trigger", "args": {"script": gain["script"]}},
             {"tool": "act", "args": {"because": "A made-up upkeep effect the table does not list.", "mutations": [{"op": "life", "seat": me, "delta": 1}]}},
             {"tool": "pass_priority", "args": {"until": "main1"}}]
    pod.sitting.roles.seats[:] = [Scripted(lambda tool, _: tool("plan", steps=steps)) if seat == me else Scripted() for seat in range(3)]
    with pod.sessions.serving():
        pod.sessions.wake(me, "triggers")
    told = pod.sitting.roles.seats[me].results[0]
    assert told["plan"]["made"] == 3 and table.game.seats[me].life == 42 and table.game.turn.step == "main1"
    assert [(e["tool"], e["step"]) for e in table.events if e["seat"] == me and e["tool"] in ("add_trigger", "act")] == [("add_trigger", "upkeep"), ("act", "upkeep")]
    # With a land to play next, the driver passes on to the main phase as ever, and the card drawn on the way stops the plan.
    pod = pod_by_hand(database, tmp_path / "land")
    table, me = pod.sitting.table, (pod.sitting.table.game.turn.active + 1) % 3
    upkeep_of(pod, me, gain["text"])
    land = table.view(me)["seats"][me]["hand"]["cards"][0]["handle"]
    steps = [{"tool": "add_trigger", "args": {"script": gain["script"]}}, {"tool": "play_land", "args": {"card": land}}]
    pod.sitting.roles.seats[:] = [Scripted(lambda tool, _: tool("plan", steps=steps)) if seat == me else Scripted() for seat in range(3)]
    with pod.sessions.serving():
        pod.sessions.wake(me, "triggers")
    told = pod.sitting.roles.seats[me].results[0]
    assert told["plan"]["made"] == 1 and "step 1 (`add_trigger`) showed you" in told["plan"]["stopped"] and table.game.turn.step == "main1"


def test_a_plan_stops_at_a_trigger_that_went_on_the_stack_without_its_script(database, tmp_path):  # noqa: F811
    pod, me, at, _ = main_phase(database, tmp_path)
    text = "When this creature dies, target opponent loses 1 life."
    steps = [{"tool": "add_trigger", "args": {"source": at["Llanowar Elves"], "text": text, "script": [{"op": "life", "who": "each_opponent", "delta": -1}]}},
             {"tool": "pass_priority", "args": {"until": "cleanup"}}]
    runner = Scripted(lambda tool, _: tool("plan", steps=steps))
    wake = play(pod, me, runner)
    told = runner.results[0]
    assert told["plan"]["stopped"] == "step 1 (`add_trigger`) went on the stack without its script, to be resolved by hand" and not wake["tool_errors"]
    assert 'its text speaks of "target", which a script cannot name' in told["results"][0]["script_ignored"]
    assert told["pen"]["kind"] == "resolution" and "Your spell or ability is resolving" in told["carry_on"]
