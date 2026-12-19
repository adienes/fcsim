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
import forge.game.event.GameEventGameStarted;
import forge.game.event.GameEventMulligan;
import forge.game.event.GameEventPlayerPriority;
import forge.game.event.GameEventScry;
import forge.game.event.GameEventSpellAbilityCast;
import forge.game.event.GameEventSurveil;
import forge.game.phase.PhaseHandler;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.player.RegisteredPlayer;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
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
import java.util.concurrent.atomic.AtomicLong;

/**
 * Multi-Slot Amortized Branch-at-Draw ("Ghost-Card Counterfactuals") runner via {@link GameCopier}.
 *
 * <p>Key statistical and engine invariants:
 * <ul>
 *   <li><b>Exact slot card-ID watching:</b> Each swap watches the exact {@code Card.getId()} assigned to
 *       its input slot {@code slotIndex} by {@link CrnShuffler}, so multi-copy cards (e.g. swapping 1 basic
 *       Mountain out of 30) trigger ONLY when that specific slot's card is touched.</li>
 *   <li><b>Matched control double-fork:</b> At every priority boundary where one or more {@code GAME_COPIER}
 *       variant forks are captured, a single shared control copy ({@code A -> A}, no replacement) is built
 *       through the exact same controller, search seed, and cloned RNG path, eliminating fork-artifact bias
 *       from {@code Y(variant) - Y(control)} and directly measuring {@code control_diverged_from_base}.</li>
 *   <li><b>Whitelist-only {@code GAME_COPIER} policy:</b> Mid-game copies are used only for clean non-combat
 *       turn draws or pre-resolution simple draw/scry/surveil/dig spells where no stack entry references the
 *       watched card; all other touches (opening/mulligan hands, multi-origin tutors, opponent library searches,
 *       combat draws, reveal/mill triggers) run cleanly as exact {@code FROM_START} CRN replays.</li>
 *   <li><b>RNG-neutral capture:</b> Capturing copies snapshots and restores the live {@link CloneableRandom}
 *       so the base game's RNG stream is bit-for-bit identical to a plain {@code run_game}.</li>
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
        int watchedCardId = -1;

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

    /** Shared matched control fork (A -> A) captured at a single priority boundary for all GAME_COPIER variants there. */
    private static final class ControlFork {
        final int forkPointId;
        final long forkSearchSeed;
        Game copy;
        GameTracker tracker;
        CloneableRandom rng;
        JsonObject outcome; // cached once run

        ControlFork(int forkPointId, long forkSearchSeed, Game copy, GameTracker tracker, CloneableRandom rng) {
            this.forkPointId = forkPointId;
            this.forkSearchSeed = forkSearchSeed;
            this.copy = copy;
            this.tracker = tracker;
            this.rng = rng;
        }
    }

    private static final class SavedBranch {
        final SwapSpec swap;
        final ForkMode mode;
        final String touchReason;
        final int touchRound;
        final int touchTurn;
        final long forkSearchSeed;
        final ControlFork control;
        Game copy;
        GameTracker tracker;
        CloneableRandom rng;
        final String copyError;

        SavedBranch(SwapSpec swap, ForkMode mode, String touchReason, int touchRound, int touchTurn,
                    long forkSearchSeed, ControlFork control, Game copy, GameTracker tracker,
                    CloneableRandom rng, String copyError) {
            this.swap = swap;
            this.mode = mode;
            this.touchReason = touchReason;
            this.touchRound = touchRound;
            this.touchTurn = touchTurn;
            this.forkSearchSeed = forkSearchSeed;
            this.control = control;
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

        // Validate all swaps cleanly (an invalid swap records an error without crashing the base game or siblings)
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

        // Run base game with WatchListener monitoring all valid swaps simultaneously by exact slot Card ID
        MyRandom.setRandom(new CloneableRandom(seed));
        List<RegisteredPlayer> basePlayers = buildRegisteredPlayers(
                seatNames, seatModes, seatCommanders, seatSlotCards, useSimAi, baseSearchCfg);
        GameRules rules = new GameRules(GameType.Commander);
        rules.setGamesPerMatch(1);
        rules.setSimTimeout(timeoutSec);

        Match baseMatch = new Match(rules, basePlayers, gameId);
        Game baseGame = baseMatch.createGame();
        CrnShuffler crnShuffler = new CrnShuffler(baseGame, seed, seatSlotCards);
        baseGame.subscribeToEvents(crnShuffler);
        GameTracker baseTracker = new GameTracker(baseGame, maxRounds);
        baseTracker.setCrnShuffler(crnShuffler);
        AtomicLong excludedCaptureMs = new AtomicLong(0L);
        if (timeoutSec > 0) {
            baseTracker.setDeadline(t0 + timeoutSec * 1000L, excludedCaptureMs::get);
        }
        baseGame.subscribeToEvents(baseTracker);

        WatchListener watcher = new WatchListener(
                baseGame, targetSeat, targetName, validSwaps, crnShuffler, baseTracker,
                maxRounds, seed, excludedCaptureMs);
        baseGame.subscribeToEvents(watcher);

        String baseError = null;
        try {
            baseMatch.startGame(baseGame);
        } catch (Throwable t) {
            t.printStackTrace(System.err);
            baseError = t.getClass().getSimpleName() + ": " + t.getMessage();
        }
        long baseElapsedMs = GameTracker.clockMs() - t0;

        watcher.flushUnprocessedAsFromStart();
        JsonObject baseSummary = summarizeOutcome(baseGame, baseTracker, targetName, baseError, baseElapsedMs);

        // Execute every triggered branch sequentially, sharing each ControlFork across swaps at that fork point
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
                // Run the shared matched control fork (A -> A) once per distinct fork point
                ControlFork ctrl = br.control;
                if (ctrl != null && ctrl.outcome == null) {
                    long ct0 = GameTracker.clockMs();
                    ctrl.outcome = runCopiedGame(
                            ctrl.copy, ctrl.tracker, ctrl.rng, cmd, ctrl.forkSearchSeed,
                            seatModes, useSimAi, branchTimeoutSec, targetName, ct0);
                    // Release memory immediately
                    ctrl.copy = null;
                    ctrl.tracker = null;
                    ctrl.rng = null;
                }
                branchOutcome = runCopiedGame(
                        br.copy, br.tracker, br.rng, cmd, br.forkSearchSeed,
                        seatModes, useSimAi, branchTimeoutSec, targetName, bt0);
                // Release memory immediately
                br.copy = null;
                br.tracker = null;
                br.rng = null;

                if (ctrl != null && ctrl.outcome != null) {
                    JsonObject co = ctrl.outcome;
                    if (co.has("winner")) {
                        bo.addProperty("control_winner", co.get("winner").getAsString());
                    }
                    bo.addProperty("control_is_draw", co.get("is_draw").getAsBoolean());
                    bo.addProperty("control_win_condition", co.get("win_condition").getAsString());
                    bo.addProperty("control_rounds", co.get("rounds").getAsInt());
                    bo.addProperty("control_target_won", co.get("target_won").getAsBoolean());
                    bo.addProperty("control_target_finish_rank", co.get("target_finish_rank").getAsDouble());
                    bo.addProperty("control_target_borda", co.get("target_borda").getAsDouble());
                    bo.add("control_finish_order", co.get("finish_order").deepCopy());
                    if (co.has("error")) {
                        bo.addProperty("control_error", co.get("error").getAsString());
                    }
                    boolean diverged = !outcomesEqual(co, baseSummary);
                    bo.addProperty("control_diverged_from_base", diverged);
                }
            } else {
                branchOutcome = runFromStartBranch(
                        spec, seatNames, seatModes, seatCommanders, seatSlotCards,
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

    private static boolean outcomesEqual(JsonObject a, JsonObject b) {
        String wa = a.has("winner") ? a.get("winner").getAsString() : "";
        String wb = b.has("winner") ? b.get("winner").getAsString() : "";
        return wa.equals(wb)
                && a.get("is_draw").getAsBoolean() == b.get("is_draw").getAsBoolean()
                && a.get("rounds").getAsInt() == b.get("rounds").getAsInt()
                && a.get("finish_order").equals(b.get("finish_order"));
    }

    private static List<RegisteredPlayer> buildRegisteredPlayers(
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
                seatNames, seatModes, seatCommanders, modifiedSlots, useSimAi, searchCfg);
        GameRules rules = new GameRules(GameType.Commander);
        rules.setGamesPerMatch(1);
        rules.setSimTimeout(branchTimeoutSec);

        Match match = new Match(rules, players, "cf-branch-" + spec.id);
        Game game = match.createGame();
        CrnShuffler shuffler = new CrnShuffler(game, seed, modifiedSlots);
        game.subscribeToEvents(shuffler);
        GameTracker tracker = new GameTracker(game, maxRounds);
        tracker.setCrnShuffler(shuffler);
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

    private static JsonObject runCopiedGame(
            Game copy,
            GameTracker tracker,
            CloneableRandom rng,
            JsonObject cmd,
            long forkSearchSeed,
            List<String> seatModes,
            boolean useSimAi,
            int branchTimeoutSec,
            String targetName,
            long bt0) {
        String err = null;
        try {
            // Clear simulationCopy so SearchPlayerController searches normally in the branch suffix
            setSimulationCopy(copy, false);
            Set<AIOption> aiOpts = useSimAi ? EnumSet.of(AIOption.USE_HYBRID_SIMULATION) : Collections.emptySet();
            SearchConfig searchCfg = SearchConfig.fromJson(
                    cmd.has("search") ? cmd.getAsJsonObject("search") : null, forkSearchSeed);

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
            MyRandom.setRandom(rng);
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

    /** Monitors watched slot card IDs in the base game and captures RNG-neutral forks + matched controls. */
    private static final class WatchListener {
        private final Game game;
        private final int targetSeat;
        private final String targetName;
        private final CrnShuffler crnShuffler;
        private final GameTracker baseTracker;
        private final int maxRounds;
        private final long baseSeed;
        private final AtomicLong excludedCaptureMs;

        private final List<SwapSpec> allWatched;
        /** Exact Forge Card ID -> swaps watching that specific deck slot. */
        private final Map<Integer, List<SwapSpec>> watchedByCardId = new HashMap<>();
        private final Set<Integer> triggeredIndices = new HashSet<>();
        private final List<PendingFork> pendingForks = new ArrayList<>();
        private final Map<Integer, SavedBranch> savedBranches = new LinkedHashMap<>();
        private int targetMulligans = 0;
        private int forkPointSeq = 0;

        WatchListener(Game game, int targetSeat, String targetName, List<SwapSpec> swaps,
                      CrnShuffler crnShuffler, GameTracker baseTracker, int maxRounds,
                      long baseSeed, AtomicLong excludedCaptureMs) {
            this.game = game;
            this.targetSeat = targetSeat;
            this.targetName = targetName;
            this.crnShuffler = crnShuffler;
            this.baseTracker = baseTracker;
            this.maxRounds = maxRounds;
            this.baseSeed = baseSeed;
            this.excludedCaptureMs = excludedCaptureMs;
            this.allWatched = swaps;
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

        /** Bind each swap to its exact post-CrnShuffler slot Card ID right before opening hands are drawn. */
        private void ensureCardIdsBound() {
            if (!watchedByCardId.isEmpty() || allWatched.isEmpty()) {
                return;
            }
            for (SwapSpec sw : allWatched) {
                int cid = crnShuffler.getSlotCardId(targetSeat, sw.slotIndex);
                sw.watchedCardId = cid;
                if (cid >= 0) {
                    watchedByCardId.computeIfAbsent(cid, k -> new ArrayList<>()).add(sw);
                }
            }
        }

        @Subscribe
        public void onGameStarted(GameEventGameStarted ev) {
            ensureCardIdsBound();
        }

        @Subscribe
        public void onMulligan(GameEventMulligan ev) {
            if (ev.player() != null && targetName.equals(ev.player().getName())) {
                targetMulligans++;
            }
        }

        @Subscribe
        public void onCardChangeZone(GameEventCardChangeZone ev) {
            ensureCardIdsBound();
            if (ev.card() == null || ev.to() == null) return;
            CardView cv = ev.card();
            if (cv.isToken() || cv.getOwner() == null || !targetName.equals(cv.getOwner().getName())) {
                return;
            }
            List<SwapSpec> matching = watchedByCardId.get(cv.getId());
            if (matching == null) return;

            ZoneType toZone = ev.to().zoneType();
            ZoneType fromZone = ev.from() != null ? ev.from().zoneType() : null;

            // Pre-Play opening hand or mulligan hand touch -> exact FROM_START CRN replay
            if (game.getAge() != GameStage.Play) {
                if (toZone == ZoneType.Hand) {
                    String reason = targetMulligans > 0 ? "mulligan_hand" : "opening_hand";
                    for (SwapSpec sw : matching) {
                        if (triggeredIndices.add(sw.index)) {
                            savedBranches.put(sw.index, new SavedBranch(
                                    sw, ForkMode.FROM_START, reason, 0, 0, baseSeed, null, null, null, null, null));
                        }
                    }
                }
                return;
            }

            // Mid-game: watched slot card left targetPlayer's library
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

                // Whitelist-only GAME_COPIER policy (C3 + H3):
                // Only a clean non-combat turn-based draw to Hand with empty stack may use post-move GAME_COPIER.
                // Mill, exile, combat draws, reveal/resolve draws, or draws while spells/triggers are on stack
                // route cleanly to FROM_START so A's identity can never contaminate triggers or decisions.
                PhaseHandler ph = game.getPhaseHandler();
                boolean cleanTurnDraw = (toZone == ZoneType.Hand)
                        && ph.getPhase() == PhaseType.DRAW
                        && !ph.inCombat()
                        && ph.getPlayerTurn() != null
                        && targetName.equals(ph.getPlayerTurn().getName())
                        && game.getStack().isEmpty();

                for (SwapSpec sw : matching) {
                    if (!triggeredIndices.add(sw.index)) continue;
                    if (cleanTurnDraw) {
                        pendingForks.add(new PendingFork(sw, reason, ZoneType.Hand, round, turn));
                    } else {
                        savedBranches.put(sw.index, new SavedBranch(
                                sw, ForkMode.FROM_START, reason, round, turn, baseSeed, null, null, null, null, null));
                    }
                }
            }
        }

        @Subscribe
        public void onSpellAbilityCast(GameEventSpellAbilityCast ev) {
            if (game.getAge() != GameStage.Play || ev.sa() == null) return;
            Player target = targetPlayer();
            if (target == null || target.hasLost()) return;
            if (game.getStack().isEmpty()) return;

            SpellAbility realSa = game.getStack().peekAbility();
            if (realSa == null) return;

            boolean isTargetController = realSa.getActivatingPlayer() != null
                    && targetName.equals(realSa.getActivatingPlayer().getName());
            checkLibraryInspectingSa(realSa, target, isTargetController);
        }

        private void checkLibraryInspectingSa(SpellAbility rootSa, Player target, boolean isTargetController) {
            CardCollectionView lib = target.getCardsIn(ZoneType.Library);
            if (lib.isEmpty()) return;

            boolean isTutor = false;
            boolean isLandOnlyTutor = false;
            int topInspectDepth = 0;
            String topReason = null;
            boolean hasComplexSubAbility = false;

            for (SpellAbility sa = rootSa; sa != null; sa = sa.getSubAbility()) {
                ApiType api = sa.getApi();
                if (api == null) continue;
                String origin = sa.getParamOrDefault("Origin", "");
                boolean originHasLibrary = false;
                if (!origin.isEmpty()) {
                    for (String part : origin.split(",")) {
                        if ("Library".equalsIgnoreCase(part.trim())) {
                            originHasLibrary = true;
                            break;
                        }
                    }
                }

                if ((api == ApiType.ChangeZone || api == ApiType.ChangeZoneAll) && originHasLibrary) {
                    if (!isTargetController && !canSearchOpponentLibrary(sa, target)) {
                        continue;
                    }
                    // Check if EVERY comma-separated ChangeType clause is strictly a land type (fixes fetchlands!)
                    if (isStrictLandOnlyChangeType(sa.getParamOrDefault("ChangeType", ""))) {
                        isLandOnlyTutor = true;
                    } else {
                        isTutor = true;
                    }
                } else if (isTargetController && api == ApiType.Scry) {
                    topInspectDepth = Math.max(topInspectDepth, parseDepth(sa.getParam("ScryNum"), 4));
                    topReason = "scry";
                } else if (isTargetController && api == ApiType.Surveil) {
                    topInspectDepth = Math.max(topInspectDepth, parseDepth(sa.getParam("Amount"), 4));
                    topReason = "surveil";
                } else if (isTargetController && api == ApiType.Dig) {
                    topInspectDepth = Math.max(topInspectDepth, parseDepth(sa.getParam("DigNum"), 7));
                    topReason = "dig";
                } else if (isTargetController && api == ApiType.Draw) {
                    int nDraw = parseDepth(sa.getParam("NumCards"), 1);
                    if (nDraw >= 2 || rootSa.getSubAbility() != null) {
                        topInspectDepth = Math.max(topInspectDepth, nDraw);
                        topReason = "draw";
                    }
                } else if (sa != rootSa) {
                    hasComplexSubAbility = true;
                }
            }

            // If an opponent casts a library-search spell that can search target's library (e.g., Bribery, Praetor's
            // Grasp, Scheming Symmetry targeting us, Collective Voyage), route conservatively to FROM_START.
            if (!isTargetController && (isTutor || isLandOnlyTutor)) {
                int round = Math.max(1, baseTracker.getCurrentRound());
                int turn = Math.max(1, baseTracker.getTotalTurns());
                Set<Integer> libIds = new HashSet<>();
                for (Card c : lib) libIds.add(c.getId());
                for (SwapSpec sw : allWatched) {
                    if (triggeredIndices.contains(sw.index) || !libIds.contains(sw.watchedCardId)) continue;
                    if (!isTutor && isLandOnlyTutor && !isLandRelevant(sw)) continue;
                    if (triggeredIndices.add(sw.index)) {
                        savedBranches.put(sw.index, new SavedBranch(
                                sw, ForkMode.FROM_START, "opponent_library_search", round, turn,
                                baseSeed, null, null, null, null, null));
                    }
                }
                return;
            }

            int round = Math.max(1, baseTracker.getCurrentRound());
            int turn = Math.max(1, baseTracker.getTotalTurns());
            boolean inCombat = game.getPhaseHandler().inCombat();

            if (isTutor || isLandOnlyTutor) {
                Set<Integer> libIds = new HashSet<>();
                for (Card c : lib) libIds.add(c.getId());
                for (SwapSpec sw : allWatched) {
                    if (triggeredIndices.contains(sw.index) || !libIds.contains(sw.watchedCardId)) continue;
                    if (!isTutor && isLandOnlyTutor && !isLandRelevant(sw)) continue;
                    if (triggeredIndices.add(sw.index)) {
                        // Tutors route cleanly to FROM_START so multi-origin/complex tutors never suffer copy drift
                        savedBranches.put(sw.index, new SavedBranch(
                                sw, ForkMode.FROM_START, "tutor", round, turn,
                                baseSeed, null, null, null, null, null));
                    }
                }
            }

            if (topInspectDepth > 0 && topReason != null) {
                int limit = Math.min(topInspectDepth, lib.size());
                Set<Integer> topIds = new HashSet<>();
                for (int i = 0; i < limit; i++) {
                    topIds.add(lib.get(i).getId());
                }
                boolean allowCopy = !inCombat && !hasComplexSubAbility;
                for (SwapSpec sw : allWatched) {
                    if (triggeredIndices.contains(sw.index) || !topIds.contains(sw.watchedCardId)) continue;
                    if (triggeredIndices.add(sw.index)) {
                        if (allowCopy) {
                            pendingForks.add(new PendingFork(sw, topReason, ZoneType.Library, round, turn));
                        } else {
                            savedBranches.put(sw.index, new SavedBranch(
                                    sw, ForkMode.FROM_START, topReason, round, turn,
                                    baseSeed, null, null, null, null, null));
                        }
                    }
                }
            }
        }

        private static boolean isLandRelevant(SwapSpec sw) {
            return sw.outPaper.getRules().getType().isLand()
                    || sw.inPaper.getRules().getType().isLand();
        }

        private static final Set<String> LAND_TYPES = Set.of(
                "land", "plains", "island", "swamp", "mountain", "forest",
                "desert", "gate", "locus", "cave", "sphere", "town");

        /** True iff an opponent's library-searching ChangeZone sub-ability can search {@code target}'s library. */
        private static boolean canSearchOpponentLibrary(SpellAbility sa, Player target) {
            if (sa.usesTargeting()) {
                if (sa.getTargets() != null && !sa.getTargets().isEmpty()) {
                    return sa.getTargets().contains(target);
                }
                return true;
            }
            // In Forge ChangeZone scripts, omitted Defined$ (or Defined$ You) searches only the activating player.
            String defined = sa.getParamOrDefault("Defined", "").trim().toLowerCase();
            if (!defined.isEmpty() && !defined.equals("you")) {
                return true;
            }
            String ct = sa.getParamOrDefault("ChangeType", "").toLowerCase();
            return ct.contains("oppown") || ct.contains("targeted");
        }

        /** True iff ChangeType is non-empty and EVERY comma-separated alternative is strictly a land type (incl. basic subtypes). */
        static boolean isStrictLandOnlyChangeType(String changeType) {
            if (changeType == null || changeType.isBlank()) return false;
            String[] clauses = changeType.split(",");
            boolean sawAny = false;
            for (String raw : clauses) {
                String c = raw.trim().toLowerCase();
                if (c.isEmpty()) continue;
                sawAny = true;
                boolean hasLandType = false;
                for (String tok : c.split("\\.")) {
                    String t = tok.trim();
                    if (t.isEmpty()) continue;
                    if (t.equals("nonland") || t.startsWith("!land")) {
                        return false;
                    }
                    if (LAND_TYPES.contains(t)) {
                        hasLandType = true;
                    }
                }
                if (!hasLandType) {
                    return false;
                }
            }
            return sawAny;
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

        private void checkPostLibraryLook(int topCount, int bottomCount, String reason) {
            Player target = targetPlayer();
            if (target == null) return;
            CardCollectionView lib = target.getCardsIn(ZoneType.Library);
            if (lib.isEmpty()) return;
            Set<Integer> touchedIds = new HashSet<>();
            for (int i = 0; i < Math.min(topCount, lib.size()); i++) {
                touchedIds.add(lib.get(i).getId());
            }
            for (int i = Math.max(0, lib.size() - bottomCount); i < lib.size(); i++) {
                touchedIds.add(lib.get(i).getId());
            }
            int round = Math.max(1, baseTracker.getCurrentRound());
            int turn = Math.max(1, baseTracker.getTotalTurns());
            for (SwapSpec sw : allWatched) {
                if (!triggeredIndices.contains(sw.index) && touchedIds.contains(sw.watchedCardId)) {
                    if (triggeredIndices.add(sw.index)) {
                        savedBranches.put(sw.index, new SavedBranch(
                                sw, ForkMode.FROM_START, reason, round, turn,
                                baseSeed, null, null, null, null, null));
                    }
                }
            }
        }

        @Subscribe
        public void onPlayerPriority(GameEventPlayerPriority ev) {
            if (pendingForks.isEmpty() || game.isGameOver()) {
                return;
            }
            long captureStart = GameTracker.clockMs();
            List<PendingFork> batch = new ArrayList<>(pendingForks);
            pendingForks.clear();
            Player target = targetPlayer();
            if (target == null) {
                return;
            }

            // Snapshot the live RNG before ANY copy operation so fork capture is 100% RNG-neutral for the base game!
            CloneableRandom liveRng = crnShuffler.getPlayRng();
            if (liveRng == null) {
                for (PendingFork pf : batch) {
                    savedBranches.put(pf.swap.index, fallbackFromStart(pf, "cloneable RNG unavailable"));
                }
                return;
            }
            CloneableRandom savedRng = liveRng.copy();
            int fpId = ++forkPointSeq;
            long forkSearchSeed = CloneableRandom.deriveSeed(baseSeed, 0x517CC1B727220A95L ^ fpId);

            try {
                // Verify combat did not start and check stack references per swap
                boolean inCombat = game.getPhaseHandler().inCombat();
                List<PendingFork> copyEligible = new ArrayList<>();
                for (PendingFork pf : batch) {
                    if (inCombat) {
                        savedBranches.put(pf.swap.index, fallbackFromStart(pf, "in combat at capture"));
                    } else if (stackReferencesCardId(game, pf.swap.watchedCardId)) {
                        savedBranches.put(pf.swap.index, fallbackFromStart(pf, "stack entry references watched card"));
                    } else {
                        copyEligible.add(pf);
                    }
                }
                if (copyEligible.isEmpty()) {
                    return;
                }

                // Materialize ONE shared matched control fork (A -> A) at this priority boundary
                ControlFork control = null;
                try {
                    GameCopier ctrlCopier = new GameCopier(game).withStack(true);
                    Game ctrlCopy = ctrlCopier.makeCopy();
                    syncPhaseHandler(game, ctrlCopy, ctrlCopier);
                    ctrlCopy.getAction().checkStateEffects(true);
                    ctrlCopy.getTriggerHandler().resetActiveTriggers();
                    GameTracker ctrlTracker = GameTracker.forkedFrom(ctrlCopy, maxRounds, baseTracker);
                    ctrlCopier.release();
                    control = new ControlFork(fpId, forkSearchSeed, ctrlCopy, ctrlTracker, savedRng.copy());
                } catch (Throwable t) {
                    t.printStackTrace(System.err);
                    String err = "control copy failed: " + t.getClass().getSimpleName() + ": " + t.getMessage();
                    for (PendingFork pf : copyEligible) {
                        savedBranches.put(pf.swap.index, fallbackFromStart(pf, err));
                    }
                    return;
                }

                for (PendingFork pf : copyEligible) {
                    savedBranches.put(pf.swap.index, captureVariantFork(pf, target, forkSearchSeed, control, savedRng));
                }
            } finally {
                // Restore base game's RNG to exact pre-capture state so base game is untouched!
                liveRng.restoreFrom(savedRng);
                excludedCaptureMs.addAndGet(Math.max(0L, GameTracker.clockMs() - captureStart));
            }
        }

        private static boolean stackReferencesCardId(Game game, int cardId) {
            if (cardId < 0) return false;
            for (SpellAbilityStackInstance si : game.getStack()) {
                SpellAbility sa = si.getSpellAbility();
                if (sa == null) continue;
                if (sa.getHostCard() != null && sa.getHostCard().getId() == cardId) {
                    return true;
                }
                if (sa.getTargets() != null) {
                    for (Card tc : sa.getTargets().getTargetCards()) {
                        if (tc.getId() == cardId) return true;
                    }
                }
            }
            return false;
        }

        private SavedBranch fallbackFromStart(PendingFork pf, String reason) {
            return new SavedBranch(
                    pf.swap, ForkMode.FROM_START_FALLBACK, pf.reason, pf.touchRound, pf.touchTurn,
                    baseSeed, null, null, null, null, reason);
        }

        private SavedBranch captureVariantFork(
                PendingFork pf, Player target, long forkSearchSeed, ControlFork control, CloneableRandom savedRng) {
            if (pf.expectedZone == ZoneType.Battlefield || pf.expectedZone == ZoneType.Stack) {
                return fallbackFromStart(pf, "card entered " + pf.expectedZone + " before priority boundary");
            }
            try {
                GameCopier copier = new GameCopier(game).withStack(true);
                Game copy = copier.makeCopy();
                syncPhaseHandler(game, copy, copier);
                Player copiedTarget = copier.find(target);

                boolean swapped = replaceCardByIdInCopy(copy, copiedTarget, pf.swap, pf.expectedZone);
                if (!swapped) {
                    copier.release();
                    return fallbackFromStart(pf, "watched card id not found in replaceable zone " + pf.expectedZone);
                }

                copy.getAction().checkStateEffects(true);
                copy.getTriggerHandler().resetActiveTriggers();

                GameTracker branchTracker = GameTracker.forkedFrom(copy, maxRounds, baseTracker);
                copier.release();

                return new SavedBranch(
                        pf.swap, ForkMode.GAME_COPIER, pf.reason, pf.touchRound, pf.touchTurn,
                        forkSearchSeed, control, copy, branchTracker, savedRng.copy(), null);
            } catch (Throwable t) {
                t.printStackTrace(System.err);
                return fallbackFromStart(pf, t.getClass().getSimpleName() + ": " + t.getMessage());
            }
        }

        private static boolean replaceCardByIdInCopy(Game copy, Player owner, SwapSpec swap, ZoneType preferredZone) {
            ZoneType[] searchOrder = new ZoneType[]{
                    preferredZone, ZoneType.Hand, ZoneType.Library, ZoneType.Graveyard, ZoneType.Exile
            };
            Set<ZoneType> visited = new HashSet<>();
            int targetId = swap.watchedCardId;
            for (ZoneType zt : searchOrder) {
                if (zt == null || !visited.add(zt)) continue;
                PlayerZone zone = owner.getZone(zt);
                List<Card> cards = new ArrayList<>(zone.getCards());
                for (int i = 0; i < cards.size(); i++) {
                    Card c = cards.get(i);
                    if (!c.isToken() && c.getId() == targetId) {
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
                savedBranches.putIfAbsent(pf.swap.index, fallbackFromStart(pf, "game ended before next priority boundary"));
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
                setField(dst, "pPlayerPriority", copier.find(origPri));
            }
            Player origFirstPri = (Player) getField(src, "pFirstPriority");
            if (origFirstPri != null) {
                setField(dst, "pFirstPriority", copier.find(origFirstPri));
            }
            Player origPrevTurn = src.getPreviousPlayerTurn();
            if (origPrevTurn != null) {
                setField(dst, "playerPreviousTurn", copier.find(origPrevTurn));
            }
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
