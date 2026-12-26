package fcsim.forge;

import forge.game.cost.Cost;
import forge.game.cost.CostPart;
import forge.game.cost.CostPartMana;
import forge.game.cost.CostPartWithList;
import forge.game.cost.CostPayLife;
import forge.game.cost.CostRemoveCounter;
import forge.game.cost.CostSacrifice;
import forge.game.cost.CostTapType;
import forge.game.spellability.SpellAbility;
import forge.game.trigger.TriggerType;

/** What a mana ability takes and does beside tapping its source for mana. */
final class ManaAbilities {
    private ManaAbilities() {}

    /** Whether a mana ability costs something other than a tap, mana, or its own source: another card, life, counters
     *  without a tap (Workhorse) or as many as one likes (Calciform Pools), or nothing at all. */
    static boolean givesUpMore(SpellAbility ma) {
        Cost cost = ma.getPayCosts();
        if (cost == null || cost.isFree() && !cost.hasTapCost()) {
            return cost != null; // Vivi Ornitier's {0}
        }
        for (CostPart part : cost.getCostParts()) {
            if (part instanceof CostPartWithList && !part.payCostFromSource() && !(part instanceof CostTapType)
                    || !(part instanceof CostPartMana) && "X".equals(part.getAmount())
                    // Workhorse: again and again, and Forge's payer counts it once
                    || part instanceof CostRemoveCounter && !cost.hasTapCost()) {
                return true;
            }
        }
        return false;
    }

    /** Whether it taps other permanents, and which is a choice: Urza's artifacts, Baylen's tokens. */
    static boolean tapsOthers(SpellAbility ma) {
        return ma.getPayCosts() != null && ma.getPayCosts().getCostParts().stream().anyMatch(p -> p instanceof CostTapType);
    }

    /** Whether tapping it for its mana does something else besides. */
    static boolean doesMore(SpellAbility ma) {
        Cost cost = ma.getPayCosts();
        return ma.getSubAbility() != null || cost != null && cost.getCostParts().stream().anyMatch(p -> p instanceof CostPayLife)
                || ma.getHostCard().getTriggers().stream().anyMatch(t -> t.getMode() == TriggerType.Taps || t.getMode() == TriggerType.TapsForMana);
    }

    static boolean sacrificesItself(SpellAbility ma) {
        Cost cost = ma.getPayCosts();
        return cost != null && !cost.hasManaCost() && cost.getCostParts().stream().anyMatch(p -> p instanceof CostSacrifice && p.payCostFromSource());
    }
}
