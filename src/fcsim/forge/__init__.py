"""Commander on MTG Forge, with a model at every seat: games in number, what they show, decks tuned on them, and puzzles.

Forge plays by the rules and asks; a pilot answers. Each package needs only those above it:

- `engine`: Java, Forge and the compiled bridge, and a JVM that plays one game after another.
- `seat`: the engine's questions, what a model reads of them, and who answers for a seat.
- `batch`: a pod's games, several at once, their records and who sat where.
- `analysis`: strengths, matchups, cards and pilots, from the records of any number of games.
- `tuning`: lists and pilots compared on games played for it: evolution, slot screens, counterfactuals.
- `puzzles`: endgames with a win to find, proved against every defence, and models judged on them.
"""
