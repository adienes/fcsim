"""What follows from an audit's findings: triggers put in front of their controllers, fixes offered, corrections made,
and the judge wherever a finding is objected to or would take a player out of the game.

A finding is the auditor's word, and the auditor raises false alarms. Three things keep one from damaging a game.

A fix is tried on a copy of the table before anybody is asked to accept it.

Whoever objects to a finding is heard by the judge, never by the auditor that made it, and by one path, the table's own
contest (`contest`): the seat woken to correct the table that calls `contest`; the seat that answers the question about
a fix with an objection; the seat that declines a trigger a finding put in front of it; and any seat whose `dispute`
is about a finding and not about another player's play. In one game a pilot declined a trigger its card did not have at
that level, the auditor reported it missed, and the pilot, asked again, put it on the stack: there was nobody to object
to. In that game and others the auditor answered objections to its own findings, and upheld them.

And a finding nobody objected to is put to the judge all the same before a player is removed because of it
(`second_ruling`), with the whole of the turn it is about and not only the stretch the auditor read. In one game a late
audit of a turn's second stretch reported as never put on the stack a trigger that had resolved in the first; the
trigger queued for it took a player from 6 life to -3, and that ended the game. Where the judge does not uphold such a
finding, what was done for it is undone: a fix is not made, and anything already played is taken back by the table's
own `rewind`, which leaves the abandoned line in the journal for nobody to count.

Each audit's record says what was done for which of its findings, under `applied`: {"finding": its index among the
verdict's findings, "seat", "how": "trigger" | "fix" | "correction", "event": the number of the `queue_trigger` or
`open_correction` event that did it, "pending": a queued trigger's id}. The journal says the same from its side: each
such event names the findings it is for (`of`), and so does every ruling's record.
"""

from __future__ import annotations

import json
import re

from ..audit import SERIOUS, Judge, fixes
from ..table.model import TableError
from .questions import Questions
from .sitting import Sitting

# What a dispute says when it is about the auditor and not about a player: it then goes to the judge.
_OF_A_FINDING = re.compile(r"\b(?:auditor|audit|finding|judge)\b", re.I)


class Corrections:
    def __init__(self, sitting: Sitting, questions: Questions) -> None:
        self.sitting, self.questions = sitting, questions
        self.judge = Judge(sitting.roles.of("judge"), sitting.database, rules=sitting.rules, context=sitting.context)
        self.sessions = None    # set by the driver: a correction that is contested, or has no exact fix, is made in a session
        self.rewound = False    # a finding was undone by a rewind: whoever keeps a record of the abandoned line forgets it
        self.final: set[int] = set()  # the queued triggers the judge has ruled on: declined again, they are not ruled on again
        questions.corrections = self  # a trigger a finding queued is asked about, and declined, by other rules than any other

    # ---- a verdict's findings, put into effect -----------------------------------------------------------------------

    def put_right(self, verdict: dict, record: dict, *, since: int, unit: list[dict]) -> None:
        """A verdict's findings, put into effect at the checkpoint the table is stopped at: each missed trigger in front
        of its controller, and each other serious finding corrected by the seat it is against. `since` is where the
        audited stretch began and `unit` its events; `record` is the audit's, and is added to as it goes."""
        table, at_fault, actors = self.sitting.table, {}, [e["seat"] for e in unit if e["seat"] is not None]
        applied = record.setdefault("applied", [])
        for index, finding in enumerate(verdict.get("findings", [])):
            seat = finding.get("seat")
            seat = seat if isinstance(seat, int) and 0 <= seat < self.sitting.count and table.game.seats[seat].status == "alive" else None
            if finding["kind"] == "trigger" and seat is not None:
                table.queue_trigger(seat, finding["summary"], of=of(record, [index]))
                applied.append({"finding": index, "seat": seat, "how": "trigger", "event": len(table.events) - 1, "pending": table.game.pending_triggers[-1]["id"]})
            elif finding["kind"] in SERIOUS and finding["kind"] != "trigger":
                seat = seat if seat is not None else (actors[-1] if actors else None)
                if seat is not None:
                    at_fault.setdefault(seat, []).append((said(finding), {**finding, "index": index}))
        if table.game.control.kind != "audit":
            return  # the game is over: nothing can be put right, and the findings stand in the record
        judged = self.disputed_findings(unit, since)
        for answer in verdict.get("disputes") or []:
            raised = table.events[answer["event"]] if 0 <= answer.get("event", -1) < len(table.events) else None
            if raised is not None and raised["tool"] == "dispute" and raised["n"] not in judged:
                table.answer_dispute(raised["seat"], answer["upheld"], answer["answer"])
        for seat, problems in at_fault.items():
            self.correct_seat(seat, problems, record, since=since)

    def correct_seat(self, seat: int, problems: list[tuple[str, dict]], record: dict, *, since: int) -> None:
        """The findings against one seat. One whose fix the auditor wrote as mutations the table accepts is put to the seat
        as one question, and made for it on a yes: thirteen corrections in one game were thirteen sessions, most of them
        to type in what the auditor had already said exactly. An objection given with a no goes to the judge at once. Only
        what is left opens a session. A fix that would take a player out of the game is put to the judge before it is
        offered, and dropped if it is not upheld; a correction made by hand that does so is ruled on once it is made, and
        taken back if it is not."""
        table, turn = self.sitting.table, record["turn"]
        standing = set(table.pending_losses())
        given = [finding.get("fix_mutations") or None for _, finding in problems]
        refused = fixes.dry_run(table, seat, [fix for fix in given if fix])[1] if any(given) else []
        why = iter(refused)
        exact = [(text, finding) for (text, finding), fix in zip(problems, given, strict=True) if fix and next(why) is None]
        if any(refused):
            record["fixes_refused"] = [r for r in refused if r]  # why a fix the auditor wrote was not offered
        written = [finding["fix_mutations"] for _, finding in exact]
        fatal = sorted(set(fixes.dry_run(table, seat, written)[0].pending_losses()) - standing) if exact else []

        def named(findings: list[tuple[str, dict]]) -> dict:
            return of(record, [finding["index"] for _, finding in findings])
        if fatal and not self.second_ruling(" | ".join(text for text, _ in exact), seat, turn,
                                            f"The auditor wrote its fix as changes to the table, which have not been made yet: {json.dumps(written, ensure_ascii=False)}.", fatal,
                                            of=named(exact)):
            problems, exact = [problem for problem in problems if problem not in exact], []  # not upheld: neither offered nor corrected by hand

        def done(how: str, event: int, findings: list[dict]) -> None:
            record["applied"] += [{"finding": finding["index"], "seat": seat, "how": how, "event": event} for finding in findings]
        by_hand, opened = [problem for problem in problems if problem not in exact], len(table.events)
        accepted, objection = self.questions.offer_fix(seat, exact, named(exact)) if exact else (False, "")
        if accepted:
            done("fix", opened, [finding for _, finding in exact])
        elif exact and objection:
            # The finding itself is objected to: the judge rules before anybody is woken. Upheld, the fix is the one the auditor wrote.
            decision = self.contest(seat, " | ".join(text for text, _ in exact), objection, since, of=named(exact))
            if decision in ("uphold", None):
                made = decision == "uphold" and self.questions.make_fix(seat, exact)
                done("fix" if made else "correction", opened, [finding for _, finding in exact])
            elif decision == "amend":
                done("correction", opened, [finding for _, finding in exact])
        elif exact:
            by_hand = list(problems)
        if table.game.control.kind == "correction":
            self.correct(seat, since)  # a fix the table then refused, a contest the seat may no longer raise, the judge's own fix: made by hand
        if by_hand and table.game.control.kind == "audit":
            opened, rulings = len(table.events), len(self.sitting.report["rulings"])
            table.open_correction(seat, " | ".join(text for text, _ in by_hand), of=named(by_hand))
            done("correction", opened, [finding for _, finding in by_hand])
            self.correct(seat, since)
            fatal = sorted(set(table.pending_losses()) - standing)
            if fatal and len(self.sitting.report["rulings"]) == rulings and table.game.control.kind == "audit" \
                    and not self.second_ruling(" | ".join(text for text, _ in by_hand), seat, turn, f"{self.sitting.names[seat]} corrected the table as the finding asked.", fatal,
                                               of=named(by_hand)):
                self.undo(opened - 1, "the judge did not uphold the finding this correction was made for")

    def correct(self, seat: int, since: int) -> None:
        """A correction is open for this seat: it is woken to make it or to contest it, and a contest is ruled on. A seat
        nobody plays (a goldfish) has nobody to make it: the correction is closed unmade, and the journal says so."""
        table = self.sitting.table
        if seat in self.sitting.passive:
            table.act(seat, "finish_step")
            return
        self.sessions.wake(seat, "correction")
        if table.game.control.kind == "dispute":
            self.adjudicate(since)
            if table.game.control.kind == "correction":
                self.sessions.wake(seat, "correction")  # the judge agreed there was a problem: no appeal this time
        if table.game.control.kind == "correction":
            table.act(seat, "finish_step")

    # ---- an objection to a finding: the judge, by the table's own contest ---------------------------------------------

    def contest(self, seat: int, finding: str, objection: str, since: int, *, of: dict | None = None) -> str | None:
        """A seat's objection to a finding, put to the judge as the table's own contest, wherever it was raised. The table
        is at an audit checkpoint, or is stopped at one for this and goes on from it afterwards. `of` names the finding
        (`of`), for the journal and for the ruling's record. Returns the decision:
        "overrule", and nothing is to be corrected; "uphold" or "amend", and a correction with no appeal is open for the
        seat, for whoever called to see made; or None where the seat may contest no more, and a correction it may not
        contest is open. The ruling is journalled, binds the auditor for the rest of the game, and is in the report."""
        table = self.sitting.table
        table.open_correction(seat, finding, of=of)
        if "error" in table.act(seat, "contest", {"reason": objection}):
            return None  # three of its contests have failed: the finding stands, to be corrected
        self.adjudicate(since)
        return self.sitting.report["rulings"][-1]["decision"]

    def adjudicate(self, since: int) -> None:
        """A player has contested a finding. In the first real game nobody could, and two players gave
        up a card each to a false alarm about the free mulligan. The judge is given the turn the stretch is of from its
        first event, as it is for a second ruling: what an audit of a later stretch calls missing may be in the earlier one."""
        table = self.sitting.table
        detail = dict(table.game.control.detail)
        self.sitting.echo(f"         {self.sitting.names[detail['seat']]} contests the finding; the judge is ruling ...")
        decision, reply = self.judge.rule(table, self.turn_began(table.events[since]["turn"]) if since < len(table.events) else since)
        table.rule(decision["decision"], decision["explanation"], ruling=decision.get("ruling", ""), fix=decision.get("fix", ""))
        self.ruled({"kind": "ruling", "turn": table.game.turn.number, "seat": detail["seat"], "finding": detail["finding"],
                    "objection": detail["objection"], **decision, "seconds": round(reply.seconds, 1), **({"of": detail["of"]} if detail.get("of") else {})})

    def ruled(self, record: dict) -> None:
        self.sitting.report["rulings"].append(record)
        self.sitting.directory.append("audits.jsonl", record)
        self.sitting.echo(f"         the judge: {record['decision']}. {record['explanation']}")

    def queued(self) -> dict[int, tuple[dict, dict]]:
        """The triggers that findings have put in front of their controllers, by the waiting trigger's id: (the audit's
        record, what it says was done). Read from the report, so that a game taken up again knows them too."""
        return {done["pending"]: (audit, done) for audit in self.sitting.report["audits"] for done in audit.get("applied", []) if done["how"] == "trigger"}

    def found(self, pending: int) -> str | None:
        """The finding that put this waiting trigger in front of its controller, as a seat and the judge are given it;
        None for a trigger that is waiting for any other reason."""
        audit, done = self.queued().get(pending, (None, None))
        return said(audit["findings"][done["finding"]]) if done is not None else None

    def declined(self, seat: int, pending: int, because: str) -> str | None:
        """A seat declines a waiting trigger. One that a finding put in front of it is not declined before the judge has
        ruled on the finding, with the seat's reason as its objection. Returns None where the decline is the seat's own
        to make (any other trigger; one the judge has ruled on; a seat that may contest no more), "overrule" where the
        judge has ruled that it need not go on the stack, and otherwise the judge's decision, which is final: the trigger
        still waits, and its controller puts it on the stack."""
        table = self.sitting.table
        audit, done = self.queued().get(pending, (None, None))
        if done is None or pending in self.final or done["seat"] != seat:
            return None
        self.final.add(pending)
        try:
            table.checkpoint()  # whoever holds the pen holds it again when the table is released
        except TableError:
            return None
        decision = self.contest(seat, said(audit["findings"][done["finding"]]), because, audit["events"][0], of=of(audit, [done["finding"]]))
        if table.game.control.kind == "correction":
            table.act(seat, "finish_step")  # what the ruling asks for is the trigger itself, which waits
        table.release()
        return decision

    def disputed_findings(self, unit: list[dict], since: int) -> set[int]:
        """The disputes of a stretch that are about a finding and not about a player's play, each put to the judge with
        the finding it is about: the numbers of their events, which the auditor's own answers are then not taken for.
        A dispute is about a finding when it names an event by which one was put into effect or the event one is about,
        or speaks of the auditor, and a finding against or for its author can be found for it."""
        table, judged = self.sitting.table, set()
        audits = self.sitting.report["audits"]
        for raised in [event for event in unit if event["tool"] == "dispute"]:
            about, claim = raised["args"].get("event"), str(raised["args"].get("claim", ""))
            named = [(audit, done["finding"]) for audit in audits for done in audit.get("applied", []) if about is not None and done["event"] == about] \
                + [(audit, index) for audit in audits for index, finding in enumerate(audit.get("findings", [])) if about is not None and finding.get("event") == about]
            spoken = [(audit, index) for audit in audits[-2:] for index, finding in enumerate(audit.get("findings", [])) if finding.get("seat") == raised["seat"]] \
                if _OF_A_FINDING.search(claim) else []
            audit, index = next(iter(named or spoken[::-1]), (None, None))
            if audit is None or table.game.seats[raised["seat"]].status != "alive":
                continue
            judged.add(raised["n"])
            self.contest(raised["seat"], f"{said(audit['findings'][index])} (disputed by {self.sitting.names[raised['seat']]} at event {raised['n']})", claim, since,
                         of=of(audit, [index]))
            if table.game.control.kind == "correction":
                table.act(raised["seat"], "finish_step")  # ruled on: what the finding asked for has been done, or is its own seat's to do
        return judged

    # ---- a finding that would take a player out of the game -----------------------------------------------------------

    def before_a_loss(self, unit: list[dict], losing: list[tuple[int, str]]) -> bool:
        """The table is stopped at a checkpoint at which it will remove a player. If a trigger that an audit's finding put
        in front of its controller went on the stack in the stretch that led here, the finding is ruled on first; one that
        is not upheld is undone, by taking the game back to before the trigger went on the stack and declining it there.
        Returns whether anything was undone: the loss is then no longer pending, and the checkpoint is gone with it."""
        table, queued = self.sitting.table, self.queued()
        for event in unit:
            audit, found = queued.get(event["args"].get("pending") if event["tool"] == "add_trigger" else None, (None, None))
            if found is None or event["seat"] != found["seat"] or found["pending"] in self.final:
                continue  # none of a finding's; or one the judge has ruled on already
            done = (f"The table put the trigger in front of {self.sitting.names[found['seat']]}, who put it on the stack at event {event['n']}; "
                    "what it did when it resolved is in the record.")
            if not self.second_ruling(said(audit["findings"][found["finding"]]), found["seat"], audit["turn"], done, losing, of=of(audit, [found["finding"]])):
                waiting = table.handles[found["seat"]].of("t", found["pending"])
                self.undo(event["n"] - 1, "the judge did not uphold the finding that this trigger had been missed")
                table.act(found["seat"], "skip_trigger", {"pending": waiting, "because": "the judge did not uphold the finding that it had been missed"})
                return True
        return False

    def second_ruling(self, finding: str, seat: int, turn: int, done: str, losing: list[tuple[int, str]], *, of: dict) -> bool:
        """Put a finding nobody contested to the judge, because what was or would be done for it takes a player out of
        the game: with the whole of the turn it is about, from its first event, and everything since. Returns whether
        the judge upheld it; either way the report says what was ruled, and of which finding (`of`)."""
        table, names = self.sitting.table, self.sitting.names
        out = "; ".join(f"{names[loser]} ({reason})" for loser, reason in losing)
        self.sitting.echo(f"         a finding would take {out} out of the game; the judge looks at it a second time ...")
        decision, reply = self.judge.review(table, finding, seat, self.turn_began(turn), f"{done} As it stands, the table is about to remove {out} from the game.")
        self.ruled({"kind": "second_ruling", "turn": table.game.turn.number, "seat": seat, "finding": finding, "losing": out, **decision,
                    "seconds": round(reply.seconds, 1), "of": of})
        return decision["decision"] == "uphold"

    def turn_began(self, turn: int) -> int:
        """The first event of a table turn, which is where a judge's reading of it begins."""
        return next((event["n"] for event in self.sitting.table.events if event["turn"] == turn), 0)

    def undo(self, to_event: int, because: str) -> None:
        """Take the game back to just after an event (`Table.rewind`). Every seat's news begins again at the rewind, which
        says why: what was played in the abandoned line happened to nobody."""
        table = self.sitting.table
        table.rewind(to_event, because)
        self.sitting.seen = [len(table.events) - 1] * self.sitting.count
        self.rewound = True
        self.sitting.echo(f"         the table is rewound to just after event {to_event}: {because}")


def of(audit: dict, findings: list[int]) -> dict:
    """Findings of an audit, as the table is told what is done for them (`Table.queue_trigger`, `open_correction`) and as
    a ruling's record names them: the audit by its table turn and the stretch of events it read, the findings by their
    places in its verdict. The reports find a finding's fate by this (`play.findings`)."""
    return {"turn": audit["turn"], "events": list(audit["events"]), "findings": sorted(findings)}


def said(finding: dict) -> str:
    """A finding as a seat and the judge are given it: what is wrong, on what basis, and what should happen."""
    return f"{finding['summary']} Basis: {finding['basis']} What should happen: {finding['fix']}"
