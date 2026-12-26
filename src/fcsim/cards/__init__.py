"""Card data, decklists and Commander deck legality."""

from .brackets import (
    BRACKET_NAMES,
    BRACKET_RULES_DATE,
    GAME_CHANGERS,
    GAME_CHANGERS_BY_CATEGORY,
    PERMANENT_FAST_MANA,
    classify_bracket,
    fits_bracket,
    game_changer_category,
    is_game_changer,
    is_permanent_fast_mana,
)
from .database import CardDatabase, CardsError, card_database, normalize_name
from .decklist import Decklist, Entry, parse_decklist, read_decklist
from .model import Card, Face
from .validate import Deck, Issue, resolve, validate_deck

__all__ = [
    "BRACKET_NAMES", "BRACKET_RULES_DATE", "Card", "CardDatabase", "CardsError",
    "Deck", "Decklist", "Entry", "Face", "GAME_CHANGERS", "GAME_CHANGERS_BY_CATEGORY",
    "Issue", "PERMANENT_FAST_MANA", "card_database", "classify_bracket", "fits_bracket",
    "game_changer_category", "is_game_changer", "is_permanent_fast_mana",
    "normalize_name", "parse_decklist", "read_decklist", "resolve", "validate_deck",
]
