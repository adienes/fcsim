"""The decks of a pod, and which of them a pilot plays."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ...cards import CardDatabase, read_decklist, resolve, validate_deck
from ...workshop.project import deck_argument
from ...workshop.tags import read_deck_tags, short_name


@dataclass(frozen=True)
class PodDeck:
    """A deck as the games of a pod play it. `name` is its player's at the table."""

    name: str
    path: str
    commanders: list[str]
    main: list[dict]  # {"name", "qty"} a card
    listed: str = ""  # the list as its pilot reads it
    primer: str = ""
    tags: tuple[str, ...] = ()

    def seat(self, *, piloted: bool, takes: Mapping[str, str] | None = None) -> dict:
        """The seat as the bridge takes it. `takes`: for some of its cards, the card whose place in the shuffled library
        each has, so that a list and the list it was changed from are shuffled alike."""
        seat = {"name": self.name, "mode": "llm" if piloted else "ai", "commanders": self.commanders, "main": self.main}
        if takes:
            seat["main_keys"] = [{**card, "name": takes.get(card["name"], card["name"])} for card in self.main]
        return seat


def load_pod_decks(paths: Sequence[str | Path], database: CardDatabase, *, primers: bool | frozenset[str] = False,
                   allow_illegal: bool = False) -> list[PodDeck]:
    """The decks at these paths, lists or projects. Raises when a card is unknown, a commander missing or a deck illegal."""
    given = [deck_argument(path) for path in paths]
    lists = [read_decklist(path) for path, _ in given]
    decks = [resolve(listed, database, online=True) for listed in lists]
    broken = []
    for (path, _), deck in zip(given, decks, strict=True):
        if deck.unknown or not deck.commanders:
            raise ValueError(f"{path} has unrecognized cards or no commander; run `fcsim deck check` first.")
        if not allow_illegal and (issues := [i.message for i in validate_deck(deck, database) if i.severity == "error"]):
            broken.append(f"{path}: {' '.join(issues)}")
    if broken:
        raise ValueError("Not a legal Commander deck: " + " | ".join(broken) + " (or pass --allow-illegal)")

    made: list[PodDeck] = []
    for place, ((path, project), listed, deck) in enumerate(zip(given, lists, decks, strict=True)):
        name = short_name(deck.commanders[0].name)
        shown = project is not None and (project.path.name in primers if isinstance(primers, frozenset) else primers)
        made.append(PodDeck(
            name=name if name not in [other.name for other in made] else f"{name} {place}", path=str(path),
            commanders=[card.name for card in deck.commanders], main=[{"name": card.name, "qty": n} for card, n in deck.cards],
            listed=listed.to_mtgo(), primer=project.primer() if shown else "",
            tags=tuple(project.tags() if project is not None else read_deck_tags(path))))
    return made


def piloted_seats(spec: str | None, names: Sequence[str]) -> set[int]:
    """The decks a pilot plays, by their place in the pod: "all"; "none" (or "ai", "off", nothing); or, by commas, places
    counted from 0 and parts of a name ("0,2", "gandalf")."""
    said = (spec or "none").strip().lower()
    if said in ("", "none", "ai", "off"):
        return set()
    if said == "all":
        return set(range(len(names)))
    chosen: set[int] = set()
    for token in filter(None, (part.strip() for part in said.split(","))):
        if token.isdigit():
            if int(token) >= len(names):
                raise ValueError(f"--llm seat index {token} out of range (0..{len(names) - 1}).")
            chosen.add(int(token))
        elif found := [i for i, name in enumerate(names) if token in name.lower()]:
            chosen.update(found)
        else:
            raise ValueError(f"--llm token {token!r} matched no seat name in {list(names)}.")
    return chosen
