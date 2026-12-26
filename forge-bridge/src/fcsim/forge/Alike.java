package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import forge.game.GameEntity;
import forge.game.card.Card;
import forge.game.combat.Combat;
import forge.game.keyword.KeywordInterface;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.function.Predicate;
import java.util.stream.Collectors;

/**
 * Which cards are interchangeable, and what tells apart those that only read the same.
 *
 * Cards that nothing tells apart are one option the pilot may choose up to its number of copies: a library search
 * shows each name once, and an opponent's twelve untapped Islands are one target option, not twelve. Nothing is left
 * out: until 2026-12-16 lists over 35 targets were cut, and a search of more than 25 cards kept one card of each name,
 * so a frame could ask for more cards than it offered.
 */
final class Alike {
    private Alike() {}

    /** What makes a card one of a kind among others to choose from; cards with the same key are interchangeable. */
    static String key(Card c) {
        ZoneType zone = c.getZone() != null ? c.getZone().getZoneType() : null;
        String owner = c.getOwner() != null ? String.valueOf(c.getOwner().getId()) : "";
        if (zone == ZoneType.Library || zone == ZoneType.Hand || zone == ZoneType.Graveyard
                || (zone == ZoneType.Exile && !c.isFaceDown())) {
            return c.getName() + "|" + owner + "|" + zone;
        }
        if (zone == ZoneType.Battlefield && !c.isFaceDown()) {
            return marks(c) + PositionKey.permanent(c);
        }
        return "#" + c.getId();
    }

    /**
     * What there is to say of a permanent beside its name: permanents with the same marks are interchangeable, and options
     * that would read alike are told apart by the marks they do not share. Until 2026-12-23 an attacker that was blocked and
     * one that was not were two copies of one target, and what the pilot aimed at them hit whichever came first.
     */
    private static List<String> marks(Card c) {
        List<String> out = new ArrayList<>();
        ZoneType zone = c.getZone() != null ? c.getZone().getZoneType() : null;
        if (zone != ZoneType.Battlefield) {
            out.add(c.getOwner() + "'s");
            return out;
        }
        out.add(c.getController() + "'s");
        if (c.getOwner() != c.getController()) out.add("owned by " + c.getOwner());
        if (c.isCommander()) out.add("commander");
        if (c.isToken()) out.add("token");
        if (c.isTapped()) out.add("tapped");
        if (c.isCreature() && c.isSick()) out.add("summoning sick");
        if (c.getDamage() > 0) out.add(c.getDamage() + " damage");
        if (c.hasCounters()) out.add(StateSerializer.countersOf(c));
        out.add(c.getType().toString());
        out.add(c.getColor().toString());
        for (KeywordInterface k : c.getKeywords()) {
            out.add(k.getOriginal());
        }
        Set<String> rules = new TreeSet<>(); // each once: "can't block" twice over is no more than once
        c.getHiddenExtrinsicKeywords().forEach(k -> rules.add(k.replace("CARDNAME ", "").replace("This card ", "").replaceAll("\\.$", "")));
        out.addAll(rules);
        StateSerializer.gained(c).forEach(t -> out.add("has: " + StateSerializer.clip(t, 60)));
        out.addAll(inCombat(c));
        if (c.getEntityAttachedTo() != null) {
            GameEntity on = c.getEntityAttachedTo();
            out.add("on " + on.getName() + (on instanceof Card host ? inCombat(host) : ""));
        }
        c.getAttachedCards().stream().map(Card::getName).sorted().forEach(a -> out.add("with " + a));
        // of two creatures alike, the one a spell on the stack is aimed at is another matter to aim at (2026-12-24)
        for (SpellAbilityStackInstance on : c.getGame().getStack()) {
            if (on.getSourceCard() == c && on.getSpellAbility().isActivatedAbility()) {
                out.add("its ability is on the stack"); // a Mutavault about to come alive read like the one beside it (2026-12-24)
            }
            for (SpellAbility sa = on.getSpellAbility(); sa != null; sa = sa.getSubAbility()) {
                if (sa.usesTargeting() && sa.getTargets() != null && sa.getTargets().contains(c)) {
                    out.add("targeted by " + on.getSourceCard().getName());
                }
            }
        }
        return out;
    }

    private static List<String> inCombat(Card c) {
        Combat combat = c.getGame().getCombat();
        if (combat == null) {
            return List.of();
        }
        if (combat.isAttacking(c)) {
            GameEntity at = combat.getDefenderByAttacker(c);
            String attacks = "attacking" + (at == null ? "" : " " + at.getName());
            if (c.getGame().getPhaseHandler().getPhase().isBefore(PhaseType.COMBAT_DECLARE_BLOCKERS)) {
                return List.of(attacks); // no blocks yet
            }
            return List.of(attacks, combat.isBlocked(c) ? "blocked" + named(" by ", combat.getBlockers(c)) : "unblocked");
        }
        return combat.isBlocking(c) ? List.of("blocking" + named(" ", combat.getAttackersBlockedBy(c))) : List.of();
    }

    private static String named(String before, Collection<Card> cards) {
        return cards.isEmpty() ? "" : before + cards.stream().map(Card::getName).sorted().collect(Collectors.joining(" and "));
    }

    /** What tells each of these apart from the others that read the same, or "" where nothing need be said or can be. */
    static List<String> apart(List<String> labels, List<?> items, List<String> texts) {
        Map<String, List<Integer>> alike = new LinkedHashMap<>();
        for (int i = 0; i < labels.size(); i++) {
            alike.computeIfAbsent(labels.get(i), k -> new ArrayList<>()).add(i);
        }
        List<String> out = new ArrayList<>(Collections.nCopies(labels.size(), ""));
        for (List<Integer> same : alike.values()) {
            if (same.size() < 2) {
                continue;
            }
            List<List<String>> marks = new ArrayList<>();
            for (int i : same) {
                marks.add(items.get(i) instanceof Card c ? marks(c) : List.of(Labels.untagged(texts.get(i)).replaceAll(" ?\\(\\d+\\)", "").trim()));
            }
            Map<List<String>, List<String>> kinds = new HashMap<>(); // the cards of the same marks, by what they are
            for (int n = 0; n < same.size(); n++) {
                List<String> own = new ArrayList<>(marks.get(n));
                own.removeIf(m -> marks.stream().allMatch(other -> other.contains(m)));
                String said = String.join(", ", own);
                if (!(items.get(same.get(n)) instanceof Card c)) {
                    out.set(same.get(n), said.isEmpty() ? "" : ": " + said);
                    continue;
                }
                List<String> kind = kinds.computeIfAbsent(marks.get(n), k -> new ArrayList<>());
                if (!kind.contains(key(c))) {
                    kind.add(key(c));
                }
                // two face-down creatures read the same and are not: until 2026-12-24 a search aimed at the first only
                String number = kind.size() > 1 ? " #" + (kind.indexOf(key(c)) + 1) : "";
                out.set(same.get(n), (said.isEmpty() ? "" : " [" + said + "]") + number);
            }
        }
        return out;
    }

    static void tellApart(JsonArray options, List<?> items) {
        List<String> labels = new ArrayList<>(), texts = new ArrayList<>();
        for (int i = 0; i < items.size(); i++) {
            JsonObject o = options.get(i).getAsJsonObject();
            labels.add(o.get("label").getAsString());
            texts.add(o.has("text") ? o.get("text").getAsString() : "");
        }
        List<String> apart = apart(labels, items, texts);
        for (int i = 0; i < items.size(); i++) {
            if (!apart.get(i).isEmpty()) {
                options.get(i).getAsJsonObject().addProperty("label", labels.get(i) + apart.get(i));
            }
        }
    }

    /** The objects in groups of interchangeable cards, in the order first met from this seat; anything else is a group of its own. */
    static <T> List<List<T>> groups(Collection<T> items, Player viewer) {
        Map<String, List<T>> groups = new LinkedHashMap<>();
        int n = 0;
        for (T item : fromHere(items, viewer)) {
            groups.computeIfAbsent(item instanceof Card c ? key(c) : "@" + n, k -> new ArrayList<>()).add(item);
            n++;
        }
        return new ArrayList<>(groups.values());
    }

    /** The same objects with the players, and the cards by who controls them, in turn order from this seat; the rest keep their places. */
    private static <T> List<T> fromHere(Collection<T> items, Player viewer) {
        List<Player> seats = StateSerializer.fromSeat(viewer.getGame(), viewer);
        List<T> out = new ArrayList<>(items);
        for (Class<?> kind : List.of(Player.class, Card.class)) {
            Iterator<T> next = out.stream().filter(kind::isInstance)
                    .sorted(Comparator.comparingInt((T o) -> seats.indexOf(o instanceof Card c ? c.getController() : o)))
                    .toList().iterator();
            out.replaceAll(o -> kind.isInstance(o) ? next.next() : o);
        }
        return out;
    }

    static <T> List<T> firsts(List<List<T>> groups) {
        List<T> out = new ArrayList<>();
        groups.forEach(g -> out.add(g.get(0)));
        return out;
    }

    /** The objects the pilot's choices name, each choice of a group taking its next copy. */
    static <T> List<T> expand(List<Integer> picked, List<List<T>> groups) {
        int[] used = new int[groups.size()];
        List<T> out = new ArrayList<>();
        for (int i : picked) {
            out.add(groups.get(i).get(used[i]++));
        }
        return out;
    }

    // ---- Boards of hundreds of creatures alike (Scute Swarm doubles with every land) ----------------------------------
    //
    // A combat of more than MAX_LISTED_CREATURES asks for creatures nothing tells apart in batches that act alike, at most
    // MAX_BATCHES of a kind, so that one can stay home while others attack. Until 2026-12-21 each was a choice of its own:
    // 1,828 attackers with 5,484 options, and blockers against them with 9,135, in a game that then ran out of memory.

    static final int MAX_LISTED_CREATURES = 40;
    private static final int MAX_BATCHES = 6;

    /** The creatures as the pilot is asked about them: each alone in a combat of ordinary size, else in batches alike. */
    static List<List<Card>> batches(Collection<Card> creatures, Predicate<Card> alone) {
        List<List<Card>> out = new ArrayList<>();
        if (creatures.size() <= MAX_LISTED_CREATURES) {
            creatures.forEach(c -> out.add(List.of(c)));
            return out;
        }
        for (List<Card> kind : kinds(creatures, alone)) {
            int n = Math.min(kind.size(), MAX_BATCHES);
            for (int b = 0; b < n; b++) {
                out.add(kind.subList(kind.size() * b / n, kind.size() * (b + 1) / n));
            }
        }
        return out;
    }

    static List<List<Card>> kinds(Collection<Card> creatures, Predicate<Card> alone) {
        Map<String, List<Card>> byKey = new LinkedHashMap<>();
        for (Card c : creatures) {
            byKey.computeIfAbsent(alone.test(c) ? "#" + c.getId() : combatKey(c), k -> new ArrayList<>()).add(c);
        }
        return new ArrayList<>(byKey.values());
    }

    /** What makes creatures alike in combat: as {@link #key}, but counters and keywords count for what they are. */
    private static String combatKey(Card c) {
        if (c.isFaceDown() || c.isAttachedToEntity() || c.hasCardAttachments() || c.getDamage() > 0) {
            return "#" + c.getId();
        }
        return c.getController().getId() + "|" + c.getName() + "|" + c.isTapped() + "|" + c.isToken() + "|" + c.isSick() + "|"
                + Labels.size(c) + Labels.keywords(c) + "|" + StateSerializer.countersOf(c);
    }
}
