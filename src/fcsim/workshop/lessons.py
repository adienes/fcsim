"""The lesson record: what a lesson is credited with, how it stands, and whether it is taught.

A lesson's record, one JSON object to a line of lessons.jsonl:

    id, claim, kind, cards, recorded     what it says, and when it was first written down
    games, evidence                      the games in which there is evidence for it, and that evidence
    against_games, against               the games whose evidence goes against it, and that evidence
    status                               tentative, validated or contested: computed from the four above (`standing`)
    stale                                whether every card it leans on has left the list
    decks, restates_doubted              which decks taught a general lesson; a lesson it was said to restate, and was not merged into
    rules, ruling                        for a lesson that states a rule: the rule numbers it rests on, and what a judge ruled of it

Two things are asked of a lesson before it is taught, and they are different things. Whether games bear it out is its
`status`. Whether what it says of a card or a rule is true is no question for a game at all: a game shows what a table
did, and a table does what an auditor rules. A lesson that states how a card or a rule works (`states_a_rule`) is
therefore ruled on, from the card's text and the rules reference (`workshop.rulings`), and is taught only once a ruling
upholds it (`ruled`, `taught`). One was recorded on the strength of an audit finding that was itself wrong, and taught
every later pilot of the deck to do the illegal thing.

Nothing here asks a model anything. What is automatic is only what the records themselves can show.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from .naming import TAG

RULE_KINDS = frozenset({"how_a_card_works"})   # the kinds of lesson whose whole point is what a card or a rule does
UPHELD = "upheld"                              # the one decision of a ruling that lets a lesson be taught
_RULE_NUMBER = re.compile(r"\b\d{3}\.\d+[a-z]?\b")
_OF_AN_AUDIT = re.compile(r"\b(?:auditor|audit(?:ed|s)?|judge|rul(?:ed|ing))\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?:;])\s+")


def mentions(text: str, game: str) -> bool:
    """Whether a text names a game: by its directory's name, or by the number that name ends in ("Game 0034")."""
    number = game.rsplit("_", 1)[-1]
    return game in text or (number.isdigit() and re.search(rf"(?<!\d){number}(?!\d)", text) is not None)


def cited_games(lesson: dict, games: list[str]) -> list[str]:
    """Which of the games studied a lesson has evidence in: those it lists under `games` or names in its evidence. A
    study of one game can only mean that game. From several, a lesson that names none of them is credited with none."""
    said = " ".join([str(lesson.get("evidence", "")), *(str(g) for g in lesson.get("games") or [])])
    return list(games) if len(games) == 1 else [game for game in games if mentions(said, game)]


def standing(lesson: dict) -> str:
    """A lesson's status, from the games for and against it: contested once it has been contradicted as often as
    borne out, validated when two or more games bear it out, tentative otherwise. A contested lesson is kept and
    not taught, like a stale one, and is taught again if later games outweigh the ones against it."""
    support, against = len(lesson["games"]), len(lesson.get("against_games", []))
    return "contested" if against and against >= support else "validated" if support >= 2 else "tentative"


def _forms(card: str, beside: set[str]) -> list[str]:
    """How a text may name a card: in full, by the part of its name before a comma ("Hearthhull"), or by a word of its
    name that no other of the cards beside it has ("Zuko", "Isshin")."""
    others = {word for other in beside - {card} for word in re.findall(r"\w{4,}", other)}
    return [card, card.split(",")[0], *(word for word in re.findall(r"\w{4,}", card) if word not in others and word[0].isupper())]


def states_a_rule(lesson: dict) -> str | None:
    """Why a lesson is taken to state how a card or a rule works, or None for advice. Three things say so, none of
    them a judgement: its kind is one of `RULE_KINDS`; it cites a rule by number; or a sentence of its claim begins with
    the name of one of its cards, and so says what the card is or does ("Twilight Prophet makes each opponent lose X
    life") where advice begins with what the pilot is to do ("Cast", "Hold", "Keep"). The last errs on the side of
    asking: a lesson that only describes a card is ruled on, and upheld."""
    claim, cards = str(lesson.get("claim", "")), {card for card in lesson.get("cards") or [] if isinstance(card, str)}
    if lesson.get("kind") in RULE_KINDS:
        return f"its kind is {lesson['kind']}"
    cited = _RULE_NUMBER.search(claim)
    if cited or lesson.get("rules"):
        return f"it cites rule {cited[0] if cited else ', '.join(map(str, lesson['rules']))}"
    for sentence in _SENTENCE.split(claim):
        said = sentence.lstrip(" \"'“‘(*_")
        named = next((card for card in sorted(cards) for form in _forms(card, cards) if re.match(rf"{re.escape(form)}(?:'s|’s)?\b", said)), None)
        if named:
            return f"a sentence of it says what {named} is or does"
    return None


def rests_on_a_finding(lesson: dict) -> bool:
    """Whether a lesson's evidence speaks of an auditor, an audit, a judge or a ruling: what was found at the table,
    which is one reader's word on the day, and not what the card says."""
    return bool(_OF_AN_AUDIT.search(" ".join(map(str, lesson.get("evidence") or [])) if isinstance(lesson.get("evidence"), list) else str(lesson.get("evidence", ""))))


def ruled(lesson: dict) -> str | None:
    """How a lesson stands as a statement of a rule: the decision of its ruling ("upheld", "overruled", "unsupported"),
    "unruled" for one that states a rule and has no ruling, and None for advice, of which no ruling is asked."""
    if states_a_rule(lesson) is None:
        return None
    return str((lesson.get("ruling") or {}).get("decision") or "unruled")


def not_taught(lesson: dict) -> str | None:
    """Why a lesson on record is kept and not taught, or None for one that is taught: no card it leans on is in the
    list, games have gone against it as often as for it, or it states a rule that no ruling has upheld."""
    if lesson.get("stale"):
        return "stale: no card it leans on is in the list"
    if lesson.get("status", standing(lesson)) == "contested":
        return "contested: games have gone against it as often as they bore it out"
    decision = ruled(lesson)
    if decision == "unruled":
        return "unverified: it states how a card or a rule works, and no ruling from the card's text and the rules has upheld it"
    if decision not in (None, UPHELD):
        return f"{decision} by a ruling: {' '.join(str((lesson.get('ruling') or {}).get('explanation', '')).split())}"
    return None


def taught(lesson: dict) -> bool:
    return not_taught(lesson) is None


def standing_told(lesson: dict) -> str:
    """A lesson's standing in a word, for a list of lessons: why it is not taught, in its first word, or else its status."""
    held = not_taught(lesson)
    return held.split(":")[0].split(" by ")[0] if held else lesson.get("status", standing(lesson))


def read_lessons(path: Path) -> list[dict]:
    """The lessons on record, each credited with the games its evidence is from and standing as those games leave it.

    Lessons written before evidence was matched to games were credited with every game of each batch they were
    studied in: thirteen games, for one with five pieces of evidence. Where the evidence names its games, those
    are the games; where it names none, there is at most one game to a piece of evidence."""
    lessons = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.is_file() else []
    for lesson in lessons:
        said = " ".join(lesson["evidence"])
        lesson["games"] = [g for g in lesson["games"] if mentions(said, g)] or lesson["games"][:len(lesson["evidence"])]
        lesson["status"] = standing(lesson)
    return lessons


_NEGATION = re.compile(r"\b(?:not|never|no|nor|without|avoid|stop|refuse|cannot|can't|don't|doesn't|won't|isn't|aren't|instead of|rather than)\b", re.IGNORECASE)


def reversal(old: dict, new_claim: str, cards: list[str]) -> str | None:
    """Why `new_claim` may say the opposite of the lesson `old`, or None: the cards both name come in another
    order ("cast Zuko before Isshin", "cast Isshin before Zuko"), or one is put in the negative and the other is
    not. Cheap, and wrong in the safe direction: a restatement it doubts is kept as a lesson of its own."""
    def order(claim: str) -> list[str]:
        at, both = {}, {*old.get("cards", []), *cards}
        for card in both:
            found = [m.start() for form in _forms(card, both) if (m := re.search(rf"\b{re.escape(form)}\b", claim))]
            if found:
                at[card] = min(found)
        return sorted(at, key=at.get)
    before, after = order(old["claim"]), order(new_claim)
    shared = [card for card in before if card in after]
    if len(shared) >= 2 and shared != [card for card in after if card in before]:
        return "it names " + " and ".join(shared[:2]) + " in the other order"
    if bool(_NEGATION.search(old["claim"])) != bool(_NEGATION.search(new_claim)):
        return "one is put in the negative and the other is not"
    return None


def merge_lessons(known: list[dict], lessons: list[dict], *, games: list[str], prefix: str, deck_id: str | None = None) -> tuple[int, int]:
    """Merge what a study of `games` observed into the lessons on record, in place: (added, newly validated).

    Each lesson is credited only with the games it has evidence in (`cited_games`), and keeps the rule numbers it rests
    on and the ruling made of it, where it came with them. A lesson restated with a ruling that upholds it, where the
    lesson on record has none, is recorded in the words that were ruled on: a ruling is of a claim as it is worded. It is an old lesson borne out
    again only when its writer, who was shown the record, names that lesson in `same_as`, and no reversal shows
    between the two claims (`reversal`); or when it is the old claim word for word. Likeness of wording decides
    nothing: "cast Isshin before Zuko" is very like "cast Zuko before Isshin". Anything else is a new lesson,
    tentative, and one whose `same_as` was doubted says which lesson under `restates_doubted`. The same games
    studied again are not a second witness.

    A lesson that names an old one in `contradicts` is evidence against it: recorded there under `against`, with its
    games, and the old lesson's standing falls with it (`standing`). The new claim is still recorded as a lesson of
    its own. `deck_id` records which deck taught it, for lessons shared by every deck."""
    added = 0
    was = {k["id"]: k["status"] for k in known}
    for lesson in lessons:
        claim = " ".join(str(lesson.get("claim", "")).split())
        if not claim:
            continue
        cited, evidence = cited_games(lesson, games), str(lesson.get("evidence", ""))
        cards = [c for c in lesson.get("cards", []) if isinstance(c, str)]
        opposed = next((k for k in known if k["id"] == str(lesson.get("contradicts") or "").strip()), None)
        fresh = [g for g in cited if opposed is not None and g not in opposed.get("against_games", [])]
        if fresh:
            opposed["against_games"] = [*opposed.get("against_games", []), *fresh]
            opposed["against"] = [*opposed.get("against", []), evidence]
        named = next((k for k in known if k["id"] == str(lesson.get("same_as") or "").strip() and k is not opposed), None)
        doubt = reversal(named, claim, cards) if named is not None else None
        match = named if named is not None and doubt is None else next((k for k in known if k["claim"].lower() == claim.lower()), None)
        ruling = {key: lesson[key] for key in ("rules", "ruling") if lesson.get(key)}
        if match is not None:
            if (ruling.get("ruling") or {}).get("decision") == UPHELD and not match.get("ruling"):
                match.update(ruling, claim=claim)
            fresh = [g for g in cited if g not in match["games"]]
            if fresh:
                match["games"] += fresh
                match["evidence"].append(evidence)
                if deck_id and deck_id not in match.setdefault("decks", []):
                    match["decks"].append(deck_id)
            continue
        number = max((int(k["id"][len(prefix):]) for k in known if re.fullmatch(rf"{prefix}\d+", k["id"])), default=0) + 1  # never an id in use
        known.append({"id": f"{prefix}{number:03d}", "claim": claim, "kind": lesson.get("kind", "play"), "status": "tentative", "cards": cards,
                      "evidence": [evidence], "games": cited, "recorded": str(date.today()), **({"decks": [deck_id]} if deck_id else {}),
                      **({"restates_doubted": f"{named['id']}: {doubt}"} if doubt else {}), **({"contradicts": opposed["id"]} if opposed else {}), **ruling})
        added += 1
    for lesson in known:
        lesson["status"] = standing(lesson)
    return added, sum(1 for k in known if k["status"] == "validated" and was.get(k["id"], "tentative") != "validated")


_SEEN_ONCE = re.compile(r"\s*\*?\((?:seen|Seen) once\.?\)\*?\s*")
SEEN_ONCE = "*(Seen once.)* "


def mark_guide(text: str, lessons: list[dict]) -> str:
    """A guide's bullets, each marked by what stands behind it. A bullet ends with the ids of the lessons it rests
    on (`[G004]`, `[G001, G004]`), which whoever wrote the guide is asked for. From those and the record:

    - a bullet resting only on lessons seen in one game begins "*(Seen once.)*", and no other bullet does;
    - a bullet resting only on lessons that are not taught (`not_taught`: contested, stale, or stating a rule that no
      ruling has upheld) is taken out;
    - a bullet with no lesson behind it ends `[seed]`: a line written by hand, or kept from a guide whose lesson is
      gone. It is there on nobody's evidence, and the next rewrite is free to drop it.

    Lines that are not bullets are left alone."""
    by_id = {lesson["id"]: lesson for lesson in lessons}
    lines = []
    for line in text.splitlines():
        bullet = re.match(r"(\s*[-*] )(.*)$", line)
        if not bullet:
            lines.append(line)
            continue
        tag = TAG.search(bullet[2])
        body = re.sub(r"\s+([.,;:])", r"\1", _SEEN_ONCE.sub(" ", bullet[2][:tag.start()] if tag else bullet[2])).strip()  # the writer's own mark goes
        behind = [by_id[i] for i in re.findall(r"[A-Z]\d+", tag[1] if tag else "") if i in by_id]
        kept = [k for k in behind if taught(k)]
        if behind and not kept:
            continue
        once = bool(kept) and all(len(k["games"]) < 2 for k in kept)
        lines.append(f"{bullet[1]}{SEEN_ONCE if once else ''}{body} [{', '.join(k['id'] for k in kept) or 'seed'}]")
    return "\n".join(lines)
