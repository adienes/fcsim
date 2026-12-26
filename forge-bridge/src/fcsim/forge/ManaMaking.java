package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import forge.ai.ComputerUtil;
import forge.ai.ComputerUtilMana;
import forge.card.MagicColor;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.card.CardUtil;
import forge.game.cost.CostTap;
import forge.game.player.Player;
import forge.game.spellability.AbilityManaPart;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Mana made ahead of what it is for, from the sources the pilot says: one question, with what each source can make or to leave it.
 * Until 2026-12-25 every source was tapped, for the ability a rule of thumb took for the biggest: Gaea's Cradle made the one
 * green that Yavimaya lets it make, since its own amount is not a number but a count, and a land of two colors made the first.
 */
final class ManaMaking {
    private final Questions ask;
    private final Player player;

    ManaMaking(Questions ask) {
        this.ask = ask;
        this.player = ask.player;
    }

    /** One way to tap a source: its ability, the color to choose for it or null, and what that makes. */
    private record Way(SpellAbility ability, String color, String makes, int amount) {}

    /** Sources that make the same in the same one way are asked about together, any other alone. */
    private record Source(List<Card> cards, List<Way> ways) {}

    boolean canMake() {
        return player.getCardsIn(ZoneType.Battlefield).anyMatch(c -> !ways(c).isEmpty());
    }

    /** Taps the sources the pilot chooses, but none of these cards, and says how many it tapped. */
    int make(Set<Integer> but, String title) {
        List<Source> sources = sources(but);
        if (sources.isEmpty()) {
            return 0;
        }
        List<List<Way>> chosen = choose(sources, title);
        int tapped = 0;
        for (List<Way> ways : chosen == null ? List.<List<Way>>of() : chosen) {
            for (Way way : ways) {
                tapped += tap(way) ? 1 : 0;
            }
        }
        return tapped;
    }

    private boolean tap(Way way) {
        try {
            if (!way.ability.canPlay()) {
                return false;
            }
            if (way.color != null) {
                way.ability.getManaPart().setExpressChoice(way.color);
            }
            return ComputerUtil.playNoStack(player, way.ability, ask.game, false);
        } catch (Exception e) {
            ask.seat.fellBack("bridge: tapping " + way.ability.getHostCard().getName() + ": " + e);
            return false;
        }
    }

    // ---- The question ------------------------------------------------------------------------------------------------

    /** Of each source, the ways in which its cards are tapped. */
    private List<List<Way>> choose(List<Source> sources, String title) {
        Frame f = new Frame();
        JsonArray groups = new JsonArray();
        List<List<Way>> meant = new ArrayList<>();
        for (Source source : sources) {
            JsonObject group = new JsonObject();
            int n = source.cards.size();
            group.addProperty("group", groups.size());
            group.addProperty("label", ask.labels.card(source.cards.get(0)) + (n > 1 ? " x" + n : ""));
            group.addProperty("id", source.cards.get(0).getId());
            if (n == 1) {
                for (Way way : source.ways) {
                    offer(f, groups.size(), "Tap for " + way.makes, source.ways.size() == 1 ? "all" : way.makes, List.of(way), meant);
                }
            } else {
                List<Way> all = source.cards.stream().map(c -> ways(c).get(0)).toList();
                for (int k = n; k > 0; k--) {
                    offer(f, groups.size(), "Tap " + (k == n ? "all " + n : k) + " for " + all.get(0).makes + (k > 1 ? " each" : ""), k == n ? "all" : "" + k, all.subList(0, k), meant);
                }
            }
            offer(f, groups.size(), "Leave " + (n > 1 ? "them" : "it") + " untapped", "none", List.of(), meant);
            groups.add(group);
        }
        Alike.tellApart(groups, sources.stream().map(s -> s.cards.get(0)).toList());
        f.ask("", title, null, groups.size(), groups.size());
        f.facts.add("groups", groups);
        return ask.guarded("choose_mana", () -> ask.pick("choose_mana", f, meant));
    }

    private static void offer(Frame f, int group, String label, String means, List<Way> ways, List<List<Way>> meant) {
        f.option(label).addProperty("group", group);
        f.meaning(means);
        meant.add(ways);
    }

    private List<Source> sources(Set<Integer> but) {
        Map<String, Source> sources = new LinkedHashMap<>();
        for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
            List<Way> ways = but.contains(c.getId()) ? List.of() : ways(c);
            if (!ways.isEmpty()) {
                sources.computeIfAbsent(ways.size() == 1 ? Alike.key(c) : "#" + c.getId(), k -> new Source(new ArrayList<>(), ways)).cards.add(c);
            }
        }
        return new ArrayList<>(sources.values());
    }

    // ---- What a source can make --------------------------------------------------------------------------------------

    /** The mana abilities of an untapped permanent that cost no more than {T}, for each color they let one choose; the most mana first. */
    private List<Way> ways(Card c) {
        List<Way> ways = new ArrayList<>();
        if (c.isTapped() || c.isCreature() && c.isSick() && !c.hasKeyword("Haste")) {
            return ways;
        }
        Set<String> made = new HashSet<>();
        for (SpellAbility ma : ComputerUtilMana.getAIPlayableMana(c)) {
            try {
                ma.setActivatingPlayer(player);
                if (ma.isManaAbility() && ma.canPlay() && !ma.isForbidden(player) && ma.getPayCosts() != null
                        && ma.getPayCosts().hasOnlySpecificCostType(CostTap.class) && ma.getManaPart() != null) {
                    waysOf(ma).stream().filter(way -> made.add(way.makes)).forEach(ways::add);
                }
            } catch (Exception e) {
                ask.seat.fellBack("bridge: the mana of " + c.getName() + ": " + e);
            }
        }
        ways.sort(Comparator.comparingInt(Way::amount).reversed());
        return ways;
    }

    private List<Way> waysOf(SpellAbility ma) {
        int damage = ManaAbilities.damage(ma, player);
        AbilityManaPart part = ma.getManaPart();
        String hurts = onlyFor(ma, part) + (damage <= 0 ? "" : " (" + damage + " damage to you)");
        int amount = ma.amountOfManaGenerated(false);
        if (amount <= 0 || damage >= player.getLife()) {
            return List.of();
        }
        List<String> colors = ma.getApi() == ApiType.ManaReflected ? CardUtil.getReflectableManaColors(ma).stream().map(MagicColor::toShortString).sorted().toList()
                : part.isComboMana() ? List.of(part.getComboColors(ma).trim().split("\\s+")) : part.isAnyMana() ? List.of("W", "U", "B", "R", "G") : null;
        if (colors == null) {
            List<String> made = part.isSpecialMana() ? List.of() : Arrays.asList(part.mana(ma).trim().split("\\s+"));
            String makes = made.isEmpty() ? "its mana" : amount == 1 || made.size() > 1 ? symbols(made, amount) : times(made.get(0), amount);
            return List.of(new Way(ma, null, makes + hurts, amount * Math.max(1, made.size())));
        }
        if (part.isComboMana() && amount > 1) { // which of them is asked as it is made
            return List.of(new Way(ma, null, amount + " mana, of " + String.join(" or ", colors.stream().map(m -> "{" + m + "}").toList()) + " as you choose next" + hurts, amount));
        }
        return colors.stream().filter(m -> !m.isBlank()).map(m -> new Way(ma, m, times(m, amount) + hurts, amount)).toList();
    }

    /** What its mana may be spent on, as the card has it, or nothing. */
    private static String onlyFor(SpellAbility ma, AbilityManaPart part) {
        if (part.getManaRestrictions() == null || part.getManaRestrictions().isEmpty()) {
            return "";
        }
        Matcher said = ONLY.matcher(String.valueOf(ma.getDescription()));
        return " (" + (said.find() ? StateSerializer.clip(said.group().substring(0, 1).toLowerCase() + said.group().substring(1), 160) : "to be spent on some things only") + ")";
    }

    private static final Pattern ONLY = Pattern.compile("Spend this mana only [^.\\n]*");

    private static String times(String mana, int amount) {
        return amount > 5 ? amount + " x {" + mana + "}" : ("{" + mana + "}").repeat(amount);
    }

    private static String symbols(List<String> made, int amount) {
        return String.join("", made.stream().map(m -> "{" + m + "}").toList()).repeat(Math.min(amount, 10));
    }
}
