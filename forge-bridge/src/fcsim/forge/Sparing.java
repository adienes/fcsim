package fcsim.forge;

import com.google.gson.JsonObject;
import forge.ai.ComputerUtilMana;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.mana.Mana;
import forge.game.mana.ManaCostBeingPaid;
import forge.game.mana.ManaPool;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.Collection;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Supplier;
import java.util.stream.Collectors;

/**
 * What a cost leaves untapped, where that decides what the player can still play. Forge's payer finds the permanents to tap, by
 * rules of thumb about the colors in hand; until 2026-12-25 that was the last word, and pilots found they had paid for a creature
 * with the one blue source they meant to hold a counterspell with (61 of them said so, in 52 of 1,772 seats' games).
 *
 * What the payer would tap is compared with what else would pay, by the plays that stay possible one by one. Where one way leaves
 * all that any other does, it is taken without a question; where each leaves something the others do not, the pilot chooses.
 */
final class Sparing {
    private static final int MOST_PLAYS = 30;
    private static final int MOST_WAYS = 6;

    private final Questions ask;
    private final Player player;
    private final Plays plays;
    private final Payable payable;

    Sparing(Questions ask, Plays plays, Payable payable) {
        this.ask = ask;
        this.player = ask.player;
        this.plays = plays;
        this.payable = payable;
    }

    /** `kept`: what the payer may not tap; `tapped`: what it taps then; `leaves`: the plays that are still possible after it. */
    private record Way(Set<Card> kept, Set<Card> tapped, Set<SpellAbility> leaves) {}

    /** Pays with this of the player's permanents kept from Forge's payer: it does not tap what is tapped. */
    <T> T without(Collection<Card> kept, Supplier<T> pays) {
        List<Card> held = kept.stream().filter(c -> c.isInPlay() && !c.isTapped()).toList();
        held.forEach(c -> c.setTapped(true));
        try {
            return pays.get();
        } finally {
            held.forEach(c -> c.setTapped(false));
        }
    }

    /** The permanents not to tap for this cost. */
    Collection<Card> kept(ManaCostBeingPaid due, SpellAbility sa, boolean effect) {
        if (ask.off() || ask.puzzle.everyMana || sa.isManaAbility() || sa.isOffering() || sa.isEmerge() || due.isPaid()) {
            return List.of();
        }
        Card casting = ask.underway.casting;
        ask.underway.casting = null; // whether other plays could be paid for is no question to the pilot
        List<Way> ways;
        try {
            ways = ask.guarded("what a cost leaves", () -> new Payment(due, sa, effect).ways());
        } finally {
            ask.underway.casting = casting;
        }
        if (ways == null || ways.isEmpty()) {
            return List.of();
        }
        if (ways.size() > 1) {
            Way chosen = choose(ways, due, sa);
            return chosen == null ? List.of() : chosen.kept;
        }
        ask.seat.did(ways.get(0).kept.isEmpty() ? "paid: as Forge's payer does, and no other way leaves something else to play"
                : "paid: with other permanents than Forge's payer would tap, which leaves more to play");
        return ways.get(0).kept;
    }

    private Way choose(List<Way> ways, ManaCostBeingPaid due, SpellAbility sa) {
        Set<SpellAbility> inAll = new HashSet<>(ways.get(0).leaves);
        ways.forEach(way -> inAll.retainAll(way.leaves));
        Frame f = new Frame();
        for (Way way : ways) {
            String leaves = way.leaves.stream().filter(p -> !inAll.contains(p)).map(this::says).distinct().collect(Collectors.joining("; "));
            f.option("Tap " + names(way.tapped) + ": you could still " + leaves);
            f.meaning(leaves);
        }
        return ask.guarded("choose_payment", () -> ask.pickOne("choose_payment", f.ask(Labels.sourceName(sa), "What to tap for " + Prices.symbols(due),
                "Each way leaves you able to play something the others don't (what all of them leave is not listed).", 1, 1), ways));
    }

    private String says(SpellAbility play) {
        JsonObject o = ask.playLabels.option(new Frame(), play);
        String said = StateSerializer.clip(o.get("label").getAsString(), 90);
        return said.substring(0, 1).toLowerCase() + said.substring(1);
    }

    private String names(Collection<Card> cards) {
        Map<String, Integer> names = new LinkedHashMap<>();
        cards.forEach(c -> names.merge(ask.labels.card(c), 1, Integer::sum));
        return names.isEmpty() ? "nothing" : names.entrySet().stream().map(e -> e.getKey() + (e.getValue() > 1 ? " x" + e.getValue() : "")).collect(Collectors.joining(", "));
    }

    /** One cost as it is paid, and what there is to pay it with. */
    private final class Payment {
        private final ManaCostBeingPaid due;
        private final SpellAbility sa;
        private final boolean effect;
        private final CardCollection sources = new CardCollection();
        private List<SpellAbility> others;

        Payment(ManaCostBeingPaid due, SpellAbility sa, boolean effect) {
            this.due = due;
            this.sa = sa;
            this.effect = effect;
            player.getCardsIn(ZoneType.Battlefield).stream().filter(c -> !c.isTapped() && !c.getManaAbilities().isEmpty()).forEach(sources::add);
        }

        /** The ways to pay of which none leaves all that another does; the payer's own first, if it is one of them. */
        List<Way> ways() {
            Way usual = keeping(Set.of());
            if (usual == null || usual.tapped.isEmpty() || usual.tapped.containsAll(sources)) {
                return List.of();
            }
            others = plays.besides(sa).stream().filter(payable::now).limit(MOST_PLAYS).toList();
            List<Way> ways = new ArrayList<>();
            add(ways, leaving(usual));
            for (SpellAbility lost : others) {
                if (ways.stream().noneMatch(way -> way.leaves.contains(lost))) {
                    for (Set<Card> keep : neededFor(lost)) {
                        add(ways, leaving(keeping(keep)));
                    }
                }
            }
            for (int i = 0; i < ways.size() && ways.size() > 1; i++) { // what two of them keep, together
                for (int j = 0; j < i; j++) {
                    Set<Card> both = new LinkedHashSet<>(ways.get(i).kept);
                    both.addAll(ways.get(j).kept);
                    if (add(ways, leaving(keeping(both)))) {
                        i = 0;
                        break;
                    }
                }
            }
            return ways.size() > MOST_WAYS ? ways.subList(0, MOST_WAYS) : ways;
        }

        /** Whether it leaves something that none of the others does; those that leave less than it are dropped. */
        private boolean add(List<Way> ways, Way way) {
            if (way == null || ways.stream().anyMatch(other -> other.leaves.containsAll(way.leaves))) {
                return false;
            }
            ways.removeIf(other -> way.leaves.containsAll(other.leaves));
            ways.add(way);
            return true;
        }

        private Set<Card> tappedFor(ManaCostBeingPaid cost, SpellAbility play, boolean effect, Collection<Card> kept) {
            CardCollectionView tapped = without(kept, () -> ComputerUtilMana.getManaSourcesToPayCost(new ManaCostBeingPaid(cost), play, player, effect));
            return tapped == null ? null : new LinkedHashSet<>(tapped);
        }

        private Way keeping(Set<Card> kept) {
            Set<Card> tapped = tappedFor(due, sa, effect, kept);
            return tapped == null ? null : new Way(kept, tapped, Set.of());
        }

        private Way leaving(Way way) {
            if (way == null) {
                return null;
            }
            List<Mana> spent = floatingSpent();
            ManaPool pool = player.getManaPool();
            spent.forEach(pool::removeManaNoEvent);
            try {
                return new Way(way.kept, way.tapped, without(way.tapped, () -> others.stream().filter(payable::now).collect(Collectors.toCollection(LinkedHashSet::new))));
            } finally {
                spent.forEach(pool::addManaNoEvent);
            }
        }

        /** Of the floating mana, about what goes to this cost: all of it, or as much as the cost takes. */
        private List<Mana> floatingSpent() {
            List<Mana> floats = new ArrayList<>();
            player.getManaPool().forEach(floats::add);
            return floats.subList(0, Math.min(floats.size(), due.getConvertedManaCost()));
        }

        /** What to keep so that another play stays possible: what it would be paid with, with or without regard to this cost. */
        private List<Set<Card>> neededFor(SpellAbility play) {
            List<Set<Card>> keep = new ArrayList<>();
            ManaCostBeingPaid price = Prices.due(play, player);
            Set<Card> first = price.isPaid() ? new LinkedHashSet<>() : tappedFor(price, play, false, Set.of());
            if (first == null) {
                return keep;
            }
            Set<Card> itself = play.getPayCosts().hasTapCost() ? Set.of(play.getHostCard()) : Set.of();
            first.addAll(itself);
            keep.add(first);
            ManaCostBeingPaid both = new ManaCostBeingPaid(due);
            both.addManaCost(price.toManaCost());
            Set<Card> forBoth = tappedFor(both, sa, effect, itself);
            if (forBoth != null) {
                Set<Card> rest = new LinkedHashSet<>(sources);
                rest.removeAll(forBoth);
                Set<Card> second = price.isPaid() ? null : tappedFor(price, play, false, rest);
                if (second != null) {
                    second.addAll(itself);
                    keep.add(second);
                }
                Set<Card> forThis = tappedFor(due, sa, effect, rest);
                if (forThis != null) {
                    Set<Card> third = new LinkedHashSet<>(sources);
                    third.removeAll(forThis);
                    keep.add(third);
                }
            }
            return keep;
        }
    }
}
