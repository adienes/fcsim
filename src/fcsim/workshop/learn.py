"""`fcsim deck learn`: turn finished games into piloting lessons for a deck project, and its primer.

Separate from `review`, which judges the list. This asks only how the deck should be played, keeps
each answer with its evidence, and rewrites the primer from what has been borne out. Lessons are
checked before they are recorded, because a lesson built on something that did not happen is worse
than none: it would be taught to every later pilot. The check is made against what code computed
from the journals and the card data (`review.game_facts`), not against the round accounts and
notes the lessons were written from: first by code, for what code can check (`computed_notes`),
then by a second pass of the model over those facts alone.

That check is of a lesson's account of the games. Whether what a lesson says of a card or a rule is
true is another question, which no game answers: a lesson that states how a card or a rule works is
put to the judge with the cards' text and the rules reference and nothing of the game, and is
recorded only if that ruling upholds it (`rulings`). What an auditor found is given to the study
with what became of it, and is evidence of what happened at the table, never of what a card does.

What is recorded, and how a lesson comes to be validated, contested or left out, is in `lessons`.
"""

from __future__ import annotations

import difflib
import json
import re
from datetime import date
from pathlib import Path

from ..cards import CardDatabase, read_decklist, resolve
from ..decks.lessons import UPHELD, mark_guide, mentions, not_taught, standing_told, states_a_rule, taught
from ..decks.project import PRIMER_WORDS, DeckProject, GenericGuide
from ..files import write_whole
from ..play.briefing import deck_reference
from ..play.pilotlog import pilot_record
from ..rules import rules_reference
from .review import CHECK_SYSTEM, game_facts, game_material, list_numbers, played_in
from .rulings import rule_on

KINDS = ["opening_hand", "sequencing", "commander_timing", "mana", "combat", "threat_assessment", "interaction", "politics", "how_a_card_works"]

LESSONS_SYSTEM = """\
You study how one Commander deck was piloted in games played by AI agents, to teach its next \
pilot. You have full information and hindsight: the list, what was measured from each game's log, \
each of this seat's own turns, what happened to every card its pilot saw, an account of every \
round, the pilot's own notes and the rules auditor's findings.

Write piloting lessons: how to PLAY this deck, never what to put in it. Opening hands and \
mulligans, the order to do things in, when to cast the commander, how to spend mana, when to attack \
and with what, which opposing threats to answer and which to leave, what to say at the table, and \
how a card in this list really works where the pilot got it wrong. Each lesson must be specific \
enough to act on ("cast Fire Lord Zuko on turn three or four, before Isshin: every exile payoff \
needs him in play", not "develop your board"); must be something the pilot could have known at the \
time, from its own hand, the board and the cards' text, never from hidden cards or how the game \
turned out; must name the cards it depends on; and must quote its evidence: which game, which \
round, what happened. Lessons about the playing tools themselves are not wanted. Three to eight \
lessons, and fewer if the games support fewer: a lesson taught to every later pilot has to be right.

What a card does is settled by its text and the rules, never by what happened at this table. A \
lesson that says what a card or a rule does (kind `how_a_card_works`, and any other lesson with such \
a statement in it) is ruled on separately, by a judge who is shown the cards' text and the rules and \
nothing of the games, and is recorded only if that ruling upholds it. Write such a statement from \
the card's text in THE LIST, where each level of a leveler, Class or station card is one line and \
what stands in that line the card has only at that level; name in `cards` every card whose text it \
speaks of, and in `rules` the numbers of the rules it rests on, if you know them. A finding of the \
rules auditor is its reading on the day and no source for what a card does: some were wrong. What \
became of each is given in brackets beside it, and one marked overruled, taken back or not believed \
is evidence of nothing. Where the pilot and the auditor disagreed about a card, read the card. A \
game marked VOID from an event is given only up to that event and has no winner: say nothing of how \
it ended.

Start from HOW THIS SEAT WAS PILOTED, MEASURED. It is where a pilot's mistakes show without anyone's \
opinion: the hand it kept (the first mulligan in Commander is free: a seven with two lands and \
nothing cheap is rarely a keep), the turns it played no land though it held one (a turn with no land in \
hand to play is the draw's doing and no mistake of the pilot's), what it could pay for of the cards \
it held as each main phase began (a card it never had the mana for, or had the mana for in number \
and not in colours, was not passed over: that is the mana's doing), the turns it ended with mana \
untapped beside a card it could have cast, the turns it had an open attack (a creature with power \
that could attack, and a player with no untapped creature able to block it) and declared none, or \
left such a creature at home, and the turns it sent everything and what the table \
took from it before it untapped again. Each of those is a lesson only if the pilot had no good \
reason at the time (a held instant, a swing into first strikers): read what it said it was doing, \
and say which it was. A loss that followed from a hand that should have gone back teaches about \
mulligans, not about the cards that were stuck in it. Under `piloting`, go through every game first \
and say what the record shows of its keep, its mana and its attacks. Wherever that was a mistake, \
one of your lessons must be about it, in this deck's own terms and numbers (how many lands and \
which colours this list needs to function, what it does with its second and third turns), and such \
a lesson need name no card. A pilot that plays its cards cleverly from a hand it should not have \
kept has learned the smaller thing.

LESSONS ALREADY RECORDED lists what earlier studies of this deck taught, each with an id. If a \
lesson you would write is one of those, give its id in `same_as` and restate it only as far as these \
games add to it: a lesson seen again in a different game is how it comes to be trusted, and one \
written twice in other words is only clutter. Give `same_as` only for the same advice: a lesson that \
says the opposite of a recorded one, or that these games show to be wrong, gives that lesson's id in \
`contradicts` instead, with the evidence, and is written as the advice these games support. A lesson \
contradicted as often as it was borne out stops being taught. A recorded lesson marked unverified, \
overruled or unsupported states how a card or a rule works and no ruling has upheld it: build \
nothing on it, and restate it only if the card's text bears it out, in which case it is ruled on \
as you word it. In `games`, name each game in which \
there is evidence for the lesson, by its directory name: a lesson is credited with those games and no \
others, however many were studied together.

Mark a lesson `general` when it would hold for any deck at any Commander table and depends on no \
card of this list: about mulligans, spending mana, when to attack and what to keep home, whom to \
treat as the threat, when to use an answer, what to say at the table. General lessons go to the \
guide every pilot reads, whatever it plays, so that no deck has to learn them again; name no card of \
this list in their claim (the evidence may). GENERAL LESSONS ALREADY RECORDED lists them with ids \
(G001 ...): if yours restates one, give that id in `same_as`. THE GENERAL GUIDE AS IT STANDS is what \
the pilots were already told: a lesson it already teaches is worth recording only when these games \
bore it out again or show it being ignored.

Facts. The sections headed MEASURED, THIS SEAT TURN BY TURN, HOW THIS SEAT WAS PILOTED, WHAT HAPPENED TO EACH CARD and THE LIST \
IN NUMBERS are computed from the log and the card data. Never state anything they contradict, and \
do not repeat a claim from a round account or a pilot's note that they contradict. Your lessons are \
checked against them. Answer in the required JSON form."""

LESSONS_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["piloting", "lessons"], "properties": {
    "piloting": {"type": "array", "description": "One entry for each game, before any lesson: what the measured piloting record shows.", "items": {
        "type": "object", "additionalProperties": False, "required": ["game", "keep", "mana", "attacks"],
        "properties": {"game": {"type": "string", "description": "The game's directory name."},
                       "keep": {"type": "string", "description": "The hand that was kept, in numbers, and whether it should have gone back, with the reason."},
                       "mana": {"type": "string", "description": "Land drops missed with a land in hand, and turns ended with a castable card and the mana for it: a mistake, or not, and why."},
                       "attacks": {"type": "string", "description": "Turns its attackers stayed home: a mistake, or not, and why."}}}},
    "lessons": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["claim", "kind", "cards", "evidence", "general"],
        "properties": {"claim": {"type": "string", "description": "The lesson, as an instruction to the next pilot, in one or two sentences."},
                       "kind": {"type": "string", "enum": KINDS}, "cards": {"type": "array", "items": {"type": "string"}},
                       "rules": {"type": "array", "items": {"type": "string"}, "description": "For a lesson that says what a card or a rule does: the numbers of the "
                                 "Comprehensive Rules it rests on, such as 721.2, if you know them."},
                       "evidence": {"type": "string", "description": "Which game and round, and what happened."},
                       "games": {"type": "array", "items": {"type": "string"}, "description": "The directory name of each game in which there is evidence for it."},
                       "contradicts": {"type": "string", "description": "The id of a lesson already recorded that this evidence goes against, if it does."},
                       "general": {"type": "boolean", "description": "True if it holds for any deck at any table and names no card of this list."},
                       "same_as": {"type": "string", "description": "The id of the lesson already recorded that this one restates (L004), if it does."}}}}}}

LESSON_CHECK = """

These are lessons, numbered. You are given what was computed from each game's journal and from the \
card data, and not the round accounts or the pilot's notes the lessons were written from: the \
computed record is the authority here. Report a problem only where it contradicts a lesson's claim or \
evidence (a round, a count, a land drop, a life total, what was cast, held or attacked with, what a \
card's text says). What it does not speak of, such as what was said at the table or why a pilot chose \
as it did, is no problem. WHAT CODE FOUND lists what was already checked without you. For each problem \
give the number of the lesson it is in, and say in \
`stands` whether the lesson still holds once the fact is put right: a count that is off by one or a \
wrong round number does not undo advice that the record otherwise bears out, while a lesson built on \
something that did not happen, or on a card that does not do what it says, falls. Where it stands, \
give the whole claim again in `corrected` with the fact put right."""

LESSON_CHECK_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["problems"], "properties": {"problems": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["lesson", "claim", "record", "stands"],
    "properties": {"lesson": {"type": "integer"}, "claim": {"type": "string"}, "record": {"type": "string"}, "stands": {"type": "boolean"},
                   "corrected": {"type": "string", "description": "The lesson's whole claim with the fact put right, if it stands."}}}}}}

GENERIC_WORDS = 600  # a guide, not a cutoff, as for a deck's primer
GENERIC_SYSTEM = """\
You write the guide every pilot reads at the start of every session of every Commander game at this \
table, whatever deck it plays. It comes before the deck's own primer, which knows the deck's cards; \
this guide knows the game: opening hands, spending mana, attacking and what to keep home, reading the \
table and choosing the threat, when to use an answer, what to say. It names no card of any one deck, \
except inside a short account of what happened at this table, which is what makes advice stick. About \
{words} words, and more only where every line earns its place.

Teach what the validated lessons teach, in full; a tentative one (seen in one game) only briefly, or \
not at all if it is weak; a contested one (contradicted as often as borne out) not at all, and one \
marked unverified, overruled or unsupported (it states how a card or a rule works, and no ruling \
from the card's text has upheld it) not at all. End every \
bullet with the ids of the lessons it rests on, in square brackets: `[G004]`, `[G001, G007]`. Do not \
write "seen once" yourself: that mark is added from the record. A line of THE GUIDE AS IT STANDS that \
no recorded lesson supports (it ends `[seed]`, or has no ids) is there on nobody's evidence: keep it \
only where it still earns its place and nothing recorded says otherwise, and end it `[seed]`. Say \
nothing twice. Write for a strong player: concrete, no platitudes, in headed sections of short bullets. \
Reply with the guide in Markdown and nothing else."""

PRIMER_SYSTEM = """\
You write the primer a pilot reads before every game with one Commander deck. It is short, because \
it is read at the start of every turn's session: about {words} words, and more only where every line \
earns its place; a good line is never cut to make the count. It is advice to a strong \
player who does not know this list, not a description of the deck. Sections, as Markdown headings: \
Gameplan; Opening hands; Early turns and the commander; How it wins; What to answer, what to ignore; \
Mistakes this deck's pilots have made.

You are given the list, the primer as it stands, and the lessons recorded from its games, each with \
its standing. A validated lesson has been borne out in more than one game: teach it plainly. A \
tentative one was seen once: include it only if it is clearly sound from the cards themselves, and \
say "seen once". A stale one leans on a card no longer in the list: leave it out. A contested one has \
been contradicted by games as often as it was borne out: leave it out too. NOT TO BE TAUGHT lists \
those, and the claims about how a card or a rule works that no ruling from the card's text has \
upheld: say none of it, and where the primer as it stands says any of it, take that out. Name only \
cards that are in the list. Where no lesson \
speaks, write from the list itself, and only what the cards' text supports; name cards exactly. \
Keep what is still right in the old primer. Do not mention games, seats, auditors or tools. Answer \
with the primer alone, in Markdown."""


def computed_notes(lesson: dict, piloted: dict[str, dict]) -> list[str]:
    """What code can check of a lesson against the computed record, and found wrong. `piloted` is, by game, this
    seat's row of the pilot record. Two things are within reach of code: a round the lesson cites that the seat never
    played in any game it cites, and a "missed land drop" where the record has no land drop missed with a land in
    hand. Neither undoes a lesson by itself; each is put beside its evidence, and before the fact-checker."""
    text = f"{lesson.get('claim', '')} {lesson.get('evidence', '')} {' '.join(str(g) for g in lesson.get('games') or [])}"
    cited = {game: row for game, row in piloted.items() if mentions(text, game)} or (piloted if len(piloted) == 1 else {})
    if not cited:
        return []
    notes, longest = [], max(row["totals"]["turns"] for row in cited.values())
    beyond = sorted({int(n) for n in re.findall(r"\bround (\d+)", text, re.IGNORECASE) if int(n) > longest})
    if beyond:
        notes.append(f"it cites round {', '.join(map(str, beyond))}, and this seat took {longest} turn(s) at most in the game(s) it cites")
    missed = sum(row["totals"]["land_drops_missed_with_a_land_in_hand"] for row in cited.values())
    if re.search(r"\bmiss(?:ed|es|ing)?\b[^.]{0,40}\bland drops?\b", text, re.IGNORECASE) and not missed:
        none = sum(row["totals"]["turns_with_no_land_to_play"] for row in cited.values())
        notes.append(f"it speaks of missed land drops, and in the game(s) it cites no land drop was missed with a land in hand ({none} early turn(s) had no land to play)")
    return notes


def _recorded(lessons: list[dict], *, decks: bool = False) -> str:
    """The lessons on record as a study is shown them: each with its id and how it stands (`lessons.standing_told`)."""
    return "\n".join(f"- {k['id']} [{standing_told(k)}, from {len(k['games'])} game(s)" + (f" of {len(k.get('decks', []))} deck(s)" if decks else "")
                     + f", {k['kind']}] {k['claim']}" for k in lessons)


def learn(project_path: str | Path, game_dirs: list[str | Path], runner, database: CardDatabase, *, echo=print, rewrite_guide: bool = True,
          judge=None, rules=None) -> dict:
    """`rewrite_guide` False leaves the general guide to the caller: `deck learn all` rewrites it once, after every deck,
    where it was rewritten once a deck, five times in one run. `judge` is the runner that rules on the lessons that
    state how a card or a rule works (default: `runner`), and `rules` the rules reference it is quoted (default: the
    pinned one)."""
    study = _Study(project_path, game_dirs, runner, database, echo)
    study.write_lessons()
    study.check()
    study.rule(judge or runner, rules)
    study.record(rewrite_guide)
    study.rewrite_primer()
    note = study.write_note()
    study.log(note)
    return study.result(note)


class _Study:
    """The study of one deck's games: the lessons a model writes of them, checked, ruled on and recorded, and the primer made anew."""

    def __init__(self, project_path: str | Path, game_dirs: list[str | Path], runner, database: CardDatabase, echo) -> None:
        self.runner, self.database, self.echo = runner, database, echo
        self.project = DeckProject(project_path)
        self.generic = GenericGuide(self.project.path.parent)
        self.deck = resolve(read_decklist(self.project.list_path), database, online=True)
        self.games = played_in(self.project.list_path, game_dirs, {card.name for card in self.deck.commanders}, echo=echo)
        self.title = f"THE DECK: {' + '.join(card.name for card in self.deck.commanders)}"
        self.listed = "THE LIST (count, name, cost, type, text)\n" + deck_reference(self.deck)
        self.piloting: list[dict] = []   # what the study said of each game's keep, mana and attacks
        self.lessons: list[dict] = []    # as they were written; then those left
        self.found: list[list[str]] = []   # what code found in each lesson as written
        self.problems: list[dict] = []   # what the fact check found
        self.dropped = 0                 # lessons that did not stand it
        self.upheld: list[tuple[dict, dict]] = []   # lessons that state a rule, each with its ruling; so are the next, whose ruling may be None
        self.ruled_out: list[tuple[dict, dict | None]] = []

    def write_lessons(self) -> None:
        project, generic = self.project, self.generic
        materials = "\n\n".join([
            self.title, "THE LIST IN NUMBERS\n" + list_numbers(self.deck), self.listed,
            *(["THE PRIMER ITS PILOTS WERE GIVEN\n" + project.primer()] if project.primer() else []),
            *(["THE GENERAL GUIDE AS IT STANDS\n" + generic.primer()] if generic.primer() else []),
            *(["GENERAL LESSONS ALREADY RECORDED\n" + _recorded(generic.lessons(), decks=True)] if generic.lessons() else []),
            *(["LESSONS ALREADY RECORDED\n" + _recorded(project.lessons())] if project.lessons() else []),
            *("=" * 60 + "\n" + game_material(path, seat) for path, seat in self.games)])
        self.echo(f"studying {len(self.games)} game(s) of {project.path.name} ...")
        reply = self.runner.ask(LESSONS_SYSTEM, f"{materials}\n\nWrite the lessons.", schema=LESSONS_SCHEMA)
        self.lessons = list((reply.data or {}).get("lessons") or [])
        self.piloting = [row for row in (reply.data or {}).get("piloting") or [] if isinstance(row, dict)]

    def check(self) -> None:
        """Against the computed record, by code and then by the model: what does not stand is dropped, what stands is put right."""
        self.echo(f"checking {len(self.lessons)} lesson(s) against the computed record ...")
        piloted = {path.name: pilot_record(path)["seats"][seat] for path, seat in self.games}
        self.found = [computed_notes(lesson, piloted) for lesson in self.lessons]
        facts = "\n\n".join([
            self.title, "THE LIST IN NUMBERS\n" + list_numbers(self.deck), self.listed,
            *("=" * 60 + "\n" + "\n\n".join(game_facts(path, seat)) for path, seat in self.games),
            *(["WHAT CODE FOUND\n" + "\n".join(self._found_by_code())] if any(self.found) else [])])
        numbered = [{"number": number, **lesson} for number, lesson in enumerate(self.lessons, 1)]
        checked = self.runner.ask(CHECK_SYSTEM + LESSON_CHECK, f"{facts}\n\n{'=' * 60}\nTHE REVIEW TO CHECK (a list of piloting lessons; check each one's claim and "
                                                               f"evidence)\n{json.dumps(numbered, indent=1, ensure_ascii=False)}", schema=LESSON_CHECK_SCHEMA)
        self.problems = list((checked.data or {}).get("problems") or [])
        kept = [_put_right(lesson, number, notes, self.problems) for number, (lesson, notes) in enumerate(zip(self.lessons, self.found, strict=True), 1)]
        self.lessons = [lesson for lesson in kept if lesson is not None]
        self.dropped = len(kept) - len(self.lessons)

    def _found_by_code(self) -> list[str]:
        return [f"- lesson {number}: {note}" for number, notes in enumerate(self.found, 1) for note in notes]

    def rule(self, judge, rules) -> None:
        """What a lesson says of a card or a rule is no fact of a game, and the check could not hold it to one: it is ruled on
        from the cards' text and the rules, and only a lesson the ruling upholds goes on."""
        if stating := sum(1 for lesson in self.lessons if states_a_rule(lesson)):
            self.echo(f"asking for a ruling on {stating} lesson(s) that state how a card or a rule works ...")
        rulings = rule_on(self.lessons, judge, self.database, rules=rules if rules is not None else rules_reference())
        kept = []
        for lesson, ruling in zip(self.lessons, rulings, strict=True):
            if states_a_rule(lesson):
                stands = (ruling or {}).get("decision") == UPHELD
                (self.upheld if stands else self.ruled_out).append((lesson, ruling))
                if not stands:
                    continue
            kept.append({**lesson, **({"ruling": ruling} if ruling else {})})
        self.lessons = kept

    def record(self, rewrite_guide: bool) -> None:
        """The lessons on record, those for every deck with the general guide; and how the record stands now."""
        project, generic, games = self.project, self.generic, [path.name for path, _ in self.games]
        general = [lesson for lesson in self.lessons if lesson.get("general")]
        before = {k["id"]: k["status"] for k in [*project.lessons(), *generic.lessons()]}
        self.counts = project.record([lesson for lesson in self.lessons if not lesson.get("general")], games=games, database=self.database)
        self.shared = generic.record(general, games=games, deck_id=project.deck_id) if general else {"added": 0, "validated": 0}
        if (self.shared["added"] or self.shared["validated"]) and rewrite_guide:
            rewrite_generic(generic, self.runner, echo=self.echo, why=f"from {project.deck_id}'s games {', '.join(name[-5:] for name in games)}")
        self.standing = project.lessons()
        self.contested = [k["id"] for k in [*self.standing, *generic.lessons()] if k["status"] == "contested" and before.get(k["id"]) != "contested"]
        self.unverified = [k["id"] for k in self.standing if (not_taught(k) or "").startswith("unverified")]
        if self.contested:
            self.echo(f"contradicted as often as borne out, and no longer taught: {', '.join(self.contested)}")
        self.echo(f"{self.counts['added']} new, {self.counts['validated']} borne out again, {self.dropped} dropped by the fact check, {len(self.ruled_out)} not upheld by a ruling; "
                  f"{len(general)} general, for every deck ({self.shared['added']} new, {self.shared['validated']} borne out again); rewriting the primer ...")
        if self.unverified:
            self.echo(f"on record with no ruling, and kept out of the primer until `fcsim deck rule` has one upheld: {', '.join(self.unverified)}")

    def rewrite_primer(self) -> None:
        held_back = [k for k in self.standing if not taught(k)]
        primer = _within(self.runner, PRIMER_SYSTEM, PRIMER_WORDS, "\n\n".join([
            self.title, self.listed, "THE PRIMER AS IT STANDS\n" + (self.project.primer() or "(none yet)"),
            "LESSONS RECORDED\n" + "\n".join(f"- [{k['status']}, {len(k['games'])} game(s), {k['kind']}] {k['claim']} "
                                             f"(cards: {', '.join(k['cards']) or '-'})" for k in self.standing if taught(k)),
            *(["NOT TO BE TAUGHT\n" + "\n".join(f"- [{not_taught(k)}] {k['claim']}" for k in held_back)
               + "".join(f"\n- [{ruling['decision'] if ruling else 'no ruling could be had'}: {(ruling or {}).get('explanation', '')}] {lesson['claim']}"
                         for lesson, ruling in self.ruled_out)]
              if held_back or self.ruled_out else []),
            "Write the primer."]), "primer", "Keep opening hands and every lesson that is not marked as seen once, in full, and every line that "
            "earns its place; shorten or drop what was seen once, and say nothing twice.", self.echo)
        write_whole(self.project.path / "primer.md", primer + "\n")
        self.primer_words = len(primer.split())
        self.strangers = self.project.primer_problems(self.database)  # a card the primer names and the list does not run: flagged, for its owner to put right
        if self.strangers:
            self.echo(f"the primer names card(s) that are not in the list: {', '.join(self.strangers)}")

    def write_note(self) -> Path:
        """What the study came to, for the deck's owner."""
        reviews = self.project.path / "reviews"
        note = reviews / f"{date.today()}-lessons-{len(list(reviews.glob('*-lessons-*'))) + 1}.md"
        sections = [
            ("## How it was piloted, game by game", [f"- `{row.get('game', '')}` **Keep:** {row.get('keep', '')} **Mana:** {row.get('mana', '')} **Attacks:** {row.get('attacks', '')}"
                                                     for row in self.piloting] or ["- not said"]),
            ("## What the fact check found", [f"- ({'put right' if p.get('stands') and p.get('corrected') else 'dropped'}) {p['claim']} Record: {p['record']}" for p in self.problems]
             or ["- nothing"]),
            ("## Rulings on the lessons that state how a card or a rule works", [
                "Asked of the judge with the cards' text and the rules, and nothing of the games. Only a lesson that was upheld is recorded.", "",
                *(f"- (upheld{', rules ' + ', '.join(ruling['rules']) if ruling['rules'] else ''}) {lesson['claim']} Ruling: {ruling['explanation']}" for lesson, ruling in self.upheld),
                *(f"- (NOT RECORDED: {ruling['decision'] if ruling else 'no ruling could be had'}) {lesson['claim']} Ruling: {(ruling or {}).get('explanation', '')}"
                  for lesson, ruling in self.ruled_out)] if self.upheld or self.ruled_out else []),
            ("## On record with no ruling, and not taught", [f"- {i}" for i in self.unverified]),
            ("## What code found against the computed record", self._found_by_code()),
            ("## Contradicted as often as borne out, and no longer taught", [f"- {i}" for i in self.contested]),
            ("## Cards the primer names that are not in the list", [f"- {name}" for name in self.strangers])]
        lines = [f"# Lessons from {', '.join(path.name for path, _ in self.games)}", "",
                 *(f"- **{k['kind']}**{' (general: to the guide every pilot reads)' if k.get('general') else ''} {k['claim']} _Evidence: {k['evidence']}_" for k in self.lessons)]
        for title, body in sections:
            lines += ["", title, "", *body] if body else []
        write_whole(note, "\n".join(lines) + "\n")
        return note

    def log(self, note: Path) -> None:
        self.project.log("; ".join([
            f"studied {len(self.games)} game(s): {self.counts['added']} new lesson(s), {self.counts['validated']} validated, {self.dropped} dropped by the fact check"
            + (f", {len(self.ruled_out)} not upheld by a ruling on the card's text" if self.ruled_out else ""),
            f"primer rewritten ({self.primer_words} words)",
            *([f"{', '.join(self.contested)} contested"] if self.contested else []),
            *([f"{', '.join(self.unverified)} unverified and left out of the primer"] if self.unverified else []),
            *([f"THE PRIMER NAMES CARDS NOT IN THE LIST: {', '.join(self.strangers)}"] if self.strangers else [])]) + f". See `{note.relative_to(self.project.path)}`.")

    def result(self, note: Path) -> dict:
        return {"project": str(self.project.path), **self.counts, "general_added": self.shared["added"], "general_validated": self.shared["validated"],
                "dropped": self.dropped, "not_upheld": len(self.ruled_out), "unverified": self.unverified, "primer_words": self.primer_words, "note": str(note),
                "contested": self.contested, "primer_cards_not_in_list": self.strangers}


def _put_right(lesson: dict, number: int, notes: list[str], problems: list[dict]) -> dict | None:
    """The lesson with what the checks found said beside its evidence, or None if one of the problems undoes it."""
    if notes:
        lesson = {**lesson, "evidence": f"{lesson.get('evidence', '')} (The computed record: {'; '.join(notes)}.)"}
    mine = [p for p in problems if p.get("lesson") == number or (p.get("lesson") is None and (
        p["claim"][:60].lower() in (lesson["claim"] + " " + lesson["evidence"]).lower() or lesson["claim"][:60].lower() in p["claim"].lower()))]
    if any(not p.get("stands") or not str(p.get("corrected") or "").strip() for p in mine):
        return None
    if not mine:
        return lesson
    # A count off by one, a wrong round: the lesson stands, said with the fact put right. The claim is replaced only by a
    # correction of the claim. A problem the check found in the evidence came back with the evidence corrected, and six
    # lessons had their advice replaced by an account of a game that way.
    of_claim = [p for p in mine if difflib.SequenceMatcher(None, str(p["corrected"]).lower(), lesson["claim"].lower()).ratio() >= 0.5]
    return {**lesson, "claim": str(of_claim[-1]["corrected"]).strip() if of_claim else lesson["claim"],
            "evidence": lesson["evidence"] + " (Put right by the fact check: " + "; ".join(p["record"] for p in mine) + ")"}


def _within(runner, system: str, words: int, prompt: str, what: str, cut: str, echo) -> str:
    """A text of about so many words. It is read at the start of every session of every game, so length is a cost; but the
    count is a guide, not a cutoff, and a text a third over it that earns its lines is kept. Only one half again as long is
    asked for once more, with the count and what to `cut`; what comes back is used whatever its length."""
    text = runner.ask(system.format(words=words), prompt).text.strip()
    if len(text.split()) > words * 1.5:
        echo(f"the {what} came back at {len(text.split())} words against a guide of {words}; asking once more ...")
        text = runner.ask(system.format(words=words), f"THE {what.upper()} YOU WROTE\n{text}\n\nIt is {len(text.split())} words against a guide of {words}. "
                                                      f"{cut} Write the {what}.").text.strip() or text
    return text


def rewrite_generic(generic: GenericGuide, runner, *, echo=print, why: str = "") -> str:
    """The guide every pilot reads, rewritten from what it says now and the general lessons on record. What comes
    back is marked from the record, not by its writer (`project.mark_guide`): which bullets were seen once, which
    rest on no lesson at all, and none that rests only on lessons no longer taught."""
    echo("rewriting the general guide every pilot reads ...")
    lessons = generic.lessons()
    guide = _within(runner, GENERIC_SYSTEM, GENERIC_WORDS, "\n\n".join([
        "THE GUIDE AS IT STANDS\n" + (generic.primer() or "(none yet)"),
        "GENERAL LESSONS RECORDED\n" + ("\n".join(f"- {k['id']} [{standing_told(k)}, {len(k['games'])} game(s) of {len(k.get('decks', []))} deck(s), {k['kind']}] {k['claim']} "
                                                   f"(evidence: {' | '.join(k['evidence'])[:400]})" for k in lessons) or "(none)"),
        "Write the guide."]), "guide", "Keep every validated lesson in full, and every line that earns its place; shorten or drop "
        "what rests on a tentative lesson or on none, say nothing twice, and keep each bullet's ids.", echo)
    if not guide:
        return generic.primer()
    guide = mark_guide(guide, lessons)
    generic.path.mkdir(parents=True, exist_ok=True)
    write_whole(generic.path / "primer.md", guide + "\n")
    generic.log(f"guide rewritten {why} ({len(guide.split())} words; {sum(k['status'] == 'validated' for k in lessons)} validated lesson(s) of {len(lessons)}).")
    return guide
