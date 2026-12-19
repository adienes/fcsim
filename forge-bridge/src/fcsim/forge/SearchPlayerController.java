package fcsim.forge;

import com.google.common.eventbus.Subscribe;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import forge.LobbyPlayer;
import forge.ai.AiCostDecision;
import forge.ai.AiPlayDecision;
import forge.ai.ComputerUtil;
import forge.ai.ComputerUtilAbility;
import forge.ai.ComputerUtilCost;
import forge.ai.ComputerUtilMana;
import forge.ai.PlayerControllerAi;
import forge.ai.simulation.GameSimulator;
import forge.ai.simulation.HiddenInfoShuffler;
import forge.game.Game;
import forge.game.GameEntity;
import forge.game.GameObject;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.combat.Combat;
import forge.game.combat.CombatUtil;
import forge.game.cost.Cost;
import forge.game.cost.CostPart;
import forge.game.cost.CostPartMana;
import forge.game.cost.CostTap;
import forge.game.event.GameEventCardChangeZone;
import forge.game.event.GameEventFlipCoin;
import forge.game.event.GameEventRandomLog;
import forge.game.event.GameEventRollDie;
import forge.game.event.GameEventRollDice;
import forge.game.event.GameEventScry;
import forge.game.event.GameEventShuffle;
import forge.game.event.GameEventSurveil;
import forge.game.keyword.Keyword;
import forge.game.phase.PhaseHandler;
import forge.game.phase.PhaseType;
import forge.game.player.DelayedReveal;
import forge.game.player.Player;
import forge.game.player.PlayerView;
import forge.game.spellability.AbilitySub;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetRestrictions;
import forge.game.zone.ZoneType;
import forge.util.AITimeoutTracker;
import forge.util.MyRandom;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;

/**
 * The search pilot: the same program in every seat. It searches two kinds of decision, which play to make (or to pass)
 * whenever it has priority, and which attack to declare; every other decision (targets, modes, blocks, triggers,
 * mulligans) is Forge's heuristic AI's, the same for every seat.
 * <p>
 * A searched decision compares at most C candidates, the heuristic's own choice first. Each is played in R copies of
 * the game, the same R seeds for every candidate, each copy re-dealing the cards this seat cannot see (no peeking).
 * After the candidate the heuristic AI plays every seat to the end of the current turn, and the position is scored as a
 * probability of winning for every player ({@link SearchEval}). The seat takes the candidate with its own best mean.
 * Everything is derived from the game seed, so a game plays the same way however busy the machine is; the wall-clock
 * caps only stop a runaway, and are counted whenever they fire.
 */
public final class SearchPlayerController extends PlayerControllerAi {
    private static final long HIDDEN_INFO_SALT = 0x2545F4914F6CDD1DL;

    private final Game game;
    private final SearchConfig cfg;
    private final int seatIndex;
    private boolean emitScoreSamples = false;
    final DeckBrain brain;
    final DeckBrain.BrainStats brainStats = new DeckBrain.BrainStats();
    final Stats stats = new Stats();

    private static final int MAX_LOOP_ACTIONS = 300;
    private ActiveBrainLoop activeLoop;
    private final Map<String, Integer> loopTriggersThisTurn = new HashMap<>();
    private final Map<String, Integer> loopTriggersThisGame = new HashMap<>();
    private int loopCountTurn = -1;
    /** Latched tutor rule for a multi-pick resolution (e.g. Gifts Ungiven calling chooseSingleCard 4x). */
    private SpellAbility latchedTutorSa;
    private DeckBrain.TutorRule latchedTutorRule;

    private int decisionCounter;
    private int searchesThisTurn;
    private int turnOfSearchCount = -1;
    /** Plays chosen by the search that did not change the game: not offered again while it stays the same. */
    private final Set<String> failedInState = new HashSet<>();
    /** Tactical pass latches (ported from LlmPlayerController): avoid re-searching identical priority/trigger windows. */
    private final Set<String> passedStateKeys = new HashSet<>();
    private final Set<String> passedTriggerKeys = new HashSet<>();
    private int lastHandSize = -1;
    private int lastLife = Integer.MIN_VALUE;
    private String lastStateKey = "";
    private String lastChosenKey;
    private int scoreSampleTurn = -1;
    /** The last searched decision: each candidate's label and mean value for this seat, and the one taken (for probes). */
    JsonObject lastDecision;
    /** The first decisions searched, each as {@link #lastDecision} (for probes). */
    final JsonArray recentDecisions = new JsonArray();

    SearchPlayerController(Game game, Player p, LobbyPlayer lp, SearchConfig cfg, int seatIndex) {
        this(game, p, lp, cfg, seatIndex, null);
    }

    SearchPlayerController(Game game, Player p, LobbyPlayer lp, SearchConfig cfg, int seatIndex, DeckBrain brain) {
        super(game, p, lp);
        this.game = game;
        this.cfg = cfg;
        this.seatIndex = seatIndex;
        this.emitScoreSamples = (seatIndex == 0);
        this.brain = brain;
    }

    void setEmitScoreSamples(boolean emit) {
        this.emitScoreSamples = emit;
    }

    SearchConfig getConfig() {
        return cfg;
    }

    boolean isOfferResolving(SpellAbility sa) {
        return offerResolving(sa);
    }

    private boolean inCopy() {
        return game == null || game.isSimulationCopy() || game.isGameOver();
    }

    // ---- What is searched ---------------------------------------------------------------------------------------

    @Override
    public List<SpellAbility> chooseSpellAbilityToPlay() {
        if (inCopy()) {
            return super.chooseSpellAbilityToPlay();
        }
        syncState();
        sampleScores();
        // Execute active or newly matched deterministic combo loop from DeckBrain
        if (activeLoop != null) {
            List<SpellAbility> loopAction = stepActiveLoop();
            if (loopAction != null) {
                clearPassLatches();
                return loopAction.isEmpty() ? null : loopAction;
            }
            syncState();
        } else if (brain != null && !brain.comboLoops.isEmpty()) {
            List<SpellAbility> started = tryStartComboLoop();
            if (started != null) {
                clearPassLatches();
                return started.isEmpty() ? null : started;
            }
        }

        PhaseType phase = game.getPhaseHandler().getPhase();
        boolean stackEmpty = game.getStack().isEmpty();
        boolean isMyTurn = game.getPhaseHandler().isPlayerTurn(player);
        String topTriggerKey = topTriggerKey(phase);

        List<SpellAbility> heuristic = super.chooseSpellAbilityToPlay();
        if (heuristic != null && heuristic.size() > 1) {
            if (brain != null && !brain.timingGuards.isEmpty()) {
                List<SpellAbility> filtered = new ArrayList<>();
                for (SpellAbility sa : heuristic) {
                    if (!brain.shouldHoldPlay(game, player, sa, brainStats)) {
                        filtered.add(sa);
                    }
                }
                if (filtered.size() > 1) {
                    stats.unsearched++;
                    clearPassLatches();
                    return filtered;
                }
                heuristic = filtered.isEmpty() ? null : filtered;
            } else {
                stats.unsearched++;
                clearPassLatches();
                return heuristic;
            }
        }
        SpellAbility h = heuristic == null || heuristic.isEmpty() ? null : heuristic.get(0);
        boolean heuristicHeld = false;
        String heldHeuristicKey = null;
        if (brain != null && h != null && brain.shouldHoldPlay(game, player, h, brainStats)) {
            heldHeuristicKey = saKey(h);
            h = null;
            heuristicHeld = true;
        }
        if (!heuristicHeld && cfg.tacticalGating && h == null) {
            if (passedStateKeys.contains(lastStateKey)) {
                stats.gatedPasses++;
                return null;
            }
            if (topTriggerKey != null && passedTriggerKeys.contains(topTriggerKey)) {
                stats.gatedPasses++;
                return null;
            }
            // Gate low-yield empty-stack passes; explicitly KEEP UPKEEP (high-value interactive/tutor window)
            // and KEEP opponent COMBAT_DECLARE_ATTACKERS when attackers are coming at us or our planeswalkers.
            boolean gateAttackersPriority = phase == PhaseType.COMBAT_DECLARE_ATTACKERS
                    && (isMyTurn || !isAttackedInCombat());
            if (stackEmpty && (phase == PhaseType.DRAW
                    || gateAttackersPriority
                    || phase == PhaseType.COMBAT_END)) {
                stats.gatedPasses++;
                return null;
            }
            if (hasNoQuickPlays()) {
                stats.fastPasses++;
                stats.gatedPasses++;
                passedStateKeys.add(lastStateKey);
                return null;
            }
        }
        stats.kind(Kind.PRIORITY).seen++;
        List<Candidate> cands = priorityCandidates(h, heldHeuristicKey, heuristicHeld);
        if (cands.size() < 2) {
            stats.single++;
            restoreStates();
            if (heuristicHeld) {
                JsonObject d = new JsonObject();
                d.addProperty("kind", "priority");
                d.addProperty("source", "brain_timing_guard");
                d.addProperty("held", true);
                lastDecision = d;
                return executeCandidate(cands.get(0), topTriggerKey);
            }
            if (h == null) {
                recordPassLatch(topTriggerKey);
            } else {
                clearPassLatches();
            }
            return heuristic;
        }
        if (searchesThisTurn >= cfg.maxSearchesPerTurn) {
            stats.cappedTurns++;
            restoreStates();
            if (heuristicHeld) {
                return executeCandidate(cands.get(0), topTriggerKey);
            }
            if (h == null) {
                recordPassLatch(topTriggerKey);
            } else {
                clearPassLatches();
            }
            return heuristic;
        }
        searchesThisTurn++;
        int best;
        try {
            best = search(cands, Kind.PRIORITY);
        } finally {
            restoreStates(); // every play as it stood: the heuristic's own as the heuristic chose it
        }
        if (best <= 0) {
            if (heuristicHeld) {
                return executeCandidate(cands.get(0), topTriggerKey);
            }
            if (h == null) {
                recordPassLatch(topTriggerKey);
            } else {
                clearPassLatches();
            }
            return heuristic;
        }
        return executeCandidate(cands.get(best), topTriggerKey);
    }

    private List<SpellAbility> executeCandidate(Candidate c, String topTriggerKey) {
        if (c == null || c.isPass()) {
            recordPassLatch(topTriggerKey);
            return null;
        }
        if (c.aims != null || c.modes != null || c.xPaid != null) {
            choose(c); // the modes, targets, and X it was searched with
        } else if (c.approved) {
            try {
                getAi().canPlaySa(c.sa); // the targets and choices it approved the play with, for the play itself
            } catch (RuntimeException ignored) {
                // played as it stands
            }
        }
        clearPassLatches();
        lastChosenKey = saKey(c.sa);
        List<SpellAbility> out = new ArrayList<>();
        out.add(c.sa);
        return out;
    }

    private boolean isAttackedInCombat() {
        Combat combat = game.getPhaseHandler().getCombat();
        if (combat == null || combat.getAttackers().isEmpty()) {
            return false;
        }
        if (!combat.getAttackersOf(player).isEmpty()) {
            return true;
        }
        for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
            if (c.isPlaneswalker() && !combat.getAttackersOf(c).isEmpty()) {
                return true;
            }
        }
        return false;
    }

    private void recordPassLatch(String topTriggerKey) {
        if (!cfg.tacticalGating) {
            return;
        }
        passedStateKeys.add(lastStateKey);
        if (topTriggerKey != null) {
            passedTriggerKeys.add(topTriggerKey);
        }
    }

    private void clearPassLatches() {
        passedStateKeys.clear();
        passedTriggerKeys.clear();
    }

    /**
     * Sound fast-path: true only when this seat has an empty hand, no castable card in command/exile/graveyard/library-top,
     * no face-down permanent to turn face up, and no non-mana activated ability on the battlefield (so {@link #legalPlays}
     * cannot find any legal play).
     */
    private boolean hasNoQuickPlays() {
        if (!player.getCardsIn(ZoneType.Hand).isEmpty()) {
            return false;
        }
        for (Card c : player.getCardsIn(ZoneType.Command)) {
            if (!c.isImmutable() || c.isEmblem()) {
                return false;
            }
        }
        for (Card c : game.getCardsIn(ZoneType.Exile)) {
            if (!c.getMayPlay().isEmpty()) {
                return false;
            }
            if (c.getOwner().equals(player)) {
                for (SpellAbility sa : c.getSpellAbilities()) {
                    if (sa != null && !sa.isManaAbility() && sa.getRestrictions() != null
                            && sa.getRestrictions().getZone() == ZoneType.Exile) {
                        return false;
                    }
                }
            }
        }
        for (Player p : game.getPlayers()) {
            forge.game.card.CardCollectionView lib = p.getCardsIn(ZoneType.Library);
            if (!lib.isEmpty() && !lib.get(0).getMayPlay().isEmpty()) {
                return false;
            }
        }
        for (Card c : player.getCardsIn(ZoneType.Graveyard)) {
            if (!c.getMayPlay().isEmpty()) {
                return false;
            }
            for (SpellAbility sa : c.getSpellAbilities()) {
                if (sa == null || sa.isManaAbility()) {
                    continue;
                }
                if (sa.getRestrictions() != null && sa.getRestrictions().getZone() == ZoneType.Graveyard) {
                    return false;
                }
            }
            if (c.hasKeyword(Keyword.FLASHBACK) || c.hasKeyword(Keyword.ESCAPE) || c.hasKeyword(Keyword.JUMP_START)
                    || c.hasKeyword(Keyword.RETRACE) || c.hasKeyword(Keyword.UNEARTH) || c.hasKeyword(Keyword.DISTURB)
                    || c.hasKeyword(Keyword.AFTERMATH) || c.hasKeyword(Keyword.ENCORE) || c.hasKeyword(Keyword.EMBALM)
                    || c.hasKeyword(Keyword.ETERNALIZE)) {
                return false;
            }
        }
        for (Card c : game.getCardsIn(ZoneType.Battlefield)) {
            if (c.isPhasedOut()) {
                continue;
            }
            boolean mine = c.getController().equals(player);
            if (mine && c.isFaceDown()) {
                return false; // morph / disguise / manifest turn-face-up special action
            }
            for (SpellAbility sa : c.getSpellAbilities()) {
                if (sa == null || sa.isManaAbility() || !sa.isActivatedAbility()) {
                    continue;
                }
                if (mine || sa.hasParam("AnyPlayer")
                        || (sa.getRestrictions() != null && sa.getRestrictions().getActivator() != null)) {
                    return false;
                }
            }
        }
        return true;
    }

    @Override
    public void declareAttackers(Player attacker, Combat combat) {
        super.declareAttackers(attacker, combat);
        if (inCopy() || !player.equals(attacker)) {
            return;
        }
        stats.kind(Kind.ATTACK).seen++;
        Map<Card, GameEntity> heuristic = planOf(combat);
        List<Candidate> cands = attackCandidates(attacker, heuristic);
        if (cands.size() < 2) {
            stats.single++;
            return;
        }
        int best = search(cands, Kind.ATTACK);
        if (best <= 0) {
            return;
        }
        combat.clearAttackers();
        for (Map.Entry<Card, GameEntity> e : cands.get(best).attack.entrySet()) {
            if (CombatUtil.canAttack(e.getKey(), e.getValue())) {
                combat.addAttacker(e.getKey(), e.getValue());
            }
        }
        if (!CombatUtil.validateAttackers(combat)) {
            combat.clearAttackers();
            for (Map.Entry<Card, GameEntity> e : heuristic.entrySet()) {
                combat.addAttacker(e.getKey(), e.getValue());
            }
            stats.fallback("attack broke a rule across creatures");
        }
    }

    /**
     * A "you may cast" offer with several cards (a Play effect: Gandalf, Party Guest's combat trigger, a free-cast or
     * cascade-like effect): each card, and declining, are candidates; a rollout resolves the effect again in the copy
     * with that answer forced ({@link ForcedChoices}).
     */
    @Override
    public <T extends GameEntity> T chooseSingleEntityForEffect(forge.util.collect.FCollectionView<T> optionList,
            forge.game.player.DelayedReveal delayedReveal, SpellAbility sa, String title, boolean isOptional,
            Player targetedPlayer, Map<String, Object> params) {
        T h = super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
        if (inCopy() || !ForcedChoices.isOffer(sa)) {
            return h;
        }
        if (!isOptional && optionList.size() < 2) {
            // a lone card: Forge asks "cast it?" next (confirmAction), where it is searched. The heuristic's answer is its
            // pick here (PlayAi picks only a card it would cast; its confirmAction always says yes)
            loneOfferPicked = h != null;
            return cfg.searchOffers && optionList.size() == 1 ? optionList.get(0) : h;
        }
        stats.kind(Kind.OFFER).seen++;
        if (!cfg.searchOffers || !offerResolving(sa)) {
            return h;
        }
        List<Candidate> cands = new ArrayList<>();
        cands.add(Candidate.offer(h instanceof Card c ? c : null));
        if (h != null && isOptional) {
            cands.add(Candidate.offer(null));
        }
        for (T o : optionList) {
            if (o instanceof Card c && c != h && cands.size() < cfg.maxCandidates) {
                cands.add(Candidate.offer(c));
            }
        }
        if (cands.size() < 2) {
            stats.single++;
            return h;
        }
        int best = search(cands, Kind.OFFER);
        if (!lastSearchDecided) {
            return h;
        }
        Card chosen = cands.get(Math.max(0, best)).offer;
        setPlayEffectPick(chosen); // Forge's AI casts the card picked, as the rollouts did (PlayerControllerAi)
        for (T o : optionList) {
            if (o == chosen) {
                return o;
            }
        }
        return null;
    }

    /** A lone card offered: whether the heuristic took it (see chooseSingleEntityForEffect), its answer to "cast it?". */
    private boolean loneOfferPicked;

    // ---- Mulligans ---------------------------------------------------------------------------------------------------

    /** The player who goes first, as Forge said when it asked about the mulligans (tuckCardsViaMulligan is not told). */
    private Player mulliganFirst;

    /**
     * Keep the hand or take a mulligan: both are played out in copies of the game (see {@link #startWithHand}) through
     * this seat's first turns, and judged by the evaluator, seed by seed as any other decision. Forge's own rule (a land
     * count, a curve) is only the candidate the search must beat.
     */
    @Override
    public boolean mulliganKeepHand(Player firstPlayer, int cardsToReturn) {
        mulliganFirst = firstPlayer;
        if (!inCopy() && brain != null && brain.mulligan != null) {
            DeckBrain.MulliganDecision d = brain.mulligan.evaluate(player, cardsToReturn);
            brainStats.mulliganDecisions++;
            if (d.keep) {
                brainStats.mulliganKeeps++;
            } else {
                brainStats.mulliganMulls++;
            }
            JsonObject rec = new JsonObject();
            rec.addProperty("kind", "mulligan");
            rec.addProperty("source", "brain");
            rec.addProperty("keep", d.keep);
            if (Double.isFinite(d.score)) {
                rec.addProperty("score", Math.round(d.score * 100.0) / 100.0);
            }
            rec.addProperty("reason", d.reason);
            lastDecision = rec;
            if (recentDecisions.size() < 32) {
                recentDecisions.add(rec);
            }
            return d.keep;
        }
        boolean h = super.mulliganKeepHand(firstPlayer, cardsToReturn);
        if (inCopy() || !cfg.searchMulligans || cardsToReturn > 0) {
            return h; // cardsToReturn > 0: a rule that bottoms after keeping, which the rollouts do not model
        }
        stats.kind(Kind.MULLIGAN).seen++;
        List<Candidate> cands = List.of(Candidate.mulligan(h), Candidate.mulligan(!h));
        int best = search(cands, Kind.MULLIGAN);
        if (!lastSearchDecided) {
            return h;
        }
        return cands.get(best).keep;
    }

    /**
     * The cards a mulligan puts on the bottom: when a {@link DeckBrain} mulligan rubric is present, uses its
     * deterministic bottoming priority; otherwise searches sets one swap away from the heuristic's choice.
     */
    @Override
    public forge.game.card.CardCollectionView tuckCardsViaMulligan(forge.game.card.CardCollectionView hand, int cardsToReturn) {
        if (!inCopy() && brain != null && brain.mulligan != null && cardsToReturn > 0 && cardsToReturn < hand.size()) {
            CardCollection chosen = brain.mulligan.chooseBottoms(hand, cardsToReturn);
            brainStats.mulliganBottoms++;
            JsonObject rec = new JsonObject();
            rec.addProperty("kind", "bottom");
            rec.addProperty("source", "brain");
            JsonArray names = new JsonArray();
            for (Card c : chosen) {
                names.add(c.getName());
            }
            rec.add("bottomed", names);
            lastDecision = rec;
            if (recentDecisions.size() < 32) {
                recentDecisions.add(rec);
            }
            return chosen;
        }
        forge.game.card.CardCollectionView h = super.tuckCardsViaMulligan(hand, cardsToReturn);
        if (inCopy() || !cfg.searchMulligans || cardsToReturn <= 0 || cardsToReturn >= hand.size()) {
            return h;
        }
        stats.kind(Kind.BOTTOM).seen++;
        List<Candidate> cands = bottomCandidates(hand, h);
        if (cands.size() < 2) {
            stats.single++;
            return h;
        }
        int best = search(cands, Kind.BOTTOM);
        if (!lastSearchDecided || best <= 0) {
            return h;
        }
        return new CardCollection(cands.get(best).bottom);
    }

    // ---- Tutors (DeckBrain) ------------------------------------------------------------------------------------------

    static boolean isOwnLibrarySearch(Player me, List<ZoneType> origin, SpellAbility sa,
                                        CardCollection fetchList, Player decider) {
        if (origin == null || !origin.contains(ZoneType.Library) || fetchList == null || fetchList.isEmpty()) {
            return false;
        }
        if (decider != null && !me.equals(decider)) {
            return false;
        }
        if (sa != null && sa.getActivatingPlayer() != null && !me.equals(sa.getActivatingPlayer())) {
            return false;
        }
        // Reject opponent-library searches (Bribery, Praetor's Grasp): every card must be owned by us
        for (Card c : fetchList) {
            if (!me.equals(c.getOwner())) {
                return false;
            }
        }
        return true;
    }

    /**
     * Restrict {@code chooseCardsForEffect} brain interception strictly to positive {@code Dig} effects that move
     * chosen cards into our Hand or Battlefield (never negative "choose to discard/exile/graveyard/bottom" effects).
     */
    static boolean isPositiveOwnLibraryDig(Player me, SpellAbility sa, CardCollectionView sourceList) {
        if (sa == null || sa.getApi() != ApiType.Dig || sourceList == null || sourceList.isEmpty()) {
            return false;
        }
        if (sa.getActivatingPlayer() != null && !me.equals(sa.getActivatingPlayer())) {
            return false;
        }
        String dest = sa.getParamOrDefault("DestinationZone", "Hand");
        if (!"Hand".equalsIgnoreCase(dest) && !"Battlefield".equalsIgnoreCase(dest)) {
            return false;
        }
        boolean anyFromLib = false;
        for (Card c : sourceList) {
            if (!me.equals(c.getOwner())) {
                return false;
            }
            if (c.isInZone(ZoneType.Library)) {
                anyFromLib = true;
            }
        }
        return anyFromLib;
    }

    @Override
    public Card chooseSingleCardForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                              CardCollection fetchList, DelayedReveal delayedReveal,
                                              String selectPrompt, boolean isOptional, Player decider) {
        if (!inCopy() && brain != null && !brain.tutors.isEmpty()
                && isOwnLibrarySearch(player, origin, sa, fetchList, decider)) {
            // Latch the matched tutor rule across repeated single-pick calls of the same resolving SA (e.g. Gifts Ungiven)
            if (sa != null && sa == latchedTutorSa && latchedTutorRule != null) {
                Card pick = latchedTutorRule.pickFirstFrom(fetchList);
                if (pick != null) {
                    return pick;
                }
            }
            DeckBrain.TutorRule matched = brain.matchTutorRule(game, player, sa, fetchList, true);
            if (matched != null) {
                Card pick = matched.pickFirstFrom(fetchList);
                if (pick != null) {
                    latchedTutorSa = sa;
                    latchedTutorRule = matched;
                    brainStats.tutorRulesFired++;
                    return pick;
                }
            }
        }
        return super.chooseSingleCardForZoneChange(destination, origin, sa, fetchList, delayedReveal, selectPrompt, isOptional, decider);
    }

    @Override
    public List<Card> chooseCardsForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                               CardCollection fetchList, int min, int max, DelayedReveal delayedReveal,
                                               String selectPrompt, Player decider) {
        if (!inCopy() && brain != null && !brain.tutors.isEmpty()
                && isOwnLibrarySearch(player, origin, sa, fetchList, decider)) {
            boolean diffNames = sa != null && sa.hasParam("DifferentNames");
            List<Card> picks = brain.chooseMultiTutor(game, player, sa, fetchList, min, max, diffNames, true);
            if (picks != null && picks.size() >= min) {
                brainStats.tutorRulesFired++;
                return picks;
            }
        }
        return super.chooseCardsForZoneChange(destination, origin, sa, fetchList, min, max, delayedReveal, selectPrompt, decider);
    }

    @Override
    public CardCollectionView chooseCardsForEffect(CardCollectionView sourceList, SpellAbility sa, String title,
                                                   int min, int max, boolean isOptional, Map<String, Object> params) {
        if (!inCopy() && brain != null && !brain.tutors.isEmpty()
                && isPositiveOwnLibraryDig(player, sa, sourceList)) {
            boolean diffNames = sa != null && sa.hasParam("DifferentNames");
            int reqMin = isOptional ? 0 : min;
            // Disallow wildcard rules on Dig effects so only explicit source-matched rules fire
            List<Card> picks = brain.chooseMultiTutor(game, player, sa, new ArrayList<>(sourceList), reqMin, max, diffNames, false);
            if (picks != null && picks.size() >= reqMin) {
                brainStats.tutorRulesFired++;
                return new CardCollection(picks);
            }
        }
        return super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
    }

    private List<Candidate> bottomCandidates(forge.game.card.CardCollectionView hand, forge.game.card.CardCollectionView heuristic) {
        List<Candidate> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        List<Card> h = new ArrayList<>(heuristic);
        out.add(Candidate.bottom(h));
        seen.add(namesKey(h));
        for (Card in : hand) {
            if (h.contains(in)) {
                continue;
            }
            for (Card back : h) {
                List<Card> set = new ArrayList<>(h);
                set.set(set.indexOf(back), in);
                if (seen.add(namesKey(set))) {
                    out.add(Candidate.bottom(set));
                }
            }
        }
        return out;
    }

    private static String namesKey(List<Card> cards) {
        List<String> names = new ArrayList<>();
        for (Card c : cards) {
            names.add(c.getName());
        }
        java.util.Collections.sort(names);
        return String.join("|", names);
    }

    /**
     * MULLIGAN and BOTTOM: a copy made during the mulligans starts the game with this candidate's hand. Keeping leaves
     * the hand as it is; a mulligan shuffles it back and draws a new one (seeded, so every candidate sees the same
     * library on a seed), the heuristic putting on the bottom what the rule asks; BOTTOM puts the candidate's cards on the
     * bottom. Then the first player's first turn begins, at its first main phase. Other seats keep the hands the copy
     * dealt them (the cards this seat cannot see, re-dealt).
     */
    private boolean startWithHand(Candidate cand, GameSimulator sim, Game g, Player meSim) {
        forge.ai.simulation.GameCopier copier = sim.getGameCopier();
        if (cand.bottom != null) {
            for (Card c : cand.bottom) {
                Card sc = copier.find(c);
                if (sc == null || !sc.isInZone(ZoneType.Hand)) {
                    stats.failure("bottom: the card is not in the copy's hand");
                    return false;
                }
                g.getAction().moveToLibrary(sc, -1, null);
            }
        } else if (Boolean.FALSE.equals(cand.keep)) {
            for (Card c : new ArrayList<>(meSim.getCardsIn(ZoneType.Hand))) {
                g.getAction().moveToLibrary(c, null);
            }
            meSim.shuffle(null);
            meSim.drawCards(meSim.getMaxHandSize());
            int tuck = player.getStats().getMulliganCount() + 1 - (freeFirstMulligan() ? 1 : 0);
            if (tuck > 0 && meSim.getController() instanceof PlayerControllerAi pc) {
                forge.game.card.CardCollectionView drawn = meSim.getCardsIn(ZoneType.Hand);
                for (Card c : pc.tuckCardsViaMulligan(drawn, Math.min(tuck, drawn.size()))) {
                    g.getAction().moveToLibrary(c, -1, null);
                }
            }
        }
        Player first = mulliganFirst != null ? (Player) copier.find(mulliganFirst) : meSim;
        g.setAge(forge.game.GameStage.Play);
        g.getPhaseHandler().devModeSet(PhaseType.MAIN1, first, 1);
        return true;
    }

    /** Forge's multiplayer rule: a game of more than two (or Brawl, or Rogue Commander) has a free first mulligan. */
    private boolean freeFirstMulligan() {
        return game.getPlayers().size() > 2 || game.getRules().hasAppliedVariant(forge.game.GameType.Brawl)
                || game.getRules().getGameType() == forge.game.GameType.RogueCommander;
    }

    /**
     * Every seat's whole turns by the heuristic, from the current main phase, until {@code me}'s {@code n}-th turn has
     * reached its cleanup (where the evaluator's training positions are recorded).
     */
    private void playThroughTurnsOf(Game g, Player me, int n, long deadline) {
        PhaseHandler ph = g.getPhaseHandler();
        Runnable resolver = () -> resolveAll(g, deadline);
        int mine = 0;
        for (int guard = 0; guard < 8 * n + 8 && !g.isGameOver() && me.isInGame(); guard++) {
            checkDeadline(deadline);
            boolean myTurn = ph.getPlayerTurn() == me;
            playToEndOfTurn(g, false, deadline);
            stats.mulliganTurns++;
            if (myTurn && ++mine >= n) {
                return;
            }
            if (g.isGameOver() || !ph.devAdvanceThroughTurnEnd(PhaseType.MAIN1, resolver)) {
                return;
            }
        }
    }

    /** A "you may cast" offer of one card: casting it and declining are the candidates, as above. */
    @Override
    public boolean confirmAction(SpellAbility sa, forge.game.player.PlayerActionConfirmMode mode, String message,
            List<String> options, Card cardToShow, Map<String, Object> params) {
        if (inCopy() || !ForcedChoices.isOffer(sa) || cardToShow == null) {
            return super.confirmAction(sa, mode, message, options, cardToShow, params);
        }
        boolean h = loneOfferPicked;
        boolean cast = h;
        stats.kind(Kind.OFFER).seen++;
        if (cfg.searchOffers && offerResolving(sa)) {
            List<Candidate> cands = List.of(Candidate.offer(h ? cardToShow : null), Candidate.offer(h ? null : cardToShow));
            int best = search(cands, Kind.OFFER);
            if (lastSearchDecided) {
                cast = best > 0 ? !h : h;
            }
        }
        setPlayEffectPick(cast ? cardToShow : null); // a card it says yes to is cast (PlayerControllerAi)
        return cast;
    }

    /**
     * An optional trigger ("you may ..."), asked as it resolves: yes and no are the candidates. Searched within the same
     * per-turn budget as priority decisions, since a turn can bring many of them.
     */
    @Override
    public boolean confirmTrigger(forge.game.trigger.WrappedAbility wrapper) {
        boolean h = super.confirmTrigger(wrapper);
        if (inCopy() || wrapper.isMandatory()) {
            return h;
        }
        stats.kind(Kind.TRIGGER).seen++;
        if (!cfg.searchTriggers) {
            return h;
        }
        if (game.getStack().isEmpty() || game.getStack().peekAbility() != wrapper) {
            stats.skip("an optional trigger not on top of the stack");
            return h;
        }
        newTurn();
        if (searchesThisTurn >= cfg.maxSearchesPerTurn) {
            stats.cappedTurns++;
            return h;
        }
        searchesThisTurn++;
        List<Candidate> cands = List.of(Candidate.trigger(h), Candidate.trigger(!h));
        return search(cands, Kind.TRIGGER) > 0 ? !h : h;
    }

    /** Whether the offer comes from the ability resolving on top of the stack, which a copy can resolve again. */
    private boolean offerResolving(SpellAbility sa) {
        if (game.getStack().isEmpty()) {
            stats.skip("an offer not from the stack (it cannot be resolved again in a copy)");
            return false;
        }
        SpellAbility top = game.getStack().peekAbility();
        for (SpellAbility a = top; a != null; a = a.getSubAbility()) {
            if (a == sa) {
                return true;
            }
        }
        if (top instanceof forge.game.trigger.WrappedAbility w) {
            for (SpellAbility a = w.getWrappedAbility(); a != null; a = a.getSubAbility()) {
                if (a == sa) {
                    return true;
                }
            }
        }
        stats.skip("an offer not from the top of the stack");
        return false;
    }

    /**
     * Blocks: the heuristic's, none, and, when the attack on this seat is lethal, the fewest chump blocks that leave it
     * alive. A rollout sets the blocks in the copy, lets the defenders after this one declare theirs, and plays on through
     * combat damage to the end of the turn.
     */
    @Override
    public void declareBlockers(Player defender, Combat combat) {
        super.declareBlockers(defender, combat);
        if (inCopy() || !player.equals(defender) || combat == null) {
            return;
        }
        stats.kind(Kind.BLOCK).seen++;
        if (!cfg.searchBlocks) {
            return;
        }
        Map<Card, Card> heuristic = blocksOf(combat, defender);
        List<Candidate> cands = blockCandidates(defender, combat, heuristic);
        if (cands.size() < 2) {
            stats.single++;
            return;
        }
        int best = search(cands, Kind.BLOCK);
        if (best <= 0) {
            return;
        }
        setBlocks(combat, defender, cands.get(best).blocks);
        if (forge.game.combat.CombatUtil.validateBlocks(combat, defender) != null) {
            setBlocks(combat, defender, heuristic);
            stats.fallback("blocks broke a rule across creatures");
        }
    }

    static Map<Card, Card> blocksOf(Combat combat, Player defender) {
        Map<Card, Card> out = new LinkedHashMap<>();
        for (Card b : combat.getAllBlockers()) {
            if (b.getController().equals(defender)) {
                CardCollection blocked = combat.getAttackersBlockedBy(b);
                if (!blocked.isEmpty()) {
                    out.put(b, blocked.get(0));
                }
            }
        }
        return out;
    }

    static void setBlocks(Combat combat, Player defender, Map<Card, Card> blocks) {
        for (Card b : new ArrayList<>(combat.getAllBlockers())) {
            if (b.getController().equals(defender)) {
                combat.undoBlockingAssignment(b);
            }
        }
        for (Map.Entry<Card, Card> e : blocks.entrySet()) {
            combat.addBlocker(e.getValue(), e.getKey());
        }
    }

    private List<Candidate> blockCandidates(Player defender, Combat combat, Map<Card, Card> heuristic) {
        List<Candidate> out = new ArrayList<>();
        out.add(Candidate.block(heuristic, "the heuristic's blocks"));
        if (!heuristic.isEmpty()) {
            out.add(Candidate.block(new LinkedHashMap<>(), "no blocks"));
        }
        // the attackers coming at this seat (not its planeswalkers or battles), largest first
        List<Card> incoming = new ArrayList<>(combat.getAttackersOf(defender));
        incoming.sort((a, b) -> Integer.compare(b.getNetCombatDamage(), a.getNetCombatDamage()));
        int unblocked = 0;
        for (Card a : incoming) {
            if (!heuristic.containsValue(a)) {
                unblocked += Math.max(0, a.getNetCombatDamage());
            }
        }
        if (unblocked >= defender.getLife() && defender.canLoseLife()) {
            Map<Card, Card> chumps = new LinkedHashMap<>(heuristic);
            List<Card> spare = new ArrayList<>();
            for (Card c : defender.getCreaturesInPlay()) {
                if (!chumps.containsKey(c) && forge.game.combat.CombatUtil.canBlock(c, combat)) {
                    spare.add(c);
                }
            }
            spare.sort((x, y) -> Integer.compare(
                    forge.ai.ComputerUtilCard.evaluateCreature(x), forge.ai.ComputerUtilCard.evaluateCreature(y)));
            int left = unblocked;
            for (Card a : incoming) {
                if (left < defender.getLife() || chumps.containsValue(a)) {
                    continue;
                }
                for (Card b : spare) {
                    if (!chumps.containsKey(b) && forge.game.combat.CombatUtil.canBlock(a, b, combat)) {
                        chumps.put(b, a);
                        left -= Math.max(0, a.getNetCombatDamage());
                        break;
                    }
                }
            }
            if (!chumps.equals(heuristic)) {
                out.add(Candidate.block(chumps, "chump blocks to survive"));
            }
        }
        return out;
    }

    /**
     * New targets for a copy of a spell that "may choose new targets" (Alania, Narset's Reversal, Twincast):
     * compares Forge's heuristic target with the copy's original target and other legal targets via rollouts
     * ({@link ForcedChoices#copyTarget}), so combo loops like Alania + Narset's Reversal can run under SearchPilot.
     */
    @Override
    protected void chooseNewTargetsForCopy(SpellAbility copy) {
        GameObject originalTarget = copy != null && copy.usesTargeting()
                && copy.getTargets() != null && !copy.getTargets().isEmpty()
                ? copy.getTargets().get(0) : null;
        super.chooseNewTargetsForCopy(copy);
        if (inCopy() || !cfg.searchCopyTargets || copy == null || !copy.usesTargeting()
                || copy.isDividedAsYouChoose() || copy.hasParam("TargetingPlayer")) {
            return;
        }
        for (SpellAbility s = copy.getSubAbility(); s != null; s = s.getSubAbility()) {
            if (s.usesTargeting()) {
                return;
            }
        }
        TargetRestrictions tgt = copy.getTargetRestrictions();
        if (tgt == null) {
            return;
        }
        int min = tgt.getMinTargets(copy.getHostCard(), copy);
        int max = tgt.getMaxTargets(copy.getHostCard(), copy);
        if (min != 1 || max != 1) {
            return;
        }
        stats.kind(Kind.COPY_TARGET).seen++;
        if (game.getStack().isEmpty()) {
            stats.skip("copy target: stack is empty (cannot replay in a copy)");
            return;
        }
        GameObject heuristicTarget = copy.getTargets() != null && !copy.getTargets().isEmpty()
                ? copy.getTargets().get(0) : originalTarget;
        List<GameObject> legal = new ArrayList<>();
        if (onlyStackTargets(tgt)) {
            SpellAbility topResolving = game.getStack().peekAbility();
            for (SpellAbilityStackInstance si : game.getStack()) {
                SpellAbility targetSa = si.getSpellAbility();
                // Skip the currently resolving ability on top of the stack: targeting it always fizzles.
                if (targetSa != null && targetSa != topResolving && copy.canTarget(targetSa)) {
                    legal.add(targetSa);
                }
            }
        } else {
            leader = null;
            legal.addAll(topTargets(copy, cfg.maxCandidates));
        }
        List<Candidate> cands = new ArrayList<>();
        Set<GameObject> added = java.util.Collections.newSetFromMap(new java.util.IdentityHashMap<>());
        if (heuristicTarget != null && copy.canTarget(heuristicTarget) && added.add(heuristicTarget)) {
            cands.add(Candidate.copyTarget(heuristicTarget));
        }
        if (originalTarget != null && copy.canTarget(originalTarget) && added.add(originalTarget)) {
            cands.add(Candidate.copyTarget(originalTarget));
        }
        for (GameObject gObj : legal) {
            if (cands.size() >= cfg.maxCandidates) {
                break;
            }
            if (added.add(gObj)) {
                cands.add(Candidate.copyTarget(gObj));
            }
        }
        if (cands.size() < 2) {
            stats.single++;
            return;
        }
        newTurn();
        if (searchesThisTurn >= cfg.maxSearchesPerTurn) {
            stats.cappedTurns++;
            return;
        }
        searchesThisTurn++;
        int best = search(cands, Kind.COPY_TARGET);
        if (lastSearchDecided && best > 0) {
            GameObject chosen = cands.get(best).copyTarget;
            if (chosen != null && copy.canTarget(chosen)) {
                copy.resetTargets();
                copy.getTargets().add(chosen);
            }
        }
    }

    private static boolean onlyStackTargets(TargetRestrictions tgt) {
        if (tgt == null) {
            return false;
        }
        List<ZoneType> zones = tgt.getZone();
        return zones != null && zones.size() == 1 && zones.get(0) == ZoneType.Stack;
    }

    /** Sets a play's modes, targets, and X cost as a candidate chose them (on the game's own ability: a copy maps them). */
    private static void choose(Candidate c) {
        if (c.xPaid != null && c.sa != null) {
            c.sa.setXManaCostPaid(c.xPaid);
        }
        if (c.aims != null) {
            for (Map.Entry<SpellAbility, GameObject> e : c.aims.entrySet()) {
                e.getKey().resetTargets();
                e.getKey().getTargets().add(e.getValue());
            }
        }
        if (c.modes != null) {
            c.sa.setSubAbility(null);
            c.sa.setChosenList(new ArrayList<>(c.modes));
            forge.game.ability.effects.CharmEffect.chainAbilities(c.sa, new ArrayList<>(c.modes));
        }
    }

    /**
     * A play's modes, targets, and X cost as they stood before the search tried others on it: put back before each
     * candidate's rollouts and after the search, so the heuristic's own play is played and judged as the heuristic chose it.
     */
    static final class SaState {
        private final SpellAbility sa;
        private final AbilitySub sub;
        private final List<AbilitySub> chosen;
        private final Integer xPaid;
        private final List<SpellAbility> holders = new ArrayList<>();
        private final List<forge.game.spellability.TargetChoices> targets = new ArrayList<>();

        SaState(SpellAbility sa) {
            this.sa = sa;
            this.sub = sa.getSubAbility();
            this.chosen = sa.getChosenList() == null ? null : new ArrayList<>(sa.getChosenList());
            this.xPaid = sa.getXManaCostPaid();
            for (SpellAbility a = sa; a != null; a = a.getSubAbility()) {
                keep(a);
            }
            if (sa.getApi() == ApiType.Charm) {
                for (AbilitySub m : sa.getAdditionalAbilityList("Choices")) {
                    for (SpellAbility a = m; a != null; a = a.getSubAbility()) {
                        keep(a);
                    }
                }
            }
        }

        private void keep(SpellAbility a) {
            if (a.usesTargeting() && a.getTargets() != null) {
                holders.add(a);
                targets.add(a.getTargets().clone());
            }
        }

        void restore() {
            sa.setXManaCostPaid(xPaid);
            if (sa.getApi() == ApiType.Charm) {
                sa.setSubAbility(sub);
                sa.setChosenList(chosen == null ? null : new ArrayList<>(chosen));
            }
            for (int i = 0; i < holders.size(); i++) {
                holders.get(i).setTargets(targets.get(i).clone());
            }
        }
    }

    /** The plays of the current priority decision as they stood, by ability. */
    private final Map<SpellAbility, SaState> saStates = new java.util.IdentityHashMap<>();

    private void keepState(SpellAbility sa) {
        saStates.computeIfAbsent(sa, SaState::new);
    }

    private void restoreStates() {
        for (SaState s : saStates.values()) {
            try {
                s.restore();
            } catch (RuntimeException ignored) {
                // left as the search left it
            }
        }
    }

    // ---- Facts for an LLM seat ------------------------------------------------------------------------------------
    //
    // An LLM seat (LlmPlayerController) keeps one of these, installed as no player's controller, and asks it to simulate
    // the options of a decision before the decision goes to its pilot. The pilot chooses; this only reports what the
    // rollouts found, with the same machinery, budget and evaluator as a searching seat.

    /** This seat's value on each seed of the last search, by candidate (NaN: not played on that seed). */
    private double[][] lastVal;

    /**
     * Each candidate's facts from the last search: its mean simulated chance to win and the seeds it was played on, and,
     * but for the highest, how far below the highest it came on the seeds both were played on, with that gap's standard
     * error. Null for a candidate no seed could simulate.
     */
    private JsonObject[] factsOfLastSearch(int n) {
        JsonObject[] out = new JsonObject[n];
        if (lastVal == null || lastVal.length != n) {
            return out;
        }
        double[] mean = new double[n];
        int[] ok = new int[n];
        int best = -1;
        for (int i = 0; i < n; i++) {
            double sum = 0;
            for (double v : lastVal[i]) {
                if (!Double.isNaN(v)) {
                    sum += v;
                    ok[i]++;
                }
            }
            mean[i] = ok[i] > 0 ? sum / ok[i] : Double.NaN;
            if (ok[i] > 0 && (best < 0 || mean[i] > mean[best])) {
                best = i;
            }
        }
        for (int i = 0; i < n; i++) {
            if (ok[i] == 0) {
                continue;
            }
            JsonObject f = new JsonObject();
            f.addProperty("win", Math.round(mean[i] * 1e4) / 1e4);
            f.addProperty("samples", ok[i]);
            StringBuilder shown = new StringBuilder(pct(mean[i])).append(" over ").append(ok[i])
                    .append(ok[i] == 1 ? " sample" : " samples");
            if (i == best) {
                f.addProperty("best", true);
                shown.append(", the highest");
            } else {
                double[] g = pairedGain(lastVal[best], lastVal[i]);
                if (!Double.isNaN(g[0])) {
                    f.addProperty("behind", Math.round(g[0] * 1e4) / 1e4);
                    shown.append(", ").append(points(g[0]));
                    if (!Double.isNaN(g[1])) {
                        f.addProperty("behind_se", Math.round(g[1] * 1e4) / 1e4);
                        // Two seeds that happen to agree give an SE of zero: the pilot sees an SE only from three on
                        if (pairedSeeds(lastVal[best], lastVal[i]) >= 3) {
                            shown.append(" ± ").append(points(g[1]));
                        }
                    }
                    shown.append(" points below the highest");
                }
            }
            f.addProperty("shown", shown.toString());
            out[i] = f;
        }
        return out;
    }

    private static int pairedSeeds(double[] a, double[] b) {
        int k = 0;
        for (int r = 0; r < a.length; r++) {
            if (!Double.isNaN(a[r]) && !Double.isNaN(b[r])) {
                k++;
            }
        }
        return k;
    }

    private static String pct(double p) {
        return String.format(java.util.Locale.ROOT, "%.0f%%", 100 * p);
    }

    private static String points(double p) {
        return String.format(java.util.Locale.ROOT, "%.1f", 100 * p);
    }

    /** The facts of candidates standing for options (candidate i for option optionOf[i]), by option index. */
    private JsonObject[] factsFor(List<Candidate> cands, List<Integer> optionOf, int options, Kind kind) {
        JsonObject[] out = new JsonObject[options];
        if (cands.size() < 2) {
            return out;
        }
        long start = System.nanoTime();
        lastVal = null;
        search(cands, kind);
        JsonObject[] f = factsOfLastSearch(cands.size());
        for (int i = 0; i < cands.size(); i++) {
            out[optionOf.get(i)] = f[i];
        }
        stats.factDecisions++;
        stats.factNanos += System.nanoTime() - start;
        return out;
    }

    /**
     * Facts for a priority decision: each play, by its index in {@code plays}, and passing, at index {@code plays.size()}.
     * A play is simulated as a searching seat simulates it: with the modes and targets Forge's AI chooses where the AI
     * approves the play, else with the first of the search's own choices of them; then every seat plays on by the
     * heuristic to the end of the turn. A play the AI does not approve with X in its cost, one whose cost the AI will not
     * pay, and those past the candidate cap (the AI's approved plays first) get none. The plays are left as given.
     */
    JsonObject[] playFacts(List<SpellAbility> plays) {
        JsonObject[] out = new JsonObject[plays.size() + 1];
        newTurn();
        if (searchesThisTurn >= cfg.maxSearchesPerTurn) {
            stats.cappedTurns++;
            return out;
        }
        saStates.clear();
        leader = null;
        Map<SpellAbility, SaState> asGiven = new java.util.IdentityHashMap<>();
        for (SpellAbility sa : plays) {
            asGiven.computeIfAbsent(sa, SaState::new);
        }
        try {
            List<Candidate> approved = new ArrayList<>();
            List<Integer> approvedAt = new ArrayList<>();
            List<Candidate> others = new ArrayList<>();
            List<Integer> othersAt = new ArrayList<>();
            for (int k = 0; k < plays.size(); k++) {
                SpellAbility sa = plays.get(k);
                if (sa.isLandAbility()) {
                    approved.add(Candidate.play(sa, false));
                    approvedAt.add(k);
                    continue;
                }
                if (costDeclined(sa)) {
                    stats.skip("facts: a cost Forge's AI declines to pay");
                    continue;
                }
                AiPlayDecision d;
                try {
                    d = getAi().canPlaySa(sa);
                } catch (RuntimeException e) {
                    continue;
                }
                if (d == AiPlayDecision.WillPlay) {
                    keepState(sa);
                    approved.add(Candidate.play(sa, true));
                    approvedAt.add(k);
                } else if (sa.costHasManaX()) {
                    if (!cfg.searchXSpells) {
                        stats.skip("facts: a play with X in its cost Forge's AI does not approve");
                    } else {
                        keepState(sa);
                        List<Candidate> xc = xPlayCandidates(sa);
                        if (!xc.isEmpty()) {
                            others.add(xc.get(0));
                            othersAt.add(k);
                        } else {
                            stats.skip("facts: a play with X in its cost with no affordable X");
                        }
                    }
                } else if (sa.getApi() == ApiType.Charm || needsTargets(sa)) {
                    keepState(sa);
                    List<Candidate> ex = choices(sa, false);
                    if (!ex.isEmpty()) {
                        others.add(ex.get(0));
                        othersAt.add(k);
                    }
                } else {
                    others.add(Candidate.play(sa, false));
                    othersAt.add(k);
                }
            }
            List<Candidate> cands = new ArrayList<>();
            List<Integer> optionOf = new ArrayList<>();
            cands.add(Candidate.pass());
            optionOf.add(plays.size());
            for (int g = 0; g < 2; g++) {
                List<Candidate> group = g == 0 ? approved : others;
                List<Integer> at = g == 0 ? approvedAt : othersAt;
                for (int i = 0; i < group.size() && cands.size() < cfg.maxCandidates; i++) {
                    cands.add(group.get(i));
                    optionOf.add(at.get(i));
                }
            }
            if (cands.size() < 2) {
                return out;
            }
            searchesThisTurn++;
            stats.kind(Kind.PRIORITY).seen++;
            return factsFor(cands, optionOf, out.length, Kind.PRIORITY);
        } finally {
            for (SaState st : asGiven.values()) {
                try {
                    st.restore();
                } catch (RuntimeException ignored) {
                    // left as the search left it
                }
            }
            saStates.clear();
        }
    }

    /**
     * Facts for a "you may cast" offer resolving on top of the stack: each offered card, by its index in {@code cards},
     * cast as the offer resolves again in a copy; and declining, at index {@code cards.size()}, when it may be declined.
     */
    JsonObject[] offerFacts(List<Card> cards, boolean declinable, SpellAbility sa) {
        JsonObject[] out = new JsonObject[cards.size() + (declinable ? 1 : 0)];
        stats.kind(Kind.OFFER).seen++;
        if (!offerResolving(sa)) {
            return out;
        }
        List<Candidate> cands = new ArrayList<>();
        List<Integer> optionOf = new ArrayList<>();
        if (declinable) {
            cands.add(Candidate.offer(null));
            optionOf.add(cards.size());
        }
        for (int k = 0; k < cards.size() && cands.size() < cfg.maxCandidates; k++) {
            cands.add(Candidate.offer(cards.get(k)));
            optionOf.add(k);
        }
        return factsFor(cands, optionOf, out.length, Kind.OFFER);
    }

    /** Facts for an optional trigger resolving on top of the stack: yes at index 0, no at index 1. */
    JsonObject[] triggerFacts(forge.game.trigger.WrappedAbility wrapper) {
        JsonObject[] out = new JsonObject[2];
        stats.kind(Kind.TRIGGER).seen++;
        if (game.getStack().isEmpty() || game.getStack().peekAbility() != wrapper) {
            stats.skip("facts: an optional trigger not on top of the stack");
            return out;
        }
        newTurn();
        if (searchesThisTurn >= cfg.maxSearchesPerTurn) {
            stats.cappedTurns++;
            return out;
        }
        searchesThisTurn++;
        return factsFor(List.of(Candidate.trigger(false), Candidate.trigger(true)), List.of(1, 0), 2, Kind.TRIGGER);
    }

    /**
     * Facts for keeping the opening hand (index 0) or taking a mulligan (index 1), each played through this seat's first
     * turns as a searching seat plays them. None when keeping means putting cards on the bottom, which is not simulated.
     */
    JsonObject[] mulliganFacts(Player firstPlayer, int cardsToReturn) {
        JsonObject[] out = new JsonObject[2];
        mulliganFirst = firstPlayer;
        stats.kind(Kind.MULLIGAN).seen++;
        if (cardsToReturn > 0) {
            return out;
        }
        return factsFor(List.of(Candidate.mulligan(true), Candidate.mulligan(false)), List.of(0, 1), 2, Kind.MULLIGAN);
    }

    /** Complete result of one search call: candidate means, race status, top gap, gain over heuristic, and facts. */
    static final class SearchOutcome {
        final Kind kind;
        final List<Candidate> candidates;
        final int chosenIndex;
        final boolean decided;
        final boolean unresolved;
        final double topGap;
        final double bestGain;
        final double[] means;
        final JsonObject[] facts;
        final boolean trivialTie;

        SearchOutcome(Kind kind, List<Candidate> candidates, int chosenIndex, boolean decided, boolean unresolved,
                double topGap, double bestGain, double[] means, JsonObject[] facts, boolean trivialTie) {
            this.kind = kind;
            this.candidates = candidates;
            this.chosenIndex = chosenIndex;
            this.decided = decided;
            this.unresolved = unresolved;
            this.topGap = topGap;
            this.bestGain = bestGain;
            this.means = means;
            this.facts = facts;
            this.trivialTie = trivialTie;
        }

        Candidate chosen() {
            return candidates.get(Math.max(0, Math.min(chosenIndex, candidates.size() - 1)));
        }

        double chosenMean() {
            int idx = Math.max(0, Math.min(chosenIndex, means.length - 1));
            return means[idx];
        }
    }

    /** Simulated combat facts projected onto a grouped declare_attackers or declare_blockers frame. */
    static final class CombatFacts {
        final JsonObject[] optionFacts;
        final JsonArray planFacts;
        final String summary;
        final SearchOutcome outcome;

        CombatFacts(JsonObject[] optionFacts, JsonArray planFacts, String summary, SearchOutcome outcome) {
            this.optionFacts = optionFacts;
            this.planFacts = planFacts;
            this.summary = summary;
            this.outcome = outcome;
        }
    }

    /**
     * Facts for declaring attackers: simulates attack plans with {@link Kind#ATTACK} and projects them onto the grouped
     * {@code declare_attackers} options. For a single attacker, each legal option is simulated directly; for multiple
     * attackers, whole-combat plans ({@link #attackCandidates}) are simulated and max-marginally projected onto each
     * creature's options alongside a whole-plan summary.
     */
    CombatFacts attackFacts(Player attacker, Combat combat, List<Card> optAttacker, List<GameEntity> optDefender) {
        if (optAttacker.isEmpty()) {
            return new CombatFacts(new JsonObject[0], new JsonArray(), null, null);
        }
        long start = System.nanoTime();
        Map<Card, GameEntity> heuristic;
        try {
            super.declareAttackers(attacker, combat);
            heuristic = planOf(combat);
        } finally {
            combat.clearAttackers();
        }
        Set<Card> distinctAttackers = new java.util.LinkedHashSet<>(optAttacker);
        List<Candidate> cands;
        if (distinctAttackers.size() == 1) {
            cands = singleAttackerCandidates(optAttacker, optDefender, heuristic);
        } else {
            cands = attackCandidates(attacker, heuristic);
        }
        if (cands.size() < 2) {
            return new CombatFacts(new JsonObject[optAttacker.size()], new JsonArray(), null, null);
        }
        stats.kind(Kind.ATTACK).seen++;
        lastVal = null;
        search(cands, Kind.ATTACK);
        stats.factDecisions++;
        stats.factNanos += System.nanoTime() - start;
        return projectAttackFacts(lastOutcome, optAttacker, optDefender);
    }

    private List<Candidate> singleAttackerCandidates(List<Card> optAttacker, List<GameEntity> optDefender,
            Map<Card, GameEntity> heuristic) {
        List<Candidate> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        Card sole = optAttacker.get(0);
        GameEntity hDef = heuristic.get(sole);
        addPlan(out, seen, heuristic, hDef == null ? "no attack" : "attack " + hDef.getName());
        for (int i = 0; i < optAttacker.size() && out.size() < cfg.maxCandidates; i++) {
            GameEntity d = optDefender.get(i);
            Map<Card, GameEntity> plan = new LinkedHashMap<>();
            if (d != null) {
                plan.put(sole, d);
            }
            addPlan(out, seen, plan, d == null ? "no attack" : "attack " + d.getName());
        }
        return out;
    }

    /** Project an already-computed {@link Kind#ATTACK} {@link SearchOutcome} onto declare_attackers options (zero extra rollouts). */
    static CombatFacts projectAttackFacts(SearchOutcome outcome, List<Card> optAttacker, List<GameEntity> optDefender) {
        JsonObject[] optFacts = new JsonObject[optAttacker.size()];
        JsonArray planFacts = new JsonArray();
        if (outcome == null || outcome.facts == null) {
            return new CombatFacts(optFacts, planFacts, null, outcome);
        }
        Set<Card> distinct = new java.util.LinkedHashSet<>(optAttacker);
        boolean multi = distinct.size() > 1;
        for (int i = 0; i < optAttacker.size(); i++) {
            Card c = optAttacker.get(i);
            GameEntity d = optDefender.get(i);
            int bestK = -1;
            double bestMean = Double.NEGATIVE_INFINITY;
            for (int k = 0; k < outcome.candidates.size(); k++) {
                if (outcome.facts[k] == null || Double.isNaN(outcome.means[k])) {
                    continue;
                }
                Map<Card, GameEntity> plan = outcome.candidates.get(k).attack;
                if (plan == null) {
                    continue;
                }
                if (java.util.Objects.equals(plan.get(c), d) && outcome.means[k] > bestMean) {
                    bestMean = outcome.means[k];
                    bestK = k;
                }
            }
            if (bestK >= 0) {
                JsonObject f = outcome.facts[bestK].deepCopy();
                if (multi) {
                    String planLabel = outcome.candidates.get(bestK).label;
                    f.addProperty("plan", planLabel);
                    f.addProperty("shown", f.get("shown").getAsString() + "; via " + planLabel);
                }
                optFacts[i] = f;
            }
        }
        String summary = buildCombatPlanSummary("Simulated attack plans", outcome, planFacts, multi);
        return new CombatFacts(optFacts, planFacts, multi ? summary : null, outcome);
    }

    /**
     * Facts for declaring blockers: simulates block plans with {@link Kind#BLOCK} and projects them onto the grouped
     * {@code declare_blockers} options. For a single blocker, individual attacker blocks are included up to the candidate cap.
     */
    CombatFacts blockFacts(Player defender, Combat combat, List<Card> optBlocker, List<Card> optAttacker) {
        if (optBlocker.isEmpty() || combat == null) {
            return new CombatFacts(new JsonObject[0], new JsonArray(), null, null);
        }
        long start = System.nanoTime();
        Map<Card, Card> heuristic;
        try {
            super.declareBlockers(defender, combat);
            heuristic = blocksOf(combat, defender);
        } finally {
            setBlocks(combat, defender, Collections.emptyMap());
        }
        List<Candidate> cands = blockCandidates(defender, combat, heuristic);
        Set<Card> distinctBlockers = new java.util.LinkedHashSet<>(optBlocker);
        if (distinctBlockers.size() == 1) {
            Card sole = optBlocker.get(0);
            Set<String> seen = new HashSet<>();
            for (Candidate c : cands) {
                seen.add(blockKey(c.blocks));
            }
            for (int i = 0; i < optBlocker.size() && cands.size() < cfg.maxCandidates; i++) {
                Card a = optAttacker.get(i);
                Map<Card, Card> plan = new LinkedHashMap<>();
                if (a != null) {
                    plan.put(sole, a);
                }
                if (seen.add(blockKey(plan))) {
                    cands.add(Candidate.block(plan, a == null ? "no blocks" : "block " + a.getName()));
                }
            }
        }
        if (cands.size() < 2) {
            return new CombatFacts(new JsonObject[optBlocker.size()], new JsonArray(), null, null);
        }
        stats.kind(Kind.BLOCK).seen++;
        lastVal = null;
        search(cands, Kind.BLOCK);
        stats.factDecisions++;
        stats.factNanos += System.nanoTime() - start;
        return projectBlockFacts(lastOutcome, optBlocker, optAttacker);
    }

    /** Project an already-computed {@link Kind#BLOCK} {@link SearchOutcome} onto declare_blockers options (zero extra rollouts). */
    static CombatFacts projectBlockFacts(SearchOutcome outcome, List<Card> optBlocker, List<Card> optAttacker) {
        JsonObject[] optFacts = new JsonObject[optBlocker.size()];
        JsonArray planFacts = new JsonArray();
        if (outcome == null || outcome.facts == null) {
            return new CombatFacts(optFacts, planFacts, null, outcome);
        }
        Set<Card> distinct = new java.util.LinkedHashSet<>(optBlocker);
        boolean multi = distinct.size() > 1;
        for (int i = 0; i < optBlocker.size(); i++) {
            Card b = optBlocker.get(i);
            Card a = optAttacker.get(i);
            int bestK = -1;
            double bestMean = Double.NEGATIVE_INFINITY;
            for (int k = 0; k < outcome.candidates.size(); k++) {
                if (outcome.facts[k] == null || Double.isNaN(outcome.means[k])) {
                    continue;
                }
                Map<Card, Card> plan = outcome.candidates.get(k).blocks;
                if (plan == null) {
                    continue;
                }
                if (java.util.Objects.equals(plan.get(b), a) && outcome.means[k] > bestMean) {
                    bestMean = outcome.means[k];
                    bestK = k;
                }
            }
            if (bestK >= 0) {
                JsonObject f = outcome.facts[bestK].deepCopy();
                if (multi) {
                    String planLabel = outcome.candidates.get(bestK).label;
                    f.addProperty("plan", planLabel);
                    f.addProperty("shown", f.get("shown").getAsString() + "; via " + planLabel);
                }
                optFacts[i] = f;
            }
        }
        String summary = buildCombatPlanSummary("Simulated block plans", outcome, planFacts, multi);
        return new CombatFacts(optFacts, planFacts, multi ? summary : null, outcome);
    }

    private static String buildCombatPlanSummary(String heading, SearchOutcome outcome, JsonArray planFacts, boolean multi) {
        List<Integer> order = new ArrayList<>();
        for (int k = 0; k < outcome.candidates.size(); k++) {
            if (outcome.facts[k] != null && !Double.isNaN(outcome.means[k])) {
                order.add(k);
            }
        }
        if (order.isEmpty()) {
            return null;
        }
        order.sort((a, b) -> Double.compare(outcome.means[b], outcome.means[a]));
        StringBuilder sb = new StringBuilder(heading).append(": ");
        for (int idx = 0; idx < order.size(); idx++) {
            int k = order.get(idx);
            String label = outcome.candidates.get(k).label;
            JsonObject sim = outcome.facts[k].deepCopy();
            String shown = sim.remove("shown").getAsString();
            JsonObject entry = new JsonObject();
            entry.addProperty("label", label);
            entry.addProperty("simulated_win_chance", shown);
            entry.add("sim", sim);
            planFacts.add(entry);
            if (idx > 0) {
                sb.append("; ");
            }
            sb.append(label).append(" (").append(shown).append(")");
        }
        if (multi) {
            sb.append(". Per-option win chances below reflect the best simulated plan containing that choice.");
        }
        return sb.toString();
    }

    private static String blockKey(Map<Card, Card> plan) {
        List<String> ids = new ArrayList<>();
        for (Map.Entry<Card, Card> e : plan.entrySet()) {
            ids.add(e.getKey().getId() + ">" + e.getValue().getId());
        }
        java.util.Collections.sort(ids);
        return String.join(",", ids);
    }

    /** Project an already-computed {@link Kind#PRIORITY} {@link SearchOutcome} onto {@code LlmPlayerController}'s plays + pass. */
    static JsonObject[] projectPriorityFacts(SearchOutcome outcome, List<SpellAbility> plays) {
        JsonObject[] out = new JsonObject[plays.size() + 1];
        if (outcome == null || outcome.facts == null) {
            return out;
        }
        Map<String, Integer> keyToOption = new java.util.HashMap<>();
        for (int k = 0; k < plays.size(); k++) {
            keyToOption.putIfAbsent(saKey(plays.get(k)), k);
        }
        double[] bestMean = new double[out.length];
        Arrays.fill(bestMean, Double.NEGATIVE_INFINITY);
        for (int i = 0; i < outcome.candidates.size(); i++) {
            if (outcome.facts[i] == null || Double.isNaN(outcome.means[i])) {
                continue;
            }
            Candidate c = outcome.candidates.get(i);
            int optIdx = c.isPass() ? plays.size() : (c.sa != null ? keyToOption.getOrDefault(saKey(c.sa), -1) : -1);
            if (optIdx >= 0 && outcome.means[i] > bestMean[optIdx]) {
                bestMean[optIdx] = outcome.means[i];
                out[optIdx] = outcome.facts[i].deepCopy();
            }
        }
        return out;
    }

    /** Project an already-computed {@link Kind#OFFER} {@link SearchOutcome} onto offered cards + optional decline. */
    static JsonObject[] projectOfferFacts(SearchOutcome outcome, List<Card> cards, boolean declinable) {
        JsonObject[] out = new JsonObject[cards.size() + (declinable ? 1 : 0)];
        if (outcome == null || outcome.facts == null) {
            return out;
        }
        for (int i = 0; i < outcome.candidates.size(); i++) {
            if (outcome.facts[i] == null) {
                continue;
            }
            Card offer = outcome.candidates.get(i).offer;
            if (offer == null) {
                if (declinable) {
                    out[cards.size()] = outcome.facts[i].deepCopy();
                }
            } else {
                for (int k = 0; k < cards.size(); k++) {
                    if (cards.get(k) == offer) {
                        out[k] = outcome.facts[i].deepCopy();
                        break;
                    }
                }
            }
        }
        return out;
    }

    /** Project an already-computed {@link Kind#TRIGGER} {@link SearchOutcome} onto yes (0) and no (1). */
    static JsonObject[] projectTriggerFacts(SearchOutcome outcome) {
        JsonObject[] out = new JsonObject[2];
        if (outcome == null || outcome.facts == null) {
            return out;
        }
        for (int i = 0; i < outcome.candidates.size(); i++) {
            if (outcome.facts[i] != null) {
                out[outcome.candidates.get(i).answer ? 0 : 1] = outcome.facts[i].deepCopy();
            }
        }
        return out;
    }

    // ---- Reusable evaluation entry points for HybridPlayerController ---------------------------------------------

    static final class PriorityEval {
        final boolean searched;
        final List<SpellAbility> heuristic;
        final List<Candidate> candidates;
        final int best;
        final SearchOutcome outcome;

        PriorityEval(boolean searched, List<SpellAbility> heuristic, List<Candidate> candidates, int best, SearchOutcome outcome) {
            this.searched = searched;
            this.heuristic = heuristic;
            this.candidates = candidates;
            this.best = best;
            this.outcome = outcome;
        }
    }

    PriorityEval evaluatePriority() {
        syncState();
        sampleScores();
        PhaseType phase = game.getPhaseHandler().getPhase();
        String topTriggerKey = topTriggerKey(phase);
        List<SpellAbility> heuristic = super.chooseSpellAbilityToPlay();
        if (heuristic != null && heuristic.size() > 1) {
            stats.unsearched++;
            clearPassLatches();
            return new PriorityEval(false, heuristic, List.of(), 0, null);
        }
        SpellAbility h = heuristic == null || heuristic.isEmpty() ? null : heuristic.get(0);
        if (cfg.tacticalGating && h == null) {
            if (passedStateKeys.contains(lastStateKey)
                    || (topTriggerKey != null && passedTriggerKeys.contains(topTriggerKey))
                    || hasNoQuickPlays()) {
                stats.gatedPasses++;
                passedStateKeys.add(lastStateKey);
                return new PriorityEval(false, null, List.of(), 0, null);
            }
        }
        stats.kind(Kind.PRIORITY).seen++;
        List<Candidate> cands = priorityCandidates(h, null, false);
        if (cands.size() < 2) {
            stats.single++;
            restoreStates();
            if (h == null) {
                recordPassLatch(topTriggerKey);
            } else {
                clearPassLatches();
            }
            return new PriorityEval(false, heuristic, cands, 0, null);
        }
        if (searchesThisTurn >= cfg.maxSearchesPerTurn) {
            stats.cappedTurns++;
            restoreStates();
            if (h == null) {
                recordPassLatch(topTriggerKey);
            } else {
                clearPassLatches();
            }
            return new PriorityEval(false, heuristic, cands, 0, null);
        }
        searchesThisTurn++;
        int best;
        try {
            best = search(cands, Kind.PRIORITY);
        } finally {
            restoreStates();
        }
        return new PriorityEval(true, heuristic, cands, best, lastOutcome);
    }

    List<SpellAbility> applyPriorityEval(PriorityEval eval) {
        PhaseType phase = game.getPhaseHandler().getPhase();
        String topTriggerKey = topTriggerKey(phase);
        if (!eval.searched || eval.best <= 0) {
            if (eval.heuristic == null || eval.heuristic.isEmpty()) {
                recordPassLatch(topTriggerKey);
            } else {
                clearPassLatches();
            }
            return eval.heuristic;
        }
        Candidate c = eval.candidates.get(eval.best);
        if (c.isPass()) {
            recordPassLatch(topTriggerKey);
            return null;
        }
        if (c.aims != null || c.modes != null || c.xPaid != null) {
            choose(c);
        } else if (c.approved) {
            try {
                getAi().canPlaySa(c.sa);
            } catch (RuntimeException ignored) {
                // played as it stands
            }
        }
        clearPassLatches();
        lastChosenKey = saKey(c.sa);
        List<SpellAbility> out = new ArrayList<>();
        out.add(c.sa);
        return out;
    }

    static final class AttackEval {
        final boolean searched;
        final Map<Card, GameEntity> heuristic;
        final List<Candidate> candidates;
        final int best;
        final SearchOutcome outcome;

        AttackEval(boolean searched, Map<Card, GameEntity> heuristic, List<Candidate> candidates, int best, SearchOutcome outcome) {
            this.searched = searched;
            this.heuristic = heuristic;
            this.candidates = candidates;
            this.best = best;
            this.outcome = outcome;
        }
    }

    AttackEval evaluateAttack(Player attacker, Combat combat) {
        Map<Card, GameEntity> heuristic;
        try {
            super.declareAttackers(attacker, combat);
            heuristic = planOf(combat);
        } finally {
            combat.clearAttackers();
        }
        stats.kind(Kind.ATTACK).seen++;
        List<Candidate> cands = attackCandidates(attacker, heuristic);
        if (cands.size() < 2) {
            stats.single++;
            return new AttackEval(false, heuristic, cands, 0, null);
        }
        int best = search(cands, Kind.ATTACK);
        return new AttackEval(true, heuristic, cands, best, lastOutcome);
    }

    void applyAttackEval(AttackEval eval, Combat combat) {
        Map<Card, GameEntity> chosen = (eval.searched && eval.best > 0)
                ? eval.candidates.get(eval.best).attack : eval.heuristic;
        combat.clearAttackers();
        for (Map.Entry<Card, GameEntity> e : chosen.entrySet()) {
            if (CombatUtil.canAttack(e.getKey(), e.getValue())) {
                combat.addAttacker(e.getKey(), e.getValue());
            }
        }
        if (!CombatUtil.validateAttackers(combat)) {
            combat.clearAttackers();
            for (Map.Entry<Card, GameEntity> e : eval.heuristic.entrySet()) {
                combat.addAttacker(e.getKey(), e.getValue());
            }
            stats.fallback("attack broke a rule across creatures");
        }
    }

    static final class BlockEval {
        final boolean searched;
        final Map<Card, Card> heuristic;
        final List<Candidate> candidates;
        final int best;
        final SearchOutcome outcome;

        BlockEval(boolean searched, Map<Card, Card> heuristic, List<Candidate> candidates, int best, SearchOutcome outcome) {
            this.searched = searched;
            this.heuristic = heuristic;
            this.candidates = candidates;
            this.best = best;
            this.outcome = outcome;
        }
    }

    BlockEval evaluateBlocks(Player defender, Combat combat) {
        Map<Card, Card> heuristic;
        try {
            super.declareBlockers(defender, combat);
            heuristic = blocksOf(combat, defender);
        } finally {
            setBlocks(combat, defender, Collections.emptyMap());
        }
        stats.kind(Kind.BLOCK).seen++;
        if (!cfg.searchBlocks) {
            return new BlockEval(false, heuristic, List.of(), 0, null);
        }
        List<Candidate> cands = blockCandidates(defender, combat, heuristic);
        if (cands.size() < 2) {
            stats.single++;
            return new BlockEval(false, heuristic, cands, 0, null);
        }
        int best = search(cands, Kind.BLOCK);
        return new BlockEval(true, heuristic, cands, best, lastOutcome);
    }

    void applyBlockEval(BlockEval eval, Player defender, Combat combat) {
        Map<Card, Card> chosen = (eval.searched && eval.best > 0)
                ? eval.candidates.get(eval.best).blocks : eval.heuristic;
        setBlocks(combat, defender, chosen);
        if (forge.game.combat.CombatUtil.validateBlocks(combat, defender) != null) {
            setBlocks(combat, defender, eval.heuristic);
            stats.fallback("blocks broke a rule across creatures");
        }
    }

    SearchOutcome evaluateOffer(List<Card> cards, boolean declinable, SpellAbility sa, Card heuristicPick) {
        stats.kind(Kind.OFFER).seen++;
        if (!cfg.searchOffers || !offerResolving(sa)) {
            return null;
        }
        List<Candidate> cands = new ArrayList<>();
        cands.add(Candidate.offer(heuristicPick));
        if (heuristicPick != null && declinable) {
            cands.add(Candidate.offer(null));
        }
        for (Card c : cards) {
            if (c != heuristicPick && cands.size() < cfg.maxCandidates) {
                cands.add(Candidate.offer(c));
            }
        }
        if (cands.size() < 2) {
            stats.single++;
            return null;
        }
        search(cands, Kind.OFFER);
        return lastOutcome;
    }

    SearchOutcome evaluateTrigger(forge.game.trigger.WrappedAbility wrapper, boolean heuristicAnswer) {
        stats.kind(Kind.TRIGGER).seen++;
        if (!cfg.searchTriggers) {
            return null;
        }
        if (game.getStack().isEmpty() || game.getStack().peekAbility() != wrapper) {
            stats.skip("an optional trigger not on top of the stack");
            return null;
        }
        newTurn();
        if (searchesThisTurn >= cfg.maxSearchesPerTurn) {
            stats.cappedTurns++;
            return null;
        }
        searchesThisTurn++;
        List<Candidate> cands = List.of(Candidate.trigger(heuristicAnswer), Candidate.trigger(!heuristicAnswer));
        search(cands, Kind.TRIGGER);
        return lastOutcome;
    }

    // ---- Candidates ----------------------------------------------------------------------------------------------

    /** The kinds of decision searched. */
    enum Kind { PRIORITY, ATTACK, OFFER, TRIGGER, BLOCK, MULLIGAN, BOTTOM, COPY_TARGET }

    static final class Candidate {
        final SpellAbility sa;            // a play; null for pass (priority) or for an attack
        final Map<Card, GameEntity> attack; // an attack plan; null for priority candidates
        final boolean approved;           // the heuristic approved the play (and set its targets)
        final String label;
        /** A play's targets chosen here, by the ability that targets (null: the heuristic's, or none needed). */
        Map<SpellAbility, GameObject> aims;
        /** A modal play's modes chosen here (null: the heuristic's, or not modal). */
        List<AbilitySub> modes;
        /** An X-cost play's chosen X value (null: heuristic's or not X-cost). */
        Integer xPaid;
        /** OFFER: the card to cast from the offer, null to decline. */
        Card offer;
        /** TRIGGER: the answer to "you may". */
        boolean answer;
        /** BLOCK: each of this seat's blockers and the attacker it blocks. */
        Map<Card, Card> blocks;
        /** MULLIGAN: keep the hand (true) or take a mulligan (false). */
        Boolean keep;
        /** BOTTOM: the cards of the hand put on the bottom of the library. */
        List<Card> bottom;
        /** COPY_TARGET: the target chosen for a spell copy (chooseNewTargetsForCopy). */
        GameObject copyTarget;

        private Candidate(SpellAbility sa, Map<Card, GameEntity> attack, boolean approved, String label) {
            this.sa = sa;
            this.attack = attack;
            this.approved = approved;
            this.label = label;
        }

        static Candidate pass() {
            return new Candidate(null, null, false, "pass");
        }

        static Candidate play(SpellAbility sa, boolean approved) {
            Card host = sa.getHostCard();
            String name = host != null ? host.getName() : "?";
            String what = sa.isLandAbility() ? "play " + name : (sa.isSpell() ? "cast " + name : "activate " + name);
            return new Candidate(sa, null, approved, what);
        }

        static Candidate playX(SpellAbility sa, int x) {
            Candidate base = play(sa, false);
            Candidate out = new Candidate(sa, null, false, base.label + " (X=" + x + ")");
            out.xPaid = x;
            return out;
        }

        static Candidate withX(Candidate base, int x) {
            Candidate out = new Candidate(base.sa, null, base.approved, base.label + " (X=" + x + ")");
            out.modes = base.modes;
            out.aims = base.aims;
            out.xPaid = x;
            return out;
        }

        /**
         * A play with its modes and targets chosen here: the same play with other modes or at other targets is another
         * candidate.
         */
        static Candidate chosen(SpellAbility sa, List<AbilitySub> modes, Map<SpellAbility, GameObject> aims) {
            StringBuilder label = new StringBuilder(play(sa, false).label);
            if (modes != null) {
                List<String> m = new ArrayList<>();
                for (AbilitySub s : modes) {
                    String d = s.getParamOrDefault("SpellDescription", s.getDescription());
                    m.add(d.length() > 40 ? d.substring(0, 40) : d);
                }
                label.append(": ").append(String.join(" + ", m));
            }
            if (aims != null && !aims.isEmpty()) {
                List<String> t = new ArrayList<>();
                for (GameObject o : aims.values()) {
                    t.add(nameOf(o));
                }
                label.append(" at ").append(String.join(", ", t));
            }
            Candidate out = new Candidate(sa, null, false, label.toString());
            out.modes = modes;
            out.aims = aims;
            return out;
        }

        static Candidate attack(Map<Card, GameEntity> plan, String label) {
            return new Candidate(null, plan, false, label);
        }

        static Candidate offer(Card card) {
            Candidate c = new Candidate(null, null, false, card == null ? "decline the offer" : "cast " + card.getName() + " from the offer");
            c.offer = card;
            return c;
        }

        static Candidate trigger(boolean answer) {
            Candidate c = new Candidate(null, null, false, answer ? "trigger: yes" : "trigger: no");
            c.answer = answer;
            return c;
        }

        static Candidate block(Map<Card, Card> blocks, String label) {
            Candidate c = new Candidate(null, null, false, label);
            c.blocks = blocks;
            return c;
        }

        static Candidate mulligan(boolean keep) {
            Candidate c = new Candidate(null, null, false, keep ? "keep the hand" : "mulligan");
            c.keep = keep;
            return c;
        }

        static Candidate bottom(List<Card> cards) {
            List<String> names = new ArrayList<>();
            for (Card x : cards) {
                names.add(x.getName());
            }
            Candidate c = new Candidate(null, null, false, "bottom " + String.join(", ", names));
            c.bottom = cards;
            return c;
        }

        static Candidate copyTarget(GameObject target) {
            Candidate c = new Candidate(null, null, false, "aim copy at " + nameOf(target));
            c.copyTarget = target;
            return c;
        }

        boolean isPass() {
            return sa == null && attack == null && blocks == null && offer == null && keep == null && bottom == null
                    && copyTarget == null && !label.startsWith("decline") && !label.startsWith("trigger");
        }
    }

    static String nameOf(GameObject e) {
        if (e instanceof Card c) {
            return c.getName() + " (" + c.getController().getName() + ")";
        }
        if (e instanceof SpellAbility s) {
            return (s.getHostCard() != null ? s.getHostCard().getName() : "?") + " on the stack";
        }
        return e instanceof GameEntity g ? g.getName() : "?";
    }

    /** The heuristic's choice first, then passing, then capped whitelisted + approved plays, then others. */
    private List<Candidate> priorityCandidates(SpellAbility heuristic, String heldHeuristicKey, boolean heuristicHeld) {
        saStates.clear();
        leader = null;
        int turn = game.getPhaseHandler().getTurn();
        List<Candidate> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        if (heldHeuristicKey != null) {
            seen.add(heldHeuristicKey);
        }
        List<SpellAbility> approvedPlays = new ArrayList<>();
        if (heuristic == null) {
            out.add(Candidate.pass());
        } else {
            keepState(heuristic);
            out.add(Candidate.play(heuristic, true));
            seen.add(saKey(heuristic));
            out.add(Candidate.pass());
            approvedPlays.add(heuristic);
        }
        List<Candidate> whitelisted = new ArrayList<>();
        List<Candidate> approved = new ArrayList<>();
        // a play the heuristic did not approve, with no choices to make, and each targeted or modal one's first choice
        List<Candidate> first = new ArrayList<>();
        // the other choices: further targets and modes, and other ones for the plays the heuristic approved
        List<Candidate> more = new ArrayList<>();
        for (SpellAbility sa : legalPlays()) {
            String key = saKey(sa);
            if (seen.contains(key) || failedInState.contains(key)) {
                continue;
            }
            seen.add(key);
            if (brain != null && brain.shouldHoldPlay(game, player, sa, brainStats)) {
                continue;
            }
            if (sa.isLandAbility()) {
                approved.add(Candidate.play(sa, false));
                continue;
            }
            if (costDeclined(sa)) {
                stats.skip("its cost is one Forge's AI declines to pay");
                continue;
            }
            boolean isWl = brain != null && brain.isPriorityWhitelisted(sa);
            int hostId = sa.getHostCard() != null ? sa.getHostCard().getId() : -1;
            AiPlayDecision d;
            try {
                d = getAi().canPlaySa(sa);
            } catch (RuntimeException e) {
                continue;
            }
            if (d == AiPlayDecision.WillPlay) {
                keepState(sa);
                Candidate cand = Candidate.play(sa, true);
                if (isWl) {
                    whitelisted.add(cand);
                    brainStats.recordWhitelist(turn, hostId);
                } else {
                    approved.add(cand);
                }
                approvedPlays.add(sa);
            } else if (sa.costHasManaX()) {
                if (!cfg.searchXSpells) {
                    stats.skip("a play with X in its cost Forge's AI does not approve (it chooses X)");
                } else {
                    keepState(sa);
                    List<Candidate> ex = xPlayCandidates(sa);
                    if (!ex.isEmpty()) {
                        first.add(ex.get(0));
                        more.addAll(ex.subList(1, ex.size()));
                    } else {
                        stats.skip("a play with X in its cost with no affordable X");
                    }
                }
            } else if (sa.getApi() == ApiType.Charm || needsTargets(sa)) {
                if (!cfg.searchChoices && !isWl) {
                    stats.skip("a targeted or modal play Forge's AI does not approve");
                    continue;
                }
                keepState(sa);
                List<Candidate> ex = choices(sa, false);
                if (!ex.isEmpty()) {
                    if (isWl) {
                        whitelisted.add(ex.get(0));
                        brainStats.recordWhitelist(turn, hostId);
                    } else {
                        first.add(ex.get(0));
                    }
                    more.addAll(ex.subList(1, ex.size()));
                }
            } else {
                Candidate cand = Candidate.play(sa, false);
                if (isWl) {
                    whitelisted.add(cand);
                    brainStats.recordWhitelist(turn, hostId);
                } else {
                    first.add(cand);
                }
            }
        }
        if (cfg.searchChoices) {
            for (SpellAbility sa : approvedPlays) {
                if (sa.getApi() == ApiType.Charm || needsTargets(sa)) {
                    more.addAll(choices(sa, true));
                }
            }
        }
        // If the heuristic's top play was held by a timing guard, promote the first non-held AI-approved play (e.g. a
        // land drop or ramp spell) ahead of pass so hitting the turn search cap never skips the whole main phase.
        if (heuristicHeld && !approved.isEmpty()) {
            out.add(0, approved.remove(0));
        }
        // Reserve at most half of remaining slots for whitelisted plays before adding approved plays so a large
        // whitelist cannot crowd out basic lands/ramp/AI-approved lines.
        int remainingSlots = Math.max(0, cfg.maxCandidates - out.size());
        int wlQuota = Math.max(1, (remainingSlots + 1) / 2);
        List<Candidate> wlHead = whitelisted.size() > wlQuota ? whitelisted.subList(0, wlQuota) : whitelisted;
        List<Candidate> wlTail = whitelisted.size() > wlQuota ? whitelisted.subList(wlQuota, whitelisted.size()) : Collections.emptyList();
        for (List<Candidate> group : List.of(wlHead, approved, wlTail, first, more)) {
            for (Candidate c : group) {
                boolean choice = c.aims != null || c.modes != null;
                if (out.size() >= cfg.maxCandidates) {
                    if (choice) {
                        stats.choicesOverCap++;
                    }
                    continue;
                }
                out.add(c);
                if (choice) {
                    stats.choiceCandidates++;
                }
            }
        }
        return out;
    }

    /**
     * The modes and targets a play could be made with, as candidates: for a modal play every set of modes it may choose
     * (each mode's targets the top one by {@link #topTargets}); for a targeted one its first targeting part at each of the
     * top {@code cfg.targetsPerPlay} targets, any other part at its top one. For a play the heuristic approved, only
     * choices other than its own. Empty when the play cannot be expanded (counted).
     */
    private List<Candidate> choices(SpellAbility sa, boolean approved) {
        List<Candidate> out = new ArrayList<>();
        try {
            if (sa.getApi() == ApiType.Charm) {
                return modeChoices(sa, approved);
            }
            List<SpellAbility> holders = new ArrayList<>();
            for (SpellAbility a = sa; a != null; a = a.getSubAbility()) {
                if (a.usesTargeting()) {
                    holders.add(a);
                }
            }
            if (holders.isEmpty()) {
                return out;
            }
            for (SpellAbility h : holders) {
                if (h.getMinTargets() > 1) {
                    stats.skip("a play with a part that needs several targets");
                    return out;
                }
                if (h.isDividedAsYouChoose()) {
                    stats.skip("a play that divides its effect among its targets");
                    return out;
                }
            }
            Map<SpellAbility, GameObject> rest = new LinkedHashMap<>();
            for (SpellAbility h : holders.subList(1, holders.size())) {
                List<GameObject> t = topTargets(h, 1);
                if (!t.isEmpty()) {
                    rest.put(h, t.get(0));
                } else if (h.getMinTargets() > 0) {
                    stats.skip("a targeted play with a part that has no target");
                    return out;
                }
            }
            SpellAbility head = holders.get(0);
            GameObject own = approved && head.getTargets() != null && !head.getTargets().isEmpty()
                    ? head.getTargets().get(0) : null;
            int k = Math.max(1, cfg.targetsPerPlay);
            for (GameObject t : topTargets(head, k + 1)) {
                if (out.size() >= k) {
                    break;
                }
                if (t == own) {
                    continue;
                }
                Map<SpellAbility, GameObject> aims = new LinkedHashMap<>();
                aims.put(head, t);
                aims.putAll(rest);
                out.add(Candidate.chosen(sa, null, aims));
            }
            if (out.isEmpty() && !approved) {
                stats.skip("a targeted play with no target");
            }
        } catch (RuntimeException e) {
            stats.skip("a targeted or modal play whose choices could not be listed");
        }
        return out;
    }

    private List<Candidate> modeChoices(SpellAbility sa, boolean approved) {
        List<Candidate> out = new ArrayList<>();
        if (sa.hasParam("CanRepeatModes") || sa.hasParam("Random") || sa.hasParam("Chooser")) {
            stats.skip("a modal play whose modes are not chosen once each by its controller");
            return out;
        }
        Card host = sa.getHostCard();
        List<AbilitySub> modes = forge.game.ability.effects.CharmEffect.makePossibleOptions(sa);
        int num;
        int min;
        if (sa.isEntwine()) {
            // An entwined spell must legally choose every mode; if any mode is unavailable, drop the candidate.
            int totalModes = sa.getAdditionalAbilityList("Choices").size();
            if (totalModes < 1 || modes.size() < totalModes) {
                return out;
            }
            num = modes.size();
            min = modes.size();
        } else {
            num = forge.game.ability.AbilityUtils.calculateAmount(host, sa.getParamOrDefault("CharmNum", "1"), sa);
            num = Math.min(num, modes.size());
            min = sa.hasParam("MinCharmNum")
                    ? forge.game.ability.AbilityUtils.calculateAmount(host, sa.getParam("MinCharmNum"), sa) : num;
        }
        if (num < 1 || min > modes.size()) {
            return out;
        }
        Set<String> own = approved && sa.getChosenList() != null ? modeKey(sa.getChosenList()) : null;
        for (List<AbilitySub> combo : combinations(modes, num, cfg.maxCandidates)) {
            if (own != null && own.equals(modeKey(combo))) {
                continue;
            }
            Map<SpellAbility, GameObject> aims = new LinkedHashMap<>();
            boolean ok = true;
            for (AbilitySub m : combo) {
                m.setActivatingPlayer(player);
                for (SpellAbility a = m; a != null && ok; a = a.getSubAbility()) {
                    if (!a.usesTargeting()) {
                        continue;
                    }
                    if (a.getMinTargets() > 1 || a.isDividedAsYouChoose()) {
                        ok = false;
                        break;
                    }
                    List<GameObject> t = topTargets(a, 1);
                    if (!t.isEmpty()) {
                        aims.put(a, t.get(0));
                    } else if (a.getMinTargets() > 0) {
                        ok = false;
                    }
                }
            }
            if (ok) {
                out.add(Candidate.chosen(sa, combo, aims));
            } else {
                stats.skip("a mode with a part that needs several targets, or none there");
            }
        }
        return out;
    }

    private static Set<String> modeKey(List<AbilitySub> modes) {
        Set<String> out = new HashSet<>();
        for (AbilitySub m : modes) {
            out.add(m.getParamOrDefault("SpellDescription", m.getDescription()));
        }
        return out;
    }

    /** The sets of {@code k} of the items, in order, at most {@code limit} of them. */
    static <T> List<List<T>> combinations(List<T> items, int k, int limit) {
        List<List<T>> out = new ArrayList<>();
        int n = items.size();
        if (k < 1 || k > n) {
            return out;
        }
        int[] idx = new int[k];
        for (int i = 0; i < k; i++) {
            idx[i] = i;
        }
        while (out.size() < limit) {
            List<T> c = new ArrayList<>();
            for (int i : idx) {
                c.add(items.get(i));
            }
            out.add(c);
            int i = k - 1;
            while (i >= 0 && idx[i] == n - k + i) {
                i--;
            }
            if (i < 0) {
                break;
            }
            idx[i]++;
            for (int j = i + 1; j < k; j++) {
                idx[j] = idx[j - 1] + 1;
            }
        }
        return out;
    }

    /** The opponent the evaluator has ahead, for this decision (a cheap pre-score of player targets). */
    private Player leader;

    /**
     * A cheap pre-score of one targeting part's legal targets, best first: the opponents' most valuable card (Forge's
     * card evaluation; a spell on the stack by its mana value), this seat's own, the opponent the evaluator has ahead,
     * this seat itself, then the next of each. Whether the effect helps or harms is left to the rollouts.
     */
    private List<GameObject> topTargets(SpellAbility a, int k) {
        List<GameObject> theirs = new ArrayList<>();
        List<GameObject> mine = new ArrayList<>();
        List<GameObject> opps = new ArrayList<>();
        GameObject self = null;
        Card equipHost = (a.getApi() == ApiType.Attach && a.getHostCard() != null && a.getHostCard().isEquipment())
                ? a.getHostCard() : null;
        GameEntity alreadyAttached = equipHost != null ? equipHost.getAttachedTo() : null;
        boolean pureCounter = a.getApi() == ApiType.Counter
                && !"Hand".equalsIgnoreCase(a.getParam("Destination"));
        try {
            for (GameEntity e : a.getTargetRestrictions().getAllCandidates(a, false)) {
                if (alreadyAttached != null && e.equals(alreadyAttached)) {
                    continue;
                }
                if (e instanceof Player p) {
                    if (p.equals(player)) {
                        self = p;
                    } else {
                        opps.add(p);
                    }
                } else if (e instanceof Card c) {
                    (player.isOpponentOf(c.getController()) ? theirs : mine).add(c);
                }
            }
            for (forge.game.spellability.SpellAbilityStackInstance si : game.getStack()) {
                SpellAbility s = si.getSpellAbility();
                if (s != null && a.canTarget(s)) {
                    if (pureCounter && !player.isOpponentOf(s.getActivatingPlayer())) {
                        continue;
                    }
                    (player.isOpponentOf(s.getActivatingPlayer()) ? theirs : mine).add(s);
                }
            }
        } catch (RuntimeException e) {
            return List.of();
        }
        java.util.Comparator<GameObject> byValue = (x, y) -> Integer.compare(targetValue(a, y), targetValue(a, x));
        theirs.sort(byValue);
        mine.sort(byValue);
        Player lead = leader();
        opps.sort((x, y) -> Boolean.compare(!x.equals(lead), !y.equals(lead)));
        List<GameObject> out = new ArrayList<>();
        int rounds = Math.max(Math.max(theirs.size(), mine.size()), Math.max(opps.size(), 1));
        for (int i = 0; i < rounds && out.size() < k; i++) {
            if (i < theirs.size()) {
                out.add(theirs.get(i));
            }
            if (i < mine.size()) {
                out.add(mine.get(i));
            }
            if (i < opps.size()) {
                out.add(opps.get(i));
            }
            if (i == 0 && self != null) {
                out.add(self);
            }
        }
        return out.size() > k ? new ArrayList<>(out.subList(0, k)) : out;
    }

    /**
     * Proposes bounded candidate X values for an unapproved mana-X play: max affordable X, plus a lethal or
     * board-relevant X (or half-max for large X) when distinct, capped at 2 X values so candidate count stays clean.
     */
    private List<Integer> xCandidates(SpellAbility sa) {
        if (sa == null || sa.getPayCosts() == null) {
            return List.of();
        }
        CostPartMana cpm = sa.getPayCosts().getCostMana();
        if (cpm == null || cpm.getAmountOfX() <= 0) {
            return List.of();
        }
        try {
            sa.setActivatingPlayer(player);
            int minX = Math.max(1, cpm.getXMin());
            int leftover = ComputerUtilMana.determineLeftoverMana(sa, player, false);
            Card host = sa.getHostCard();
            if (host != null && host.hasKeyword("Improvise")) {
                for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
                    if (!c.isTapped() && c.isArtifact() && !c.isLand() && ComputerUtilMana.getAIPlayableMana(c).isEmpty()) {
                        leftover++;
                    }
                }
            }
            if (host != null && host.hasKeyword("Convoke")) {
                for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
                    if (!c.isTapped() && c.isCreature() && ComputerUtilMana.getAIPlayableMana(c).isEmpty()) {
                        leftover++;
                    }
                }
            }
            int maxX = leftover / cpm.getAmountOfX();
            if (maxX < minX) {
                return List.of();
            }
            Set<Integer> xs = new LinkedHashSet<>();
            xs.add(maxX);
            ApiType api = sa.getApi();
            if (api == ApiType.DealDamage || api == ApiType.LoseLife || api == ApiType.DamageAll) {
                int minOppLife = Integer.MAX_VALUE;
                int maxOppTough = 0;
                for (Player opp : player.getOpponents()) {
                    if (!opp.isInGame()) {
                        continue;
                    }
                    minOppLife = Math.min(minOppLife, opp.getLife());
                    for (Card c : opp.getCreaturesInPlay()) {
                        maxOppTough = Math.max(maxOppTough, c.getNetToughness());
                    }
                }
                if (minOppLife >= minX && minOppLife < maxX) {
                    xs.add(minOppLife);
                } else if (maxOppTough >= minX && maxOppTough < maxX) {
                    xs.add(maxOppTough);
                }
            } else if (maxX >= 4) {
                int half = Math.max(minX, maxX / 2);
                if (half < maxX) {
                    xs.add(half);
                }
            }
            return new ArrayList<>(xs);
        } catch (RuntimeException ignored) {
            return List.of();
        }
    }

    /** Candidates for an unapproved mana-X play, pairing bounded X values with target/mode choices when needed. */
    private List<Candidate> xPlayCandidates(SpellAbility sa) {
        List<Integer> xs = xCandidates(sa);
        if (xs.isEmpty()) {
            return List.of();
        }
        List<Candidate> out = new ArrayList<>();
        SaState saved = saStates.get(sa);
        try {
            for (int x : xs) {
                sa.setXManaCostPaid(x);
                if (sa.getApi() == ApiType.Charm || needsTargets(sa)) {
                    if (!cfg.searchChoices) {
                        continue;
                    }
                    for (Candidate base : choices(sa, false)) {
                        out.add(Candidate.withX(base, x));
                    }
                } else {
                    out.add(Candidate.playX(sa, x));
                }
            }
        } finally {
            if (saved != null) {
                saved.restore();
            }
        }
        return out;
    }

    private Player leader() {
        if (leader != null) {
            return leader;
        }
        leader = leader(game.getPlayers());
        return leader;
    }

    /** The living opponent the evaluator rates highest now (LearnedEval when loaded, else Forge's GameStateEvaluator). */
    Player leader(Collection<Player> opponents) {
        Player best = null;
        double bestScore = Double.NEGATIVE_INFINITY;
        try {
            double[] s = cfg.learned != null
                    ? SearchEval.learned(game, cfg.learned, player)
                    : SearchEval.scores(game, cfg.extraTurnValue);
            for (Player o : opponents) {
                if (o == null || !o.isInGame() || !o.isOpponentOf(player)) {
                    continue;
                }
                int i = SearchEval.indexOf(game, o);
                if (i >= 0 && i < s.length && !Double.isNaN(s[i]) && s[i] > bestScore) {
                    bestScore = s[i];
                    best = o;
                }
            }
        } catch (RuntimeException ignored) {
            // no leader: opponents keep their order
        }
        return best;
    }

    /**
     * Sign of {@link DeckBrain#targetValueBonus} on our own cards for targeting ability {@code a}:
     * +1 for beneficial/graveyard/copy effects, -1 for destructive/harmful effects so high-value synergy pieces
     * are not prioritized as targets of our own removal or counterspells.
     */
    private static int targetBonusSign(SpellAbility a, GameObject target) {
        if (a == null) return 0;
        ApiType api = a.getApi();
        if (a.isCurse() || api == ApiType.Destroy || api == ApiType.DealDamage || api == ApiType.Counter
                || api == ApiType.Debuff || api == ApiType.LoseLife || api == ApiType.Sacrifice) {
            return -1;
        }
        if (api == ApiType.ChangeZone) {
            if (target instanceof Card c && c.isInPlay()) {
                String dest = a.getParamOrDefault("Destination", "");
                // Bouncing/exiling our own battlefield permanent is generally harmful unless flicker/reanimate
                if ("Exile".equalsIgnoreCase(dest) || "Graveyard".equalsIgnoreCase(dest) || "Library".equalsIgnoreCase(dest)) {
                    return -1;
                }
                return 0;
            }
            // Targeting our own graveyard/exile/library (e.g. Mizzix's Mastery, Surge to Victory, reanimation) is beneficial
            return 1;
        }
        if (api == ApiType.Pump || api == ApiType.CopySpellAbility || api == ApiType.CopyPermanent
                || api == ApiType.Play || api == ApiType.Attach || api == ApiType.PutCounter
                || api == ApiType.Untap || api == ApiType.Protection || api == ApiType.Regenerate) {
            return 1;
        }
        return 0;
    }

    private int targetValue(SpellAbility a, GameObject o) {
        if (o instanceof Card c) {
            int base = c.isInPlay() ? TARGET_EVAL.evalCard(game, player, c) : 50 + 30 * c.getCMC();
            if (brain != null && (player.equals(c.getController()) || (!c.isInPlay() && player.equals(c.getOwner())))) {
                int sign = targetBonusSign(a, c);
                if (sign != 0) {
                    base += sign * brain.targetValueBonus(game, player, c);
                }
            }
            return base;
        }
        if (o instanceof SpellAbility s && s.getHostCard() != null) {
            int base = 50 + 30 * s.getHostCard().getCMC();
            if (brain != null && player.equals(s.getActivatingPlayer())) {
                int sign = targetBonusSign(a, s);
                if (sign != 0) {
                    base += sign * brain.targetValueBonus(game, player, s.getHostCard());
                }
            }
            return base;
        }
        return 0;
    }

    private static final forge.ai.simulation.GameStateEvaluator TARGET_EVAL = new forge.ai.simulation.GameStateEvaluator();

    /** Every land, spell and non-mana ability this seat could play now, with the targets it needs available. */
    private List<SpellAbility> legalPlays() {
        List<SpellAbility> results = new ArrayList<>();
        CardCollection lands = ComputerUtilAbility.getAvailableLandsToPlay(game, player);
        if (lands != null) {
            for (Card land : lands) {
                for (SpellAbility sa : land.getAllPossibleAbilities(player, true)) {
                    if (sa.isLandAbility()) {
                        sa.setActivatingPlayer(player);
                        if (sa.canPlay()) {
                            results.add(sa);
                        }
                    }
                }
            }
        }
        CardCollection available = ComputerUtilAbility.getAvailableCards(game, player);
        List<SpellAbility> all = ComputerUtilAbility.getOriginalAndAltCostAbilities(
                ComputerUtilAbility.getSpellAbilities(available, player), player);
        for (SpellAbility sa : all) {
            if (sa == null || sa.isManaAbility() || sa.isLandAbility()) {
                continue;
            }
            try {
                sa.setActivatingPlayer(player);
                if (!sa.canPlay() || !ComputerUtilCost.canPayCost(sa, player, false)) {
                    continue;
                }
                if (sa.usesTargeting()) {
                    TargetRestrictions tgt = sa.getTargetRestrictions();
                    if (tgt != null) {
                        int min = tgt.getMinTargets(sa.getHostCard(), sa);
                        if (min > 0) {
                            List<GameEntity> cands = tgt.getAllCandidates(sa, false);
                            boolean stackOnly = cands == null || cands.isEmpty();
                            if (stackOnly && game.getStack().isEmpty()) {
                                continue;
                            }
                            if (!stackOnly && cands.size() < min) {
                                continue;
                            }
                        }
                    }
                }
                results.add(sa);
            } catch (RuntimeException ignored) {
                // a speculative legality check that throws is not a play
            }
        }
        return forge.ai.simulation.FlatMonteCarloPicker.dedupePlays(results);
    }

    /**
     * A play whose cost this program would not pay: Forge's AI declines a part of it (counters it values, a creature it
     * will not sacrifice). Its rollouts fail in every copy, as choosing it would in the game, so it is no candidate.
     * Mana is left out: canPayCost has checked it.
     */
    private boolean costDeclined(SpellAbility sa) {
        Cost cost = sa.getPayCosts();
        if (cost == null) {
            return false;
        }
        AiCostDecision decider = new AiCostDecision(player, sa, false);
        try {
            for (CostPart part : cost.getCostParts()) {
                if (!(part instanceof CostPartMana) && part.accept(decider) == null) {
                    return true;
                }
            }
        } catch (RuntimeException e) {
            return false; // undecidable here: let the rollout find out
        }
        return false;
    }

    private static boolean needsTargets(SpellAbility sa) {
        for (SpellAbility a = sa; a != null; a = a.getSubAbility()) {
            if (a.usesTargeting()) {
                return true;
            }
        }
        return false;
    }

    /** The heuristic's attack, attacking with nothing, everything at each opponent, and the heuristic's attackers at the leader. */
    private List<Candidate> attackCandidates(Player attacker, Map<Card, GameEntity> heuristic) {
        leader = null;
        List<Candidate> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        addPlan(out, seen, heuristic, "the heuristic's attack");
        addPlan(out, seen, new LinkedHashMap<>(), "no attack");
        List<Card> able = new ArrayList<>();
        for (Card c : attacker.getCreaturesInPlay()) {
            if (CombatUtil.canAttack(c)) {
                able.add(c);
            }
        }
        if (able.isEmpty()) {
            return out;
        }
        List<Player> opponents = new ArrayList<>();
        for (Player o : attacker.getOpponents()) {
            if (o.isInGame()) {
                opponents.add(o);
            }
        }
        for (Player o : opponents) {
            Map<Card, GameEntity> all = new LinkedHashMap<>();
            for (Card c : able) {
                if (CombatUtil.canAttack(c, o) && CombatUtil.getAttackCost(game, c, o) == null) {
                    all.put(c, o);
                }
            }
            addPlan(out, seen, all, "everything at " + o.getName());
        }
        Player leader = leader(opponents);
        if (leader != null && !heuristic.isEmpty()) {
            Map<Card, GameEntity> redirected = new LinkedHashMap<>();
            for (Card c : heuristic.keySet()) {
                if (CombatUtil.canAttack(c, leader)) {
                    redirected.put(c, leader);
                }
            }
            addPlan(out, seen, redirected, "the heuristic's attackers at " + leader.getName());
        }
        while (out.size() > cfg.maxCandidates) {
            out.remove(out.size() - 1);
        }
        return out;
    }

    private void addPlan(List<Candidate> out, Set<String> seen, Map<Card, GameEntity> plan, String label) {
        List<String> ids = new ArrayList<>();
        for (Map.Entry<Card, GameEntity> e : plan.entrySet()) {
            ids.add(e.getKey().getId() + ">" + e.getValue().getId());
        }
        java.util.Collections.sort(ids);
        if (seen.add(String.join(",", ids))) {
            out.add(Candidate.attack(plan, label));
        }
    }

    static Map<Card, GameEntity> planOf(Combat combat) {
        Map<Card, GameEntity> plan = new LinkedHashMap<>();
        for (Card c : combat.getAttackers()) {
            GameEntity d = combat.getDefenderByAttacker(c);
            if (d != null) {
                plan.put(c, d);
            }
        }
        return plan;
    }

    // ---- The search ----------------------------------------------------------------------------------------------

    /** @return the index of the candidate to take (0, the heuristic's, also when the search could not decide) */
    /** Whether the last search came to a decision (it did not fall back to the heuristic for want of rollouts or time). */
    private boolean lastSearchDecided;
    /** Full structured outcome of the last {@link #search} call (used by HybridPlayerController and combat facts). */
    SearchOutcome lastOutcome;

    private int search(List<Candidate> cands, Kind kind) {
        boolean hand = kind == Kind.MULLIGAN || kind == Kind.BOTTOM;
        return search(cands, kind, hand ? cfg.mulliganRollouts : cfg.rolloutsPerCandidate,
                hand ? cfg.mulliganMaxRollouts : cfg.maxRollouts);
    }

    private int search(List<Candidate> cands, Kind kind, int rolls, int maxRolls) {
        lastSearchDecided = false;
        lastOutcome = null;
        long start = System.nanoTime();
        long capNanos = cfg.decisionCapMs * 1_000_000L;
        int n = cands.size();
        int maxSeeds = Math.max(rolls, maxRolls);
        double[][] val = new double[n][maxSeeds];
        for (double[] row : val) {
            Arrays.fill(row, Double.NaN);
        }
        int[] played = new int[n];
        int me = SearchEval.indexOf(game, player);
        int decision = decisionCounter++;
        boolean stackWasEmpty = game.getStack().isEmpty();
        // Every candidate on the first R seeds; then, while a challenger is unresolved against the heuristic's choice
        // (SearchRace), the next seed for the heuristic's choice and the leading unresolved challengers.
        List<Integer> everyone = new ArrayList<>();
        for (int i = 0; i < n; i++) {
            everyone.add(i);
        }
        int need = Math.max(1, rolls / 2);
        boolean decisionCanBeDet = canBeDeterministic(kind);
        // A candidate whose rollout failed for a reason that does not depend on the seed (a copy or engine error, a play
        // the copy cannot make) fails on every seed: it is not played again.
        boolean[] pruned = new boolean[n];
        // A candidate whose r=0 rollout touched no RNG or hidden info and had no responsive opponent: reuse val[i][0].
        boolean[] deterministic = new boolean[n];
        boolean capped = false;
        seeds:
        for (int r = 0; r < maxSeeds; r++) {
            if (r > 0) {
                boolean anyChallengerLeft = false;
                for (int i = 1; i < n; i++) {
                    if (!pruned[i]) {
                        anyChallengerLeft = true;
                        break;
                    }
                }
                if (!anyChallengerLeft) {
                    break;
                }
            }
            List<Integer> who = everyone;
            if (r >= rolls) {
                List<Integer> next = new ArrayList<>(SearchRace.contenders(SearchRace.gains(val, cfg.z, need), cfg.margin, cfg.contenders));
                next.removeIf(i -> pruned[i]);
                if (next.isEmpty() || pruned[0]) {
                    break;
                }
                who = new ArrayList<>();
                who.add(0);
                who.addAll(next);
                if (r == rolls) {
                    stats.extended++;
                }
                stats.extraRollouts += who.size();
            }
            long seed = mix(cfg.seed, seatIndex, decision, r);
            for (int i : who) {
                if (pruned[i]) {
                    continue;
                }
                if (r > 0 && deterministic[i]) {
                    val[i][r] = val[i][0];
                    played[i]++;
                    stats.deterministicSkips++;
                    continue;
                }
                if (System.nanoTime() - start > capNanos) {
                    capped = true; // no more rollouts: the decision is made on the seeds played so far
                    break seeds;
                }
                double[] p = rollout(cands.get(i), seed, kind, stackWasEmpty, decisionCanBeDet && r == 0);
                val[i][r] = p != null && me >= 0 ? p[me] : Double.NaN;
                played[i]++;
                if (r == 0 && p != null && lastRolloutDeterministic) {
                    deterministic[i] = true;
                }
                if (p == null && lastFailureStructural) {
                    pruned[i] = true;
                    stats.pruned++;
                }
            }
        }
        lastVal = val;
        double[] sum = new double[n];
        int[] ok = new int[n];
        for (int i = 0; i < n; i++) {
            for (double v : val[i]) {
                if (!Double.isNaN(v)) {
                    sum[i] += v;
                    ok[i]++;
                }
            }
        }
        if (capped) {
            stats.cappedDecisions++;
            if (ok[0] < 1) {
                stats.fallback("decision over its wall-clock cap");
                stats.decisionNanos.add(System.nanoTime() - start);
                lastOutcome = buildOutcome(kind, cands, 0, false, true, 0.0, sum, ok);
                return 0;
            }
        }
        // When capped with at least 1 heuristic rollout completed, avoid fallback (keep completed work), while
        // requiring at least min(2, rolls) paired seeds before a challenger may override the heuristic.
        int effectiveNeed = capped ? Math.min(need, ok[0]) : need;
        int overrideNeed = capped ? Math.max(Math.min(2, rolls), effectiveNeed) : effectiveNeed;
        int best;
        boolean raceUnresolved = false;
        double leadGain = 0.0;
        List<SearchRace.Gain> gains = SearchRace.gains(val, cfg.z, overrideNeed);
        if (ok[0] >= effectiveNeed) {
            // Against the heuristic's own choice, seed by seed: a challenger replaces it only when its gain's lower bound
            // is above the floor (cfg.margin). The paired standard errors are kept, to see the noise.
            int pick = SearchRace.choice(gains, cfg.margin);
            SearchRace.Gain lead = null;
            for (SearchRace.Gain g : gains) {
                if (!Double.isNaN(g.se())) {
                    stats.pairedSe.add(g.se());
                }
                if (lead == null || g.mean() > lead.mean()) {
                    lead = g;
                }
            }
            if (lead != null && lead.mean() > 0) {
                leadGain = lead.mean();
                stats.bestGain.add(lead.mean());
                if (pick < 0) {
                    stats.withinMargin++;
                }
            }
            if (!SearchRace.contenders(gains, cfg.margin, cfg.contenders).isEmpty()) {
                raceUnresolved = true;
                stats.unresolved++;
            }
            best = pick < 0 ? 0 : pick;
        } else {
            // The heuristic's own choice could not be simulated: the best of the others by mean value.
            best = -1;
            double bestValue = Double.NEGATIVE_INFINITY;
            for (int i = 0; i < n; i++) {
                if (ok[i] >= effectiveNeed && sum[i] / ok[i] > bestValue) {
                    bestValue = sum[i] / ok[i];
                    best = i;
                }
            }
        }
        stats.decisionNanos.add(System.nanoTime() - start);
        lastDecision = new JsonObject();
        JsonArray labels = new JsonArray();
        JsonArray values = new JsonArray();
        for (int i = 0; i < n; i++) {
            labels.add(cands.get(i).label);
            values.add(ok[i] > 0 ? Math.round(sum[i] / ok[i] * 1e6) / 1e6 : null);
        }
        lastDecision.add("labels", labels);
        lastDecision.add("values", values);
        JsonArray seeds = new JsonArray();
        for (int i = 0; i < n; i++) {
            seeds.add(played[i]);
        }
        lastDecision.add("rollouts", seeds);
        JsonArray gainArr = new JsonArray();
        for (SearchRace.Gain g : gains) {
            JsonArray a = new JsonArray();
            a.add(g.index());
            a.add(Math.round(g.mean() * 1e6) / 1e6);
            a.add(Double.isNaN(g.se()) ? null : Math.round(g.se() * 1e6) / 1e6);
            gainArr.add(a);
        }
        lastDecision.add("gains", gainArr);
        lastDecision.addProperty("chosen", best < 0 ? 0 : best);
        lastDecision.addProperty("kind", kind.name().toLowerCase());
        if (recentDecisions.size() < 32) {
            recentDecisions.add(lastDecision);
        }
        trace(kind, cands, best, System.nanoTime() - start, lastDecision);
        if (best < 0) {
            stats.fallback("no candidate could be simulated");
            lastOutcome = buildOutcome(kind, cands, 0, false, true, leadGain, sum, ok);
            return 0;
        }
        if (kind == Kind.ATTACK) {
            stats.attackSearched++;
        } else if (kind == Kind.PRIORITY) {
            stats.prioritySearched++;
        }
        Stats.KindStats ks = stats.kind(kind);
        ks.searched++;
        ks.candidates += n;
        ks.nanos.add(System.nanoTime() - start);
        stats.candidates += n;
        if (best != 0) {
            stats.deviations++;
            ks.deviations++;
            stats.note(cands.get(0).label, cands.get(best).label);
        }
        lastSearchDecided = true;
        lastOutcome = buildOutcome(kind, cands, best, true, raceUnresolved, leadGain, sum, ok);
        return best;
    }

    private SearchOutcome buildOutcome(Kind kind, List<Candidate> cands, int chosen, boolean decided,
            boolean unresolved, double bestGain, double[] sum, int[] ok) {
        int n = cands.size();
        double[] means = new double[n];
        int first = -1;
        int second = -1;
        for (int i = 0; i < n; i++) {
            means[i] = ok[i] > 0 ? sum[i] / ok[i] : Double.NaN;
            if (ok[i] > 0) {
                if (first < 0 || means[i] > means[first]) {
                    second = first;
                    first = i;
                } else if (second < 0 || means[i] > means[second]) {
                    second = i;
                }
            }
        }
        double topGap = Double.NaN;
        if (first >= 0 && second >= 0) {
            // Prefer paired difference on shared seeds when available (handles unequal rollout counts after racing).
            double[] paired = (lastVal != null && first < lastVal.length && second < lastVal.length)
                    ? pairedGain(lastVal[first], lastVal[second]) : new double[]{Double.NaN, Double.NaN};
            topGap = !Double.isNaN(paired[0]) ? Math.abs(paired[0]) : (means[first] - means[second]);
        }
        boolean topTwoLands = kind == Kind.PRIORITY && first >= 0 && second >= 0
                && cands.get(first).sa != null && cands.get(first).sa.isLandAbility()
                && cands.get(second).sa != null && cands.get(second).sa.isLandAbility();
        // On an empty stack, an exact 0.0 tie with zero gain and no unresolved contenders (e.g. MAIN1 -> MAIN2
        // deferral, commuting play order like activating Kaza before casting, or a zero-impact ability) is not ambiguity.
        boolean zeroGapTie = kind == Kind.PRIORITY && !unresolved && bestGain == 0.0
                && !Double.isNaN(topGap) && topGap < 1e-6
                && game.getStack().isEmpty();
        boolean trivialTie = topTwoLands || zeroGapTie;
        JsonObject[] facts = factsOfLastSearch(n);
        return new SearchOutcome(kind, cands, chosen, decided, unresolved, topGap, bestGain, means, facts, trivialTie);
    }

    /**
     * The mean of a - b over the seeds both were simulated on, and its standard error (NaN with fewer than two pairs).
     */
    static double[] pairedGain(double[] a, double[] b) {
        int k = 0;
        double s = 0;
        double ss = 0;
        for (int r = 0; r < a.length; r++) {
            if (!Double.isNaN(a[r]) && !Double.isNaN(b[r])) {
                double d = a[r] - b[r];
                s += d;
                ss += d * d;
                k++;
            }
        }
        if (k == 0) {
            return new double[]{Double.NaN, Double.NaN};
        }
        double mean = s / k;
        double se = k < 2 ? Double.NaN : Math.sqrt(Math.max(0, (ss - k * mean * mean) / (k - 1)) / k);
        return new double[]{mean, se};
    }

    /** One sample of one candidate: the probability vector at the end of this turn, or null if it could not be played. */
    /**
     * Whether the last rollout that failed did so for a reason no other seed would change (a copy or engine error, a play
     * the copy cannot make), rather than one that depends on the seed (a card revealed from a shuffled library, a rollout
     * over its time cap).
     */
    private boolean lastFailureStructural;
    /** Whether the last completed rollout touched zero RNG/hidden-info and had no responsive opponent. */
    private boolean lastRolloutDeterministic;

    /** Counting RNG wrapper installed on MyRandom during rollouts to detect any RNG touch. */
    private static final class CountingRandom extends Random {
        private final Random delegate;
        long calls;

        CountingRandom(long seed) {
            super(0);
            this.delegate = new Random(seed);
        }

        @Override
        protected int next(int bits) {
            calls++;
            return delegate.nextInt() >>> (32 - bits);
        }

        @Override
        public void setSeed(long seed) {
            if (delegate != null) {
                delegate.setSeed(seed);
            }
        }
    }

    /** EventBus listener watching a rollout copy for any hidden-library, opponent-hand, or random event. */
    private static final class RolloutWitness {
        private final int viewerId;
        boolean touchedHidden;

        RolloutWitness(int viewerId) {
            this.viewerId = viewerId;
        }

        @Subscribe
        public void onZone(GameEventCardChangeZone ev) {
            if ((ev.from() != null && ev.from().zoneType() == ZoneType.Library)
                    || (ev.to() != null && ev.to().zoneType() == ZoneType.Library)) {
                touchedHidden = true;
            }
            if ((ev.from() != null && ev.from().zoneType() == ZoneType.Hand
                    && ev.from().player() != null && ev.from().player().getId() != viewerId)
                    || (ev.to() != null && ev.to().zoneType() == ZoneType.Hand
                    && ev.to().player() != null && ev.to().player().getId() != viewerId)) {
                touchedHidden = true;
            }
        }

        @Subscribe public void onShuffle(GameEventShuffle ev) { touchedHidden = true; }
        @Subscribe public void onScry(GameEventScry ev) { touchedHidden = true; }
        @Subscribe public void onSurveil(GameEventSurveil ev) { touchedHidden = true; }
        @Subscribe public void onCoin(GameEventFlipCoin ev) { touchedHidden = true; }
        @Subscribe public void onDie(GameEventRollDie ev) { touchedHidden = true; }
        @Subscribe public void onDice(GameEventRollDice ev) { touchedHidden = true; }
        @Subscribe public void onRandomLog(GameEventRandomLog ev) { touchedHidden = true; }
    }

    /**
     * Sound precondition for deterministic rollout reuse: requires horizon 0, not mulligan/bottom, active player is this
     * seat, and no living opponent holds hidden cards in hand alongside untapped mana/instant capability (or hand-reading
     * model features).
     */
    private boolean canBeDeterministic(Kind kind) {
        if (!cfg.skipDeterministicRollouts || kind == Kind.MULLIGAN || kind == Kind.BOTTOM || cfg.horizon > 0) {
            return false;
        }
        Player active = game.getPhaseHandler().getPlayerTurn();
        if (active == null || active.getId() != player.getId()) {
            return false;
        }
        boolean modelInspectsHand = cfg.learned != null && cfg.learned.usesHandContents();
        PlayerView viewer = player.getView();
        for (Player p : game.getPlayers()) {
            if (p.getId() == player.getId() || !p.isInGame()) {
                continue;
            }
            boolean hasHiddenHand = false;
            for (Card c : p.getCardsIn(ZoneType.Hand)) {
                if (!c.getView().canBeShownTo(viewer)) {
                    hasHiddenHand = true;
                    break;
                }
            }
            if (!hasHiddenHand) {
                continue;
            }
            if (modelInspectsHand || hasUntappedMana(p)) {
                return false;
            }
        }
        return true;
    }

    private static boolean hasUntappedMana(Player p) {
        if (p.getManaPool().totalMana() > 0) {
            return true;
        }
        for (Card c : p.getCardsIn(ZoneType.Battlefield)) {
            if (c.isPhasedOut() || c.isTapped()) {
                continue;
            }
            if (!c.getManaAbilities().isEmpty() && (!c.isCreature() || !c.isSick() || c.hasKeyword(Keyword.HASTE))) {
                return true;
            }
        }
        return false;
    }

    private static Map<Integer, int[]> snapshotZoneIds(Game g, ZoneType zone, int skipPlayerId) {
        Map<Integer, int[]> out = new HashMap<>();
        for (Player p : g.getPlayers()) {
            if (p.getId() == skipPlayerId) {
                continue;
            }
            forge.game.card.CardCollectionView cards = p.getCardsIn(zone);
            int[] ids = new int[cards.size()];
            for (int i = 0; i < ids.length; i++) {
                ids[i] = cards.get(i).getId();
            }
            out.put(p.getId(), ids);
        }
        return out;
    }

    private static boolean zoneIdsMatch(Game g, ZoneType zone, int skipPlayerId, Map<Integer, int[]> snap) {
        for (Player p : g.getPlayers()) {
            if (p.getId() == skipPlayerId) {
                continue;
            }
            int[] want = snap.get(p.getId());
            if (want == null) {
                return false;
            }
            forge.game.card.CardCollectionView cards = p.getCardsIn(zone);
            if (cards.size() != want.length) {
                return false;
            }
            for (int i = 0; i < want.length; i++) {
                if (cards.get(i).getId() != want[i]) {
                    return false;
                }
            }
        }
        return true;
    }

    private double[] rollout(Candidate cand, long seed, Kind kind, boolean stackWasEmpty, boolean checkDet) {
        stats.rollouts++;
        lastFailureStructural = true;
        lastRolloutDeterministic = false;
        Random saved = MyRandom.getRandom();
        long t0 = System.nanoTime();
        try {
            CountingRandom countingRng = new CountingRandom(seed);
            MyRandom.setRandom(countingRng);
            GameSimulator sim = GameSimulator.forRollout(game, player, !game.getStack().isEmpty());
            stats.copyNanos.add(System.nanoTime() - t0);
            stats.stack(game, sim.getGameCopier());
            Game g = sim.getSimulatedGameState();
            Player meSim = sim.getSimulatedAiPlayer();
            g.AI_TIMEOUT = Math.min(g.AI_TIMEOUT, cfg.copyAiTimeoutSeconds);
            HiddenInfoShuffler.shuffle(g, sim.getGameCopier(), player, new Random(seed ^ HIDDEN_INFO_SALT));
            RolloutWitness witness = null;
            Map<Integer, int[]> libSnap = null;
            Map<Integer, int[]> oppHandSnap = null;
            long rngCallsBefore = 0;
            long globalRngBefore = 0;
            long extraTurnsBefore = stats.extraTurnsPlayed;
            if (checkDet) {
                witness = new RolloutWitness(meSim.getId());
                g.subscribeToEvents(witness);
                libSnap = snapshotZoneIds(g, ZoneType.Library, -1);
                oppHandSnap = snapshotZoneIds(g, ZoneType.Hand, meSim.getId());
                rngCallsBefore = countingRng.calls;
                globalRngBefore = MyRandom.callCount();
            }
            long deadline = t0 + cfg.rolloutCapMs * 1_000_000L;
            boolean phaseEnds = false;
            if (kind == Kind.MULLIGAN || kind == Kind.BOTTOM) {
                if (!startWithHand(cand, sim, g, meSim)) {
                    return null;
                }
                Runnable runMull = () -> playThroughTurnsOf(g, meSim, cfg.mulliganTurns, deadline);
                if (cfg.rolloutPlayOffers) {
                    runWithRolloutControllers(g, meSim, true, runMull);
                } else {
                    runMull.run();
                }
                return evaluateRollout(g, meSim, t0);
            }
            if (kind == Kind.OFFER || kind == Kind.TRIGGER || kind == Kind.COPY_TARGET) {
                if (!resolveForced(cand, kind, sim, g, meSim)) {
                    return null;
                }
            } else if (kind == Kind.BLOCK) {
                if (!declareBlocks(cand, sim, g, meSim)) {
                    return null;
                }
            } else if (kind == Kind.ATTACK) {
                PhaseHandler ph = g.getPhaseHandler();
                Combat simCombat = ph.getCombat();
                if (simCombat == null || !ph.is(PhaseType.COMBAT_DECLARE_ATTACKERS)
                        || !(meSim.getController() instanceof PlayerControllerAi pc)) {
                    stats.failure("attack: no combat in the copy");
                    return null;
                }
                Map<Card, GameEntity> mapped = new LinkedHashMap<>();
                for (Map.Entry<Card, GameEntity> e : cand.attack.entrySet()) {
                    Card c = sim.getGameCopier().find(e.getKey());
                    GameEntity d = sim.getGameCopier().find(e.getValue());
                    if (c == null || d == null) {
                        stats.failure("attack: not found in the copy");
                        return null;
                    }
                    mapped.put(c, d);
                }
                simCombat.clearAttackers();
                pc.getAi().setAttackOverride(mapped);
                ph.devDeclareAttackers();
            } else if (cand.isPass()) {
                phaseEnds = stackWasEmpty;
            } else {
                // this candidate's modes, targets, and X on the game's own ability, which the copy's play takes over
                SaState st = saStates.get(cand.sa);
                if (st != null) {
                    st.restore();
                }
                choose(cand);
                if (!sim.applySpellAbility(cand.sa, false)) {
                    stats.failure("the play could not be made in the copy: " + whyNotPlayable(cand.sa, sim, meSim)
                            + (cand.aims != null || cand.modes != null || cand.xPaid != null ? " (with choices chosen here)" : ""));
                    return null;
                }
            }
            Player turnOwner = g.getPhaseHandler().getPlayerTurn();
            final boolean endPhaseNow = phaseEnds;
            Runnable playout = () -> {
                resolveAll(g, deadline);
                playToEndOfTurn(g, endPhaseNow, deadline);
                playOwedExtraTurns(g, turnOwner, deadline);
                playRounds(g, meSim, cfg.horizon, deadline);
            };
            if (cfg.rolloutPlayOffers) {
                // Symmetric across seats whenever opponents also take turns (horizon > 0 or opponent's turn).
                boolean allSeats = cfg.horizon > 0 || (turnOwner != null && turnOwner.getId() != meSim.getId());
                runWithRolloutControllers(g, meSim, allSeats, playout);
            } else {
                playout.run();
            }
            if (checkDet) {
                lastRolloutDeterministic = !witness.touchedHidden
                        && countingRng.calls == rngCallsBefore
                        && MyRandom.callCount() == globalRngBefore
                        && stats.extraTurnsPlayed == extraTurnsBefore
                        && zoneIdsMatch(g, ZoneType.Library, -1, libSnap)
                        && zoneIdsMatch(g, ZoneType.Hand, meSim.getId(), oppHandSnap);
            }
            return evaluateRollout(g, meSim, t0);
        } catch (RolloutTooSlow e) {
            lastFailureStructural = false;
            stats.failure("over its wall-clock cap");
            return null;
        } catch (AITimeoutTracker.Expired e) {
            lastFailureStructural = false;
            stats.failure("Forge's AI timed out");
            return null;
        } catch (RuntimeException e) {
            stats.failure(describe(e));
            return null;
        } catch (StackOverflowError | OutOfMemoryError e) {
            stats.failure(describe(e));
            return null;
        } finally {
            MyRandom.setRandom(saved);
        }
    }

    private double[] evaluateRollout(Game g, Player meSim, long t0) {
        long te = System.nanoTime();
        int meIdx = SearchEval.indexOf(g, meSim);
        double[] p;
        if (brain != null && !brain.synergyWeights.isEmpty()) {
            brainStats.synergyEvals++;
            p = SearchEval.evaluate(g, cfg, meIdx, brain);
        } else {
            p = SearchEval.evaluate(g, cfg);
        }
        if (meIdx >= 0 && meIdx < p.length && cfg.survivalTieBreaker > 0) {
            p[meIdx] = SearchEval.withSurvivalTieBreaker(g, meSim, p[meIdx], cfg.survivalTieBreaker);
        }
        stats.evalNanos.add(System.nanoTime() - te);
        stats.rolloutNanos.add(System.nanoTime() - t0);
        return p;
    }

    /** Runs {@code action} with {@link ForcedChoices#rolloutController} installed on {@code meSim} (or all living seats). */
    private static void runWithRolloutControllers(Game g, Player meSim, boolean allSeats, Runnable action) {
        if (!allSeats) {
            meSim.runWithController(action, ForcedChoices.rolloutController(g, meSim));
            return;
        }
        Runnable wrapped = action;
        for (Player p : g.getPlayers()) {
            if (!p.isInGame()) {
                continue;
            }
            Runnable inner = wrapped;
            Player seat = p;
            ForcedChoices ctrl = ForcedChoices.rolloutController(g, seat);
            wrapped = () -> seat.runWithController(inner, ctrl);
        }
        wrapped.run();
    }

    /** Maps a SpellAbility on the real game's stack to the corresponding SpellAbility on the copy's stack. */
    private static SpellAbility findStackSaInCopy(Game orig, Game copy, SpellAbility targetSa) {
        List<SpellAbilityStackInstance> origList = new ArrayList<>();
        for (SpellAbilityStackInstance si : orig.getStack()) {
            origList.add(si);
        }
        List<SpellAbilityStackInstance> copyList = new ArrayList<>();
        for (SpellAbilityStackInstance si : copy.getStack()) {
            copyList.add(si);
        }
        int origIdx = -1;
        for (int i = 0; i < origList.size(); i++) {
            if (origList.get(i).getSpellAbility() == targetSa) {
                origIdx = i;
                break;
            }
        }
        Card origHost = targetSa.getHostCard();
        int origHostId = origHost != null ? origHost.getId() : -1;
        // Match by position from bottom of stack when stack sizes align, verifying host id and copy status.
        if (origIdx >= 0) {
            int fromBottom = origList.size() - 1 - origIdx;
            int copyIdx = copyList.size() - 1 - fromBottom;
            if (copyIdx >= 0 && copyIdx < copyList.size()) {
                SpellAbility candSa = copyList.get(copyIdx).getSpellAbility();
                if (candSa != null && candSa.getHostCard() != null
                        && candSa.isCopied() == targetSa.isCopied()
                        && (origHostId < 0 || candSa.getHostCard().getId() == origHostId)) {
                    return candSa;
                }
            }
        }
        // Fallback: require a unique match on host id + spell/copy kind; return null on ambiguity.
        SpellAbility unique = null;
        for (SpellAbilityStackInstance si : copyList) {
            SpellAbility candSa = si.getSpellAbility();
            if (candSa != null && candSa.getHostCard() != null && candSa.getHostCard().getId() == origHostId
                    && candSa.isSpell() == targetSa.isSpell() && candSa.isCopied() == targetSa.isCopied()) {
                if (unique != null) {
                    return null;
                }
                unique = candSa;
            }
        }
        return unique;
    }

    /**
     * OFFER, TRIGGER, and COPY_TARGET: the decision is asked while an ability resolves, which a copy cannot take up
     * halfway. The copy resolves the ability on top of its stack (the same one, copied) again, with this candidate's
     * answer forced.
     */
    private boolean resolveForced(Candidate cand, Kind kind, GameSimulator sim, Game g, Player meSim) {
        String what = kind == Kind.OFFER ? "offer: " : kind == Kind.COPY_TARGET ? "copy_target: " : "trigger: ";
        if (g.getStack().isEmpty() || game.getStack().isEmpty()) {
            stats.failure(what + "the copy has no stack");
            return false;
        }
        Card top = g.getStack().peekAbility().getHostCard();
        Card realTop = game.getStack().peekAbility().getHostCard();
        if (top == null || realTop == null || top.getId() != realTop.getId()) {
            stats.failure(what + "another ability is on top of the copy's stack");
            return false;
        }
        ForcedChoices fc;
        if (kind == Kind.OFFER) {
            Card offer = null;
            if (cand.offer != null) {
                try {
                    offer = sim.getGameCopier().find(cand.offer);
                } catch (RuntimeException e) {
                    stats.failure(what + "the offered card is not in the copy");
                    return false;
                }
            }
            fc = ForcedChoices.offer(g, meSim, offer, cfg.rolloutPlayOffers);
        } else if (kind == Kind.COPY_TARGET) {
            GameObject simTarget;
            try {
                if (cand.copyTarget instanceof SpellAbility origSa) {
                    simTarget = findStackSaInCopy(game, g, origSa);
                } else {
                    simTarget = sim.getGameCopier().find(cand.copyTarget);
                }
            } catch (RuntimeException e) {
                stats.failure(what + "the copy target is not in the copy");
                return false;
            }
            if (simTarget == null) {
                stats.failure(what + "the copy target is not in the copy");
                return false;
            }
            fc = ForcedChoices.copyTarget(g, meSim, simTarget, cfg.rolloutPlayOffers);
        } else {
            fc = ForcedChoices.trigger(g, meSim, cand.answer, cfg.rolloutPlayOffers);
        }
        meSim.runWithController(() -> g.getStack().resolveStack(), fc);
        if (fc.mismatch) {
            lastFailureStructural = kind == Kind.COPY_TARGET; // copy target mismatch is structural; offer reveal is seed-dependent
            stats.failure(what + "the candidate was not among the copy's options (" + top.getName() + ")");
            return false;
        }
        if (fc.castFailed) {
            stats.failure(what + "the card cannot be cast (" + top.getName() + ")");
            return false;
        }
        if (!fc.consumed) {
            lastFailureStructural = false; // another seed may offer what this one did not
            stats.failure(what + "the copy did not ask (" + top.getName() + ")");
            return false;
        }
        return true;
    }

    private static final java.lang.reflect.Method DECLARE_BLOCKERS = declareBlockersMethod();

    private static java.lang.reflect.Method declareBlockersMethod() {
        try {
            java.lang.reflect.Method m = PhaseHandler.class.getDeclaredMethod("declareBlockersTurnBasedAction");
            m.setAccessible(true);
            return m;
        } catch (ReflectiveOperationException | RuntimeException e) {
            return null;
        }
    }

    /**
     * BLOCK: the copy was taken while the blockers are being declared, one defender after another. It declares them again
     * from the start (Forge's turn-based action, triggers and all): the defenders before this seat with the blocks they
     * declared, this seat with the candidate's, the ones after it as Forge's AI would.
     */
    private boolean declareBlocks(Candidate cand, GameSimulator sim, Game g, Player meSim) {
        PhaseHandler ph = g.getPhaseHandler();
        Combat c = ph.getCombat();
        if (c == null || !ph.is(PhaseType.COMBAT_DECLARE_BLOCKERS) || DECLARE_BLOCKERS == null) {
            stats.failure("block: no combat in the copy");
            return false;
        }
        Map<Player, Map<Card, Card>> fixed = new LinkedHashMap<>();
        Player active = ph.getPlayerTurn();
        Player p = active;
        for (int guard = 0; guard < 16; guard++) {
            p = g.getNextPlayerAfter(p);
            if (p == null || p.equals(active) || p.equals(meSim)) {
                break;
            }
            fixed.put(p, blocksOf(c, p));
        }
        Map<Card, Card> mine = new LinkedHashMap<>();
        try {
            for (Map.Entry<Card, Card> e : cand.blocks.entrySet()) {
                mine.put(sim.getGameCopier().find(e.getKey()), sim.getGameCopier().find(e.getValue()));
            }
        } catch (RuntimeException e) {
            stats.failure("block: a creature is not in the copy");
            return false;
        }
        fixed.put(meSim, mine);
        for (Card b : new ArrayList<>(c.getAllBlockers())) {
            c.undoBlockingAssignment(b);
        }
        List<ForcedChoices> forced = new ArrayList<>();
        Runnable declare = () -> {
            try {
                DECLARE_BLOCKERS.invoke(ph);
            } catch (java.lang.reflect.InvocationTargetException e) {
                if (e.getCause() instanceof RuntimeException re) {
                    throw re;
                }
                throw new IllegalStateException(e.getCause());
            } catch (IllegalAccessException e) {
                throw new IllegalStateException(e);
            }
        };
        for (Map.Entry<Player, Map<Card, Card>> e : fixed.entrySet()) {
            Runnable inner = declare;
            Player who = e.getKey();
            ForcedChoices fc = ForcedChoices.blocks(g, who, e.getValue());
            forced.add(fc);
            declare = () -> who.runWithController(inner, fc);
        }
        declare.run();
        ForcedChoices own = forced.get(forced.size() - 1);
        if (own.mismatch) {
            stats.failure("block: a block of the candidate is not legal in the copy");
            return false;
        }
        if (!own.consumed && !mine.isEmpty()) {
            stats.failure("block: the copy did not ask this seat to block");
            return false;
        }
        return true;
    }

    /**
     * Why a play of the game could not be made in a copy: the card's zone and face, and whether the copy's card has the
     * ability at all (found by its description, as GameSimulator looks it up) or has it but could not play or pay for it.
     */
    private static String whyNotPlayable(SpellAbility sa, GameSimulator sim, Player meSim) {
        Card host = sa.getHostCard();
        String name = host == null ? "?" : host.getName().isEmpty() ? "(face down)" : host.getName();
        String zone = host == null || host.getZone() == null ? "?" : host.getZone().getZoneType().name();
        String found;
        try {
            Card simHost = sim.getGameCopier().find(host);
            String desc = sa.getDescription();
            boolean filtered = false;
            boolean any = false;
            for (SpellAbility s : simHost.getAllPossibleAbilities(meSim, true)) {
                filtered |= desc.equals(s.getDescription()) || desc.startsWith(s.getDescription());
            }
            for (SpellAbility s : simHost.getAllPossibleAbilities(meSim, false)) {
                any |= desc.equals(s.getDescription()) || desc.startsWith(s.getDescription());
            }
            String simZone = simHost.getZone() == null ? "?" : simHost.getZone().getZoneType().name();
            found = filtered ? "found, not played or paid" : any ? "found but not playable in the copy (" + simZone
                    + (simHost.isFaceDown() ? ", face down" : "") + ")" : "not found in the copy (" + simZone + ")";
        } catch (RuntimeException e) {
            found = "host not in the copy";
        }
        String kind = sa.isLandAbility() ? "land" : sa.isSpell() ? "spell" : "ability";
        // what grants a play from another zone, as the description names it ("... by Flameshape"), without the card id
        String desc = sa.getDescription() == null ? "" : sa.getDescription();
        int by = desc.lastIndexOf(" by ");
        String grant = by < 0 ? "" : ", granted" + desc.substring(by).replaceAll(" \\(\\d+\\)", "");
        return name + " [" + kind + " from " + zone + (host != null && host.isFaceDown() ? ", face down" : "") + grant + "]: "
                + found;
    }

    /** An error in a rollout, with where Forge threw it, so a recurring one can be found. */
    private static String describe(Throwable e) {
        // the first six frames in Forge or the bridge: where it was thrown and what called it
        StringBuilder where = new StringBuilder();
        int frames = 0;
        for (StackTraceElement f : e.getStackTrace()) {
            if (frames < 6 && (f.getClassName().startsWith("forge.") || f.getClassName().startsWith("fcsim."))) {
                where.append(frames++ == 0 ? " at " : " < ")
                        .append(f.getClassName().substring(f.getClassName().lastIndexOf('.') + 1)).append('.')
                        .append(f.getMethodName()).append(':').append(f.getLineNumber());
            }
        }
        // the message without the identity hash, so one fault on one card counts as one reason
        String msg = e.getMessage() == null ? "" : ": " + e.getMessage().replaceAll("\\s+", " ").replaceAll("/\\d+$", "");
        if (msg.length() > 70) {
            msg = msg.substring(0, 70);
        }
        return "error: " + e.getClass().getSimpleName() + where + msg;
    }

    private static final class RolloutTooSlow extends RuntimeException {
        RolloutTooSlow() {
            super(null, null, false, false);
        }
    }

    private static void checkDeadline(long deadline) {
        if (System.nanoTime() > deadline) {
            throw new RolloutTooSlow();
        }
    }

    /** The heuristic AI plays the rest of this turn for every seat: the active player's main phases, combat, the end. */
    private void playToEndOfTurn(Game g, boolean phaseEnds, long deadline) {
        PhaseHandler ph = g.getPhaseHandler();
        Player active = ph.getPlayerTurn();
        if (g.isGameOver() || active == null) {
            return;
        }
        if (!phaseEnds && ph.getPhase() != null && ph.getPhase().isMain()) {
            playOut(g, active, deadline);
        }
        Runnable resolver = () -> resolveAll(g, deadline);
        for (PhaseType t : new PhaseType[]{PhaseType.MAIN1, PhaseType.MAIN2, PhaseType.CLEANUP}) {
            if (g.isGameOver() || ph.getPhase() == null || !ph.getPhase().isBefore(t)) {
                continue;
            }
            checkDeadline(deadline);
            if (!ph.devAdvanceToPhase(t, resolver) || g.isGameOver() || ph.getPlayerTurn() != active) {
                return;
            }
            if (t != PhaseType.CLEANUP) {
                playOut(g, active, deadline);
            }
        }
    }

    /**
     * A turn is not over while its player is owed extra turns: they are played out (up to {@code cfg.extraTurns}) before
     * the rollout is judged, so an extra turn is valued by what is done with it, as the turn it extends is. The same rule
     * for every seat; it costs nothing when no extra turn is owed.
     */
    private void playOwedExtraTurns(Game g, Player owner, long deadline) {
        if (owner == null) {
            return;
        }
        PhaseHandler ph = g.getPhaseHandler();
        Runnable resolver = () -> resolveAll(g, deadline);
        for (int i = 0; i < cfg.extraTurns && !g.isGameOver() && owner.isInGame()
                && ph.getExtraTurnForPlayer(owner) > 0; i++) {
            checkDeadline(deadline);
            if (!ph.devAdvanceThroughTurnEnd(PhaseType.MAIN1, resolver) || g.isGameOver() || ph.getPlayerTurn() != owner) {
                return;
            }
            stats.extraTurnsPlayed++;
            playToEndOfTurn(g, false, deadline);
        }
    }

    /**
     * Past the end of this turn (and the extra turns owed), the heuristic plays every seat's whole turn (upkeep, draw,
     * main phases, combat, end), the same for every seat, until the deciding seat's {@code rounds}-th next turn is the
     * one to come; the rollout is judged at the cleanup of the turn before it. With 1, every opponent whose turn comes
     * before {@code me}'s next one has played it: an attack is judged with what it left open to (the crack-back),
     * whatever the opponents' decks do with their turns.
     */
    private void playRounds(Game g, Player me, int rounds, long deadline) {
        PhaseHandler ph = g.getPhaseHandler();
        Runnable resolver = () -> resolveAll(g, deadline);
        int reached = 0;
        for (int guard = 0; rounds > 0 && !g.isGameOver() && me.isInGame() && guard < 4 * 8 * rounds; guard++) {
            if (ph.getNextTurn() == me && ++reached >= rounds) {
                return;
            }
            checkDeadline(deadline);
            if (!ph.devAdvanceThroughTurnEnd(PhaseType.MAIN1, resolver) || g.isGameOver()) {
                return;
            }
            stats.horizonTurns++;
            playToEndOfTurn(g, false, deadline);
        }
    }

    private void playOut(Game g, Player active, long deadline) {
        if (!(active.getController() instanceof PlayerControllerAi pc) || !active.isInGame()) {
            return;
        }
        for (int i = 0; i < cfg.maxPlaysPerMain && !g.isGameOver(); i++) {
            checkDeadline(deadline);
            List<SpellAbility> next = pc.chooseSpellAbilityToPlay();
            if (next == null || next.isEmpty()) {
                return;
            }
            pc.playChosenSpellAbility(next.get(0));
            resolveAll(g, deadline);
        }
    }

    /** Resolves the whole stack with the controllers the copy has (heuristic AIs), checking state-based actions. */
    private static void resolveAll(Game g, long deadline) {
        Set<Card> affected = new HashSet<>();
        g.getAction().checkStateEffects(false, affected);
        g.getStack().addAllTriggeredAbilitiesToStack();
        int guard = 0;
        while (!g.getStack().isEmpty() && !g.isGameOver()) {
            if (++guard > 300) {
                throw new RolloutTooSlow();
            }
            checkDeadline(deadline);
            g.getStack().resolveStack();
            g.getAction().checkStateEffects(false, affected);
            g.getStack().addAllTriggeredAbilitiesToStack();
        }
    }

    /** With FCSIM_SEARCH_TRACE set to a file, one JSON line per searched decision is appended to it. */
    private static final String TRACE = System.getenv("FCSIM_SEARCH_TRACE");

    private void trace(Kind kind, List<Candidate> cands, int best, long nanos, JsonObject decision) {
        if (TRACE == null || TRACE.isEmpty()) {
            return;
        }
        JsonObject o = decision.deepCopy();
        o.addProperty("seat", player.getName());
        o.addProperty("turn", game.getPhaseHandler().getTurn());
        o.addProperty("phase", kind == Kind.MULLIGAN || kind == Kind.BOTTOM ? "MULLIGAN" : String.valueOf(game.getPhaseHandler().getPhase()));
        o.addProperty("kind", kind.name().toLowerCase());
        o.addProperty("ms", nanos / 1_000_000);
        try (java.io.FileWriter w = new java.io.FileWriter(TRACE, true)) {
            w.write(o.toString() + "\n");
        } catch (java.io.IOException ignored) {
            // the trace is only a convenience
        }
    }

    static long mix(long seed, int seat, int decision, int rollout) {
        long h = seed * 0x9E3779B97F4A7C15L;
        h ^= (seat + 1) * 0xC2B2AE3D27D4EB4FL;
        h = Long.rotateLeft(h, 31) * 0x165667B19E3779F9L;
        h ^= (decision + 1L) * 0xD6E8FEB86659FD93L;
        h = Long.rotateLeft(h, 27) * 0x9E3779B97F4A7C15L;
        h ^= (rollout + 1L) * 0xFF51AFD7ED558CCDL;
        h ^= h >>> 33;
        return h;
    }

    // ---- DeckBrain Combo Loops (ported from LlmPlayerController ActiveLoop) ----------------------------------------

    private static final class ActiveBrainLoop {
        final DeckBrain.ComboLoopRule rule;
        final Set<Integer> excludeFromFloat;
        final int turn;
        final PhaseType phase;
        final int baseStackSize;
        final Set<Integer> baseStackIds;
        int remainingIterations;
        int stepIdx;
        int actionsRun;
        final boolean hasDrawStep;

        ActiveBrainLoop(DeckBrain.ComboLoopRule rule, Set<Integer> excludeFromFloat, int turn,
                        PhaseType phase, int baseStackSize, Set<Integer> baseStackIds) {
            this.rule = rule;
            this.excludeFromFloat = excludeFromFloat;
            this.turn = turn;
            this.phase = phase;
            this.baseStackSize = baseStackSize;
            this.baseStackIds = baseStackIds;
            this.remainingIterations = rule.repeat;
            boolean draws = false;
            for (DeckBrain.ComboStepSpec s : rule.steps) {
                if (s.abilityContains.contains("draw")) {
                    draws = true;
                }
            }
            this.hasDrawStep = draws;
        }
    }

    private List<SpellAbility> tryStartComboLoop() {
        int turn = game.getPhaseHandler().getTurn();
        if (turn != loopCountTurn) {
            loopCountTurn = turn;
            loopTriggersThisTurn.clear();
        }
        for (DeckBrain.ComboLoopRule rule : brain.comboLoops) {
            int perTurn = loopTriggersThisTurn.getOrDefault(rule.name, 0);
            int perGame = loopTriggersThisGame.getOrDefault(rule.name, 0);
            if (!rule.canStart(game, player, perTurn, perGame)) {
                continue;
            }
            // Verify first step can match something right now (non-mana play or mana ability)
            DeckBrain.ComboStepSpec first = rule.steps.get(0);
            List<SpellAbility> plays = legalPlays();
            SpellAbility firstSa = matchComboStep(first, plays);
            if (firstSa == null && !first.isSpell) {
                firstSa = findManaAbilityForStep(first);
            }
            if (firstSa == null) {
                continue;
            }
            // Exclude every battlefield permanent referenced by any non-spell loop step (including mana abilities
            // like Basalt Monolith) so floatSafeManaSources never taps the loop's own pieces.
            Set<Integer> excludeFloat = new HashSet<>();
            for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
                for (DeckBrain.ComboStepSpec st : rule.steps) {
                    if (!st.isSpell && DeckBrain.matchesCard(c, st.cardAliases)) {
                        excludeFloat.add(c.getId());
                    }
                }
            }
            Set<Integer> baseIds = new HashSet<>();
            for (SpellAbilityStackInstance si : game.getStack()) {
                baseIds.add(si.getId());
            }
            activeLoop = new ActiveBrainLoop(rule, excludeFloat, turn, game.getPhaseHandler().getPhase(),
                    game.getStack().size(), baseIds);
            loopTriggersThisTurn.merge(rule.name, 1, Integer::sum);
            loopTriggersThisGame.merge(rule.name, 1, Integer::sum);
            brainStats.comboLoopsStarted++;
            return stepActiveLoop();
        }
        return null;
    }

    /**
     * Advance an active deterministic DeckBrain combo loop.
     * Returns singleton list with next stack ability, empty list to auto-pass while loop stack resolves,
     * or null when finished/aborted.
     */
    private List<SpellAbility> stepActiveLoop() {
        if (activeLoop == null) {
            return null;
        }
        if (activeLoop.remainingIterations <= 0
                || activeLoop.actionsRun >= MAX_LOOP_ACTIONS
                || game.getPhaseHandler().getTurn() != activeLoop.turn
                || game.getPhaseHandler().getPhase() != activeLoop.phase) {
            activeLoop = null;
            return null;
        }
        if (activeLoop.hasDrawStep && player.getCardsIn(ZoneType.Library).size() <= 3) {
            activeLoop = null;
            return null;
        }
        if (activeLoop.rule.stopAtPoolMana > 0 && activeLoop.stepIdx == 0
                && player.getManaPool().totalMana() >= activeLoop.rule.stopAtPoolMana) {
            activeLoop = null;
            return null;
        }
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (!activeLoop.baseStackIds.contains(si.getId()) && !player.equals(si.getActivatingPlayer())) {
                // Opponent responded to our loop: abort immediately so normal search can react
                activeLoop = null;
                return null;
            }
        }
        if (game.getStack().size() > activeLoop.baseStackSize) {
            return Collections.emptyList();
        }

        int inlineGuard = 0;
        while (activeLoop != null && inlineGuard++ < activeLoop.rule.steps.size() * 2 + 2) {
            if (activeLoop.remainingIterations <= 0 || activeLoop.actionsRun >= MAX_LOOP_ACTIONS) {
                activeLoop = null;
                return null;
            }
            if (activeLoop.stepIdx == 0 && activeLoop.rule.floatMana) {
                floatSafeManaSources(activeLoop.excludeFromFloat);
            }
            DeckBrain.ComboStepSpec step = activeLoop.rule.steps.get(activeLoop.stepIdx);
            List<SpellAbility> plays = legalPlays();
            SpellAbility chosen = matchComboStep(step, plays);
            if (chosen == null && !step.isSpell) {
                SpellAbility mana = findManaAbilityForStep(step);
                if (mana != null) {
                    try {
                        mana.setActivatingPlayer(player);
                        ComputerUtil.playNoStack(player, mana, game, false);
                        activeLoop.actionsRun++;
                        brainStats.comboLoopActions++;
                        advanceLoopCursor();
                        continue;
                    } catch (RuntimeException e) {
                        activeLoop = null;
                        return null;
                    }
                }
            }
            if (chosen == null || !populateLoopTargets(chosen, step)) {
                activeLoop = null;
                return null;
            }
            activeLoop.actionsRun++;
            brainStats.comboLoopActions++;
            JsonObject rec = new JsonObject();
            rec.addProperty("kind", "loop");
            rec.addProperty("rule", activeLoop.rule.name);
            rec.addProperty("step", activeLoop.stepIdx);
            rec.addProperty("remaining", activeLoop.remainingIterations);
            rec.addProperty("card", chosen.getHostCard() != null ? chosen.getHostCard().getName() : "");
            lastDecision = rec;
            if (recentDecisions.size() < 32) {
                recentDecisions.add(rec);
            }
            advanceLoopCursor();
            return Collections.singletonList(chosen);
        }
        activeLoop = null;
        return null;
    }

    private void advanceLoopCursor() {
        activeLoop.stepIdx++;
        if (activeLoop.stepIdx >= activeLoop.rule.steps.size()) {
            activeLoop.stepIdx = 0;
            activeLoop.remainingIterations--;
        }
    }

    private SpellAbility matchComboStep(DeckBrain.ComboStepSpec step, List<SpellAbility> plays) {
        for (SpellAbility sa : plays) {
            if (step.matches(sa)) {
                return sa;
            }
        }
        return null;
    }

    private SpellAbility findManaAbilityForStep(DeckBrain.ComboStepSpec step) {
        for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
            if (c.isPhasedOut() || !DeckBrain.matchesCard(c, step.cardAliases)) continue;
            if (c.isCreature() && c.isSick() && !c.hasKeyword("Haste")) continue;
            for (SpellAbility ma : c.getManaAbilities()) {
                if (ma == null) continue;
                try {
                    ma.setActivatingPlayer(player);
                    if (!ma.canPlay()) continue;
                    if (step.matches(ma)) {
                        return ma;
                    }
                } catch (RuntimeException ignored) {
                }
            }
        }
        return null;
    }

    private boolean populateLoopTargets(SpellAbility chosen, DeckBrain.ComboStepSpec step) {
        chosen.setActivatingPlayer(player);
        for (SpellAbility cur = chosen; cur != null; cur = cur.getSubAbility()) {
            if (!cur.usesTargeting()) continue;
            cur.setActivatingPlayer(player);
            if (!cur.getTargets().isEmpty()) continue;
            TargetRestrictions tgt = cur.getTargetRestrictions();
            if (tgt == null) continue;
            int min = tgt.getMinTargets(cur.getHostCard(), cur);
            if (min <= 0) continue;
            if (step.targetOpponent) {
                Player bestOpp = null;
                for (GameEntity ge : tgt.getAllCandidates(cur, false)) {
                    if (ge instanceof Player p && player.isOpponentOf(p) && p.isInGame()) {
                        if (bestOpp == null || p.getLife() > bestOpp.getLife()) {
                            bestOpp = p;
                        }
                    }
                }
                if (bestOpp != null) {
                    cur.resetTargets();
                    cur.getTargets().add(bestOpp);
                    continue;
                }
            }
            List<GameObject> best = topTargets(cur, 1);
            if (!best.isEmpty()) {
                cur.resetTargets();
                cur.getTargets().add(best.get(0));
            } else {
                return false;
            }
        }
        return true;
    }

    private void floatSafeManaSources(Set<Integer> excludeCardIds) {
        List<Card> perms = new ArrayList<>(player.getCardsIn(ZoneType.Battlefield));
        for (Card c : perms) {
            if (c.isTapped() || (excludeCardIds != null && excludeCardIds.contains(c.getId()))) continue;
            if (c.isCreature() && c.isSick() && !c.hasKeyword("Haste")) continue;
            List<SpellAbility> manaAbilities = ComputerUtilMana.getAIPlayableMana(c);
            if (manaAbilities == null || manaAbilities.isEmpty()) continue;
            SpellAbility best = null;
            int bestScore = -1;
            for (SpellAbility ma : manaAbilities) {
                if (ma == null || !ma.isManaAbility()) continue;
                try {
                    ma.setActivatingPlayer(player);
                    if (!ma.canPlay()) continue;
                    if (ma.getPayCosts() == null || !ma.getPayCosts().hasOnlySpecificCostType(CostTap.class)) continue;
                    if (ComputerUtilMana.estimateTapDamage(player, ma) > 0) continue;
                    String prod = ma.getManaPart() != null ? ma.getManaPart().getOrigProduced() : "";
                    int amt = prod != null && prod.contains(" ") ? prod.trim().split("\\s+").length : 1;
                    if (ma.getParam("Amount") != null) {
                        try {
                            amt = Integer.parseInt(ma.getParam("Amount"));
                        } catch (NumberFormatException ignored) {
                        }
                    }
                    if (amt > bestScore) {
                        bestScore = amt;
                        best = ma;
                    }
                } catch (RuntimeException ignored) {
                }
            }
            if (best != null) {
                try {
                    best.setActivatingPlayer(player);
                    ComputerUtil.playNoStack(player, best, game, false);
                } catch (RuntimeException ignored) {
                }
            }
        }
    }

    // ---- Bookkeeping -----------------------------------------------------------------------------------------------

    /** The per-turn search budget and tactical pass latches reset on a new turn. */
    private void newTurn() {
        int turn = game.getPhaseHandler().getTurn();
        if (turn != turnOfSearchCount) {
            turnOfSearchCount = turn;
            searchesThisTurn = 0;
            clearPassLatches();
        }
    }

    private String stackSignature() {
        if (game.getStack().isEmpty()) {
            return "";
        }
        StringBuilder sb = new StringBuilder();
        for (SpellAbilityStackInstance si : game.getStack()) {
            sb.append(si.getId()).append(',');
        }
        return sb.toString();
    }

    private String topTriggerKey(PhaseType phase) {
        if (game.getStack().isEmpty()) {
            return null;
        }
        SpellAbilityStackInstance topSi = game.getStack().peek();
        if (topSi == null || !topSi.isTrigger() || topSi.getSourceCard() == null) {
            return null;
        }
        String desc = topSi.getStackDescription();
        if (desc == null) {
            desc = "";
        } else if (desc.length() > 80) {
            desc = desc.substring(0, 80);
        }
        return game.getPhaseHandler().getTurn() + "|" + (phase != null ? phase.name() : "") + "|"
                + topSi.getSourceCard().getName() + "|" + desc;
    }

    private void syncState() {
        newTurn();
        int turn = game.getPhaseHandler().getTurn();
        String stackSig = stackSignature();
        int handSize = player.getCardsIn(ZoneType.Hand).size();
        int myLife = player.getLife();
        if (handSize != lastHandSize) {
            lastHandSize = handSize;
            passedTriggerKeys.clear();
        }
        if (myLife != lastLife) {
            lastLife = myLife;
            passedTriggerKeys.clear();
        }
        int lifeSum = 0;
        int allHands = 0;
        int allGraves = 0;
        for (Player p : game.getPlayers()) {
            lifeSum += p.getLife();
            allHands += p.getCardsIn(ZoneType.Hand).size();
            allGraves += p.getCardsIn(ZoneType.Graveyard).size();
        }
        int tapped = 0;
        int ptSum = 0;
        int counterSum = 0;
        for (Card c : game.getCardsIn(ZoneType.Battlefield)) {
            if (c.isTapped()) {
                tapped++;
            }
            if (c.isCreature()) {
                ptSum += c.getNetPower() + c.getNetToughness();
            }
            if (c.hasCounters()) {
                counterSum += c.getCounters().size();
            }
        }
        String key = turn + "|" + game.getPhaseHandler().getPhase() + "|" + stackSig + "|"
                + handSize + "|" + allHands + "|" + allGraves + "|"
                + game.getCardsIn(ZoneType.Battlefield).size() + "|" + tapped + "|" + ptSum + "|" + counterSum + "|"
                + player.getLandsPlayedThisTurn() + "|" + player.getManaPool().totalMana() + "|"
                + game.getStack().getSpellsCastThisTurn().size() + "|" + lifeSum;
        if (key.equals(lastStateKey)) {
            if (lastChosenKey != null) {
                failedInState.add(lastChosenKey); // it was chosen and nothing changed: it did not go through
                stats.repeated++;
            }
        } else {
            lastStateKey = key;
            failedInState.clear();
        }
        lastChosenKey = null;
    }

    /** Once a turn, after combat: every player's evaluator score, for calibrating the softmax temperature.
     * Only the elected searching seat samples, and only when using Forge's heuristic evaluator (avoids 4x duplicate bloat). */
    private void sampleScores() {
        if (!emitScoreSamples || cfg.learned != null) {
            return;
        }
        PhaseHandler ph = game.getPhaseHandler();
        int turn = ph.getTurn();
        if (turn == scoreSampleTurn || ph.getPhase() == null || !ph.getPhase().isAfter(PhaseType.COMBAT_DAMAGE)) {
            return;
        }
        scoreSampleTurn = turn;
        try {
            double[] s = SearchEval.scores(game, 0);
            JsonArray row = new JsonArray();
            row.add(turn);
            for (double v : s) {
                if (Double.isNaN(v)) {
                    row.add((Number) null);
                } else {
                    row.add(Math.round(v));
                }
            }
            stats.scoreSamples.add(row);
        } catch (RuntimeException ignored) {
            // a sample is not worth a crash
        }
    }

    static String saKey(SpellAbility sa) {
        Card host = sa.getHostCard();
        return (host != null ? host.getId() : -1) + "::" + (sa.isLandAbility() ? "LAND" : sa.isSpell() ? "SPELL" : "ACT")
                + "::" + sa.getDescription();
    }

    /** What the search did in one seat over a game. */
    static final class Stats {
        int prioritySearched;
        int attackSearched;
        int single;
        int unsearched;
        int cappedTurns;
        int repeated;
        int deviations;
        /** Decisions where the best candidate's mean gain over the heuristic's choice was positive but not shown (it stood). */
        int withinMargin;
        /** Decisions that got rollouts past the first R seeds, and those rollouts. */
        int extended;
        int extraRollouts;
        /** Decisions whose rollout budget ran out with a challenger still unresolved (the heuristic's choice stood). */
        int unresolved;
        /** Candidates not played again after a rollout failed for a reason no seed would change. */
        int pruned;
        /** Priority passes skipped by tactical latches, low-yield empty-stack phase gating, or empty-hand fast-path. */
        int gatedPasses;
        /** Priority passes taken via the empty-hand / no-external-plays fast-path without calling legalPlays(). */
        int fastPasses;
        /** Duplicate rollouts skipped because seed r=0 was provably deterministic. */
        int deterministicSkips;
        /** Decisions over their wall-clock cap, decided on the seeds played by then. */
        int cappedDecisions;
        /** Turns played in mulligan rollouts. */
        int mulliganTurns;
        /** Decisions of an LLM seat given facts, and the time their rollouts took. */
        int factDecisions;
        long factNanos;
        /** The paired standard error of each candidate's gain over the heuristic's choice (for setting the margin). */
        final List<Double> pairedSe = new ArrayList<>();
        /** At each decision where another candidate scored best, its paired gain over the heuristic's choice. */
        final List<Double> bestGain = new ArrayList<>();

        private static JsonObject quantiles(List<Double> values) {
            double[] a = values.stream().mapToDouble(Double::doubleValue).sorted().toArray();
            JsonObject q = new JsonObject();
            q.addProperty("n", a.length);
            for (double f : new double[]{0.1, 0.25, 0.5, 0.75, 0.9}) {
                q.addProperty("p" + Math.round(f * 100), Math.round(a[Math.min(a.length - 1, (int) (a.length * f))] * 1e5) / 1e5);
            }
            return q;
        }
        /** Per kind of decision: how many came up, how many were searched, what they cost and how often they changed it. */
        static final class KindStats {
            int seen;
            int searched;
            int deviations;
            long candidates;
            final List<Long> nanos = new ArrayList<>();
        }

        final Map<Kind, KindStats> byKind = new java.util.EnumMap<>(Kind.class);

        KindStats kind(Kind k) {
            return byKind.computeIfAbsent(k, x -> new KindStats());
        }

        /** Candidates that are a play with modes or targets chosen here, and those left out over the cap. */
        int choiceCandidates;
        int choicesOverCap;
        long candidates;
        long rollouts;
        long extraTurnsPlayed;
        /** Whole turns played past a rollout's own turn, to its horizon. */
        long horizonTurns;
        int fallbacks;
        final Map<String, Integer> fallbackReasons = new LinkedHashMap<>();
        int failures;
        final Map<String, Integer> skipped = new LinkedHashMap<>();
        final Map<String, Integer> failureReasons = new LinkedHashMap<>();
        final Map<String, Integer> deviationKinds = new LinkedHashMap<>();
        long stackEntries;
        long stackAbilities;
        long stackCopied;
        final Map<String, Integer> stackDropReasons = new LinkedHashMap<>();
        final List<Long> copyNanos = new ArrayList<>();
        final List<Long> rolloutNanos = new ArrayList<>();
        final List<Long> evalNanos = new ArrayList<>();
        final List<Long> decisionNanos = new ArrayList<>();
        final JsonArray scoreSamples = new JsonArray();

        void fallback(String why) {
            fallbacks++;
            fallbackReasons.merge(why, 1, Integer::sum);
        }

        /** A legal play left out of the candidates because its rollouts could not make it (see priorityCandidates). */
        void skip(String why) {
            skipped.merge(why, 1, Integer::sum);
        }

        /** What a rollout's copy kept of the stack: entries, how many of them abilities, how many copied. */
        void stack(Game game, forge.ai.simulation.GameCopier copier) {
            if (game.getStack().isEmpty()) {
                return;
            }
            for (forge.game.spellability.SpellAbilityStackInstance si : game.getStack()) {
                stackEntries++;
                if (!si.isSpell()) {
                    stackAbilities++;
                }
            }
            stackCopied += copier.getStackEntriesCopied();
            if (copier.getStackEntriesDropped() > 0) {
                String why = String.valueOf(copier.getLastStackDropReason()).replaceAll("\\(\\d+\\)", "(N)");
                why = why.length() > 120 ? why.substring(0, 120) : why;
                String key = stackDropReasons.size() < 15 || stackDropReasons.containsKey(why) ? why : "other";
                stackDropReasons.merge(key, copier.getStackEntriesDropped(), Integer::sum);
            }
        }

        void failure(String why) {
            failures++;
            String key = failureReasons.size() < 25 || failureReasons.containsKey(why) ? why : "other";
            failureReasons.merge(key, 1, Integer::sum);
        }

        void note(String heuristic, String chosen) {
            String kind = kindOf(heuristic) + " -> " + kindOf(chosen);
            if (deviationKinds.size() < 30 || deviationKinds.containsKey(kind)) {
                deviationKinds.merge(kind, 1, Integer::sum);
            }
        }

        private static String kindOf(String label) {
            int sp = label.indexOf(' ');
            if (label.startsWith("the heuristic's attack") || label.startsWith("no attack") || label.startsWith("pass")) {
                return label.startsWith("the heuristic's attackers at") ? "heuristic attackers redirected" : label;
            }
            if (label.startsWith("everything at")) {
                return "everything at one opponent";
            }
            return sp > 0 ? label.substring(0, sp) : label;
        }

        /** Like {@link #timing}, in microseconds: an evaluation is far quicker than a rollout. */
        private static JsonObject timingMicros(List<Long> nanos) {
            JsonObject o = new JsonObject();
            o.addProperty("n", nanos.size());
            if (nanos.isEmpty()) {
                return o;
            }
            long[] a = nanos.stream().mapToLong(Long::longValue).toArray();
            Arrays.sort(a);
            o.addProperty("median_us", Math.round(a[a.length / 2] / 1e3));
            o.addProperty("p90_us", Math.round(a[Math.min(a.length - 1, (int) Math.floor(a.length * 0.9))] / 1e3));
            o.addProperty("max_us", Math.round(a[a.length - 1] / 1e3));
            return o;
        }

        private static JsonObject timing(List<Long> nanos) {
            JsonObject o = new JsonObject();
            o.addProperty("n", nanos.size());
            if (nanos.isEmpty()) {
                return o;
            }
            long[] a = nanos.stream().mapToLong(Long::longValue).toArray();
            Arrays.sort(a);
            long total = 0;
            for (long v : a) {
                total += v;
            }
            o.addProperty("median_ms", Math.round(a[a.length / 2] / 1e5) / 10.0);
            o.addProperty("p90_ms", Math.round(a[Math.min(a.length - 1, (int) Math.floor(a.length * 0.9))] / 1e5) / 10.0);
            o.addProperty("max_ms", Math.round(a[a.length - 1] / 1e5) / 10.0);
            o.addProperty("total_s", Math.round(total / 1e8) / 10.0);
            return o;
        }

        JsonObject toJson() {
            JsonObject o = new JsonObject();
            if (factDecisions > 0) {
                o.addProperty("fact_decisions", factDecisions);
                o.addProperty("fact_seconds", Math.round(factNanos / 1e7) / 100.0);
            }
            o.addProperty("priority_searched", prioritySearched);
            o.addProperty("attack_searched", attackSearched);
            o.addProperty("single_candidate", single);
            o.addProperty("unsearched", unsearched);
            o.addProperty("over_turn_cap", cappedTurns);
            o.addProperty("repeated_state", repeated);
            o.addProperty("extra_turns_played", extraTurnsPlayed);
            o.addProperty("horizon_turns", horizonTurns);
            o.addProperty("deviations_from_heuristic", deviations);
            o.addProperty("within_margin", withinMargin);
            o.addProperty("extended", extended);
            o.addProperty("extra_rollouts", extraRollouts);
            o.addProperty("unresolved", unresolved);
            o.addProperty("pruned_candidates", pruned);
            o.addProperty("gated_passes", gatedPasses);
            o.addProperty("fast_passes", fastPasses);
            o.addProperty("deterministic_skips", deterministicSkips);
            o.addProperty("capped_decisions", cappedDecisions);
            o.addProperty("mulligan_turns_played", mulliganTurns);
            if (!pairedSe.isEmpty()) {
                o.add("paired_se", quantiles(pairedSe));
            }
            if (!bestGain.isEmpty()) {
                o.add("best_gain", quantiles(bestGain));
            }
            JsonObject bk = new JsonObject();
            for (Map.Entry<Kind, KindStats> e : byKind.entrySet()) {
                KindStats k = e.getValue();
                JsonObject ko = new JsonObject();
                ko.addProperty("seen", k.seen);
                ko.addProperty("searched", k.searched);
                ko.addProperty("deviations", k.deviations);
                ko.addProperty("candidates", k.candidates);
                ko.add("decision", timing(k.nanos));
                bk.add(e.getKey().name().toLowerCase(), ko);
            }
            o.add("by_kind", bk);
            o.addProperty("choice_candidates", choiceCandidates);
            o.addProperty("choices_over_cap", choicesOverCap);
            o.addProperty("candidates", candidates);
            o.addProperty("rollouts", rollouts);
            o.addProperty("rollout_failures", failures);
            JsonObject sk = new JsonObject();
            skipped.forEach(sk::addProperty);
            o.add("candidates_skipped", sk);
            JsonObject fr = new JsonObject();
            failureReasons.forEach(fr::addProperty);
            o.add("rollout_failure_reasons", fr);
            o.addProperty("stack_entries", stackEntries);
            o.addProperty("stack_abilities", stackAbilities);
            o.addProperty("stack_entries_copied", stackCopied);
            JsonObject sd = new JsonObject();
            stackDropReasons.forEach(sd::addProperty);
            o.add("stack_drop_reasons", sd);
            o.addProperty("fallbacks", fallbacks);
            JsonObject fb = new JsonObject();
            fallbackReasons.forEach(fb::addProperty);
            o.add("fallback_reasons", fb);
            JsonObject dk = new JsonObject();
            deviationKinds.forEach(dk::addProperty);
            o.add("deviation_kinds", dk);
            o.add("copy", timing(copyNanos));
            o.add("rollout", timing(rolloutNanos));
            o.add("evaluation", timingMicros(evalNanos));
            o.add("decision", timing(decisionNanos));
            if (scoreSamples.size() > 0) {
                o.add("score_samples", scoreSamples);
            }
            return o;
        }
    }
}
