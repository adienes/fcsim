package fcsim.forge;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * What was found out in earlier games of the same puzzle. A search plays a position thousands of times, each time from the
 * start, and a game in which the same answers were given so far is the same game: what could be played at each step of it
 * need not be worked out again, which took 40% of the time (2026-12-23).
 */
final class PuzzleReplay {
    /** One thing that could be played: a card's ability by its key, the `nth` with that key among those of its kind. */
    record Play(int card, Kind kind, String key, int nth) {}

    enum Kind { LAND, SPELL, MANA }

    private record Step(int from, String answer) {}

    private record Look(int at, int nth) {}

    private static final int MOST = 400_000; // looks kept, some hundred megabytes at worst

    private static PuzzleReplay last = new PuzzleReplay("");

    private final String puzzle;
    private final Map<Step, Integer> steps = new HashMap<>();
    private final Map<Look, List<Play>> plays = new HashMap<>();
    private int at;
    private int looks;

    private PuzzleReplay(String puzzle) {
        this.puzzle = puzzle;
    }

    /** At the start of a game of the puzzle, which is all that says how it goes until the first answer. */
    static PuzzleReplay of(String puzzle) {
        if (!last.puzzle.equals(puzzle) || last.plays.size() > MOST) {
            last = new PuzzleReplay(puzzle);
        }
        last.at = 0;
        last.looks = 0;
        return last;
    }

    void answered(String answer) {
        at = steps.computeIfAbsent(new Step(at, answer), s -> steps.size() + 1);
        looks = 0;
    }

    /** What could be played, asked for once more since the last answer; null if this has not been looked at before. */
    List<Play> next() {
        return plays.get(new Look(at, looks++));
    }

    /** What {@link #next} did not know. */
    void found(List<Play> all) {
        plays.put(new Look(at, looks - 1), new ArrayList<>(all));
    }
}
