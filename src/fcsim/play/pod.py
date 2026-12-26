"""A multiplayer game: one agent per seat, an auditor behind them, a directory of what happened.

`play_pod` sets a game up, or takes one up again from its directory, and `Pod` plays it. The driver is four pieces
around one `Sitting` (the game as they all see it): the `Scheduler` decides who is asked what, `Questions` asks what
needs no tools, `AuditFlow` asks for audits and puts their verdicts into effect (its findings through `Corrections`),
and `Sessions` opens a seat's wakes and makes its calls. What a seat could do at a moment is worked out in `options`.
What a player is told is in three modules, by when it is said: `manual` once, `briefing` at each wake, `moments` of the
moment it is asked at; its notes are in `memory`, what is known of each card's hooks in `hooklib`, and the report a game
leaves in `report`.
"""

from __future__ import annotations

import hashlib
import random
import secrets
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

from ..agents import BudgetExceeded, Roles, RunnerError
from ..cards import CardDatabase, Deck, read_decklist, resolve, validate_deck
from ..decks.project import deck_argument
from ..rules import RulesReference
from ..table import Table
from ..table.model import MECHANICS
from . import rubric
from . import void as marks
from .auditflow import AuditFlow
from .gamedir import GameDirectory, table_lookup
from .questions import Questions
from .report import render
from .scheduler import Scheduler
from .sessions import Sessions
from .sitting import Sitting
from .status import rounds_played


def _names(decks: list) -> list[str]:
    names = []
    for index, deck in enumerate(decks):
        name = deck.commanders[0].name.split(",")[0].split(" the ")[0]
        names.append(name if name not in names else f"{name} {index}")
    return names


def _primed(project, deck_primers: bool | frozenset[str]) -> bool:
    """Whether this deck project's pilot is given its primer: every project's, or only those named."""
    return deck_primers is True or (not isinstance(deck_primers, bool) and project.path.name in deck_primers)


def play_pod(deck_paths: list[str | Path], roles: Roles, database: CardDatabase, *, cycles: int = 3,
             seed: int | None = None, out_root: str | Path = "games", rules: RulesReference | None = None,
             resume: str | Path | None = None, audit_every: str = "turn", refresh_before_blocks: bool = True,
             hook_library: str | Path | None = None, shuffle_seats: bool = False, rewind_to: int | None = None, rewind_because: str = "",
             generic_guide: str | Path | None = None, deck_primers: bool | frozenset[str] = False, background_audits: bool = True,
             allow_illegal: bool = False, echo=lambda line: print(line, flush=True)) -> dict:
    """Play up to `cycles` turns per seat. `roles` says who plays each seat, who answers its quick questions, who
    audits, who judges and who works the numbers out before blocks (see `fcsim.agents.roles`): `roles.seats[i]`
    pilots `deck_paths[i]`. Share one Budget across them all to cap the whole game.

    With `resume`, play `cycles` more rounds of the game in that directory: its journal is replayed
    into a table, the decks are the copies it kept, and players pick up from their notes.
    `audit_every` is "turn" (one audit of each whole turn, before the next begins) or "checkpoint"
    (an audit every time the pen moves after an action: stricter and several times slower).
    With `refresh_before_blocks` power and toughness are worked out again before blockers are chosen, if the
    battlefield has changed since they last were.
    With `rewind_to`, a resumed game first returns to just after that event (the table's `rewind`: the
    abandoned line stays in the journal and nobody counts it), and whatever audit was owed there is made.
    `hook_library` is a JSON file of what auditors have written for each card in earlier games: a card
    in it has its triggers and holds from the moment it arrives, and the file learns from this game.
    With `background_audits` a turn's audit is asked while the next turn is played, when nothing that arrived needs
    describing first, and its verdict is applied at the next point where a player would have priority.
    `generic_guide` is a file every pilot reads: how to play Commander well, whatever the deck (decks/_generic/primer.md
    is the one `deck learn` writes). With `deck_primers` each pilot is given its deck's primer after it, and the others
    are told its Gameplan; given as a set of project names (their directories' names), only those decks' pilots are. Neither is given unless asked for: a pilot plays on the table's manual, the position as the
    table counts it and its own list, which measured no worse and played the livelier game (FINDINGS.md, F49). A game
    keeps the texts it began with.
    With `shuffle_seats` the decks are seated in an order drawn from the seed, so that who sits to whose
    left changes from game to game as well as who goes first; the roles of a seat go with its deck.
    A list with a legality error (104 cards, a card outside the commander's colours) is refused unless `allow_illegal`;
    a resumed game is never refused. config.json keeps the backend, model and effort of every role, with what
    `roles.notes` says of how each was chosen."""
    driven = {"audit_every": audit_every, "refresh_before_blocks": refresh_before_blocks, "hook_library": hook_library, "background_audits": background_audits}
    if resume:
        return _taken_up(resume, roles, database, cycles, rules, echo, rewind_to, rewind_because, driven).run()
    given = [deck_argument(path) for path in deck_paths]
    seated = _Seated([path for path, _ in given], [project for _, project in given], _read_decks([path for path, _ in given], database), roles)
    issues = seated.issues(database, allow_illegal)
    seed = seed if seed is not None else secrets.randbelow(2 ** 31)
    if shuffle_seats:
        order = random.Random(f"seating-{seed}").sample(range(len(given)), len(given))
        seated, issues = seated.in_order(order), [issues[i] for i in order]
    generic = Path(generic_guide).read_text(encoding="utf-8").strip() if generic_guide and Path(generic_guide).is_file() else ""
    return _begun(seated, issues, database, cycles, rules, echo, seed, out_root, generic, deck_primers, driven).run()


def _read_decks(paths: list, database: CardDatabase) -> list[Deck]:
    decks = [resolve(read_decklist(path), database, online=True) for path in paths]
    for path, deck in zip(paths, decks, strict=True):
        if deck.unknown or not deck.commanders:
            raise ValueError(f"{path} has unrecognized cards or no commander; run `fcsim deck check` on it first.")
    return decks


@dataclass
class _Seated:
    """What is played and by whom, seat by seat."""
    paths: list
    projects: list   # the deck project a list is of, or None
    decks: list[Deck]
    roles: Roles

    def in_order(self, order: list[int]) -> _Seated:
        return _Seated([self.paths[i] for i in order], [self.projects[i] for i in order], [self.decks[i] for i in order], self.roles.seated(order))

    def issues(self, database: CardDatabase, allow_illegal: bool) -> list:
        issues = [validate_deck(deck, database) for deck in self.decks]
        broken = [f"{path}: " + " ".join(i.message for i in found if i.severity == "error")
                  for path, found in zip(self.paths, issues, strict=True) if any(i.severity == "error" for i in found)]
        if broken and not allow_illegal:
            # Every game of one deck was played with 104 cards: the issue was written into config.json and the game went on.
            raise ValueError("Not a legal Commander deck: " + " | ".join(broken) + " Fix the list (`fcsim deck check` shows it), "
                             "or pass --allow-illegal to play it as it is.")
        return issues


def _begun(seated: _Seated, issues: list, database: CardDatabase, cycles: int, rules: RulesReference | None, echo, seed: int, out_root: str | Path,
           generic: str, deck_primers: bool | frozenset[str], driven: dict) -> Pod:
    """A new game, with everything it is played with written down beside it."""
    decks, projects, roles = seated.decks, seated.projects, seated.roles
    names = _names(decks)
    primers = [project.primer() if project and _primed(project, deck_primers) else "" for project in projects]
    directory = GameDirectory(out_root, "pod_" + "-".join(names), seed)
    table = Table([{"name": name, "commanders": [c.name for c in deck.commanders], "library": [c.name for c in deck.library()]}
                   for name, deck in zip(names, decks, strict=True)], seed=seed,
                  gated=True if driven["audit_every"] == "checkpoint" else "turn", on_event=directory.journal,
                  card_lookup=table_lookup(database))
    for index, path in enumerate(seated.paths):
        directory.write(f"decks/seat-{index}.txt", read_decklist(path).to_mtgo())
        if primers[index]:
            directory.write(f"decks/seat-{index}.primer.md", primers[index])  # exactly what this pilot was told, frozen with the game
    if generic:
        directory.write("decks/generic.primer.md", generic)  # what every pilot was told about playing well, frozen with the game
    directory.pin_cards({card.name for deck in decks for card in [*deck.commanders, *(c for c, _ in deck.cards)]}, database)
    directory.pin_rules(rules)
    directory.write("config.json", {"mode": "pod", "decks": [str(p) for p in seated.paths], "seats": names, "cycles": cycles,
                                    "table": table.config, "models": [r.model for r in roles.seats],
                                    "backends": [getattr(r, "backend", "custom") for r in roles.seats],
                                    "auditor_model": roles.auditor.model,
                                    "auditor_backend": getattr(roles.auditor, "backend", "custom"), "roles": roles.record(),
                                    # What each pilot was told, and a pilot given no primer was told nothing.
                                    "projects": [{**project.hashes(database), **({} if _primed(project, deck_primers) else {"guidance_hash": None})} if project else None
                                                 for project in projects],
                                    "generic_hash": hashlib.sha256(generic.encode()).hexdigest()[:16] if generic else None,
                                    "deck_issues": [[i.to_dict() for i in found] for found in issues]})
    return Pod(directory, table, names, decks, roles, database, cycles, rules, echo, primers=primers, generic=generic, **driven)


def _taken_up(resume: str | Path, roles: Roles, database: CardDatabase, cycles: int, rules: RulesReference | None, echo,
              rewind_to: int | None, rewind_because: str, driven: dict) -> Pod:
    """An earlier game to be played on: its journal replayed, its own copies of the decks, and the guidance it began with,
    whatever the projects have learned since."""
    earlier = GameDirectory.open(resume)
    void = _not_from_what_is_void(resume, rewind_to, echo)
    kept = earlier.path / "decks"
    primers = [path.read_text(encoding="utf-8") if (path := kept / f"seat-{index}.primer.md").is_file() else "" for index in range(len(earlier.names))]
    generic = path.read_text(encoding="utf-8") if (path := kept / "generic.primer.md").is_file() else ""
    decks = _read_decks([kept / f"seat-{index}.txt" for index in range(len(earlier.names))], database)
    config, events = earlier.read("config.json"), earlier.events()
    # Replayed with what the table was told about each card on the day, so that a card-data update since cannot send an old
    # journal down another path; the live data answers only for a name the game never pinned.
    table = Table.replay(config["table"], events, card_lookup=earlier.card_lookup(table_lookup(database)))
    earlier.write("config.json", {**config, "resumed": [*config.get("resumed", []), {
        "at_event": len(events), "roles": roles.record(), **({"rewind_to": rewind_to} if rewind_to is not None else {}), **({"void": void} if void is not None else {})}]})
    return Pod(earlier, table, earlier.names, decks, roles, database, cycles, rules, echo, primers=primers, generic=generic,
               earlier=earlier.read("report.json") if (earlier.path / "report.json").is_file() else {"wakes": []},
               rewind_to=rewind_to, rewind_because=rewind_because, **driven)


def _not_from_what_is_void(resume: str | Path, rewind_to: int | None, echo) -> dict | None:
    """The mark in force on the game, as every reader of it sees it (`play.void`): one whose event a rewind has since taken back
    is in force no longer, since what was played from there on is not what was marked. Somebody has marked the game void
    (`fcsim game void`), as a whole or from an event on: what was played from there counts for nothing, so it is not played
    on from; it may be taken up again from before the mark."""
    void = marks.read(resume)
    if void is None:
        return None
    marked = f"({void.get('because') or 'no reason given'}; marked by {void.get('by') or 'nobody named'}, {void.get('at') or 'at no time given'})"
    since = void.get("from")
    if since is None:
        raise ValueError(f"{resume} is marked void as a whole {marked}: it is not played on.")
    if rewind_to is None or rewind_to >= since:
        raise ValueError(f"{resume} is marked void from event {since} {marked}: what was played from there on counts for nothing, and the game is not "
                         f"played on from it. Take it up again from before the mark with --rewind-to and an event before {since}"
                         + (f" ({rewind_to} is not)" if rewind_to is not None else "") + ".")
    echo(f"{resume} is marked void from event {since} {marked}; it is taken up again from just after event {rewind_to}, before the mark.")
    return void


class Pod:
    """One game being played: the pieces of the driver, put together, and the loop that runs them.

    `run` schedules seats and audits until the game ends or `cycles` more rounds have been played."""

    def __init__(self, directory: GameDirectory, table: Table, names: list[str], decks: list, roles: Roles,
                 database: CardDatabase, cycles: int, rules: RulesReference | None, echo, *, earlier: dict | None = None,
                 audit_every: str = "turn", refresh_before_blocks: bool = True,
                 hook_library: str | Path | None = None, primers: list[str] | None = None,
                 rewind_to: int | None = None, rewind_because: str = "", generic: str = "", background_audits: bool = True,
                 passive: frozenset[int] = frozenset(), context: str | None = None, told: str = "") -> None:
        """`passive` are seats nobody plays: the driver keeps their hands, passes for them and declares nothing, and no
        model is ever asked on their behalf (a goldfish). `context` tells the auditor and the judge what kind of game this
        is, where it is not an ordinary pod; `told` is said to every seat that is played, about this game."""
        table.on_event = directory.journal  # a replayed table was built without its journal
        if rewind_to is not None:  # a resumed game taken up again from an earlier event: journalled, like everything else
            table.rewind(rewind_to, rewind_because or "the game is taken up again from here")
        self.sitting = Sitting(directory, table, names, decks, roles, database, rules, echo, earlier=earlier, audit_every=audit_every,
                               primers=primers or [], generic=generic, passive=passive, context=context or "", told=told)
        self.questions = Questions(self.sitting)
        if earlier is not None and table.game.mechanics < MECHANICS:
            table.upgrade()  # from here on the game is played under the table's current rules; the journal says so
        self.audits = AuditFlow(self.sitting, self.questions, hook_library=hook_library, background_audits=background_audits)
        self.scheduler = Scheduler(self.sitting, self.questions, self.audits, cycles, refresh_before_blocks=refresh_before_blocks)
        self.sessions = Sessions(self.sitting, self.scheduler, self.questions)
        # A session asks questions and makes corrections, and either may have to open a session for what it asked: so these three know each other
        self.questions.sessions = self.audits.corrections.sessions = self.sessions
        self.questions.corrections = self.audits.corrections

    def run(self) -> dict:
        """Play the game and write its report."""
        self.play()
        return self.finish()

    def play(self) -> dict:
        """Schedule seats and audits until the game ends or its rounds are played. Returns the report so far: everything
        but what `finish` writes and measures."""
        started = time.monotonic()
        table, report, directory = self.sitting.table, self.sitting.report, self.sitting.directory
        self.audits.start()
        with self.sessions.serving():
            try:
                self.questions.opening_hands()
                snapshot = (self.audits.owed() if self.sitting.earlier is not None else None) or self.audits.auditor.snapshot(table)
                while True:
                    why = self.scheduler.settle()
                    if why in ("over", "stuck"):
                        self.audits.settle_audit(wait=True)
                        if table.game.control.kind == "over":
                            self.audits.last_audit(snapshot)
                        break
                    if why == "dispute":
                        self.audits.corrections.adjudicate(snapshot[2])
                        continue
                    if why == "audit":
                        self.audits.settle_audit(wait=True)  # the turn before is judged first, and put right where it must be
                        if self.audits.audit(snapshot, defer=True):
                            self.audits.release()  # a player who has lost, and still has once the turn is put right, is removed here by the table
                            snapshot = self.audits.auditor.snapshot(table)
                            directory.write("state.json", table.game.to_dict())
                        continue
                    if self.audits.settle_audit(wait=False):
                        continue  # a deferred verdict came and was put into effect; the table may be waiting on someone else now
                    seat, kind = table.expected()[0]
                    before = len(table.events)
                    self.sessions.wake(seat, kind)
                    if len(table.events) == before and table.expected() and table.expected()[0] == (seat, kind):
                        report["stopped"] = f"{self.sitting.names[seat]} could not act ({kind})"  # never spin
                        break
            except BudgetExceeded as stop:
                report["stopped"] = str(stop)
            except RunnerError as error:
                report["stopped"] = f"model error: {error}"
            except Exception as error:  # noqa: BLE001 - a bug in the driver or the table must not cost the game
                # The journal holds every accepted call, so the game can be resumed once the bug is fixed; say what happened
                # where it will be seen. The second game of the first batch died of an attack on a planeswalker and left no report.
                report["stopped"] = f"internal error: {error!r}"
                directory.write("error.txt", traceback.format_exc())
                self.sitting.echo(f"INTERNAL ERROR, the game is stopped and can be resumed: {error!r}")
        self.audits.stop()
        if self.audits.applying is not None:
            # The game stopped while a verdict was being put into effect. Its record is in no file, so that a resume owes
            # the audit again; what it found is kept here, for whoever reads why the game stopped.
            report["verdict_cut_short"] = self.audits.applying
        game = table.game
        directory.flush_log()
        report["standings"] = [{"seat": s.index, "name": s.name, "status": s.status, "life": s.life, "hand": len(s.hand),
                                "permanents": sum(1 for i in game.battlefield if game.objects[i].controller == s.index),
                                "commander_damage": s.commander_damage, "commander_casts": s.commander_casts} for s in game.seats]
        report["winner"] = self.sitting.names[game.winner] if game.winner is not None else None
        report["turns_played"] = game.turn.number
        report["rounds"] = rounds_played(table)
        # On the clock, as against the models' own seconds: what a batch of games actually waits for. A resumed game adds its runs.
        report["wall_seconds"] = round((self.sitting.earlier or {}).get("wall_seconds", 0) + time.monotonic() - started)
        report["usage"] = self.sitting.roles.auditor.budget.to_dict()
        try:  # the journal is the game: say at once if it no longer rebuilds what was played, not when a later tool trips on it
            rebuilt = Table.replay(table.config, directory.events(), card_lookup=table.card_lookup)
            report["journal"] = "replays to the same game" if rebuilt.game.to_dict() == game.to_dict() else "REPLAYS TO A DIFFERENT GAME"
        except Exception as error:  # noqa: BLE001 - whatever stops a replay is the finding
            report["journal"] = f"DOES NOT REPLAY: {error}"
        directory.write("state.json", game.to_dict())
        directory.write("usage.json", report["usage"])
        return report

    def finish(self) -> dict:
        """A pod's own report, and its scores against the rubric."""
        report, directory = self.sitting.report, self.sitting.directory
        directory.write("report.json", report)
        directory.write("report.md", render(report))
        if self.sitting.count > 1:  # after the report is safe on disk: the scores need a replay of the whole journal
            report["rubric"] = rubric.measure(directory.path)
            directory.write("rubric.json", report["rubric"])
            directory.write("report.json", report)
            directory.write("report.md", render(report))
        return report
