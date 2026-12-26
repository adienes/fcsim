"""What a deck project's `deck.toml` declares of the deck: its archetype tags and its combos; and tags found by a seat's name."""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

_TAGS_LINE = re.compile(r"(?m)^tags\s*=\s*\[[^\]]*\][ \t]*(?:\r?\n)?")


def normalize_tags(tags: Iterable[str]) -> list[str]:
    """Sorted, each once, in lowercase with hyphens."""
    return sorted({re.sub(r"[\s_-]+", "-", tag.strip().lower()).strip("-") for tag in tags} - {""})


def _declared(deck: str | Path) -> dict:
    """The `deck.toml` of a project, or of the project a list lies in; empty where there is none to read."""
    path = Path(deck)
    if path.name != "deck.toml":
        path = (path if path.is_dir() else path.parent) / "deck.toml"
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def read_deck_tags(deck: str | Path) -> list[str]:
    tags = _declared(deck).get("tags")
    return normalize_tags(map(str, tags)) if isinstance(tags, list) else []


def read_deck_combos(deck: str | Path) -> list[list[str]] | None:
    """The deck's declared combos, `combos = [["Card A", "Card B"], ...]`; None when it declares none.

    Combos are the owner's to name: nothing here finds them from card text, so an undeclared deck stays unchecked."""
    combos = _declared(deck).get("combos")
    return [[str(card) for card in combo] for combo in combos if isinstance(combo, list)] if isinstance(combos, list) else None


def write_deck_tags(project: str | Path, tags: Iterable[str]) -> list[str]:
    """Put `tags = [...]` into the project's `deck.toml`, leaving the rest as it stands; returns the tags as written."""
    path = Path(project) / "deck.toml"
    normalized = normalize_tags(tags)
    line = f"tags = {json.dumps(normalized)}\n"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if _TAGS_LINE.search(text):
        text = _TAGS_LINE.sub(lambda _: line, text, count=1)
    else:
        text += ("" if not text or text.endswith("\n") else "\n") + line
    tomllib.loads(text)  # refuses to write what could not be read back
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return normalized


def short_name(commander: str) -> str:
    """What a deck is called at a Forge table: "Gandalf" for Gandalf, Party Guest."""
    return commander.split(",")[0].split(" the ")[0].strip()


def _faces(commander: str) -> list[str]:
    """The card's name, and its front face's where it has two."""
    return list(dict.fromkeys([commander.strip(), commander.split(" // ")[0].strip()]))


def build_tag_registry(roots: Sequence[Path] | None = None) -> dict[str, list[str]]:
    """Each name a deck answers to (its folder, id, name, commanders, and what a table calls it), casefolded, and its tags:
    for game records from before a seat's tags were in them. From the projects in `roots`, or this repository's.

    A name that decks with different tags answer to is left out: "Terra" is both Terra, Herald of Hope and Terra, Magical
    Adept, and whichever deck was read first would have tagged the other's games. A full name goes before a short one."""
    if roots is None:
        roots = list(dict.fromkeys(path.resolve() for path in (Path("decks"), Path(__file__).parents[3] / "decks")))
    named: list[dict[str, set[tuple[str, ...]]]] = [{}, {}]  # by short name, by full name
    seen: set[str] = set()  # a deck found again in a later folder is the first one's copy
    for path in (path for root in roots for path in sorted(root.glob("*/deck.toml"))):
        tags = tuple(read_deck_tags(path))
        if not tags or path.parent.name in seen:
            continue
        seen.add(path.parent.name)
        deck = _declared(path)
        faces = [face for commander in deck.get("commanders") or [] for face in _faces(commander)]
        for names, found in zip(([short_name(face) for face in faces], [path.parent.name, deck.get("id"), deck.get("name"), *faces]), named, strict=True):
            for name in filter(None, names):
                found.setdefault(name.strip().casefold(), set()).add(tags)
    return {name: list(next(iter(tags))) for name, tags in (named[0] | named[1]).items() if len(tags) == 1}


def lookup_deck_tags(name: str, registry: Mapping[str, list[str]], commanders: Sequence[str] | None = None) -> list[str]:
    """The tags of the deck a seat was called after: by its commanders where the record has them, else by its name, without
    the number that tells two of one deck apart ("Gandalf 1")."""
    bare = re.sub(r"\s+\d+$", "", name.strip())
    called = [form for commander in commanders or () for form in (commander, short_name(commander))] + [name, bare, short_name(bare)]
    return next((list(registry[key]) for key in (form.strip().casefold() for form in called) if key in registry), [])
