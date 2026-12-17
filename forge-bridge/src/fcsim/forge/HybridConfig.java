package fcsim.forge;

import com.google.gson.JsonObject;

/**
 * Escalation thresholds and toggles for {@link HybridPlayerController}.
 *
 * <p>System 1 ({@link SearchPlayerController}) handles routine priority, attack, block, and trigger decisions
 * locally at $0; System 2 ({@link LlmPlayerController}) is invoked only on high-leverage or ambiguous pivots.
 */
final class HybridConfig {
    /** Escalate searched decisions whose top-2 candidate win probabilities are within this margin (GBM 4p scale). */
    double escalateMargin = 0.005;
    /** Escalate searched decisions whose best challenger beats the heuristic by at least this win-prob swing. */
    double highLeverageSwing = 0.06;
    /** Escalate when SearchRace runs out of rollouts with unresolved contenders. */
    boolean escalateUnresolved = true;
    /** Escalate when search fails or times out without deciding. */
    boolean escalateUndecided = true;
    /** Escalate opening-hand mulligan and bottom choices to the LLM (default true). */
    boolean escalateMulligans = true;
    /** Escalate PlayEffect free-cast offers (e.g. Gandalf's trigger) with precomputed sim facts (default true). */
    boolean escalateOffers = true;
    /** Escalate tutors / Gifts Ungiven / zone choose_cards with at least {@link #chooseCardsMinOptions} distinct options. */
    boolean escalateChooseCards = true;
    /** Minimum distinct options for choose_cards / zone-change escalation. */
    int chooseCardsMinOptions = 3;
    /** Escalate choose_number / X-spell value choices (default true). */
    boolean escalateChooseNumber = true;
    /** Escalate spell-copy target choices (chooseNewTargetsForCopy, default true). */
    boolean escalateCopyTargets = true;

    static HybridConfig fromJson(JsonObject o) {
        HybridConfig c = new HybridConfig();
        if (o == null) {
            return c;
        }
        if (o.has("escalate_margin")) c.escalateMargin = Math.max(0.0, o.get("escalate_margin").getAsDouble());
        if (o.has("high_leverage_swing")) c.highLeverageSwing = Math.max(0.0, o.get("high_leverage_swing").getAsDouble());
        if (o.has("escalate_unresolved")) c.escalateUnresolved = o.get("escalate_unresolved").getAsBoolean();
        if (o.has("escalate_undecided")) c.escalateUndecided = o.get("escalate_undecided").getAsBoolean();
        if (o.has("escalate_mulligans")) c.escalateMulligans = o.get("escalate_mulligans").getAsBoolean();
        if (o.has("escalate_offers")) c.escalateOffers = o.get("escalate_offers").getAsBoolean();
        if (o.has("escalate_choose_cards")) c.escalateChooseCards = o.get("escalate_choose_cards").getAsBoolean();
        if (o.has("choose_cards_min_options")) c.chooseCardsMinOptions = Math.max(2, o.get("choose_cards_min_options").getAsInt());
        if (o.has("escalate_choose_number")) c.escalateChooseNumber = o.get("escalate_choose_number").getAsBoolean();
        if (o.has("escalate_copy_targets")) c.escalateCopyTargets = o.get("escalate_copy_targets").getAsBoolean();
        return c;
    }

    /**
     * Decide whether a searched decision should escalate to System 2, returning the escalation reason or {@code null}
     * if System 1 should act locally.
     */
    String escalationReason(SearchPlayerController.SearchOutcome outcome) {
        if (outcome == null) {
            return null;
        }
        if (!outcome.decided) {
            return escalateUndecided ? "search_undecided" : null;
        }
        if (escalateUnresolved && outcome.unresolved) {
            return "search_unresolved";
        }
        if (highLeverageSwing > 0 && outcome.bestGain >= highLeverageSwing) {
            return "high_leverage_swing";
        }
        if (escalateMargin > 0 && !Double.isNaN(outcome.topGap) && outcome.topGap <= escalateMargin
                && !outcome.trivialTie) {
            return "close_margin";
        }
        return null;
    }

    JsonObject toJson() {
        JsonObject o = new JsonObject();
        o.addProperty("escalate_margin", escalateMargin);
        o.addProperty("high_leverage_swing", highLeverageSwing);
        o.addProperty("escalate_unresolved", escalateUnresolved);
        o.addProperty("escalate_undecided", escalateUndecided);
        o.addProperty("escalate_mulligans", escalateMulligans);
        o.addProperty("escalate_offers", escalateOffers);
        o.addProperty("escalate_choose_cards", escalateChooseCards);
        o.addProperty("choose_cards_min_options", chooseCardsMinOptions);
        o.addProperty("escalate_choose_number", escalateChooseNumber);
        o.addProperty("escalate_copy_targets", escalateCopyTargets);
        return o;
    }
}
