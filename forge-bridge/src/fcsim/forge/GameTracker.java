package fcsim.forge;

import com.google.common.eventbus.Subscribe;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import forge.game.Game;
import forge.game.GameEndReason;
import forge.game.card.Card;
import forge.game.card.CardView;
import forge.game.event.GameEventCardChangeZone;
import forge.game.event.GameEventPlayerLivesChanged;
import forge.game.event.GameEventSpellAbilityCast;
import forge.game.event.GameEventTurnBegan;
import forge.game.event.GameEventTurnPhase;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Listens to Forge EventBus events during a match to record per-seat stats, card telemetry,
 * and enforce an optional max-rounds cap cleanly.
 */
public final class GameTracker {
    private final Game game;
    private final int maxRounds;
    private int currentRound = 0;
    private int totalTurns = 0;
    private boolean hitTurnCap = false;
    /** Deadline on {@link #clockMs()}, 0 for none: the game ends as a draw at the next event after it. */
    private long deadlineMs = 0;
    /** Milliseconds that do not count against the deadline (time spent waiting for a pilot's answers). */
    private java.util.function.LongSupplier excludedMs = () -> 0;
    private boolean timedOut = false;

    private final Map<String, SeatStats> bySeat = new LinkedHashMap<>();
    private final List<JsonObject> timeline = new ArrayList<>();

    public static final class SeatStats {
        public final String name;
        public int turns = 0;
        public int spellsCast = 0;
        public int commanderCasts = 0;
        public int landsPlayed = 0;
        public int damageTaken = 0;
        public int lifeGained = 0;
        public int eliminatedRound = 0;
        public final Set<String> cardsSeen = new LinkedHashSet<>();
        public final Set<String> cardsPlayed = new LinkedHashSet<>();
        public final Map<String, Integer> castCounts = new LinkedHashMap<>();
        /** One row per turn of this seat: its hand as the turn began, and its hand and board at its first beginning of combat. */
        public final List<JsonObject> turnsLog = new ArrayList<>();

        SeatStats(String name) {
            this.name = name;
        }
    }

    public GameTracker(Game game, int maxRounds) {
        this.game = game;
        this.maxRounds = maxRounds;
        for (Player p : game.getRegisteredPlayers()) {
            bySeat.put(p.getName(), new SeatStats(p.getName()));
        }
    }

    private SeatStats statsOf(String name) {
        return bySeat.computeIfAbsent(name, SeatStats::new);
    }

    /**
     * The game's time limit (the pod's --timeout): Forge's own time, so the time in `excludedMs` (an LLM pilot
     * answering) is added to the deadline. Forge keeps GameRules.simTimeout but nothing in it reads it, so the bridge
     * enforces the limit here: at the next turn, step, or spell after the deadline the game ends as a draw, its win
     * condition "Timeout". A game stuck inside one decision (no events) is not stopped by this.
     */
    public void setDeadline(long deadlineMs, java.util.function.LongSupplier excludedMs) {
        this.deadlineMs = deadlineMs;
        this.excludedMs = excludedMs;
    }

    /**
     * The game's clock, in milliseconds from an arbitrary origin. It stops while the machine sleeps (System.nanoTime is
     * mach_absolute_time on macOS), unlike the wall clock: on the wall clock, a batch left running overnight ended
     * every game the machine slept through as a timed-out draw.
     */
    public static long clockMs() {
        return System.nanoTime() / 1_000_000;
    }

    private void checkDeadline() {
        if (deadlineMs > 0 && !timedOut && !game.isGameOver()
                && clockMs() > deadlineMs + excludedMs.getAsLong()) {
            timedOut = true;
            game.setGameOver(GameEndReason.Draw);
        }
    }

    public boolean isTimedOut() {
        return timedOut;
    }

    @Subscribe
    public void onTurnBegan(GameEventTurnBegan ev) {
        checkDeadline();
        totalTurns++;
        String owner = ev.turnOwner() != null ? ev.turnOwner().getName() : "";
        SeatStats st = statsOf(owner);
        st.turns++;
        if (st.turns > currentRound) {
            currentRound = st.turns;
        }
        Player active = playerNamed(owner);
        if (active != null && st.turnsLog.size() < MAX_TURN_ROWS) {
            JsonObject row = new JsonObject();
            row.addProperty("turn", st.turns);
            row.addProperty("round", currentRound);
            row.add("hand", names(active.getCardsIn(ZoneType.Hand), false));
            st.turnsLog.add(row);
        }
        // Track any newly eliminated players
        for (Player p : game.getRegisteredPlayers()) {
            SeatStats ps = statsOf(p.getName());
            if (p.hasLost() && ps.eliminatedRound == 0) {
                ps.eliminatedRound = Math.max(1, currentRound);
            }
        }
        if (maxRounds > 0 && st.turns > maxRounds && !game.isGameOver()) {
            hitTurnCap = true;
            game.setGameOver(GameEndReason.Draw);
        }
    }

    /** At the turn's first beginning of combat: what was in hand when combat triggers went on the stack, and what was on the board. */
    @Subscribe
    public void onTurnPhase(GameEventTurnPhase ev) {
        checkDeadline();
        if (ev.phase() != PhaseType.COMBAT_BEGIN || ev.playerTurn() == null) return;
        SeatStats st = statsOf(ev.playerTurn().getName());
        if (st.turnsLog.isEmpty()) return;
        JsonObject row = st.turnsLog.get(st.turnsLog.size() - 1);
        if (row.has("combat_hand")) return;
        Player active = playerNamed(ev.playerTurn().getName());
        if (active == null) return;
        row.add("combat_hand", names(active.getCardsIn(ZoneType.Hand), false));
        int lands = 0;
        List<Card> nonlands = new ArrayList<>();
        for (Card c : active.getCardsIn(ZoneType.Battlefield)) {
            if (c.isLand()) lands++;
            else nonlands.add(c);
        }
        row.addProperty("combat_lands", lands);
        row.add("combat_board", names(nonlands, true));
    }

    private static final int MAX_TURN_ROWS = 60;

    private Player playerNamed(String name) {
        for (Player p : game.getRegisteredPlayers()) {
            if (p.getName().equals(name)) return p;
        }
        return null;
    }

    /** Card names; tokens marked so a copy of a legendary card is not read as the card. */
    private static JsonArray names(Iterable<Card> cards, boolean markTokens) {
        JsonArray out = new JsonArray();
        for (Card c : cards) {
            out.add(markTokens && c.isToken() ? c.getName() + " (token)" : c.getName());
        }
        return out;
    }

    @Subscribe
    public void onSpellAbilityCast(GameEventSpellAbilityCast ev) {
        checkDeadline();
        if (ev.sa() == null || ev.sa().getHostCard() == null) return;
        CardView host = ev.sa().getHostCard();
        String controller = host.getController() != null ? host.getController().getName() : "";
        if (controller.isEmpty()) return;
        SeatStats st = statsOf(controller);
        String cardName = host.getName();
        if (ev.sa().isSpell()) {
            st.spellsCast++;
            st.cardsPlayed.add(cardName);
            st.castCounts.merge(cardName, 1, Integer::sum);
            if (host.isCommander()) {
                st.commanderCasts++;
            }
            if (timeline.size() < 400) {
                JsonObject row = new JsonObject();
                row.addProperty("round", currentRound);
                row.addProperty("turn", totalTurns);
                row.addProperty("seat", controller);
                row.addProperty("event", "cast");
                row.addProperty("card", cardName);
                timeline.add(row);
            }
        }
    }

    @Subscribe
    public void onCardChangeZone(GameEventCardChangeZone ev) {
        if (ev.card() == null || ev.to() == null) return;
        CardView card = ev.card();
        if (card.isToken()) return;
        String owner = card.getOwner() != null ? card.getOwner().getName() : "";
        if (owner.isEmpty()) return;
        SeatStats st = statsOf(owner);
        ZoneType toZone = ev.to().zoneType();
        ZoneType fromZone = ev.from() != null ? ev.from().zoneType() : null;
        if (toZone == ZoneType.Hand || (toZone == ZoneType.Exile && fromZone == ZoneType.Library)) {
            st.cardsSeen.add(card.getName());
        }
        if (toZone == ZoneType.Battlefield && (fromZone == ZoneType.Hand || fromZone == ZoneType.Command || fromZone == ZoneType.Exile)) {
            st.cardsPlayed.add(card.getName());
            if (card.getCurrentState() != null && card.getCurrentState().isLand()) {
                st.landsPlayed++;
            }
        }
    }

    @Subscribe
    public void onLifeChanged(GameEventPlayerLivesChanged ev) {
        if (ev.player() == null) return;
        SeatStats st = statsOf(ev.player().getName());
        int delta = ev.newLives() - ev.oldLives();
        if (delta < 0) st.damageTaken += -delta;
        else if (delta > 0) st.lifeGained += delta;
    }

    public int getCurrentRound() {
        return currentRound;
    }

    public int getTotalTurns() {
        return totalTurns;
    }

    public boolean isHitTurnCap() {
        return hitTurnCap;
    }

    public JsonObject toJson() {
        // Final elimination check
        for (Player p : game.getRegisteredPlayers()) {
            SeatStats ps = statsOf(p.getName());
            if (p.hasLost() && ps.eliminatedRound == 0) {
                ps.eliminatedRound = Math.max(1, currentRound);
            }
        }
        JsonObject out = new JsonObject();
        out.addProperty("rounds", currentRound);
        out.addProperty("total_turns", totalTurns);
        out.addProperty("hit_turn_cap", hitTurnCap);
        out.addProperty("timed_out", timedOut);
        JsonArray seats = new JsonArray();
        for (Player p : game.getRegisteredPlayers()) {
            SeatStats st = statsOf(p.getName());
            JsonObject so = new JsonObject();
            so.addProperty("name", p.getName());
            so.addProperty("life", p.getLife());
            so.addProperty("alive", !p.hasLost());
            so.addProperty("turns", st.turns);
            so.addProperty("spells_cast", st.spellsCast);
            so.addProperty("commander_casts", st.commanderCasts);
            so.addProperty("lands_played", st.landsPlayed);
            so.addProperty("damage_taken", st.damageTaken);
            so.addProperty("life_gained", st.lifeGained);
            so.addProperty("eliminated_round", st.eliminatedRound);
            so.addProperty("hand_at_end", p.getCardsIn(ZoneType.Hand).size());
            so.addProperty("permanents_at_end", p.getCardsIn(ZoneType.Battlefield).size());

            JsonArray seen = new JsonArray();
            for (String c : st.cardsSeen) seen.add(c);
            so.add("cards_seen", seen);

            JsonArray played = new JsonArray();
            for (String c : st.cardsPlayed) played.add(c);
            so.add("cards_played", played);

            JsonArray stuck = new JsonArray();
            for (forge.game.card.Card c : p.getCardsIn(ZoneType.Hand)) {
                if (!c.isLand()) stuck.add(c.getName());
            }
            so.add("nonlands_in_hand_at_end", stuck);
            JsonArray turnsLog = new JsonArray();
            for (JsonObject row : st.turnsLog) turnsLog.add(row);
            so.add("turns_log", turnsLog);
            seats.add(so);
        }
        out.add("seats", seats);
        JsonArray tl = new JsonArray();
        for (JsonObject row : timeline) tl.add(row);
        out.add("timeline", tl);
        return out;
    }
}
