package fcsim.forge;

import forge.ai.ComputerUtil;
import forge.ai.ComputerUtilMana;
import forge.card.MagicColor;
import forge.card.mana.ManaCost;
import forge.card.mana.ManaCostShard;
import forge.game.card.Card;
import forge.game.cost.Cost;
import forge.game.cost.CostTap;
import forge.game.mana.Mana;
import forge.game.mana.ManaCostBeingPaid;
import forge.game.mana.ManaPool;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.regex.Pattern;

import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;
import static fcsim.forge.StateSerializer.clip;

/** The mana a player makes and pays with, where that is the pilot's to say: Forge's payer finds the lands to tap. */
final class ManaChoices {
    private final Questions ask;
    private final Player player;
    private final Payable payable;

    /** What the pilot keeps, by colour, of more floating mana than the cost being paid needs; null where it was not asked. */
    private Map<Byte, Integer> stays;

    ManaChoices(Questions ask, Payable payable) {
        this.ask = ask;
        this.player = ask.player;
        this.payable = payable;
    }

    // ---- Paying ------------------------------------------------------------------------------------------------------

    /** Whether the cost is paid. Nothing is once the game is over: a sacrifice does nothing then, and Forge's AI went on
     *  sacrificing the same creature for mana for ever, the game having been ended at the question whether to pay for Mana Leak
     *  (2026-12-24). */
    boolean pay(ManaCost toPay, SpellAbility sa, boolean effect) {
        if (ask.game.isGameOver()) {
            return false;
        }
        // worked out once: that taps what convokes, and done for the question and again for the payment it tapped more (2026-12-25)
        ManaCostBeingPaid due = ComputerUtilMana.calculateManaCost(new Cost(toPay, effect), sa, player, false, 0, effect);
        Map<Byte, Integer> before = stays;
        while (ask.puzzle.everyMana && !ask.off() && !ComputerUtilMana.canPayManaCost(new ManaCostBeingPaid(due), sa, player, effect)) {
            SpellAbility more = sacrificeFor(sa, due);
            if (more == null || !ComputerUtil.playNoStack(player, more, ask.game, false)) {
                return false;
            }
        }
        stays = whatStays(toPay, due, sa, effect);
        try {
            return ComputerUtilMana.payManaCost(due, sa, player, effect);
        } finally {
            stays = before;
        }
    }

    /** What is sacrificed for mana next, in the middle of paying; null where nothing can be. */
    private SpellAbility sacrificeFor(SpellAbility sa, ManaCostBeingPaid due) {
        List<SpellAbility> ways = payable.sacrificesForMana();
        return ways.isEmpty() ? null : ways.size() == 1 ? ways.get(0)
                : ask.one("choose_modes", sourceName(sa), "Choose a mana ability to go on paying " + due + " with", spellText(sa), ways,
                        ma -> sourceName(ma) + ": " + clip(ma.getDescription(), 160));
    }

    /** Phyrexian mana, or {B} with K'rrik: which of it is paid with life. Forge's payer took mana wherever there was some.
     *  Null: Forge's AI says. */
    List<ManaCostShard> paidWithLife(SpellAbility sa, ManaCostBeingPaid cost, List<List<ManaCostShard>> ways) {
        return ask.off() || sa.isManaAbility() || ask.inLoop("life for mana") ? null
                : ask.one("choose_modes", sourceName(sa), "What to pay for " + cost, spellText(sa), ways, way -> {
            ManaCostBeingPaid rest = new ManaCostBeingPaid(cost);
            way.forEach(shard -> rest.decreaseShard(shard, 1));
            String mana = rest.isPaid() ? "" : rest.toString().replace("/P}", "}");
            return "Pay " + (way.isEmpty() ? mana : (mana.isEmpty() ? "" : mana + " and ") + 2 * way.size() + " life");
        });
    }

    // ---- Floating mana -----------------------------------------------------------------------------------------------

    /** What the pilot said goes ({@link #whatStays}); else the first by colour and source: Forge's AI takes the first in the pool,
     *  and trying whether a spell can be paid for changes that order (2026-12-24). */
    Mana fromPool(List<Mana> choices) {
        List<Mana> goes = new ArrayList<>(choices);
        if (stays != null) {
            goes.removeIf(m -> player.getManaPool().getAmountOfColor(m.getColor()) <= stays.getOrDefault(m.getColor(), 0));
        }
        return Collections.min(goes.isEmpty() ? choices : goes, Comparator.comparingInt(Mana::getColor).thenComparing(m -> m.getSourceCard().getName()));
    }

    /**
     * Asks what of the floating mana is to stay, where there is more than the cost takes and it can be paid in different
     * colours. Until 2026-12-24 a rule of thumb always decided, and with blue, green and red floating a generic mana took the
     * red one that Grapeshot was to be cast with.
     */
    private Map<Byte, Integer> whatStays(ManaCost toPay, ManaCostBeingPaid due, SpellAbility sa, boolean effect) {
        ManaPool pool = player.getManaPool();
        if (ask.off() || pool.totalMana() < 2) {
            return null;
        }
        Map<Byte, Integer> floats = new TreeMap<>();
        pool.forEach(m -> floats.merge(m.getColor(), 1, Integer::sum));
        List<ManaCostShard> shards = new ArrayList<>();
        due.getUnpaidShards().forEach(shards::add);
        shards.removeIf(shard -> shard == ManaCostShard.X);
        if (floats.size() < 2 || shards.size() >= pool.totalMana()) {
            return null; // all of it goes, or it is all of one colour
        }
        // what the pool's colours could be spent as in the last payment decided until 2026-12-25 whether there was a question
        ComputerUtilMana.applyManaConversions(sa, player, effect);
        List<Map<Byte, Integer>> ways = new ArrayList<>(waysToPay(shards, floats, pool));
        return ways.size() < 2 ? null : ask.one("choose_modes", sourceName(sa), "Which of your floating mana pays " + toPay, null, ways, way -> {
            Map<Byte, Integer> goes = new TreeMap<>(floats);
            way.forEach((color, n) -> goes.computeIfPresent(color, (k, all) -> all > n ? all - n : null));
            return "Pay with " + symbols(goes) + ", keep " + symbols(way);
        });
    }

    /** Each different rest of the floating mana, by colour, once all the shards are paid with it. */
    private static Set<Map<Byte, Integer>> waysToPay(List<ManaCostShard> shards, Map<Byte, Integer> floats, ManaPool pool) {
        Set<Map<Byte, Integer>> left = new LinkedHashSet<>(List.of(floats));
        for (ManaCostShard shard : shards) {
            Set<Map<Byte, Integer>> then = new LinkedHashSet<>();
            for (Map<Byte, Integer> of : left) {
                for (Byte color : of.keySet()) {
                    if (pool.canPayForShardWithColor(shard, color)) {
                        Map<Byte, Integer> less = new TreeMap<>(of);
                        less.computeIfPresent(color, (c, n) -> n > 1 ? n - 1 : null);
                        then.add(less);
                    }
                }
            }
            left = then;
        }
        return left;
    }

    private static String symbols(Map<Byte, Integer> mana) {
        StringBuilder out = new StringBuilder();
        mana.forEach((color, n) -> out.append(("{" + MagicColor.toShortString(color) + "}").repeat(n)));
        return out.toString();
    }

    // ---- Mana made ahead of what it is for ---------------------------------------------------------------------------

    private static final Pattern COLORED = Pattern.compile("[WUBRG]|Any");

    boolean canFloat() {
        return player.getCardsIn(ZoneType.Battlefield).anyMatch(c -> floatable(c) != null);
    }

    /** Taps every permanent that makes mana safely, but for these cards, and says how much more is in the pool. */
    int floatAll(Set<Integer> but) {
        int before = player.getManaPool().totalMana();
        for (Card c : new ArrayList<>(player.getCardsIn(ZoneType.Battlefield))) {
            SpellAbility best = but.contains(c.getId()) ? null : floatable(c);
            if (best != null) {
                try {
                    ComputerUtil.playNoStack(player, best, ask.game, false);
                } catch (Exception e) {
                    ask.seat.fellBack("bridge: tapping " + c.getName() + ": " + e);
                }
            }
        }
        return Math.max(0, player.getManaPool().totalMana() - before);
    }

    /** The mana ability of an untapped permanent that floats safely: only a {T} cost, no damage to you; the biggest one. */
    private SpellAbility floatable(Card c) {
        if (c.isTapped() || c.isCreature() && c.isSick() && !c.hasKeyword("Haste")) {
            return null;
        }
        SpellAbility best = null;
        int most = -1;
        for (SpellAbility ma : ComputerUtilMana.getAIPlayableMana(c)) {
            try {
                ma.setActivatingPlayer(player);
                int worth = isSafe(ma) ? worth(ma) : -1;
                if (worth > most) {
                    most = worth;
                    best = ma;
                }
            } catch (Exception e) {
                ask.seat.fellBack("bridge: the mana of " + c.getName() + ": " + e);
            }
        }
        return best;
    }

    private boolean isSafe(SpellAbility ma) {
        return ma.isManaAbility() && ma.canPlay() && !ma.isForbidden(player) && ma.getPayCosts() != null
                && ma.getPayCosts().hasOnlySpecificCostType(CostTap.class) && ComputerUtilMana.estimateTapDamage(player, ma) <= 0;
    }

    /** The amount first ("C C C" is 3), and a color before none. */
    private static int worth(SpellAbility ma) {
        String made = ma.getManaPart() != null ? ma.getManaPart().getOrigProduced() : "";
        int amount = made.trim().split("\\s+").length;
        if (ma.getManaPart() != null && ma.getParam("Amount") != null) {
            try {
                amount = Integer.parseInt(ma.getParam("Amount"));
            } catch (NumberFormatException ignored) {
                // an amount worked out as it is made: as many as are listed
            }
        }
        return amount * 10 + (COLORED.matcher(made).find() ? 2 : 0);
    }
}
