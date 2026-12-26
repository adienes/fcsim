package fcsim.forge;

import forge.game.GameEntity;
import forge.game.card.Card;
import forge.game.combat.AttackConstraints;
import forge.game.combat.AttackRestriction;
import forge.game.combat.AttackRestrictionType;
import forge.game.combat.Combat;
import forge.game.combat.CombatUtil;
import forge.game.combat.GlobalAttackRestrictions;
import forge.game.player.Player;
import forge.game.staticability.StaticAbilityBlockRestrict;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** The rules across the creatures of a combat ("no more than one creature can attack each combat", "can't attack alone"), in
 *  Forge's words: to tell the pilot of beforehand, and to say which of them an attack broke. */
final class CombatRules {
    private CombatRules() {}

    /** For the attack, or null when there are none. */
    static String attack(AttackConstraints constraints) {
        List<String> rules = new ArrayList<>();
        GlobalAttackRestrictions global = constraints.getGlobalRestrictions();
        if (global.getMax() != null) {
            rules.add("No more than " + creatures(global.getMax()) + " can attack this combat.");
        }
        global.getDefenderMax().forEach((defender, max) -> rules.add("No more than " + creatures(max) + " can attack " + defender.getName() + "."));
        constraints.getRestrictions().forEach((c, restriction) -> {
            for (AttackRestrictionType t : restriction.getTypes()) {
                String keyword = restriction.getKeyword(t);
                if (keyword != null) {
                    rules.add(keyword.replace("CARDNAME", c.getName()));
                }
            }
        });
        return rules.isEmpty() ? null : String.join(" ", rules);
    }

    /** For the blocks, or null when there are none. */
    static String block(Player defender, List<Card> blockers) {
        List<String> rules = new ArrayList<>();
        int max = StaticAbilityBlockRestrict.blockRestrictNum(defender);
        if (max != Integer.MAX_VALUE) {
            rules.add("No more than " + creatures(max) + " can block this combat.");
        }
        for (Card b : blockers) {
            for (String keyword : List.of("CARDNAME can't attack or block alone.", "CARDNAME can't block alone.",
                    "CARDNAME can't block unless at least two other creatures block.",
                    "CARDNAME can't block unless a creature with greater power also blocks.")) {
                if (b.hasKeyword(keyword)) {
                    rules.add(keyword.replace("CARDNAME", b.getName()));
                }
            }
        }
        return rules.isEmpty() ? null : String.join(" ", rules);
    }

    /** Why Forge refuses this attack as a whole, or null when it is legal. */
    static String brokenBy(Combat combat) {
        if (CombatUtil.validateAttackers(combat)) {
            return null;
        }
        AttackConstraints constraints = combat.getAttackConstraints();
        Map<Card, GameEntity> attackers = combat.getAttackersAndDefenders();
        if (constraints.countViolations(attackers) != -1) {
            return "creatures that must attack if able (goaded, or \"attacks each combat if able\") were held back: an attack must "
                    + "break as few of those requirements as it can.";
        }
        GlobalAttackRestrictions global = constraints.getGlobalRestrictions();
        if (global.getMax() != null && attackers.size() > global.getMax()) {
            return "no more than " + creatures(global.getMax()) + " can attack this combat.";
        }
        for (Map.Entry<GameEntity, Integer> e : global.getDefenderMax().entrySet()) {
            long n = attackers.values().stream().filter(d -> d == e.getKey()).count();
            if (n > e.getValue()) {
                return "no more than " + creatures(e.getValue()) + " can attack " + e.getKey().getName() + ".";
            }
        }
        for (Card c : attackers.keySet()) {
            AttackRestriction r = constraints.getRestrictions().get(c);
            if (r != null) {
                for (AttackRestrictionType t : r.getViolation(attackers)) {
                    String keyword = r.getKeyword(t);
                    return keyword != null ? keyword.replace("CARDNAME", c.getName()) : c.getName() + " can't attack with the others.";
                }
            }
        }
        return "the attack breaks a rule across creatures.";
    }

    private static String creatures(int n) {
        return n + (n == 1 ? " creature" : " creatures");
    }
}
