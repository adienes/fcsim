package fcsim.forge;

import com.google.common.eventbus.Subscribe;
import forge.game.Game;
import forge.game.card.Card;
import forge.game.event.GameEventGameStarted;
import forge.game.player.Player;
import forge.game.zone.PlayerZone;
import forge.game.zone.ZoneType;
import forge.item.PaperCard;
import forge.util.MyRandom;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Common-Random-Numbers (CRN) synchronizer for Forge Commander games.
 *
 * <p>On {@link GameEventGameStarted} (after zone prep and first-player selection, BEFORE opening
 * hands are drawn), this listener:
 * <ol>
 *   <li>Rebuilds each registered player's library cards in exact input slot order (preserving card IDs
 *       across paired 1-card-swap runs) and records {@code slot -> cardId}.</li>
 *   <li>Orders each seat {@code i}'s library by a key drawn from {@code (seed, i)} and the card itself (its name and
 *       which copy of that name it is), not from its slot index, and records each card's 0-based initial position.
 *       Two lists that share a card put it in the same order among the shared cards whatever their line order, so a
 *       swap, a land count change or a list sorted by name shifts no other card by more than one place (a shuffle
 *       by slot index sent every card after the change somewhere else). A swap that knows the card it replaces
 *       passes the original slots as {@code keySlots}, and the new card then takes the old one's exact place.</li>
 *   <li>Re-seeds the gameplay {@code MyRandom} stream with a fresh {@link CloneableRandom}.</li>
 * </ol>
 */
final class CrnShuffler {
    private static final long SEAT_SHUFFLE_SALT = 0x9E3779B97F4A7C15L;
    private static final long GAMEPLAY_RNG_SALT = 0xD1B54A32D192ED03L;

    private final Game game;
    private final long seed;
    private final List<List<PaperCard>> seatSlotCards;
    private final List<List<PaperCard>> keySlots;
    private final int[][] slotCardIds;
    private final Map<String, Map<String, Integer>> initialPositionsBySeat = new LinkedHashMap<>();
    private CloneableRandom playRng;
    private boolean applied = false;

    CrnShuffler(Game game, long seed, List<List<PaperCard>> seatSlotCards) {
        this(game, seed, seatSlotCards, seatSlotCards);
    }

    /** {@code keySlots} names the card whose library position each slot takes (the slots themselves, but for a swap). */
    CrnShuffler(Game game, long seed, List<List<PaperCard>> seatSlotCards, List<List<PaperCard>> keySlots) {
        this.game = game;
        this.seed = seed;
        this.seatSlotCards = seatSlotCards;
        this.keySlots = keySlots;
        this.slotCardIds = new int[seatSlotCards.size()][];
    }

    /** Each slot's ordering key: from the seat's stream and the card's identity (name, and which copy of it). */
    private static long[] slotKeys(long seatSeed, List<PaperCard> keyCards) {
        long[] keys = new long[keyCards.size()];
        Map<String, Integer> copies = new HashMap<>();
        for (int k = 0; k < keyCards.size(); k++) {
            String name = keyCards.get(k).getName();
            int copy = copies.merge(name, 1, Integer::sum);
            keys[k] = CloneableRandom.deriveSeed(seatSeed, ((long) name.hashCode() << 20) ^ copy);
        }
        return keys;
    }

    /** The active gameplay RNG installed right before opening hands are drawn (cloneable for counterfactual forks). */
    CloneableRandom getPlayRng() {
        return playRng;
    }

    /** Return the Forge Card ID assigned to input slot {@code slotIndex} of seat {@code seatIndex}, or -1 if unavailable. */
    int getSlotCardId(int seatIndex, int slotIndex) {
        if (seatIndex < 0 || seatIndex >= slotCardIds.length) return -1;
        int[] ids = slotCardIds[seatIndex];
        if (ids == null || slotIndex < 0 || slotIndex >= ids.length) return -1;
        return ids[slotIndex];
    }

    /** Earliest 0-based post-shuffle initial library position of each card name for the given seat name. */
    Map<String, Integer> getInitialPositions(String seatName) {
        return initialPositionsBySeat.getOrDefault(seatName, Collections.emptyMap());
    }

    @Subscribe
    public void onGameStarted(GameEventGameStarted ev) {
        if (applied) {
            return;
        }
        applied = true;
        List<Player> players = game.getRegisteredPlayers();
        for (int i = 0; i < players.size() && i < seatSlotCards.size(); i++) {
            Player player = players.get(i);
            List<PaperCard> slots = seatSlotCards.get(i);
            if (slots == null || slots.isEmpty()) {
                continue;
            }
            // Rebuild library cards in exact input slot order so slot k gets identical card ID and pre-shuffle index.
            List<Card> ordered = new ArrayList<>(slots.size());
            int[] ids = new int[slots.size()];
            for (int k = 0; k < slots.size(); k++) {
                Card c = Card.fromPaperCard(slots.get(k), player);
                c.setCollectible(true);
                ordered.add(c);
                ids[k] = c.getId();
            }
            slotCardIds[i] = ids;

            // Independent per-seat stream: swapping a card in seat 0 cannot perturb seats 1..3.
            long seatSeed = CloneableRandom.deriveSeed(seed, SEAT_SHUFFLE_SALT * (i + 1L));
            List<PaperCard> keyCards = i < keySlots.size() && keySlots.get(i).size() == slots.size() ? keySlots.get(i) : slots;
            long[] keys = slotKeys(seatSeed, keyCards);
            Integer[] bySlot = new Integer[slots.size()];
            for (int k = 0; k < bySlot.length; k++) {
                bySlot[k] = k;
            }
            Arrays.sort(bySlot, (a, b) -> keys[a] != keys[b] ? Long.compare(keys[a], keys[b]) : Integer.compare(a, b));
            List<Card> bySlotOrder = ordered;
            ordered = new ArrayList<>(bySlotOrder.size());
            for (Integer k : bySlot) {
                ordered.add(bySlotOrder.get(k));
            }
            PlayerZone library = player.getZone(ZoneType.Library);
            library.setCards(ordered);

            // Record each card's randomized post-shuffle initial library position (0 = top of deck).
            Map<String, Integer> posMap = new LinkedHashMap<>();
            for (int pos = 0; pos < ordered.size(); pos++) {
                posMap.putIfAbsent(ordered.get(pos).getName(), pos);
            }
            initialPositionsBySeat.put(player.getName(), posMap);
        }
        // Synchronize gameplay RNG after initial library shuffles so mulligans and play share an identical stream.
        playRng = new CloneableRandom(CloneableRandom.deriveSeed(seed, GAMEPLAY_RNG_SALT));
        MyRandom.setRandom(playRng);
    }
}
