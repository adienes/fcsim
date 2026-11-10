"""A multiplayer game: one agent per seat, an auditor behind them, a directory of what happened.

The scheduler is simple on purpose. It wakes whichever seat the table is waiting for, passes
for a seat that has priority on someone else's turn with nothing on the stack, audits at every
checkpoint where something auditable happened, and turns the auditor's findings into waiting
triggers and correction wakes. Narrower watches, triage and disputes come later (PLAN.md §6, §8).

This module is the driver. What a player is told is in `briefing`, what is known about each card's
hooks in `hooklib`, and the report a game leaves in `report`.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import secrets
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..agents import BudgetExceeded, Roles, Runner, RunnerError
from ..agents.runner import Reply, transient
from ..audit import SERIOUS, Auditor, Judge, fixes
from ..cards import CardDatabase, read_decklist, resolve, validate_deck
from ..mcp import McpServer
from ..rules import RulesReference
from ..table import Table
from ..table.model import MECHANICS
from ..table.ops import _named as ops_named
from ..tools import STEP_TOOLS, SeatTools, scripting
from ..tools import plan as plans
from . import briefing as brief
from . import rubric
from .briefing import SYSTEM, _arithmetic, _before_attacking, _correction, _WHY  # noqa: F401 - some only for those who import them from here
from .gamedir import GameDirectory
from .gamedir import table_lookup as _lookup  # the name narrative.py and the tests know it by
from .hooklib import (  # noqa: F401 - as above
    TOKEN, HookLibrary, _absolute, _hook_key, _hookless, _incomplete, _library_key, _names_a_player, _needs_nothing_written, _own_trigger,
    _printed, _relative, _script_trusted, _tidy, trigger_abilities,
)
from .report import render


_TRIAGE = {"type": "object", "additionalProperties": False, "required": ["respond", "ask_again", "why"],
           "properties": {"respond": {"type": "boolean"}, "ask_again": {"type": "boolean"},
                          "policy": {"type": "string", "enum": ["ask", "ask_everything", "pass_unless_targeted", "pass_always"]},
                          "why": {"type": "string", "description": "One short sentence."}}}
_OPENING = {"type": "object", "additionalProperties": False, "required": ["keep", "bottom", "why"],
            "properties": {"keep": {"type": "boolean"}, "why": {"type": "string", "description": "One short sentence."},
                           "bottom": {"type": "array", "items": {"type": "string"},
                                      "description": "Handles of the cards to put on the bottom of your library, if you keep after more than one mulligan."}}}
_REPLY = {"type": "object", "additionalProperties": False, "required": ["reply"],
          "properties": {"reply": {"type": "string", "description": "What you say back, in a sentence or two; empty to stay silent."}}}
_REPLIES_PER_WAKE = 3
_TRIGGERS = {"type": "object", "additionalProperties": False, "required": ["triggers"], "properties": {"triggers": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["pending", "action", "because"],
    "properties": {"pending": {"type": "string", "description": "The waiting trigger's handle, such as t12."},
                   "action": {"type": "string", "enum": ["decline", "script", "wake"]},
                   "because": {"type": "string", "description": "One short sentence."},
                   "times": {"type": "integer", "description": "For a trigger that triggered several times: how many to put on the stack. The rest are declined."},
                   "script": {"type": "array", "items": {"type": "object"}}}}}}}
_FIX = {"type": "object", "additionalProperties": False, "required": ["accept", "why"],
        "properties": {"accept": {"type": "boolean"}, "why": {"type": "string", "description": "One short sentence."}}}
_WINDOW = {"type": "object", "additionalProperties": False, "required": ["act", "why"],
           "properties": {"act": {"type": "boolean"}, "why": {"type": "string", "description": "One short sentence."}}}
_DEFAULTS = {"priority": "pass_priority", "mulligan": "keep", "declare_attackers": "declare_attackers",
             "declare_blockers": "declare_blockers", "combat_damage": "combat_damage", "discard": "finish_step",
             "held_step": "finish_step", "resolution": "finish_resolution", "correction": "finish_step"}


def _names(decks: list) -> list[str]:
    names = []
    for index, deck in enumerate(decks):
        name = deck.commanders[0].name.split(",")[0].split(" the ")[0]
        names.append(name if name not in names else f"{name} {index}")
    return names


def play_pod(deck_paths: list[str | Path], runners: Roles | list[Runner], auditor_runner: Runner | None, database: CardDatabase, *, cycles: int = 3,
             seed: int | None = None, out_root: str | Path = "games", rules: RulesReference | None = None,
             resume: str | Path | None = None, audit_every: str = "turn", triage_runners: list[Runner] | None = None,
             refresh_before_blocks: bool = True, judge_runner: Runner | None = None, hook_library: str | Path | None = None,
             shuffle_seats: bool = False, rewind_to: int | None = None, rewind_because: str = "",
             generic_guide: str | Path | None = None, background_audits: bool = True, allow_illegal: bool = False,
             role_notes: dict[str, str] | None = None, echo=lambda line: print(line, flush=True)) -> dict:
    """Play up to `cycles` turns per seat. `runners` is the game's `Roles`: who plays each seat, who answers its quick
    questions, who audits, who judges (see `fcsim.agents.roles`); share one Budget across them all to cap the whole game,
    and pass None for `auditor_runner`. The older form, which the command line still uses, is a list in which `runners[i]`
    pilots seat i, with `auditor_runner`, `triage_runners`, `judge_runner` and `role_notes` beside it: it is made into
    the same Roles and goes when nothing calls it.

    With `resume`, play `cycles` more rounds of the game in that directory: its journal is replayed
    into a table, the decks are the copies it kept, and players pick up from their notes.
    `audit_every` is "turn" (one audit of each whole turn, before the next begins) or "checkpoint"
    (an audit every time the pen moves after an action: stricter and several times slower).
    `triage_runners[i]` answers seat i's respond-or-pass questions, if given: a cheaper or
    lower-effort runner than the one that plays the seat. With `refresh_before_blocks` the auditor
    works out current power and toughness before blockers are chosen, if the battlefield has
    changed since it last did. `judge_runner` rules when a player contests an auditor's finding;
    by default the auditor's runner does, as a separate call with the judge's own brief.
    With `rewind_to`, a resumed game first returns to just after that event (the table's `rewind`: the
    abandoned line stays in the journal and nobody counts it), and whatever audit was owed there is made.
    `hook_library` is a JSON file of what auditors have written for each card in earlier games: a card
    in it has its triggers and holds from the moment it arrives, and the file learns from this game.
    With `background_audits` a turn's audit is asked while the next turn is played, when nothing that arrived needs
    describing first, and its verdict is applied at the next point where a player would have priority.
    `generic_guide` is a file every pilot reads before its own deck's primer: how to play Commander well, whatever
    the deck (decks/_generic/primer.md); the game keeps the text it began with.
    With `shuffle_seats` the decks are seated in an order drawn from the seed, so that who sits to whose
    left changes from game to game as well as who goes first; `runners[i]` still pilots `deck_paths[i]`.
    A list with a legality error (104 cards, a card outside the commander's colours) is refused unless `allow_illegal`;
    a resumed game is never refused. `role_notes` says, by role, anything about how a runner was chosen that the runner
    cannot say itself ("triage": the players' model, no other having been asked for); config.json keeps it with the
    backend, model and effort of every role."""
    from ..workshop.project import deck_argument  # the workshop reads games, so it is imported here and not at the top

    earlier = GameDirectory.open(resume) if resume else None
    if earlier:
        deck_paths = [earlier.path / "decks" / f"seat-{index}.txt" for index in range(len(earlier.read("config.json")["seats"]))]
        primers = [(p.read_text(encoding="utf-8") if (p := earlier.path / "decks" / f"seat-{index}.primer.md").is_file() else "")
                   for index in range(len(deck_paths))]  # a game keeps the guidance it began with, whatever the project has learned since
        projects = [None] * len(deck_paths)
        frozen = earlier.path / "decks" / "generic.primer.md"
        generic = frozen.read_text(encoding="utf-8") if frozen.is_file() else ""
    else:
        given = [deck_argument(path) for path in deck_paths]
        deck_paths, projects = [path for path, _ in given], [project for _, project in given]
        primers = [project.primer() if project else "" for project in projects]
        generic = Path(generic_guide).read_text(encoding="utf-8").strip() if generic_guide and Path(generic_guide).is_file() else ""
    decks = [resolve(read_decklist(path), database, online=True) for path in deck_paths]
    for path, deck in zip(deck_paths, decks, strict=True):
        if deck.unknown or not deck.commanders:
            raise ValueError(f"{path} has unrecognized cards or no commander; run `fcsim deck check` on it first.")
    names, count = _names(decks), len(decks)
    roles = runners if isinstance(runners, Roles) else Roles(seats=list(runners), auditor=auditor_runner, triage=triage_runners, judge=judge_runner,
                                                              notes=dict(role_notes or {}))
    if earlier:
        config, events = earlier.read("config.json"), earlier.events()
        # Replayed with what the table was told about each card on the day, so that a card-data update since cannot send an old
        # journal down another path; the live data answers only for a name the game never pinned.
        table = Table.replay(config["table"], events, card_lookup=earlier.card_lookup(_lookup(database)))
        earlier.write("config.json", {**config, "resumed": [*config.get("resumed", []), {"at_event": len(events), "roles": roles.record()}]})
        return _play(earlier, table,
                     config["seats"], decks, roles, database, cycles, rules, echo,
                     earlier=earlier.read("report.json") if (earlier.path / "report.json").is_file() else {"wakes": []},
                     audit_every=audit_every, refresh_before_blocks=refresh_before_blocks,
                     hook_library=hook_library, primers=primers, rewind_to=rewind_to, rewind_because=rewind_because,
                     generic=generic, background_audits=background_audits)
    issues = [validate_deck(deck, database) for deck in decks]
    broken = [f"{path}: " + " ".join(i.message for i in found if i.severity == "error")
              for path, found in zip(deck_paths, issues, strict=True) if any(i.severity == "error" for i in found)]
    if broken and not allow_illegal:
        # Every game of one deck was played with 104 cards: the issue was written into config.json and the game went on.
        raise ValueError("Not a legal Commander deck: " + " | ".join(broken) + " Fix the list (`fcsim deck check` shows it), "
                         "or pass --allow-illegal to play it as it is.")
    seed = seed if seed is not None else secrets.randbelow(2 ** 31)
    if shuffle_seats:
        order = random.Random(f"seating-{seed}").sample(range(count), count)
        deck_paths, decks, roles = [deck_paths[i] for i in order], [decks[i] for i in order], roles.seated(order)
        projects, primers, issues = [projects[i] for i in order], [primers[i] for i in order], [issues[i] for i in order]
        names = _names(decks)
    directory = GameDirectory(out_root, "pod_" + "-".join(names), seed)
    table = Table([{"name": name, "commanders": [c.name for c in deck.commanders], "library": [c.name for c in deck.library()]}
                   for name, deck in zip(names, decks, strict=True)], seed=seed,
                  gated=True if audit_every == "checkpoint" else "turn", on_event=directory.journal,
                  card_lookup=_lookup(database))
    for index, path in enumerate(deck_paths):
        directory.write(f"decks/seat-{index}.txt", read_decklist(path).to_mtgo())
        if primers[index]:
            directory.write(f"decks/seat-{index}.primer.md", primers[index])  # exactly what this pilot was told, frozen with the game
    if generic:
        directory.write("decks/generic.primer.md", generic)  # what every pilot was told about playing well, frozen with the game
    directory.pin_cards({card.name for deck in decks for card in [*deck.commanders, *(c for c, _ in deck.cards)]}, database)
    directory.pin_rules(rules)
    directory.write("config.json", {"mode": "pod", "decks": [str(p) for p in deck_paths], "seats": names, "cycles": cycles,
                                    "table": table.config, "models": [r.model for r in roles.seats],
                                    "backends": [getattr(r, "backend", "custom") for r in roles.seats],
                                    "auditor_model": roles.auditor.model,
                                    "auditor_backend": getattr(roles.auditor, "backend", "custom"), "roles": roles.record(),
                                    "projects": [project.hashes(database) if project else None for project in projects],
                                    "generic_hash": hashlib.sha256(generic.encode()).hexdigest()[:16] if generic else None,
                                    "deck_issues": [[i.to_dict() for i in found] for found in issues]})
    return _play(directory, table, names, decks, roles, database, cycles, rules, echo,
                 audit_every=audit_every, refresh_before_blocks=refresh_before_blocks,
                 hook_library=hook_library, primers=primers, generic=generic, background_audits=background_audits)


class _Pod:
    """One game being played: the driver's state, and everything it does between the table and the models.

    `run` schedules seats and audits until the game ends or `cycles` more rounds have been played."""

    def __init__(self, directory: GameDirectory, table: Table, names: list[str], decks: list, roles: Roles,
                 database: CardDatabase, cycles: int, rules: RulesReference | None, echo, *, earlier: dict | None = None,
                 audit_every: str = "turn", refresh_before_blocks: bool = True,
                 hook_library: str | Path | None = None, ask_about_triggers: bool = True, primers: list[str] | None = None,
                 rewind_to: int | None = None, rewind_because: str = "", generic: str = "", background_audits: bool = True,
                 passive: frozenset[int] = frozenset(), context: str | None = None, told: str = "") -> None:
        """`passive` are seats nobody plays: the driver keeps their hands, passes for them and declares nothing, and no
        model is ever asked on their behalf (a goldfish). `context` tells the auditor and the judge what kind of game this
        is, where it is not an ordinary pod; `told` is said to every seat that is played, about this game."""
        self.background_audits, self.passive = background_audits, passive
        self.directory, self.table, self.names, self.decks, self.roles, self.database, self.cycles, self.rules = \
            directory, table, names, decks, roles, database, cycles, rules
        self.echo, self.earlier, self.audit_every, self.refresh_before_blocks, self.hook_library, self.ask_about_triggers = \
            echo, earlier, audit_every, refresh_before_blocks, hook_library, ask_about_triggers
        self.count, self.seed = len(self.names), self.table.config["seed"]
        self.table.on_event = self.directory.journal  # a replayed table was built without its journal
        if rewind_to is not None:  # a resumed game taken up again from an earlier event: journalled, like everything else
            self.table.rewind(rewind_to, rewind_because or "the game is taken up again from here")
        # A game's length is counted in rounds, each living player's own turns, so that eliminations do
        # not shorten it. On a resume the turn in progress (or just begun) is the first of the new rounds.
        game = self.table.game
        self.last_round = (game.seats[game.turn.active].turns_taken - 1 if self.earlier is not None else 0) + self.cycles
        self.context = context or f"A {self.count}-player Commander game. Seats, in turn order: " + ", ".join(f"{name} (seat {i})" for i, name in enumerate(self.names)) + "."
        self.auditor = Auditor(self.roles.auditor, self.database, context=self.context)
        self.refresher = Auditor(self.roles.of("refresh"), self.database, context=self.context)
        self.judge = Judge(self.roles.of("judge"), self.database, rules=self.rules, context=self.context)
        self.primers = primers or [""] * len(names)
        self.generic = generic
        self.systems = [None if seat in passive else brief.system_prompt(seat, self.names, self.decks, self.primers, generic, self.database, told=told)
                        for seat in range(self.count)]
        self.current: dict = {}
        # Each seat's place in the log, so a wake can say what happened since its last one. After a
        # resume the players start from their notes and the board, not from the whole history again.
        self.seen = [len(self.table.events) if self.earlier is not None else 0] * self.count
        self.decisions: dict = {}  # who said they will respond to the stack as it currently stands
        self.waived: list[set] = [set() for _ in range(self.count)]  # per seat, the stack items it has said it will let resolve
        # What the auditor has written for each card so far, relative to its controller, so that another
        # copy of it, or the same card coming back, has its hooks from the moment it arrives and not from
        # the audit a turn later. In the second pod Wilhelt died, was recast, and missed his end-step trigger.
        self.hooks = HookLibrary(self.hook_library, self.database)
        self.hooked: set[int] = self.hooks.learn_ledger(self.table.game)  # a resumed game already has a ledger to learn from
        if self.earlier is not None and self.table.game.mechanics < MECHANICS:
            self.table.upgrade()  # from here on the game is played under the table's current rules; the journal says so
        if self.earlier is not None:
            # A resumed game may have been hooked from an older description of a card than the library now holds.
            for obj in [self.table.game.objects[i] for i in self.table.game.battlefield]:
                mine = [_relative(e, obj.controller) for e in self.table.game.ledger if e.get("source") == obj.id]
                known = self.hooks.of(obj)
                if known and mine and sorted(map(str, mine)) != sorted(map(str, known)):
                    try:
                        self.table.rewrite_hooks(self.table.handles[None].of("c", obj.id), self.hooks.ready(obj))
                    except ValueError:
                        pass
        listed = {card.name: card for deck in self.decks if deck is not None for card in [*deck.commanders, *(c for c, _ in deck.cards)]}
        missing = self.hooks.undescribed(listed.values())
        if self.earlier is None:
            # Said before the first turn, because each of them is a trigger nobody is offered until the audit after it arrives.
            self.echo(f"hooks: {len(missing)} of the {len(listed)} cards in these lists have no complete entry in the hook library"
                      + (" (" + ", ".join(missing[:12]) + (", ..." if len(missing) > 12 else "") + "); describe_cards writes them before a game" if missing else ""))
        self.cleared = -1  # how long the journal was when the turn so far was last audited because a player stood to lose
        self.nudged: dict[tuple[int, int], int] = {}  # (table turn, seat): times it was asked despite its policy, in someone's big turn
        self.overridden: set[int] = set()             # seats about to be asked only because of that
        self.pending: dict | None = None               # an audit being asked while the next turn is played
        self.background = None                         # the thread that asks it, while the game runs
        self.greeted: set[int] = set()  # permanents whose controller has had its chance to see to them on someone else's turn
        self.arrived: dict[int, list[str]] = {}  # per seat, the permanents it is about to be woken to see to
        self.windows: dict = {}  # (table turn, step) -> the seats that said they would act in that empty-stack window
        self.stamped: list = [None]  # what the battlefield looked like when power and toughness were last worked out
        self.report: dict = {"directory": str(self.directory.path), "seed": self.seed, "seats": self.names, "stopped": None,
                        "rulings": list((self.earlier or {}).get("rulings", [])), "talk": list((self.earlier or {}).get("talk", [])),
                        "triage": list((self.earlier or {}).get("triage", [])), "refreshes": list((self.earlier or {}).get("refreshes", [])),
                        "wakes": list((self.earlier or {}).get("wakes", [])), "audits": list((self.earlier or {}).get("audits", [])),
                        "earlier_usage": [*(self.earlier or {}).get("earlier_usage", []), *([self.earlier["usage"]] if (self.earlier or {}).get("usage") else [])],
                        "undescribed_cards": (self.earlier or {}).get("undescribed_cards", missing)}

    @property
    def known_hooks(self) -> dict[str, list[dict]]:
        """What the hook library holds, by card name or token definition."""
        return self.hooks.known

    def holds_pen(self, seat: int) -> bool:
        return not self.table.awaiting_audit and seat in self.table.game.control.seats

    def tools_for(self, token: str):
        tools = self.current.get("tools")
        if tools is None or token != self.current.get("token"):
            return None

        def call(request_id: str, name: str, arguments: dict) -> dict:
            if name != "plan":
                return self.told(*self.one(request_id, name, arguments))
            plans = self.current["plans"]  # a request repeated (a retry over the wire) is answered as it was, and acts once
            if request_id not in plans:
                plans[request_id] = self.plan(request_id, arguments)
            return plans[request_id]
        return tools.definitions, call

    def one(self, request_id: str, name: str, arguments: dict, *, within: str | None = None) -> tuple[dict, bool]:
        """One call of the seat whose wake this is, and what needs no other player's full attention after it. Returns the
        result, and whether the pen left this seat and came straight back (nobody responded). Every call a player makes
        comes through here, a step of a plan included."""
        tools, me = self.current["tools"], self.current["seat"]
        first = _comes_first(self.table, me, name)
        if first is not None:
            # Asked for a step early: the call that brings its moment is made first, as an explicit call of its own.
            led, back = self.one(f"{request_id}:first", *first, within=within or name)
            if "error" in led or self.current["ended"] or self.table.game.control.detail.get("action") != name:
                return {**led, "refused": f"`{name}` was not made: `{first[0]}` was made first to reach it, and the table did not come to it."}, back
            result, back = self.one(request_id, name, arguments, within=within)
            return {**result, **({"log": [*led.get("log", []), *result.get("log", [])]} if "log" in result else {})}, back
        result = tools.call(request_id, name, arguments, within=within)
        if name == "say" and result.get("ok") and arguments.get("to") and self.current["replies"] < _REPLIES_PER_WAKE:
            self.current["replies"] += 1
            try:
                result = {**result, "replies": self.table_talk(me, str(arguments.get("text", "")), arguments["to"])}
            except RunnerError:
                pass  # talk is a courtesy: a failed question must not cost the speaker its turn
        back = False
        if not self.holds_pen(me) and not self.current["ended"]:
            # The pen has left this seat. A new session costs seconds of start-up and a fresh read of
            # everything, so first do what needs no other player's full attention: if nobody responds
            # and the pen comes straight back, this wake simply carries on.
            try:
                back = self.settle(me) == "yours"
            except RunnerError:
                back = False  # a failed respond-or-pass question; the main loop will meet it again and report it
            if not back:
                self.table.close_wake(self.current["wake"])
                self.current["ended"] = True
        return result, back

    def told(self, result: dict, back: bool, *, planned: bool = False) -> dict:
        """A result as the player reads it: with the table as it now stands when the wake carries on (after a plan, or
        when the pen left and came straight back), and with the word to stop when the table is no longer waiting."""
        me = self.current["seat"]
        if self.current["ended"]:
            return {**result, "wake": "The table is no longer waiting for you. Stop calling tools and give your summary."} \
                if "pen" in result or planned else result
        if not (back or planned):
            return result
        control = self.table.game.control
        why = control.detail.get("action", control.kind)
        result = {**result, "pen": {"kind": why, "seats": control.seats},
                  "carry_on": ("The table is waiting for you: " if planned else "Nobody else acted and the table is waiting for you again: ")
                              + f"{_WHY.get(why, why)}{_arithmetic(self.table, me)} Here is the table as it now stands.", "news": self.news(me),
                  "table": self.briefing(me, known=self.current["shown"])}  # the cards it was briefed on are in its session already
        self.current["shown"] |= self.shown(me)
        self.seen[me] = len(self.table.events)
        return result

    def plan(self, request_id: str, arguments: dict) -> dict:
        """A list of calls made one after another for the seat whose wake this is (see `tools.plan`)."""
        tools, me = self.current["tools"], self.current["seat"]
        record, steps = tools.begin_plan(arguments), arguments.get("steps")
        wrong = plans.problem(steps, STEP_TOOLS)
        if wrong is not None:
            record["error"] = "bad_plan"
            return {"error": {"code": "bad_plan", "message": f"That is not a plan: {wrong}. Nothing was done."}}
        result = plans.run(self.table, me, steps, lambda index, tool, args: self.one(f"{request_id}:{index}", tool, args, within="plan")[0],
                           lambda: not self.current["ended"])
        record["plan"] = result["plan"]
        return self.told(result, False, planned=True)

    def when(self) -> str:
        return brief.when(self.table, self.names)

    def hand_facts(self, seat: int) -> str:
        return brief.hand_facts(self.table, self.database, self.decks[seat], seat)

    def reference(self, seat: int, view: dict | None = None) -> list[str]:
        return brief.reference(self.table, self.database, seat, view)

    def shown(self, seat: int) -> set[str]:
        return brief.shown(self.table, self.database, seat)

    def briefing(self, seat: int, *, known: set[str] | None = None) -> str:
        return brief.briefing(self.table, self.database, self.names, seat, known=known)

    def news(self, seat: int) -> str:
        return brief.news(self.table, seat, self.seen[seat])

    def ask_all(self, prompts: dict[int, str], schema: dict, *, quick: bool = False, thorough: frozenset[int] | set[int] = frozenset()) -> list:
        """One question, no tools, to several seats at the same time: (seat, reply) for each. Every such
        question in a game comes through here. The caller builds the prompts, in this thread: the card
        database is not for several threads at once. `quick` asks the seats' triage runners,
        except for the seats in `thorough`, whose answer matters enough to be thought through."""
        if not prompts:
            return []

        def runner(seat: int):
            return self.roles.of("triage" if quick and seat not in thorough else "seat", seat)
        with ThreadPoolExecutor(max_workers=len(prompts)) as pool:
            return list(pool.map(lambda seat: (seat, runner(seat).ask(self.systems[seat], prompts[seat], schema=schema)), prompts))

    def rule_zero(self, seat: int) -> str:
        return brief.rule_zero(self.names, self.decks, self.primers, seat)

    def big_turn(self, seat: int) -> bool:
        """Whether to ask a seat whose standing policy says not to: another player has cast three or more spells this turn,
        and this seat holds an answer it could cast. At most twice in a turn. A policy set at the end of one's own turn
        cannot foresee a combo turn, and the answer held for "a real threat" goes unused through it."""
        game = self.table.game
        if game.turn.active == seat or game.turn.casts.get(game.turn.active, 0) < 3 or self.nudged.get((game.turn.number, seat), 0) >= 2:
            return False
        if not self.instants(seat):
            return False
        self.nudged[(game.turn.number, seat)] = self.nudged.get((game.turn.number, seat), 0) + 1
        self.overridden.add(seat)
        return True

    def instants(self, seat: int) -> list[str]:
        """The cards in hand this seat could cast right now at instant speed, by the table's count of its mana."""
        lookup = self.table.card_lookup or (lambda _: None)
        return [a["name"] for a in self.table.affordable(seat)
                if "Instant" in (lookup(a["name"]) or {}).get("types", []) or "Flash" in (lookup(a["name"]) or {}).get("keywords", [])]

    def triage(self, seats: list[int]) -> dict[int, bool]:
        """Ask several seats at once, each with one question and no tools, whether they want to
        respond to what is on the stack. Most answers are no, and a no costs seconds, not a wake.
        One answer can cover the whole stack, and the rest of the turn, so that a chain of
        triggers is one question and not one per trigger."""
        game = self.table.game
        top = game.stack[-1]
        # A seat that holds an answer it could cast is asked to think it through, not at the triage runner's low effort.
        # Miirym's pilot, holding Chaos Warp, said no ten times in a row during Obeka's 122-action turn, "holding it for a
        # real threat", while Obeka's extra upkeeps stole the Dragons that killed Miirym three turns later.
        held = {seat: self.instants(seat) for seat in seats}

        def weigh(seat: int) -> str:
            if not held[seat]:
                return ""
            active = game.turn.active
            despite = (" The table asks you despite your standing policy, because this is a big turn and you hold an answer."
                       if seat in self.overridden else "")
            return (f"\nYou could cast now: {', '.join(held[seat])}.{despite} It is {self.names[active]}'s turn, and they have cast "
                    f"{game.turn.casts.get(active, 0)} spell(s) in it so far. Before you pass, ask who is winning if this resolves and the "
                    "rest of this turn goes the way it is going. An answer saved \"for a real threat\" is wasted if the real threat is "
                    "this turn.")

        def question(seat: int) -> str:
            items = [f"  {n}. {self.names[item.controller]}'s {item.source_name}" + (f": {item.text}" if item.text else "")
                     + ("" if item.id in self.waived[seat] else "  (new since you were last asked)")
                     for n, item in enumerate(reversed(game.stack), 1)]
            return (f"{self.names[top.controller]}'s {top.source_name} is on top of the stack and you have priority. The stack, top first:\n"
                    + "\n".join(items) + "\nDo you want to respond now, before the top item resolves, by casting a spell or "
                    "activating an ability? Answer respond=false to pass; answer respond=true only if you would actually act "
                    "now, and you will then be woken to do it. If you pass, `ask_again` says what happens as this stack "
                    "resolves: false means you will let everything now on the stack resolve, and the table passes for you "
                    "until something new is added; true means you want to be asked again before each lower item resolves. "
                    "If you would respond to nothing at all before your next turn (you are tapped out, or hold nothing you "
                    "could use), also set `policy` to \"pass_always\", or to \"pass_unless_targeted\" to be asked only "
                    "about things that target you or what you control." + weigh(seat))
        prompts = {seat: f"{self.when()} {question(seat)}\n\n"
                         f"{self.news(seat)}\n\n{self.briefing(seat)}" for seat in seats}

        self.overridden -= set(seats)
        replies = self.ask_all(prompts, _TRIAGE, quick=True, thorough={seat for seat in seats if held[seat]})
        answers = {}
        for seat, reply in replies:
            data = reply.data or {}
            answers[seat] = bool(data.get("respond"))
            if not answers[seat]:  # asked again by default: a player who says nothing about the rest has only passed once
                self.waived[seat] = {top.id} if data.get("ask_again", True) else {item.id for item in game.stack}
                if data.get("policy") in ("ask_everything", "pass_unless_targeted", "pass_always"):
                    self.table.act(seat, "set_response_policy", {"policy": data["policy"]})
            record = {"turn": game.turn.number, "seat": seat, "respond": answers[seat], "why": data.get("why", ""),
                      "about": top.source_name, "stack": len(game.stack), "ask_again": bool(data.get("ask_again", True)),
                      "policy": data.get("policy"), "seconds": round(reply.seconds, 1), **({"holding": held[seat]} if held[seat] else {})}
            self.report["triage"].append(record)
            self.directory.append(f"transcript-seat-{seat}.jsonl", {"kind": "triage", **record})
        self.echo(f"turn {game.turn.number} {game.turn.step}: response to {top.source_name}: "
             + ", ".join(f"{self.names[s]} {'RESPONDS' if a else 'passes'}" for s, a in answers.items()))
        return answers

    def opening_hands(self, server: McpServer) -> None:
        """Every seat decides on its opening hand at the same time, with one question and no tools:
        the decisions are independent, and four sessions one after another took minutes before turn 1.
        A seat whose answer the table refuses gets an ordinary wake instead."""
        while self.table.game.control.kind == "setup":
            for seat in [s for s in self.table.game.control.seats if s in self.passive]:
                self.table.act(seat, "keep")
            deciding = list(self.table.game.control.seats) if self.table.game.control.kind == "setup" else []

            def question(seat: int) -> str:
                taken = self.table.game.seats[seat].mulligans
                return (f"The game is about to begin. You are number {self.table.game.turn_order_from(self.table.game.turn.active).index(seat) + 1} of "
                        f"{self.count} in turn order. This is your opening hand, after {taken} mulligan(s). Keep it (keep=true) or mulligan "
                        "(keep=false): a mulligan shuffles it away and draws seven new cards. The first mulligan is free; for each one "
                        f"after that you put a card on the bottom when you keep. If you keep this hand you owe {max(0, taken - 1)}: list "
                        f"exactly that many handles in `bottom`. {self.hand_facts(seat)}\n\n{self.briefing(seat)}")
            prompts = {seat: question(seat) for seat in deciding}  # built here: the card database is not for several threads at once

            replies = self.ask_all(prompts, _OPENING)
            for seat, reply in replies:
                data, started = reply.data or {}, len(self.table.events)
                result = self.table.act(seat, "mulligan") if data.get("keep") is False else self.table.act(seat, "keep", {"bottom": data.get("bottom") or []})
                self.echo(f"turn 0 setup: {self.names[seat]} {'mulligans' if data.get('keep') is False else 'keeps'}: {data.get('why', '')}")
                entry = {"seat": seat, "turn": 0, "kind": "mulligan", "summary": data.get("why", ""), "events": [started, len(self.table.events)],
                         "tool_calls": 0, "tool_errors": [], "forced": None, "seconds": round(reply.seconds, 1),
                         "estimated_cost_usd": reply.estimated_cost_usd}
                self.report["wakes"].append(entry)
                self.directory.append(f"transcript-seat-{seat}.jsonl", {**entry, "calls": []})
                if "error" in result:
                    self.wake(server, seat, "mulligan")
                    if seat in self.table.game.control.seats and len(self.table.events) == started:
                        # Still undecided, and nothing it tried was accepted: keep for it, so that a game always starts.
                        hand = self.table.view(seat)["seats"][seat]["hand"]["cards"]
                        self.table.act(seat, "keep", {"bottom": [c["handle"] for c in hand[:max(0, self.table.game.seats[seat].mulligans - 1)]]})
                        self.report["wakes"][-1]["forced"] = "the driver kept the hand and chose what went on the bottom"
                self.seen[seat] = len(self.table.events)

    def table_talk(self, speaker: int, text: str, to: list) -> list[dict]:
        """A player has spoken to others by name. Each is asked at once, with no tools, what it says
        back, so that a deal can be struck before the speaker acts and not a round later."""
        game = self.table.game
        asked = [s for s in dict.fromkeys(to) if isinstance(s, int) and 0 <= s < self.count and s != speaker and game.seats[s].status == "alive"
                 and s not in self.passive]
        prompts = {seat: (f"{self.when()} {self.names[speaker]} has just said to you, at the table: \"{text}\" You are not acting now, only "
                          "talking. Say what serves you: agree, refuse, bargain, bluff, point at the real threat. Deals are not "
                          f"binding. Leave `reply` empty to stay silent.\n\n{self.news(seat)}\n\n{self.briefing(seat)}") for seat in asked}

        answers = self.ask_all(prompts, _REPLY)
        said = []
        for seat, reply in answers:
            words = str((reply.data or {}).get("reply", "")).strip()
            record = {"turn": game.turn.number, "seat": seat, "to": speaker, "asked": text, "reply": words, "seconds": round(reply.seconds, 1)}
            self.report["talk"].append(record)
            self.directory.append(f"transcript-seat-{seat}.jsonl", {"kind": "reply", **record})
            if words and "error" not in self.table.act(seat, "say", {"text": words, "to": [speaker]}):
                said.append({"from": self.names[seat], "seat": seat, "text": words})
        self.echo(f"turn {game.turn.number} {game.turn.step}: {self.names[speaker]} spoke to {', '.join(self.names[s] for s in asked)}; "
             f"{len(said)} answered")
        return said

    def waiting_triggers(self, seat: int) -> bool:
        """The table is waiting for this seat's triggers and the seat has no session open. Most triggers need no
        session: they do not apply, or what they do can be said in the few operations the table carries out
        itself. One question, no tools: decline it, give its effect as a script, or ask to be woken. Returns
        False when a wake is needed after all (a target, a choice, an answer the table refused)."""
        view = self.table.view(seat)
        mine = [t for t in view["waiting_triggers"] if t["seat"] == seat]
        listed = "\n".join([*(scripting.line(t) for t in mine), brief.set_off(self.table)])
        question = (f"{self.when()} The table is waiting for your triggered abilities:\n{listed}\nFor each, answer with its handle in `pending` and "
                    "one `action`. \"decline\": it did not really trigger (check its own text against what happened: the table offers a trigger "
                    "on what it saw, and cannot read a condition), or it is a \"may\" you do not want; say why in `because`. "
                    "\"script\": only for a trigger marked \"script: yes\", when it applies, leaves nothing to choose, and these "
                    "operations say ALL it does; give them in "
                    "`script` and the table puts it on the stack and resolves it for you: counters {on, kind, delta}; life {who, delta}; "
                    "draw {who, count}; mill {who, count}; create_token {token: {name, types, power, toughness, text}, count}; move {what, "
                    "to}; tap {what}; untap {what}; delay {step, text, script}. `what` is \"self\" (the permanent the ability is on); `on` is "
                    "\"self\", \"each_creature_you_control\", \"each_other_creature_you_control\" or a player; a player (`who`) is \"you\", "
                    "\"each_opponent\", \"each_player\" or, for a trigger about one thing, \"that_player\" (who lost the life, was dealt the "
                    "damage, cast the spell); a `count` may be \"that_many\" and a `delta` \"that_many\" or \"minus_that_many\" for the amount "
                    "it was about; `to` is battlefield, graveyard, exile, hand or command. A script that turns out to do nothing is handed back "
                    "to you to resolve by hand. \"wake\": anything else "
                    "(a target, a choice, a card to look at, an effect these operations cannot say): you are woken to do it by hand. If "
                    "in doubt, \"wake\". For a trigger that says it triggered several times, `times` says how many go on the stack.")
        (_, reply), = self.ask_all({seat: f"{question}\n\n{self.news(seat)}\n\n{self.briefing(seat)}"}, _TRIGGERS, quick=True)
        answers = {a.get("pending"): a for a in (reply.data or {}).get("triggers", []) if isinstance(a, dict)}
        record = {"turn": self.table.game.turn.number, "seat": seat, "respond": False, "about": "its waiting triggers", "stack": len(self.table.game.stack),
                  "why": "; ".join(f"{a.get('action')}: {a.get('because', '')}" for a in answers.values())[:300], "seconds": round(reply.seconds, 1)}
        self.report["triage"].append(record)
        self.directory.append(f"transcript-seat-{seat}.jsonl", {"kind": "triage", **record, "answers": list(answers.values())})
        self.echo(f"turn {self.table.game.turn.number} {self.table.game.turn.step}: {self.names[seat]}'s triggers: "
             + (", ".join(str(a.get("action")) for a in answers.values()) or "no answer"))
        for trigger in mine:
            answer = answers.get(trigger["handle"], {})
            if answer.get("action") == "decline":
                result = self.table.act(seat, "skip_trigger", {"pending": trigger["handle"], "because": answer.get("because") or "declined"})
            elif answer.get("action") == "script" and answer.get("script") and scripting.refusal(trigger["text"], answer["script"]) is None:
                result = {}
                for _ in range(max(1, min(int(answer.get("times") or 1), trigger.get("count", 1)))):
                    result = self.table.act(seat, "add_trigger", {"pending": trigger["handle"], "script": answer["script"]})
                    if "error" in result:
                        break
                still = next((t for t in self.table.view(seat)["waiting_triggers"] if t["handle"] == trigger["handle"]), None)
                if "error" not in result and still is not None and self.table.game.control.kind == "triggers":
                    result = self.table.act(seat, "skip_trigger", {"pending": trigger["handle"], "because": "the rest of them do nothing more"})
            else:
                return False
            if "error" in result:
                return False
        self.seen[seat] = len(self.table.events)
        return True

    def window(self, seats: list[int], situation: str) -> set[int]:
        """Ask several seats at once whether they would act now, with the stack empty on another player's
        turn. Without this nobody could ever kill an attacker, play a combat trick after blocks, or
        flash something in at the end of turn: the driver passes for everyone when nothing is on the stack."""
        game = self.table.game
        question = (f"It is {self.names[game.turn.active]}'s {game.turn.step} step, the stack is empty, and you have priority. {situation} Do you "
                    "want to act now, at instant speed: cast an instant or a card with flash, or activate an ability? Answer "
                    "act=false to pass. Answer act=true only if you would actually do it now; you will then be woken to do it.")
        prompts = {seat: f"{self.when()} {question}\n\n{self.news(seat)}\n\n{self.briefing(seat)}" for seat in seats}

        replies = self.ask_all(prompts, _WINDOW, quick=True)
        acting = set()
        for seat, reply in replies:
            data = reply.data or {}
            acting |= {seat} if data.get("act") else set()
            record = {"turn": game.turn.number, "seat": seat, "respond": bool(data.get("act")), "why": data.get("why", ""),
                      "about": f"{game.turn.step} window", "stack": 0, "seconds": round(reply.seconds, 1)}
            self.report["triage"].append(record)
            self.directory.append(f"transcript-seat-{seat}.jsonl", {"kind": "triage", **record})
        self.echo(f"turn {game.turn.number} {game.turn.step}: a chance to act: "
             + ", ".join(f"{self.names[s]} {'ACTS' if s in acting else 'passes'}" for s, _ in replies))
        return acting

    def wake(self, server: McpServer, seat: int, kind: str, extra: str = "") -> None:
        token, handle = secrets.token_hex(16), self.table.open_wake(seat, kind)
        self.current.update(tools=SeatTools(self.table, seat, handle, database=self.database, rules=self.rules, opening=kind == "mulligan"), token=token, wake=handle,
                       seat=seat, ended=False, replies=0, shown=self.shown(seat), plans={})
        game = self.table.game
        self.windows.get((game.turn.number, game.turn.step), set()).discard(seat)
        if kind == "correction" and not extra:
            extra = _correction(game.control.detail)
        if kind == "priority" and not extra and self.arrived.get(seat):
            extra = brief.arrival(self.arrived.pop(seat))
        prompt = f"{self.when()} {extra or _WHY.get(kind, 'The table is waiting for you.')}{_arithmetic(self.table, seat)}\n\n{self.news(seat)}\n\n{self.briefing(seat)}"
        self.echo(f"turn {game.turn.number} {game.turn.step}: {self.names[seat]} ({kind}) ...")
        started = len(self.table.events)
        failed = None
        for pause in (30, 90, 180, None):
            try:
                reply = self.roles.wake(seat, kind).ask(self.systems[seat], prompt, tools=server.connection(
                    token, tuple(t["name"] for t in self.current["tools"].definitions)))
                break
            except RunnerError as error:
                if not transient(str(error)) or pause is None:
                    raise
                if any(not c["error"] and c["tool"] not in ("get_view", "get_log", "get_notes", "lookup_card", "lookup_rule", "plan")
                       for c in self.current["tools"].calls):
                    # It acted before the session failed. Asked again with the same prompt it would act from a board that has
                    # moved; so the wake ends as it stands, and the table, still waiting for this seat, wakes it with a fresh briefing.
                    failed = str(error)
                    reply = Reply(data=None, text=f"(The session failed after {len(self.current['tools'].calls)} tool call(s): {failed[:160]})")
                    self.echo(f"         {self.names[seat]}'s session failed on the API's side after acting; it will be woken again")
                    break
                self.echo(f"         {self.names[seat]}'s session failed on the API's side before acting ({str(error)[:100]}); again in {pause} s")
                time.sleep(pause)
        self.table.close_wake(handle)
        forced = None
        if failed is None and (self.holds_pen(seat) and self.table.game.control.kind != "setup" or (kind == "mulligan" and self.holds_pen(seat))):
            forced = _default_action(self.table, seat)  # it stopped while the table still waited for it
        self.seen[seat] = len(self.table.events)
        entry = {"seat": seat, "turn": game.turn.number, "kind": kind, "summary": reply.text, "events": [started, len(self.table.events)],
                 "tool_calls": self.current["tools"].round_trips, "tool_errors": [c for c in self.current["tools"].calls if c["error"]],
                 "forced": forced, "seconds": round(reply.seconds, 1), "estimated_cost_usd": reply.estimated_cost_usd}
        self.report["wakes"].append(entry)
        self.directory.append(f"transcript-seat-{seat}.jsonl", {**entry, "calls": self.current["tools"].calls})
        self.directory.write(f"notes-seat-{seat}.md", self.table.notes[seat])
        self.current.update(tools=None, token=None, wake=None)

    def owed(self) -> tuple | None:
        """After a resume: the snapshot the audit still owed would have begun from, or None if nothing is owed.
        A game can stop anywhere, and the second batch's second game stopped inside an audit, after the
        finding (Cyclonic Rift resolved against the wrong permanent) and before its correction. The resume
        then took its snapshot of the board as it found it, audited the nothing that had happened since,
        and released the turn. What is owed is everything that stands since the last release that stands."""
        events, gone = self.table.events, self.table.undone(self.table.events)
        since = max((e["n"] + 1 for e in events if e["tool"] == "release" and e["n"] not in gone),
                    default=next((e["n"] for e in events if e["turn"] >= 1), None))  # no audit yet: from the first turn's first event
        # A turn audited in the background was released before its verdict came. One whose verdict never came is owed too.
        checks = [json.loads(line) for line in (self.directory.path / "audits.jsonl").read_text(encoding="utf-8").splitlines() if line] \
            if (self.directory.path / "audits.jsonl").is_file() else []
        done = {c["events"][0] for c in checks if "kind" not in c and c.get("events")}
        unanswered = [c["events"][0] for c in checks if c.get("kind") == "deferred" and c["events"][0] not in done]
        if unanswered and since is not None:
            since = min(since, *unanswered)
        if since is None or not any(e["seat"] is not None and e["n"] not in gone for e in events[since:]):
            return None
        past = Table.replay(self.table.config, events[:since], card_lookup=self.table.card_lookup)
        return self.auditor.snapshot(past)

    def audit(self, server: McpServer, snapshot: tuple, *, losing: list[tuple[int, str]] | None = None, defer: bool = False) -> None:
        """`losing` are the seats the driver will remove once this audit is over, which is why it was called. The first
        game played with that audit had two findings that a player "has lost the game and is still listed as alive", and a
        correction opened for each that nobody could make: the auditor was looking at what the driver was about to do."""
        gone = self.table.undone(self.table.events)
        unit = [e for e in self.table.events[snapshot[2]:] if e["n"] not in gone]

        def needs_no_audit(event: dict) -> bool:
            """Nothing here for a rules check to find: talk and passing; and what the table itself has
            verified, where the card involved needs nothing written down for later. That is a land or a
            permanent spell the table accepted without a warning or a `because` (timing, zone and payment
            checked), whose card either does nothing but tap for mana or have keywords, or is already in
            the hook library with every trigger as a pattern; and combat declared without a `because` and
            dealt as the table worked it out."""
            tool, args = event["tool"], event["args"]
            if event["seat"] is None or event["seat"] in self.passive or not event["public"] or tool in ("pass_priority", "say", "write_notes", "keep", "mulligan"):
                return True
            if event["lints"] or args.get("because"):
                return False
            if tool in ("declare_attackers", "declare_blockers"):
                return True
            if tool == "combat_damage":
                return bool(args.get("as_proposed")) and not args.get("then")
            named = re.search(r" plays (.+) from .+'s hand(?: \(|\.)", event["public"][0]) if tool == "play_land" else \
                re.search(r" casts (.+?) from .+'s (?:hand|command)(?: targeting|,|\.| \[)", event["public"][0]) if tool == "cast" else None
            card = self.database.find(named[1]) if named else None
            if card is None or (tool == "cast" and (args.get("resolves") != "auto_permanent" or args.get("targets") or args.get("x") is not None
                                                    or (args.get("payment") or {}).get("note"))):
                return False
            return _needs_nothing_written(card, self.known_hooks)
        if all(needs_no_audit(e) for e in unit):
            return
        actions = sum(1 for e in unit if e["seat"] is not None and e["tool"] not in ("pass_priority", "say", "write_notes", "set_response_policy"))
        note = ("The table is about to remove " + "; ".join(f"{self.names[seat]} ({reason})" for seat, reason in losing) + " from the game as a state-based "
                "action. Nothing brings a player back, so the turn so far is checked first: say whether what led to it was played correctly. Do not "
                "report that they are still in the game; that is what happens next.") if losing else ""
        prompt, end, turn = self.auditor.prompt(self.table, snapshot, note=note, incomplete=self.incomplete()), len(self.table.events), self.table.game.turn.number
        if defer and self.can_defer():
            # Between turns, and nothing arrived this turn that the next may need described first: the next turn starts at
            # once, and the verdict is applied when it comes. An audit was a fifth of a game, every second of it waited for.
            self.pending = {"future": self.background.submit(self.auditor.ask, prompt), "snapshot": snapshot, "unit": unit, "end": end, "turn": turn}
            self.directory.append("audits.jsonl", {"kind": "deferred", "turn": turn, "events": [snapshot[2], end]})
            self.echo(f"         auditing {actions} actions while play goes on ...")
            return
        self.echo(f"         auditing {actions} actions ...")
        verdict, reply = self.auditor.ask(prompt)
        if defer and self.background is not None:
            verdict = {**verdict, "waited_for": self.undescribed()}  # what kept it from the background, for tuning that
        self.apply_verdict(server, verdict, reply, snapshot=snapshot, unit=unit, end=end, turn=turn, losing=losing)

    def can_defer(self) -> bool:
        """Whether this turn's audit can run while the next one is played: no permanent that arrived this turn is one the
        auditor has yet to write hooks for, so no trigger of the next turn waits on its description."""
        return self.audit_every == "turn" and self.background is not None and not self.undescribed()

    def undescribed(self) -> list[str]:
        """The permanents that arrived this turn that the audit still owes hooks: what keeps it from the background. Not owed
        any: a permanent whose text has nothing a hook could say (a land that enters tapped, a token with flying); and one
        that took its hooks from the library as it arrived, all its triggers among them. The audit of such a turn finds
        what was played wrongly just the same, a little later; what it could not do later is describe a card in time."""
        game, found = self.table.game, []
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
        return self.hooks.owes_nothing(obj, self.table.game.ledger)

    def incomplete(self) -> dict[str, str]:
        """The permanents whose hooks, as the library holds them, are fewer than the triggers in their card's text: by public
        handle, with what is missing, for the auditor to write them again."""
        game = self.table.game
        return {self.table.handles[None].of("c", obj.id): lacks for obj in (game.objects[i] for i in game.battlefield) if (lacks := self.hooks.lacks(obj))}

    def settle_audit(self, server: McpServer, *, wait: bool) -> bool:
        """Apply a deferred audit's verdict if it has come, or with `wait` once it comes. Only where the table can stop: at
        a checkpoint, where a player would have priority (the table is stopped there for it), or at the end of the game,
        where nothing can be corrected. Returns whether it was applied."""
        pending = self.pending
        if pending is None or (not wait and not pending["future"].done()):
            return False
        control = self.table.game.control.kind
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
            self.table.checkpoint()
        self.apply_verdict(server, verdict, reply, snapshot=pending["snapshot"], unit=pending["unit"], end=pending["end"], turn=pending["turn"],
                           late=True)
        if stopped and self.table.awaiting_audit:
            self.table.release()
        return True

    def apply_verdict(self, server: McpServer, verdict: dict, reply, *, snapshot: tuple, unit: list[dict], end: int, turn: int,
                      losing: list[tuple[int, str]] | None = None, late: bool = False) -> None:
        """What an audit found, put into effect: hooks, stamps, missed triggers, answered disputes and corrections."""
        if losing:  # whatever the note said: a finding that the player about to go has not gone yet is no finding
            leaving = {seat for seat, _ in losing}
            verdict["findings"] = [f for f in verdict.get("findings", []) if not (f.get("kind") == "sba" and f.get("seat") in leaving)]
            verdict["verdict"] = "findings" if any(f.get("kind") in SERIOUS for f in verdict["findings"]) else "ok"
        record = {"turn": turn, "events": [snapshot[2], end], **verdict, "seconds": round(reply.seconds, 1), **({"late": True} if late else {})}
        self.report["audits"].append(record)
        self.directory.append("audits.jsonl", record)
        if verdict.get("hooks"):
            counts: dict[tuple, int] = {}
            for hook in verdict["hooks"]:
                hook.pop("scripted", None)  # trust is the driver's to give, never the auditor's to claim
                source = self.table.game.objects.get(self.table.handles[None].resolve("c", hook.get("handle")) or -1)
                if source is None or not hook.get("script"):
                    continue
                name = _library_key(source)
                known = next((h for h in self.known_hooks.get(name, []) if _hook_key(h) == _hook_key(hook)), {})
                times = (known.get("script_seen", 0) if known.get("script") == hook["script"] else 0) + 1
                counts[(name, _hook_key(hook))] = times
                hook["scripted"] = _script_trusted(_printed(source, self.database), {**hook, "script_seen": times, "script_revoked": known.get("script_revoked")})
            try:
                self.table.apply_hooks(verdict["hooks"])
            except ValueError as error:
                record["hooks_error"] = str(error)
            fresh: dict[str, list[dict]] = {}
            described = {self.table.handles[None].resolve("c", h.get("handle")) for h in verdict["hooks"]}
            for entry in self.table.game.ledger:  # the cards this audit described, as the ledger now holds them: one set each
                source = self.table.game.objects.get(entry.get("source"))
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
                source = next(o for o in self.table.game.objects.values() if o.id in described and _library_key(o) == name)
                card = _printed(source, self.database)
                own = f"{source.name}\n{card.text if card else (source.token or {}).get('text', '')}"
                named = [who for hook in fresh[name] if (who := _names_a_player(hook, self.names, own))]
                if named:
                    del fresh[name]
                    record.setdefault("hooks_refused", []).append(f"{source.name}: its hooks name {named[0]}; the library keeps what it had")
            self.known_hooks.update(fresh)
            self.hooks.remember(fresh)
        for finding in verdict.get("findings", []):
            # One finding against a scripted resolution and the script is never trusted again, in this game or a later one.
            told = self.table.events[finding["event"]]["public"] if isinstance(finding.get("event"), int) and 0 <= finding["event"] < len(self.table.events) else []
            for line in told:
                # Only a finding that the resolution itself was wrong. A trigger somebody missed at the same event is not the
                # script's doing, and a script its player gave for one resolution is in no library: the second batch's second
                # game died here looking up "a triggered ability", the name a delayed trigger went by.
                blamed = line.split(" (")[0]
                if " resolves by script" in line and finding.get("kind") in ("illegal", "misresolved") and blamed in self.known_hooks:
                    for hook in self.known_hooks[blamed]:
                        hook["script_revoked"] = True
                    self.echo(f"         the script for {blamed} is revoked: {finding['summary'][:120]}")
                    for obj in [o for o in self.table.game.objects.values() if o.zone == "battlefield" and _library_key(o) == blamed]:
                        self.table.rewrite_hooks(self.table.handles[None].of("c", obj.id), _absolute(self.known_hooks[blamed], obj, self.database))
                    self.hooks.remember({blamed: self.known_hooks[blamed]})
        self.table.apply_computed(verdict.get("computed") or [])
        self.stamped[0] = _characteristics_print(self.table)
        actors = [e["seat"] for e in unit if e["seat"] is not None]
        at_fault: dict[int, list[tuple[str, dict]]] = {}
        for finding in verdict.get("findings", []):
            seat = finding.get("seat")
            seat = seat if isinstance(seat, int) and 0 <= seat < self.count and self.table.game.seats[seat].status == "alive" else None
            if finding["kind"] == "trigger":
                self.flag_missed(finding)
            if finding["kind"] == "trigger" and seat is not None:
                self.table.queue_trigger(seat, finding["summary"])
            elif finding["kind"] in SERIOUS and finding["kind"] != "trigger":
                seat = seat if seat is not None else (actors[-1] if actors else None)
                if seat is not None:
                    at_fault.setdefault(seat, []).append((f"{finding['summary']} Basis: {finding['basis']} What should happen: {finding['fix']}", finding))
        if self.table.game.control.kind != "audit":
            return  # the game is over: nothing can be put right, and the findings stand in the record
        for answer in verdict.get("disputes") or []:
            raised = self.table.events[answer["event"]] if 0 <= answer.get("event", -1) < len(self.table.events) else None
            if raised is not None and raised["tool"] == "dispute":
                self.table.answer_dispute(raised["seat"], answer["upheld"], answer["answer"])
        for seat, problems in at_fault.items():
            # A finding whose fix the auditor wrote as mutations the table accepts is put to the seat as one question, and made
            # for it on a yes. Thirteen corrections in one game were thirteen sessions, most of them to type in what the
            # auditor had already said exactly. Only what is contested, or has no such fix, opens a session.
            given = [finding.get("fix_mutations") or None for _, finding in problems]
            refused = fixes.dry_run(self.table, seat, [fix for fix in given if fix])[1] if any(given) else []
            why = iter(refused)
            exact = [(text, finding) for (text, finding), fix in zip(problems, given, strict=True) if fix and next(why) is None]
            if any(refused):
                record["fixes_refused"] = [r for r in refused if r]  # why a fix the auditor wrote was not offered
            by_hand = [text for text, finding in problems if (text, finding) not in exact]
            if exact and not self.offer_fix(seat, exact):
                by_hand = [text for text, _ in problems]
            if self.table.game.control.kind == "correction":
                self.correct(server, seat, snapshot[2])  # an accepted fix the table then refused: what is left of it is made by hand
                by_hand = [text for text, finding in problems if (text, finding) not in exact]
            if by_hand and self.table.game.control.kind == "audit":
                self.table.open_correction(seat, " | ".join(by_hand))
                self.correct(server, seat, snapshot[2])

    def correct(self, server: McpServer, seat: int, since: int) -> None:
        """A correction is open for this seat: it is woken to make it or to contest it, and a contest is ruled on."""
        self.wake(server, seat, "correction")
        if self.table.game.control.kind == "dispute":
            self.adjudicate(since)
            if self.table.game.control.kind == "correction":
                self.wake(server, seat, "correction")  # the judge agreed there was a problem: no appeal this time
        if self.table.game.control.kind == "correction":
            self.table.act(seat, "finish_step")

    def offer_fix(self, seat: int, exact: list[tuple[str, dict]]) -> bool:
        """Put the auditor's fixes to the seat they are for, with one question and no tools: accept, and the table makes
        them as that seat's correction, each an `act` with the finding as its reason; or not, and the seat is woken to
        contest or to correct by hand. Returns whether they were accepted and made."""
        listed = "\n".join(f"- {text}\n  The fix, as changes to the table: {json.dumps(finding['fix_mutations'], ensure_ascii=False)}" for text, finding in exact)
        question = (f"{self.when()} The rules auditor found a problem with what you did, and has written down exactly how to put the table right:\n"
                    f"{listed}\nAnswer accept=true and the table makes exactly these changes for you, at once. Answer accept=false only if you "
                    "are sure the auditor is wrong, or that these changes are not what should happen: you are then woken to contest the finding "
                    "before a judge, or to correct the table yourself. The auditor does raise false alarms, and a wrong correction damages the "
                    "game as much as a missed one.")
        (_, reply), = self.ask_all({seat: f"{question}\n\n{self.news(seat)}\n\n{self.briefing(seat)}"}, _FIX)
        data = reply.data or {}
        accepted = bool(data.get("accept"))
        entry = {"turn": self.table.game.turn.number, "seat": seat, "respond": not accepted, "why": data.get("why", ""), "about": "the auditor's fix",
                 "stack": len(self.table.game.stack), "seconds": round(reply.seconds, 1)}
        self.report["triage"].append(entry)
        self.directory.append(f"transcript-seat-{seat}.jsonl", {"kind": "triage", **entry, "fixes": [finding["fix_mutations"] for _, finding in exact]})
        self.echo(f"         {self.names[seat]} {'accepts' if accepted else 'does not accept'} the auditor's fix: {data.get('why', '')[:120]}")
        if not accepted:
            return False
        self.table.open_correction(seat, " | ".join(text for text, _ in exact))
        for _, finding in exact:
            made = self.table.act(seat, "act", {"mutations": fixes.for_seat(self.table, seat, finding["fix_mutations"]),
                                                "because": f"the auditor's fix, accepted: {finding['summary']}"[:400]})
            if "error" in made:
                return False  # tried on a copy a moment ago, so this is not expected; the correction stays open, to be made by hand
        self.table.act(seat, "finish_step")
        self.seen[seat] = len(self.table.events)
        return True

    def last_audit(self, snapshot: tuple) -> None:
        """The stretch that ended the game, checked like any other. It never was: the loop stopped the moment somebody had
        won, so the one turn that decided the game went unread. In the second batch that was a 78-action turn that took three
        players from over thirty life each, with a dispute in it that nobody answered. Nothing can be corrected in a game
        that is over, so the report says whether the ending stands, and what is held against it."""
        gone = self.table.undone(self.table.events)
        unit = [e for e in self.table.events[snapshot[2]:] if e["n"] not in gone]
        if not any(e["seat"] is not None and e["tool"] not in ("pass_priority", "say", "write_notes", "set_response_policy") for e in unit):
            self.report["ending"] = "stands: everything up to the last loss had been audited before it was applied"
            return
        self.echo(f"         auditing the {len(unit)} events that ended the game ...")
        verdict, reply = self.auditor.audit(self.table, snapshot, incomplete=self.incomplete())
        record = {"turn": self.table.game.turn.number, "events": [snapshot[2], len(self.table.events)], **verdict, "seconds": round(reply.seconds, 1),
                  "final": True}
        self.report["audits"].append(record)
        self.directory.append("audits.jsonl", record)
        held = [f for f in verdict.get("findings", []) if f.get("kind") in SERIOUS]
        self.report["ending"] = ("contested: " + " | ".join(f["summary"] for f in held)) if held else "stands: the stretch that ended the game was audited"
        self.echo(f"         the ending {self.report['ending'][:200]}")

    def flag_missed(self, finding: dict) -> None:
        """A missed trigger of a permanent whose hook for it is text alone: say so on the ledger, so that the next
        audit is asked for a pattern in place of being told the card is done."""
        game = self.table.game
        for obj in [game.objects[i] for i in game.battlefield]:
            mine = [e for e in game.ledger if e.get("source") == obj.id]
            bare = [e for e in mine if e.get("kind") == "event_trigger" and not e.get("on") and not e.get("missed")]
            if bare and obj.name.split(",")[0] in str(finding.get("summary", "")):
                hooks = [{**{k: v for k, v in e.items() if k != "source"}, **({"missed": True} if e in bare else {})} for e in mine]
                self.table.rewrite_hooks(self.table.handles[None].of("c", obj.id), hooks)

    def adjudicate(self, since: int) -> None:
        """A player has contested a finding. In the first real game nobody could, and two players gave
        up a card each to a false alarm about the free mulligan."""
        detail = dict(self.table.game.control.detail)
        self.echo(f"         {self.names[detail['seat']]} contests the finding; the judge is ruling ...")
        decision, reply = self.judge.rule(self.table, since)
        self.table.rule(decision["decision"], decision["explanation"], ruling=decision.get("ruling", ""), fix=decision.get("fix", ""))
        record = {"kind": "ruling", "turn": self.table.game.turn.number, "seat": detail["seat"], "finding": detail["finding"],
                  "objection": detail["objection"], **decision, "seconds": round(reply.seconds, 1)}
        self.report["rulings"].append(record)
        self.directory.append("audits.jsonl", record)
        self.echo(f"         the judge: {decision['decision']}. {decision['explanation']}")

    def refresh(self) -> None:
        """Work the creatures' power and toughness out again. Audits are a turn apart, and blocks are
        chosen on these numbers: in the first real game a 4/4 was blocked and dealt damage as a 3/3."""
        self.echo("         working out power and toughness before blocks ...")
        computed, reply = self.refresher.characteristics(self.table)
        self.table.apply_computed(computed)
        self.stamped[0] = _characteristics_print(self.table)
        record = {"turn": self.table.game.turn.number, "kind": "characteristics", "computed": computed, "seconds": round(reply.seconds, 1)}
        self.report["refreshes"].append(record)
        self.directory.append("audits.jsonl", record)

    def rehook(self) -> None:
        """Give a permanent that has just arrived the hooks the auditor wrote for that card before."""
        game = self.table.game
        for obj in [game.objects[i] for i in game.battlefield if i not in self.hooked]:
            self.hooked.add(obj.id)
            ready = None if obj.face_down else self.hooks.ready(obj)
            if not ready:
                continue  # nothing known of it, or known to need nothing
            hooks = [{**hook, "handle": self.table.handles[None].of("c", obj.id)} for hook in ready]
            try:
                self.table.apply_hooks(hooks)
            except ValueError:
                continue  # the next audit writes them afresh
            # It has already entered, and the table matched that event before these hooks existed: its own
            # "when this enters" is put in front of its controller now, unless the player has seen to it.
            seen_to = any(e["tool"] == "add_trigger" and e["args"].get("source") == obj.id for e in self.table.events[-40:])
            for hook in hooks:
                on = hook.get("on") or {}
                if hook.get("kind") == "event_trigger" and on.get("event") == "enters" and on.get("self") and not seen_to \
                        and obj.entered_turn == game.turn.number:
                    self.table.queue_trigger(obj.controller, f"{hook.get('text', '')} (because {obj.name} entered)")

    def played_out(self) -> bool:
        """Whether only seats nobody plays have turns left to take: a goldfish's last turn is nobody's to wait for."""
        game = self.table.game
        return game.turn.active in self.passive and all(s.turns_taken >= self.last_round for s in game.seats
                                                         if s.index not in self.passive and s.status == "alive")

    def settle(self, me: int | None = None) -> str:
        """Do everything that needs no full wake: release mid-turn checkpoints, pass for seats with
        nothing to respond to, ask the rest whether they respond. Returns why it stopped: "over",
        "stuck", "audit" (the table waits for one), "wake" (some seat must decide), or "yours" when
        called from inside seat `me`'s wake and the pen has come back to it."""
        while True:
            self.rehook()
            game = self.table.game
            if game.control.kind == "over" or game.seats[game.turn.active].turns_taken > self.last_round or self.played_out():
                return "over"
            lost = _must_lose(self.table)
            if lost and me is not None:
                return "wake"  # end this wake first: correcting the table kills open wakes
            if lost and self.audit_every == "turn" and game.control.kind == "priority" and self.cleared != len(self.table.events):
                return "loss"  # nothing brings a player back: what led here is audited, and corrected if need be, first
            if lost:
                # Losing the game is a state-based action the table can see for itself, and nobody
                # should receive priority first (rule 704.3). In the first real game two players sat
                # at -1 life while priority went round.
                self.table.patch([{"op": "eliminate", "seat": seat, "reason": reason} for seat, reason in lost],
                            "state-based action: " + "; ".join(f"{self.names[seat]} loses ({reason})" for seat, reason in lost))
                continue
            if self.table.awaiting_audit:
                # By default a turn is audited whole, before the next one begins: that is when its
                # hooks must exist. Checkpoints inside the turn are released at once.
                if self.audit_every == "checkpoint" or game.control.detail["resume"]["do"] == "next_turn":
                    return "audit"
                self.table.release()
                continue
            if game.control.kind == "dispute":
                return "dispute"  # only after a resume: a ruling normally follows the contest at once
            expected = self.table.expected()
            if not expected:
                return "stuck"
            seat, kind = expected[0]
            if seat in self.passive:
                if _default_action(self.table, seat) is None:
                    return "stuck"
                continue
            quiet_step = seat == game.turn.active and game.turn.step in ("upkeep", "draw")
            if kind == "priority" and not game.stack and seat != game.turn.active:
                # An empty stack on someone else's turn. Usually there is nothing to do and the driver
                # passes; at the moments that matter the seats that could act are asked first, together.
                key = (game.turn.number, game.turn.step)
                if key not in self.windows:
                    waiting = [s for s in game.turn_order_from(seat) if s not in game.turn.passed]
                    situation = {s: _window(self.table, s) for s in waiting}
                    asked = [s for s in waiting if situation[s] and s != me and s not in self.passive]
                    self.windows.clear()
                    self.windows[key] = (self.window(asked, next(situation[s] for s in asked)) if asked else set()) | ({me} if situation.get(me) else set())
                if seat in self.windows[key]:
                    if seat != me:
                        return "wake"  # its wake takes it off the list: if it passes after all, the window is over for it
                    self.windows[key].discard(seat)
                    return "yours"
            if kind == "priority" and not game.stack and seat != game.turn.active:
                # A permanent of theirs has arrived on somebody else's turn (a flash creature, a token maker): the driver
                # is about to pass for them, and its "when this enters" would wait for the audit. In the fifth pod
                # Aang, Swift Savior came in during an attack and its controller never got to stack the trigger.
                arrived = [o for o in (game.objects[i] for i in game.battlefield) if o.controller == seat and o.id not in self.greeted
                           and o.entered_turn == game.turn.number and o.token is None
                           and not any(e.get("source") == o.id for e in game.ledger) and not self.owes_no_hooks(o)]
                if arrived and me is not None and seat != me:
                    # Another seat's wake ends here, and the main loop meets this again. Counting the permanent as seen to now
                    # is how Orcish Bowmasters, flashed in during an attack, lost its enters trigger: the loop then passed for
                    # its controller, who had been "greeted" while somebody else's wake was being wound up.
                    return "wake"
                self.greeted.update(o.id for o in game.objects.values() if o.controller == seat and o.zone == "battlefield")
                if arrived:
                    self.arrived[seat] = [o.name for o in arrived]
                    return "wake" if seat != me else "yours"
            if kind == "priority" and not game.stack and (quiet_step or seat != game.turn.active):
                # Nothing to respond to on someone else's turn; and nothing waiting in one's own
                # upkeep or draw step, or the table would be asking for a trigger, not priority. That
                # holds for the seat whose wake this is too: in the second real game the last player
                # to keep was told it had priority, in its upkeep, and played a land there.
                self.table.act(seat, "pass_priority")
                continue
            if kind == "combat_damage" and _plain_combat(self.table):
                # Nothing has happened since the attack that could change how damage is dealt, and the sums
                # are the table's: no session is opened for the attacker to say yes to them, and one that is
                # open is not asked to.
                if "error" not in self.table.act(seat, "combat_damage", {"as_proposed": True}):
                    continue
            if seat == me:
                return "yours"
            if kind in ("priority", "declare_blockers") and _cannot_act(self.table, seat, kind):
                self.table.act(seat, _DEFAULTS[kind])  # an empty hand and nothing untapped; or nothing that could block
                continue
            if kind == "triggers" and seat != me and self.ask_about_triggers and self.waiting_triggers(seat):
                continue
            if kind == "declare_blockers" and self.refresh_before_blocks and self.stamped[0] != _characteristics_print(self.table):
                if me is not None:
                    return "wake"  # the attacker's wake is over either way: somebody has to choose blocks
                self.refresh()
                continue
            if kind == "priority" and game.stack:
                # A chance to respond. Ask everyone still to act at once, except those who have
                # already said they will let the top item resolve, or have a standing "pass for me".
                signature, top = tuple(item.id for item in game.stack), game.stack[-1].id
                if self.decisions.get("stack") != signature:
                    self.decisions.clear()
                    self.decisions.update(stack=signature, respond=set())
                waiting = [s for s in game.turn_order_from(seat) if s not in game.turn.passed and s != me]
                asked = [s for s in waiting if s not in self.decisions["respond"] and top not in self.waived[s] and s not in self.passive
                         and (_wants_asking(self.table, s) or self.big_turn(s))]
                if asked:
                    self.decisions["respond"] |= {s for s, responds in self.triage(asked).items() if responds}
                if seat not in self.decisions["respond"]:
                    self.table.act(seat, "pass_priority")
                    self.seen[seat] = len(self.table.events)
                    continue
            return "wake"

    def run(self) -> dict:
        """Play the game and write its report."""
        self.play()
        return self.finish()

    def play(self) -> dict:
        """Schedule seats and audits until the game ends or its rounds are played. Returns the report so far: everything
        but what `finish` writes and measures."""
        started = time.monotonic()
        self.background = ThreadPoolExecutor(max_workers=1) if self.audit_every == "turn" and self.background_audits else None
        with McpServer(self.tools_for) as server:
            try:
                self.opening_hands(server)
                snapshot = (self.owed() if self.earlier is not None else None) or self.auditor.snapshot(self.table)
                while True:
                    why = self.settle()
                    if why in ("over", "stuck"):
                        self.settle_audit(server, wait=True)
                        if self.table.game.control.kind == "over":
                            self.last_audit(snapshot)
                        break
                    if why == "dispute":
                        self.adjudicate(snapshot[2])
                        continue
                    if why in ("audit", "loss"):
                        if why == "loss":
                            # A player stands to be removed. In the second batch Zaxara went from 9 life to 0 by combat damage the
                            # table's own bug dealt twice; the audit a turn later had the damage undone, and no tool could bring
                            # the player back. So the turn so far is audited before anybody goes, while it can still be put right.
                            self.table.checkpoint()
                        self.settle_audit(server, wait=True)  # the turn before is judged first, and put right where it must be
                        self.audit(server, snapshot, losing=_must_lose(self.table) if why == "loss" else None, defer=why == "audit")
                        self.table.release()
                        snapshot = self.auditor.snapshot(self.table)
                        self.cleared = len(self.table.events)  # if the loss still stands with nothing new to read, it is applied
                        self.directory.write("state.json", self.table.game.to_dict())
                        continue
                    if self.settle_audit(server, wait=False):
                        continue  # a deferred verdict came and was put into effect; the table may be waiting on someone else now
                    seat, kind = self.table.expected()[0]
                    before = len(self.table.events)
                    self.wake(server, seat, kind)
                    if len(self.table.events) == before and self.table.expected() and self.table.expected()[0] == (seat, kind):
                        self.report["stopped"] = f"{self.names[seat]} could not act ({kind})"  # never spin
                        break
            except BudgetExceeded as stop:
                self.report["stopped"] = str(stop)
            except RunnerError as error:
                self.report["stopped"] = f"model error: {error}"
            except Exception as error:  # noqa: BLE001 - a bug in the driver or the table must not cost the game
                # The journal holds every accepted call, so the game can be resumed once the bug is fixed; say what happened
                # where it will be seen. The second game of the first batch died of an attack on a planeswalker and left no report.
                self.report["stopped"] = f"internal error: {error!r}"
                self.directory.write("error.txt", traceback.format_exc())
                self.echo(f"INTERNAL ERROR, the game is stopped and can be resumed: {error!r}")
        if self.background is not None:
            self.background.shutdown(wait=True)  # an audit still out is waited for; not applied, it stays owed (see `owed`)
        game = self.table.game
        self.directory.flush_log()
        self.report["standings"] = [{"seat": s.index, "name": s.name, "status": s.status, "life": s.life, "hand": len(s.hand),
                                "permanents": sum(1 for i in game.battlefield if game.objects[i].controller == s.index),
                                "commander_damage": s.commander_damage, "commander_casts": s.commander_casts} for s in game.seats]
        self.report["winner"] = self.names[game.winner] if game.winner is not None else None
        self.report["turns_played"] = game.turn.number
        capped = game.control.kind != "over" and game.seats[game.turn.active].turns_taken > self.last_round  # begun, and stopped there
        self.report["rounds"] = max(s.turns_taken - (1 if capped and s.index == game.turn.active else 0) for s in game.seats)
        # On the clock, as against the models' own seconds: what a batch of games actually waits for. A resumed game adds its runs.
        self.report["wall_seconds"] = round((self.earlier or {}).get("wall_seconds", 0) + time.monotonic() - started)
        self.report["usage"] = self.roles.auditor.budget.to_dict()
        try:  # the journal is the game: say at once if it no longer rebuilds what was played, not when a later tool trips on it
            rebuilt = Table.replay(self.table.config, self.directory.events(), card_lookup=self.table.card_lookup)
            self.report["journal"] = "replays to the same game" if rebuilt.game.to_dict() == game.to_dict() else "REPLAYS TO A DIFFERENT GAME"
        except Exception as error:  # noqa: BLE001 - whatever stops a replay is the finding
            self.report["journal"] = f"DOES NOT REPLAY: {error}"
        self.directory.write("state.json", game.to_dict())
        self.directory.write("usage.json", self.report["usage"])
        return self.report

    def finish(self) -> dict:
        """A pod's own report, and its scores against the rubric."""
        self.directory.write("report.json", self.report)
        self.directory.write("report.md", render(self.report))
        if self.count > 1:  # after the report is safe on disk: the scores need a replay of the whole journal
            self.report["rubric"] = rubric.measure(self.directory.path)
            self.directory.write("rubric.json", self.report["rubric"])
            self.directory.write("report.json", self.report)
            self.directory.write("report.md", render(self.report))
        return self.report


def _play(*args, **kwargs) -> dict:
    """Schedule seats and audits until the game ends or `cycles` more rounds have been played."""
    return _Pod(*args, **kwargs).run()


def _comes_first(table: Table, seat: int, name: str) -> tuple[str, dict] | None:
    """The call that must be made before this one, where a player asks for something a step early and means both. An
    attack declared from a main phase is the one case the games show: seven of one game's eight calls refused for the pen
    were `declare_attackers` made while the player still had priority in its main phase."""
    game = table.game
    if name == "declare_attackers" and game.control.kind == "priority" and game.control.seats == [seat] and game.turn.active == seat \
            and not game.stack and game.turn.step in ("main1", "begin_combat"):
        return "pass_priority", {"until": "declare_attackers"}
    return None


def _must_lose(table: Table) -> list[tuple[int, str]]:
    """Living seats that the rules say have lost, unless the ledger holds their loss (a "can't lose" effect)."""
    game, lost = table.game, []
    held = {e.get("seat") for e in game.ledger if e.get("kind") == "hold" and e.get("step") == "loss"}
    for seat in game.seats:
        if seat.status != "alive" or seat.index in held:
            continue
        lethal = next((f"21 or more commander damage from {source}" for source, n in seat.commander_damage.items() if n >= 21), None)
        reason = f"{seat.life} life, rule 704.5a" if seat.life <= 0 else \
            f"{seat.counters['poison']} poison counters, rule 704.5c" if seat.counters.get("poison", 0) >= 10 else \
            "drew from an empty library, rule 704.5b" if seat.drew_from_empty else lethal
        if reason:
            lost.append((seat.index, reason))
    return lost


def _plain_combat(table: Table) -> bool:
    """True when the table's arithmetic can simply be applied: it has the numbers, no attacker's damage
    needs dividing, nothing was cast, activated or resolved since attackers were declared, no creature
    in combat carries a note, and nothing on the ledger speaks of damage, prevention or protection."""
    game = table.game
    proposal = table.proposed_damage(None)
    if proposal is None or proposal["needs_your_choice"]:
        return False
    declared = next((e["n"] for e in reversed(table.events) if e["tool"] == "declare_attackers" and e["turn"] == game.turn.number), None)
    if declared is None or any(e["tool"] in ("cast", "activate", "add_trigger", "resolve", "act", "finish_resolution") for e in table.events[declared + 1:]):
        return False
    fighting = {a["attacker"] for a in game.turn.attackers} | {b["blocker"] for b in game.turn.blockers}
    if any(game.objects[i].annotations for i in fighting if i in game.objects):
        return False
    return not any(re.search(r"damage|prevent|protection|can't be blocked|assign", str(e.get("text", "")), re.I)
                   for e in game.ledger if e.get("kind") == "static")


def _characteristics_print(table: Table) -> tuple:
    """Everything on the battlefield that can bear on a creature's power and toughness, as far as a
    card-blind table can tell: which permanents are there and under whom, their counters, notes and
    attachments, and the continuous effects on the ledger. Tapping and damage do not."""
    game = table.game
    return (tuple((o.id, o.controller, tuple(sorted(o.counters.items())), tuple(str(a) for a in o.annotations), o.attached_to,
                   o.face_down, o.transformed, o.phased_out) for o in (game.objects[i] for i in game.battlefield)),
            tuple(sorted(str(e.get("text")) for e in game.ledger if e.get("kind") == "static")))


def _window(table: Table, seat: int) -> str | None:
    """Whether this is a moment at which `seat` should be asked if it acts though the stack is empty,
    on another player's turn: an attack, blocks, or the end step it said it is holding something for.
    Returns what to tell it about the moment."""
    game = table.game
    turn, me = game.turn, game.seats[seat]
    mine = [game.objects[i] for i in game.battlefield if game.objects[i].controller == seat]
    if me.response_policy == "pass_always" or not (me.hand or any(not obj.tapped for obj in mine)):
        return None

    def named(target: dict) -> str:
        return game.seats[target["seat"]].name if "seat" in target else ops_named(game.objects[target["obj"]]) if target.get("obj") in game.objects else "?"
    attacks = [a for a in turn.attackers if a["attacker"] in game.objects]
    if turn.step == "declare_attackers" and attacks:
        at_me = any(a["target"].get("seat") == seat or (a["target"].get("obj") in game.objects and game.objects[a["target"]["obj"]].controller == seat)
                    for a in attacks)
        if me.response_policy == "pass_unless_targeted" and not at_me:
            return None
        return "Attackers have been declared: " + "; ".join(f"{ops_named(game.objects[a['attacker']])} at {named(a['target'])}" for a in attacks) \
            + ". Blockers have not been chosen yet."
    blocks = [b for b in turn.blockers if b["blocker"] in game.objects and b["attacker"] in game.objects]
    if turn.step == "declare_blockers" and blocks and me.response_policy == "ask":
        return "Blockers have been declared: " + "; ".join(f"{ops_named(game.objects[b['blocker']])} blocks {ops_named(game.objects[b['attacker']])}"
                                                           for b in blocks) + ". Combat damage comes next."
    order = game.turn_order_from(turn.active)
    if turn.step == "end" and me.holds_for_end_step and len(order) > 1 and order[1] == seat:
        return "This is the end step of the turn before yours, which you said you were holding something for."
    return None


def _wants_asking(table: Table, seat: int) -> bool:
    """Whether to ask this seat if it responds to the top of the stack, given its standing policy."""
    game = table.game
    policy, top = game.seats[seat].response_policy, game.stack[-1]
    at_me = any(t.get("seat") == seat or (t.get("obj") in game.objects and game.objects[t["obj"]].controller == seat) for t in top.targets)
    if policy == "pass_unless_targeted" or (policy == "ask" and top.kind == "triggered"):
        # A triggered ability that points at nothing of theirs: in the fifth pod that was most of 107 questions,
        # and nobody answered one. A player who holds a Stifle says so with the policy "ask_everything".
        return at_me
    return policy != "pass_always"


def _cannot_act(table: Table, seat: int, kind: str) -> bool:
    """True only when it is certain: for a response, no cards in hand and nothing untapped; for
    blocks, no untapped permanent that is, or might be, a creature."""
    game = table.game
    mine = [game.objects[i] for i in game.battlefield if game.objects[i].controller == seat and not game.objects[i].tapped]
    if kind == "priority":
        return bool(game.stack) and not game.seats[seat].hand and not mine

    def maybe_creature(obj) -> bool:
        info = table.card_lookup(obj.name) if table.card_lookup and obj.token is None and not obj.face_down else None
        return info is None or "Creature" in info.get("types", []) or bool(obj.annotations)
    return not any(maybe_creature(obj) for obj in mine)


def _default_action(table: Table, seat: int) -> str | None:
    """What the driver does for a seat that stopped while the table still waited for it."""
    control = table.game.control
    kind = control.detail.get("action", control.kind)
    kind = "mulligan" if kind == "setup" else kind
    view = table.view(seat)
    if kind == "triggers":
        mine = [t for t in view["waiting_triggers"] if t["seat"] == seat]
        result = table.act(seat, "skip_trigger", {"pending": mine[0]["handle"], "because": "the player did not act"}) if mine else {}
    elif kind == "request":
        question = next((q for q in view["questions"] if q["waiting"] and q["waiting"][0] == seat), None)
        result = table.act(seat, "answer", {"request": question["handle"], "answer": (question["options"] or ["no"])[0]}) if question else {}
    else:
        result = table.act(seat, _DEFAULTS.get(kind, "finish_step"))
    return None if "error" in result else f"the driver chose `{kind}` by default"


