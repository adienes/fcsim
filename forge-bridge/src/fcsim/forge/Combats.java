package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import forge.game.GameEntity;
import forge.game.card.Card;
import forge.game.card.CardCollectionView;
import forge.game.combat.AttackConstraints;
import forge.game.combat.AttackRequirement;
import forge.game.combat.Combat;
import forge.game.combat.CombatUtil;
import forge.game.cost.Cost;
import forge.game.keyword.Keyword;
import forge.game.player.Player;
import forge.util.collect.FCollectionView;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.stream.Collectors;

import static fcsim.forge.StateSerializer.clip;

/** A player's combats: who attacks what, who blocks whom, and how the damage is divided. */
final class Combats {
    /** How many times a combat Forge refuses as a whole is put back to the pilot, with Forge's reason, before Forge's AI declares it. */
    private static final int REASKS = 2;

    private final Questions ask;

    Combats(Questions ask) {
        this.ask = ask;
    }

    /** What an option of the attack stands for; the defender is null where they stay at home. */
    private record Attack(List<Card> attackers, GameEntity defender) {}

    /** What an option of the blocks stands for; the attackers, all alike, are null where they don't block. */
    private record Block(List<Card> blockers, List<Card> attackers) {}

    /** What was declared, and why Forge does not allow it. */
    private record Refusal(String declared, String why) {}

    /** One group per creature, or per batch of creatures alike, of which the pilot chooses one option each. */
    private final class Declaration<T> {
        private final Frame frame = new Frame();
        private final JsonArray groups = new JsonArray();
        private final List<T> meanings = new ArrayList<>();

        void group(List<Card> creatures) {
            JsonObject group = new JsonObject();
            group.addProperty("group", groups.size());
            group.addProperty("label", ask.labels.batch(creatures));
            group.addProperty("id", creatures.get(0).getId());
            groups.add(group);
        }

        /** An option of the last group. */
        JsonObject option(String label, T meaning) {
            JsonObject o = frame.option(label);
            o.addProperty("group", groups.size() - 1);
            meanings.add(meaning);
            return o;
        }

        /**
         * Asks and carries out the answer. Rules across creatures are said up front, since each creature is a choice of its
         * own, and a declaration that still breaks one, and was taken back, is asked again with Forge's reason. Handing it to
         * Forge's AI instead played 6 combats in one game of the 2026-12-19 Sonnet suite. False: Forge's AI has to declare.
         */
        boolean made(String kind, String title, String rules, Function<List<T>, Refusal> carryOut) {
            Refusal refused = null;
            for (int tries = 0; tries <= REASKS; tries++) {
                String said = rules;
                if (refused != null) {
                    ask.puzzle.undone = true; // for a search, a declaration that is not allowed is none
                    said = (rules == null ? "" : rules + " ") + "Your last answer, " + clip(refused.declared, 1500)
                            + ", was not allowed: " + refused.why + " Choose again.";
                }
                frame.ask("", title, said, groups.size(), groups.size());
                frame.facts.add("groups", groups);
                List<T> picked = ask.pick(kind, frame, meanings);
                if (picked == null) {
                    return false;
                }
                refused = carryOut.apply(picked);
                if (refused == null) {
                    return true;
                }
            }
            ask.seat.fellBack("bridge: " + kind + ": " + refused.why);
            return false;
        }
    }

    // ---- Attackers ---------------------------------------------------------------------------------------------------

    /** Whether the attack is declared, or there is none to declare; if not Forge's AI has to. */
    boolean attack(Player attacking, Combat combat) {
        FCollectionView<GameEntity> defenders = CombatUtil.getAllPossibleDefenders(attacking);
        if (defenders == null || defenders.isEmpty()) {
            return true;
        }
        List<Card> able = attacking.getCreaturesInPlay().stream()
                .filter(c -> CombatUtil.canAttack(c) && defenders.anyMatch(d -> CombatUtil.canAttack(c, d))).toList();
        if (able.isEmpty()) {
            ask.seat.passedUnasked();
            return true;
        }
        return Boolean.TRUE.equals(ask.guarded("declareAttackers", () -> declareAttack(able, defenders, combat)));
    }

    private boolean declareAttack(List<Card> able, FCollectionView<GameEntity> defenders, Combat combat) {
        AttackConstraints constraints = combat.getAttackConstraints();
        Map<Card, AttackRequirement> requirements = constraints.getRequirements();
        List<List<Card>> batches = Alike.batches(able, c -> isRequired(requirements.get(c)));
        Declaration<Attack> attack = new Declaration<>();
        for (List<Card> batch : batches) {
            attack.group(batch);
            offerAttacks(attack, batch, defenders, requirements.get(batch.get(0)));
        }
        Alike.tellApart(attack.groups, Alike.firsts(batches));
        combat.clearAttackers();
        return attack.made("declare_attackers", "Declare attackers: one choice for each creature that can attack", CombatRules.attack(constraints), picked -> {
            for (Attack a : picked) {
                if (a.defender != null) {
                    a.attackers.forEach(c -> combat.addAttacker(c, a.defender));
                }
            }
            String broken = CombatRules.brokenBy(combat);
            if (broken == null) {
                return null;
            }
            Refusal refusal = new Refusal(declared(combat), broken);
            combat.clearAttackers();
            return refusal;
        });
    }

    private static boolean isRequired(AttackRequirement required) {
        return required != null && required.hasRequirement();
    }

    /**
     * Not attacking, or each defender it may attack. A creature that must attack (goad, "attacks each combat if able") is
     * offered only the choices that break the fewest of its own requirements; a defender behind an attack cost stays on
     * offer, since a requirement never obliges paying one.
     */
    private void offerAttacks(Declaration<Attack> attack, List<Card> batch, FCollectionView<GameEntity> defenders, AttackRequirement required) {
        Card c = batch.get(0);
        Map<GameEntity, Cost> costs = new LinkedHashMap<>(); // of each choice, null where it is free
        costs.put(null, null);
        for (GameEntity d : defenders) {
            if (CombatUtil.canAttack(c, d)) {
                costs.put(d, CombatUtil.getAttackCost(ask.game, c, d));
            }
        }
        int fewest = !isRequired(required) ? Integer.MAX_VALUE : costs.entrySet().stream().filter(e -> e.getValue() == null)
                .mapToInt(e -> required.countOwnViolations(e.getKey())).min().getAsInt();
        costs.forEach((d, cost) -> {
            if (fewest != Integer.MAX_VALUE && cost == null && required.countOwnViolations(d) > fewest) {
                return;
            }
            JsonObject o = attack.option(d == null ? "Don't attack" : "Attack " + ask.labels.defender(d), new Attack(batch, d));
            if (d != null) {
                o.addProperty("defender_id", d.getId());
            }
            if (cost != null) {
                o.addProperty("attack_cost", cost.toSimpleString() + (batch.size() > 1 ? " for each" : ""));
            }
        });
    }

    private static String declared(Combat combat) {
        String all = combat.getAttackersAndDefenders().entrySet().stream()
                .map(e -> e.getKey().getName() + " attacks " + e.getValue().getName()).collect(Collectors.joining(", "));
        return all.isEmpty() ? "no attack" : all;
    }

    // ---- Blockers ----------------------------------------------------------------------------------------------------

    /** Whether the blocks are declared, or there are none to declare; if not Forge's AI has to. */
    boolean block(Player defender, Combat combat) {
        List<Card> incoming = new ArrayList<>(); // at this player, or at a planeswalker of theirs
        combat.getDefendersControlledBy(defender).forEach(d -> incoming.addAll(combat.getAttackersOf(d)));
        if (incoming.isEmpty()) {
            return true;
        }
        List<Card> able = defender.getCreaturesInPlay().stream().filter(c -> CombatUtil.canBlockAtLeastOne(c, incoming)).toList();
        if (able.isEmpty()) {
            ask.seat.passedUnasked();
            return true;
        }
        return Boolean.TRUE.equals(ask.guarded("declareBlockers", () -> declareBlocks(defender, able, incoming, combat)));
    }

    /** Not blocking, or each attacker it can block. Attackers alike are one option when there are many, and the blockers that
     *  choose it take different ones. */
    private boolean declareBlocks(Player defender, List<Card> able, List<Card> incoming, Combat combat) {
        List<List<Card>> attackers = attackerKinds(defender, incoming, combat);
        List<String> names = attackerNames(attackers);
        List<List<Card>> batches = Alike.batches(able, b -> false);
        Declaration<Block> blocks = new Declaration<>();
        for (List<Card> batch : batches) {
            blocks.group(batch);
            blocks.option("Don't block", new Block(batch, null));
            for (int k = 0; k < attackers.size(); k++) {
                offerBlock(blocks, batch, attackers.get(k), names.get(k), defender, combat);
            }
        }
        Alike.tellApart(blocks.groups, Alike.firsts(batches));
        return blocks.made("declare_blockers", "Declare blockers: one choice for each creature that can block", CombatRules.block(defender, able), picked -> {
            String declared = putBlockers(picked, defender, combat);
            String broken = CombatUtil.validateBlocks(combat, defender);
            if (broken == null) {
                return null;
            }
            able.forEach(combat::undoBlockingAssignment);
            return new Refusal(declared, broken);
        });
    }

    private static List<List<Card>> attackerKinds(Player defender, List<Card> incoming, Combat combat) {
        List<List<Card>> kinds = new ArrayList<>();
        if (incoming.size() <= Alike.MAX_LISTED_CREATURES) {
            incoming.forEach(a -> kinds.add(List.of(a)));
        } else {
            combat.getDefendersControlledBy(defender).forEach(d -> kinds.addAll(Alike.kinds(combat.getAttackersOf(d), combat::isBlocked)));
        }
        return kinds;
    }

    /** Attackers nothing tells apart get a number: two blockers on one of them is another defence than one on each. Until
     *  2026-12-24 both read the same, and a search that tries every defence tried only the first. */
    private List<String> attackerNames(List<List<Card>> kinds) {
        List<Card> firsts = Alike.firsts(kinds);
        List<String> apart = Alike.apart(firsts.stream().map(ask.labels::creature).toList(), firsts, null);
        List<String> names = new ArrayList<>();
        Map<String, Integer> times = new HashMap<>(), nth = new HashMap<>();
        for (int k = 0; k < firsts.size(); k++) {
            Card a = firsts.get(k);
            names.add(a.getController().getName() + "'s " + ask.labels.creature(a) + apart.get(k));
            times.merge(names.get(k), 1, Integer::sum);
        }
        names.replaceAll(name -> times.get(name) > 1 ? name + " #" + nth.merge(name, 1, Integer::sum) : name);
        return names;
    }

    private void offerBlock(Declaration<Block> blocks, List<Card> batch, List<Card> kind, String name, Player defender, Combat combat) {
        Card a = kind.get(0);
        if (!CombatUtil.canBlock(a, batch.get(0), combat)) {
            return;
        }
        GameEntity target = combat.getDefenderByAttacker(a);
        String at = target == null ? "" : target.equals(defender) ? " (attacking you)" : " (attacking " + target.getName() + ")";
        String alike = kind.size() > 1 ? ", one of " + kind.size() + " alike (each blocker takes another)" : "";
        JsonObject o = blocks.option("Block " + name + at + alike, new Block(batch, kind));
        o.addProperty("attacker_id", a.getId());
        int need = CombatUtil.getMinNumBlockersForAttacker(a, defender);
        if (need > 1) {
            o.addProperty("blockers_needed", need);
        }
    }

    /** Puts the blockers in the way and says which they are. */
    private String putBlockers(List<Block> picked, Player defender, Combat combat) {
        List<String> said = new ArrayList<>();
        Map<List<Card>, Integer> taken = new IdentityHashMap<>(); // blockers so far on each kind of attacker
        for (Block block : picked) {
            List<Card> kind = block.attackers;
            if (kind == null) {
                continue;
            }
            int need = Math.max(1, CombatUtil.getMinNumBlockersForAttacker(kind.get(0), defender));
            for (Card b : block.blockers) {
                int n = taken.merge(kind, 1, Integer::sum) - 1;
                combat.addBlocker(kind.get(n / need % kind.size()), b);
            }
            said.add(ask.labels.batch(block.blockers) + " blocks " + ask.labels.card(kind.get(0)));
        }
        return said.isEmpty() ? "no blocks" : String.join(", ", said);
    }

    // ---- Damage ------------------------------------------------------------------------------------------------------

    /**
     * How an attacker's combat damage is divided among its blockers (and, with trample, the player or planeswalker it
     * attacks): the pilot says what each but the last gets, the last gets the rest. Until 2026-12-16 Forge's AI did.
     * With trample the pilot first says how much goes past the blockers, at most what is left once each has lethal
     * (CR 702.19c); then, if any does, each blocker is asked from its lethal up. Until 2026-12-19 the pilot was asked
     * blocker by blocker with the rest to the player, and an answer that left a blocker short was handed to Forge's AI
     * (twice in the 2026-12-19 Haiku suite), checked on the blockers' total, not each one. Null: Forge's AI does.
     */
    Map<Card, Integer> divideDamage(Card attacker, CardCollectionView blockers, int damage, GameEntity defender) {
        boolean trample = defender != null && attacker.hasKeyword(Keyword.TRAMPLE);
        int recipients = (blockers != null ? blockers.size() : 0) + (trample ? 1 : 0);
        return recipients < 2 || damage <= 0 ? null : ask.asked("assignCombatDamage", "combat damage assignment", () -> {
            List<Card> list = new ArrayList<>(blockers);
            // in one order, however the blocks were declared: a recorded line did not fit when it was another (PS_GRN4, 2026-12-25)
            list.sort(Comparator.comparing((Card b) -> ask.labels.entity(b)).thenComparing(Card::getId));
            boolean deathtouch = attacker.hasKeyword(Keyword.DEATHTOUCH);
            List<Integer> lethal = list.stream().map(b -> deathtouch ? 1 : Math.max(0, b.getLethalDamage())).toList();
            int past = 0;
            if (trample) {
                Integer over = tramplesOver(attacker, damage, lethal.stream().mapToInt(Integer::intValue).sum(), defender);
                if (over == null) {
                    return null;
                }
                past = over;
            }
            Map<Card, Integer> out = amongBlockers(attacker, list, lethal, damage - past, past > 0);
            if (out != null && trample) {
                out.put(null, past);
            }
            return out;
        });
    }

    private Integer tramplesOver(Card attacker, int damage, int lethal, GameEntity defender) {
        return damage <= lethal ? Integer.valueOf(0) : ask.numberIn(attacker.getName(), "Combat damage: " + damage + " to divide. How much tramples over to "
                + ask.labels.entity(defender) + "?", "The blockers need " + lethal + " between them for lethal damage to each; "
                + "the rest is divided among them next.", 0, damage - lethal);
    }

    /** Each in turn, the last taking what is left; `each`: they get lethal damage at least, since some goes past them. */
    private Map<Card, Integer> amongBlockers(Card attacker, List<Card> blockers, List<Integer> lethal, int damage, boolean each) {
        Map<Card, Integer> out = new LinkedHashMap<>();
        int left = damage;
        int lethalAfter = lethal.stream().mapToInt(Integer::intValue).sum(); // what the blockers after this one need
        for (int i = 0; i < blockers.size(); i++) {
            Card b = blockers.get(i);
            lethalAfter -= lethal.get(i);
            int min = each ? lethal.get(i) : 0;
            int max = each ? left - lethalAfter : left;
            Integer amount = i == blockers.size() - 1 ? Integer.valueOf(left) : min >= max ? Integer.valueOf(min)
                    : ask.numberIn(attacker.getName(), "Combat damage: " + damage + " to divide among the blockers. How much to "
                            + ask.labels.entity(b) + " (lethal is " + lethal.get(i) + ")?", left + " left for it and the rest", min, max);
            if (amount == null) {
                return null;
            }
            out.put(b, amount);
            left -= amount;
        }
        return out;
    }

    /** Whose damage a shield takes that is too small for all of it (Harm's Way under Cave-In): the pilot says for each but the
     *  last. Null: Forge's AI does. */
    Map<GameEntity, Integer> divideShield(Card source, Map<GameEntity, Integer> affected, int shield) {
        if (ask.off() || ask.inLoop("division of a shield")) {
            return null;
        }
        List<GameEntity> list = new ArrayList<>(affected.keySet());
        list.sort(Comparator.comparing((GameEntity ge) -> ge instanceof Card).thenComparing(GameEntity::getId));
        Map<GameEntity, Integer> out = new LinkedHashMap<>();
        int left = shield;
        int after = affected.values().stream().mapToInt(Integer::intValue).sum();
        for (GameEntity ge : list) {
            int damage = affected.get(ge);
            after -= damage;
            int min = Math.max(0, left - after);
            int max = Math.min(damage, left);
            Integer v = min >= max ? Integer.valueOf(min) : ask.numberIn(source.getName(), "It takes " + shield + " of the damage. How much of the "
                    + damage + " to " + ask.labels.entity(ge) + "?", left + " left for it and the rest", min, max);
            if (v == null) {
                return null;
            }
            out.put(ge, v);
            left -= v;
        }
        return out;
    }
}
