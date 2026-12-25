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

The lesson record and how a lesson stands are in `lessons`; how a text is checked for the cards it names is in
`naming`. This module is the directory: what is read from it and written to it, each change as one recorded step.
Nothing here asks a model anything.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from datetime import date
from pathlib import Path

from ..cards import CardDatabase, read_decklist, resolve, validate_deck
from .lessons import merge_lessons, read_lessons
from .naming import cards_meant, meant, sentences_naming, vocabulary, without_sentences

PRIMER_WORDS = 600  # a guide, not a cutoff: about 800 tokens, read at the start of every wake's session; a line that earns its place stays


class Guidance:
    """A directory that holds what pilots are taught and why: `primer.md`, `lessons.jsonl` and `CHANGELOG.md`. A deck
    project is one, and so is the general guide beside the projects; what is the same for both is here."""

    path: Path

    def primer(self) -> str:
        path = self.path / "primer.md"
        return path.read_text(encoding="utf-8").strip() if path.is_file() else ""

    def lessons(self) -> list[dict]:
        return read_lessons(self.path / "lessons.jsonl")

    def _keep(self, lessons: list[dict]) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        (self.path / "lessons.jsonl").write_text("".join(json.dumps(lesson, ensure_ascii=False) + "\n" for lesson in lessons), encoding="utf-8")

    def log(self, line: str) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        with (self.path / "CHANGELOG.md").open("a", encoding="utf-8") as out:
            out.write(f"- {date.today()}: {line}\n")

    def rule(self, rulings: dict[str, dict]) -> dict:
        """Record what a judge ruled of lessons on record, {id: ruling} (`rulings.rule_on`), as one logged step. A lesson
        keeps its ruling whatever it decided: one that was not upheld stays on record, and is not taught
        (`lessons.not_taught`). Returns the ids by decision."""
        known, by_decision = self.lessons(), {}
        for lesson in known:
            if lesson["id"] in rulings:
                lesson["ruling"] = rulings[lesson["id"]]
                by_decision.setdefault(lesson["ruling"]["decision"], []).append(lesson["id"])
        if by_decision:
            self._keep(known)
            self.log("ruled on, from the cards' text and the rules: " + "; ".join(f"{decision}: {', '.join(ids)}" for decision, ids in sorted(by_decision.items()))
                     + ". A lesson that states how a card or a rule works is taught only once a ruling upholds it.")
        return by_decision


class DeckProject(Guidance):
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if not (self.path / "current.txt").is_file():
            raise ValueError(f"{self.path} is not a deck project: it has no current.txt. Make one with `fcsim deck init`.")

    @classmethod
    def init(
        cls,
        decklist: str | Path,
        database: CardDatabase,
        *,
        root: str | Path = "decks",
        name: str | None = None,
        tags: Iterable[str] | None = None,
    ) -> DeckProject:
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
        toml_text = (
            f'schema = 1\nid = "{slug}"\nname = "{name or deck.commanders[0].name}"\n'
            f'commanders = {json.dumps([c.name for c in deck.commanders])}\n'
        )
        if tags is not None:
            from ..forge.tags import normalize_tags  # here, not at the top: fcsim.forge imports this module (pod.py)

            toml_text += f"tags = {json.dumps(normalize_tags(tags))}\n"
        (path / "deck.toml").write_text(toml_text, encoding="utf-8")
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

    def tags(self) -> list[str]:
        """Normalized multi-label archetype tags from `deck.toml` (empty list if untagged)."""
        from ..forge.tags import read_deck_tags

        return read_deck_tags(self.path)

    def set_tags(self, tags: Iterable[str]) -> list[str]:
        """Write normalized archetype tags to `deck.toml` while preserving other fields."""
        from ..forge.tags import write_deck_tags

        return write_deck_tags(self.path, tags)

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
            self._keep(lessons)
        primer = (self.path / "primer.md").read_text(encoding="utf-8") if (self.path / "primer.md").is_file() else ""
        gone = [place for place in meant(primer, database, GenericGuide(self.path.parent).vocabulary()) if place[2] not in listed]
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
        self._keep(known)
        return {"added": added, "validated": confirmed, "total": len(known)}


class GenericGuide(Guidance):
    """decks/_generic/: how to play Commander well, whatever the deck. Every pilot reads it before its own deck's primer,
    so what one deck's games teach about mulligans, threats, interaction or attacking is not learned again deck by deck.

        primer.md      the guide itself; begun by hand from what the first games showed, then rewritten as lessons come in
        lessons.jsonl  every general lesson, with the deck and game it came from; validated when another game bears it out
        CHANGELOG.md   when the guide was rewritten, and from what
    """

    def __init__(self, root: str | Path = "decks"):
        self.path = Path(root) / "_generic"

    def vocabulary(self) -> frozenset[str]:
        """The words the guide uses as words (`vocabulary`)."""
        return vocabulary(self.primer())

    def record(self, lessons: list[dict], *, games: list[str], deck_id: str) -> dict:
        known = self.lessons()
        added, confirmed = merge_lessons(known, lessons, games=games, prefix="G", deck_id=deck_id)
        self._keep(known)
        return {"added": added, "validated": confirmed, "total": len(known)}


def guidance(path: str | Path) -> Guidance:
    """A deck project, or the general guide beside the projects (a directory called `_generic`), by its directory."""
    path = Path(path)
    return GenericGuide(path.parent) if path.name == "_generic" else DeckProject(path)


def every_guidance(root: str | Path) -> list[Guidance]:
    """The general guide and every deck project under `root`, by name."""
    root = Path(root)
    return [guidance(path) for path in sorted(root.iterdir()) if path.is_dir() and (path.name == "_generic" or (path / "current.txt").is_file())] if root.is_dir() else []


def deck_argument(path: str | Path) -> tuple[Path, DeckProject | None]:
    """A deck given on the command line is a list or a project directory: the list to play, and the project if there is one."""
    path = Path(path)
    if path.is_dir():
        project = DeckProject(path)
        return project.list_path, project
    return path, (DeckProject(path.parent) if path.name == "current.txt" and (path.parent / "deck.toml").is_file() else None)
