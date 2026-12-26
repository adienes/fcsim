"""Commander on MTG Forge, with a model at every seat: games in number, what they show, decks tuned on them, and puzzles.

Forge plays by the rules and asks; a pilot answers. Each package needs only those above it:

- `engine`: Java, Forge and the compiled bridge, and a JVM that plays one game after another.
- `seat`: the engine's questions, what a model reads of them, and who answers for a seat.
- `analysis`: a batch's directory, how each game ended for each seat, and what any number of games show: strengths,
  matchups, cards and pilots.
- `batch`: a pod's games, several at once: its decks, who sits where and who plays them.
- `tuning`: lists and pilots compared on games played for it: evolution, slot screens, pilots.
- `puzzles`: endgames with a win to find, proved against every defence, and models judged on them.
"""
