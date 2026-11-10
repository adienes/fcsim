"""A finding whose fix the auditor wrote as mutations: tried on a copy, offered as one question, made on a yes."""

from __future__ import annotations

from test_briefing import _place
from test_hooks import database, pod_by_hand  # noqa: F401 - `database` is the fixture
from test_plan import Scripted

from fcsim.agents import Reply
from fcsim.audit import SYSTEM_PROMPT, VERDICT_SCHEMA, build, fixes, load_scenarios, play, score


def at_an_audit(database, tmp_path, findings: list[dict], runner: Scripted):  # noqa: F811
    """A driver stopped at a checkpoint, the verdict with these findings against the active seat put into effect."""
    pod = pod_by_hand(database, tmp_path)
    table, me = pod.sitting.table, pod.sitting.table.game.turn.active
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


def test_an_exact_fix_is_one_question_and_the_table_makes_it_as_the_seats_own_correction(database, tmp_path):  # noqa: F811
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


def test_a_fix_that_is_not_accepted_opens_a_session_to_contest_or_correct_by_hand(database, tmp_path):  # noqa: F811
    def by_hand(tool, prompt):
        assert "The rules auditor found a problem with what you did" in prompt and "Two life was not paid." in prompt
        tool("act", because="I paid one life, not two.", mutations=[{"op": "life", "seat": tool("get_view")["you"], "delta": -1}])
        tool("finish_step")
    runner = Scripted(by_hand, answers={"accept": {"accept": False, "why": "It was one life."}})
    pod, me, _ = at_an_audit(database, tmp_path, [LIFE], runner)
    assert pod.sitting.table.game.seats[me].life == 39 and [w["kind"] for w in pod.sitting.report["wakes"]] == ["correction"]
    assert pod.sitting.report["triage"][-1]["respond"] is True


def test_a_fix_the_table_refuses_is_never_offered_and_a_finding_without_one_is_corrected_in_a_session(database, tmp_path):  # noqa: F811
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
