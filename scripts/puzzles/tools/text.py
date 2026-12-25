"""The exact text of the cards named."""
import sys

from fcsim.cards import CardDatabase

for name in sys.argv[1:]:
    card = CardDatabase().find(name)
    if card is None:
        print("??", name)
        continue
    size = f" {card.front.power}/{card.front.toughness}" if card.front.power else ""
    print(f"{card.name} {card.mana_cost} [{card.type_line}{size}] {'' if card.legality == 'legal' else 'NOT LEGAL '}{' | '.join(card.text.splitlines())}")
