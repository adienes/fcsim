package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import forge.GuiDesktop;
import forge.LobbyPlayer;
import forge.ai.AIOption;
import forge.ai.LobbyPlayerAi;
import forge.card.CardDb;
import forge.deck.CardPool;
import forge.deck.Deck;
import forge.deck.DeckSection;
import forge.game.Game;
import forge.game.GameLogEntry;
import forge.game.GameOutcome;
import forge.game.GameRules;
import forge.game.GameType;
import forge.game.Match;
import forge.game.player.RegisteredPlayer;
import forge.gui.GuiBase;
import forge.item.PaperCard;
import forge.model.FModel;
import forge.util.MyRandom;

import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Collections;
import java.util.EnumSet;
import java.util.HashSet;
import java.util.List;
import java.util.Random;
import java.util.Set;

/**
 * Persistent headless Forge worker JVM driven by Python fcsim over newline-delimited JSON-RPC.
 * Initializes Forge's card database ONCE, then serves any number of Commander games in-process.
 */
public final class BridgeMain {
    private static BridgeProtocol protocol;

    public static void main(String[] args) throws Exception {
        System.setProperty("java.awt.headless", "true");
        System.setProperty("sun.java2d.d3d", "false");

        // Capture real stdout for JSON-RPC before Forge prints anything
        protocol = BridgeProtocol.attachStdio();

        long t0 = System.currentTimeMillis();
        GuiBase.setInterface(new GuiDesktop());
        FModel.initialize(null, null);
        long bootMs = System.currentTimeMillis() - t0;

        JsonObject ready = new JsonObject();
        ready.addProperty("kind", "ready");
        ready.addProperty("boot_ms", bootMs);
        protocol.send(ready);

        while (true) {
            JsonObject cmd = protocol.readLine();
            if (cmd == null) {
                break;
            }
            String op = cmd.has("cmd") ? cmd.get("cmd").getAsString() : "";
            try {
                switch (op) {
                    case "ping" -> {
                        JsonObject pong = new JsonObject();
                        pong.addProperty("kind", "pong");
                        protocol.send(pong);
                    }
                    case "check_cards" -> handleCheckCards(cmd);
                    case "run_game" -> handleRunGame(cmd);
                    case "run_counterfactual" -> protocol.send(CounterfactualRunner.run(cmd, protocol));
                    case "probe" -> protocol.send(BridgeProbe.run(cmd, protocol));
                    case "quit" -> {
                        JsonObject bye = new JsonObject();
                        bye.addProperty("kind", "bye");
                        protocol.send(bye);
                        System.exit(0);
                    }
                    default -> sendError("unknown_cmd", "Unknown command: " + op);
                }
            } catch (Throwable t) {
                t.printStackTrace(System.err);
                sendError("worker_error", t.getClass().getSimpleName() + ": " + t.getMessage());
            }
        }
        System.exit(0);
    }

    private static void sendError(String code, String message) {
        JsonObject err = new JsonObject();
        err.addProperty("kind", "error");
        err.addProperty("code", code);
        err.addProperty("message", message != null ? message : "");
        protocol.send(err);
    }

    /**
     * The card a list names, in a printing that carries that name. Forge's one printing of a card per name is sometimes a
     * crossover printing under another name, and the game shows that name to the pilot and in the log: for 221 games
     * Gandalf's Venser, Shaper Savant was "Master Xande", Mizzix's Mastery "Dawn Warriors' Legacy" and Narset's Reversal
     * "Black Panther's Redirection", while the pilot's list and primer named the cards. A list that names the crossover
     * printing itself keeps it.
     */
    static PaperCard lookupCard(String rawName) {
        PaperCard pc = lookupAnyPrinting(rawName);
        if (pc == null || !pc.hasFlavorName() || pc.getDisplayName().equalsIgnoreCase(rawName.trim())) return pc;
        for (PaperCard other : FModel.getMagicDb().getCommonCards().getAllCards(pc.getRules())) {
            if (!other.hasFlavorName()) return other;
        }
        return pc;
    }

    private static PaperCard lookupAnyPrinting(String rawName) {
        if (rawName == null || rawName.isBlank()) return null;
        CardDb db = FModel.getMagicDb().getCommonCards();
        String name = rawName.trim();

        PaperCard pc = db.getUniqueByName(name);
        if (pc != null) return pc;
        pc = db.getCard(name);
        if (pc != null) return pc;

        // Normalize split / DFC names ("Wear/Tear" -> "Wear // Tear", or front face)
        if (name.contains(" // ")) {
            String front = name.split(" // ", 2)[0].trim();
            pc = db.getUniqueByName(front);
            if (pc != null) return pc;
            pc = db.getCard(front);
            if (pc != null) return pc;
        }
        if (name.contains("/") && !name.contains(" // ")) {
            String split = name.replace("/", " // ");
            pc = db.getUniqueByName(split);
            if (pc != null) return pc;
            String front = name.split("/", 2)[0].trim();
            pc = db.getUniqueByName(front);
            if (pc != null) return pc;
        }
        // Strip accents fallback (e.g. Lórien Revealed -> Lorien Revealed)
        String ascii = Normalizer.normalize(name, Normalizer.Form.NFKD).replaceAll("\\p{M}", "");
        if (!ascii.equals(name)) {
            pc = db.getUniqueByName(ascii);
            if (pc != null) return pc;
            pc = db.getCard(ascii);
            if (pc != null) return pc;
        }
        return null;
    }

    private static void handleCheckCards(JsonObject cmd) {
        JsonArray missing = new JsonArray();
        JsonObject renamed = new JsonObject();  // cards whose printing shows another name: the pilot and the log see that one
        int found = 0;
        int total = 0;
        for (JsonElement el : cmd.getAsJsonArray("names")) {
            total++;
            String name = el.getAsString();
            PaperCard pc = lookupCard(name);
            if (pc != null) {
                found++;
                if (pc.hasFlavorName()) {
                    renamed.addProperty(name, pc.getDisplayName());
                }
            } else {
                missing.add(name);
            }
        }
        JsonObject res = new JsonObject();
        res.addProperty("kind", "check_cards_result");
        res.addProperty("total", total);
        res.addProperty("found", found);
        res.add("missing", missing);
        res.add("renamed", renamed);
        protocol.send(res);
    }

    private static Set<String> deckCardNames(JsonArray commanders, JsonArray mainCards) {
        Set<String> names = new HashSet<>();
        if (commanders != null) {
            for (JsonElement el : commanders) {
                names.add(el.getAsString());
            }
        }
        if (mainCards != null) {
            for (JsonElement el : mainCards) {
                if (el.isJsonObject()) {
                    names.add(el.getAsJsonObject().get("name").getAsString());
                } else {
                    names.add(el.getAsString());
                }
            }
        }
        return names;
    }

    static Deck buildDeck(String deckName, JsonArray commanders, JsonArray mainCards, List<PaperCard> slotOrderOut) {
        Deck deck = new Deck(deckName);
        CardPool cmdPool = deck.getOrCreate(DeckSection.Commander);
        CardPool mainPool = deck.getMain();

        for (JsonElement el : commanders) {
            String name = el.getAsString();
            PaperCard pc = lookupCard(name);
            if (pc == null) {
                throw new IllegalArgumentException("Card not found in Forge DB (commander): " + name);
            }
            cmdPool.add(pc, 1);
        }
        for (JsonElement el : mainCards) {
            if (el.isJsonObject()) {
                JsonObject entry = el.getAsJsonObject();
                String name = entry.get("name").getAsString();
                int qty = entry.has("qty") ? entry.get("qty").getAsInt() : 1;
                PaperCard pc = lookupCard(name);
                if (pc == null) {
                    throw new IllegalArgumentException("Card not found in Forge DB: " + name);
                }
                mainPool.add(pc, qty);
                if (slotOrderOut != null) {
                    for (int k = 0; k < qty; k++) {
                        slotOrderOut.add(pc);
                    }
                }
            } else {
                String name = el.getAsString();
                PaperCard pc = lookupCard(name);
                if (pc == null) {
                    throw new IllegalArgumentException("Card not found in Forge DB: " + name);
                }
                mainPool.add(pc, 1);
                if (slotOrderOut != null) {
                    slotOrderOut.add(pc);
                }
            }
        }
        return deck;
    }

    private static Deck buildDeck(String deckName, JsonArray commanders, JsonArray mainCards) {
        return buildDeck(deckName, commanders, mainCards, null);
    }

    private static void handleRunGame(JsonObject cmd) {
        long t0 = GameTracker.clockMs();
        String gameId = cmd.has("game_id") ? cmd.get("game_id").getAsString() : "game";
        long seed = cmd.has("seed") ? cmd.get("seed").getAsLong() : System.nanoTime();
        int maxRounds = cmd.has("max_rounds") ? cmd.get("max_rounds").getAsInt() : 15;
        int timeoutSec = cmd.has("timeout_seconds") ? cmd.get("timeout_seconds").getAsInt() : 1800;
        boolean includeLog = !cmd.has("include_log") || cmd.get("include_log").getAsBoolean();
        boolean useSimAi = cmd.has("ai_simulation") && cmd.get("ai_simulation").getAsBoolean();
        boolean recordPositions = cmd.has("positions") && cmd.get("positions").getAsBoolean();

        MyRandom.setRandom(new CloneableRandom(seed));

        JsonArray seatsJson = cmd.getAsJsonArray("seats");
        List<RegisteredPlayer> players = new ArrayList<>();
        List<List<PaperCard>> seatSlotCards = new ArrayList<>();
        List<LlmLobbyPlayer> llmLobbies = new ArrayList<>();
        List<SearchLobbyPlayer> searchLobbies = new ArrayList<>();
        List<HybridLobbyPlayer> hybridLobbies = new ArrayList<>();
        List<String> seatModes = new ArrayList<>();
        // One search program and budget for every seat that has "mode": "search" or "hybrid"
        SearchConfig searchCfg = SearchConfig.fromJson(cmd.has("search") ? cmd.getAsJsonObject("search") : null, seed);
        HybridConfig hybridCfg = HybridConfig.fromJson(cmd.has("hybrid") ? cmd.getAsJsonObject("hybrid") : null);

        for (int i = 0; i < seatsJson.size(); i++) {
            JsonObject s = seatsJson.get(i).getAsJsonObject();
            String name = s.get("name").getAsString();
            String mode = s.has("mode") ? s.get("mode").getAsString() : "ai";
            seatModes.add(mode);

            List<PaperCard> slots = new ArrayList<>();
            Deck deck = buildDeck(name, s.getAsJsonArray("commanders"), s.getAsJsonArray("main"), slots);
            seatSlotCards.add(slots);
            RegisteredPlayer rp = RegisteredPlayer.forCommander(deck);
            rp.setRandomFoil(false);
            Set<AIOption> aiOpts = useSimAi ? EnumSet.of(AIOption.USE_HYBRID_SIMULATION) : Collections.emptySet();

            LobbyPlayer lp;
            if ("llm".equalsIgnoreCase(mode)) {
                // "llm_facts": "sim": the search, with the same budget, simulates the options this seat is asked about
                boolean facts = cmd.has("llm_facts") && "sim".equals(cmd.get("llm_facts").getAsString());
                LlmLobbyPlayer llmLp = new LlmLobbyPlayer(name, aiOpts, protocol, i, facts ? searchCfg : null);
                llmLobbies.add(llmLp);
                searchLobbies.add(null);
                hybridLobbies.add(null);
                lp = llmLp;
            } else if ("hybrid".equalsIgnoreCase(mode)) {
                DeckBrain brain = null;
                if (s.has("brain") && s.get("brain").isJsonObject()) {
                    Set<String> cardNames = deckCardNames(s.getAsJsonArray("commanders"), s.getAsJsonArray("main"));
                    brain = DeckBrain.fromJson(s.getAsJsonObject("brain"), cardNames);
                }
                HybridLobbyPlayer hybLp = new HybridLobbyPlayer(name, aiOpts, protocol, i, searchCfg, hybridCfg, brain);
                llmLobbies.add(null);
                searchLobbies.add(null);
                hybridLobbies.add(hybLp);
                lp = hybLp;
            } else if ("search".equalsIgnoreCase(mode)) {
                DeckBrain brain = null;
                if (s.has("brain") && s.get("brain").isJsonObject()) {
                    Set<String> cardNames = deckCardNames(s.getAsJsonArray("commanders"), s.getAsJsonArray("main"));
                    brain = DeckBrain.fromJson(s.getAsJsonObject("brain"), cardNames);
                }
                SearchLobbyPlayer searchLp = new SearchLobbyPlayer(name, i, searchCfg, brain);
                llmLobbies.add(null);
                searchLobbies.add(searchLp);
                hybridLobbies.add(null);
                lp = searchLp;
            } else {
                LobbyPlayerAi aiLp = new LobbyPlayerAi(name, aiOpts);
                llmLobbies.add(null);
                searchLobbies.add(null);
                hybridLobbies.add(null);
                lp = aiLp;
            }
            rp.setPlayer(lp);
            players.add(rp);
        }

        GameRules rules = new GameRules(GameType.Commander);
        rules.setGamesPerMatch(1);
        rules.setSimTimeout(timeoutSec);

        Match match = new Match(rules, players, gameId);
        Game game = match.createGame();
        CrnShuffler crnShuffler = new CrnShuffler(game, seed, seatSlotCards);
        game.subscribeToEvents(crnShuffler);
        GameTracker tracker = new GameTracker(game, maxRounds);
        tracker.setCrnShuffler(crnShuffler);
        // Elect only the lowest-index search seat to emit score_samples (prevents 4x bloat while supporting search-seat)
        boolean electedScoreSampler = false;
        for (SearchLobbyPlayer sl : searchLobbies) {
            if (sl != null && sl.getController() != null) {
                sl.getController().setEmitScoreSamples(!electedScoreSampler);
                electedScoreSampler = true;
            }
        }
        if (timeoutSec > 0) {
            long waitedAtStart = protocol.waitedMillis();
            tracker.setDeadline(t0 + timeoutSec * 1000L, () -> protocol.waitedMillis() - waitedAtStart);
        }
        game.subscribeToEvents(tracker);
        // Every player's position features at the end of each turn, for fitting the search pilot's evaluator
        PositionRecorder positions = recordPositions ? new PositionRecorder(game) : null;
        if (positions != null) {
            game.subscribeToEvents(positions);
        }

        String error = null;
        try {
            match.startGame(game);
        } catch (Throwable t) {
            t.printStackTrace(System.err);
            error = t.getClass().getSimpleName() + ": " + t.getMessage();
        }
        long elapsedMs = GameTracker.clockMs() - t0;

        JsonObject res = new JsonObject();
        res.addProperty("kind", "game_result");
        res.addProperty("game_id", gameId);
        res.addProperty("seed", seed);
        res.addProperty("elapsed_ms", elapsedMs);
        if (error != null) {
            res.addProperty("error", error);
        }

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
        if (winner != null) {
            res.addProperty("winner", winner);
        }
        res.addProperty("is_draw", isDraw);
        res.addProperty("win_condition", winCondition);

        JsonObject stats = tracker.toJson();
        // Attach per-seat LLM / Search / Hybrid telemetry and mode
        JsonArray seatArr = stats.getAsJsonArray("seats");
        JsonArray allDisagreements = new JsonArray();
        for (int i = 0; i < seatArr.size() && i < llmLobbies.size(); i++) {
            JsonObject so = seatArr.get(i).getAsJsonObject();
            so.addProperty("mode", seatModes.get(i));
            LlmLobbyPlayer lp = llmLobbies.get(i);
            if (lp != null && lp.getLastController() != null) {
                LlmPlayerController c = lp.getLastController();
                so.addProperty("llm_calls", c.getLlmCalls());
                so.addProperty("ai_fallbacks", c.getAiFallbacks());
                JsonObject reasons = new JsonObject();
                c.getFallbackReasons().forEach(reasons::addProperty);
                so.add("fallback_reasons", reasons);
                JsonObject dropped = new JsonObject();
                c.getDroppedCasts().forEach(dropped::addProperty);
                so.add("dropped_casts", dropped);
                so.addProperty("auto_passes", c.getAutoPasses());
                if (c.getAdvisor() != null) {
                    so.add("facts", c.getAdvisor().stats.toJson());
                }
            }
            SearchLobbyPlayer sl = searchLobbies.get(i);
            if (sl != null && sl.getController() != null) {
                so.add("search", sl.getController().stats.toJson());
                if (sl.getController().brain != null) {
                    so.add("brain", sl.getController().brainStats.toJson());
                }
            }
            HybridLobbyPlayer hl = hybridLobbies.get(i);
            if (hl != null && hl.getController() != null) {
                HybridPlayerController hc = hl.getController();
                LlmPlayerController lc = hc.getLlmController();
                so.addProperty("llm_calls", lc.getLlmCalls());
                so.addProperty("ai_fallbacks", lc.getAiFallbacks());
                JsonObject reasons = new JsonObject();
                lc.getFallbackReasons().forEach(reasons::addProperty);
                so.add("fallback_reasons", reasons);
                JsonObject dropped = new JsonObject();
                lc.getDroppedCasts().forEach(dropped::addProperty);
                so.add("dropped_casts", dropped);
                so.addProperty("auto_passes", lc.getAutoPasses() + hc.stats.autoPasses);
                so.add("search", hc.getSearchController().stats.toJson());
                so.add("hybrid", hc.stats.toJson());
                for (JsonElement d : hc.stats.disagreementLog) {
                    allDisagreements.add(d);
                }
            }
        }
        boolean hasSearch = !searchLobbies.stream().allMatch(java.util.Objects::isNull);
        boolean hasHybrid = !hybridLobbies.stream().allMatch(java.util.Objects::isNull);
        if (hasSearch || hasHybrid) {
            res.add("search_config", searchCfg.toJson());
        }
        if (hasHybrid) {
            res.add("hybrid_config", hybridCfg.toJson());
            res.add("disagreements", allDisagreements);
        }
        res.add("stats", stats);
        if (positions != null) {
            positions.finish();
            res.add("positions", positions.toJson());
        }

        if (includeLog) {
            JsonArray logArr = new JsonArray();
            for (GameLogEntry entry : game.getGameLog().getAllEntries()) {
                if (entry.message() != null && !entry.message().isEmpty()) {
                    logArr.add(entry.message());
                }
            }
            res.add("log", logArr);
        }

        protocol.send(res);
    }
}
