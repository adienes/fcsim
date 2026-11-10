"""What follows from an audit's findings: triggers put in front of their controllers, fixes offered, corrections made or
contested, and a second ruling on whatever would take a player out of the game.

A finding is the auditor's word, and the auditor raises false alarms. Three things keep one from damaging a game: a fix
is tried on a copy of the table before anybody is asked to accept it; the seat a finding is against may contest it, and
the judge then rules; and a finding nobody contested is put to the judge all the same before a player is removed
because of it, with the whole of the turn it is about and not only the stretch the auditor read. In one game a late
audit of a turn's second stretch reported as never put on the stack a trigger that had resolved in the first; the
trigger queued for it took a player from 6 life to -3, and that ended the game. Where the judge does not uphold such a
finding, what was done for it is undone: a fix is not made, and anything already played is taken back by the table's
own `rewind`, which leaves the abandoned line in the journal for nobody to count.
"""

from __future__ import annotations

import json

from ..audit import SERIOUS, Judge, fixes
from .questions import Questions
from .sitting import Sitting


class Corrections:
    def __init__(self, sitting: Sitting, questions: Questions) -> None:
        self.sitting, self.questions = sitting, questions
        self.judge = Judge(sitting.roles.of("judge"), sitting.database, rules=sitting.rules, context=sitting.context)
        self.sessions = None    # set by the driver: a correction that is contested, or has no exact fix, is made in a session
        self.rewound = False    # a finding was undone by a rewind: whoever keeps a record of the abandoned line forgets it

    def put_right(self, verdict: dict, record: dict, *, since: int, turn: int, actors: list[int]) -> None:
        """A verdict's findings, put into effect at the checkpoint the table is stopped at: each missed trigger in front
        of its controller, and each other serious finding corrected by the seat it is against. `since` is where the
        audited stretch began and `turn` the turn it is of; `record` is added to as it goes."""
        table, at_fault = self.sitting.table, {}
        for finding in verdict.get("findings", []):
            seat = finding.get("seat")
            seat = seat if isinstance(seat, int) and 0 <= seat < self.sitting.count and table.game.seats[seat].status == "alive" else None
            if finding["kind"] == "trigger" and seat is not None:
                table.queue_trigger(seat, finding["summary"])
                # Remembered with the record, so that a game taken up again knows it too: `before_a_loss` asks for it by this id.
                record.setdefault("queued", []).append({"pending": table.game.pending_triggers[-1]["id"], "seat": seat, "finding": _said(finding)})
            elif finding["kind"] in SERIOUS and finding["kind"] != "trigger":
                seat = seat if seat is not None else (actors[-1] if actors else None)
                if seat is not None:
                    at_fault.setdefault(seat, []).append((_said(finding), finding))
        if table.game.control.kind != "audit":
            return  # the game is over: nothing can be put right, and the findings stand in the record
        for answer in verdict.get("disputes") or []:
            raised = table.events[answer["event"]] if 0 <= answer.get("event", -1) < len(table.events) else None
            if raised is not None and raised["tool"] == "dispute":
                table.answer_dispute(raised["seat"], answer["upheld"], answer["answer"])
        for seat, problems in at_fault.items():
            self.correct_seat(seat, problems, record, since=since, turn=turn)

    def correct_seat(self, seat: int, problems: list[tuple[str, dict]], record: dict, *, since: int, turn: int) -> None:
        """The findings against one seat. One whose fix the auditor wrote as mutations the table accepts is put to the seat
        as one question, and made for it on a yes: thirteen corrections in one game were thirteen sessions, most of them
        to type in what the auditor had already said exactly. Only what is contested, or has no such fix, opens a session.
        A fix that would take a player out of the game is put to the judge first, and dropped if it is not upheld; a
        correction made by hand that does so is ruled on once it is made, and taken back if it is not."""
        table = self.sitting.table
        standing = set(table.pending_losses())
        given = [finding.get("fix_mutations") or None for _, finding in problems]
        refused = fixes.dry_run(table, seat, [fix for fix in given if fix])[1] if any(given) else []
        why = iter(refused)
        exact = [(text, finding) for (text, finding), fix in zip(problems, given, strict=True) if fix and next(why) is None]
        if any(refused):
            record["fixes_refused"] = [r for r in refused if r]  # why a fix the auditor wrote was not offered
        written = [finding["fix_mutations"] for _, finding in exact]
        fatal = sorted(set(fixes.dry_run(table, seat, written)[0].pending_losses()) - standing) if exact else []
        if fatal and not self.second_ruling(" | ".join(text for text, _ in exact), seat, turn,
                                            f"The auditor wrote its fix as changes to the table, which have not been made yet: {json.dumps(written, ensure_ascii=False)}.", fatal):
            problems, exact = [problem for problem in problems if problem not in exact], []  # not upheld: neither offered nor corrected by hand
        by_hand = [text for text, finding in problems if (text, finding) not in exact]
        if exact and not self.questions.offer_fix(seat, exact):
            by_hand = [text for text, _ in problems]
        if table.game.control.kind == "correction":
            self.correct(seat, since)  # an accepted fix the table then refused: what is left of it is made by hand
            by_hand = [text for text, finding in problems if (text, finding) not in exact]
        if by_hand and table.game.control.kind == "audit":
            opened, rulings = len(table.events), len(self.sitting.report["rulings"])
            table.open_correction(seat, " | ".join(by_hand))
            self.correct(seat, since)
            fatal = sorted(set(table.pending_losses()) - standing)
            if fatal and len(self.sitting.report["rulings"]) == rulings and table.game.control.kind == "audit" \
                    and not self.second_ruling(" | ".join(by_hand), seat, turn, f"{self.sitting.names[seat]} corrected the table as the finding asked.", fatal):
                self.undo(opened - 1, "the judge did not uphold the finding this correction was made for")

    def correct(self, seat: int, since: int) -> None:
        """A correction is open for this seat: it is woken to make it or to contest it, and a contest is ruled on."""
        table = self.sitting.table
        self.sessions.wake(seat, "correction")
        if table.game.control.kind == "dispute":
            self.adjudicate(since)
            if table.game.control.kind == "correction":
                self.sessions.wake(seat, "correction")  # the judge agreed there was a problem: no appeal this time
        if table.game.control.kind == "correction":
            table.act(seat, "finish_step")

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
                    "objection": detail["objection"], **decision, "seconds": round(reply.seconds, 1)})

    def ruled(self, record: dict) -> None:
        self.sitting.report["rulings"].append(record)
        self.sitting.directory.append("audits.jsonl", record)
        self.sitting.echo(f"         the judge: {record['decision']}. {record['explanation']}")

    def before_a_loss(self, unit: list[dict], losing: list[tuple[int, str]]) -> bool:
        """The table is stopped at a checkpoint at which it will remove a player. If a trigger that an audit's finding put
        in front of its controller went on the stack in the stretch that led here, the finding is ruled on first; one that
        is not upheld is undone, by taking the game back to before the trigger went on the stack and declining it there.
        Returns whether anything was undone: the loss is then no longer pending, and the checkpoint is gone with it."""
        table = self.sitting.table
        queued = {q["pending"]: (audit, q) for audit in self.sitting.report["audits"] for q in audit.get("queued", [])}
        for event in unit:
            audit, found = queued.get(event["args"].get("pending") if event["tool"] == "add_trigger" else None, (None, None))
            if found is None or event["seat"] != found["seat"]:
                continue
            done = (f"The table put the trigger in front of {self.sitting.names[found['seat']]}, who put it on the stack at event {event['n']}; "
                    "what it did when it resolved is in the record.")
            if not self.second_ruling(found["finding"], found["seat"], audit["turn"], done, losing):
                waiting = table.handles[found["seat"]].of("t", found["pending"])
                self.undo(event["n"] - 1, "the judge did not uphold the finding that this trigger had been missed")
                table.act(found["seat"], "skip_trigger", {"pending": waiting, "because": "the judge did not uphold the finding that it had been missed"})
                return True
        return False

    def second_ruling(self, finding: str, seat: int, turn: int, done: str, losing: list[tuple[int, str]]) -> bool:
        """Put a finding nobody contested to the judge, because what was or would be done for it takes a player out of
        the game: with the whole of the turn it is about, from its first event, and everything since. Returns whether
        the judge upheld it; either way the report says what was ruled."""
        table, names = self.sitting.table, self.sitting.names
        out = "; ".join(f"{names[loser]} ({reason})" for loser, reason in losing)
        self.sitting.echo(f"         a finding would take {out} out of the game; the judge looks at it a second time ...")
        decision, reply = self.judge.review(table, finding, seat, self.turn_began(turn), f"{done} As it stands, the table is about to remove {out} from the game.")
        self.ruled({"kind": "second_ruling", "turn": table.game.turn.number, "seat": seat, "finding": finding, "losing": out, **decision,
                    "seconds": round(reply.seconds, 1)})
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


def _said(finding: dict) -> str:
    """A finding as a seat and the judge are given it: what is wrong, on what basis, and what should happen."""
    return f"{finding['summary']} Basis: {finding['basis']} What should happen: {finding['fix']}"
