package fcsim.forge;

import forge.ai.ComputerUtilCost;
import forge.ai.ComputerUtilMana;
import forge.game.GameObject;
import forge.game.card.Card;
import forge.game.cost.Cost;
import forge.game.cost.CostPartMana;
import forge.game.cost.CostPayLife;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.List;
import java.util.function.Predicate;

/** The X of a play, where it is the player's to choose, and what it can be. */
final class XCosts {
    private final Player player;
    private final Payable payable;

    XCosts(Player player, Payable payable) {
        this.player = player;
        this.payable = payable;
    }

    /** Whether X in the cost is the player's to choose, as in Forge's PlaySpellAbility: of an artifact under Bludgeon Brawl the
     *  equip cost {X} is its mana value (we asked until 2026-12-25). */
    static boolean isChosen(SpellAbility sa) {
        String x = sa.getParamOrDefault("XAlternative", sa.getSVar("X"));
        return ComputerUtilCost.paysWithManaValueX(sa) || sa.getPayCosts().hasXInAnyCostPart() && (x.isEmpty() || "Count$xPaid".equals(x));
    }

    /** Every X that the play can be paid with and has targets for, in ascending order. */
    List<Integer> values(SpellAbility sa) {
        CostPartMana mana = sa.getPayCosts().getCostMana();
        List<Integer> values = new ArrayList<>(ComputerUtilCost.paysWithManaValueX(sa)
                ? ComputerUtilCost.payableX(sa, player) // Nahiri's Sacrifice was cast for 0 and undone again until 2026-12-25
                : mana != null && mana.getAmountOfX() > 0 ? ofMana(sa, mana) : ofOtherCosts(sa, mana));
        values.removeIf(x -> !hasTargetsWith(sa, x));
        return values;
    }

    private List<Integer> ofMana(SpellAbility sa, CostPartMana mana) {
        // the largest X there is mana for: for {X}{X} Forge has counted two mana a step already. It was divided by the
        // number of X's once more until 2026-12-23, and Crackle with Power was cast for 0 with seven lands, unasked
        int most = ComputerUtilMana.determineLeftoverMana(sa, player, false) + payable.manaAsItIsCast(sa) / mana.getAmountOfX()
                + tappedForIt(sa.getHostCard()) / mana.getAmountOfX();
        Integer byCards = sa.getPayCosts().getMaxForNonManaX(sa, player, false); // Necron Overlord: {X}, {T}, tap X artifacts
        return range(Math.max(0, mana.getXMin()), byCards == null ? most : Math.min(most, byCards));
    }

    /** Artifacts and creatures that make no mana and can be tapped for Improvise or Convoke (Whir of Invention). */
    private int tappedForIt(Card host) {
        return (host != null && host.hasKeyword("Improvise") ? untappedWithoutMana(c -> c.isArtifact() && !c.isLand()) : 0)
                + (host != null && host.hasKeyword("Convoke") ? untappedWithoutMana(Card::isCreature) : 0);
    }

    private int untappedWithoutMana(Predicate<Card> kind) {
        return (int) player.getCardsIn(ZoneType.Battlefield).stream()
                .filter(c -> !c.isTapped() && kind.test(c) && ComputerUtilMana.getAIPlayableMana(c).isEmpty()).count();
    }

    private List<Integer> ofOtherCosts(SpellAbility sa, CostPartMana mana) {
        Cost cost = sa.getPayCosts();
        Integer most = cost.getMaxForNonManaX(sa, player, false);
        if (most != null && cost.hasSpecificCostType(CostPayLife.class)) {
            most = Math.min(most, Math.max(0, player.getLife() - 1));
        }
        List<Integer> payable = ComputerUtilCost.payableX(sa, player); // Torgaar: too few sacrificed, and it costs too much
        int least = mana == null ? 0 : Math.max(0, mana.getXMin()); // craft with four or more
        return most == null ? List.of() : range(payable.isEmpty() ? least : Math.max(least, payable.get(0)), most);
    }

    private static List<Integer> range(int from, int to) {
        List<Integer> out = new ArrayList<>();
        for (int x = from; x <= to; x++) {
            out.add(x);
        }
        return out;
    }

    private static boolean hasTargetsWith(SpellAbility sa, int x) {
        if (!sa.usesTargeting()) {
            return true;
        }
        sa.setXManaCostPaid(x);
        try {
            int needed = Targets.needed(sa);
            return needed == 0 || needed <= Targets.of(sa).size();
        } finally {
            sa.setXManaCostPaid(null);
        }
    }

    /** The targets there are, where they depend on X with the first X that has enough: Postmortem Lunge was offered only with a
     *  creature of mana value 0 in the graveyard, until 2026-12-25. */
    List<GameObject> targets(SpellAbility sa, int needed) {
        List<GameObject> found = Targets.of(sa);
        if (found.size() >= needed || sa.getPayCosts() == null || !isChosen(sa) || sa.getXManaCostPaid() != null) {
            return found;
        }
        List<Integer> values = values(sa);
        if (values.isEmpty()) {
            return found;
        }
        sa.setXManaCostPaid(values.get(0));
        try {
            return Targets.of(sa);
        } finally {
            sa.setXManaCostPaid(null);
        }
    }
}
