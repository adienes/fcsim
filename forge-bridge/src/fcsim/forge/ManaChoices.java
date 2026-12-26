package fcsim.forge;

import forge.ai.ComputerUtil;
import forge.ai.ComputerUtilMana;
import forge.card.MagicColor;
import forge.card.mana.ManaCost;
import forge.card.mana.ManaCostShard;
import forge.game.cost.Cost;
import forge.game.mana.Mana;
import forge.game.mana.ManaCostBeingPaid;
import forge.game.mana.ManaPool;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;
import static fcsim.forge.StateSerializer.clip;

/** The mana a player pays with, where that is the pilot's to say: Forge's payer finds the lands to tap, but for those that are
 *  kept for something else ({@link Sparing}). */
final class ManaChoices {
    private final Questions ask;
    private final Player player;
    private final Payable payable;
    private final Sparing sparing;

    /** What the pilot keeps, by colour, of more floating mana than the cost being paid needs; null where it was not asked. */
    private Map<Byte, Integer> stays;
    /** How much life the pilot has said to pay in place of mana, as it chose what to tap for the cost being paid; or null. */
    private Integer withLife;

    ManaChoices(Questions ask, Payable payable, Sparing sparing) {
        this.ask = ask;
        this.player = ask.player;
        this.payable = payable;
        this.sparing = sparing;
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
        Integer lifeBefore = withLife;
        while (ask.puzzle.everyMana && !ask.off() && !ComputerUtilMana.canPayManaCost(new ManaCostBeingPaid(due), sa, player, effect)) {
            SpellAbility more = sacrificeFor(sa, due);
            if (more == null || !ComputerUtil.playNoStack(player, more, ask.game, false)) {
                return false;
            }
        }
        stays = ask.asked("what floating mana pays", () -> whatStays(toPay, due, sa, effect));
        try {
            Sparing.Chosen way = sparing.kept(due, sa, effect, goes(due, sa, effect));
            withLife = way.lifeInPlaceOfMana();
            return sparing.without(way.kept(), () -> ComputerUtilMana.payManaCost(due, sa, player, effect));
        } finally {
            stays = before;
            withLife = lifeBefore;
        }
    }

    /** What is sacrificed for mana next, in the middle of paying; null where nothing can be. */
    private SpellAbility sacrificeFor(SpellAbility sa, ManaCostBeingPaid due) {
        List<SpellAbility> ways = payable.sacrificesForMana();
        return ways.isEmpty() ? null : ways.size() == 1 ? ways.get(0) : ask.guarded("what to sacrifice for mana", () ->
                ask.one("choose_modes", sourceName(sa), "Choose a mana ability to go on paying " + due + " with", spellText(sa), ways,
                        ma -> sourceName(ma) + ": " + clip(ma.getDescription(), 160)));
    }

    /** Phyrexian mana, or {B} with K'rrik: which of it is paid with life. Forge's payer took mana wherever there was some.
     *  Null: Forge's AI says. */
    List<ManaCostShard> paidWithLife(SpellAbility sa, ManaCostBeingPaid cost, List<List<ManaCostShard>> ways) {
        List<List<ManaCostShard>> asSaid = withLife == null ? List.of() : ways.stream().filter(way -> 2 * way.size() == withLife).toList();
        return asSaid.size() == 1 ? asSaid.get(0) : ask.one("choose_modes", sourceName(sa), "What to pay for " + cost, spellText(sa), ways, way -> {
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
        return Collections.min(goes.isEmpty() ? choices : goes, FIRST);
    }

    private static final Comparator<Mana> FIRST = Comparator.comparingInt(Mana::getColor).thenComparing(m -> m.getSourceCard().getName());

    /** The floating mana that goes to this cost: for each mana of it, one that can pay it and is not to stay. */
    private List<Mana> goes(ManaCostBeingPaid due, SpellAbility sa, boolean effect) {
        List<Mana> goes = new ArrayList<>();
        ManaPool pool = player.getManaPool();
        if (pool.totalMana() == 0) {
            return goes;
        }
        ComputerUtilMana.applyManaConversions(sa, player, effect);
        List<Mana> left = new ArrayList<>();
        Map<Byte, Integer> keep = new TreeMap<>(stays == null ? Map.of() : stays);
        pool.forEach(m -> {
            if (keep.merge(m.getColor(), -1, Integer::sum) < 0 && (m.getManaAbility() == null || m.getManaAbility().meetsManaRestrictions(sa))) {
                left.add(m);
            }
        });
        List<ManaCostShard> shards = new ArrayList<>(due.getUnpaidShards());
        shards.sort(Comparator.comparing(shard -> shard == ManaCostShard.GENERIC)); // what takes a color first
        for (ManaCostShard shard : shards) {
            left.stream().filter(m -> shard != ManaCostShard.X && pool.canPayForShardWithColor(shard, m.getColor())).min(FIRST).ifPresent(m -> {
                left.remove(m);
                goes.add(m);
            });
        }
        return goes;
    }

    /**
     * Asks what of the floating mana is to stay, where there is more than the cost takes and it can be paid in different
     * colours. Until 2026-12-24 a rule of thumb always decided, and with blue, green and red floating a generic mana took the
     * red one that Grapeshot was to be cast with.
     */
    private Map<Byte, Integer> whatStays(ManaCost toPay, ManaCostBeingPaid due, SpellAbility sa, boolean effect) {
        ManaPool pool = player.getManaPool();
        if (pool.totalMana() < 2) {
            return null;
        }
        // what Grand Architect made is for artifacts: until 2026-12-25 the question offered to pay for any spell with it
        Map<Byte, Integer> floats = new TreeMap<>();
        Map<Byte, Integer> elsewhere = new TreeMap<>();
        pool.forEach(m -> (m.getManaAbility() == null || m.getManaAbility().meetsManaRestrictions(sa) ? floats : elsewhere).merge(m.getColor(), 1, Integer::sum));
        List<ManaCostShard> shards = new ArrayList<>();
        due.getUnpaidShards().forEach(shards::add);
        shards.removeIf(shard -> shard == ManaCostShard.X);
        if (floats.size() < 2 || shards.size() >= floats.values().stream().mapToInt(Integer::intValue).sum()) {
            return null; // all of it goes, or it is all of one colour
        }
        // what the pool's colours could be spent as in the last payment decided until 2026-12-25 whether there was a question
        ComputerUtilMana.applyManaConversions(sa, player, effect);
        List<Map<Byte, Integer>> ways = new ArrayList<>(waysToPay(shards, floats, pool));
        if (ways.size() < 2) {
            return null;
        }
        Frame f = new Frame();
        List<Map<Byte, Integer>> stay = new ArrayList<>();
        for (Map<Byte, Integer> way : ways) {
            Map<Byte, Integer> goes = new TreeMap<>(floats);
            way.forEach((color, n) -> goes.computeIfPresent(color, (k, all) -> all > n ? all - n : null));
            f.option("Pay with " + symbols(goes) + ", keep " + symbols(way));
            f.meaning(symbols(goes)); // however much more floats in a later pass of a loop
            stay.add(new TreeMap<>(way));
            elsewhere.forEach((color, n) -> stay.get(stay.size() - 1).merge(color, n, Integer::sum));
        }
        return ask.pickOne("choose_modes", f.ask(sourceName(sa), "Which of your floating mana pays " + toPay, null, 1, 1), stay);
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
}
