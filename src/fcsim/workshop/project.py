"""A deck project: one deck's identity, kept across revisions of its list (PLAN.md §12.2).

    decks/<name>/
      deck.toml        a stable id, the display name, the commanders
      current.txt      the list as it stands
      primer.md        accepted piloting guidance; goes into the pilot's prompt
      lessons.jsonl    every observation about piloting this deck, with its evidence and its standing
      CHANGELOG.md     what changed in the primer and the list, and why
      reviews/         one file per review

A pilot starts a game knowing nothing but its list, and plays the deck as a stranger would. What one
game teaches (hold the commander until turn four; attack before casting so Laelia's exile has mana
waiting) was lost with the game. A project keeps it: lessons are recorded with the game and round
they came from, stay tentative until a second game bears them out, and only accepted guidance
reaches the primer. The identity is the directory, not the list: swap ten cards and the deck still
knows how it likes to be played, while a lesson that leans on a card no longer in the list is
flagged rather than taught.

A lesson's record, one JSON object to a line of lessons.jsonl:

    id, claim, kind, cards, recorded     what it says, and when it was first written down
    games, evidence                      the games in which there is evidence for it, and that evidence
    against_games, against               the games whose evidence goes against it, and that evidence
    status                               tentative, validated or contested: computed from the four above (`standing`)
    stale                                whether every card it leans on has left the list
    decks, restates_doubted              which decks taught a general lesson; a lesson it was said to restate, and was not merged into

Nothing here asks a model anything. What is automatic is only what the records themselves can show.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path

from ..cards import CardDatabase, read_decklist, resolve, validate_deck

PRIMER_WORDS = 600  # a guide, not a cutoff: about 800 tokens, read at the start of every wake's session; a line that earns its place stays


class DeckProject:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if not (self.path / "current.txt").is_file():
            raise ValueError(f"{self.path} is not a deck project: it has no current.txt. Make one with `fcsim deck init`.")

    @classmethod
    def init(cls, decklist: str | Path, database: CardDatabase, *, root: str | Path = "decks", name: str | None = None) -> DeckProject:
        """Make a project from a list. The list is copied; the original is left where it is."""
        deck = resolve(read_decklist(decklist), database, online=True)
        if deck.unknown or not deck.commanders:
            raise ValueError(f"{decklist} has unrecognized cards or no commander; run `fcsim deck check` on it first.")
        slug = re.sub(r"[^a-z0-9]+", "-", (name or deck.commanders[0].name.split(",")[0]).lower()).strip("-")
        path = Path(root) / slug
        if (path / "current.txt").exists():
            raise ValueError(f"{path} already exists.")
        (path / "reviews").mkdir(parents=True, exist_ok=True)
        (path / "current.txt").write_text(read_decklist(decklist).to_mtgo(), encoding="utf-8")
        (path / "deck.toml").write_text(f'schema = 1\nid = "{slug}"\nname = "{name or deck.commanders[0].name}"\n'
                                        f'commanders = {json.dumps([c.name for c in deck.commanders])}\n', encoding="utf-8")
        (path / "primer.md").write_text("", encoding="utf-8")
        (path / "lessons.jsonl").write_text("", encoding="utf-8")
        (path / "CHANGELOG.md").write_text(f"# {name or deck.commanders[0].name}\n\n- {date.today()}: project made from `{decklist}`.\n", encoding="utf-8")
        return cls(path)

    @property
    def list_path(self) -> Path:
        return self.path / "current.txt"

    @property
    def deck_id(self) -> str:
        found = re.search(r'^id = "(.+)"$', (self.path / "deck.toml").read_text(encoding="utf-8"), re.M) if (self.path / "deck.toml").is_file() else None
        return found[1] if found else self.path.name

    def primer(self) -> str:
        path = self.path / "primer.md"
        return path.read_text(encoding="utf-8").strip() if path.is_file() else ""

    def lessons(self) -> list[dict]:
        return read_lessons(self.path / "lessons.jsonl")

    def primer_problems(self, database: CardDatabase, text: str | None = None) -> list[str]:
        """The cards the primer (or `text`) names that are not in the current list: a pilot told to play around
        "Electrostatic Field effects" looks for a card its deck does not run. Found by `cards_meant`: every full
        card name of two words or more, and a one-word name where it can only be the card, the words of the
        general guide beside this project being taken for words."""
        deck = resolve(read_decklist(self.list_path), database)
        listed = {name for card in [*deck.commanders, *(c for c, _ in deck.cards)] for name in (card.name, *(face.name for face in card.faces))}
        common = GenericGuide(self.path.parent).vocabulary()
        return [name for name in cards_meant(self.primer() if text is None else text, database, common=common) if name not in listed]

    def revise(self, new_list: str | Path, database: CardDatabase, *, allow_illegal: bool = False, strip_primer: bool = False, online: bool = False) -> dict:
        """Replace the project's list with `new_list`, as one recorded step: the list is checked first (an unreadable one is
        always refused, one that breaks a deck-building rule unless `allow_illegal`), CHANGELOG.md gets the cards that came
        in and went out, the lessons that now lean only on cards that left are flagged stale (kept, and not taught), and
        the primer's sentences that name a card no longer in the list are reported. With `strip_primer` exactly those
        sentences are deleted, and a bullet left empty with them; nothing is ever written in their place. No model is asked."""
        fresh, text = resolve(read_decklist(new_list), database, online=online), read_decklist(new_list).to_mtgo()
        old = resolve(read_decklist(self.list_path), database)
        if fresh.unknown or not fresh.commanders:
            raise ValueError(f"{new_list} has unrecognized cards or no commander; run `fcsim deck check` on it first.")
        if {c.name for c in fresh.commanders} != {c.name for c in old.commanders}:
            raise ValueError(f"{new_list} is led by {' and '.join(c.name for c in fresh.commanders)}, and this project by "
                             f"{' and '.join(c.name for c in old.commanders)}: another commander is another deck. Make it a project with `fcsim deck init`.")
        issues = [issue.message for issue in validate_deck(fresh, database) if issue.severity == "error"]
        if issues and not allow_illegal:
            raise ValueError("Not a legal Commander deck: " + " ".join(issues) + " Nothing was changed. Fix the list, or pass --allow-illegal to take it as it is.")
        before, after = ({card.name: count for card, count in deck.cards} for deck in (old, fresh))
        came = [(name, count - before.get(name, 0)) for name, count in after.items() if count > before.get(name, 0)]
        went = [(name, count - after.get(name, 0)) for name, count in before.items() if count > after.get(name, 0)]
        (self.path / "current.txt").write_text(text, encoding="utf-8")
        listed = {name for card in [*fresh.commanders, *(c for c, _ in fresh.cards)] for name in (card.name, *(face.name for face in card.faces))}
        lessons, left = self.lessons(), {name for name, _ in went if name not in after}
        for lesson in lessons:
            lesson["stale"] = bool(lesson["cards"]) and not any(card in listed for card in lesson["cards"])
        if lessons:
            (self.path / "lessons.jsonl").write_text("".join(json.dumps(k, ensure_ascii=False) + "\n" for k in lessons), encoding="utf-8")
        primer = (self.path / "primer.md").read_text(encoding="utf-8") if (self.path / "primer.md").is_file() else ""
        gone = [place for place in _meant(primer, database, GenericGuide(self.path.parent).vocabulary()) if place[2] not in listed]
        naming = sentences_naming(primer, gone)
        if strip_primer and naming:
            (self.path / "primer.md").write_text(without_sentences(primer, naming), encoding="utf-8")

        def told(cards: list[tuple[str, int]]) -> str:
            return ", ".join(f"{count} {name}" if count > 1 else name for name, count in sorted(cards)) or "nothing"
        if came or went:
            self.log(f"list revised from `{new_list}`: in ({sum(n for _, n in came)}): {told(came)}; out ({sum(n for _, n in went)}): {told(went)}"
                     + (f"; {len(issues)} deck-building rule(s) broken and allowed: {' '.join(issues)}" if issues else "")
                     + (f"; {len(naming)} sentence(s) of the primer named cards no longer in the list and were taken out" if strip_primer and naming else "") + ".")
        elif strip_primer and naming:  # the same list, and the primer tidied to it: that is a change to what the pilot is told
            self.log(f"{len(naming)} sentence(s) of the primer named cards not in the list and were taken out.")
        return {"project": str(self.path), "cards_in": sorted(came), "cards_out": sorted(went), "issues": issues,
                "stale_lessons": [{"id": k["id"], "claim": k["claim"], "cards": k["cards"], "left_now": all(card in left for card in k["cards"])}
                                  for k in lessons if k.get("stale")],
                "primer": [{key: sentence[key] for key in ("line", "text", "cards")} for sentence in naming], "stripped": bool(strip_primer and naming)}

    def hashes(self, database: CardDatabase) -> dict:
        """What was played, however the file was formatted; and exactly what the pilot was told."""
        deck = resolve(read_decklist(self.list_path), database)
        cards = sorted([f"C:{c.oracle_id}" for c in deck.commanders] + [f"{count}:{c.oracle_id}" for c, count in deck.cards])
        return {"deck_id": self.deck_id, "list_hash": hashlib.sha256("\n".join(cards).encode()).hexdigest()[:16],
                "guidance_hash": hashlib.sha256(self.primer().encode()).hexdigest()[:16]}

    def record(self, lessons: list[dict], *, games: list[str], database: CardDatabase) -> dict:
        """Add what a study of `games` observed (`merge_lessons`). Returns counts: lessons added, and lessons that
        became validated."""
        deck = resolve(read_decklist(self.list_path), database)
        known, names = self.lessons(), {c.name for c, _ in deck.cards} | {c.name for c in deck.commanders}
        added, confirmed = merge_lessons(known, lessons, games=games, prefix="L")
        for lesson in known:  # a lesson about a card the list no longer runs is kept, and not taught
            lesson["stale"] = bool(lesson["cards"]) and not any(card in names for card in lesson["cards"])
        (self.path / "lessons.jsonl").write_text("".join(json.dumps(k, ensure_ascii=False) + "\n" for k in known), encoding="utf-8")
        return {"added": added, "validated": confirmed, "total": len(known)}

    def log(self, line: str) -> None:
        with (self.path / "CHANGELOG.md").open("a", encoding="utf-8") as out:
            out.write(f"- {date.today()}: {line}\n")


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
        at = {}
        for card in {*old.get("cards", []), *cards}:
            # A card is named in full, or by a word of its name that no other of these cards has ("Zuko", "Isshin").
            others = {word for other in {*old.get("cards", []), *cards} - {card} for word in re.findall(r"\w{4,}", other)}
            forms = [card, *(word for word in re.findall(r"\w{4,}", card) if word not in others and word[0].isupper())]
            found = [m.start() for form in forms if (m := re.search(rf"\b{re.escape(form)}\b", claim))]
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

    Each lesson is credited only with the games it has evidence in (`cited_games`). It is an old lesson borne out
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
        if match is not None:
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
                      **({"restates_doubted": f"{named['id']}: {doubt}"} if doubt else {}), **({"contradicts": opposed["id"]} if opposed else {})})
        added += 1
    for lesson in known:
        lesson["status"] = standing(lesson)
    return added, sum(1 for k in known if k["status"] == "validated" and was.get(k["id"], "tentative") != "validated")


def _named(text: str, database: CardDatabase) -> list[tuple[int, int, str]]:
    """Every place a text has a card's name: (start, end, name), in order. A name is a run of words that is exactly,
    capitals and all, the name of a card or of a card's face in the database, the longest name that fits at each place."""
    by_first: dict[str, list[str]] = {}
    for name in database.names():
        by_first.setdefault(re.match(r"\w+", name)[0] if re.match(r"\w+", name) else name[:1], []).append(name)
    found, skip = [], 0
    for word in re.finditer(r"\w+", text):
        if word.start() < skip:
            continue
        for name in sorted(by_first.get(word[0], ()), key=len, reverse=True):
            end = word.start() + len(name)
            if text.startswith(name, word.start()) and not text[end:end + 1].isalnum():
                found.append((word.start(), end, name))
                skip = end
                break
    return found


def vocabulary(guide: str) -> frozenset[str]:
    """The words a general guide uses as words: every word it writes without a capital. A guide to playing well has the
    vocabulary a primer is written in (ramp, lands, attacking, answers), and each of those is some card's name. What
    it only ever writes with a capital (Farewell, Miirym) is a name, and is not among them."""
    return frozenset(re.findall(r"(?<![\w'])[a-z]+(?![\w'])", guide))


def cards_named(text: str, database: CardDatabase) -> list[str]:
    """The card names a text has in it, each once, in the order met (`_named`). A one-word name among them (Ramp, Lands,
    Attacking, X) is far more often a word of the sentence than the card: `cards_meant` tells the two apart."""
    return list(dict.fromkeys(name for _, _, name in _named(text, database)))


_BETWEEN_LISTED = re.compile(r"\s*(?:,\s*(?:and\b|or\b)?|/|\+|&|\band\b|\bor\b)\s*")   # what stands between two things in a list
_ENDS_A_SENTENCE = ".!?:;-–—•"


def _mid_sentence(text: str, start: int) -> bool:
    """Whether the word at `start` has a sentence going on before it: on its line and not in a heading, something stands
    before it, quotes and emphasis aside, that does not end a sentence or begin a bullet. A capital there is a name's."""
    line = text[text.rfind("\n", 0, start) + 1:start]
    before = line.rstrip(" *_\"'“‘([")
    return bool(before) and not line.lstrip().startswith("#") and before[-1] not in _ENDS_A_SENTENCE


def cards_meant(text: str, database: CardDatabase, *, common: frozenset[str] = frozenset()) -> list[str]:
    """The cards a text speaks of, each once, in the order met (`_meant`)."""
    return list(dict.fromkeys(name for _, _, name in _meant(text, database, common)))


def _meant(text: str, database: CardDatabase, common: frozenset[str] = frozenset()) -> list[tuple[int, int, str]]:
    """Every place a text speaks of a card: (start, end, name). A name of two words or more is its card. A one-word name
    is taken for the card only where it can hardly be anything else:

    - it stands in a list beside a card ("Sol Ring, Opt and Ponder"), with a comma, "and", "or", a slash or a plus between; or
    - it is written with a capital in the middle of a sentence ("hold Farewell until"), and is not one of `common`, the
      words a writer of such texts uses as words: `GenericGuide.vocabulary`.

    A sentence's first word, a heading and a bullet's first word prove nothing, since every word has a capital there.
    And a one-word name is a card here only if a Commander deck could hold it: the card data also has "Dragons", "Zombies"
    and "Zuko" (theme cards of a draft product), "X" and "Rift" (playtest cards), which no primer means."""
    def playable(name: str) -> bool:
        card = database.find(name)
        return card is not None and card.legality != "not_legal"
    found = [(start, end, name) for start, end, name in _named(text, database) if " " in name or playable(name)]
    meant = [" " in name or (name[:1].isupper() and name.casefold() not in common and _mid_sentence(text, start)) for start, _, name in found]
    changed = True
    while changed:  # a list of one-word names is carried along from whichever of them is known to be a card
        changed = False
        for index in range(len(found)):
            beside = [n for n in (index - 1, index + 1) if 0 <= n < len(found) and meant[n]
                      and _BETWEEN_LISTED.fullmatch(text[found[min(index, n)][1]:found[max(index, n)][0]])]
            if not meant[index] and beside:
                meant[index] = changed = True
    return [place for place, is_card in zip(found, meant, strict=True) if is_card]


_BULLET = re.compile(r"(\s*(?:[-*+]|\d+[.)])\s+)(.*)$")
_SENTENCE_END = re.compile(r"(?<=[.!?])[*_\"”')\]]*\s+")


def sentences_naming(text: str, places: list[tuple[int, int, str]]) -> list[dict]:
    """The sentences of a text in which any of `places` (start, end, name) falls: for each, its line (from 1), the span it
    takes in the text, what it says and the names in it. A line is a bullet or a line of prose, and its sentences end at a
    full stop, a question mark or an exclamation mark; a heading is one sentence. The marker of a bullet and the lesson
    tags that end it (`[L003]`) belong to no sentence."""
    found, offset = [], 0
    for number, line in enumerate(text.split("\n"), 1):
        bullet = _BULLET.match(line)
        start = offset + (len(bullet[1]) if bullet else 0)
        body = line[start - offset:]
        tag = _TAG.search(body)
        body = body[:tag.start()] if tag else body
        cuts = [0, *(m.end() for m in _SENTENCE_END.finditer(body) if not line.lstrip().startswith("#")), len(body)]
        for begin, end in zip(cuts, cuts[1:], strict=False):
            names = list(dict.fromkeys(name for at, to, name in places if start + begin <= at and to <= start + end))
            if names and body[begin:end].strip():
                found.append({"line": number, "span": [start + begin, start + end], "text": body[begin:end].strip(), "cards": names})
        offset += len(line) + 1
    return found


def without_sentences(text: str, sentences: list[dict]) -> str:
    """The text with those sentences taken out, and nothing else changed: a bullet or a line left with no sentence goes
    with them, a heading is never taken out, and nothing is written in their place."""
    lines, offset, kept = text.split("\n"), 0, []
    for number, line in enumerate(lines, 1):
        mine = [s for s in sentences if s["line"] == number]
        if not mine or line.lstrip().startswith("#"):
            kept.append(line)
        else:
            for sentence in sorted(mine, key=lambda s: -s["span"][0]):
                line = line[:sentence["span"][0] - offset] + line[sentence["span"][1] - offset:]
            bullet = _BULLET.match(line)
            body = (bullet[2] if bullet else line)
            if _TAG.sub("", body).strip(" *_"):
                kept.append(re.sub(r"\s+(\[[^\]]*\])\s*$", r" \1", line.rstrip()))
        offset += len(lines[number - 1]) + 1
    return "\n".join(kept)


_TAG = re.compile(r"\s*\[((?:[A-Z]\d+|seed)(?:,\s*(?:[A-Z]\d+|seed))*)\]\s*$")
_SEEN_ONCE = re.compile(r"\s*\*?\((?:seen|Seen) once\.?\)\*?\s*")
SEEN_ONCE = "*(Seen once.)* "


def mark_guide(text: str, lessons: list[dict]) -> str:
    """A guide's bullets, each marked by what stands behind it. A bullet ends with the ids of the lessons it rests
    on (`[G004]`, `[G001, G004]`), which whoever wrote the guide is asked for. From those and the record:

    - a bullet resting only on lessons seen in one game begins "*(Seen once.)*", and no other bullet does;
    - a bullet resting only on contested or stale lessons is taken out;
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
        tag = _TAG.search(bullet[2])
        body = re.sub(r"\s+([.,;:])", r"\1", _SEEN_ONCE.sub(" ", bullet[2][:tag.start()] if tag else bullet[2])).strip()  # the writer's own mark goes
        behind = [by_id[i] for i in re.findall(r"[A-Z]\d+", tag[1] if tag else "") if i in by_id]
        taught = [k for k in behind if k["status"] != "contested" and not k.get("stale")]
        if behind and not taught:
            continue
        once = bool(taught) and all(len(k["games"]) < 2 for k in taught)
        lines.append(f"{bullet[1]}{SEEN_ONCE if once else ''}{body} [{', '.join(k['id'] for k in taught) or 'seed'}]")
    return "\n".join(lines)


class GenericGuide:
    """decks/_generic/: how to play Commander well, whatever the deck. Every pilot reads it before its own deck's primer,
    so what one deck's games teach about mulligans, threats, interaction or attacking is not learned again deck by deck.

        primer.md      the guide itself; begun by hand from what the first games showed, then rewritten as lessons come in
        lessons.jsonl  every general lesson, with the deck and game it came from; validated when another game bears it out
        CHANGELOG.md   when the guide was rewritten, and from what
    """

    def __init__(self, root: str | Path = "decks"):
        self.path = Path(root) / "_generic"

    def primer(self) -> str:
        path = self.path / "primer.md"
        return path.read_text(encoding="utf-8").strip() if path.is_file() else ""

    def lessons(self) -> list[dict]:
        return read_lessons(self.path / "lessons.jsonl")

    def vocabulary(self) -> frozenset[str]:
        """The words the guide uses as words (`vocabulary`)."""
        return vocabulary(self.primer())

    def record(self, lessons: list[dict], *, games: list[str], deck_id: str) -> dict:
        known = self.lessons()
        added, confirmed = merge_lessons(known, lessons, games=games, prefix="G", deck_id=deck_id)
        self.path.mkdir(parents=True, exist_ok=True)
        (self.path / "lessons.jsonl").write_text("".join(json.dumps(k, ensure_ascii=False) + "\n" for k in known), encoding="utf-8")
        return {"added": added, "validated": confirmed, "total": len(known)}

    def log(self, line: str) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        with (self.path / "CHANGELOG.md").open("a", encoding="utf-8") as out:
            out.write(f"- {date.today()}: {line}\n")


def deck_argument(path: str | Path) -> tuple[Path, DeckProject | None]:
    """A deck given on the command line is a list or a project directory: the list to play, and the project if there is one."""
    path = Path(path)
    if path.is_dir():
        project = DeckProject(path)
        return project.list_path, project
    return path, (DeckProject(path.parent) if path.name == "current.txt" and (path.parent / "deck.toml").is_file() else None)
