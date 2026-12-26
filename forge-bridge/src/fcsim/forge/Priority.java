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
    private final ManaChoices mana;
    private final Casting casting;

    Priority(Questions ask, Plays plays, Passing passing, Loops loops, ManaChoices mana, Casting casting) {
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
        PASS_UNTIL_MY_TURN("Pass until your next turn (you are asked again if a new spell or ability targets you or your permanents, or a "
                + "third spell is cast this turn)"),
        FLOAT_MANA("Tap your untapped mana sources whose only cost is {T} and that deal you no damage, keep the mana in your pool, and choose again"),
        LOOP("Repeat a sequence of the plays above (you choose the steps, then the number of times; it stops if an opponent responds)");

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
        List<SpellAbility> options = passing.passes() ? List.of() : plays.now(false);
        if (options.isEmpty() || passing.passes(options)) {
            ask.seat.passedUnasked();
            return PASS;
        }
        PhaseHandler now = game.getPhaseHandler();
        boolean inMain = now.isPlayerTurn(ask.player) && now.getPhase().isMain() && game.getStack().isEmpty();
        return ask.guarded("chooseSpellAbilityToPlay", () -> choose(options, inMain, true));
    }

    /** `inMain`: in its own main phase, with nothing on the stack. */
    private List<SpellAbility> choose(List<SpellAbility> options, boolean inMain, boolean mayFloat) {
        Frame f = ask.playLabels.options(options);
        List<Action> actions = actions(mayFloat);
        for (Action action : actions) {
            f.option(action == Action.PASS && inMain ? "Pass priority (go on to the next step)" : action.label)
                    .addProperty("action", action.name().toLowerCase());
        }
        PhaseHandler now = game.getPhaseHandler();
        f.ask("", inMain ? "Your main phase, the stack is empty: choose a play or pass"
                : "You have priority on " + (now.isPlayerTurn(ask.player) ? "your" : now.getPlayerTurn().getName() + "'s") + " turn: choose a play or pass", null, 1, 1);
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
            case FLOAT_MANA -> {
                return floatMana(inMain);
            }
            case LOOP -> {
                passing.act();
                List<SpellAbility> first = loops.start(options);
                if (first != null) {
                    return first;
                }
                passing.passHere();
            }
        }
        return PASS;
    }

    private List<Action> actions(boolean mayFloat) {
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
        if (mayFloat && mana.canFloat()) {
            out.add(Action.FLOAT_MANA);
        }
        out.add(Action.LOOP);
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

    /** And asks again, in the SAME phase: to pass priority would empty the pool. */
    private List<SpellAbility> floatMana(boolean inMain) {
        passing.act();
        if (mana.floatAll(Set.of()) == 0) {
            passing.passHere();
            return PASS;
        }
        passing.sync();
        passing.forgetStack();
        ask.underway.tried.clear();
        List<SpellAbility> options = plays.now(false);
        return options.isEmpty() ? PASS : choose(options, inMain, false);
    }
}
