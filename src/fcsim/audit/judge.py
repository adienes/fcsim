"""The judge: the appeal from the auditor, and the second look at a finding that decides a game.

It is asked when a player contests a finding (`rule`), and when putting a finding into effect takes a player out of the
game though nobody contested it (`review`). Like the auditor it sees public information only and is rebuilt for every
call. It is given the finding, the play in question, the cards with their official rulings, and the text of every rule
that was cited, so that a rule number cannot be bluffed.
"""

from __future__ import annotations

import re

from ..agents import Reply
from ..cards import CardDatabase
from ..rules import RulesError, RulesReference
from ..table import Table
from .auditor import record, reference
from .tabletext import describe

_WHO = """\
You are the judge for a game of Magic: The Gathering (Commander) played by AI agents. You never \
play and you never comment on strategy. A rules auditor checks each stretch of play. """

_TABLE = """\
How this table works. The table is a virtual tabletop, not a rules engine: it enforces zones, \
turn order, priority and hidden information, and knows no card text. Players carry out every \
card effect themselves, as logged actions. A payment is announced by tapping permanents, by spending \
mana from the player's mana pool, and sometimes with a note; the table has already checked that what \
was tapped and spent can make the cost, colors included, unless there is a note. What a mana ability \
costs beside the tap (a Treasure sacrificed, life, a Talisman's damage) and what a payment names as \
sacrificed or discarded the table carries out itself and logs; the damage of infect and toxic it deals \
as counters. An activated ability's own cost it pays as well, where the ability is one printed on the card (the \
tap or untap of its source, its sacrifice or exile, a discard, life, counters, a planeswalker's loyalty), \
and a part it did not pay is a "table warning" of that event. A planeswalker's printed loyalty as it \
enters, a suspended card's time counter in its owner's upkeep and a Class's level as its level ability \
resolves are the table's own doing too; and a commander that another player's effect puts into its owner's \
hand or library goes there, with the table's question to its owner, and the answer, in the record. Mana made and not \
spent at once is in the player's mana pool, shown on the board, and the table empties it as each step \
ends unless the effect that made it keeps it longer. Effects that live on no card are written as notes on a \
permanent. What the table enforces is nobody's error: that cards are conserved, whose turn and \
priority it is, and mulligans (in multiplayer the first mulligan is free, rule 103.5c). Hidden \
cards appear as counts, and the table guarantees a player really had the cards they used."""

_RULING = """\
`explanation` is two or three sentences for the table, quoting the text you relied on. `ruling` is \
one sentence stating the point in general terms ("In multiplayer the first mulligan is free, so \
a player who mulligans once keeps seven cards"). It is shown to every player and to the auditor \
for the rest of the game, so that the same question is not argued twice; leave it empty if the \
dispute was about what happened rather than about a rule.

Answer in the required JSON form."""

SYSTEM = _WHO + """It has \
reported a problem, and the player it concerns says the auditor is wrong. You decide, under the \
Comprehensive Rules and the cards' oracle text, and your decision is final.

""" + _TABLE + """

Neither side has standing with you: the auditor raises false alarms and players argue their own \
corner. Go by what you can quote. RULES CITED gives the text of each rule number either side \
named, so check that it says what they claim. Decide:
- uphold: the auditor is right. The player must make the fix the auditor described.
- overrule: the play was correct, or the table's conventions explain it. Nothing changes.
- amend: there is a real problem, but the auditor's account or fix is wrong. Give the right fix in \
`fix`, as instructions the player can carry out now. Prefer a repair going forward over undoing \
play, and the smallest one that puts the game right.

""" + _RULING

# In one game a late audit read the second stretch of a turn without the first, reported as never put on the stack a
# trigger that had resolved there, and the trigger then queued took a player from 6 life to -3 and ended the game.
REVIEW = _WHO + """What it finds is put into effect: a trigger it says was missed is put in front of its \
controller, an error it reports is corrected. One of its findings has now taken a player to the point of losing \
the game, and nobody contested it. You look at it a second time before the player is removed, because nothing \
brings a player back, and you decide under the Comprehensive Rules and the cards' oracle text. Your decision is final.

""" + _TABLE + """

The auditor raises false alarms, and it read one stretch of play: you are given the whole of the turn the \
finding is about and everything since. Read all of it before you believe that something was missing: what the \
auditor reported as never done may have been done before the stretch it read, and what it reported as wrong may \
already have been put right. Go by what you can quote, and name the event you relied on. Decide:
- uphold: the finding is right, and what was done for it was owed. It stands, and the player loses.
- overrule: the finding is wrong, or what it asked for had already happened. What was done for it is undone, \
and the game goes on from there.

""" + _RULING

DECISION_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["decision", "explanation", "fix", "ruling"],
    "properties": {"decision": {"type": "string", "enum": ["uphold", "overrule", "amend"]}, "explanation": {"type": "string"},
                   "fix": {"type": "string"}, "ruling": {"type": "string"}},
}
REVIEW_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["decision", "explanation", "ruling"],
    "properties": {"decision": {"type": "string", "enum": ["uphold", "overrule"]}, "explanation": {"type": "string"}, "ruling": {"type": "string"}},
}
_RULE_NUMBER = re.compile(r"\b(\d{3}\.\d+[a-z]?)\b")


class Judge:
    def __init__(self, runner, database: CardDatabase, *, rules: RulesReference | None = None, context: str = ""):
        self.runner, self.database, self.rules, self.context = runner, database, rules, context

    def cited(self, *texts: str) -> list[str]:
        """The text of every rule number named in `texts`, from the pinned rules; a number that does not exist says so."""
        found = []
        for number in dict.fromkeys(n for text in texts for n in _RULE_NUMBER.findall(text)):
            if self.rules is None:
                break
            try:
                found.append(self.rules.get_rule(number)["rule"]["text"])
            except (RulesError, KeyError):
                found.append(f"{number}: there is no rule with this number.")
        return found

    def _materials(self, table: Table, since_event: int, played: str, *cited: str) -> list[str]:
        """What both questions end with: the rules cited, the rulings so far, the play, the table and the cards."""
        view, rules = table.view(None), self.cited(*cited)
        rulings = [f"- (turn {r['turn']}) {r['text']}" for r in table.game.rulings]
        return [*(["RULES CITED\n" + "\n".join(rules)] if rules else []),
                *(["RULINGS ALREADY MADE IN THIS GAME\n" + "\n".join(rulings)] if rulings else []),
                f"{played}\n" + "\n".join(record(table, since_event)),
                "THE TABLE NOW\n" + describe(view, self.database),
                "CARDS\n" + reference(table, view, self.database, since_event, also="\n".join(cited) + "\n"),
                "Rule on the finding."]

    def rule(self, table: Table, since_event: int) -> tuple[dict, Reply]:
        """Decide the contested finding the table is waiting on. `since_event` is where the audited stretch began."""
        detail = table.game.control.detail
        if table.game.control.kind != "dispute":
            raise ValueError("No contested finding is waiting for a ruling.")
        reply = self.runner.ask(SYSTEM, "\n\n".join([
            *([f"ABOUT THIS GAME\n{self.context}"] if self.context else []),
            f"THE AUDITOR'S FINDING (about {table.game.seats[detail['seat']].name})\n{detail['finding']}",
            f"THE PLAYER'S OBJECTION\n{detail['objection']}",
            *self._materials(table, since_event, "WHAT WAS DONE", detail["finding"], detail["objection"])]), schema=DECISION_SCHEMA)
        decision = reply.data
        if decision["decision"] == "amend" and not decision.get("fix", "").strip():
            decision["decision"] = "uphold"  # a problem with no other fix on offer is the auditor's finding
        return decision, reply

    def review(self, table: Table, finding: str, seat: int, since_event: int, done: str) -> tuple[dict, Reply]:
        """Look a second time at a finding nobody contested, because what was done for it takes a player out of the game.
        `since_event` is where the turn the finding is about began: the whole of it is given, and everything since.
        `done` says what was done for the finding and who would lose by it."""
        reply = self.runner.ask(REVIEW, "\n\n".join([
            *([f"ABOUT THIS GAME\n{self.context}"] if self.context else []),
            f"THE AUDITOR'S FINDING (about {table.game.seats[seat].name})\n{finding}",
            f"WHAT WAS DONE FOR IT, AND WHY YOU ARE ASKED\n{done}",
            *self._materials(table, since_event, "THE WHOLE TURN THE FINDING IS ABOUT, AND WHAT HAS BEEN DONE SINCE", finding)]), schema=REVIEW_SCHEMA)
        return reply.data, reply
