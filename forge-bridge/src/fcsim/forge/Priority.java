package fcsim.forge;

import forge.ai.AiCache;
import forge.game.Game;
import forge.game.phase.PhaseHandler;
import forge.game.phase.PhaseType;
import forge.game.spellability.SpellAbility;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;

/** What a player does with priority: the pilot chooses a play, passes for now or for longer, floats mana or starts a loop. */
final class Priority {
    private static final List<SpellAbility> PASS = List.of();

    private final Questions ask;
    private final Game game;
    private final Plays plays;
    private final Passing passing;
    private final Loops loops;
    private final ManaMaking mana;
    private final Casting casting;
    /** Where the game was as a loop did not start, and mana was not made: neither is offered there again. */
    private String noLoopAt = null;
    private String noManaAt = null;

    Priority(Questions ask, Plays plays, Passing passing, Loops loops, ManaMaking mana, Casting casting) {
        this.ask = ask;
        this.game = ask.game;
        this.plays = plays;
        this.passing = passing;
        this.loops = loops;
        this.mana = mana;
        this.casting = casting;
    }

    /** What can be done beside the plays, called by its name in the frame. */
    private enum Action {
        PASS("Pass priority"),
        PASS_STACK("Pass until the stack has resolved (you are asked again if a new spell or another kind of ability goes on it)"),
        PASS_TO_MAIN1("Pass until your first main phase (wakes up if an opponent acts)"),
        PASS_TO_MAIN2("Pass until your second main phase (wakes up if an opponent acts or blockers are declared)"),
        HOLD("Hold priority this turn: be asked before each of your own spells and abilities resolves and in every step, also those passed over otherwise"),
        PASS_UNTIL_MY_TURN("Pass until your next turn (you are asked again if a new spell or ability targets you or your permanents, or a "
                + "third spell is cast this turn)"),
        FLOAT_MANA("Tap mana sources of your choice, keep the mana in your pool, and choose again (what you play is paid for without this)"),
        LOOP("Repeat a sequence of the plays above (you choose the steps, then the number of times; mana is made before each pass, what you choose in "
                + "the first pass is done again in the others, and it stops if an opponent responds)");

        final String label;

        Action(String label) {
            this.label = label;
        }
    }

    /** The play the player makes, in a list, an empty one if it passes; null: Forge's AI chooses. */
    List<SpellAbility> choose() {
        // Forge's AI clears what it worked out about the board as it chooses a play, and never chooses one for a pilot's
        // seat: in a game of pilots alone the cache was kept, stale, and with it every game a worker had played
        AiCache.clear();
        passing.sync();
        if (loops.running()) {
            List<SpellAbility> step = loops.step();
            if (step != null) {
                return step;
            }
            passing.wake(); // the loop is over, and the pilot is asked how to go on
        }
        String unasked = passing.whyUnasked();
        List<SpellAbility> options = unasked != null ? List.of() : plays.now(false);
        unasked = unasked != null ? unasked : passing.whyUnasked(options);
        if (unasked != null) {
            ask.seat.passedUnasked(unasked);
            return PASS;
        }
        return ask.guarded("chooseSpellAbilityToPlay", () -> choose(options));
    }

    private List<SpellAbility> choose(List<SpellAbility> options) {
        PhaseHandler now = game.getPhaseHandler();
        boolean inMain = now.isPlayerTurn(ask.player) && now.getPhase().isMain() && game.getStack().isEmpty();
        plays.offered(options);
        Frame f = ask.playLabels.options(options);
        List<Action> actions = actions();
        for (Action action : actions) {
            f.option(action == Action.PASS && inMain ? "Pass priority (go on to the next step)" : action.label)
                    .addProperty("action", action.name().toLowerCase());
        }
        f.ask("", inMain ? "Your main phase, the stack is empty: choose a play or pass"
                : "You have priority on " + (now.isPlayerTurn(ask.player) ? "your" : now.getPlayerTurn().getName() + "'s") + " turn: choose a play or pass", ask.underway.takeNews(), 1, 1);
        f.facts.addProperty("is_my_main", inMain);
        f.facts.addProperty("stack_size", game.getStack().size());
        List<Integer> picked = ask.choose("choose_action", f);
        if (picked == null) {
            return null;
        }
        if (picked.get(0) < options.size()) {
            return List.of(play(options.get(picked.get(0))));
        }
        switch (actions.get(picked.get(0) - options.size())) {
            case PASS -> passing.pass();
            case PASS_STACK -> passing.passUntilResolved();
            case PASS_TO_MAIN1 -> passing.passUntilMain(PhaseType.MAIN1);
            case PASS_TO_MAIN2 -> passing.passUntilMain(PhaseType.MAIN2);
            case PASS_UNTIL_MY_TURN -> passing.passUntilMyTurn();
            case HOLD -> {
                passing.hold();
                return choose(options);
            }
            case FLOAT_MANA -> {
                passing.act();
                if (mana.make(Set.of(), "What to tap for mana now") == 0) {
                    noManaAt = passing.here();
                }
                return chooseAgain();
            }
            case LOOP -> {
                passing.act();
                List<SpellAbility> first = loops.start(options);
                if (first != null) {
                    return first;
                }
                // until 2026-12-25 a loop whose first step could not be made passed priority, and with it the main phase
                passing.sync();
                noLoopAt = passing.here();
                return chooseAgain();
            }
        }
        return PASS;
    }

    private List<Action> actions() {
        PhaseType phase = game.getPhaseHandler().getPhase();
        boolean mine = game.getPhaseHandler().isPlayerTurn(ask.player);
        List<Action> out = new ArrayList<>();
        out.add(Action.PASS);
        if (!game.getStack().isEmpty()) {
            out.add(Action.PASS_STACK);
        }
        if (mine && (phase == PhaseType.UPKEEP || phase == PhaseType.DRAW)) {
            out.add(Action.PASS_TO_MAIN1);
        } else if (mine && phase.isBefore(PhaseType.MAIN2) && phase != PhaseType.UNTAP) {
            out.add(Action.PASS_TO_MAIN2);
        }
        if (!mine || phase == PhaseType.MAIN2 || phase == PhaseType.END_OF_TURN) {
            out.add(Action.PASS_UNTIL_MY_TURN);
        }
        if (mine && !passing.holds() && !ask.puzzle.everyMana) {
            out.add(Action.HOLD);
        }
        if (!passing.here().equals(noManaAt) && mana.canMake()) {
            out.add(Action.FLOAT_MANA);
        }
        if (!passing.here().equals(noLoopAt)) {
            out.add(Action.LOOP);
        }
        return out;
    }

    private SpellAbility play(SpellAbility chosen) {
        // What Forge's AI left on the play while it looked at it (targets, X) is not the pilot's choice. The
        // targets are chosen as it is cast (Casting.play), after its modes.
        Aiming.reset(chosen);
        chosen.setXManaCostPaid(null);
        casting.announce(chosen);
        passing.play();
        plays.tried(chosen);
        return chosen;
    }

    /** In the SAME phase: to pass priority would empty the pool. */
    private List<SpellAbility> chooseAgain() {
        passing.sync();
        passing.forgetStack();
        ask.underway.tried.clear();
        return choose(plays.now(false));
    }
}
