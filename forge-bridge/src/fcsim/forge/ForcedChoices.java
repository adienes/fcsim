package fcsim.forge;

import forge.ai.AiPlayDecision;
import forge.ai.PlayerControllerAi;
import forge.card.CardStateName;
import forge.game.Game;
import forge.game.GameEntity;
import forge.game.GameObject;
import forge.game.ability.AbilityUtils;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.combat.Combat;
import forge.game.combat.CombatUtil;
import forge.game.player.DelayedReveal;
import forge.game.player.Player;
import forge.game.player.PlayerActionConfirmMode;
import forge.game.spellability.Spell;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityPredicates;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetRestrictions;
import forge.game.trigger.WrappedAbility;
import forge.game.zone.ZoneType;
import forge.util.collect.FCollectionView;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.function.Predicate;

/**
 * A seat in a game copy, for the one decision a rollout samples (and optionally greedy free-cast PlayEffect handling
 * during the rest of the rollout): it answers that decision as the candidate says, once, and is Forge's heuristic AI
 * for everything else. Installed with {@link Player#runWithController} around what asks it: the resolution of a
 * "you may cast" offer (a Play effect), an optional trigger, a spell-copy target choice ({@code chooseNewTargetsForCopy}),
 * or the declaration of blockers. {@link #consumed} says the decision came up in the copy, {@link #mismatch} that the
 * candidate was not among the copy's options: either way the rollout is not a sample of that candidate.
 *
 * <p>In {@link #rolloutController} mode (no forced decision pending), it acts as a lightweight heuristic rollout
 * controller that greedily casts the highest-MV legal free spell offered by {@code WithoutManaCost} Play effects
 * (such as Gandalf, Party Guest's combat trigger) instead of Forge's raw {@code PlayAi} declining them.
 */
final class ForcedChoices extends PlayerControllerAi {
    private enum Mode { OFFER, TRIGGER, BLOCKS, COPY_TARGET, ROLLOUT }

    private final Mode mode;
    /** OFFER: the card to cast from the offer (in the copy), or null to decline it. */
    private final Card offer;
    /** TRIGGER: the answer to "you may". */
    private final boolean answer;
    /** BLOCKS: each blocker (in the copy) and the attacker it blocks. */
    private final Map<Card, Card> blocks;
    /** COPY_TARGET: the new target to aim the spell copy at (in the copy). */
    private final GameObject copyTarget;
    /** Whether free WithoutManaCost PlayEffect offers (when not forced) should greedily cast the highest-MV legal spell. */
    private final boolean greedyOffers;
    /** Optional DeckBrain for fast (<0.1ms) tutor picks inside rollouts, matching BrainRolloutController. */
    private final DeckBrain brain;
    private boolean pending;
    /** OFFER: the candidate's card was picked, and its cast is still to come (Forge's AI casts a card picked). */
    private boolean castPending;
    boolean consumed;
    boolean mismatch;
    /** OFFER: the candidate's card was picked, and could not be cast (no legal target, say). */
    boolean castFailed;

    private ForcedChoices(Game game, Player p, Mode mode, Card offer, boolean answer, Map<Card, Card> blocks,
            GameObject copyTarget, boolean greedyOffers, boolean pending) {
        super(game, p, p.getLobbyPlayer());
        getAi().setUseSimulation(null);
        this.mode = mode;
        this.offer = offer;
        this.answer = answer;
        this.blocks = blocks;
        this.copyTarget = copyTarget;
        this.greedyOffers = greedyOffers;
        DeckBrain lobbyBrain = null;
        if (p.getLobbyPlayer() instanceof SearchLobbyPlayer slp && slp.brain() != null && !slp.brain().tutors.isEmpty()) {
            lobbyBrain = slp.brain();
        } else if (p.getLobbyPlayer() instanceof HybridLobbyPlayer hlp && hlp.brain() != null && !hlp.brain().tutors.isEmpty()) {
            lobbyBrain = hlp.brain();
        }
        this.brain = lobbyBrain;
        this.pending = pending;
    }

    static ForcedChoices offer(Game game, Player p, Card offer) {
        return offer(game, p, offer, false);
    }

    static ForcedChoices offer(Game game, Player p, Card offer, boolean greedyOffers) {
        return new ForcedChoices(game, p, Mode.OFFER, offer, false, null, null, greedyOffers, true);
    }

    static ForcedChoices trigger(Game game, Player p, boolean answer) {
        return trigger(game, p, answer, false);
    }

    static ForcedChoices trigger(Game game, Player p, boolean answer, boolean greedyOffers) {
        return new ForcedChoices(game, p, Mode.TRIGGER, null, answer, null, null, greedyOffers, true);
    }

    static ForcedChoices blocks(Game game, Player p, Map<Card, Card> blocks) {
        return new ForcedChoices(game, p, Mode.BLOCKS, null, false, blocks, null, false, true);
    }

    static ForcedChoices copyTarget(Game game, Player p, GameObject copyTarget, boolean greedyOffers) {
        return new ForcedChoices(game, p, Mode.COPY_TARGET, null, false, null, copyTarget, greedyOffers, true);
    }

    /** Lightweight rollout controller for {@code meSim} that greedily casts free PlayEffect offers. */
    static ForcedChoices rolloutController(Game game, Player p) {
        return new ForcedChoices(game, p, Mode.ROLLOUT, null, false, null, null, true, false);
    }

    static boolean isOffer(SpellAbility sa) {
        return sa != null && sa.getApi() == ApiType.Play;
    }

    static boolean isFreeOffer(SpellAbility sa) {
        return isOffer(sa) && sa.hasParam("WithoutManaCost");
    }

    /** Marks {@code chosen} as the picked PlayEffect card so {@link PlayerControllerAi#playSaFromPlayEffect} casts it. */
    static void castChosen(PlayerControllerAi ctrl, Card chosen) {
        ctrl.setPlayEffectPick(chosen);
    }

    private static boolean hasFreePlayOffer(WrappedAbility wrapper) {
        if (wrapper == null) {
            return false;
        }
        for (SpellAbility a = wrapper.getWrappedAbility(); a != null; a = a.getSubAbility()) {
            if (isFreeOffer(a)) {
                return true;
            }
        }
        return false;
    }

    private static boolean onlyStackTargets(SpellAbility sa) {
        if (sa == null || !sa.usesTargeting()) {
            return false;
        }
        TargetRestrictions tgt = sa.getTargetRestrictions();
        if (tgt == null) {
            return false;
        }
        List<ZoneType> zones = tgt.getZone();
        return zones != null && !zones.isEmpty() && zones.size() == 1 && zones.get(0) == ZoneType.Stack;
    }

    private boolean hasOpponentSpellOnStack() {
        for (SpellAbilityStackInstance si : getGame().getStack()) {
            SpellAbility s = si.getSpellAbility();
            if (s != null && s.isSpell() && player.isOpponentOf(s.getActivatingPlayer())) {
                return true;
            }
        }
        return false;
    }

    /** Whether {@code card} can legally be cast right now from the free {@code WithoutManaCost} Play effect {@code sa}. */
    private boolean canCastFree(Card card, SpellAbility offerSa) {
        if (card == null || offerSa == null) {
            return false;
        }
        try {
            Predicate<SpellAbility> validSA = offerSa.hasParam("ValidSA")
                    ? SpellAbilityPredicates.isValid(offerSa.getParam("ValidSA").split(","), player, offerSa.getHostCard(), offerSa)
                    : null;
            List<SpellAbility> sas = AbilityUtils.getSpellsFromPlayEffect(
                    card, player, CardStateName.Original, false, validSA);
            if (sas == null || sas.isEmpty()) {
                return false;
            }
            for (SpellAbility sp : sas) {
                if (sp == null) {
                    continue;
                }
                if (sp.isLandAbility()) {
                    sp.setActivatingPlayer(player);
                    if (sp.canPlay()) {
                        return true;
                    }
                    continue;
                }
                if (!(sp instanceof Spell)) {
                    continue;
                }
                SpellAbility copy = sp.copyWithNoManaCost(player);
                if (!(copy instanceof Spell spellCopy)) {
                    continue;
                }
                // Avoid wasting a free cast on a counterspell/copy spell when no opponent spell is on the stack.
                if (onlyStackTargets(spellCopy) && !hasOpponentSpellOnStack()) {
                    continue;
                }
                if (getAi().canPlayFromEffectAI(spellCopy, false, true) == AiPlayDecision.WillPlay) {
                    return true;
                }
                // Fall back to mandatory=true so high-impact free spells Forge's PlayAi declines (Time Warp,
                // Concentrate, River's Rebuke) are cast, while refusing untargeted symmetric sweepers that destroy
                // our own leading board when PlayAi already declined them.
                if (!isUntargetedBoardWipe(spellCopy)
                        && getAi().canPlayFromEffectAI(spellCopy, true, true) == AiPlayDecision.WillPlay) {
                    return true;
                }
            }
        } catch (RuntimeException ignored) {
            return false;
        }
        return false;
    }

    private static boolean isUntargetedBoardWipe(SpellAbility sa) {
        if (sa == null || sa.usesTargeting()) {
            return false;
        }
        ApiType api = sa.getApi();
        return api == ApiType.DestroyAll || api == ApiType.DamageAll || api == ApiType.ChangeZoneAll;
    }

    /** Picks the highest-MV legally castable card from a free PlayEffect offer (tie-breaking toward {@code heuristicPick}). */
    private <T extends GameEntity> T pickHighestMvFree(FCollectionView<T> optionList, SpellAbility sa, T heuristicPick) {
        T best = null;
        int bestCmc = -1;
        for (T o : optionList) {
            if (!(o instanceof Card c) || !canCastFree(c, sa)) {
                continue;
            }
            int cmc = c.getCMC();
            if (best == null || cmc > bestCmc || (cmc == bestCmc && o == heuristicPick)) {
                best = o;
                bestCmc = cmc;
            }
        }
        return best;
    }

    @Override
    public boolean playSaFromPlayEffect(SpellAbility tgtSA) {
        Card host = tgtSA.getHostCard();
        boolean forced = castPending && offer != null && host != null && host.getId() == offer.getId();
        boolean cast = super.playSaFromPlayEffect(tgtSA);
        if (forced) {
            castPending = false;
            if (!cast) {
                castFailed = true; // the candidate's card cannot be cast in the copy
            }
        }
        return cast;
    }

    /** The candidate's card is the pick: Forge's AI casts it (PlayerControllerAi.playSaFromPlayEffect). */
    private void pick(Card c) {
        castChosen(this, c);
        castPending = c != null;
    }

    @Override
    public <T extends GameEntity> T chooseSingleEntityForEffect(FCollectionView<T> optionList, DelayedReveal delayedReveal,
            SpellAbility sa, String title, boolean isOptional, Player targetedPlayer, Map<String, Object> params) {
        if (mode == Mode.OFFER && pending && isOffer(sa)) {
            if (!isOptional && optionList.size() == 1) {
                // a lone card: Forge asks "cast it?" next (confirmAction), where the forced answer is given
                T only = optionList.get(0);
                if (offer != null && only != offer) {
                    mismatch = true;
                    pending = false;
                }
                return only;
            }
            pending = false;
            consumed = true;
            if (offer == null) {
                if (!isOptional) {
                    mismatch = true; // an effect that does not let it decline
                    return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, false, targetedPlayer, params);
                }
                pick(null);
                return null;
            }
            for (T o : optionList) {
                if (o == offer) {
                    pick(offer);
                    return o;
                }
            }
            mismatch = true;
            return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
        }
        if (greedyOffers && isFreeOffer(sa) && optionList != null && !optionList.isEmpty()) {
            if (delayedReveal != null) {
                reveal(delayedReveal);
            }
            if (!isOptional && optionList.size() == 1) {
                // Single card: Forge asks confirmAction next; let confirmAction decide and call castChosen.
                return optionList.get(0);
            }
            T heuristicPick = super.chooseSingleEntityForEffect(optionList, null, sa, title, isOptional, targetedPlayer, params);
            T best = pickHighestMvFree(optionList, sa, heuristicPick);
            if (best instanceof Card bestCard) {
                castChosen(this, bestCard);
                return best;
            }
            if (isOptional) {
                castChosen(this, null);
                return null;
            }
            return heuristicPick;
        }
        return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
    }

    @Override
    public boolean confirmAction(SpellAbility sa, PlayerActionConfirmMode confirmMode, String message, List<String> options,
            Card cardToShow, Map<String, Object> params) {
        if (mode == Mode.OFFER && pending && isOffer(sa)) {
            pending = false;
            consumed = true;
            if (offer != null && cardToShow != null && cardToShow != offer) {
                mismatch = true;
            }
            pick(offer);
            return offer != null;
        }
        if (greedyOffers && isFreeOffer(sa) && cardToShow != null) {
            if (canCastFree(cardToShow, sa)) {
                castChosen(this, cardToShow);
                return true;
            }
            castChosen(this, null);
            return false;
        }
        return super.confirmAction(sa, confirmMode, message, options, cardToShow, params);
    }

    @Override
    public boolean confirmTrigger(WrappedAbility wrapper) {
        if (mode == Mode.TRIGGER && pending) {
            pending = false;
            consumed = true;
            return answer;
        }
        if ((mode == Mode.OFFER || mode == Mode.COPY_TARGET) && pending) {
            return true; // the offer/copy is made while the trigger resolves: in the game it was already accepted
        }
        if (greedyOffers && hasFreePlayOffer(wrapper)) {
            return true;
        }
        return super.confirmTrigger(wrapper);
    }

    @Override
    protected void chooseNewTargetsForCopy(SpellAbility copy) {
        if (mode == Mode.COPY_TARGET && pending) {
            pending = false;
            consumed = true;
            if (copyTarget != null && copy != null && copy.usesTargeting() && copy.canTarget(copyTarget)) {
                copy.resetTargets();
                copy.getTargets().add(copyTarget);
                return;
            }
            mismatch = true;
        }
        super.chooseNewTargetsForCopy(copy);
        // Generic rules fix for rollouts: Forge's AI often aims a stack-targeting spell copy at the currently
        // resolving spell on top of the stack, which immediately leaves the stack and fizzles the copy.
        if (greedyOffers && copy != null && copy.usesTargeting() && onlyStackTargets(copy)
                && !getGame().getStack().isEmpty()) {
            SpellAbility topResolving = getGame().getStack().peekAbility();
            GameObject cur = copy.getTargets() != null && !copy.getTargets().isEmpty() ? copy.getTargets().get(0) : null;
            if (cur == topResolving) {
                boolean counterOnly = copy.getApi() == ApiType.Counter;
                SpellAbility bestOpp = null;
                int bestOppCmc = -1;
                SpellAbility bestAny = null;
                int bestAnyCmc = -1;
                for (SpellAbilityStackInstance si : getGame().getStack()) {
                    SpellAbility cand = si.getSpellAbility();
                    if (cand == null || cand == topResolving || !copy.canTarget(cand)) {
                        continue;
                    }
                    int cmc = cand.getHostCard() != null ? cand.getHostCard().getCMC() : 0;
                    if (player.isOpponentOf(cand.getActivatingPlayer())) {
                        if (bestOpp == null || cmc > bestOppCmc) {
                            bestOpp = cand;
                            bestOppCmc = cmc;
                        }
                    }
                    if (!counterOnly && (bestAny == null || cmc > bestAnyCmc)) {
                        bestAny = cand;
                        bestAnyCmc = cmc;
                    }
                }
                SpellAbility chosen = bestOpp != null ? bestOpp : bestAny;
                if (chosen != null) {
                    copy.resetTargets();
                    copy.getTargets().add(chosen);
                }
            }
        }
    }

    @Override
    public void declareBlockers(Player defender, Combat combat) {
        if (mode != Mode.BLOCKS || !pending || !defender.equals(player)) {
            super.declareBlockers(defender, combat);
            return;
        }
        pending = false;
        consumed = true;
        for (Card b : new ArrayList<>(combat.getAllBlockers())) {
            if (b.getController().equals(defender)) {
                combat.undoBlockingAssignment(b);
            }
        }
        for (Map.Entry<Card, Card> e : blocks.entrySet()) {
            if (CombatUtil.canBlock(e.getValue(), e.getKey(), combat)) {
                combat.addBlocker(e.getValue(), e.getKey());
            } else {
                mismatch = true;
            }
        }
    }

    @Override
    public Card chooseSingleCardForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                              CardCollection fetchList, DelayedReveal delayedReveal,
                                              String selectPrompt, boolean isOptional, Player decider) {
        if (brain != null && SearchPlayerController.isOwnLibrarySearch(player, origin, sa, fetchList, decider)) {
            Card pick = brain.chooseSingleTutor(getGame(), player, sa, fetchList);
            if (pick != null) {
                return pick;
            }
        }
        return super.chooseSingleCardForZoneChange(destination, origin, sa, fetchList, delayedReveal, selectPrompt, isOptional, decider);
    }

    @Override
    public List<Card> chooseCardsForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                               CardCollection fetchList, int min, int max, DelayedReveal delayedReveal,
                                               String selectPrompt, Player decider) {
        if (brain != null && SearchPlayerController.isOwnLibrarySearch(player, origin, sa, fetchList, decider)) {
            boolean diffNames = sa != null && sa.hasParam("DifferentNames");
            List<Card> picks = brain.chooseMultiTutor(getGame(), player, sa, fetchList, min, max, diffNames, true);
            if (picks != null && picks.size() >= min) {
                return picks;
            }
        }
        return super.chooseCardsForZoneChange(destination, origin, sa, fetchList, min, max, delayedReveal, selectPrompt, decider);
    }

    @Override
    public CardCollectionView chooseCardsForEffect(CardCollectionView sourceList, SpellAbility sa, String title,
                                                   int min, int max, boolean isOptional, Map<String, Object> params) {
        if (brain != null && SearchPlayerController.isPositiveOwnLibraryDig(player, sa, sourceList)) {
            boolean diffNames = sa != null && sa.hasParam("DifferentNames");
            List<Card> picks = brain.chooseMultiTutor(getGame(), player, sa, new ArrayList<>(sourceList),
                    min, max, diffNames, true);
            if (picks != null && picks.size() >= min) {
                return new CardCollection(picks);
            }
        }
        return super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
    }
}
