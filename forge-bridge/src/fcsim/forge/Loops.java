package fcsim.forge;

import forge.game.Game;
import forge.game.GameEntity;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.player.PlayerController;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetChoices;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.function.Predicate;

/** A sequence of plays the pilot has repeated, carried out play by play through Forge's rules without another question. */
final class Loops {
    private static final int MAX_STEPS = 10;
    private static final int MAX_ITERATIONS = 100;
    private static final int MAX_ACTIONS = 300;

    private final Questions ask;
    private final Game game;
    private final Player player;
    private final Plays plays;
    private final Passing passing;
    private final ManaChoices mana;
    private final PlayerController forge;
    private Loop loop = null;

    Loops(Questions ask, Plays plays, Passing passing, ManaChoices mana, PlayerController forge) {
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
        final boolean draws;
        final int turn;
        final PhaseType phase;
        int passesLeft;
        int at = 0;
        int actions = 0;

        Loop(List<Step> steps, Set<Integer> tapped, int times, Game game) {
            this.steps = steps;
            this.tapped = tapped;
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

    private void end() {
        loop = null;
        ask.underway.looping = false;
    }

    /**
     * A loop is two more questions: the steps, in order, from the plays on offer (a play may come more than once), then
     * how many times. Safe {T} mana is floated before each pass through the steps. Null when no loop was started.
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
        ask.underway.looping = true;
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
        if (!goesOn()) {
            end();
            return null;
        }
        // Let our own loop step / trigger resolve on the stack before starting the next step
        if (game.getStack().size() > loop.stackBefore.size()) {
            ask.seat.passedUnasked();
            return List.of();
        }
        if (loop.at == 0) {
            mana.floatAll(loop.tapped);
        }
        Step step = loop.steps.get(loop.at);
        SpellAbility play = find(step, plays.now(true));
        if (play == null || !aim(play, step)) {
            end();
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

    /** Safety aborts: phase/turn change, iteration limit, self-deck protection, or opponent interaction! */
    private boolean goesOn() {
        if (loop.passesLeft <= 0 || loop.actions >= MAX_ACTIONS || game.getPhaseHandler().getTurn() != loop.turn
                || game.getPhaseHandler().getPhase() != loop.phase || loop.draws && player.getCardsIn(ZoneType.Library).size() <= 3) {
            return false;
        }
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (!loop.stackBefore.contains(si.getId()) && !player.equals(si.getActivatingPlayer())) {
                return false;
            }
        }
        return true;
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

    // ---- Discards ----------------------------------------------------------------------------------------------------

    /** Cards a loot loop (e.g. Vohar + Sands of Time) discards last: finishers, then free protection, then what loops. */
    private static final List<Set<String>> KEPT = List.of(
            Set.of("Blue Sun's Zenith", "Walking Ballista", "Urza, Lord High Artificer", "Tezzeret's Simulacrum", "Thassa's Oracle"),
            Set.of("Force of Will", "Fierce Guardianship", "Pact of Negation", "Swan Song", "Flusterstorm", "Force of Negation"),
            Set.of("Sands of Time", "Abstruse Archaic", "Strionic Resonator", "Lithoform Engine", "Gogo, Master of Mimicry"));

    /** So many of the cards for a discard inside a loop. */
    static CardCollection discards(CardCollection cards, int n) {
        List<Card> ranked = new ArrayList<>(cards);
        ranked.sort(Comparator.comparingInt(Loops::worthDiscarding).reversed());
        return new CardCollection(ranked.subList(0, Math.min(n, ranked.size())));
    }

    private static int worthDiscarding(Card c) {
        for (int i = 0; i < KEPT.size(); i++) {
            if (KEPT.get(i).contains(c.getName())) {
                return i;
            }
        }
        // Discarding extra instants/sorceries also drains 1 life each via Vohar!
        return KEPT.size() + (c.isLand() ? 2 : c.isInstant() || c.isSorcery() ? 1 : 0);
    }
}
