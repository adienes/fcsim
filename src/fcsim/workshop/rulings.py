"""A lesson that states a rule is ruled on as a rule: from the cards' text and the rules reference, never from a game.

The fact check of `deck learn` holds a lesson's account of a game against what code computed of that game. It was
never asked whether what the lesson says of a card is true, and could not have been: its facts are a game's, and a game
shows what a table did on an auditor's word. Lesson L011 of the Hearthhull project said its drain "works from the
moment Hearthhull is on the battlefield, at 0 or 3 counters just as at 8", on the evidence that an auditor had made the
pilot apply it at 3. The auditor was wrong (rules 721.2 and 721.4), the account of the game was accurate, the check
found nothing, and the next pilot was taught to do it.

So a lesson that states how a card or a rule works (`lessons.states_a_rule`) goes to the judge role, with:

- the cards it lists and those its claim names besides (`cards_of`), each as every model is shown a card
  (`Card.reading`: a level's abilities gathered in one line under the level that gives them), with its cost, its type
  line, its power and toughness, and the official rulings on it;
- the rules it cites by number, and for each keyword ability its cards have, the glossary's entry and the rules that
  entry points to, quoted from the pinned rules reference;

and with nothing of the game: no evidence, no finding, no account. The judge answers `upheld`, `overruled` (the text or
a rule says otherwise) or `unsupported` (what it was shown does not settle it). Only a lesson that is upheld is recorded
by a study and taught; the ruling is kept on the lesson with the card text it was made on (`ruling`), so that a later
reader can see what it rested on, and an erratum shows. `fcsim deck rule` puts lessons already on record to the same
question. The judge is a model, and its ruling is one reading too; what is different is what it reads.
"""

from __future__ import annotations

from datetime import date

from ..audit.judge import Judge
from ..audit.tabletext import card_reference
from ..cards import CardDatabase
from ..rules import RulesError, RulesReference
from .lessons import UPHELD, not_taught, rests_on_a_finding, standing_told, states_a_rule
from .naming import cards_meant

DECISIONS = (UPHELD, "overruled", "unsupported")
_RULES_A_KEYWORD = 12      # how many rules of a section a keyword's glossary entry points to are quoted
_RULINGS_A_CARD = 8        # how many of a card's official rulings are shown, the latest

SYSTEM = """\
You are the judge for a table of Magic: The Gathering (Commander) played by AI agents. You are not ruling on a game. \
You are given statements about what cards and rules do, each taken from a piloting lesson that will be read by every \
later pilot of a deck as fact, and you decide whether each is true under the cards' oracle text and the Comprehensive \
Rules.

You are shown, for each lesson, the claim, the cards it names with their text and official rulings, and the rules it \
cites or that its cards' keyword abilities point to. Rule from those and from nothing else. You are shown no game, on \
purpose: that a table once did something, or that an auditor once ruled it, is no evidence of what a card does.

How a card is shown. A leveler, a Class or a station card gives some abilities only at a level. Each level is one \
line: "With 8 or more charge counters on it, it has: ...". Everything inside that line the card has only at that level \
(rules 711, 716, 721); only what stands outside such a line it has at all times.

Judge only what a claim says or assumes about what a card or a rule does. Its advice (what to do, when, against whom) \
is not yours to judge and is no ground for any decision. For each lesson decide:
- upheld: every such statement is borne out by the card text, the rulings and the rules shown.
- overruled: one of them is contradicted by what you are shown. Quote the words that contradict it.
- unsupported: one of them is neither borne out nor contradicted by what you are shown, and the lesson depends on it. \
Do not fill the gap from memory of a card or a rule: say what you would need to see.

`explanation` is one to three sentences quoting the text you relied on. `rules` lists the numbers of the rules you \
relied on, from those shown. Answer for every lesson, by its number, in the required JSON form."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["rulings"], "properties": {"rulings": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["lesson", "decision", "explanation", "rules"],
    "properties": {"lesson": {"type": "integer"}, "decision": {"type": "string", "enum": list(DECISIONS)}, "explanation": {"type": "string"},
                   "rules": {"type": "array", "items": {"type": "string"}}}}}}}


def rules_reference() -> RulesReference | None:
    """The pinned rules, or None where they cannot be read: a ruling is then made on the card text alone, and says so."""
    try:
        return RulesReference()
    except RulesError:
        return None


def cards_of(lesson: dict, database: CardDatabase) -> list[str]:
    """The cards a ruling on a lesson is shown: those it lists, and those its claim names besides (`naming.cards_meant`).
    A lesson said that six lands make no colour alone and listed two of them."""
    listed = [name for name in lesson.get("cards") or [] if isinstance(name, str)]
    return list(dict.fromkeys([*listed, *cards_meant(str(lesson.get("claim", "")), database)]))


def card_texts(lesson: dict, database: CardDatabase) -> dict[str, str]:
    """Each card a lesson speaks of, with its text as a model is shown it, one line a card; None for a name the card data has not."""
    found = {name: database.find(name) for name in cards_of(lesson, database)}
    return {(card.name if card is not None else name): (card.read if card is not None else None) for name, card in found.items()}


def rules_quoted(lesson: dict, database: CardDatabase, rules: RulesReference | None) -> list[str]:
    """The rules a ruling on this lesson is shown: every rule the lesson names by number, and for each keyword ability
    of its cards the glossary's entry with the rules it points to (a rule and its parts; a section's first rules)."""
    if rules is None:
        return []
    said = " ".join([str(lesson.get("claim", "")), *(f"rule {number}" for number in lesson.get("rules") or [])])
    quoted = Judge(None, database, rules=rules).cited(said)
    keywords = dict.fromkeys(keyword for name in cards_of(lesson, database) if (card := database.find(name)) is not None for keyword in card.keywords)
    for keyword in keywords:
        try:
            entry = rules.get_glossary(keyword)["entry"]
        except RulesError:
            continue
        quoted.append(" ".join(entry["text"].split()))
        for number in entry.get("references", []):
            try:
                if "." in number:
                    rule = rules.get_rule(number)["rule"]
                    quoted += [rule["text"], *(rules.get_rule(child)["rule"]["text"] for child in rule.get("children", [])[:_RULES_A_KEYWORD])]
                else:
                    quoted += [found["text"] for found in rules.get_section(number, limit=_RULES_A_KEYWORD)["rules"]]
            except RulesError:
                continue
    return list(dict.fromkeys(quoted))


def question(numbered: list[tuple[int, dict]], database: CardDatabase, rules: RulesReference | None) -> str:
    """What the judge is given: each lesson's claim, its cards and its rules, and nothing of any game."""
    parts = []
    for number, lesson in numbered:
        cards = card_reference(cards_of(lesson, database), database, rulings_per_card=_RULINGS_A_CARD)
        quoted = rules_quoted(lesson, database, rules)
        parts.append("\n".join([f"LESSON {number}", f"CLAIM: {' '.join(str(lesson.get('claim', '')).split())}",
                                "CARDS\n" + (cards or "(the card data has none of the cards it names)"),
                                "RULES\n" + ("\n".join(quoted) if quoted else "(none cited, and no keyword of its cards has a glossary entry)" if rules is not None
                                             else "(the rules reference could not be read: rule on the card text alone)")]))
    return "\n\n".join(parts) + "\n\nRule on each lesson."


def rule_on(lessons: list[dict], runner, database: CardDatabase, *, rules: RulesReference | None = None) -> list[dict | None]:
    """A ruling for each of `lessons`, in order, from one question to the judge: {"decision", "explanation", "rules",
    "cards", "on", "by"}, `cards` being the text each was ruled on. None for a lesson that states no rule, which is not
    asked about, and for one the judge gave no answer for: such a lesson has no ruling, which upholds nothing."""
    asked = [(index + 1, lesson) for index, lesson in enumerate(lessons) if states_a_rule(lesson) is not None]
    if not asked:
        return [None] * len(lessons)
    reply = runner.ask(SYSTEM, question(asked, database, rules), schema=SCHEMA)
    answers = {answer.get("lesson"): answer for answer in (reply.data or {}).get("rulings") or [] if isinstance(answer, dict) and answer.get("decision") in DECISIONS}
    by = getattr(reply, "model", None) or getattr(runner, "model", None)
    return [{"decision": answers[number]["decision"], "explanation": " ".join(str(answers[number].get("explanation", "")).split()),
             "rules": [str(rule) for rule in answers[number].get("rules") or []], "cards": card_texts(lesson, database), "on": str(date.today()),
             **({"by": by} if by else {})} if (number := index + 1) in answers and states_a_rule(lesson) is not None else None
            for index, lesson in enumerate(lessons)]


def rule_recorded(book, runner, database: CardDatabase, *, ids: list[str] | None = None, again: bool = False, rules: RulesReference | None = None, echo=print) -> dict:
    """Put lessons already on record to the judge, and record what it rules (`Guidance.rule`): those that state a rule
    and have no ruling yet, or with `again` those that have one too; of `ids` only, where ids are given. A lesson that
    states no rule is not asked about, and naming one says so. Returns {"asked", "by_decision", "not_rules"}."""
    wanted = [lesson for lesson in book.lessons() if not ids or lesson["id"] in ids]
    not_rules = [lesson["id"] for lesson in wanted if ids and states_a_rule(lesson) is None]
    asked = [lesson for lesson in wanted if states_a_rule(lesson) is not None and (again or not lesson.get("ruling"))]
    if not asked:
        return {"asked": [], "by_decision": {}, "not_rules": not_rules}
    echo(f"asking for a ruling on {len(asked)} lesson(s) of {book.path.name}: {', '.join(lesson['id'] for lesson in asked)} ...")
    made = rule_on(asked, runner, database, rules=rules if rules is not None else rules_reference())
    return {"asked": [lesson["id"] for lesson in asked], "not_rules": not_rules,
            "by_decision": book.rule({lesson["id"]: ruling for lesson, ruling in zip(asked, made, strict=True) if ruling is not None})}


def listed(books: list, database: CardDatabase | None = None, *, kinds: list[str] | None = None, rules_only: bool = False) -> list[dict]:
    """The lessons on record in these projects, a row each, with what code can say of each and no model asked: how it
    stands, the games behind it, whether it states how a card or a rule works and why it is taken to, whether its
    evidence rests on an audit finding, what was ruled of it, and (with the card data) its cards' text as a model is
    shown it. `kinds` keeps lessons of those kinds; `rules_only` those that state a rule."""
    rows = []
    for book in books:
        for lesson in book.lessons():
            why = states_a_rule(lesson)
            if (kinds and lesson["kind"] not in kinds) or (rules_only and why is None):
                continue
            rows.append({"project": book.path.name, "id": lesson["id"], "kind": lesson["kind"], "standing": standing_told(lesson), "status": lesson["status"],
                         "games": lesson["games"], "claim": lesson["claim"], "states_a_rule": why, "rests_on_a_finding": rests_on_a_finding(lesson),
                         "taught": not_taught(lesson) is None, "ruling": lesson.get("ruling"), "evidence": lesson["evidence"],
                         "cards": card_texts(lesson, database) if database is not None else dict.fromkeys(lesson.get("cards") or [])})   # with no card data, the names it lists
    return rows


def render_listed(rows: list[dict], *, text: bool = False, evidence: bool = False) -> str:
    """The rows of `listed`, for a person: one lesson a paragraph, with its evidence and its cards' text where asked."""
    ruled = [row for row in rows if row["states_a_rule"]]
    lines = [f"{len(rows)} lesson(s) on record" + (f"; {len(ruled)} state how a card or a rule works, {sum(1 for row in ruled if (row['ruling'] or {}).get('decision') == UPHELD)} of them "
                                                   f"upheld by a ruling and {sum(1 for row in ruled if not row['ruling'])} with none; "
                                                   f"{sum(1 for row in ruled if row['rests_on_a_finding'])} of them have evidence that speaks of an auditor or a ruling at the table"
                                                   if ruled else "") + "."]
    for row in rows:
        games = ", ".join(game.rsplit("_", 1)[-1] for game in row["games"]) or "none"
        lines += ["", f"{row['project']} {row['id']}  {row['kind']}  {row['standing']}" + ("" if row["taught"] else ", NOT TAUGHT") + f"  games: {games}"
                  + ("  EVIDENCE RESTS ON AN AUDIT FINDING" if row["rests_on_a_finding"] else ""),
                  f"  {row['claim']}"]
        if row["states_a_rule"]:
            ruling = row["ruling"]
            lines.append(f"  states a rule ({row['states_a_rule']}); " + (f"ruling of {ruling.get('on', '?')}: {ruling['decision']}" + (f", rules {', '.join(ruling['rules'])}" if ruling.get("rules") else "")
                                                                             + f": {ruling.get('explanation', '')}" if ruling else "no ruling"))
        lines += [f"  evidence: {said}" for said in (row["evidence"] if evidence else [])]
        lines += [f"    {name}: {said if said is not None else '(not in the card data)'}" for name, said in (row["cards"].items() if text else [])]
    return "\n".join(lines)
