package fcsim.forge;

import com.google.common.eventbus.Subscribe;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import forge.game.Game;
import forge.game.GameEndReason;
import forge.game.GameOutcome;
import forge.game.GameStage;
import forge.game.card.Card;
import forge.game.card.CardCollectionView;
import forge.game.card.CardView;
import forge.game.event.GameEventCardChangeZone;
import forge.game.event.GameEventGameOutcome;
import forge.game.event.GameEventPlayerLivesChanged;
import forge.game.event.GameEventPlayerPriority;
import forge.game.event.GameEventSpellAbilityCast;
import forge.game.event.GameEventSpellResolved;
import forge.game.event.GameEventTurnBegan;
import forge.game.event.GameEventTurnPhase;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

/**
 * Listens to Forge EventBus events during a match to record per-seat stats, card telemetry,
 * full finish/elimination order, draw-turn attribution data, and enforce an optional max-rounds cap cleanly.
 */
public final class GameTracker {
    private final Game game;
    private final int maxRounds;
    private CrnShuffler crnShuffler;
    private int currentRound = 0;
    private int totalTurns = 0;
    private int elimBatchSeq = 0;
    private boolean openingHandsRecorded = false;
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
        /** Turns that were not extra turns: the rounds this seat has been in. */
        public int normalTurns = 0;
        public int spellsCast = 0;
        public int commanderCasts = 0;
        public int landsPlayed = 0;
        public int damageTaken = 0;
        public int lifeGained = 0;
        public int eliminatedRound = 0;
        public int eliminatedTurn = 0;
        public int eliminatedOrder = 0;
        public final List<String> openingHand = new ArrayList<>();
        public final Set<String> cardsSeen = new LinkedHashSet<>();
        public final Set<String> cardsPlayed = new LinkedHashSet<>();
        public final Map<String, Integer> cardFirstSeenRound = new LinkedHashMap<>();
        /** Each card of this seat's deck that left its library or that someone looked at in it, with the seat's own turn
         *  count then (0: before play, mulliganed hands too). Unlike {@link #cardsSeen} it holds the cards a scry, dig or
         *  mulligan showed and put back. */
        public final Map<String, Integer> cardTouched = new LinkedHashMap<>();
        /** The seat's own turn count when its library was first searched for any card, and for lands only; -1 for never. */
        public int librarySearched = -1;
        public int librarySearchedLand = -1;
        public final Map<String, Integer> castCounts = new LinkedHashMap<>();
        /** One row per turn of this seat: its hand as the turn began, and its hand and board at its first beginning of combat. */
        public final List<JsonObject> turnsLog = new ArrayList<>();

        SeatStats(String name) {
            this.name = name;
        }
    }

    /** Each game's tracker, so the state can say what round it is. */
    private static final Map<Game, GameTracker> BY_GAME = java.util.Collections.synchronizedMap(new java.util.WeakHashMap<>());

    /** The game's round as its tracker counts it (extra turns not counted), or 0 if it has none. */
    static int roundOf(Game game) {
        GameTracker t = BY_GAME.get(game);
        return t != null ? t.currentRound : 0;
    }

    /** Says the round of a game that begins in the middle of one (BridgePuzzle); nothing else about it is tracked. */
    static void beginAt(Game game, int round) {
        new GameTracker(game, 0).currentRound = round;
    }

    /** Lets go of a game that is over. A tracker holds its game, so the map's weak keys alone never free one: a worker that
     *  plays thousands of positions filled its heap with them. */
    static void forget(Game game) {
        BY_GAME.remove(game);
    }

    public GameTracker(Game game, int maxRounds) {
        this.game = game;
        this.maxRounds = maxRounds;
        BY_GAME.put(game, this);
        for (Player p : game.getRegisteredPlayers()) {
            bySeat.put(p.getName(), new SeatStats(p.getName()));
        }
    }

    void setCrnShuffler(CrnShuffler shuffler) {
        this.crnShuffler = shuffler;
    }

    /**
     * Create a tracker for a forked counterfactual game, inheriting the round/turn counters,
     * elimination history, and opening-hand telemetry accumulated before the fork.
     */
    public static GameTracker forkedFrom(Game copiedGame, int maxRounds, GameTracker prior) {
        GameTracker t = new GameTracker(copiedGame, maxRounds);
        if (prior == null) {
            return t;
        }
        t.currentRound = prior.currentRound;
        t.totalTurns = prior.totalTurns;
        t.elimBatchSeq = prior.elimBatchSeq;
        t.openingHandsRecorded = prior.openingHandsRecorded;
        for (Map.Entry<String, SeatStats> e : prior.bySeat.entrySet()) {
            SeatStats src = e.getValue();
            SeatStats dst = t.statsOf(e.getKey());
            dst.turns = src.turns;
            dst.normalTurns = src.normalTurns;
            dst.spellsCast = src.spellsCast;
            dst.commanderCasts = src.commanderCasts;
            dst.landsPlayed = src.landsPlayed;
            dst.damageTaken = src.damageTaken;
            dst.lifeGained = src.lifeGained;
            dst.eliminatedRound = src.eliminatedRound;
            dst.eliminatedTurn = src.eliminatedTurn;
            dst.eliminatedOrder = src.eliminatedOrder;
            dst.openingHand.addAll(src.openingHand);
            dst.cardsSeen.addAll(src.cardsSeen);
            dst.cardsPlayed.addAll(src.cardsPlayed);
            dst.cardFirstSeenRound.putAll(src.cardFirstSeenRound);
            dst.cardTouched.putAll(src.cardTouched);
            dst.librarySearched = src.librarySearched;
            dst.librarySearchedLand = src.librarySearchedLand;
            dst.castCounts.putAll(src.castCounts);
            for (JsonObject row : src.turnsLog) {
                dst.turnsLog.add(row.deepCopy());
            }
        }
        return t;
    }

    private SeatStats statsOf(String name) {
        return bySeat.computeIfAbsent(name, SeatStats::new);
    }

    private void recordOpeningHandsIfNeeded() {
        if (openingHandsRecorded) {
            return;
        }
        openingHandsRecorded = true;
        for (Player p : game.getRegisteredPlayers()) {
            SeatStats ps = statsOf(p.getName());
            for (Card c : p.getCardsIn(ZoneType.Hand)) {
                if (c.isToken()) continue;
                String cname = c.getName();
                ps.openingHand.add(cname);
                ps.cardsSeen.add(cname);
                ps.cardFirstSeenRound.putIfAbsent(cname, 0);
            }
        }
    }

    /** Record any newly eliminated players together as a single tie-preserving elimination batch. */
    private void recordEliminations() {
        List<SeatStats> newlyLost = null;
        for (Player p : game.getRegisteredPlayers()) {
            SeatStats ps = statsOf(p.getName());
            if (p.hasLost() && ps.eliminatedOrder == 0) {
                if (newlyLost == null) newlyLost = new ArrayList<>();
                newlyLost.add(ps);
            }
        }
        if (newlyLost != null) {
            elimBatchSeq++;
            int round = Math.max(1, currentRound);
            int turn = Math.max(1, totalTurns);
            for (SeatStats ps : newlyLost) {
                ps.eliminatedOrder = elimBatchSeq;
                ps.eliminatedRound = round;
                ps.eliminatedTurn = turn;
            }
        }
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
        recordEliminations();
        totalTurns++;
        if (totalTurns == 1) {
            recordOpeningHandsIfNeeded();
        }
        String owner = ev.turnOwner() != null ? ev.turnOwner().getName() : "";
        SeatStats st = statsOf(owner);
        st.turns++;
        // A round is a turn for each player: an extra turn is not one. Until 2026-12-19 a seat's extra turns counted as
        // rounds, so a game ended at the round cap on Gandalf's 16th turn when the others had had 11, and his win and
        // elimination rounds read late.
        Player active = playerNamed(owner);
        boolean extra = active != null && active.isExtraTurn();
        if (!extra) {
            st.normalTurns++;
        }
        if (st.normalTurns > currentRound) {
            currentRound = st.normalTurns;
        }
        if (active != null && st.turnsLog.size() < MAX_TURN_ROWS) {
            JsonObject row = new JsonObject();
            row.addProperty("turn", st.turns);
            row.addProperty("round", currentRound);
            if (extra) {
                row.addProperty("extra", true);
            }
            row.add("hand", names(active.getCardsIn(ZoneType.Hand), false));
            st.turnsLog.add(row);
        }
        recordEliminations();
        if (maxRounds > 0 && st.normalTurns > maxRounds && !game.isGameOver()) {
            hitTurnCap = true;
            game.setGameOver(GameEndReason.Draw);
        }
    }

    /** At the turn's first beginning of combat: what was in hand when combat triggers went on the stack, and what was on the board. */
    @Subscribe
    public void onTurnPhase(GameEventTurnPhase ev) {
        checkDeadline();
        recordEliminations();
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

    /** The seat's own turn count for the draw-turn records: 0 before play begins, at least 1 after. */
    private int ownTurn(SeatStats st) {
        return game.getAge() == GameStage.Play ? Math.max(1, st.turns) : 0;
    }

    /** Records what the spell or ability just put on the stack shows of each player's library. */
    private void recordLibraryLooks() {
        if (game.getAge() != GameStage.Play || game.getStack().isEmpty()) return;
        SpellAbility sa = game.getStack().peekAbility();
        if (sa == null) return;
        for (Player p : game.getPlayers()) {
            LibraryLook look = LibraryLook.of(sa, p);
            SeatStats st = statsOf(p.getName());
            if (look.search() && st.librarySearched < 0) st.librarySearched = ownTurn(st);
            if (look.landSearch() && st.librarySearchedLand < 0) st.librarySearchedLand = ownTurn(st);
            CardCollectionView library = p.getCardsIn(ZoneType.Library);
            for (int i = 0; i < Math.min(look.topDepth(), library.size()); i++) {
                st.cardTouched.putIfAbsent(library.get(i).getName(), ownTurn(st));
            }
        }
    }

    @Subscribe
    public void onSpellAbilityCast(GameEventSpellAbilityCast ev) {
        checkDeadline();
        recordLibraryLooks();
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
    public void onPlayerPriority(GameEventPlayerPriority ev) {
        checkDeadline();
        recordEliminations();
    }

    @Subscribe
    public void onSpellResolved(GameEventSpellResolved ev) {
        checkDeadline();
        recordEliminations();
    }

    @Subscribe
    public void onGameOutcome(GameEventGameOutcome ev) {
        recordEliminations();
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
        if (fromZone == ZoneType.Library) {
            st.cardTouched.putIfAbsent(card.getName(), ownTurn(st));
        }
        if (game.getAge() == GameStage.Play) {
            if (toZone == ZoneType.Hand || (toZone == ZoneType.Exile && fromZone == ZoneType.Library)) {
                st.cardsSeen.add(card.getName());
                // Record seat's own turn count (max(1, st.turns)) so AliveAt aligns with taking turn t
                st.cardFirstSeenRound.putIfAbsent(card.getName(), Math.max(1, st.turns));
            }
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

    /**
     * Compute 1st-to-last tie groups and average competition ranks across all seats.
     * Survivors come first (winner alone if there is a decisive winner, or all survivors tied on a draw/cap),
     * followed by eliminated players ordered by elimination batch descending (last eliminated = better finish).
     */
    public List<List<String>> computeFinishOrder() {
        recordEliminations();
        String winnerName = null;
        if (!hitTurnCap && !timedOut) {
            GameOutcome outcome = game.getOutcome();
            if (outcome != null && !outcome.isDraw() && outcome.getWinningLobbyPlayer() != null) {
                winnerName = outcome.getWinningLobbyPlayer().getName();
            }
        }
        List<String> winners = new ArrayList<>();
        List<String> otherSurvivors = new ArrayList<>();
        // Keyed by (-eliminatedOrder, -eliminatedTurn, -eliminatedRound) so later elimination comes first
        TreeMap<Integer, List<String>> elimGroups = new TreeMap<>(Comparator.reverseOrder());
        for (Player p : game.getRegisteredPlayers()) {
            String name = p.getName();
            SeatStats st = statsOf(name);
            if (winnerName != null && winnerName.equals(name)) {
                winners.add(name);
            } else if (!p.hasLost() && st.eliminatedOrder == 0) {
                otherSurvivors.add(name);
            } else {
                int order = st.eliminatedOrder > 0 ? st.eliminatedOrder : 1;
                elimGroups.computeIfAbsent(order, k -> new ArrayList<>()).add(name);
            }
        }
        List<List<String>> finishOrder = new ArrayList<>();
        if (!winners.isEmpty()) {
            finishOrder.add(winners);
        }
        if (!otherSurvivors.isEmpty()) {
            finishOrder.add(otherSurvivors);
        }
        finishOrder.addAll(elimGroups.values());
        return finishOrder;
    }

    public JsonObject toJson() {
        if (!openingHandsRecorded) {
            recordOpeningHandsIfNeeded();
        }
        List<List<String>> finishOrder = computeFinishOrder();
        Map<String, Double> finishRanks = new LinkedHashMap<>();
        int pos = 1;
        for (List<String> group : finishOrder) {
            double avgRank = pos + (group.size() - 1) / 2.0;
            for (String name : group) {
                finishRanks.put(name, avgRank);
            }
            pos += group.size();
        }
        JsonObject out = new JsonObject();
        out.addProperty("rounds", currentRound);
        out.addProperty("total_turns", totalTurns);
        out.addProperty("hit_turn_cap", hitTurnCap);
        out.addProperty("timed_out", timedOut);
        JsonArray finishArr = new JsonArray();
        for (List<String> group : finishOrder) {
            JsonArray gArr = new JsonArray();
            for (String name : group) gArr.add(name);
            finishArr.add(gArr);
        }
        out.add("finish_order", finishArr);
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
            so.addProperty("eliminated_turn", st.eliminatedTurn);
            so.addProperty("eliminated_order", st.eliminatedOrder);
            so.addProperty("finish_rank", finishRanks.getOrDefault(p.getName(), (double) game.getRegisteredPlayers().size()));
            so.addProperty("hand_at_end", p.getCardsIn(ZoneType.Hand).size());
            so.addProperty("permanents_at_end", p.getCardsIn(ZoneType.Battlefield).size());

            JsonArray opening = new JsonArray();
            for (String c : st.openingHand) opening.add(c);
            so.add("opening_hand", opening);

            JsonArray seen = new JsonArray();
            for (String c : st.cardsSeen) seen.add(c);
            so.add("cards_seen", seen);

            JsonObject firstSeen = new JsonObject();
            for (Map.Entry<String, Integer> e : st.cardFirstSeenRound.entrySet()) {
                firstSeen.addProperty(e.getKey(), e.getValue());
            }
            so.add("card_first_seen_round", firstSeen);

            JsonObject touched = new JsonObject();
            for (Map.Entry<String, Integer> e : st.cardTouched.entrySet()) {
                touched.addProperty(e.getKey(), e.getValue());
            }
            so.add("card_touched", touched);
            if (st.librarySearched >= 0) so.addProperty("library_searched", st.librarySearched);
            if (st.librarySearchedLand >= 0) so.addProperty("library_searched_land", st.librarySearchedLand);

            if (crnShuffler != null) {
                Map<String, Integer> initPos = crnShuffler.getInitialPositions(p.getName());
                if (!initPos.isEmpty()) {
                    JsonObject posObj = new JsonObject();
                    for (Map.Entry<String, Integer> e : initPos.entrySet()) {
                        posObj.addProperty(e.getKey(), e.getValue());
                    }
                    so.add("card_initial_pos", posObj);
                }
            }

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
