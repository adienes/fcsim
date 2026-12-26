package fcsim.forge;

import forge.game.Game;
import forge.game.GameEntity;
import forge.game.card.Card;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.player.PlayerController;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetChoices;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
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
    private final PlayerController forge;
    private Loop loop = null;

    Loops(Questions ask, Plays plays, Passing passing, ManaMaking mana, PlayerController forge) {
        this.ask = ask;
        this.game = ask.game;
        this.player = ask.player;
        this.plays = plays;
        this.passing = passing;
        this.mana = mana;
        this.forge = forge;
    }

    /** One play of the loop, found again each time among what can be played then. */
    private static final class Step {
        final int cardId;
        final String cardName;
        final boolean isSpell;
        final String text;
        /** What its first part was aimed at the last time: the id of an object on the stack, or of a player or permanent. */
        Integer target;

        Step(SpellAbility sa) {
            cardId = sa.getHostCard().getId();
            cardName = sa.getHostCard().getName();
            isSpell = sa.isSpell();
            text = Plays.describe(sa);
        }

        boolean is(SpellAbility sa) {
            return sa.getHostCard() != null && sa.isSpell() == isSpell && Plays.describe(sa).equals(text);
        }
    }

    private static final class Loop {
        final List<Step> steps;
        /** What its steps tap, which is not tapped for mana. */
        final Set<Integer> tapped;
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

        Loop(List<Step> steps, Set<Integer> tapped, int times, Game game) {
            this.steps = steps;
            this.tapped = tapped;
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

    /**
     * A loop is two more questions: the steps, in order, from the plays on offer (a play may come more than once), then
     * how many times. Mana is made before each pass through the steps, from the sources the pilot says in the first. Null when
     * no loop was started.
     */
    List<SpellAbility> start(List<SpellAbility> options) {
        Frame f = ask.playLabels.options(options).ask("", "The steps of one pass through the loop, in order", null, 1, MAX_STEPS);
        f.facts.addProperty("ordered", true);
        f.facts.addProperty("repeats", true);
        List<SpellAbility> chosen = ask.pick("choose_loop", f, options);
        Integer times = chosen == null ? null : ask.numberIn("", "How many times to run the loop", null, 1, MAX_ITERATIONS);
        if (times == null) {
            return null;
        }
        chosen.removeIf(sa -> sa.getHostCard() == null);
        if (chosen.isEmpty()) {
            return null;
        }
        Set<Integer> tapped = new HashSet<>();
        for (SpellAbility sa : chosen) {
            if (sa.getPayCosts() != null && sa.getPayCosts().hasTapCost()) {
                tapped.add(sa.getHostCard().getId());
            }
        }
        loop = new Loop(chosen.stream().map(Step::new).toList(), tapped, times, game);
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
        if (!aim(play, step)) {
            end("there is no target for " + step.cardName);
            return null;
        }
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

    /** The targets of each part of the play: of the first those of the last time, if they are still legal. */
    private boolean aim(SpellAbility play, Step step) {
        play.setActivatingPlayer(player);
        for (SpellAbility part = play; part != null; part = part.getSubAbility()) {
            if (!part.usesTargeting() || !part.getTargets().isEmpty()) {
                continue;
            }
            if (part == play && step.target != null) {
                aimAgain(part, step.target);
            }
            if (part.getTargets().isEmpty()) {
                if (!forge.chooseTargetsFor(part)) {
                    return false;
                }
                if (part == play) {
                    noteTarget(part, step);
                }
            }
        }
        return true;
    }

    private static void aimAgain(SpellAbility part, int target) {
        if (Targets.onlyOnStack(part.getTargetRestrictions())) {
            Targets.onStack(part).stream().filter(si -> si.getId() == target).findFirst().ifPresent(si -> part.getTargets().add(si.getSpellAbility()));
        } else {
            Targets.of(part).stream().filter(o -> o instanceof GameEntity ge && ge.getId() == target).findFirst().ifPresent(o -> part.getTargets().add(o));
        }
    }

    private void noteTarget(SpellAbility part, Step step) {
        TargetChoices chosen = part.getTargets();
        if (Targets.onlyOnStack(part.getTargetRestrictions())) {
            for (SpellAbilityStackInstance si : game.getStack()) {
                if (si.getSpellAbility() == chosen.getFirstTargetedSpell()) {
                    step.target = si.getId();
                    return;
                }
            }
        } else if (chosen.getFirstTargetedCard() != null) {
            step.target = chosen.getFirstTargetedCard().getId();
        } else if (chosen.getFirstTargetedPlayer() != null) {
            step.target = chosen.getFirstTargetedPlayer().getId();
        }
    }
}
