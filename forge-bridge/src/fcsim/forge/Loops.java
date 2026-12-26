package fcsim.forge;

import forge.game.Game;
import forge.game.card.Card;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Predicate;

/** A sequence of plays the pilot has repeated, carried out play by play through Forge's rules. What it is asked on the way in the
 *  first pass is answered the same in the others ({@link Repeats}). */
final class Loops {
    private static final int MAX_STEPS = 10;
    private static final int MAX_ITERATIONS = 300;
    private static final int MAX_ACTIONS = 1500;

    private final Questions ask;
    private final Game game;
    private final Player player;
    private final Plays plays;
    private final Passing passing;
    private final ManaMaking mana;
    private final Casting casting;
    private Loop loop = null;
    /** What the pilot has played in this turn, by how it was offered. */
    private final Map<String, Step> played = new LinkedHashMap<>();
    private int turnPlayed = -1;

    Loops(Questions ask, Plays plays, Passing passing, ManaMaking mana, Casting casting) {
        this.ask = ask;
        this.game = ask.game;
        this.player = ask.player;
        this.plays = plays;
        this.passing = passing;
        this.mana = mana;
        this.casting = casting;
    }

    /** One play of the loop, found again each time among what can be played then. */
    private static final class Step {
        final int cardId;
        final String cardName;
        final boolean isSpell;
        final String play;
        final String text;
        final boolean tapsItself;

        Step(SpellAbility sa) {
            cardId = sa.getHostCard().getId();
            cardName = sa.getHostCard().getName();
            isSpell = sa.isSpell();
            play = Plays.ofItsCard(sa);
            text = Plays.describe(sa);
            tapsItself = sa.getPayCosts() != null && sa.getPayCosts().hasTapCost();
        }

        boolean isLike(Step other) {
            return cardName.equals(other.cardName) && play.equals(other.play);
        }

        boolean is(SpellAbility sa) {
            return sa.getHostCard() != null && Plays.ofItsCard(sa).equals(play);
        }
    }

    private static final class Loop {
        final List<Step> steps;
        /** What its steps tap, which is not tapped for mana. */
        final Set<Integer> tapped = new HashSet<>();
        final Set<Integer> stackBefore = new HashSet<>();
        /** Opponents' triggers with which the pilot said to go on. */
        final Set<Integer> triggersSeen = new HashSet<>();
        final boolean draws;
        final int turn;
        final PhaseType phase;
        final int times;
        int passesLeft;
        int at = 0;
        int actions = 0;

        Loop(List<Step> steps, int times, Game game) {
            this.steps = steps;
            steps.stream().filter(s -> s.tapsItself).forEach(s -> tapped.add(s.cardId));
            this.times = times;
            this.passesLeft = times;
            this.draws = steps.stream().anyMatch(s -> s.text.toLowerCase().contains("draw"));
            this.turn = game.getPhaseHandler().getTurn();
            this.phase = game.getPhaseHandler().getPhase();
            game.getStack().forEach(si -> stackBefore.add(si.getId()));
        }
    }

    boolean running() {
        return loop != null;
    }

    /** The loop is over, and the pilot is told why with the next question. */
    private void end(String why) {
        int done = loop.times - loop.passesLeft;
        ask.underway.tell("Your loop " + (loop.actions == 0 ? "did not start" : "is over after " + done + " of " + loop.times + " passes"
                + (loop.at == 0 ? "" : " and " + loop.at + " of the " + loop.steps.size() + " steps of the next")) + ": " + why + ".");
        loop = null;
        ask.underway.repeats = null;
    }

    /** The pilot plays this, and may make it a step of a loop later in the turn. */
    void played(SpellAbility sa) {
        if (turnPlayed != game.getPhaseHandler().getTurn()) {
            turnPlayed = game.getPhaseHandler().getTurn();
            played.clear();
        }
        played.putIfAbsent(ask.playLabels.option(new Frame(), sa).get("label").getAsString(), new Step(sa));
    }

    /**
     * A loop is two more questions: the steps, in order, from the plays on offer and those made this turn (a play may come more
     * than once), then how many times. Of two creatures that return each other to the hand only one can be cast at a time, and
     * until 2026-12-25 that was no loop one could ask for. Mana is made before each pass through the steps, from the sources the
     * pilot says in the first. Null when no loop was started.
     */
    List<SpellAbility> start(List<SpellAbility> options) {
        Frame f = ask.playLabels.options(options);
        List<Step> steps = new ArrayList<>(options.stream().map(Step::new).toList());
        if (turnPlayed == game.getPhaseHandler().getTurn()) {
            played.forEach((label, step) -> {
                if (steps.stream().noneMatch(step::isLike)) {
                    f.option(label + " (as you did this turn; it can't be done right now, but may be a later step)");
                    steps.add(step);
                }
            });
        }
        f.ask("", "The steps of one pass through the loop, in order", null, 1, MAX_STEPS);
        f.facts.addProperty("ordered", true);
        f.facts.addProperty("repeats", true);
        List<Step> chosen = ask.pick("choose_loop", f, steps);
        Integer times = chosen == null || chosen.isEmpty() ? null : ask.numberIn("", "How many times to run the loop", null, 1, MAX_ITERATIONS);
        if (times == null) {
            return null;
        }
        loop = new Loop(chosen, times, game);
        ask.underway.repeats = new Repeats();
        ask.underway.undone = false;
        return step();
    }

    /**
     * Advance an active deterministic loop through Forge's real rules engine.
     * Returns:
     *   - a singleton list with the next SpellAbility to execute,
     *   - an empty list to auto-pass while our own loop items resolve on the stack,
     *   - null if the loop finished or aborted (caller should fall through to normal LLM prompt).
     */
    List<SpellAbility> step() {
        try {
            return next();
        } catch (RuntimeException e) {
            ask.seat.failed("loop", e);
            end("something went wrong with its next step");
            return null;
        }
    }

    private List<SpellAbility> next() {
        String broken = broken();
        if (broken != null) {
            end(broken);
            return null;
        }
        // Let our own loop step / trigger resolve on the stack before starting the next step
        if (game.getStack().size() > loop.stackBefore.size()) {
            ask.seat.passedUnasked("in a loop: its plays and triggers resolve");
            return List.of();
        }
        String done = done();
        if (done != null) {
            end(done);
            return null;
        }
        if (loop.at == 0) {
            ask.underway.repeats.at("mana");
            mana.make(loop.tapped, "What to tap for mana before each pass of your loop");
        }
        ask.underway.repeats.at(String.valueOf(loop.at));
        Step step = loop.steps.get(loop.at);
        SpellAbility play = find(step, plays.now(true));
        if (play == null) {
            end((step.isSpell ? step.cardName + " can't be cast" : "the ability of " + step.cardName + " can't be activated") + " now");
            return null;
        }
        casting.begin(play);
        loop.actions++;
        loop.at++;
        if (loop.at == loop.steps.size()) {
            loop.at = 0;
            loop.passesLeft--;
        }
        passing.forget();
        return List.of(play);
    }

    /** Something came between, as the loop was under way: what, or null. */
    private String broken() {
        if (ask.underway.undone) {
            return "its last play could not be made";
        }
        if (game.getPhaseHandler().getTurn() != loop.turn || game.getPhaseHandler().getPhase() != loop.phase) {
            return "the game has gone on to another step";
        }
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (!loop.stackBefore.contains(si.getId()) && !player.equals(si.getActivatingPlayer()) && !(si.isTrigger() && goesOnAfter(si))) {
                return "an opponent's " + sourceOf(si) + " is on the stack";
            }
        }
        return null;
    }

    /** Why there is no next step once the last has resolved, or null. */
    private String done() {
        return loop.passesLeft <= 0 ? "all of them are done"
                : loop.actions >= MAX_ACTIONS ? "that is " + loop.actions + " plays, as many as one loop may have"
                : loop.draws && player.getCardsIn(ZoneType.Library).size() <= 3 ? "there are 3 cards or fewer in your library" : null;
    }

    /** An opponent's permanent that triggers with every pass is no answer to the loop: the pilot says, once for each. Until
     *  2026-12-25 the first of them ended it. */
    private boolean goesOnAfter(SpellAbilityStackInstance si) {
        if (loop.triggersSeen.contains(si.getId())) {
            return true;
        }
        Boolean on = ask.asked("loop", () -> ask.yesNo(sourceOf(si), "An opponent's triggered ability is on the stack: go on with your loop?",
                StateSerializer.clip(si.getStackDescription(), 260), "Go on: let it resolve", "Stop the loop here"));
        if (Boolean.TRUE.equals(on)) {
            loop.triggersSeen.add(si.getId());
        }
        return Boolean.TRUE.equals(on);
    }

    private static String sourceOf(SpellAbilityStackInstance si) {
        return si.getSourceCard() != null ? si.getSourceCard().getName() : "ability";
    }

    private static SpellAbility find(Step step, List<SpellAbility> options) {
        // the same card first, else one of its name (e.g. Hullbreaker Horror zone-changing loops)
        for (Predicate<Card> card : List.<Predicate<Card>>of(c -> c.getId() == step.cardId, c -> c.getName().equals(step.cardName))) {
            for (SpellAbility sa : options) {
                if (step.is(sa) && card.test(sa.getHostCard())) {
                    return sa;
                }
            }
        }
        return null;
    }
}
