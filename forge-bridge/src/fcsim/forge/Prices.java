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

    static String symbols(ManaCostBeingPaid due) {
        return due.isPaid() ? "{0}" : due.toString();
    }
}
