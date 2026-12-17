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
import java.util.Collections;
import java.util.List;

/**
 * Common-Random-Numbers (CRN) synchronizer for Forge Commander games.
 *
 * <p>Forge's default {@code Match.preparePlayerZone} sorts each deck's {@code CardPool} alphabetically before
 * assigning card IDs and shuffling with the shared global {@code MyRandom}. Swapping a single card shifts
 * alphabetical slot indices (scrambling the entire library even under the same seed) and shifts card IDs.
 *
 * <p>On {@link GameEventGameStarted} (which fires after zone prep and first-player selection, BEFORE opening
 * hands are drawn), this listener:
 * <ol>
 *   <li>Rebuilds each player's library cards in their exact input slot order (so unchanged slots keep identical
 *       relative positions AND identical numeric card IDs across paired 1-card-swap runs).</li>
 *   <li>Shuffles each seat {@code i}'s library with an independent deterministic PRNG stream seeded solely from
 *       {@code (seed, i)} — completely isolating every opponent's shuffle and leaving all 98 unchanged cards at
 *       identical library positions when slot {@code k} is swapped.</li>
 *   <li>Re-seeds the gameplay {@code MyRandom} stream with a fresh {@link CloneableRandom} so mulligans and
 *       in-game RNG start from a synchronized, cloneable state.</li>
 * </ol>
 */
final class CrnShuffler {
    private static final long SEAT_SHUFFLE_SALT = 0x9E3779B97F4A7C15L;
    private static final long GAMEPLAY_RNG_SALT = 0xD1B54A32D192ED03L;

    private final Game game;
    private final long seed;
    private final List<List<PaperCard>> seatSlotCards;
    private CloneableRandom playRng;
    private boolean applied = false;

    CrnShuffler(Game game, long seed, List<List<PaperCard>> seatSlotCards) {
        this.game = game;
        this.seed = seed;
        this.seatSlotCards = seatSlotCards;
    }

    /** The active gameplay RNG installed right before opening hands are drawn (cloneable for counterfactual forks). */
    CloneableRandom getPlayRng() {
        return playRng;
    }

    @Subscribe
    public void onGameStarted(GameEventGameStarted ev) {
        if (applied) {
            return;
        }
        applied = true;
        List<Player> players = game.getPlayers();
        for (int i = 0; i < players.size() && i < seatSlotCards.size(); i++) {
            Player player = players.get(i);
            List<PaperCard> slots = seatSlotCards.get(i);
            if (slots == null || slots.isEmpty()) {
                continue;
            }
            // Rebuild library cards in exact input slot order so slot k gets identical card ID and pre-shuffle index.
            List<Card> ordered = new ArrayList<>(slots.size());
            for (PaperCard pc : slots) {
                Card c = Card.fromPaperCard(pc, player);
                c.setCollectible(true);
                ordered.add(c);
            }
            // Independent per-seat RNG stream: swapping a card in seat 0 cannot perturb seats 1..3.
            CloneableRandom seatRng = new CloneableRandom(
                    CloneableRandom.deriveSeed(seed, SEAT_SHUFFLE_SALT * (i + 1L)));
            Collections.shuffle(ordered, seatRng);
            PlayerZone library = player.getZone(ZoneType.Library);
            library.setCards(ordered);
        }
        // Synchronize gameplay RNG after initial library shuffles so mulligans and play share an identical stream.
        playRng = new CloneableRandom(CloneableRandom.deriveSeed(seed, GAMEPLAY_RNG_SALT));
        MyRandom.setRandom(playRng);
    }
}
