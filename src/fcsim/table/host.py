"""What the host, the auditor and the judge do to a table: never a seat's to call.

The driver releases an audit checkpoint and calls one; the auditor stamps creatures with their numbers, queues a
trigger it found missing, writes its hooks into the ledger, hands the pen to a seat for a correction and answers a
dispute; the judge rules, and may patch the state or rewind the game. Each is a method of its own and an event in the
journal, replayed like any call. `dry_run` tries mutations on a copy, for a fix that is to be offered before it is made.

`Host` is part of `Table` (`table.Table`), which gives it the game, the journal and the one way a call is made (`_execute`, `_commit`).
"""

from __future__ import annotations

import copy
import json
from typing import TYPE_CHECKING

from . import ledger, mechanics, mutations, ops, rules, scripts, state_based, turn
from .model import MECHANICS, Control, Game, TableError, resume

if TYPE_CHECKING:
    from .table import Table

# The tools of this module, as the journal names them: a seat that calls one through `Table.act` is refused.
TOOLS = frozenset({"release", "checkpoint", "mechanics", "computed", "queue_trigger", "open_correction", "rule", "answer_dispute", "hooks"})


class Host:
    @property
    def awaiting_audit(self) -> bool:
        return self.game.control.kind == "audit"

    def release(self) -> dict:
        """Let the game go on from an audit checkpoint."""
        return self._execute(None, "release", {})

    def checkpoint(self) -> dict:
        """An audit checkpoint where the table would not have stopped by itself. A driver calls one when a player has
        lost (`pending_losses`), since the table removes them as the checkpoint is released and nothing brings a
        player back; and to apply a verdict that came after its turn was over. Whoever held the pen holds it again
        when the table is released, unless they were the one to go."""
        return self._execute(None, "checkpoint", {})

    def _do_checkpoint(self, game: Game, seat: None, args: dict):
        control = game.control
        if control.kind == "priority":
            game.control = Control.audit(resume("give", control.seats[0]))
        elif rules.table_applies_losses(game) and control.kind in ("triggers", "turn_action", "held_step", "resolution", "request"):
            # A loss can be pending while somebody else holds the pen for something other than priority. Whoever held it
            # holds it again on release, unless they were the one to go.
            game.control = Control.audit(resume("restore", held=control))
        else:
            raise TableError("not_now", "A checkpoint is called while a player holds the pen.")
        return ops.Told()

    def pending_losses(self) -> list[tuple[int, str]]:
        """The living players who have lost by a state-based action, each as (seat, reason), unless the ledger holds
        their loss. In a game with no auditor nobody is ever listed for long: the table removes them the next time
        anyone would get priority. In a gated game it removes them when a checkpoint is released, so that what led to
        the loss is audited first: a driver that sees a loss here calls `checkpoint()`, audits, and calls `release()`."""
        return state_based.lost(self.game)

    def upgrade(self) -> dict:
        """Bring a game recorded under older table rules up to the current ones, from this point on. The
        change is an event in the journal, so a replay makes it at the same moment."""
        change = {"to": MECHANICS}
        # Older play_land events left a modal card's front type on the battlefield. A card that
        # left and came back is a different object, so recover by battlefield ID, not by name.
        if self.card_lookup and not rules.modal_lands(self.game):
            candidates = {i for i in self.game.battlefield if (self.card_lookup(self.game.objects[i].name) or {}).get("land_back")}
            lands = []
            if candidates:
                for moment in self.moments(self.config, self.events, card_lookup=self.card_lookup):
                    if moment.event["tool"] == "play_land":
                        entered = moment.after().game.renamed.get(moment.event["args"]["card"])
                        if entered in candidates:
                            lands.append(entered)
            if lands:
                change["land_backs"] = lands
        return self._execute(None, "mechanics", change)

    def _do_mechanics(self, game: Game, seat: None, args: dict):
        game.mechanics = int(args["to"])
        for obj_id in args.get("land_backs", []):
            obj = game.objects[obj_id]
            obj.type_line = self.card_lookup(obj.name)["land_back"]["type_line"]
        return ops.Told(public=[f"The table's own rules are now version {args['to']}."])

    def _do_release(self, game: Game, seat: None, args: dict):
        turn.release(game)

    def apply_computed(self, computed: list[dict]) -> dict:
        """Stamp permanents with the power and toughness the auditor worked out, replacing every
        earlier stamp. Each is {handle, power, toughness, because}, by the auditor's public handle.
        Rules knowledge the card-blind table cannot have, kept where every player will read it."""
        resolved = []
        for entry in computed:
            obj = self.game.objects.get(self.handles[None].resolve("c", entry.get("handle")) or -1)
            if obj is not None and obj.zone == "battlefield":
                resolved.append({"id": obj.id, "power": str(entry.get("power", "")), "toughness": str(entry.get("toughness", "")),
                                 "because": str(entry.get("because", "")),
                                 **({"keywords": [str(k).lower() for k in entry["keywords"]]} if isinstance(entry.get("keywords"), list) else {})})
        return self._execute(None, "computed", {"computed": resolved})

    def _do_computed(self, game: Game, seat: None, args: dict):
        when = f"turn {game.turn.number}, {game.turn.step}"
        for obj in game.objects.values():
            obj.computed = None
        for entry in args["computed"]:
            if entry["id"] in game.objects:
                game.objects[entry["id"]].computed = {k: entry[k] for k in ("power", "toughness", "because", "keywords") if k in entry} \
                    | {"as_of": when} | ({"counted": mechanics.grown(game.objects[entry["id"]])} if rules.stamp_follows_counters(game) else {})
        return ops.Told()

    def queue_trigger(self, seat: int, text: str, *, of: dict | None = None) -> dict:
        """An ability that has triggered and that the table did not offer: its controller must deal with it before anyone
        gets priority. `of` names the auditor's finding it is queued for, where it is for one, and the journal then holds
        it: {"turn", "events", "findings"}, the audit by its table turn and the stretch of events it read, the findings by
        their places in its verdict. Whoever reads a game finds what was done for a finding by that, and by no wording."""
        return self._execute(None, "queue_trigger", {"seat": seat, "text": text, **({"of": of} if of else {})})

    def _do_queue_trigger(self, game: Game, seat: None, args: dict):
        game.wait_for_trigger(ops.seat_number(game, args["seat"]), str(args["text"]))
        return ops.Told(public=[f"A trigger is waiting for {self._name(args['seat'])}: {args['text']}"]), self._level_lints(game, args["seat"], None, str(args["text"]))

    def open_correction(self, seat: int, finding: str, *, of: dict | None = None) -> dict:
        """Give the pen to the seat a finding is about. They fix the table with `act` and end with `finish_step`. `of`
        names the findings it is opened for, as for `queue_trigger`: the journal holds it, and so does everything the
        correction then does, as what it was the doing of."""
        return self._execute(None, "open_correction", {"seat": seat, "finding": finding, **({"of": of} if of else {})})

    def _do_open_correction(self, game: Game, seat: None, args: dict):
        turn.open_correction(game, ops.seat_number(game, args["seat"]), str(args["finding"]), args.get("of"))
        return ops.Told(public=[f"The auditor asks {self._name(args['seat'])} to correct the table: {args['finding']}"])

    def rule(self, decision: str, explanation: str, *, ruling: str = "", fix: str = "") -> dict:
        """The judge's decision on a contested finding: "uphold", "overrule" or "amend" (a problem, but
        not the auditor's fix). `ruling` is kept for the rest of the game and shown to every player and
        every audit, so the same question is not argued twice."""
        if decision not in ("uphold", "overrule", "amend"):
            raise TableError("bad_decision", "A ruling upholds, overrules or amends.")
        return self._execute(None, "rule", {"decision": decision, "explanation": explanation, "ruling": ruling, "fix": fix})

    def _do_rule(self, game: Game, seat: None, args: dict):
        contesting = game.control.detail.get("seat")
        turn.ruled(game, args["decision"], str(args.get("fix") or ""))
        if args["decision"] == "uphold":
            game.seats[contesting].failed_disputes += 1
        if args.get("ruling"):
            game.rulings.append({"turn": game.turn.number, "text": str(args["ruling"])})
        words = {"uphold": "upholds the auditor's finding", "overrule": "overrules the auditor: nothing is to be corrected",
                 "amend": "amends the auditor's finding"}[args["decision"]]
        return ops.Told(public=[f"The judge {words}. {args['explanation']}"
                                + (f" What {self._name(contesting)} must do: {args['fix']}" if args["decision"] != "overrule" and args.get("fix") else "")
                                + (f" Ruling for the rest of this game: {args['ruling']}" if args.get("ruling") else "")])

    def answer_dispute(self, seat: int, upheld: bool, answer: str) -> dict:
        """The auditor's public answer to a player's dispute. One that fails counts against the seat."""
        return self._execute(None, "answer_dispute", {"seat": seat, "upheld": bool(upheld), "answer": answer})

    def _do_answer_dispute(self, game: Game, seat: None, args: dict):
        who = ops.seat_number(game, args["seat"])
        if not args["upheld"]:
            game.seats[who].failed_disputes += 1
        return ops.Told(public=[f"The auditor {'agrees with' if args['upheld'] else 'rejects'} {self._name(who)}'s dispute: {args['answer']}"])

    def rewrite_hooks(self, handle: str, hooks: list[dict]) -> dict:
        """Replace everything the ledger holds for one permanent, named by its public handle, with
        `hooks`: for when a better description of the card has been learned since the first was written."""
        source = self.game.objects.get(self.handles[None].resolve("c", handle) or -1)
        if source is None or source.zone != "battlefield":
            raise TableError("bad_hook", f"{handle!r} is not a permanent on the battlefield.")
        return self._execute(None, "hooks", {"replace": source.id, "hooks": [{**{k: v for k, v in h.items() if k != "handle"}, "source_id": source.id}
                                                                          for h in hooks]})

    def apply_hooks(self, hooks: list[dict]) -> dict:
        """Write an auditor's hooks into the ledger. A hook lasts until its source leaves the battlefield.

        A hook names its permanent by the public handle the auditor was shown. A name alone is
        accepted only while exactly one permanent on the battlefield has it (with the hook's
        controller, if it gives one): two players can each have a Howling Mine."""
        resolved = []
        for hook in hooks:
            game, source = self.game, None
            if hook.get("handle"):
                source = game.objects.get(self.handles[None].resolve("c", hook["handle"]) or -1)
                if source is None or source.zone != "battlefield" or (hook.get("source") and source.public
                                                                      and source.name != hook["source"]):
                    raise TableError("bad_hook", f"{hook['handle']!r} is not {hook.get('source') or 'a permanent'} on the battlefield.")
            else:
                named = [game.objects[i] for i in game.battlefield if game.objects[i].public
                         and game.objects[i].name == hook.get("source")
                         and hook.get("controller") in (None, game.objects[i].controller)]
                if len(named) != 1:
                    raise TableError("bad_hook", f"A hook needs the handle of its permanent: {len(named)} permanents "
                                                 f"on the battlefield are called {hook.get('source')!r}.")
                source = named[0]
            resolved.append({**{k: v for k, v in hook.items() if k != "handle"}, "source_id": source.id})
        return self._execute(None, "hooks", {"hooks": resolved})

    def _do_hooks(self, game: Game, seat: None, args: dict):
        told = ops.Told()
        if args.get("replace") is not None:
            ledger.forget(game, {args["replace"]})
        elif rules.hooks_are_one_set(game):
            # A permanent is described as a whole: what is written for it now replaces what it had. Norin the Wary,
            # described afresh each time it came back, had seven hooks for one ability.
            ledger.forget(game, {hook.get("source_id") for hook in args["hooks"]})
        for hook in args["hooks"]:
            source = game.objects.get(hook.get("source_id"))
            entry = ledger.from_hook(hook, source, script_problem=lambda script: scripts.problem(script, says_more=rules.scripts_say_more(game)), shaped=scripts.shaped,
                                     exceptions=rules.patterns_know_when(game))
            hook["script"] = scripts.shaped(hook.get("script"))  # the journal keeps the script as it was read
            if not any(ledger.same(entry, other) for other in game.ledger):
                game.ledger.append(entry)
                told.public.append(f"Ledger: {source.name}: {entry['text']}" + (
                    f" [the table applies it: {json.dumps(entry['adjust'])} on {json.dumps(entry['on'])}]" if ledger.expressed(entry) else ""))
        return told

    def duplicate(self) -> Table:
        """This table as it stands, apart from it: nothing done to the one is seen by the other."""
        twin = copy.copy(self)
        twin.game, twin.dice, twin.handles = self.game.copy(), copy.deepcopy(self.dice), copy.deepcopy(self.handles)
        twin.events, twin.notes, twin._wakes, twin.on_event = list(self.events), dict(self.notes), {}, None
        return twin

    def dry_run(self, seat: int, batches: list[list[dict]], *, because: str = "tried, not made") -> tuple[Table, list[str | None]]:
        """Try lists of mutations without making them. Each is applied in turn to a copy of this table, as `seat`
        would apply it with `act` while correcting the table, in `seat`'s own handles. Returns the copy as it then
        stands and, for each list, why the table refused it, or None if it took it; a refused list changes nothing,
        and the next is tried on what stands. Nothing of this table is changed, journalled or told to anyone."""
        tried = self.duplicate()
        tried.game.control = Control.correction(seat, because, resume("advance"))  # the pen, for as long as the copy lasts
        refused = []
        for batch in batches:
            result = tried.act(seat, "act", {"mutations": batch, "because": because})
            refused.append(result["error"].get("message", "refused") if "error" in result else None)
        return tried, refused

    def patch(self, batch: list[dict], because: str, *, _recorded: list | None = None) -> dict:
        """Repair the state going forward (a judge's remedy). Kills every open wake."""
        def run(game: Game):
            told = ops.apply_batch(game, self.dice, game.turn.active, batch, by_table=True)
            told.public.insert(0, f"The judge corrects the table: {because}")
            return told
        result = self._commit(None, "patch", {"mutations": batch, "because": because}, run, _recorded)
        self._kill_wakes()
        return result

    def rewind(self, to_event: int, because: str, *, _recorded: list | None = None, _past: Table | None = None) -> dict:
        """Return to the state just after event `to_event`, then reshuffle the part of every
        library nobody knows, since rewound players may have seen cards they would draw again."""
        if not 0 <= to_event < len(self.events):
            raise TableError("bad_event", "There is no such event to rewind to.")
        past = _past or type(self).replay(self.config, self.events[: to_event + 1], card_lookup=self.card_lookup)

        def run(game: Game):
            restored = past.game.copy()
            restored.next_id = game.next_id  # ids are never reused, so handles from the abandoned line stay dead
            for seat in restored.seats:
                mutations.shuffle(restored, seat.index, self.dice, only_unknown=True)
            game.__dict__.update(restored.__dict__)
            return ops.Told(public=[f"The table is rewound to just after event {to_event}: {because}"])
        result = self._commit(None, "rewind", {"to": to_event, "because": because}, run, _recorded)
        self.notes = dict(past.notes)
        self._kill_wakes()
        return result

    def _kill_wakes(self) -> None:
        for wake in self._wakes.values():
            wake["alive"] = False
