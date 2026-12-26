"""The exact text of the cards named."""
import sys

from fcsim.cards import CardDatabase


def told(card) -> str:
    size = f" {card.front.power}/{card.front.toughness}" if card.front.power else ""
    return f"{card.name} {card.mana_cost} [{card.type_line}{size}] {'' if card.legality == 'legal' else 'NOT LEGAL '}{' | '.join(card.text.splitlines())}"


if __name__ == "__main__":
    for name in sys.argv[1:]:
        card = CardDatabase().find(name)
        print(told(card) if card else f"?? {name}")
