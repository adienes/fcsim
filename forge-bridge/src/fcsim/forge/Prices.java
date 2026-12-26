package fcsim.forge;

import forge.ai.ComputerUtilMana;
import forge.game.cost.CostPayment;
import forge.game.mana.ManaCostBeingPaid;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;

/** What a play costs now, and whether it can be paid for. */
final class Prices {
    private Prices() {}

    /** What mana a play costs, as Forge charges it: its cost or alternative cost with every increase and reduction; worked out
     *  without leaving a mark on what would be sacrificed for it. */
    static ManaCostBeingPaid due(SpellAbility sa, Player payer) {
        ManaCostBeingPaid price = ComputerUtilMana.calculateManaCost(sa.getPayCosts(), sa, payer, true, 0, false);
        CostPayment.handleOfferings(sa, true, false);
        return price;
    }

    /**
     * What Forge makes a cast cost and which part of it can't be paid, for the record of a dropped cast. A dropped cast
     * of Surge to Victory's free Time Warp copies took a game replay to explain (God-Pharaoh's Statue's {2}).
     */
    static String unpayable(SpellAbility sa, Player payer) {
        try {
            boolean mana = ComputerUtilMana.canPayManaCost(sa, payer, 0, false);
            boolean other = CostPayment.canPayAdditionalCosts(sa.getPayCosts(), sa, false, payer);
            return " (costs " + symbols(due(sa, payer)) + (mana ? "" : "; the mana can't be paid")
                    + (other ? "" : "; a cost other than mana can't be paid") + (mana && other ? "; Forge's AI check refused it" : "") + ")";
        } catch (Exception e) {
            return " (" + e + ")";
        }
    }

    static String symbols(ManaCostBeingPaid due) {
        return due.isPaid() ? "{0}" : due.toString();
    }
}
