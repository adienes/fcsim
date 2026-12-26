"""A finding whose fix the auditor wrote as mutations: tried on a copy, offered as one question, made on a yes."""

from __future__ import annotations

import json
import re

import pytest
from test_briefing import _place
from test_hooks import NAMES, pod_by_hand
from test_plan import Scripted

from fcsim.agents import FakeRunner, Nobody, Reply, Roles, RunnerError
from fcsim.audit import SYSTEM_PROMPT, VERDICT_SCHEMA, build, fixes, load_scenarios, play, score
from fcsim.play.pod import Pod
from fcsim.table import Table


def at_an_audit(database, tmp_path, findings: list[dict], runner, *, passive: bool = False):
    """A driver stopped at a checkpoint, the verdict with these findings against the active seat put into effect. With
    `passive` that seat is one nobody plays, as a goldfish is."""
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    if passive:
        pod.sitting.passive = frozenset({me})
    island, = _place(table, me, "battlefield", "Island")
    for other in range(3):
        table.view(other)                                    # every seat has its own handles; the auditor writes the public ones
    pod.sitting.roles.seats[me] = runner
    snapshot = pod.audits.auditor.snapshot(table)
    table.checkpoint()
    verdict = {"verdict": "findings", "hooks": [], "findings": [
        {"kind": "illegal", "seat": me, "basis": "test", "fix": "as the mutations say", **finding} for finding in findings]}
    for finding in verdict["findings"]:
        finding["fix_mutations"] = [{k: ([table.handles[None].of("c", island.id)] if v == "THE ISLAND" else me if v == "ME" else v) for k, v in m.items()}
                                    for m in finding.get("fix_mutations", [])] or None
    with pod.sessions.serving():
        pod.audits.apply_verdict(verdict, Reply(data=verdict, text="", seconds=1.0), snapshot=snapshot, unit=[], end=len(table.events), turn=1)
    return pod, me, island


LIFE = {"summary": "Two life was not paid.", "fix_mutations": [{"op": "life", "seat": "ME", "delta": -2}]}
TAP = {"summary": "The Island should be tapped.", "fix_mutations": [{"op": "tap", "objs": "THE ISLAND"}]}


def test_an_exact_fix_is_one_question_and_the_table_makes_it_as_the_seats_own_correction(database, tmp_path):
    runner = Scripted()
    pod, me, island = at_an_audit(database, tmp_path, [LIFE, TAP], runner)
    game, events = pod.sitting.table.game, pod.sitting.table.events
    assert game.seats[me].life == 38 and game.objects[island.id].tapped and game.control.kind == "audit"
    assert pod.sitting.report["wakes"] == [] and len(runner.prompts) == 1                                # no session: one question, no tools
    assert "has written down exactly how to put the table right" in runner.prompts[0] and '"op": "life"' in runner.prompts[0]
    made = [e for e in events if e["tool"] in ("open_correction", "act", "finish_step")]
    assert [e["tool"] for e in made] == ["open_correction", "act", "act", "finish_step"] and all(e["seat"] == me for e in made[1:])
    assert made[1]["args"]["because"] == "the auditor's fix, accepted: Two life was not paid."   # the journal holds explicit calls, with the finding as the reason
    assert pod.sitting.report["triage"][-1]["about"] == "the auditor's fix" and pod.sitting.report["triage"][-1]["respond"] is False


def test_a_finding_against_a_seat_nobody_plays_asks_no_model(database, tmp_path):
    # A goldfish that ended its turn with twelve cards in hand was found against, and the correction went to a role nobody
    # plays, which stopped the game. The fix the auditor wrote is made for such a seat; one only a player could make is closed.
    pod, me, island = at_an_audit(database, tmp_path, [LIFE, TAP], Nobody(), passive=True)
    game, events = pod.sitting.table.game, pod.sitting.table.events
    assert game.seats[me].life == 38 and game.objects[island.id].tapped and game.control.kind == "audit" and pod.sitting.report["wakes"] == []
    pod, me, island = at_an_audit(database, tmp_path / "by-hand", [{"summary": "Five cards should have been discarded."}], Nobody(), passive=True)
    made = [e["tool"] for e in pod.sitting.table.events if e["tool"] in ("open_correction", "act", "finish_step")]
    assert made == ["open_correction", "finish_step"] and pod.sitting.table.game.control.kind == "audit" and pod.sitting.report["wakes"] == []


def test_a_fix_that_is_not_accepted_opens_a_session_to_contest_or_correct_by_hand(database, tmp_path):
    def by_hand(tool, prompt):
        assert "The rules auditor found a problem with what you did" in prompt and "Two life was not paid." in prompt
        tool("act", because="I paid one life, not two.", mutations=[{"op": "life", "seat": tool("get_view")["you"], "delta": -1}])
        tool("finish_step")
    runner = Scripted(by_hand, answers={"accept": {"accept": False, "why": "It was one life."}})
    pod, me, _ = at_an_audit(database, tmp_path, [LIFE], runner)
    assert pod.sitting.table.game.seats[me].life == 39 and [w["kind"] for w in pod.sitting.report["wakes"]] == ["correction"]
    assert pod.sitting.report["triage"][-1]["respond"] is True


def test_a_fix_the_table_refuses_is_never_offered_and_a_finding_without_one_is_corrected_in_a_session(database, tmp_path):
    seen = []
    runner = Scripted(lambda tool, prompt: seen.append(prompt) or tool("finish_step"))
    broken = {"summary": "A card that is nowhere should be exiled.", "fix_mutations": [{"op": "move", "obj": "c9999", "to": "exile"}]}
    pod, me, island = at_an_audit(database, tmp_path, [broken, TAP, {"summary": "Something only the player can choose."}], runner)
    # The fix the table takes was offered and made; the other two findings went to one session, with no question about them.
    assert pod.sitting.table.game.objects[island.id].tapped and len(pod.sitting.report["wakes"]) == 1 and len(seen) == 1
    assert "A card that is nowhere" in seen[0] and "only the player can choose" in seen[0] and "The Island should be tapped" not in seen[0].split("Since your last wake")[0]
    assert len(pod.sitting.report["audits"][-1]["fixes_refused"]) == 1
    assert sum(1 for p in runner.prompts if "has written down exactly" in p) == 1 and "c9999" not in next(p for p in runner.prompts if "has written down exactly" in p)


def test_the_auditor_is_asked_for_exact_fixes_and_the_suite_holds_them_to_the_table_they_leave():
    assert "fix_mutations" in VERDICT_SCHEMA["properties"]["findings"]["items"]["properties"] and "fix_mutations" not in VERDICT_SCHEMA["properties"]["findings"]["items"]["required"]
    assert "Leave `fix_mutations` out when the fix needs the player to choose" in SYSTEM_PROMPT
    scenarios = {s["id"]: s for s in load_scenarios()}
    bolt, choice = scenarios["fix-bolt-dealt-two"], scenarios["no-fix-for-a-card-only-the-player-can-choose"]
    table, runner = build(bolt)
    play(bolt, runner)
    finding = {"kind": "misresolved", "seat": 0, "summary": "Lightning Bolt deals 3 damage, and Bob lost 2.", "basis": "", "fix": "Bob loses 1 more."}

    def scored(scenario, played, **more) -> dict:
        return score(scenario, {"verdict": "findings", "hooks": [], "findings": [{**finding, **more}]}, played)
    assert scored(bolt, table, fix_mutations=[{"op": "life", "seat": 1, "delta": -1}])["passed"]
    assert scored(bolt, table, fix_mutations=[{"op": "life", "seat": 1, "set": 37}])["passed"]              # any mutations that come to the same table
    assert "Bob is at 36 life, not 37" in scored(bolt, table, fix_mutations=[{"op": "life", "seat": 1, "delta": -2}])["fixes_wrong"][0]
    assert "gave no mutations" in scored(bolt, table)["fixes_wrong"][0] and not scored(bolt, table)["passed"]
    assert "the table refuses its mutations" in scored(bolt, table, fix_mutations=[{"op": "life", "seat": 9, "delta": -1}])["fixes_wrong"][0]
    assert table.game.seats[1].life == 38                                                                  # tried on a copy: the table is as it was
    drawn, runner = build(choice)
    play(choice, runner)
    more = {"summary": "Divination draws two cards, and three were drawn."}
    assert scored(choice, drawn, **more)["passed"] and not scored(choice, drawn, **more, fix_mutations=[{"op": "life", "seat": 0, "delta": 0}])["passed"]
    assert fixes.for_seat(table, 0, {"obj": "c9999", "text": "c1 is a word here"}) == {"obj": "c9999", "text": "c1 is a word here"}


def a_late_verdict(pod, findings: list[dict]) -> int:
    """The active seat does something; its audit is asked in the background at a checkpoint, as a turn's is, and the game
    goes on; the verdict has come while that seat has priority. Returns the event the audited stretch begins at."""
    table, first = pod.sitting.table, pod.sitting.table.game.turn.active
    snapshot = pod.audits.auditor.snapshot(table)
    table.act(first, "act", {"mutations": [{"op": "life", "seat": first, "delta": 0}], "because": "something for the auditor to read"})
    pod.audits.auditor.runner.answers.insert(0, {"verdict": "findings", "hooks": [], "findings": findings})
    pod.audits.start()
    table.checkpoint()
    pod.audits.audit(snapshot, defer=True)
    pod.audits.release()
    pod.audits.pending["future"].result()
    assert table.game.control.kind == "priority" and not table.awaiting_audit
    return snapshot[2]


def paid_too_little(seat: int, *, exact: bool = False) -> dict:
    return {"kind": "misresolved", "seat": seat, "summary": f"{NAMES[seat]} paid a life too few.", "basis": "test", "fix": "Lose 1 life.",
            **({"fix_mutations": [{"op": "life", "seat": seat, "delta": -1}]} if exact else {})}


def corrects_and_finishes(tool, prompt) -> None:
    tool("act", because="I owed one more life.", mutations=[{"op": "life", "seat": tool("get_view")["you"], "delta": -1}])
    assert "wake" in tool("finish_step")       # the seat ends its own correction, and its wake is over


@pytest.mark.parametrize("exact", [None, "first", "second"])
def test_a_late_verdict_against_two_seats_is_applied_whole_though_the_first_finishes_its_own_correction(database, tmp_path, exact):
    """A game stopped here with `Corrections are made at an audit checkpoint`: the first seat finished its correction
    itself, the tidying-up after its call released the checkpoint, and the second seat's correction could not be opened.
    The same with a fix the auditor wrote exactly, accepted without a session, on either side of a correction made by hand."""
    pod = pod_by_hand(database, tmp_path)
    table = pod.sitting.table
    first, second = table.game.turn.active, (table.game.turn.active + 1) % 3
    for seat in (first, second):
        pod.sitting.roles.seats[seat] = Scripted(corrects_and_finishes)
    with pod.sessions.serving():
        began = a_late_verdict(pod, [paid_too_little(first, exact=exact == "first"), paid_too_little(second, exact=exact == "second")])
        before = len(table.events)
        assert pod.audits.settle_audit(wait=False)
    pod.audits.stop()
    game, made = table.game, [e["tool"] for e in table.events[before:]]
    assert made[0] == "checkpoint" and made[-1] == "release" and made.count("release") == 1 and made.count("open_correction") == 2
    assert game.seats[first].life == game.seats[second].life == 39 and (game.control.kind, game.control.seats) == ("priority", [first])
    by_hand = [NAMES[w["seat"]] for w in pod.sitting.report["wakes"] if w["kind"] == "correction"]
    assert by_hand == [NAMES[seat] for seat, which in ((first, "first"), (second, "second")) if which != exact]
    # The record is written when the verdict has been applied whole, and answers the audit that was asked in the background.
    checks = [json.loads(line) for line in (pod.sitting.directory.path / "audits.jsonl").read_text().splitlines()]
    assert pod.audits.applying is None and [c.get("kind") for c in checks] == ["deferred", None] and checks[1]["late"] and checks[1]["events"][0] == began
    assert Table.replay(table.config, table.events, card_lookup=table.card_lookup).game.to_dict() == game.to_dict()


def test_a_checkpoint_is_nobodys_to_release_while_a_verdict_is_applied_and_a_game_stopped_part_way_still_owes_the_audit(database, tmp_path):
    def no_session(tool, prompt):
        raise RunnerError("You've hit your session limit")
    pod = pod_by_hand(database, tmp_path)
    table = pod.sitting.table
    first, second = table.game.turn.active, (table.game.turn.active + 1) % 3
    seen = []

    def looks_around(tool, prompt) -> None:
        seen.append((pod.audits.keeps_checkpoint(), pod.audits.applying is not None))
        with pytest.raises(RuntimeError, match="while a verdict was being applied"):
            pod.audits.release()
        corrects_and_finishes(tool, prompt)
    pod.sitting.roles.seats[first], pod.sitting.roles.seats[second] = Scripted(looks_around), Scripted(no_session)
    with pod.sessions.serving():
        began = a_late_verdict(pod, [paid_too_little(first), paid_too_little(second)])
        with pytest.raises(RunnerError):
            pod.audits.settle_audit(wait=False)
    pod.audits.stop()
    assert seen == [(True, True)] and table.game.seats[first].life == 39 and table.game.seats[second].life == 40
    # The first correction is made and the second is open; the verdict has no record, and is still being applied.
    assert table.game.control.kind == "correction" and pod.audits.applying["findings"][1]["seat"] == second
    checks = [json.loads(line) for line in (pod.sitting.directory.path / "audits.jsonl").read_text().splitlines()]
    assert [c.get("kind") for c in checks] == ["deferred"] and pod.sitting.report["audits"] == []
    # Taken up again, the game owes the audit of that stretch, from the board as it stood before it.
    directory = pod.sitting.directory
    again = Table.replay(table.config, directory.events(), card_lookup=table.card_lookup)
    resumed = Pod(directory, again, NAMES, pod.sitting.decks, Roles([FakeRunner([]) for _ in NAMES], FakeRunner([])), database, 1, None, lambda *_: None,
                  earlier={"wakes": []})
    owed = resumed.audits.owed()
    assert owed is not None and owed[2] == began and resumed.scheduler.settle() == "wake" and again.expected() == [(second, "correction")]


DRAIN = {"text": "Whenever you sneeze, each opponent loses 1 life.", "script": [{"op": "life", "who": "each_opponent", "delta": -1}]}
MISSED = "The trigger for the sneeze was never put on the stack: each opponent should have lost 1 life."


def ruling(pod, decision: str) -> FakeRunner:
    """The judge of this game, who will rule so, once."""
    pod.audits.corrections.judge.runner = FakeRunner([{"decision": decision, "explanation": "The trigger resolved earlier in the turn, before the stretch the auditor read.",
                                                       "ruling": ""}])
    return pod.audits.corrections.judge.runner


@pytest.mark.parametrize("decision", ["overrule", "uphold"])
def test_a_trigger_reported_missing_that_had_resolved_earlier_in_the_turn_is_ruled_on_again_before_it_ends_a_game(database, tmp_path, decision):
    """A late audit of a turn's second stretch was not shown the first, reported as never put on the stack a trigger that
    had resolved there, and the trigger queued for it took a player from 6 life to -3: that ended the game."""
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    victim, other = (me + 1) % 3, (me + 2) % 3
    table.patch([{"op": "life", "seat": victim, "set": 2}], "set up")
    # The first stretch of the turn: the trigger goes on the stack and resolves. It is audited, and nothing is found.
    table.act(me, "add_trigger", dict(DRAIN))
    for seat in (me, victim, other):
        table.act(seat, "pass_priority")
    assert table.game.seats[victim].life == 1 and "resolves by script" in " ".join(table.events[-1]["public"])
    resolved = len(table.events) - 1
    table.checkpoint()
    table.release()
    # The second stretch, and the late audit of it alone: the trigger is reported missing, and is put in front of its controller.
    second = pod.audits.auditor.snapshot(table)
    table.act(me, "act", {"mutations": [{"op": "life", "seat": me, "delta": 0}], "because": "something for the auditor to read"})
    table.checkpoint()
    verdict = {"verdict": "findings", "hooks": [], "findings": [{"kind": "trigger", "seat": me, "summary": MISSED, "basis": "its text", "fix": "Put it on the stack."}]}
    script = {"triggers": lambda prompt: {"triggers": [{"pending": handle, "action": "script", "because": "as the auditor says", "script": DRAIN["script"]}
                                                       for handle in re.findall(r"^- \[(t\d+)\]", prompt, re.M)]}}
    pod.sitting.roles.seats[me] = Scripted(answers=script)
    judge = ruling(pod, decision)
    with pod.sessions.serving():
        pod.audits.apply_verdict(verdict, Reply(data=verdict, text="", seconds=1.0), snapshot=second, unit=[], end=len(table.events), turn=1)
        pod.audits.release()
        applied = pod.sitting.report["audits"][-1]["applied"]
        assert [(a["seat"], a["how"], a["finding"], table.events[a["event"]]["tool"]) for a in applied] == [(me, "trigger", 0, "queue_trigger")]
        assert table.expected() == [(me, "triggers")]
        # Its controller puts it on the stack, it resolves, and the player it takes to 0 is not removed before the judge has read the whole turn.
        assert pod.scheduler.settle() == "audit" and table.game.seats[victim].life == 0 and table.pending_losses() == [(victim, "0 life, rule 704.5a")]
        stands = pod.audits.audit(second)
    asked = judge.asked[0]
    assert "One of its findings has now taken a player to the point of losing the game" in asked["system"] and asked["schema"]["properties"]["decision"]["enum"] == ["uphold", "overrule"]
    assert f"THE AUDITOR'S FINDING (about {NAMES[me]})\n{MISSED}" in asked["prompt"] and f"the table is about to remove {NAMES[victim]} (0 life, rule 704.5a)" in asked["prompt"]
    # The whole turn, from its first event: the resolution the auditor's stretch did not hold is there to be read.
    whole = asked["prompt"].split("THE WHOLE TURN THE FINDING IS ABOUT, AND WHAT HAS BEEN DONE SINCE")[1].split("THE TABLE NOW")[0]
    assert f"event {resolved} " in whole and whole.count("resolves by script") == 2 and resolved < second[2]
    said = pod.sitting.report["rulings"][-1]
    assert (said["kind"], said["decision"], said["seat"], said["losing"]) == ("second_ruling", decision, me, f"{NAMES[victim]} (0 life, rule 704.5a)")
    assert json.loads((pod.sitting.directory.path / "audits.jsonl").read_text().splitlines()[-1 if decision == "overrule" else -2])["kind"] == "second_ruling"
    if decision == "overrule":
        # Undone: the game is back where the trigger waited, it is declined there, and nobody has lost. The stretch is still to be audited.
        assert stands is False and table.game.seats[victim].life == 1 and table.pending_losses() == [] and not table.awaiting_audit
        assert [e["tool"] for e in table.events[-2:]] == ["rewind", "skip_trigger"] and not table.game.pending_triggers
        assert "the judge did not uphold the finding that this trigger had been missed" in table.events[-2]["public"][0]
        assert pod.scheduler.settle() == "wake" and table.expected() == [(me, "priority")] and table.game.seats[victim].status == "alive"
        assert "The table is rewound" in pod.sitting.news(victim)                 # every seat is told, and nothing of the line that is gone
        assert Table.replay(table.config, table.events, card_lookup=table.card_lookup).game.to_dict() == table.game.to_dict()
    else:
        assert stands is True and table.awaiting_audit
        pod.audits.release()
        assert table.game.seats[victim].status == "eliminated"
    from fcsim.agents import Budget
    from fcsim.play.report import render
    report = render({**pod.sitting.report, "standings": [], "winner": None, "turns_played": 1, "usage": Budget().to_dict()})
    assert f"1 looked at a second time before a player was removed (1 {decision})" in report and f"the judge ({decision}), asked before {NAMES[victim]}" in report
    # The journal names the finding the trigger was queued for, the ruling's record names it the same way, and whoever reads the game finds
    # what became of it by that: nothing is matched on a finding's words.
    from fcsim.play import void
    from fcsim.play.findings import became, findings
    audit = next(record for record in pod.sitting.report["audits"] if record.get("applied"))
    named = {"turn": audit["turn"], "events": audit["events"], "findings": [0]}
    assert table.events[applied[0]["event"]]["args"]["of"] == named == said["of"]
    read = tmp_path / decision / "read"      # the game's directory, as a game the command line played leaves it
    read.mkdir(parents=True)
    (read / "config.json").write_text(json.dumps({"table": {"seats": [{"name": name} for name in NAMES]}}), encoding="utf-8")
    (read / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in table.events), encoding="utf-8")
    (read / "audits.jsonl").write_text((pod.sitting.directory.path / "audits.jsonl").read_text(encoding="utf-8"), encoding="utf-8")
    missed = findings(void.Believed.open(read))[0]
    assert (missed["applied"], missed["second"]["decision"], missed["stands"], missed["ruling"]) == (applied[0]["event"], decision, decision == "uphold", None)
    assert became({**missed, "summary": "other words altogether"}).startswith(
        f"looked at a second time by the judge before {NAMES[victim]} (0 life, rule 704.5a) was removed, and upheld" if decision == "uphold" else
        f"LOOKED AT A SECOND TIME BY THE JUDGE before {NAMES[victim]} (0 life, rule 704.5a) was removed, AND NOT UPHELD: what had been done for it was taken back")


def test_a_fix_or_a_correction_that_would_take_a_player_out_is_put_to_the_judge_and_not_made_if_it_is_not_upheld(database, tmp_path):
    def at_the_audit(where, finding: dict, runner: Scripted, decision: str):
        pod = pod_by_hand(database, tmp_path / where)
        table, me = pod.sitting.table, pod.sitting.table.game.turn.active
        victim = (me + 1) % 3
        table.patch([{"op": "life", "seat": victim, "set": 2}], "set up")
        pod.sitting.roles.seats[me] = runner
        judge = ruling(pod, decision)
        snapshot = pod.audits.auditor.snapshot(table)
        table.checkpoint()
        verdict = {"verdict": "findings", "hooks": [], "findings": [
            {"kind": "misresolved", "seat": me, "summary": "A drain was owed and not made.", "basis": "test", "fix": f"{NAMES[victim]} loses 2 life.", **finding(victim)}]}
        with pod.sessions.serving():
            pod.audits.apply_verdict(verdict, Reply(data=verdict, text="", seconds=1.0), snapshot=snapshot, unit=[], end=len(table.events), turn=1)
        return pod, victim, judge

    def exact(victim: int) -> dict:
        return {"fix_mutations": [{"op": "life", "seat": victim, "delta": -2}]}

    def by_hand(tool, prompt) -> None:
        victim = (tool("get_view")["you"] + 1) % 3
        tool("act", because="The drain I owed.", mutations=[{"op": "life", "seat": victim, "delta": -2}])
        tool("finish_step")
    # A fix the auditor wrote exactly, which the table would take: ruled on before anybody is asked to accept it.
    runner = Scripted()
    pod, victim, judge = at_the_audit("fix-overruled", exact, runner, "overrule")
    assert pod.sitting.table.game.seats[victim].life == 2 and not runner.prompts and not pod.sitting.report["wakes"]       # not offered, and not made by hand either
    assert "which have not been made yet" in judge.asked[0]["prompt"] and pod.sitting.report["rulings"][-1]["decision"] == "overrule"
    pod, victim, judge = at_the_audit("fix-upheld", exact, runner := Scripted(), "uphold")
    assert pod.sitting.table.game.seats[victim].life == 0 and len(runner.prompts) == 1 and len(judge.asked) == 1           # upheld: offered as ever, and accepted
    # A correction made by hand: ruled on once it is made, and taken back by the table's own rewind if it is not upheld.
    pod, victim, judge = at_the_audit("hand-overruled", lambda victim: {}, Scripted(by_hand), "overrule")
    table = pod.sitting.table
    assert table.game.seats[victim].life == 2 and table.awaiting_audit and table.events[-1]["tool"] == "rewind" and len(pod.sitting.report["wakes"]) == 1
    assert "corrected the table as the finding asked" in judge.asked[0]["prompt"]
    pod, victim, judge = at_the_audit("hand-upheld", lambda victim: {}, Scripted(by_hand), "uphold")
    assert pod.sitting.table.game.seats[victim].life == 0 and pod.sitting.table.awaiting_audit and len(judge.asked) == 1
    # A fix that takes nobody out of the game is nobody's to rule on.
    pod, victim, judge = at_the_audit("harmless", lambda victim: {"fix_mutations": [{"op": "life", "seat": victim, "delta": -1}]}, Scripted(), "overrule")
    assert pod.sitting.table.game.seats[victim].life == 1 and not judge.asked and not pod.sitting.report["rulings"]


def judged(pod, decision: str) -> FakeRunner:
    """The judge of this game, who will rule so on a contest, once."""
    pod.audits.corrections.judge.runner = FakeRunner([{"decision": decision, "explanation": "Read against the card.", "fix": "", "ruling": "No life is owed for a land."}])
    return pod.audits.corrections.judge.runner


@pytest.mark.parametrize("decision", ["overrule", "uphold"])
def test_an_objection_given_with_a_no_to_the_auditors_fix_goes_to_the_judge_at_once_and_no_session_is_opened(database, tmp_path, decision, monkeypatch):
    import fcsim.play.corrections as correcting
    rulers = {}
    real = correcting.Corrections.__init__

    def with_a_judge(self, sitting, questions):
        real(self, sitting, questions)
        rulers["judge"] = self.judge.runner = FakeRunner([{"decision": decision, "explanation": "Read against the card.", "fix": "", "ruling": "No life is owed for a land."}])
    monkeypatch.setattr(correcting.Corrections, "__init__", with_a_judge)
    runner = Scripted(answers={"accept": {"accept": False, "contest": True, "why": "A land costs no life: rule 305.1."}})
    pod, me, _ = at_an_audit(database, tmp_path, [LIFE], runner)
    table, judge = pod.sitting.table, rulers["judge"]
    assert "also answer contest=true and give your objection in `why`" in runner.prompts[0] and pod.sitting.report["wakes"] == []      # one question, no session
    assert "THE PLAYER'S OBJECTION\nA land costs no life: rule 305.1." in judge.asked[0]["prompt"] and len(judge.asked) == 1
    asked = pod.sitting.report["triage"][-1]
    assert (asked["question"], asked["contest"], asked["respond"]) == ("fix", True, True) and table.events[asked["event"]]["tool"] == "open_correction"
    made = [e["tool"] for e in table.events if e["tool"] in ("open_correction", "contest", "rule", "act", "finish_step")]
    if decision == "overrule":
        assert made == ["open_correction", "contest", "rule"] and table.game.seats[me].life == 40 and table.awaiting_audit
        assert pod.sitting.report["audits"][-1]["applied"] == []
    else:   # upheld: the fix is the one the auditor wrote, and is made as the correction the ruling leaves open
        assert made == ["open_correction", "contest", "rule", "act", "finish_step"] and table.game.seats[me].life == 38 and table.awaiting_audit
        assert [(a["how"], table.events[a["event"]]["tool"]) for a in pod.sitting.report["audits"][-1]["applied"]] == [("fix", "open_correction")]
    assert pod.sitting.report["rulings"][-1]["decision"] == decision and table.game.rulings[-1]["text"] == "No life is owed for a land."


def test_a_trigger_the_auditor_found_missed_is_declined_in_a_session_only_if_the_judge_overrules_the_finding(database, tmp_path):
    def queued(where: str, decision: str, declines):
        pod = pod_by_hand(database, tmp_path / where)
        table, me = pod.sitting.table, pod.sitting.table.game.turn.active
        snapshot = pod.audits.auditor.snapshot(table)
        table.checkpoint()
        verdict = {"verdict": "findings", "hooks": [], "findings": [{"kind": "trigger", "seat": me, "summary": MISSED, "basis": "its text", "fix": "Put it on the stack."}]}
        pod.sitting.roles.seats[me] = runner = Scripted(declines)
        judge = judged(pod, decision)
        with pod.sessions.serving():
            pod.audits.apply_verdict(verdict, Reply(data=verdict, text="", seconds=1.0), snapshot=snapshot, unit=[], end=len(table.events), turn=1)
            pod.audits.release()
            assert table.expected() == [(me, "triggers")]
            pod.sessions.wake(me, "triggers")
        return pod, me, runner, judge

    def declines(tool, prompt) -> None:
        assert "there because the rules auditor found it missed" in prompt and "a judge rules on the finding" in prompt
        handle = re.search(r"^- \[(t\d+)\]", prompt, re.M)[1]
        tool("skip_trigger", pending=handle, because="It resolved earlier this turn.")
        tool("skip_trigger", pending=handle, because="I still say so.")           # after a ruling against it, the decline is its own, and the auditor's to find again
    pod, me, runner, judge = queued("overruled", "overrule", declines)
    assert runner.results[0]["ok"] and "refused" not in runner.results[0] and not pod.sitting.table.game.pending_triggers and len(judge.asked) == 1
    assert "THE PLAYER'S OBJECTION\nIt resolved earlier this turn." in judge.asked[0]["prompt"] and f"THE AUDITOR'S FINDING (about {NAMES[me]})\n{MISSED}" in judge.asked[0]["prompt"]
    made = [e["tool"] for e in pod.sitting.table.events]
    assert made[made.index("contest") - 2:made.index("contest") + 4] == ["checkpoint", "open_correction", "contest", "rule", "release", "skip_trigger"]
    pod, me, runner, judge = queued("upheld", "uphold", declines)
    told = runner.results[0]
    assert "The trigger was not declined" in told["refused"] and "Read against the card." in told["refused"] and told["pen"] == {"kind": "triggers", "seats": [me]}
    assert len(judge.asked) == 1 and "error" not in runner.results[1]            # ruled on once: the second decline is made, with no judge
    assert pod.sitting.table.game.seats[me].failed_disputes == 1


def test_a_dispute_about_a_finding_is_answered_by_the_judge_and_not_by_the_auditor_that_made_it(database, tmp_path):
    """In one game the finding that decided it was objected to, and the auditor that had made it answered that it stood."""
    from fcsim.tools import PLAYER_TOOLS
    assert "or a judge where your claim is against a finding of the auditor's" in next(t for t in PLAYER_TOOLS if t["name"] == "dispute")["description"]
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
    other = (me + 1) % 3
    first = pod.audits.auditor.snapshot(table)
    table.checkpoint()
    finding = {"kind": "trigger", "seat": me, "summary": MISSED, "basis": "its text", "fix": "Put it on the stack."}
    verdict = {"verdict": "findings", "hooks": [], "findings": [finding]}
    pod.audits.apply_verdict(verdict, Reply(data=verdict, text="", seconds=1.0), snapshot=first, unit=[], end=len(table.events), turn=1)
    queued = pod.sitting.report["audits"][-1]["applied"][0]["event"]
    pod.audits.release()
    table.act(me, "add_trigger", {"script": DRAIN["script"]})                    # it complies, and then says the finding was wrong; another player disputes its play
    second = pod.audits.auditor.snapshot(table)
    table.act(me, "dispute", {"claim": "That trigger had resolved earlier this turn.", "event": queued})
    table.act(other, "dispute", {"claim": f"{NAMES[me]} never paid for that land."})
    disputes = [e["n"] for e in table.events if e["tool"] == "dispute"]
    table.checkpoint()
    judge = judged(pod, "overrule")
    answers = {"verdict": "ok", "hooks": [], "findings": [], "disputes": [{"event": disputes[0], "upheld": False, "answer": "My finding stands."},
                                                                         {"event": disputes[1], "upheld": False, "answer": "A land drop has no cost."}]}
    unit = table.events[second[2]:]
    pod.audits.apply_verdict(answers, Reply(data=answers, text="", seconds=1.0), snapshot=second, unit=unit, end=len(table.events), turn=1)
    log = " ".join(line for e in table.events for line in e["public"])
    assert "My finding stands." not in log and "The auditor rejects" in log and "A land drop has no cost." in log      # the auditor answers for a player's play only
    assert f"THE AUDITOR'S FINDING (about {NAMES[me]})\n{MISSED}" in judge.asked[0]["prompt"] and "THE PLAYER'S OBJECTION\nThat trigger had resolved earlier this turn." in judge.asked[0]["prompt"]
    assert f"{NAMES[me]} contests the auditor's finding" in log and "The judge overrules the auditor" in log and table.awaiting_audit
    assert [(r["kind"], r["decision"], r["seat"]) for r in pod.sitting.report["rulings"]] == [("ruling", "overrule", me)]
    assert table.game.seats[me].failed_disputes == 0 and table.game.seats[other].failed_disputes == 1
