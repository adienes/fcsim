"""The audits of a game and what follows from them: hooks, numbers, missed triggers, corrections, disputes.

An audit is asked for a stretch of play, at once or while the next turn is played, and its verdict is put into effect
here: the hooks it wrote go to the table and to the hook library, a missed trigger is put in front of its controller, a
finding with an exact fix is put to the seat as one question, and any other opens a correction, which the seat makes or
contests before the judge. The hook library is kept here because audits are what write it.
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..audit import SERIOUS, Auditor, Judge, fixes
from ..table import Table
from .hooklib import (
    HookLibrary, _absolute, _hook_key, _library_key, _names_a_player, _needs_nothing_written, _own_trigger, _printed, _relative, _script_trusted,
)
from .questions import Questions
from .sitting import Sitting


class AuditFlow:
    def __init__(self, sitting: Sitting, questions: Questions, *, hook_library: str | Path | None = None, background_audits: bool = True) -> None:
        self.sitting, self.questions, self.background_audits = sitting, questions, background_audits
        self.sessions = None  # set by the driver: a correction that is contested, or has no exact fix, is made in a session
        self.auditor = Auditor(sitting.roles.auditor, sitting.database, context=sitting.context)
        self.refresher = Auditor(sitting.roles.of("refresh"), sitting.database, context=sitting.context)
        self.judge = Judge(sitting.roles.of("judge"), sitting.database, rules=sitting.rules, context=sitting.context)
        # What the auditor has written for each card so far, relative to its controller, so that another
        # copy of it, or the same card coming back, has its hooks from the moment it arrives and not from
        # the audit a turn later. In the second pod Wilhelt died, was recast, and missed his end-step trigger.
        table = sitting.table
        self.hooks = HookLibrary(hook_library, sitting.database)
        self.hooked: set[int] = self.hooks.learn_ledger(table.game)  # a resumed game already has a ledger to learn from
        if sitting.earlier is not None:
            # A resumed game may have been hooked from an older description of a card than the library now holds.
            for obj in [table.game.objects[i] for i in table.game.battlefield]:
                mine = [_relative(e, obj.controller) for e in table.game.ledger if e.get("source") == obj.id]
                known = self.hooks.of(obj)
                if known and mine and sorted(map(str, mine)) != sorted(map(str, known)):
                    try:
                        table.rewrite_hooks(table.handles[None].of("c", obj.id), self.hooks.ready(obj))
                    except ValueError:
                        pass
        listed = {card.name: card for deck in sitting.decks if deck is not None for card in [*deck.commanders, *(c for c, _ in deck.cards)]}
        missing = self.hooks.undescribed(listed.values())
        if sitting.earlier is None:
            # Said before the first turn, because each of them is a trigger nobody is offered until the audit after it arrives.
            sitting.echo(f"hooks: {len(missing)} of the {len(listed)} cards in these lists have no complete entry in the hook library"
                         + (" (" + ", ".join(missing[:12]) + (", ..." if len(missing) > 12 else "") + "); describe_cards writes them before a game" if missing else ""))
        sitting.report["undescribed_cards"] = (sitting.earlier or {}).get("undescribed_cards", missing)
        self.pending: dict | None = None  # an audit being asked while the next turn is played
        # The verdict being put into effect, as its record. While there is one, the checkpoint the table stands at is its
        # own: every seat at fault is asked in turn, and the game goes on only when the last has answered.
        self.applying: dict | None = None
        self.background = None            # the thread that asks it, while the game runs
        self.stamped = None               # what the battlefield looked like when power and toughness were last worked out

    def start(self) -> None:
        """Begin a run: with background audits, the one thread that asks them while the game goes on."""
        self.background = ThreadPoolExecutor(max_workers=1) if self.sitting.audit_every == "turn" and self.background_audits else None

    def stop(self) -> None:
        """End a run. An audit still out is waited for; not applied, it stays owed (see `owed`)."""
        if self.background is not None:
            self.background.shutdown(wait=True)

    def numbers_stale(self) -> bool:
        """Whether the battlefield has changed, as far as it bears on power and toughness, since they were last worked out."""
        return self.stamped != board_print(self.sitting.table)


    @property
    def known_hooks(self) -> dict[str, list[dict]]:
        """What the hook library holds, by card name or token definition."""
        return self.hooks.known

    def owed(self) -> tuple | None:
        """After a resume: the snapshot the audit still owed would have begun from, or None if nothing is owed.
        A game can stop anywhere, and the second batch's second game stopped inside an audit, after the
        finding (Cyclonic Rift resolved against the wrong permanent) and before its correction. The resume
        then took its snapshot of the board as it found it, audited the nothing that had happened since,
        and released the turn. What is owed is everything that stands since the last release that stands."""
        events, gone = self.sitting.table.events, self.sitting.table.undone(self.sitting.table.events)
        since = max((e["n"] + 1 for e in events if e["tool"] == "release" and e["n"] not in gone),
                    default=next((e["n"] for e in events if e["turn"] >= 1), None))  # no audit yet: from the first turn's first event
        # A turn audited in the background was released before its verdict came. One whose verdict never came is owed too.
        checks = [json.loads(line) for line in (self.sitting.directory.path / "audits.jsonl").read_text(encoding="utf-8").splitlines() if line] \
            if (self.sitting.directory.path / "audits.jsonl").is_file() else []
        done = {c["events"][0] for c in checks if "kind" not in c and c.get("events")}
        unanswered = [c["events"][0] for c in checks if c.get("kind") == "deferred" and c["events"][0] not in done]
        if unanswered and since is not None:
            since = min(since, *unanswered)
        if since is None or not any(e["seat"] is not None and e["n"] not in gone for e in events[since:]):
            return None
        past = Table.replay(self.sitting.table.config, events[:since], card_lookup=self.sitting.table.card_lookup)
        return self.auditor.snapshot(past)

    def audit(self, snapshot: tuple, *, defer: bool = False) -> None:
        """The audit of everything since `snapshot`, at the checkpoint the table is stopped at; with `defer`, asked while
        the game goes on where it can be. An audit at which a player stands to be removed is never deferred, and is
        told so: the first game with such an audit had two findings that a player "has lost the game and is still
        listed as alive", and a correction opened for each that nobody could make. The auditor was looking at what
        the table was about to do."""
        losing = self.sitting.table.pending_losses()
        defer = defer and not losing
        gone = self.sitting.table.undone(self.sitting.table.events)
        unit = [e for e in self.sitting.table.events[snapshot[2]:] if e["n"] not in gone]

        def needs_no_audit(event: dict) -> bool:
            """Nothing here for a rules check to find: talk and passing; and what the table itself has
            verified, where the card involved needs nothing written down for later. That is a land or a
            permanent spell the table accepted without a warning or a `because` (timing, zone and payment
            checked), whose card either does nothing but tap for mana or have keywords, or is already in
            the hook library with every trigger as a pattern; and combat declared without a `because` and
            dealt as the table worked it out."""
            tool, args = event["tool"], event["args"]
            if event["seat"] is None or event["seat"] in self.sitting.passive or not event["public"] or tool in ("pass_priority", "say", "write_notes", "keep", "mulligan"):
                return True
            if event["lints"] or args.get("because"):
                return False
            if tool in ("declare_attackers", "declare_blockers"):
                return True
            if tool == "combat_damage":
                return bool(args.get("as_proposed")) and not args.get("then")
            named = re.search(r" plays (.+) from .+'s hand(?: \(|\.)", event["public"][0]) if tool == "play_land" else \
                re.search(r" casts (.+?) from .+'s (?:hand|command)(?: targeting|,|\.| \[)", event["public"][0]) if tool == "cast" else None
            card = self.sitting.database.find(named[1]) if named else None
            if card is None or (tool == "cast" and (args.get("resolves") != "auto_permanent" or args.get("targets") or args.get("x") is not None
                                                    or (args.get("payment") or {}).get("note"))):
                return False
            return _needs_nothing_written(card, self.known_hooks)
        if all(needs_no_audit(e) for e in unit):
            return
        actions = sum(1 for e in unit if e["seat"] is not None and e["tool"] not in ("pass_priority", "say", "write_notes", "set_response_policy"))
        note = ("The table is about to remove " + "; ".join(f"{self.sitting.names[seat]} ({reason})" for seat, reason in losing) + " from the game as a state-based "
                "action. Nothing brings a player back, so the turn so far is checked first: say whether what led to it was played correctly. Do not "
                "report that they are still in the game; that is what happens next.") if losing else ""
        prompt, end, turn = self.auditor.prompt(self.sitting.table, snapshot, note=note, incomplete=self.incomplete()), len(self.sitting.table.events), self.sitting.table.game.turn.number
        if defer and self.can_defer():
            # Between turns, and nothing arrived this turn that the next may need described first: the next turn starts at
            # once, and the verdict is applied when it comes. An audit was a fifth of a game, every second of it waited for.
            self.pending = {"future": self.background.submit(self.auditor.ask, prompt), "snapshot": snapshot, "unit": unit, "end": end, "turn": turn}
            self.sitting.directory.append("audits.jsonl", {"kind": "deferred", "turn": turn, "events": [snapshot[2], end]})
            self.sitting.echo(f"         auditing {actions} actions while play goes on ...")
            return
        self.sitting.echo(f"         auditing {actions} actions ...")
        verdict, reply = self.auditor.ask(prompt)
        if defer and self.background is not None:
            verdict = {**verdict, "waited_for": self.undescribed()}  # what kept it from the background, for tuning that
        self.apply_verdict(verdict, reply, snapshot=snapshot, unit=unit, end=end, turn=turn, losing=losing)

    def can_defer(self) -> bool:
        """Whether this turn's audit can run while the next one is played: no permanent that arrived this turn is one the
        auditor has yet to write hooks for, so no trigger of the next turn waits on its description."""
        return self.sitting.audit_every == "turn" and self.background is not None and not self.undescribed()

    def undescribed(self) -> list[str]:
        """The permanents that arrived this turn that the audit still owes hooks: what keeps it from the background. Not owed
        any: a permanent whose text has nothing a hook could say (a land that enters tapped, a token with flying); and one
        that took its hooks from the library as it arrived, all its triggers among them. The audit of such a turn finds
        what was played wrongly just the same, a little later; what it could not do later is describe a card in time."""
        game, found = self.sitting.table.game, []
        for obj in (game.objects[i] for i in game.battlefield):
            if obj.entered_turn != game.turn.number:
                continue
            if obj.face_down:
                found.append(obj.name if obj.public else "a face-down permanent")
            elif not self.owes_no_hooks(obj):
                found.append(obj.name)
        return found

    def owes_no_hooks(self, obj) -> bool:
        """Whether the auditor has nothing to write down for this permanent as it stands."""
        return self.hooks.owes_nothing(obj, self.sitting.table.game.ledger)

    def incomplete(self) -> dict[str, str]:
        """The permanents whose hooks, as the library holds them, are fewer than the triggers in their card's text: by public
        handle, with what is missing, for the auditor to write them again."""
        game = self.sitting.table.game
        return {self.sitting.table.handles[None].of("c", obj.id): lacks for obj in (game.objects[i] for i in game.battlefield) if (lacks := self.hooks.lacks(obj))}

    def keeps_checkpoint(self) -> bool:
        """Whether the checkpoint the table is stopped at is the audits' to release and nobody else's: a verdict is being
        applied at it, or it is one an audit is asked at (the one between turns; any, when every checkpoint is audited;
        one at which a player stands to be removed, since the table removes them as it is released).
        Every other checkpoint, inside a turn that is audited whole, asks nothing of anybody."""
        table = self.sitting.table
        return self.applying is not None or self.sitting.audit_every == "checkpoint" or table.game.control.detail["resume"]["do"] == "next_turn" \
            or bool(table.pending_losses())

    def release(self) -> None:
        """Let the game go on from the checkpoint it is stopped at: the one place the driver does. Never while a verdict
        is being applied. In one game a late verdict held findings against two seats; the first made its correction and
        finished it itself, the wake's own tidying-up released the checkpoint, and the second seat's correction had no
        checkpoint to be opened at: the game stopped there, and that correction was never made."""
        if self.applying is not None:
            raise RuntimeError("A checkpoint was to be released while a verdict was being applied at it.")
        self.sitting.table.release()

    def settle_audit(self, *, wait: bool) -> bool:
        """Apply a deferred audit's verdict if it has come, or with `wait` once it comes. Only where the table can stop: at
        a checkpoint, where a player would have priority (the table is stopped there for it), or at the end of the game,
        where nothing can be corrected. Returns whether it was applied."""
        pending = self.pending
        if pending is None or (not wait and not pending["future"].done()):
            return False
        control = self.sitting.table.game.control.kind
        if control not in ("audit", "priority", "over"):
            if not wait:
                return False
            try:
                pending["future"].result()  # waited for, but applied only where it can be: the next checkpoint, or on resume
            except Exception:  # noqa: BLE001 - the marker stays in audits.jsonl, so a resume still owes it
                pass
            return False
        self.pending = None
        verdict, reply = pending["future"].result()  # a failed audit is raised here, where a failed audit always was
        stopped = control == "priority"
        if stopped:
            self.sitting.table.checkpoint()
        self.apply_verdict(verdict, reply, snapshot=pending["snapshot"], unit=pending["unit"], end=pending["end"], turn=pending["turn"],
                           late=True)
        if stopped and self.sitting.table.awaiting_audit:
            self.release()
        return True

    def apply_verdict(self, verdict: dict, reply, *, snapshot: tuple, unit: list[dict], end: int, turn: int,
                      losing: list[tuple[int, str]] | None = None, late: bool = False) -> None:
        """What an audit found, put into effect: hooks, stamps, missed triggers, answered disputes and corrections.

        From its first change to its last correction the verdict is `applying`, and the checkpoint is its own (see
        `release`). Its record goes into the report and audits.jsonl when all of it is done, with what was learned on
        the way (hooks refused, fixes the table would not take). A game that stops part-way has no record of it, so the
        stretch is still owed an audit when the game is taken up again (`owed`), and that audit reads the corrections
        already made among what happened."""
        if losing:  # whatever the note said: a finding that the player about to go has not gone yet is no finding
            leaving = {seat for seat, _ in losing}
            verdict["findings"] = [f for f in verdict.get("findings", []) if not (f.get("kind") == "sba" and f.get("seat") in leaving)]
            verdict["verdict"] = "findings" if any(f.get("kind") in SERIOUS for f in verdict["findings"]) else "ok"
        record = {"turn": turn, "events": [snapshot[2], end], **verdict, "seconds": round(reply.seconds, 1), **({"late": True} if late else {})}
        self.applying = record
        self.put_into_effect(verdict, record, snapshot=snapshot, unit=unit)
        self.applying = None
        self.sitting.report["audits"].append(record)
        self.sitting.directory.append("audits.jsonl", record)

    def put_into_effect(self, verdict: dict, record: dict, *, snapshot: tuple, unit: list[dict]) -> None:
        """Everything a verdict changes at the table and in the hook library; `record` is added to as it goes."""
        if verdict.get("hooks"):
            counts: dict[tuple, int] = {}
            for hook in verdict["hooks"]:
                hook.pop("scripted", None)  # trust is the driver's to give, never the auditor's to claim
                source = self.sitting.table.game.objects.get(self.sitting.table.handles[None].resolve("c", hook.get("handle")) or -1)
                if source is None or not hook.get("script"):
                    continue
                name = _library_key(source)
                known = next((h for h in self.known_hooks.get(name, []) if _hook_key(h) == _hook_key(hook)), {})
                times = (known.get("script_seen", 0) if known.get("script") == hook["script"] else 0) + 1
                counts[(name, _hook_key(hook))] = times
                hook["scripted"] = _script_trusted(_printed(source, self.sitting.database), {**hook, "script_seen": times, "script_revoked": known.get("script_revoked")})
            try:
                self.sitting.table.apply_hooks(verdict["hooks"])
            except ValueError as error:
                record["hooks_error"] = str(error)
            fresh: dict[str, list[dict]] = {}
            described = {self.sitting.table.handles[None].resolve("c", h.get("handle")) for h in verdict["hooks"]}
            for entry in self.sitting.table.game.ledger:  # the cards this audit described, as the ledger now holds them: one set each
                source = self.sitting.table.game.objects.get(entry.get("source"))
                if source is not None and source.id in described:
                    self.hooked.add(source.id)
                    name = _library_key(source)
                    learned = _own_trigger(source.name, _relative(entry, source.controller))
                    learned.pop("scripted", None)
                    if learned.get("script"):
                        before = next((h for h in self.known_hooks.get(name, []) if _hook_key(h) == _hook_key(learned)), {})
                        learned |= {"script_seen": counts.get((name, _hook_key(learned)), 1), "script_revoked": bool(before.get("script_revoked"))}
                    if learned not in fresh.setdefault(name, []):
                        fresh[name].append(learned)
            for name in list(fresh):  # kept for other copies, in other games: a description that names a player of this one is not
                source = next(o for o in self.sitting.table.game.objects.values() if o.id in described and _library_key(o) == name)
                card = _printed(source, self.sitting.database)
                own = f"{source.name}\n{card.text if card else (source.token or {}).get('text', '')}"
                named = [who for hook in fresh[name] if (who := _names_a_player(hook, self.sitting.names, own))]
                if named:
                    del fresh[name]
                    record.setdefault("hooks_refused", []).append(f"{source.name}: its hooks name {named[0]}; the library keeps what it had")
            self.known_hooks.update(fresh)
            self.hooks.remember(fresh)
        for finding in verdict.get("findings", []):
            # One finding against a scripted resolution and the script is never trusted again, in this game or a later one.
            told = self.sitting.table.events[finding["event"]]["public"] if isinstance(finding.get("event"), int) and 0 <= finding["event"] < len(self.sitting.table.events) else []
            for line in told:
                # Only a finding that the resolution itself was wrong. A trigger somebody missed at the same event is not the
                # script's doing, and a script its player gave for one resolution is in no library: the second batch's second
                # game died here looking up "a triggered ability", the name a delayed trigger went by.
                blamed = line.split(" (")[0]
                if " resolves by script" in line and finding.get("kind") in ("illegal", "misresolved") and blamed in self.known_hooks:
                    for hook in self.known_hooks[blamed]:
                        hook["script_revoked"] = True
                    self.sitting.echo(f"         the script for {blamed} is revoked: {finding['summary'][:120]}")
                    for obj in [o for o in self.sitting.table.game.objects.values() if o.zone == "battlefield" and _library_key(o) == blamed]:
                        self.sitting.table.rewrite_hooks(self.sitting.table.handles[None].of("c", obj.id), _absolute(self.known_hooks[blamed], obj, self.sitting.database))
                    self.hooks.remember({blamed: self.known_hooks[blamed]})
        self.sitting.table.apply_computed(verdict.get("computed") or [])
        self.stamped = board_print(self.sitting.table)
        actors = [e["seat"] for e in unit if e["seat"] is not None]
        at_fault: dict[int, list[tuple[str, dict]]] = {}
        for finding in verdict.get("findings", []):
            seat = finding.get("seat")
            seat = seat if isinstance(seat, int) and 0 <= seat < self.sitting.count and self.sitting.table.game.seats[seat].status == "alive" else None
            if finding["kind"] == "trigger":
                self.flag_missed(finding)
            if finding["kind"] == "trigger" and seat is not None:
                self.sitting.table.queue_trigger(seat, finding["summary"])
            elif finding["kind"] in SERIOUS and finding["kind"] != "trigger":
                seat = seat if seat is not None else (actors[-1] if actors else None)
                if seat is not None:
                    at_fault.setdefault(seat, []).append((f"{finding['summary']} Basis: {finding['basis']} What should happen: {finding['fix']}", finding))
        if self.sitting.table.game.control.kind != "audit":
            return  # the game is over: nothing can be put right, and the findings stand in the record
        for answer in verdict.get("disputes") or []:
            raised = self.sitting.table.events[answer["event"]] if 0 <= answer.get("event", -1) < len(self.sitting.table.events) else None
            if raised is not None and raised["tool"] == "dispute":
                self.sitting.table.answer_dispute(raised["seat"], answer["upheld"], answer["answer"])
        for seat, problems in at_fault.items():
            # A finding whose fix the auditor wrote as mutations the table accepts is put to the seat as one question, and made
            # for it on a yes. Thirteen corrections in one game were thirteen sessions, most of them to type in what the
            # auditor had already said exactly. Only what is contested, or has no such fix, opens a session.
            given = [finding.get("fix_mutations") or None for _, finding in problems]
            refused = fixes.dry_run(self.sitting.table, seat, [fix for fix in given if fix])[1] if any(given) else []
            why = iter(refused)
            exact = [(text, finding) for (text, finding), fix in zip(problems, given, strict=True) if fix and next(why) is None]
            if any(refused):
                record["fixes_refused"] = [r for r in refused if r]  # why a fix the auditor wrote was not offered
            by_hand = [text for text, finding in problems if (text, finding) not in exact]
            if exact and not self.questions.offer_fix(seat, exact):
                by_hand = [text for text, _ in problems]
            if self.sitting.table.game.control.kind == "correction":
                self.correct(seat, snapshot[2])  # an accepted fix the table then refused: what is left of it is made by hand
                by_hand = [text for text, finding in problems if (text, finding) not in exact]
            if by_hand and self.sitting.table.game.control.kind == "audit":
                self.sitting.table.open_correction(seat, " | ".join(by_hand))
                self.correct(seat, snapshot[2])

    def correct(self, seat: int, since: int) -> None:
        """A correction is open for this seat: it is woken to make it or to contest it, and a contest is ruled on."""
        self.sessions.wake(seat, "correction")
        if self.sitting.table.game.control.kind == "dispute":
            self.adjudicate(since)
            if self.sitting.table.game.control.kind == "correction":
                self.sessions.wake(seat, "correction")  # the judge agreed there was a problem: no appeal this time
        if self.sitting.table.game.control.kind == "correction":
            self.sitting.table.act(seat, "finish_step")

    def last_audit(self, snapshot: tuple) -> None:
        """The stretch that ended the game, checked like any other. It never was: the loop stopped the moment somebody had
        won, so the one turn that decided the game went unread. In the second batch that was a 78-action turn that took three
        players from over thirty life each, with a dispute in it that nobody answered. Nothing can be corrected in a game
        that is over, so the report says whether the ending stands, and what is held against it."""
        gone = self.sitting.table.undone(self.sitting.table.events)
        unit = [e for e in self.sitting.table.events[snapshot[2]:] if e["n"] not in gone]
        if not any(e["seat"] is not None and e["tool"] not in ("pass_priority", "say", "write_notes", "set_response_policy") for e in unit):
            self.sitting.report["ending"] = "stands: everything up to the last loss had been audited before it was applied"
            return
        self.sitting.echo(f"         auditing the {len(unit)} events that ended the game ...")
        verdict, reply = self.auditor.audit(self.sitting.table, snapshot, incomplete=self.incomplete())
        record = {"turn": self.sitting.table.game.turn.number, "events": [snapshot[2], len(self.sitting.table.events)], **verdict, "seconds": round(reply.seconds, 1),
                  "final": True}
        self.sitting.report["audits"].append(record)
        self.sitting.directory.append("audits.jsonl", record)
        held = [f for f in verdict.get("findings", []) if f.get("kind") in SERIOUS]
        self.sitting.report["ending"] = ("contested: " + " | ".join(f["summary"] for f in held)) if held else "stands: the stretch that ended the game was audited"
        self.sitting.echo(f"         the ending {self.sitting.report['ending'][:200]}")

    def flag_missed(self, finding: dict) -> None:
        """A missed trigger of a permanent whose hook for it is text alone: say so on the ledger, so that the next
        audit is asked for a pattern in place of being told the card is done."""
        game = self.sitting.table.game
        for obj in [game.objects[i] for i in game.battlefield]:
            mine = [e for e in game.ledger if e.get("source") == obj.id]
            bare = [e for e in mine if e.get("kind") == "event_trigger" and not e.get("on") and not e.get("missed")]
            if bare and obj.name.split(",")[0] in str(finding.get("summary", "")):
                hooks = [{**{k: v for k, v in e.items() if k != "source"}, **({"missed": True} if e in bare else {})} for e in mine]
                self.sitting.table.rewrite_hooks(self.sitting.table.handles[None].of("c", obj.id), hooks)

    def adjudicate(self, since: int) -> None:
        """A player has contested a finding. In the first real game nobody could, and two players gave
        up a card each to a false alarm about the free mulligan."""
        detail = dict(self.sitting.table.game.control.detail)
        self.sitting.echo(f"         {self.sitting.names[detail['seat']]} contests the finding; the judge is ruling ...")
        decision, reply = self.judge.rule(self.sitting.table, since)
        self.sitting.table.rule(decision["decision"], decision["explanation"], ruling=decision.get("ruling", ""), fix=decision.get("fix", ""))
        record = {"kind": "ruling", "turn": self.sitting.table.game.turn.number, "seat": detail["seat"], "finding": detail["finding"],
                  "objection": detail["objection"], **decision, "seconds": round(reply.seconds, 1)}
        self.sitting.report["rulings"].append(record)
        self.sitting.directory.append("audits.jsonl", record)
        self.sitting.echo(f"         the judge: {decision['decision']}. {decision['explanation']}")

    def refresh(self) -> None:
        """Work the creatures' power and toughness out again. Audits are a turn apart, and blocks are
        chosen on these numbers: in the first real game a 4/4 was blocked and dealt damage as a 3/3."""
        self.sitting.echo("         working out power and toughness before blocks ...")
        computed, reply = self.refresher.characteristics(self.sitting.table)
        self.sitting.table.apply_computed(computed)
        self.stamped = board_print(self.sitting.table)
        record = {"turn": self.sitting.table.game.turn.number, "kind": "characteristics", "computed": computed, "seconds": round(reply.seconds, 1)}
        self.sitting.report["refreshes"].append(record)
        self.sitting.directory.append("audits.jsonl", record)

    def rehook(self) -> None:
        """Give a permanent that has just arrived the hooks the auditor wrote for that card before."""
        game = self.sitting.table.game
        for obj in [game.objects[i] for i in game.battlefield if i not in self.hooked]:
            self.hooked.add(obj.id)
            ready = None if obj.face_down else self.hooks.ready(obj)
            if not ready:
                continue  # nothing known of it, or known to need nothing
            hooks = [{**hook, "handle": self.sitting.table.handles[None].of("c", obj.id)} for hook in ready]
            try:
                self.sitting.table.apply_hooks(hooks)
            except ValueError:
                continue  # the next audit writes them afresh
            # It has already entered, and the table matched that event before these hooks existed: its own
            # "when this enters" is put in front of its controller now, unless the player has seen to it.
            seen_to = any(e["tool"] == "add_trigger" and e["args"].get("source") == obj.id for e in self.sitting.table.events[-40:])
            for hook in hooks:
                on = hook.get("on") or {}
                if hook.get("kind") == "event_trigger" and on.get("event") == "enters" and on.get("self") and not seen_to \
                        and obj.entered_turn == game.turn.number:
                    self.sitting.table.queue_trigger(obj.controller, f"{hook.get('text', '')} (because {obj.name} entered)")


def board_print(table: Table) -> tuple:
    """Everything on the battlefield that can bear on a creature's power and toughness, as far as a
    card-blind table can tell: which permanents are there and under whom, their counters, notes and
    attachments, and the continuous effects on the ledger. Tapping and damage do not."""
    game = table.game
    return (tuple((o.id, o.controller, tuple(sorted(o.counters.items())), tuple(str(a) for a in o.annotations), o.attached_to,
                   o.face_down, o.transformed, o.phased_out) for o in (game.objects[i] for i in game.battlefield)),
            tuple(sorted(str(e.get("text")) for e in game.ledger if e.get("kind") == "static")))
