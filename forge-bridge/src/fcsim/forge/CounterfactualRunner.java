package fcsim.forge;

import com.google.common.eventbus.Subscribe;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import forge.LobbyPlayer;
import forge.ai.AIOption;
import forge.ai.LobbyPlayerAi;
import forge.ai.PlayerControllerAi;
import forge.ai.simulation.GameCopier;
import forge.deck.Deck;
import forge.game.Game;
import forge.game.GameOutcome;
import forge.game.GameRules;
import forge.game.GameStage;
import forge.game.GameType;
import forge.game.Match;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.card.CardCollectionView;
import forge.game.card.CardFactory;
import forge.game.card.CardView;
import forge.game.event.GameEventCardChangeZone;
import forge.game.event.GameEventMulligan;
import forge.game.event.GameEventPlayerPriority;
import forge.game.event.GameEventScry;
import forge.game.event.GameEventSpellAbilityCast;
import forge.game.event.GameEventSurveil;
import forge.game.phase.PhaseHandler;
import forge.game.player.Player;
import forge.game.player.RegisteredPlayer;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityView;
import forge.game.zone.PlayerZone;
import forge.game.zone.ZoneType;
import forge.item.PaperCard;
import forge.util.MyRandom;

import java.lang.reflect.Field;
import java.util.ArrayList;
import java.util.Collections;
import java.util.EnumSet;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Multi-Slot Amortized Branch-at-Draw ("Ghost-Card Counterfactuals") runner via {@link GameCopier}.
 *
 * <p>Plays a single base Commander game while monitoring {@code K} candidate 1-card swaps
 * {@code (out -> in)} in {@code target_seat}'s deck:
 * <ul>
 *   <li>If watched card {@code A} is touched during opening hand or mulligans (before {@code GameStage.Play}),
 *       marks it as an {@code opening_hand}/{@code mulligan_hand} touch and replays the branch from turn 0
 *       with the identical seed and CRN slot-preserving shuffle ({@code B} in {@code A}'s exact slot).</li>
 *   <li>If watched card {@code A} is first touched during {@code GameStage.Play} (drawn, milled, exiled from
 *       library, scried/surveilled, or about to be seen by a library tutor/dig/draw spell on the stack), forks
 *       the exact {@link Game} state via {@link GameCopier} and clones the {@link CloneableRandom} RNG state at
 *       the next clean priority boundary (before any decision sees {@code A}), replaces {@code A} with {@code B}
 *       in the exact same zone/slot/card-ID of the copy, and plays ONLY the remaining suffix after the base game
 *       completes.</li>
 *   <li>If a watched card is never touched in the base game, no branch is needed (base and variant games are
 *       identical under CRN; {@code touched = false}, zero extra cost).</li>
 * </ul>
 */
final class CounterfactualRunner {
    private CounterfactualRunner() {}

    private static final class SwapSpec {
        final int index;
        final String id;
        final String outName;
        final String inName;
        final PaperCard outPaper;
        final PaperCard inPaper;
        final int slotIndex;
        final String invalidError;

        SwapSpec(int index, String id, String outName, String inName,
                 PaperCard outPaper, PaperCard inPaper, int slotIndex, String invalidError) {
            this.index = index;
            this.id = id;
            this.outName = outName;
            this.inName = inName;
            this.outPaper = outPaper;
            this.inPaper = inPaper;
            this.slotIndex = slotIndex;
            this.invalidError = invalidError;
        }
    }

    private enum ForkMode {
        GAME_COPIER,
        FROM_START,
        FROM_START_FALLBACK
    }

    private static final class PendingFork {
        final SwapSpec swap;
        final String reason;
        final ZoneType expectedZone;
        final int touchRound;
        final int touchTurn;

        PendingFork(SwapSpec swap, String reason, ZoneType expectedZone, int touchRound, int touchTurn) {
            this.swap = swap;
            this.reason = reason;
            this.expectedZone = expectedZone;
            this.touchRound = touchRound;
            this.touchTurn = touchTurn;
        }
    }

    private static final class SavedBranch {
        final SwapSpec swap;
        final ForkMode mode;
        final String touchReason;
        final int touchRound;
        final int touchTurn;
        final Game copy;
        final GameTracker tracker;
        final CloneableRandom rng;
        final String copyError;

        SavedBranch(SwapSpec swap, ForkMode mode, String touchReason, int touchRound, int touchTurn,
                    Game copy, GameTracker tracker, CloneableRandom rng, String copyError) {
            this.swap = swap;
            this.mode = mode;
            this.touchReason = touchReason;
            this.touchRound = touchRound;
            this.touchTurn = touchTurn;
            this.copy = copy;
            this.tracker = tracker;
            this.rng = rng;
            this.copyError = copyError;
        }
    }

    static JsonObject run(JsonObject cmd, BridgeProtocol protocol) {
        long t0 = GameTracker.clockMs();
        String gameId = cmd.has("game_id") ? cmd.get("game_id").getAsString() : "cf";
        long seed = cmd.has("seed") ? cmd.get("seed").getAsLong() : System.nanoTime();
        int maxRounds = cmd.has("max_rounds") ? cmd.get("max_rounds").getAsInt() : 15;
        int timeoutSec = cmd.has("timeout_seconds") ? cmd.get("timeout_seconds").getAsInt() : 600;
        int branchTimeoutSec = cmd.has("branch_timeout_seconds")
                ? cmd.get("branch_timeout_seconds").getAsInt()
                : Math.max(60, timeoutSec);
        boolean useSimAi = cmd.has("ai_simulation") && cmd.get("ai_simulation").getAsBoolean();
        int targetSeat = cmd.has("target_seat") ? cmd.get("target_seat").getAsInt() : 0;

        JsonArray seatsJson = cmd.getAsJsonArray("seats");
        if (seatsJson == null || targetSeat < 0 || targetSeat >= seatsJson.size()) {
            throw new IllegalArgumentException("Invalid target_seat: " + targetSeat);
        }
        SearchConfig baseSearchCfg = SearchConfig.fromJson(
                cmd.has("search") ? cmd.getAsJsonObject("search") : null, seed);

        // Parse seat specs and slot orders once
        List<String> seatNames = new ArrayList<>();
        List<String> seatModes = new ArrayList<>();
        List<List<PaperCard>> seatSlotCards = new ArrayList<>();
        List<JsonArray> seatCommanders = new ArrayList<>();
        for (int i = 0; i < seatsJson.size(); i++) {
            JsonObject s = seatsJson.get(i).getAsJsonObject();
            String name = s.get("name").getAsString();
            String mode = s.has("mode") ? s.get("mode").getAsString() : "ai";
            if ("llm".equalsIgnoreCase(mode)) {
                throw new IllegalArgumentException("run_counterfactual supports 'ai' and 'search' seats, not 'llm'");
            }
            seatNames.add(name);
            seatModes.add(mode);
            seatCommanders.add(s.getAsJsonArray("commanders"));
            List<PaperCard> slots = new ArrayList<>();
            BridgeMain.buildDeck(name, s.getAsJsonArray("commanders"), s.getAsJsonArray("main"), slots);
            seatSlotCards.add(slots);
        }
        String targetName = seatNames.get(targetSeat);
        List<PaperCard> targetSlots = seatSlotCards.get(targetSeat);

        // Validate all swaps cleanly (an invalid swap logs an error in its branch entry without crashing the base game)
        JsonArray swapsJson = cmd.has("swaps") ? cmd.getAsJsonArray("swaps") : new JsonArray();
        List<SwapSpec> allSwaps = new ArrayList<>();
        List<SwapSpec> validSwaps = new ArrayList<>();
        for (int i = 0; i < swapsJson.size(); i++) {
            JsonObject sw = swapsJson.get(i).getAsJsonObject();
            String swId = sw.has("id") ? sw.get("id").getAsString() : ("swap-" + i);
            String outName = sw.get("out").getAsString();
            String inName = sw.get("in").getAsString();
            PaperCard outPaper = BridgeMain.lookupCard(outName);
            PaperCard inPaper = BridgeMain.lookupCard(inName);
            String err = null;
            int slotIdx = -1;
            if (outPaper == null) {
                err = "out card not found in Forge DB: " + outName;
            } else if (inPaper == null) {
                err = "in card not found in Forge DB: " + inName;
            } else {
                for (int k = 0; k < targetSlots.size(); k++) {
                    PaperCard pc = targetSlots.get(k);
                    if (pc.getName().equalsIgnoreCase(outPaper.getName())
                            || pc.getDisplayName().equalsIgnoreCase(outName)) {
                        slotIdx = k;
                        break;
                    }
                }
                if (slotIdx < 0) {
                    err = "out card not found in target seat deck: " + outName;
                }
            }
            SwapSpec spec = new SwapSpec(i, swId, outName, inName, outPaper, inPaper, slotIdx, err);
            allSwaps.add(spec);
            if (err == null) {
                validSwaps.add(spec);
            }
        }

        // Run base game with WatchListener monitoring all valid swaps simultaneously
        MyRandom.setRandom(new CloneableRandom(seed));
        List<RegisteredPlayer> basePlayers = buildRegisteredPlayers(
                seatsJson, seatNames, seatModes, seatCommanders, seatSlotCards, useSimAi, baseSearchCfg);
        GameRules rules = new GameRules(GameType.Commander);
        rules.setGamesPerMatch(1);
        rules.setSimTimeout(timeoutSec);

        Match baseMatch = new Match(rules, basePlayers, gameId);
        Game baseGame = baseMatch.createGame();
        CrnShuffler crnShuffler = new CrnShuffler(baseGame, seed, seatSlotCards);
        baseGame.subscribeToEvents(crnShuffler);
        GameTracker baseTracker = new GameTracker(baseGame, maxRounds);
        if (timeoutSec > 0) {
            baseTracker.setDeadline(t0 + timeoutSec * 1000L, () -> 0L);
        }
        baseGame.subscribeToEvents(baseTracker);

        WatchListener watcher = new WatchListener(
                baseGame, targetName, validSwaps, crnShuffler, baseTracker, maxRounds);
        baseGame.subscribeToEvents(watcher);

        String baseError = null;
        try {
            baseMatch.startGame(baseGame);
        } catch (Throwable t) {
            t.printStackTrace(System.err);
            baseError = t.getClass().getSimpleName() + ": " + t.getMessage();
        }
        long baseElapsedMs = GameTracker.clockMs() - t0;

        // If any pending forks were queued right as the game ended (before another priority event),
        // record them as from-start fallback so we don't drop a touched swap.
        watcher.flushUnprocessedAsFromStart();

        JsonObject baseSummary = summarizeOutcome(baseGame, baseTracker, targetName, baseError, baseElapsedMs);

        // Now execute every triggered branch sequentially (base game is already finished!)
        Map<Integer, SavedBranch> branchByIndex = watcher.getBranchesBySwapIndex();
        JsonArray branchesArr = new JsonArray();
        for (SwapSpec spec : allSwaps) {
            JsonObject bo = new JsonObject();
            bo.addProperty("id", spec.id);
            bo.addProperty("out", spec.outName);
            bo.addProperty("in", spec.inName);
            if (spec.invalidError != null) {
                bo.addProperty("touched", false);
                bo.addProperty("error", spec.invalidError);
                branchesArr.add(bo);
                continue;
            }
            SavedBranch br = branchByIndex.get(spec.index);
            if (br == null) {
                bo.addProperty("touched", false);
                branchesArr.add(bo);
                continue;
            }
            bo.addProperty("touched", true);
            bo.addProperty("touch_round", br.touchRound);
            bo.addProperty("touch_turn", br.touchTurn);
            bo.addProperty("touch_reason", br.touchReason);
            bo.addProperty("fork_mode", br.mode.name().toLowerCase());
            if (br.copyError != null) {
                bo.addProperty("copy_error", br.copyError);
            }

            long bt0 = GameTracker.clockMs();
            JsonObject branchOutcome;
            if (br.mode == ForkMode.GAME_COPIER && br.copy != null) {
                branchOutcome = runCopiedBranch(
                        br, cmd, seed, seatModes, useSimAi, branchTimeoutSec, targetName, bt0);
            } else {
                branchOutcome = runFromStartBranch(
                        spec, seatsJson, seatNames, seatModes, seatCommanders, seatSlotCards,
                        targetSeat, targetName, seed, maxRounds, branchTimeoutSec, useSimAi, cmd, bt0);
            }
            for (Map.Entry<String, JsonElement> e : branchOutcome.entrySet()) {
                bo.add(e.getKey(), e.getValue());
            }
            branchesArr.add(bo);
        }

        long totalElapsedMs = GameTracker.clockMs() - t0;
        JsonObject res = new JsonObject();
        res.addProperty("kind", "counterfactual_result");
        res.addProperty("game_id", gameId);
        res.addProperty("seed", seed);
        res.addProperty("target_seat", targetSeat);
        res.addProperty("target_name", targetName);
        res.addProperty("elapsed_ms", totalElapsedMs);
        res.add("base", baseSummary);
        res.add("branches", branchesArr);
        return res;
    }

    private static List<RegisteredPlayer> buildRegisteredPlayers(
            JsonArray seatsJson,
            List<String> seatNames,
            List<String> seatModes,
            List<JsonArray> seatCommanders,
            List<List<PaperCard>> seatSlotCards,
            boolean useSimAi,
            SearchConfig searchCfg) {
        List<RegisteredPlayer> players = new ArrayList<>();
        Set<AIOption> aiOpts = useSimAi ? EnumSet.of(AIOption.USE_HYBRID_SIMULATION) : Collections.emptySet();
        for (int i = 0; i < seatNames.size(); i++) {
            String name = seatNames.get(i);
            Deck deck = deckFromSlots(name, seatCommanders.get(i), seatSlotCards.get(i));
            RegisteredPlayer rp = RegisteredPlayer.forCommander(deck);
            rp.setRandomFoil(false);
            LobbyPlayer lp;
            if ("search".equalsIgnoreCase(seatModes.get(i))) {
                lp = new SearchLobbyPlayer(name, i, searchCfg);
            } else {
                lp = new LobbyPlayerAi(name, aiOpts);
            }
            rp.setPlayer(lp);
            players.add(rp);
        }
        return players;
    }

    private static Deck deckFromSlots(String deckName, JsonArray commanders, List<PaperCard> slots) {
        Deck deck = new Deck(deckName);
        var cmdPool = deck.getOrCreate(forge.deck.DeckSection.Commander);
        var mainPool = deck.getMain();
        for (JsonElement el : commanders) {
            PaperCard pc = BridgeMain.lookupCard(el.getAsString());
            if (pc == null) {
                throw new IllegalArgumentException("Card not found in Forge DB (commander): " + el.getAsString());
            }
            cmdPool.add(pc, 1);
        }
        for (PaperCard pc : slots) {
            mainPool.add(pc, 1);
        }
        return deck;
    }

    private static JsonObject runFromStartBranch(
            SwapSpec spec,
            JsonArray seatsJson,
            List<String> seatNames,
            List<String> seatModes,
            List<JsonArray> seatCommanders,
            List<List<PaperCard>> origSlotCards,
            int targetSeat,
            String targetName,
            long seed,
            int maxRounds,
            int branchTimeoutSec,
            boolean useSimAi,
            JsonObject cmd,
            long bt0) {
        List<List<PaperCard>> modifiedSlots = new ArrayList<>(origSlotCards.size());
        for (int i = 0; i < origSlotCards.size(); i++) {
            List<PaperCard> copySlots = new ArrayList<>(origSlotCards.get(i));
            if (i == targetSeat) {
                copySlots.set(spec.slotIndex, spec.inPaper);
            }
            modifiedSlots.add(copySlots);
        }
        MyRandom.setRandom(new CloneableRandom(seed));
        SearchConfig searchCfg = SearchConfig.fromJson(
                cmd.has("search") ? cmd.getAsJsonObject("search") : null, seed);
        List<RegisteredPlayer> players = buildRegisteredPlayers(
                seatsJson, seatNames, seatModes, seatCommanders, modifiedSlots, useSimAi, searchCfg);
        GameRules rules = new GameRules(GameType.Commander);
        rules.setGamesPerMatch(1);
        rules.setSimTimeout(branchTimeoutSec);

        Match match = new Match(rules, players, "cf-branch-" + spec.id);
        Game game = match.createGame();
        CrnShuffler shuffler = new CrnShuffler(game, seed, modifiedSlots);
        game.subscribeToEvents(shuffler);
        GameTracker tracker = new GameTracker(game, maxRounds);
        if (branchTimeoutSec > 0) {
            tracker.setDeadline(bt0 + branchTimeoutSec * 1000L, () -> 0L);
        }
        game.subscribeToEvents(tracker);

        String err = null;
        try {
            match.startGame(game);
        } catch (Throwable t) {
            t.printStackTrace(System.err);
            err = t.getClass().getSimpleName() + ": " + t.getMessage();
        }
        long elapsed = GameTracker.clockMs() - bt0;
        return summarizeOutcome(game, tracker, targetName, err, elapsed);
    }

    private static JsonObject runCopiedBranch(
            SavedBranch br,
            JsonObject cmd,
            long seed,
            List<String> seatModes,
            boolean useSimAi,
            int branchTimeoutSec,
            String targetName,
            long bt0) {
        Game copy = br.copy;
        GameTracker tracker = br.tracker;
        String err = null;
        try {
            // Clear simulationCopy so SearchPlayerController searches normally in the branch suffix
            setSimulationCopy(copy, false);
            Set<AIOption> aiOpts = useSimAi ? EnumSet.of(AIOption.USE_HYBRID_SIMULATION) : Collections.emptySet();
            SearchConfig searchCfg = SearchConfig.fromJson(
                    cmd.has("search") ? cmd.getAsJsonObject("search") : null,
                    CloneableRandom.deriveSeed(seed, 0x517CC1B727220A95L ^ (br.swap.index + 1L)));

            List<Player> players = copy.getRegisteredPlayers();
            for (int i = 0; i < players.size() && i < seatModes.size(); i++) {
                Player p = players.get(i);
                if (!p.isInGame()) {
                    continue;
                }
                String mode = seatModes.get(i);
                if ("search".equalsIgnoreCase(mode)) {
                    SearchLobbyPlayer slp = new SearchLobbyPlayer(p.getName(), i, searchCfg);
                    p.dangerouslySetController(new SearchPlayerController(copy, p, slp, searchCfg, i));
                } else {
                    LobbyPlayerAi aiLp = new LobbyPlayerAi(p.getName(), aiOpts);
                    PlayerControllerAi ctrl = new PlayerControllerAi(copy, p, aiLp);
                    ctrl.getAi().setUseSimulation(useSimAi ? AIOption.USE_HYBRID_SIMULATION : null);
                    p.dangerouslySetController(ctrl);
                }
            }
            if (branchTimeoutSec > 0) {
                tracker.setDeadline(bt0 + branchTimeoutSec * 1000L, () -> 0L);
            }
            copy.subscribeToEvents(tracker);
            MyRandom.setRandom(br.rng);
            copy.getPhaseHandler().mainGameLoop();
        } catch (Throwable t) {
            t.printStackTrace(System.err);
            err = t.getClass().getSimpleName() + ": " + t.getMessage();
        }
        long elapsed = GameTracker.clockMs() - bt0;
        return summarizeOutcome(copy, tracker, targetName, err, elapsed);
    }

    private static JsonObject summarizeOutcome(
            Game game, GameTracker tracker, String targetName, String error, long elapsedMs) {
        GameOutcome outcome = game.getOutcome();
        String winner = null;
        String winCondition = "unfinished";
        boolean isDraw = true;
        if (tracker.isHitTurnCap()) {
            isDraw = true;
            winner = null;
            winCondition = "RoundCap";
        } else if (tracker.isTimedOut()) {
            isDraw = true;
            winner = null;
            winCondition = "Timeout";
        } else if (outcome != null) {
            isDraw = outcome.isDraw();
            if (!isDraw && outcome.getWinningLobbyPlayer() != null) {
                winner = outcome.getWinningLobbyPlayer().getName();
            }
            if (outcome.getWinCondition() != null) {
                winCondition = outcome.getWinCondition().name();
            }
        }

        List<List<String>> finishOrder = tracker.computeFinishOrder();
        int nPlayers = game.getRegisteredPlayers().size();
        double targetRank = nPlayers;
        int pos = 1;
        for (List<String> group : finishOrder) {
            double avgRank = pos + (group.size() - 1) / 2.0;
            for (String name : group) {
                if (name.equals(targetName)) {
                    targetRank = avgRank;
                }
            }
            pos += group.size();
        }
        double targetBorda = nPlayers > 1 ? (nPlayers - targetRank) / (nPlayers - 1.0) : 0.5;
        boolean targetWon = (!isDraw) && targetName.equals(winner);

        JsonObject out = new JsonObject();
        if (winner != null) {
            out.addProperty("winner", winner);
        }
        out.addProperty("is_draw", isDraw);
        out.addProperty("win_condition", winCondition);
        out.addProperty("rounds", tracker.getCurrentRound());
        out.addProperty("target_won", targetWon);
        out.addProperty("target_finish_rank", targetRank);
        out.addProperty("target_borda", Math.round(targetBorda * 1e6) / 1e6);
        out.addProperty("elapsed_ms", elapsedMs);
        if (error != null) {
            out.addProperty("error", error);
        }
        JsonArray fo = new JsonArray();
        for (List<String> g : finishOrder) {
            JsonArray ga = new JsonArray();
            for (String name : g) ga.add(name);
            fo.add(ga);
        }
        out.add("finish_order", fo);
        return out;
    }

    /** Monitors watched cards in the base game and takes GameCopier forks at clean priority boundaries. */
    private static final class WatchListener {
        private final Game game;
        private final String targetName;
        private final CrnShuffler crnShuffler;
        private final GameTracker baseTracker;
        private final int maxRounds;

        /** Card name (lowercase) -> swaps watching that card. */
        private final Map<String, List<SwapSpec>> watchedByName = new HashMap<>();
        private final List<SwapSpec> allWatched;
        private final Set<Integer> triggeredIndices = new HashSet<>();
        private final List<PendingFork> pendingForks = new ArrayList<>();
        private final Map<Integer, SavedBranch> savedBranches = new LinkedHashMap<>();
        private int targetMulligans = 0;

        WatchListener(Game game, String targetName, List<SwapSpec> swaps,
                      CrnShuffler crnShuffler, GameTracker baseTracker, int maxRounds) {
            this.game = game;
            this.targetName = targetName;
            this.crnShuffler = crnShuffler;
            this.baseTracker = baseTracker;
            this.maxRounds = maxRounds;
            this.allWatched = swaps;
            for (SwapSpec s : swaps) {
                watchedByName.computeIfAbsent(s.outPaper.getName().toLowerCase(), k -> new ArrayList<>()).add(s);
                String disp = s.outPaper.getDisplayName().toLowerCase();
                if (!disp.equals(s.outPaper.getName().toLowerCase())) {
                    watchedByName.computeIfAbsent(disp, k -> new ArrayList<>()).add(s);
                }
            }
        }

        Map<Integer, SavedBranch> getBranchesBySwapIndex() {
            return savedBranches;
        }

        private Player targetPlayer() {
            for (Player p : game.getRegisteredPlayers()) {
                if (p.getName().equals(targetName)) {
                    return p;
                }
            }
            return null;
        }

        @Subscribe
        public void onMulligan(GameEventMulligan ev) {
            if (ev.player() != null && targetName.equals(ev.player().getName())) {
                targetMulligans++;
            }
        }

        @Subscribe
        public void onCardChangeZone(GameEventCardChangeZone ev) {
            if (ev.card() == null || ev.to() == null) return;
            CardView cv = ev.card();
            if (cv.isToken() || cv.getOwner() == null || !targetName.equals(cv.getOwner().getName())) {
                return;
            }
            List<SwapSpec> matching = watchedByName.get(cv.getName().toLowerCase());
            if (matching == null) return;

            ZoneType toZone = ev.to().zoneType();
            ZoneType fromZone = ev.from() != null ? ev.from().zoneType() : null;

            // Pre-Play opening hand or mulligan hand touch -> replay cleanly from turn 0 with CRN slot swap
            if (game.getAge() != GameStage.Play) {
                if (toZone == ZoneType.Hand) {
                    String reason = targetMulligans > 0 ? "mulligan_hand" : "opening_hand";
                    for (SwapSpec sw : matching) {
                        if (triggeredIndices.add(sw.index)) {
                            savedBranches.put(sw.index, new SavedBranch(
                                    sw, ForkMode.FROM_START, reason, 0, 0, null, null, null, null));
                        }
                    }
                }
                return;
            }

            // Mid-game: card left targetPlayer's library
            if (fromZone == ZoneType.Library) {
                String reason = switch (toZone) {
                    case Hand -> "draw";
                    case Graveyard -> "mill";
                    case Exile -> "exile_from_library";
                    case Stack -> "cast_from_library";
                    case Battlefield -> "library_to_battlefield";
                    default -> "left_library";
                };
                int round = Math.max(1, baseTracker.getCurrentRound());
                int turn = Math.max(1, baseTracker.getTotalTurns());
                for (SwapSpec sw : matching) {
                    if (triggeredIndices.add(sw.index)) {
                        pendingForks.add(new PendingFork(sw, reason, toZone, round, turn));
                    }
                }
            }
        }

        @Subscribe
        public void onSpellAbilityCast(GameEventSpellAbilityCast ev) {
            if (game.getAge() != GameStage.Play || ev.sa() == null) return;
            Player target = targetPlayer();
            if (target == null || target.hasLost()) return;
            SpellAbilityView sav = ev.sa();
            if (sav.getHostCard() == null || sav.getHostCard().getController() == null) return;
            if (!targetName.equals(sav.getHostCard().getController().getName())) return;

            // Inspect the real SpellAbility on the top of stack (if present) for library tutors / scry / surveil / dig
            SpellAbility realSa = null;
            if (!game.getStack().isEmpty()) {
                realSa = game.getStack().peekAbility();
            }
            if (realSa == null) return;

            checkLibraryInspectingSa(realSa, target);
        }

        private void checkLibraryInspectingSa(SpellAbility rootSa, Player target) {
            CardCollectionView lib = target.getCardsIn(ZoneType.Library);
            if (lib.isEmpty()) return;

            boolean isTutor = false;
            boolean isLandOnlyTutor = false;
            int topInspectDepth = 0;
            String topReason = null;

            for (SpellAbility sa = rootSa; sa != null; sa = sa.getSubAbility()) {
                ApiType api = sa.getApi();
                if (api == null) continue;
                if ((api == ApiType.ChangeZone || api == ApiType.ChangeZoneAll)
                        && "Library".equalsIgnoreCase(sa.getParam("Origin"))) {
                    String changeType = sa.getParamOrDefault("ChangeType", "");
                    if (changeType.toLowerCase().contains("land")
                            && !changeType.toLowerCase().contains("nonland")
                            && !changeType.contains(",")) {
                        isLandOnlyTutor = true;
                    } else {
                        isTutor = true;
                    }
                } else if (api == ApiType.Scry) {
                    topInspectDepth = Math.max(topInspectDepth, parseDepth(sa.getParam("ScryNum"), 4));
                    topReason = "scry";
                } else if (api == ApiType.Surveil) {
                    topInspectDepth = Math.max(topInspectDepth, parseDepth(sa.getParam("Amount"), 4));
                    topReason = "surveil";
                } else if (api == ApiType.Dig) {
                    topInspectDepth = Math.max(topInspectDepth, parseDepth(sa.getParam("DigNum"), 7));
                    topReason = "dig";
                } else if (api == ApiType.Draw) {
                    // For multi-draw spells like Brainstorm/Ponder that also make choices while resolving,
                    // forking before resolution swaps A -> B cleanly in the library!
                    int nDraw = parseDepth(sa.getParam("NumCards"), 1);
                    if (nDraw >= 2 || rootSa.getSubAbility() != null) {
                        topInspectDepth = Math.max(topInspectDepth, nDraw);
                        topReason = "draw";
                    }
                }
            }

            int round = Math.max(1, baseTracker.getCurrentRound());
            int turn = Math.max(1, baseTracker.getTotalTurns());

            if (isTutor || isLandOnlyTutor) {
                Set<String> inLib = new HashSet<>();
                for (Card c : lib) inLib.add(c.getName().toLowerCase());
                for (SwapSpec sw : allWatched) {
                    if (triggeredIndices.contains(sw.index)) continue;
                    String key = sw.outPaper.getName().toLowerCase();
                    if (!inLib.contains(key)) continue;
                    if (!isTutor && isLandOnlyTutor) {
                        boolean landRelevant = sw.outPaper.getRules().getType().isLand()
                                || sw.inPaper.getRules().getType().isLand();
                        if (!landRelevant) continue;
                    }
                    if (triggeredIndices.add(sw.index)) {
                        pendingForks.add(new PendingFork(sw, "tutor", ZoneType.Library, round, turn));
                    }
                }
            }

            if (topInspectDepth > 0 && topReason != null) {
                int limit = Math.min(topInspectDepth, lib.size());
                Set<String> topNames = new HashSet<>();
                for (int i = 0; i < limit; i++) {
                    topNames.add(lib.get(i).getName().toLowerCase());
                }
                for (SwapSpec sw : allWatched) {
                    if (triggeredIndices.contains(sw.index)) continue;
                    if (topNames.contains(sw.outPaper.getName().toLowerCase())) {
                        if (triggeredIndices.add(sw.index)) {
                            pendingForks.add(new PendingFork(sw, topReason, ZoneType.Library, round, turn));
                        }
                    }
                }
            }
        }

        @Subscribe
        public void onScry(GameEventScry ev) {
            if (game.getAge() != GameStage.Play || ev.player() == null) return;
            if (!targetName.equals(ev.player().getName())) return;
            checkPostLibraryLook(ev.toTop(), ev.toBottom(), "scry");
        }

        @Subscribe
        public void onSurveil(GameEventSurveil ev) {
            if (game.getAge() != GameStage.Play || ev.player() == null) return;
            if (!targetName.equals(ev.player().getName())) return;
            checkPostLibraryLook(ev.toLibrary(), 0, "surveil");
        }

        /** Post-facto scry/surveil safety net (e.g. triggered scry): if A was just looked at, use FROM_START so B gets its own scry choice. */
        private void checkPostLibraryLook(int topCount, int bottomCount, String reason) {
            Player target = targetPlayer();
            if (target == null) return;
            CardCollectionView lib = target.getCardsIn(ZoneType.Library);
            if (lib.isEmpty()) return;
            Set<String> touchedNames = new HashSet<>();
            for (int i = 0; i < Math.min(topCount, lib.size()); i++) {
                touchedNames.add(lib.get(i).getName().toLowerCase());
            }
            for (int i = Math.max(0, lib.size() - bottomCount); i < lib.size(); i++) {
                touchedNames.add(lib.get(i).getName().toLowerCase());
            }
            int round = Math.max(1, baseTracker.getCurrentRound());
            int turn = Math.max(1, baseTracker.getTotalTurns());
            for (SwapSpec sw : allWatched) {
                if (!triggeredIndices.contains(sw.index)
                        && touchedNames.contains(sw.outPaper.getName().toLowerCase())) {
                    if (triggeredIndices.add(sw.index)) {
                        savedBranches.put(sw.index, new SavedBranch(
                                sw, ForkMode.FROM_START, reason, round, turn, null, null, null, null));
                    }
                }
            }
        }

        @Subscribe
        public void onPlayerPriority(GameEventPlayerPriority ev) {
            if (pendingForks.isEmpty() || game.isGameOver()) {
                return;
            }
            List<PendingFork> batch = new ArrayList<>(pendingForks);
            pendingForks.clear();
            Player target = targetPlayer();
            if (target == null) {
                return;
            }
            for (PendingFork pf : batch) {
                savedBranches.put(pf.swap.index, captureFork(pf, target));
            }
        }

        private SavedBranch captureFork(PendingFork pf, Player target) {
            // If card already entered Battlefield or Stack (e.g. Cascade / Polymorph), fall back cleanly to FROM_START
            if (pf.expectedZone == ZoneType.Battlefield || pf.expectedZone == ZoneType.Stack) {
                return new SavedBranch(
                        pf.swap, ForkMode.FROM_START_FALLBACK, pf.reason, pf.touchRound, pf.touchTurn,
                        null, null, null, "card entered " + pf.expectedZone + " before priority boundary");
            }
            try {
                GameCopier copier = new GameCopier(game).withStack(true);
                Game copy = copier.makeCopy();
                syncPhaseHandler(game, copy, copier);
                Player copiedTarget = copier.find(target);

                boolean swapped = replaceCardInCopy(copy, copiedTarget, pf.swap, pf.expectedZone);
                if (!swapped) {
                    copier.release();
                    return new SavedBranch(
                            pf.swap, ForkMode.FROM_START_FALLBACK, pf.reason, pf.touchRound, pf.touchTurn,
                            null, null, null, "watched card not found in replaceable zone " + pf.expectedZone);
                }

                // Refresh triggers and state-based effects after card replacement
                copy.getAction().checkStateEffects(true);
                copy.getTriggerHandler().resetActiveTriggers();

                CloneableRandom branchRng = crnShuffler.getPlayRng() != null
                        ? crnShuffler.getPlayRng().copy()
                        : new CloneableRandom(System.nanoTime());
                GameTracker branchTracker = GameTracker.forkedFrom(copy, maxRounds, baseTracker);
                copier.release();

                return new SavedBranch(
                        pf.swap, ForkMode.GAME_COPIER, pf.reason, pf.touchRound, pf.touchTurn,
                        copy, branchTracker, branchRng, null);
            } catch (Throwable t) {
                t.printStackTrace(System.err);
                return new SavedBranch(
                        pf.swap, ForkMode.FROM_START_FALLBACK, pf.reason, pf.touchRound, pf.touchTurn,
                        null, null, null, t.getClass().getSimpleName() + ": " + t.getMessage());
            }
        }

        private static boolean replaceCardInCopy(Game copy, Player owner, SwapSpec swap, ZoneType preferredZone) {
            ZoneType[] searchOrder = new ZoneType[]{
                    preferredZone, ZoneType.Hand, ZoneType.Library, ZoneType.Graveyard, ZoneType.Exile
            };
            Set<ZoneType> visited = new HashSet<>();
            String targetOutName = swap.outPaper.getName();
            for (ZoneType zt : searchOrder) {
                if (zt == null || !visited.add(zt)) continue;
                PlayerZone zone = owner.getZone(zt);
                List<Card> cards = new ArrayList<>(zone.getCards());
                for (int i = 0; i < cards.size(); i++) {
                    Card c = cards.get(i);
                    if (!c.isToken() && (c.getName().equalsIgnoreCase(targetOutName)
                            || (c.getPaperCard() != null && c.getPaperCard().getName().equalsIgnoreCase(targetOutName)))) {
                        Card replacement = CardFactory.getCard(swap.inPaper, owner, c.getId(), copy);
                        replacement.setCollectible(true);
                        replacement.setGameTimestamp(c.getGameTimestamp());
                        if (zt == ZoneType.Hand && c.getDrawnThisTurn()) {
                            replacement.setDrawnThisTurn(true);
                        }
                        if (zt == ZoneType.Exile && c.isFaceDown()) {
                            replacement.turnFaceDownNoUpdate();
                        }
                        cards.set(i, replacement);
                        zone.setCards(cards);
                        return true;
                    }
                }
            }
            return false;
        }

        void flushUnprocessedAsFromStart() {
            for (PendingFork pf : pendingForks) {
                savedBranches.putIfAbsent(pf.swap.index, new SavedBranch(
                        pf.swap, ForkMode.FROM_START_FALLBACK, pf.reason, pf.touchRound, pf.touchTurn,
                        null, null, null, "game ended before next priority boundary"));
            }
            pendingForks.clear();
        }

        private static int parseDepth(String raw, int fallback) {
            if (raw == null || raw.isBlank()) return fallback;
            try {
                return Math.max(1, Integer.parseInt(raw.trim()));
            } catch (NumberFormatException ignored) {
                return fallback;
            }
        }
    }

    /** Copy priority and per-turn counter fields from original PhaseHandler to copied PhaseHandler. */
    private static void syncPhaseHandler(Game origGame, Game copy, GameCopier copier) {
        PhaseHandler src = origGame.getPhaseHandler();
        PhaseHandler dst = copy.getPhaseHandler();
        try {
            Player origPri = src.getPriorityPlayer();
            if (origPri != null) {
                Player mappedPri = copier.find(origPri);
                setField(dst, "pPlayerPriority", mappedPri);
            }
            Player origFirstPri = (Player) getField(src, "pFirstPriority");
            if (origFirstPri != null) {
                setField(dst, "pFirstPriority", copier.find(origFirstPri));
            }
            Player origPrevTurn = src.getPreviousPlayerTurn();
            if (origPrevTurn != null) {
                setField(dst, "playerPreviousTurn", copier.find(origPrevTurn));
            }
            // At GameEventPlayerPriority, mainLoopStep is giving priority to pPlayerPriority
            setField(dst, "givePriorityToPlayer", Boolean.TRUE);
            setField(dst, "skipDamageSteps", getField(src, "skipDamageSteps"));
            setField(dst, "bRepeatCleanup", getField(src, "bRepeatCleanup"));
            setField(dst, "nUpkeepsThisTurn", getField(src, "nUpkeepsThisTurn"));
            setField(dst, "nUpkeepsThisGame", getField(src, "nUpkeepsThisGame"));
            setField(dst, "nCombatsThisTurn", getField(src, "nCombatsThisTurn"));
            setField(dst, "nMainsThisTurn", getField(src, "nMainsThisTurn"));
            setField(dst, "nEndOfTurnsThisTurn", getField(src, "nEndOfTurnsThisTurn"));
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("CounterfactualRunner: cannot sync PhaseHandler fields", e);
        }
    }

    private static void setSimulationCopy(Game game, boolean value) {
        try {
            Field f = Game.class.getDeclaredField("simulationCopy");
            f.setAccessible(true);
            f.setBoolean(game, value);
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("CounterfactualRunner: cannot set Game.simulationCopy", e);
        }
    }

    private static Object getField(Object target, String name) throws ReflectiveOperationException {
        Field f = target.getClass().getDeclaredField(name);
        f.setAccessible(true);
        return f.get(target);
    }

    private static void setField(Object target, String name, Object value) throws ReflectiveOperationException {
        Field f = target.getClass().getDeclaredField(name);
        f.setAccessible(true);
        f.set(target, value);
    }
}
