"""A run's lists: read from deck projects and files, told apart, and written as Forge and MTGO read them."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from ...cards import CardDatabase, Decklist, Entry, normalize_name, parse_decklist, read_decklist, resolve
from ...workshop.project import DeckProject, deck_argument


def load_base_deck(base_deck: Path, card_db: CardDatabase | None) -> tuple[list[str], list[str], DeckProject | None]:
    """The commanders and the main deck, a name for each card, of a deck project or a `.txt` list; and the project."""
    path, project = deck_argument(base_deck)
    listed = read_decklist(path)
    if card_db is not None:
        deck = resolve(listed, card_db, online=False)
        if not deck.unknown and deck.commanders:
            return [c.name for c in deck.commanders], [c.name for c, count in deck.cards for _ in range(count)], project
    return ([e.name for e in listed.commanders for _ in range(e.count)], [e.name for e in listed.main for _ in range(e.count)], project)


def load_pool_file(path: str | Path) -> list[str]:
    """The card names of a pool: a plain list, or a decklist as MTGO or Moxfield exports it, each name once. Blank lines and
    those that begin with `#` or `//` are left out."""
    lines = [line.strip() for line in Path(path).read_text(encoding="utf-8-sig").splitlines()]
    lines = [line for line in lines if line and not line.startswith(("#", "//"))]
    if not lines:
        return []
    listed = parse_decklist("\n".join(lines))
    names: dict[str, str] = {}
    for entry in (*listed.main, *listed.sideboard, *listed.commanders):
        names.setdefault(normalize_name(entry.name), entry.name)
    return list(names.values())


def format_decklist_mtgo(commanders: Sequence[str], main: Sequence[str]) -> str:
    return Decklist(commanders=tuple(Entry(1, name, 0) for name in commanders),
                    main=tuple(Entry(count, name, 0) for name, count in Counter(main).items())).to_mtgo()


def deck_diff_vs_base(base: Sequence[str], main: Sequence[str]) -> dict[str, list[str]]:
    """What a list has removed from the base and added to it, copies counted."""
    before, after = Counter(base), Counter(main)
    return {"removed": sorted((before - after).elements()), "added": sorted((after - before).elements())}


def deck_signature(main: Sequence[str]) -> tuple[str, ...]:
    """The same for two lists of the same cards, in whatever order."""
    return tuple(sorted(normalize_name(card) for card in main))
