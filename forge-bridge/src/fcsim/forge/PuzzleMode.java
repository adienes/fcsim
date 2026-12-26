package fcsim.forge;

import forge.game.Game;
import forge.game.GameEndReason;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.List;

/** What is different for the seats of a puzzle, one for all of them; in any other game nothing is. */
final class PuzzleMode {
    /** Every seat is offered its mana abilities whenever it has priority. */
    final boolean everyMana;
    /** For a search of a puzzle: questions come with a key of the whole position in place of what a pilot would be shown. */
    final boolean lean;
    /** Whether a lean question also tells the board in a few words, for a strategy that goes by it. */
    final boolean withBoard;
    /** What earlier games of the same puzzle found out, null outside of a search. */
    final PuzzleReplay replay;
    private final int solver;
    private final boolean tapsByHand;

    /** While a saved position is dealt (BridgePuzzle), what its cards ask as they enter is not the pilot's to answer. */
    boolean muted;
    /** In a search: a play could not be made after all and was taken back, since the last question. */
    boolean undone = false;
    Opening opening;

    private PuzzleMode(boolean on, boolean lean, boolean withBoard, PuzzleReplay replay, int solver, boolean tapsByHand) {
        this.everyMana = on;
        this.muted = on;
        this.lean = lean;
        this.withBoard = withBoard;
        this.replay = replay;
        this.solver = solver;
        this.tapsByHand = tapsByHand;
    }

    static PuzzleMode off() {
        return new PuzzleMode(false, false, false, null, -1, false);
    }

    /** A puzzle whose cards have yet to be dealt. */
    static PuzzleMode of(int solver, boolean lean, boolean withBoard, PuzzleReplay replay, boolean tapsByHand) {
        return new PuzzleMode(true, lean, withBoard, replay, solver, tapsByHand);
    }

    /** In a puzzle its solver may tap a land for its mana, to say itself what pays for what: Forge's payer cannot know what
     *  the pilot means to cast next. */
    boolean tapsByHand(Seat seat) {
        return tapsByHand && seat.index == solver;
    }

    /**
     * What the one whose turn it is does as a puzzle begins, until another is asked anything: what is left of its plays, each a
     * part of the label to choose, and then it passes.
     */
    static final class Opening {
        private final Questions by;
        private final Deque<String> plays;
        private boolean over = false;

        Opening(Questions by, List<String> plays) {
            this.by = by;
            this.plays = new ArrayDeque<>(plays);
        }

        /** Whether this question is answered by the opening; once one is not, it is over. */
        boolean answers(Questions asked, String kind) {
            over |= by != asked || plays.isEmpty() && !kind.equals("choose_action");
            return !over;
        }

        List<Integer> choose(Frame f, Game game) {
            String[] parts = plays.isEmpty() ? new String[] {"Pass priority"} : plays.peek().split(" \\+ ");
            List<String> labels = new ArrayList<>();
            for (int i = 0; i < f.size(); i++) {
                labels.add(f.option(i).get("label").getAsString());
            }
            List<Integer> picked = new ArrayList<>();
            for (String part : parts) {
                for (int i = 0; i < labels.size(); i++) {
                    if (!picked.contains(i) && labels.get(i).toLowerCase().contains(part.toLowerCase())) {
                        picked.add(i);
                        break;
                    }
                }
            }
            if (picked.size() < parts.length) {
                plays.addFirst("of " + labels + " none is");
                game.setGameOver(GameEndReason.Draw);
                return null;
            }
            plays.poll();
            return picked;
        }

        /** What could not be done of it, and then the puzzle is not the one that was written; or null. */
        String left() {
            return plays.isEmpty() ? null : String.join("; ", plays);
        }
    }
}
