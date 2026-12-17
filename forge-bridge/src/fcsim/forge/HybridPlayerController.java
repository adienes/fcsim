package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import forge.LobbyPlayer;
import forge.ai.PlayerControllerAi;
import forge.game.Game;
import forge.game.GameEntity;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.combat.Combat;
import forge.game.combat.CombatUtil;
import forge.game.player.DelayedReveal;
import forge.game.player.Player;
import forge.game.player.PlayerActionConfirmMode;
import forge.game.spellability.AbilitySub;
import forge.game.spellability.SpellAbility;
import forge.game.trigger.WrappedAbility;
import forge.game.zone.ZoneType;
import forge.util.collect.FCollectionView;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Dual-process Hybrid PlayerController composing System 1 ({@link SearchPlayerController}) and
 * System 2 ({@link LlmPlayerController}).
 *
 * <p>Routine priority passes, attacks, blocks, and triggers are answered locally by System 1 at zero LLM cost.
 * High-leverage or ambiguous decisions (mulligans, multi-card tutors / zone choices, PlayEffect free-cast offers,
 * X-spell numbers, spell-copy target choices, and unresolved / close / high-swing search races) escalate to System 2
 * with already-computed {@code llm_facts} attached (zero wasted rollouts). Every {@code LLM != Search} disagreement is
 * recorded for downstream DeckBrain refinement and policy distillation.
 */
public final class HybridPlayerController extends PlayerControllerAi {
    private final Game game;
    private final int seatIndex;
    private final SearchPlayerController search;
    private final LlmPlayerController llm;
    private final HybridConfig hybridCfg;
    final HybridStats stats = new HybridStats();

    /** Tracks a lone-card offer's heuristic preference across Forge's two-step PlayEffect callback. */
    private boolean loneOfferHeuristicPicked;
    /** Tracks the last spell chosen by System 2 so its immediate mode/target callbacks also route to System 2. */
    private SpellAbility activeLlmSpell;
    /** Tracks a card chosen by System 2 from a PlayEffect offer so playSaFromPlayEffect runs via LlmPlayerController. */
    private Card activeLlmOfferCard;

    public HybridPlayerController(Game game, Player player, LobbyPlayer lp, BridgeProtocol protocol, int seatIndex,
            String scope, SearchConfig searchCfg, HybridConfig hybridCfg) {
        super(game, player, lp);
        this.game = game;
        this.seatIndex = seatIndex;
        this.hybridCfg = hybridCfg != null ? hybridCfg : new HybridConfig();
        this.search = new SearchPlayerController(game, player, lp, searchCfg, seatIndex);
        this.llm = new LlmPlayerController(game, player, lp, protocol, seatIndex, scope);
        // Hybrid passes precomputed SearchOutcome directly into LlmPlayerController.*WithFacts (zero duplicate rollouts).
        this.llm.setAdvisor(null);
    }

    SearchPlayerController getSearchController() {
        return search;
    }

    LlmPlayerController getLlmController() {
        return llm;
    }

    private boolean inCopy() {
        return game == null || game.isSimulationCopy() || game.isGameOver();
    }

    // ---- Mulligans ---------------------------------------------------------------------------------------------

    @Override
    public boolean mulliganKeepHand(Player firstPlayer, int cardsToReturn) {
        if (inCopy()) {
            return super.mulliganKeepHand(firstPlayer, cardsToReturn);
        }
        if (hybridCfg.escalateMulligans) {
            int before = llm.getLlmCalls();
            boolean keep = llm.mulliganKeepHand(firstPlayer, cardsToReturn);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated("mulligan");
            } else {
                stats.recordLocal("mulligan");
            }
            return keep;
        }
        stats.recordLocal("mulligan");
        return search.mulliganKeepHand(firstPlayer, cardsToReturn);
    }

    @Override
    public CardCollectionView tuckCardsViaMulligan(CardCollectionView hand, int cardsToReturn) {
        if (inCopy() || cardsToReturn <= 0 || hand.size() <= cardsToReturn) {
            return super.tuckCardsViaMulligan(hand, cardsToReturn);
        }
        if (hybridCfg.escalateMulligans) {
            int before = llm.getLlmCalls();
            CardCollectionView res = llm.tuckCardsViaMulligan(hand, cardsToReturn);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated("mulligan_bottom");
            } else {
                stats.recordLocal("mulligan_bottom");
            }
            return res;
        }
        stats.recordLocal("mulligan_bottom");
        return search.tuckCardsViaMulligan(hand, cardsToReturn);
    }

    // ---- Priority ----------------------------------------------------------------------------------------------

    @Override
    public List<SpellAbility> chooseSpellAbilityToPlay() {
        activeLlmSpell = null;
        if (inCopy()) {
            return super.chooseSpellAbilityToPlay();
        }
        if (llm.hasActiveLoop()) {
            int before = llm.getLlmCalls();
            List<SpellAbility> res = llm.chooseSpellAbilityToPlay();
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated("combo_loop");
            }
            return res;
        }
        // Honor any active pass latch previously set by System 2.
        if (llm.isPriorityLatched()) {
            stats.autoPasses++;
            return null;
        }
        // In tactical scope, handle quiet empty-stack phases locally without escalating.
        if (llm.isTacticalQuietPhase()) {
            stats.autoPasses++;
            return null;
        }

        SearchPlayerController.PriorityEval eval = search.evaluatePriority();
        if (!eval.searched || eval.outcome == null) {
            stats.autoPasses++;
            return search.applyPriorityEval(eval);
        }

        String reason = hybridCfg.escalationReason(eval.outcome);
        if (reason == null) {
            stats.recordLocal("priority_confident");
            return search.applyPriorityEval(eval);
        }

        int before = llm.getLlmCalls();
        List<SpellAbility> llmRes = llm.chooseSpellAbilityToPlayWithFacts(eval.outcome);
        if (llm.getLlmCalls() > before) {
            stats.recordEscalated("priority:" + reason);
            if (llmRes != null && !llmRes.isEmpty()) {
                activeLlmSpell = llmRes.get(0);
            }
            recordPriorityComparison(eval.outcome, llmRes, "priority:" + reason);
        } else {
            stats.recordLocal("priority_autopass");
        }
        return llmRes;
    }

    private void recordPriorityComparison(SearchPlayerController.SearchOutcome outcome, List<SpellAbility> llmRes, String reason) {
        SearchPlayerController.Candidate sCand = outcome.chosen();
        String sKey = sCand.isPass() ? "PASS" : (sCand.sa != null ? SearchPlayerController.saKey(sCand.sa) : sCand.label);
        SpellAbility lSa = (llmRes == null || llmRes.isEmpty()) ? null : llmRes.get(0);
        String lKey = lSa == null ? "PASS" : SearchPlayerController.saKey(lSa);
        if (sKey.equals(lKey)) {
            stats.agreements++;
            return;
        }
        String lLabel = lSa == null ? "pass" : SearchPlayerController.Candidate.play(lSa, false).label;
        double lWin = Double.NaN;
        for (int i = 0; i < outcome.candidates.size(); i++) {
            SearchPlayerController.Candidate c = outcome.candidates.get(i);
            String cKey = c.isPass() ? "PASS" : (c.sa != null ? SearchPlayerController.saKey(c.sa) : c.label);
            if (cKey.equals(lKey) && !Double.isNaN(outcome.means[i])) {
                if (Double.isNaN(lWin) || outcome.means[i] > lWin) {
                    lWin = outcome.means[i];
                }
            }
        }
        recordDisagreement("choose_action", reason, sCand.label, lLabel, outcome.chosenMean(), lWin, outcome);
    }

    // ---- Combat: Attackers & Blockers --------------------------------------------------------------------------

    @Override
    public void declareAttackers(Player attackingPlayer, Combat combat) {
        activeLlmSpell = null;
        if (inCopy() || !player.equals(attackingPlayer)) {
            super.declareAttackers(attackingPlayer, combat);
            return;
        }
        SearchPlayerController.AttackEval eval = search.evaluateAttack(attackingPlayer, combat);
        if (!eval.searched || eval.outcome == null) {
            stats.autoPasses++;
            search.applyAttackEval(eval, combat);
            return;
        }
        String reason = hybridCfg.escalationReason(eval.outcome);
        if (reason == null) {
            stats.recordLocal("attack_confident");
            search.applyAttackEval(eval, combat);
            return;
        }
        int before = llm.getLlmCalls();
        llm.declareAttackersWithFacts(attackingPlayer, combat, eval.outcome);
        if (llm.getLlmCalls() > before) {
            stats.recordEscalated("attack:" + reason);
            Map<Card, GameEntity> llmPlan = SearchPlayerController.planOf(combat);
            Map<Card, GameEntity> searchPlan = eval.outcome.chosen().attack;
            String sKey = attackPlanKey(searchPlan);
            String lKey = attackPlanKey(llmPlan);
            if (sKey.equals(lKey)) {
                stats.agreements++;
            } else {
                double lWin = Double.NaN;
                for (int i = 0; i < eval.outcome.candidates.size(); i++) {
                    if (attackPlanKey(eval.outcome.candidates.get(i).attack).equals(lKey)) {
                        lWin = eval.outcome.means[i];
                        break;
                    }
                }
                recordDisagreement("declare_attackers", "attack:" + reason,
                        eval.outcome.chosen().label, formatAttackPlan(llmPlan),
                        eval.outcome.chosenMean(), lWin, eval.outcome);
            }
        } else {
            stats.recordLocal("attack_autopass");
        }
    }

    @Override
    public void declareBlockers(Player defender, Combat combat) {
        activeLlmSpell = null;
        if (inCopy() || !player.equals(defender) || combat == null) {
            super.declareBlockers(defender, combat);
            return;
        }
        SearchPlayerController.BlockEval eval = search.evaluateBlocks(defender, combat);
        if (!eval.searched || eval.outcome == null) {
            stats.autoPasses++;
            search.applyBlockEval(eval, defender, combat);
            return;
        }
        String reason = hybridCfg.escalationReason(eval.outcome);
        if (reason == null) {
            stats.recordLocal("block_confident");
            search.applyBlockEval(eval, defender, combat);
            return;
        }
        int before = llm.getLlmCalls();
        llm.declareBlockersWithFacts(defender, combat, eval.outcome);
        if (llm.getLlmCalls() > before) {
            stats.recordEscalated("block:" + reason);
            Map<Card, Card> llmBlocks = SearchPlayerController.blocksOf(combat, defender);
            Map<Card, Card> searchBlocks = eval.outcome.chosen().blocks;
            String sKey = blockPlanKey(searchBlocks);
            String lKey = blockPlanKey(llmBlocks);
            if (sKey.equals(lKey)) {
                stats.agreements++;
            } else {
                double lWin = Double.NaN;
                for (int i = 0; i < eval.outcome.candidates.size(); i++) {
                    if (blockPlanKey(eval.outcome.candidates.get(i).blocks).equals(lKey)) {
                        lWin = eval.outcome.means[i];
                        break;
                    }
                }
                recordDisagreement("declare_blockers", "block:" + reason,
                        eval.outcome.chosen().label, formatBlockPlan(llmBlocks),
                        eval.outcome.chosenMean(), lWin, eval.outcome);
            }
        } else {
            stats.recordLocal("block_autopass");
        }
    }

    // ---- Free-Cast Offers & Optional Triggers ------------------------------------------------------------------

    @Override
    public <T extends GameEntity> T chooseSingleEntityForEffect(FCollectionView<T> optionList, DelayedReveal delayedReveal,
            SpellAbility sa, String title, boolean isOptional, Player targetedPlayer, Map<String, Object> params) {
        if (inCopy() || optionList == null || optionList.isEmpty()) {
            return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
        }
        if (LlmPlayerController.hasPlayApi(sa)) {
            if (!isOptional && optionList.size() == 1) {
                T h = super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
                loneOfferHeuristicPicked = h != null;
                return optionList.iterator().next();
            }
            List<Card> cards = new ArrayList<>();
            boolean allCards = true;
            for (T item : optionList) {
                if (item instanceof Card c) {
                    cards.add(c);
                } else {
                    allCards = false;
                }
            }
            T h = super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
            Card hCard = h instanceof Card c ? c : null;
            SearchPlayerController.SearchOutcome outcome = (allCards && search.getConfig().searchOffers)
                    ? search.evaluateOffer(cards, isOptional, sa, hCard) : null;
            String reason = hybridCfg.escalateOffers ? "play_offer" : hybridCfg.escalationReason(outcome);
            if (reason != null) {
                int before = llm.getLlmCalls();
                T picked = llm.chooseSingleEntityForEffectWithFacts(optionList, delayedReveal, sa, title, isOptional,
                        targetedPlayer, params, outcome);
                if (picked instanceof Card c) {
                    activeLlmOfferCard = c;
                    setPlayEffectPick(c);
                } else {
                    activeLlmOfferCard = null;
                    setPlayEffectPick(null);
                }
                if (llm.getLlmCalls() > before) {
                    stats.recordEscalated(reason);
                    if (outcome != null && outcome.decided) {
                        Card sCard = outcome.chosen().offer;
                        Card lCard = picked instanceof Card c ? c : null;
                        if (sCard == lCard) {
                            stats.agreements++;
                        } else {
                            double lWin = findOfferMean(outcome, lCard);
                            recordDisagreement("choose_entity", reason,
                                    sCard == null ? "decline the offer" : "cast " + sCard.getName() + " from the offer",
                                    lCard == null ? "decline the offer" : "cast " + lCard.getName() + " from the offer",
                                    outcome.chosenMean(), lWin, outcome);
                        }
                    }
                } else {
                    stats.recordLocal("play_offer_single");
                }
                return picked;
            }
            stats.recordLocal("play_offer");
            Card chosen = (outcome != null && outcome.decided) ? outcome.chosen().offer : hCard;
            activeLlmOfferCard = null;
            setPlayEffectPick(chosen);
            for (T o : optionList) {
                if (o == chosen) {
                    return o;
                }
            }
            return null;
        }
        stats.recordLocal("choose_entity");
        return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
    }

    @Override
    public boolean confirmAction(SpellAbility sa, PlayerActionConfirmMode mode, String message,
            List<String> options, Card cardToShow, Map<String, Object> params) {
        if (inCopy()) {
            return super.confirmAction(sa, mode, message, options, cardToShow, params);
        }
        if (LlmPlayerController.hasPlayApi(sa) && cardToShow != null) {
            Card hCard = loneOfferHeuristicPicked ? cardToShow : null;
            SearchPlayerController.SearchOutcome outcome = search.getConfig().searchOffers
                    ? search.evaluateOffer(List.of(cardToShow), true, sa, hCard) : null;
            String reason = hybridCfg.escalateOffers ? "play_offer" : hybridCfg.escalationReason(outcome);
            if (reason != null) {
                int before = llm.getLlmCalls();
                boolean cast = llm.confirmActionWithFacts(sa, mode, message, options, cardToShow, params, outcome);
                activeLlmOfferCard = cast ? cardToShow : null;
                setPlayEffectPick(cast ? cardToShow : null);
                if (llm.getLlmCalls() > before) {
                    stats.recordEscalated(reason);
                    if (outcome != null && outcome.decided) {
                        boolean sCast = outcome.chosen().offer != null;
                        if (sCast == cast) {
                            stats.agreements++;
                        } else {
                            double lWin = findOfferMean(outcome, cast ? cardToShow : null);
                            recordDisagreement("confirm", reason,
                                    sCast ? "cast " + cardToShow.getName() + " from the offer" : "decline the offer",
                                    cast ? "cast " + cardToShow.getName() + " from the offer" : "decline the offer",
                                    outcome.chosenMean(), lWin, outcome);
                        }
                    }
                } else {
                    stats.recordLocal("play_offer_unplayable");
                }
                return cast;
            }
            stats.recordLocal("play_offer");
            boolean cast = (outcome != null && outcome.decided) ? (outcome.chosen().offer != null) : loneOfferHeuristicPicked;
            activeLlmOfferCard = null;
            setPlayEffectPick(cast ? cardToShow : null);
            return cast;
        }
        stats.recordLocal("confirm");
        return super.confirmAction(sa, mode, message, options, cardToShow, params);
    }

    @Override
    public boolean confirmTrigger(WrappedAbility wrapper) {
        if (inCopy() || wrapper == null) {
            return super.confirmTrigger(wrapper);
        }
        if (LlmPlayerController.hasPlayApi(wrapper)) {
            return true;
        }
        boolean h = super.confirmTrigger(wrapper);
        if (wrapper.isMandatory()) {
            return h;
        }
        SearchPlayerController.SearchOutcome outcome = search.evaluateTrigger(wrapper, h);
        if (outcome == null) {
            stats.recordLocal("trigger_unsearched");
            return h;
        }
        String reason = hybridCfg.escalationReason(outcome);
        if (reason == null) {
            stats.recordLocal("trigger_confident");
            return outcome.decided ? outcome.chosen().answer : h;
        }
        int before = llm.getLlmCalls();
        boolean llmAns = llm.confirmTriggerWithFacts(wrapper, outcome);
        if (llm.getLlmCalls() > before) {
            stats.recordEscalated("trigger:" + reason);
            if (outcome.decided) {
                boolean sAns = outcome.chosen().answer;
                if (sAns == llmAns) {
                    stats.agreements++;
                } else {
                    double lWin = Double.NaN;
                    for (int i = 0; i < outcome.candidates.size(); i++) {
                        if (outcome.candidates.get(i).answer == llmAns) {
                            lWin = outcome.means[i];
                            break;
                        }
                    }
                    recordDisagreement("confirm", "trigger:" + reason,
                            sAns ? "trigger: yes" : "trigger: no",
                            llmAns ? "trigger: yes" : "trigger: no",
                            outcome.chosenMean(), lWin, outcome);
                }
            }
        } else {
            stats.recordLocal("trigger_autopass");
        }
        return llmAns;
    }

    @Override
    public boolean playSaFromPlayEffect(SpellAbility sa) {
        if (inCopy() || sa == null) {
            return super.playSaFromPlayEffect(sa);
        }
        if (activeLlmOfferCard != null && sa.getHostCard() == activeLlmOfferCard) {
            activeLlmOfferCard = null;
            return llm.playSaFromPlayEffect(sa);
        }
        return super.playSaFromPlayEffect(sa);
    }

    // ---- Tutors, Gifts Ungiven, Graveyard / Zone choose_cards --------------------------------------------------

    private static int distinctCardNames(Iterable<Card> cards) {
        Set<String> names = new HashSet<>();
        for (Card c : cards) {
            names.add(c.getName());
        }
        return names.size();
    }

    @Override
    public Card chooseSingleCardForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
            CardCollection fetchList, DelayedReveal delayedReveal, String selectPrompt, boolean isOptional, Player decider) {
        if (inCopy() || fetchList == null || fetchList.isEmpty() || (fetchList.size() == 1 && !isOptional)
                || LlmPlayerController.isPureBasicLandFetch(origin, fetchList)) {
            stats.autoPasses++;
            return super.chooseSingleCardForZoneChange(destination, origin, sa, fetchList, delayedReveal, selectPrompt, isOptional, decider);
        }
        int distinct = distinctCardNames(fetchList);
        if (hybridCfg.escalateChooseCards && distinct >= hybridCfg.chooseCardsMinOptions) {
            boolean fromLib = origin != null && origin.contains(ZoneType.Library);
            int before = llm.getLlmCalls();
            Card chosen = llm.chooseSingleCardForZoneChange(destination, origin, sa, fetchList, delayedReveal, selectPrompt, isOptional, decider);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated(fromLib ? "tutor" : "choose_cards");
            } else {
                stats.recordLocal("zone_change");
            }
            return chosen;
        }
        stats.recordLocal("zone_change_small");
        return super.chooseSingleCardForZoneChange(destination, origin, sa, fetchList, delayedReveal, selectPrompt, isOptional, decider);
    }

    @Override
    public List<Card> chooseCardsForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
            CardCollection fetchList, int min, int max, DelayedReveal delayedReveal, String selectPrompt, Player decider) {
        if (inCopy() || fetchList == null || fetchList.isEmpty() || (fetchList.size() <= min && min > 0)
                || LlmPlayerController.isPureBasicLandFetch(origin, fetchList)) {
            stats.autoPasses++;
            return super.chooseCardsForZoneChange(destination, origin, sa, fetchList, min, max, delayedReveal, selectPrompt, decider);
        }
        int distinct = distinctCardNames(fetchList);
        if (hybridCfg.escalateChooseCards && distinct >= hybridCfg.chooseCardsMinOptions) {
            boolean fromLib = origin != null && origin.contains(ZoneType.Library);
            int before = llm.getLlmCalls();
            List<Card> chosen = llm.chooseCardsForZoneChange(destination, origin, sa, fetchList, min, max, delayedReveal, selectPrompt, decider);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated(fromLib ? "tutor" : "choose_cards");
            } else {
                stats.recordLocal("zone_change");
            }
            return chosen;
        }
        stats.recordLocal("zone_change_small");
        return super.chooseCardsForZoneChange(destination, origin, sa, fetchList, min, max, delayedReveal, selectPrompt, decider);
    }

    @Override
    public CardCollectionView chooseCardsForEffect(CardCollectionView sourceList, SpellAbility sa, String title,
            int min, int max, boolean isOptional, Map<String, Object> params) {
        if (inCopy() || sourceList == null || sourceList.isEmpty() || (sourceList.size() <= min && !isOptional)) {
            return super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
        }
        int distinct = distinctCardNames(sourceList);
        if (hybridCfg.escalateChooseCards && distinct >= hybridCfg.chooseCardsMinOptions) {
            int before = llm.getLlmCalls();
            CardCollectionView chosen = llm.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated("choose_cards");
            } else {
                stats.recordLocal("choose_cards");
            }
            return chosen;
        }
        stats.recordLocal("choose_cards_small");
        return super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
    }

    // ---- choose_number / X-spells ------------------------------------------------------------------------------

    @Override
    public int chooseNumber(SpellAbility sa, String title, int min, int max) {
        return chooseNumber(sa, title, min, max, null);
    }

    @Override
    public int chooseNumber(SpellAbility sa, String title, int min, int max, Map<String, Object> params) {
        if (inCopy() || max <= min) {
            return super.chooseNumber(sa, title, min, max, params);
        }
        if (hybridCfg.escalateChooseNumber) {
            int before = llm.getLlmCalls();
            int val = llm.chooseNumber(sa, title, min, max, params);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated("choose_number");
            } else {
                stats.recordLocal("choose_number");
            }
            return val;
        }
        stats.recordLocal("choose_number");
        return super.chooseNumber(sa, title, min, max, params);
    }

    @Override
    public int chooseNumber(SpellAbility sa, String title, List<Integer> values, Player targetedPlayer) {
        if (inCopy() || values == null || values.size() <= 1) {
            return super.chooseNumber(sa, title, values, targetedPlayer);
        }
        if (hybridCfg.escalateChooseNumber) {
            int before = llm.getLlmCalls();
            int val = llm.chooseNumber(sa, title, values, targetedPlayer);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated("choose_number");
            } else {
                stats.recordLocal("choose_number");
            }
            return val;
        }
        stats.recordLocal("choose_number");
        return super.chooseNumber(sa, title, values, targetedPlayer);
    }

    @Override
    public Integer announceRequirements(SpellAbility ability, int min, int max, String announce) {
        if (inCopy() || max <= min) {
            return super.announceRequirements(ability, min, max, announce);
        }
        if (hybridCfg.escalateChooseNumber) {
            int before = llm.getLlmCalls();
            Integer val = llm.announceRequirements(ability, min, max, announce);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated("choose_number");
            } else {
                stats.recordLocal("choose_number");
            }
            return val;
        }
        stats.recordLocal("choose_number");
        return super.announceRequirements(ability, min, max, announce);
    }

    // ---- Spell-copy target choices & LLM-chosen spell follow-ups -----------------------------------------------

    @Override
    protected void chooseNewTargetsForCopy(SpellAbility copy) {
        if (inCopy()) {
            super.chooseNewTargetsForCopy(copy);
            return;
        }
        if (hybridCfg.escalateCopyTargets) {
            int before = llm.getLlmCalls();
            llm.chooseNewTargetsForCopy(copy);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated("copy_targets");
            } else {
                stats.recordLocal("copy_targets_single");
            }
            return;
        }
        stats.recordLocal("copy_targets");
        super.chooseNewTargetsForCopy(copy);
    }

    private boolean isForActiveLlmSpell(SpellAbility sa) {
        if (activeLlmSpell == null || sa == null) {
            return false;
        }
        if (sa == activeLlmSpell) {
            return true;
        }
        for (SpellAbility cur = activeLlmSpell; cur != null; cur = cur.getSubAbility()) {
            if (cur == sa) {
                return true;
            }
        }
        return activeLlmSpell.getHostCard() != null && activeLlmSpell.getHostCard() == sa.getHostCard();
    }

    @Override
    public boolean chooseTargetsFor(SpellAbility sa) {
        if (!inCopy() && isForActiveLlmSpell(sa)) {
            int before = llm.getLlmCalls();
            boolean ok = llm.chooseTargetsFor(sa);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated("llm_spell_targets");
            }
            return ok;
        }
        return super.chooseTargetsFor(sa);
    }

    @Override
    public List<AbilitySub> chooseModeForAbility(SpellAbility sa, List<AbilitySub> possible, int min, int num, boolean allowRepeat) {
        if (!inCopy() && isForActiveLlmSpell(sa)) {
            int before = llm.getLlmCalls();
            List<AbilitySub> modes = llm.chooseModeForAbility(sa, possible, min, num, allowRepeat);
            if (llm.getLlmCalls() > before) {
                stats.recordEscalated("llm_spell_modes");
            }
            return modes;
        }
        return super.chooseModeForAbility(sa, possible, min, num, allowRepeat);
    }

    @Override
    public List<SpellAbility> orderSimultaneousSa(List<SpellAbility> activePlayerSAs) {
        return llm.orderSimultaneousSa(activePlayerSAs);
    }

    // ---- Disagreement logging & helpers ------------------------------------------------------------------------

    private static double findOfferMean(SearchPlayerController.SearchOutcome outcome, Card card) {
        for (int i = 0; i < outcome.candidates.size(); i++) {
            if (outcome.candidates.get(i).offer == card) {
                return outcome.means[i];
            }
        }
        return Double.NaN;
    }

    private static String attackPlanKey(Map<Card, GameEntity> plan) {
        if (plan == null || plan.isEmpty()) {
            return "";
        }
        List<String> ids = new ArrayList<>();
        for (Map.Entry<Card, GameEntity> e : plan.entrySet()) {
            ids.add(e.getKey().getId() + ">" + e.getValue().getId());
        }
        Collections.sort(ids);
        return String.join(",", ids);
    }

    private static String formatAttackPlan(Map<Card, GameEntity> plan) {
        if (plan == null || plan.isEmpty()) {
            return "no attack";
        }
        List<String> parts = new ArrayList<>();
        for (Map.Entry<Card, GameEntity> e : plan.entrySet()) {
            parts.add(e.getKey().getName() + " -> " + e.getValue().getName());
        }
        Collections.sort(parts);
        return String.join(", ", parts);
    }

    private static String blockPlanKey(Map<Card, Card> plan) {
        if (plan == null || plan.isEmpty()) {
            return "";
        }
        List<String> ids = new ArrayList<>();
        for (Map.Entry<Card, Card> e : plan.entrySet()) {
            ids.add(e.getKey().getId() + ">" + e.getValue().getId());
        }
        Collections.sort(ids);
        return String.join(",", ids);
    }

    private static String formatBlockPlan(Map<Card, Card> plan) {
        if (plan == null || plan.isEmpty()) {
            return "no blocks";
        }
        List<String> parts = new ArrayList<>();
        for (Map.Entry<Card, Card> e : plan.entrySet()) {
            parts.add(e.getKey().getName() + " blocks " + e.getValue().getName());
        }
        Collections.sort(parts);
        return String.join(", ", parts);
    }

    private void recordDisagreement(String decision, String reason, String searchChoice, String llmChoice,
            double searchWin, double llmWin, SearchPlayerController.SearchOutcome outcome) {
        stats.disagreements++;
        JsonObject rec = new JsonObject();
        rec.addProperty("seat", seatIndex);
        rec.addProperty("seat_name", player.getName());
        int turn = game.getPhaseHandler().getTurn();
        int nSeats = Math.max(1, game.getRegisteredPlayers().size());
        rec.addProperty("round", (turn + nSeats - 1) / nSeats);
        rec.addProperty("turn", turn);
        rec.addProperty("phase", game.getPhaseHandler().getPhase() != null ? game.getPhaseHandler().getPhase().name() : "");
        rec.addProperty("decision", decision);
        rec.addProperty("escalation_reason", reason);
        rec.addProperty("search_choice", searchChoice);
        rec.addProperty("llm_choice", llmChoice);
        if (!Double.isNaN(searchWin)) {
            rec.addProperty("search_win", Math.round(searchWin * 1e4) / 1e4);
        }
        if (!Double.isNaN(llmWin)) {
            rec.addProperty("llm_win", Math.round(llmWin * 1e4) / 1e4);
        }
        if (!Double.isNaN(outcome.topGap)) {
            rec.addProperty("top_gap", Math.round(outcome.topGap * 1e4) / 1e4);
        }
        rec.addProperty("best_gain", Math.round(outcome.bestGain * 1e4) / 1e4);
        rec.addProperty("unresolved", outcome.unresolved);
        JsonArray cands = new JsonArray();
        for (int i = 0; i < outcome.candidates.size(); i++) {
            JsonObject c = new JsonObject();
            c.addProperty("label", outcome.candidates.get(i).label);
            if (!Double.isNaN(outcome.means[i])) {
                c.addProperty("win", Math.round(outcome.means[i] * 1e4) / 1e4);
            }
            cands.add(c);
        }
        rec.add("candidates", cands);
        stats.disagreementLog.add(rec);
    }

    static final class HybridStats {
        int handledLocally;
        int escalated;
        int autoPasses;
        int agreements;
        int disagreements;
        final Map<String, Integer> escalationReasons = new LinkedHashMap<>();
        final Map<String, Integer> localReasons = new LinkedHashMap<>();
        final JsonArray disagreementLog = new JsonArray();

        void recordLocal(String reason) {
            handledLocally++;
            localReasons.merge(reason, 1, Integer::sum);
        }

        void recordEscalated(String reason) {
            escalated++;
            escalationReasons.merge(reason, 1, Integer::sum);
        }

        JsonObject toJson() {
            JsonObject o = new JsonObject();
            o.addProperty("handled_locally", handledLocally);
            o.addProperty("escalated", escalated);
            o.addProperty("auto_passes", autoPasses);
            JsonObject er = new JsonObject();
            escalationReasons.forEach(er::addProperty);
            o.add("escalation_reasons", er);
            o.addProperty("agreements", agreements);
            o.addProperty("disagreements", disagreements);
            JsonObject lr = new JsonObject();
            localReasons.forEach(lr::addProperty);
            o.add("local_reasons", lr);
            return o;
        }
    }
}
