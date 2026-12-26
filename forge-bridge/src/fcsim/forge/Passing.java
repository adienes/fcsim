package fcsim.forge;

import forge.game.Game;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.combat.Combat;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetRestrictions;
import forge.game.trigger.Trigger;
import forge.game.trigger.TriggerType;
import forge.game.zone.ZoneType;

import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Predicate;

/** When a player passes priority without being asked: it said so beforehand, it has passed where nothing has changed since, or
 *  what it could do may as well be done later. */
final class Passing {
    /** After so many plays a turn goes on only as long as it gets somewhere: what positions it has come to since, and how often. */
    private static final int LONG_TURN = 40;
    private static final int MOST_RETURNS = 3;

    private final Questions ask;
    private final Game game;
    private final Player player;
    private final Underway underway;

    /** In a puzzle that begins in the upkeep, that step is one to act in like any other. */
    boolean asksInUpkeep = false;

    private String state = "";
    private String board = "";
    private int turn = -1;
    private int playsThisTurn = 0;
    private final Map<String, Integer> comeTo = new HashMap<>();
    private int stackUsedAtBegin = -1; // the turn in whose beginning of combat this seat saw something on the stack

    private final Set<String> passedStates = new HashSet<>();
    /** The triggers like one it passed on that were on the stack with it. */
    private final Set<Integer> passedTriggers = new HashSet<>();

    /** The turn of its own in which the player holds priority: it is asked wherever it could do something. */
    private int holdsIn = -1;

    private boolean untilMyTurn = false;
    private int untilMyTurnSince = -1;
    /** Asked although it passes until its next turn, for what was new: that is the last it was told of. */
    private boolean woken = false;
    private int castsSeen = 0;
    private int topSeen = -1;

    /** The main phase of its own turn that the player passes until, or null. */
    private PhaseType untilMain = null;
    private int untilMainTurn = -1;
    private int topSeenUntilMain = -1;

    /** The stack this seat passed "until it has resolved": what was on it, and the kinds of abilities it has seen there. */
    private final Set<Integer> passedStackIds = new HashSet<>();
    private final Set<String> passedStackKinds = new HashSet<>();

    Passing(Questions ask) {
        this.ask = ask;
        this.game = ask.game;
        this.player = ask.player;
        this.underway = ask.underway;
    }

    private PhaseType phase() {
        return game.getPhaseHandler().getPhase();
    }

    private boolean isMyTurn() {
        return game.getPhaseHandler().isPlayerTurn(player);
    }

    private int topId() {
        return game.getStack().isEmpty() ? -1 : game.getStack().peek().getId();
    }

    // ---- What has changed --------------------------------------------------------------------------------------------

    /** Takes note of where the game is now, and forgets what no longer holds there. */
    void sync() {
        String now = describeState();
        if (!now.equals(state)) {
            state = now;
            underway.tried.clear();
        }
        String boardNow = describeBoard();
        if (!boardNow.equals(board)) {
            board = boardNow;
            underway.spellsTried.clear();
        }
        int turnNow = game.getPhaseHandler().getTurn();
        if (turnNow != turn) {
            turn = turnNow;
            playsThisTurn = 0;
            comeTo.clear();
            forget();
            passedTriggers.clear();
            untilMain = null;
        }
        if (isMyTurn() && turn != untilMyTurnSince) {
            untilMyTurn = false;
        }
        if (untilMain != null && (!isMyTurn() || turn != untilMainTurn || phase() == untilMain)) {
            untilMain = null;
        }
    }

    private String describeState() {
        // What has happened since: a seat that passed was not asked again after an opponent's Giant Growth had resolved, nor in
        // a second combat, since hands and battlefield were as large as before (2026-12-23)
        int happened = game.getStack().getSpellsCastThisTurn().size() + game.getStack().getAbilityActivatedThisTurn().size();
        return game.getPhaseHandler().getTurn() + "|" + phase() + "|" + game.getStack().size() + "|" + topId() + "|"
                + player.getCardsIn(ZoneType.Hand).size() + "|" + game.getCardsIn(ZoneType.Battlefield).size() + "|"
                + player.getLandsPlayedThisTurn() + "|" + player.getManaPool().totalMana() + "|" + happened + "|" + game.getPhaseHandler().getNumCombat();
    }

    private String describeBoard() {
        return game.getPhaseHandler().getTurn() + "|" + phase() + "|" + player.getLandsPlayedThisTurn() + "|" + game.getCardsIn(ZoneType.Battlefield).size() + "|"
                + game.getStack().getSpellsCastThisTurn().size() + "|" + player.getCardsIn(ZoneType.Graveyard).size();
    }

    /** What was passed here is asked again. */
    void wake() {
        sync();
        passedStates.remove(state);
        forgetStack();
    }

    /** Forgets what was passed so far. */
    void forget() {
        passedStates.clear();
        forgetStack();
    }

    void forgetStack() {
        passedStackIds.clear();
        passedStackKinds.clear();
    }

    String here() {
        return state;
    }

    // ---- What the pilot answered -------------------------------------------------------------------------------------

    void pass() {
        passHere();
        passTriggersAlike();
        if (woken) {
            noteSeen(); // Stay latched on pass_until_my_turn after declining to respond to a wakeup
        }
    }

    /** It has seen the triggers alike that wait below this one (five of Dictate of Erebos), and passes on them all; another that
     *  comes later is asked about. Until 2026-12-25 it was not until the phase was over, whatever had changed. */
    private void passTriggersAlike() {
        SpellAbilityStackInstance top = game.getStack().isEmpty() ? null : game.getStack().peek();
        if (top == null || !top.isTrigger()) {
            return;
        }
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (si.isTrigger() && kind(si).equals(kind(top))) {
                passedTriggers.add(si.getId());
            }
        }
    }

    void hold() {
        holdsIn = turn;
    }

    boolean holds() {
        return holdsIn == turn;
    }

    /** Until something has changed. */
    void passHere() {
        passedStates.add(state);
    }

    void passUntilResolved() {
        forgetStack();
        noteStack();
        passHere();
    }

    void passUntilMain(PhaseType main) {
        untilMain = main;
        untilMainTurn = turn;
        topSeenUntilMain = topId();
        passHere();
    }

    void passUntilMyTurn() {
        untilMyTurn = true;
        untilMyTurnSince = turn;
        noteSeen();
        passHere();
    }

    /** It does something, and passes no longer. */
    void act() {
        untilMyTurn = false;
        untilMain = null;
    }

    void play() {
        playsThisTurn++;
        act();
        forgetStack();
    }

    private void noteSeen() {
        topSeen = topId();
        castsSeen = game.getStack().getSpellsCastThisTurn().size();
    }

    private void noteStack() {
        for (SpellAbilityStackInstance si : game.getStack()) {
            passedStackIds.add(si.getId());
            passedStackKinds.add(kind(si));
        }
    }

    // ---- Whether to ask ----------------------------------------------------------------------------------------------

    /** Why the player passes whatever it could play, or null if it does not. */
    String whyUnasked() {
        woken = false;
        if (phase() == PhaseType.COMBAT_BEGIN && !game.getStack().isEmpty()) {
            stackUsedAtBegin = turn;
        }
        return goesInCircles() ? "passed: the turn goes round in circles"
                : waitsForMyTurn() ? "passed: until its next turn, as the pilot said"
                : waitsForMain() ? "passed: until its main phase, as the pilot said"
                : waitsForStack() ? "passed: until the stack has resolved, as the pilot said"
                : passedTrigger() ? "passed: a trigger like the one the pilot passed on, on the stack with it"
                : passedStates.contains(state) ? "passed: the pilot did here, and nothing has changed" : null;
    }

    /** Going round in circles, as with free equipment. Until 2026-12-25 any turn ended at its 40th play, a storm of spells too. */
    private boolean goesInCircles() {
        return playsThisTurn >= LONG_TURN && comeTo.merge(PositionKey.of(game), 1, Integer::sum) > MOST_RETURNS;
    }

    /** Until its next turn (over opponents' turns, and its own end step if it said so in its second main phase or there),
     *  unless a NEW threat targets it or a NEW opponent spell is cast on a big opponent turn. */
    private boolean waitsForMyTurn() {
        if (!untilMyTurn || isMyTurn() && phase() != PhaseType.END_OF_TURN) {
            return false;
        }
        SpellAbilityStackInstance top = game.getStack().isEmpty() ? null : game.getStack().peek();
        boolean isNew = top != null && top.getId() != topSeen;
        boolean bigSpell = isNew && top.isSpell() && !player.equals(top.getActivatingPlayer())
                && game.getStack().getSpellsCastThisTurn().size() >= Math.max(3, castsSeen + 1);
        if (!bigSpell && !(isNew && onStack(this::threatensMe))) {
            return true;
        }
        // Keep latch armed across pass/pass_stack; advance snapshots so we only wake again on a NEW threat/spell.
        noteSeen();
        woken = true;
        return false;
    }

    /** Until its next main phase, unless an opponent acts on the stack or blockers are declared. */
    private boolean waitsForMain() {
        if (untilMain == null) {
            return false;
        }
        boolean blocked = isBlocked();
        boolean answered = onStack(this::isOpponents) && topId() != topSeenUntilMain;
        if (blocked) {
            untilMain = null;
        } else if (answered) {
            topSeenUntilMain = topId();
        }
        return !blocked && !answered;
    }

    private boolean isBlocked() {
        Combat combat = phase() == PhaseType.COMBAT_DECLARE_BLOCKERS ? game.getPhaseHandler().getCombat() : null;
        return combat != null && combat.getAttackers().stream().anyMatch(c -> player.equals(c.getController()) && !combat.getBlockers(c).isEmpty());
    }

    /**
     * Whether the seat's "pass until the stack has resolved" still holds: something it passed is on the stack, and all
     * that came after is more of the same abilities (a trigger of a kind it has seen), not a new spell or a new kind.
     * Until 2026-12-21 it held only while the stack stayed exactly as it was, so the pilot was asked again after each
     * item resolved: 11% of all questions in 72 Haiku games, and 416 in one turn of a landfall deck's.
     */
    private boolean waitsForStack() {
        if (passedStackIds.isEmpty()) {
            return false;
        }
        if (onStack(si -> !passedStackIds.contains(si.getId()) && (si.isSpell() || !passedStackKinds.contains(kind(si))))
                || !onStack(si -> passedStackIds.contains(si.getId()))) { // it has resolved
            forgetStack();
            return false;
        }
        noteStack(); // what the passed items put on the stack is part of it
        return true;
    }

    private boolean passedTrigger() {
        return !game.getStack().isEmpty() && passedTriggers.contains(topId()) && !ask.puzzle.everyMana;
    }

    // ---- What is on the stack ----------------------------------------------------------------------------------------

    private boolean onStack(Predicate<SpellAbilityStackInstance> like) {
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (like.test(si)) {
                return true;
            }
        }
        return false;
    }

    private boolean isOpponents(SpellAbilityStackInstance si) {
        return si.getActivatingPlayer() != null && !si.getActivatingPlayer().equals(player);
    }

    /** Whether an opponent's spell or ability targets this seat or something it controls. */
    private boolean threatensMe(SpellAbilityStackInstance si) {
        if (!isOpponents(si) || si.getTargetChoices() == null) {
            return false;
        }
        for (Player p : si.getTargetChoices().getTargetPlayers()) {
            if (player.equals(p)) {
                return true;
            }
        }
        for (Card c : si.getTargetChoices().getTargetCards()) {
            if (player.equals(c.getController())) {
                return true;
            }
        }
        return false;
    }

    /** What an ability on the stack is to a seat that passed: whose, from what card, and whether it targets this seat. */
    private String kind(SpellAbilityStackInstance si) {
        SpellAbility sa = si.getSpellAbility();
        String what = sa == null ? "" : sa.getTrigger() != null ? sa.getTrigger().toString() : String.valueOf(sa.getDescription());
        return (si.getActivatingPlayer() != null ? si.getActivatingPlayer().getName() : "") + "|"
                + (si.getSourceCard() != null ? si.getSourceCard().getName() : "") + "|" + what + "|" + threatensMe(si);
    }

    // ---- What the player could do ------------------------------------------------------------------------------------

    // A priority window is skipped only when there is nothing the seat could play in it. Until 2026-12-16 the pilot
    // was asked only in its main phases, at declare attackers and in an opponent's end step, so it could not cast
    // Savage Beating after blocks or flash in Venser on an opponent's main phase.

    /** Why the player passes though it could do this, or null if it is asked. */
    String whyUnasked(List<SpellAbility> options) {
        if (options.isEmpty()) {
            return "passed: nothing to play";
        }
        if (!isMyTurn() || holds()) {
            return null;
        }
        if (game.getStack().isEmpty()) {
            return isTransition(options) ? "passed: a step of its own turn in which nothing it could do is better done (" + phase() + ")" : null;
        }
        return letsResolve(options) ? "passed: its own spell or ability on the stack, with nothing to do to it" : null;
    }

    /**
     * Auto-pass holding priority on your own stack when no opponent has anything on the stack and none of your
     * options can target, copy, or redirect the stack, unless the pilot said it holds priority. Keeps UPKEEP triggers (e.g.
     * Sands of Time) and win-the-game triggers (e.g. Thassa's Oracle) interactive, and wakes immediately if any opponent responds.
     * In a puzzle to answer one's own spell may be what wins (Blasphemous Act, and in answer to it the end of one's own elf).
     */
    private boolean letsResolve(List<SpellAbility> options) {
        if (ask.puzzle.everyMana || onStack(this::isOpponents) || hasStackInteraction(options)) {
            return false;
        }
        return game.getStack().peek().isSpell() || phase().isMain() && !onStack(si -> anyPart(si.getSpellAbility(),
                part -> part.getApi() == ApiType.WinsGame || part.getApi() == ApiType.LosesGame));
    }

    /**
     * Auto-pass empty-stack own-turn transition steps (UPKEEP without top-of-library plays, DRAW before MAIN1,
     * COMBAT_BEGIN without Crew, post-damage combat steps before MAIN2) unless a phase-restricted play is available
     * (e.g. Savage Beating, Ninjutsu), there is mana that would be lost (firebending's lasts until end of combat), or a play is for
     * creatures in combat (Maze of Ith). Non-empty stacks (upkeep/combat triggers, opponent responses) always wake up.
     */
    private boolean isTransition(List<SpellAbility> options) {
        if (!ask.puzzle.everyMana && (player.getManaPool().totalMana() > 0 || options.stream().anyMatch(sa -> anyPart(sa, Passing::aimsAtCombat)))) {
            return false;
        }
        return switch (phase()) {
            case DRAW, COMBAT_DAMAGE, COMBAT_END -> true;
            case COMBAT_FIRST_STRIKE_DAMAGE -> !ask.puzzle.everyMana;
            // with no card left to draw, this is the last the seat gets to do
            case UPKEEP -> !asksInUpkeep && options.stream().noneMatch(sa -> anyPart(sa, Passing::arrangesLibrary)) && !player.getCardsIn(ZoneType.Library).isEmpty();
            // where something was done in this step the seat may answer to what came of it: Peacekeeper was brought back here,
            // and it was not asked again before attackers (2026-12-24)
            case COMBAT_BEGIN -> options.stream().noneMatch(SpellAbility::isCrew) && stackUsedAtBegin != turn;
            default -> false;
        } && options.stream().noneMatch(Passing::isRestrictedToPhases);
    }

    private static boolean anyPart(SpellAbility sa, Predicate<SpellAbility> like) {
        for (SpellAbility part = Targets.unwrap(sa); part != null; part = part.getSubAbility()) {
            if (like.test(part)) {
                return true;
            }
        }
        return false;
    }

    /** True if any playable option can target, copy, or redirect something on the stack, or is an ability of a card there
     *  (Lightning Storm: "activate only while this is on the stack"). */
    private boolean hasStackInteraction(List<SpellAbility> options) {
        return options.stream().anyMatch(sa -> sa.getHostCard() != null && sa.getHostCard().isInZone(ZoneType.Stack)
                || anyPart(sa, Passing::actsOnStack) || entersToActOnStack(sa));
    }

    private static boolean actsOnStack(SpellAbility part) {
        TargetRestrictions tgt = part.usesTargeting() ? part.getTargetRestrictions() : null;
        return part.getApi() == ApiType.CopySpellAbility || part.getApi() == ApiType.ChangeTargets
                || tgt != null && tgt.getZone() != null && tgt.getZone().contains(ZoneType.Stack) && !Targets.onStack(part).isEmpty();
    }

    /** A creature that does it as it enters: Dualcaster Mage, Naru Meha. Until 2026-12-25 only the spell's own text was looked at,
     *  and the spell they were to copy had resolved before the pilot was asked anything. */
    private boolean entersToActOnStack(SpellAbility sa) {
        if (ask.puzzle.everyMana || !sa.isSpell() || sa.getHostCard() == null || !sa.getHostCard().isPermanent()) {
            return false;
        }
        for (Trigger t : sa.getHostCard().getTriggers()) {
            if (t.getMode() == TriggerType.ChangesZone && "Battlefield".equals(t.getParam("Destination")) && t.getParamOrDefault("ValidCard", "").contains("Self")) {
                SpellAbility does = t.ensureAbility();
                if (does != null) {
                    does.setActivatingPlayer(player);
                    if (anyPart(does, Passing::actsOnStack)) {
                        return true;
                    }
                }
            }
        }
        return false;
    }

    /** Whether it is for attacking or blocking creatures, and there is one: after combat it is too late. */
    private static boolean aimsAtCombat(SpellAbility part) {
        TargetRestrictions tgt = part.usesTargeting() ? part.getTargetRestrictions() : null;
        return tgt != null && String.join(",", tgt.getValidTgts()).matches("(?s).*(attacking|blocking).*") && !Targets.of(part).isEmpty();
    }

    /** Whether it manipulates the top of the library before drawing (e.g. Mystical/Vampiric Tutor, Top, Brainstorm, Scry). */
    private static boolean arrangesLibrary(SpellAbility part) {
        ApiType api = part.getApi();
        return api == ApiType.Scry || api == ApiType.Surveil || api == ApiType.RearrangeTopOfLibrary || api == ApiType.Dig
                || (api == ApiType.ChangeZone || api == ApiType.ChangeZoneAll) && "Library".equalsIgnoreCase(part.getParam("Destination"));
    }

    /** Whether it explicitly restricts casting/activation to specific phases (e.g. Savage Beating, Ninjutsu). */
    private static boolean isRestrictedToPhases(SpellAbility sa) {
        if (sa.getRestrictions() != null && !sa.getRestrictions().getPhases().isEmpty()) {
            return true;
        }
        String text = sa.isSpell() && sa.getDescription() != null ? sa.getDescription().toLowerCase() : "";
        return text.contains("only during combat") || text.contains("only during your draw step");
    }
}
