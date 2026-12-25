package fcsim.forge;

import com.google.common.eventbus.Subscribe;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import forge.StaticData;
import forge.card.GamePieceType;
import forge.deck.Deck;
import forge.game.Game;
import forge.game.GameEndReason;
import forge.game.GameLogEntry;
import forge.game.GameRules;
import forge.game.GameState;
import forge.game.GameType;
import forge.game.Match;
import forge.game.ability.ApiType;
import forge.game.ability.effects.DetachedCardEffect;
import forge.game.card.Card;
import forge.game.card.CardFactory;
import forge.game.card.CounterType;
import forge.game.event.GameEventPlayerDamaged;
import forge.game.event.GameEventPlayerPriority;
import forge.game.event.GameEventShuffle;
import forge.game.event.GameEventTurnBegan;
import forge.game.event.GameEventTurnPhase;
import forge.game.player.Player;
import forge.game.player.PlayerOutcome;
import forge.game.player.RegisteredPlayer;
import forge.game.spellability.SpellAbility;
import forge.game.trigger.TriggerHandler;
import forge.game.phase.PhaseType;
import forge.game.zone.ZoneType;
import forge.item.IPaperCard;
import forge.util.MyRandom;

import java.util.ArrayList;
import java.util.Collections;
import java.util.EnumSet;
import java.util.List;
import java.util.Map;

/**
 * A puzzle: a position, and one player to move who has to win before an opponent takes a turn.
 *
 * {@link #run} deals it in a new game and plays it from there: every seat is asked over the protocol, so the caller chooses the
 * opponents' answers too, and the game stops as lost when a turn begins that is not the solver's. A position is Forge's own
 * state text (the format of its puzzle files), and what that leaves out of a Commander game: the players' names, the commander
 * damage dealt, how often each commander was cast, and in "copies" what a permanent is a copy of ("except": how it differs,
 * where that is not what its own card says).
 */
final class BridgePuzzle {
    private BridgePuzzle() {}

    private static int modifiersFrom(String element) {
        int bar = element.indexOf('|');
        return bar < 0 ? element.length() : bar;
    }

    private static JsonArray views(Game game) {
        JsonArray views = new JsonArray();
        for (Player p : game.getPlayers()) {
            views.add(StateSerializer.serialize(game, p, Integer.MAX_VALUE));
        }
        return views;
    }

    /** Forge's loader, then the Commander facts it does not know. */
    private static final class Loader extends GameState {
        private final JsonObject saved;

        Loader(JsonObject saved) {
            this.saved = saved;
            List<String> lines = new ArrayList<>();
            saved.getAsJsonArray("board").forEach(l -> lines.add(l.getAsString()));
            for (JsonElement e : saved.getAsJsonArray("copies")) {
                JsonObject o = e.getAsJsonObject();
                String zone = "p" + o.get("player").getAsInt() + "battlefield=";
                lines.replaceAll(l -> l.startsWith(zone) ? zone + sustained(l.substring(zone.length()), o) : l);
            }
            lines.replaceAll(Loader::printed);
            lines.replaceAll(l -> LIFE.matcher(l).matches() ? l.replaceFirst("=(0|-\\d+)$", "=1") : l);
            parse(lines);
        }

        private static final java.util.regex.Pattern LIFE = java.util.regex.Pattern.compile("p(\\d)life=(-?\\d+)");

        /**
         * The life totals, with nobody gaining or losing anything: Forge deals them as a loss from 20, and until 2026-12-24 every
         * player had lost life this turn when a puzzle began. While the board is laid out, nobody is at 0.
         */
        private void lives(List<Player> players, boolean layingOut) {
            for (JsonElement l : saved.getAsJsonArray("board")) {
                java.util.regex.Matcher m = LIFE.matcher(l.getAsString());
                if (m.matches()) {
                    Player p = players.get(Integer.parseInt(m.group(1)));
                    int life = Integer.parseInt(m.group(2)), began = p.getStartingLife();
                    p.setStartingLife(layingOut ? Math.max(1, life) : life);
                    try {
                        java.lang.reflect.Field starting = Player.class.getDeclaredField("startingLife");
                        starting.setAccessible(true);
                        starting.setInt(p, began);
                    } catch (ReflectiveOperationException e) {
                        throw new IllegalStateException(e);
                    }
                }
            }
        }

        /**
         * A battlefield with counters on what will be a copy, so that a 0/0 Clone lives until it is one ({@link #copy} takes
         * them off again): it died of its printed toughness, and the next creature in line was made the copy.
         */
        private static String sustained(String cards, JsonObject copy) {
            String[] written = cards.split(";");
            int place = 0;
            for (int i = 0; i < written.length; i++) {
                boolean token = written[i].startsWith("t:") || written[i].startsWith("T:");
                if (token == copy.get("token").getAsBoolean() && place++ == copy.get("place").getAsInt()) {
                    java.util.regex.Matcher m = COUNTERS.matcher(written[i]);
                    copy.addProperty("counters", m.find() ? m.group(1) : "");
                    written[i] = m.replaceAll("") + "|Counters:P1P1=99";
                }
            }
            return String.join(";", written);
        }

        /** Which printing Forge takes for a card, as "|Set:..|Art:..": it goes through all of them each time it is only told the name. */
        private static final Map<String, String> PRINTINGS = new java.util.concurrent.ConcurrentHashMap<>();

        private static String printed(String line) {
            java.util.regex.Matcher m = java.util.regex.Pattern.compile("(p\\d(?:battlefield|hand|graveyard|library|exile|command)=)(.+)").matcher(line);
            if (!m.matches()) {
                return line;
            }
            String[] written = m.group(2).split(";");
            for (int i = 0; i < written.length; i++) {
                int bar = modifiersFrom(written[i]);
                String name = written[i].substring(0, bar);
                if (!written[i].contains("|Set:") && !name.startsWith("t:") && !name.startsWith("T:")) {
                    written[i] = name + PRINTINGS.computeIfAbsent(name, n -> {
                        forge.item.PaperCard card = StaticData.instance().getCommonCards().getCard(n);
                        return card == null ? "" : "|Set:" + card.getEdition() + "|Art:" + card.getArtIndex();
                    }) + written[i].substring(bar);
                }
            }
            return m.group(1) + String.join(";", written);
        }

        private static final java.util.regex.Pattern COUNTERS = java.util.regex.Pattern.compile("\\|Counters:([^|]*)");

        /** Deals the position, on this thread: {@code applyToGame} leaves it to Forge's game thread and returns at once. */
        void deal(Game game) {
            applyGameOnThread(game);
        }

        @Override
        protected void applyGameOnThread(Game game) {
            List<Player> players = new ArrayList<>(game.getPlayers());
            lives(players, true);
            super.applyGameOnThread(game);
            for (Player p : players) { // Forge takes both from the opening hand, which is none here
                p.setStartingHandSize(7);
                p.setMaxHandSize(7);
            }
            GameTracker.beginAt(game, saved.get("round").getAsInt());
            for (JsonElement e : saved.getAsJsonArray("copies")) {
                copy(players, e.getAsJsonObject());
            }
            game.getAction().checkStateEffects(true);
            lives(players, false); // a land that entered for 2 life as it was put back
            for (JsonElement e : saved.getAsJsonArray("commander_casts")) {
                JsonObject o = e.getAsJsonObject();
                Card c = commander(players, o);
                for (int i = 0; c != null && i < o.get("n").getAsInt(); i++) {
                    c.getOwner().incCommanderCast(c);
                }
            }
            for (JsonElement e : saved.getAsJsonArray("commander_damage")) {
                JsonObject o = e.getAsJsonObject();
                Card c = commander(players, o);
                if (c != null) {
                    players.get(o.get("to").getAsInt()).addCommanderDamage(c, o.get("n").getAsInt());
                }
            }
        }

        /** How many turns the solver has to win in, this one included: one, unless the position says more. No player is told. */
        static int turns(JsonObject saved) {
            return saved.has("turns") ? saved.get("turns").getAsInt() : 1;
        }

        /** Makes a permanent the copy it was: the copied card's own characteristics, with the exceptions of what copied it. */
        private static void copy(List<Player> players, JsonObject fact) {
            Player owner = players.get(fact.get("player").getAsInt());
            boolean token = fact.get("token").getAsBoolean();
            List<Card> alike = new ArrayList<>();
            for (Card c : owner.getGame().getCardsIncludePhasingIn(ZoneType.Battlefield)) {
                if (c.getZone().getPlayer() == owner && c.isToken() == token && !(c instanceof DetachedCardEffect)) {
                    alike.add(c);
                }
            }
            Card c = alike.get(fact.get("place").getAsInt());
            IPaperCard printed = fact.has("of_token") ? StaticData.instance().getAllTokens().getToken(fact.get("of_token").getAsString())
                    : BridgeMain.lookupCard(fact.get("of").getAsString());
            if (printed == null) {
                throw new IllegalArgumentException("no card to copy: " + fact);
            }
            Card copied = CardFactory.getCard(printed, owner, owner.getGame());
            if (fact.has("back") && copied.hasState(forge.card.CardStateName.Backside)) {
                copied.setState(forge.card.CardStateName.Backside, false);
            }
            SpellAbility cause = new SpellAbility.EmptySa(token ? ApiType.CopyPermanent : ApiType.Clone, c);
            cause.setCardState(c.getState(forge.card.CardStateName.Original)); // where its picture's set is looked up
            c.removeCloneStates(); // what it copied as it was put back
            if (fact.has("except")) {
                fact.getAsJsonObject("except").entrySet().forEach(e -> cause.putParam(e.getKey(), e.getValue().getAsString()));
            } else {
                exceptions(c).forEach(cause::putParam);
            }
            c.addCloneState(CardFactory.getCloneStates(copied, c, cause), owner.getGame().getNextTimestamp());
            com.google.common.collect.Multiset<CounterType> counters = com.google.common.collect.HashMultiset.create();
            for (String counter : fact.get("counters").getAsString().split(",")) {
                if (!counter.isEmpty()) {
                    counters.add(CounterType.getType(counter.split("=")[0]), Integer.parseInt(counter.split("=")[1]));
                }
            }
            c.setCounters(counters);
        }

        /** "... as a copy of any creature, except ...": what the card itself says of the copies that it becomes. */
        private static Map<String, String> exceptions(Card c) {
            List<SpellAbility> all = new ArrayList<>(c.getSpellAbilities());
            c.getTriggers().forEach(t -> all.add(t.ensureAbility()));
            c.getReplacementEffects().forEach(r -> all.add(r.ensureAbility()));
            for (SpellAbility whole : all) {
                for (SpellAbility sa = whole; sa != null; sa = sa.getSubAbility()) {
                    if (sa.getApi() == ApiType.Clone) {
                        return sa.getMapParams();
                    }
                }
            }
            return Map.of();
        }

        private static Card commander(List<Player> players, JsonObject fact) {
            for (Card c : players.get(fact.get("owner").getAsInt()).getCommanders()) {
                if (c.getPaperCard() != null && c.getPaperCard().getName().equals(fact.get("commander").getAsString())) {
                    return c;
                }
            }
            return null;
        }
    }

    /** Ends the game when a turn begins that is not the solver's or the time is up, and keeps what the damage was. */
    public static final class Referee {
        private final Game game;
        private final Player solver;
        private final long deadlineMs;
        private final java.util.function.LongSupplier waited;
        private final JsonObject combat = new JsonObject();
        private final JsonObject noncombat = new JsonObject();
        private String stopped;
        private int shuffles;
        private int extraTurns;
        /** Whose turn it is. */
        private Player turnOf;
        private boolean live;
        /** The opponent whose turn it is has no card left to draw: it gets as far as its draw, which loses it the game. */
        private boolean drawing;
        /** The solver has to live to its next turn, not to win before anyone else's. */
        private final boolean survive;
        private boolean survived;
        /** The solver's turns that are left, this one included. */
        private int turns;

        Referee(Game game, Player solver, boolean survive, int turns, long deadlineMs, java.util.function.LongSupplier waited) {
            this.game = game;
            this.solver = solver;
            this.survive = survive;
            this.turns = turns;
            this.deadlineMs = deadlineMs;
            this.waited = waited;
        }

        private void stop(String why) {
            if (stopped == null && !game.isGameOver()) {
                stopped = why;
                game.setGameOver(GameEndReason.Draw);
            }
        }

        @Subscribe
        public void onTurn(GameEventTurnBegan ev) {
            if (!live) {
                return;
            }
            Player before = turnOf, now = turnOf = game.getPhaseHandler().getPlayerTurn();
            if (survive) {
                if (now == solver) {
                    survived = !solver.hasLost();
                    stop("the solver's turn began");
                }
            } else if (now == solver) {
                extraTurns += before == solver ? 1 : 0;
            } else if (now.getCardsIn(ZoneType.Library).isEmpty()) {
                drawing = true; // until 2026-12-23 it stopped here, and a player who had emptied the library had not won
            } else if (--turns <= 0) {
                stop("an opponent's turn began");
            }
        }

        @Subscribe
        public void onPhase(GameEventTurnPhase ev) {
            if (live && drawing && ev.phase() == PhaseType.MAIN1) {
                drawing = false;
                if (game.getPhaseHandler().getPlayerTurn() != solver) {
                    stop("an opponent lived through its draw");
                }
            }
        }

        @Subscribe
        public void onPriority(GameEventPlayerPriority ev) {
            if (live && solver.hasLost()) {
                stop("lost"); // the others' game is of no interest
            }
            if (live && GameTracker.clockMs() > deadlineMs + waited.getAsLong()) {
                stop("time");
            }
        }

        @Subscribe
        public void onShuffle(GameEventShuffle ev) {
            if (live) {
                shuffles++;
            }
        }

        @Subscribe
        public void onDamage(GameEventPlayerDamaged ev) {
            if (live && ev.target() != null) {
                JsonObject tally = ev.combat() ? combat : noncombat;
                String name = ev.target().getName();
                tally.addProperty(name, (tally.has(name) ? tally.get(name).getAsInt() : 0) + ev.amount());
            }
        }
    }

    /**
     * Plays a position. "state": the position; "solver": the seat to move, by place in "names"; "seed": the shuffles and coin
     * flips from here on. The state may say more: "goal": "survive" to the solver's next turn, where a puzzle is otherwise to
     * win before an opponent's turn begins, or at its draw from an empty library; "turns" ({@link Loader#turns}); "starting_life", if not 40; "opening",
     * what the player whose turn it is does first, unasked, before it passes (a spell of theirs is on the stack as the puzzle
     * begins). "lean": questions carry a key of the position instead of the board, for a search; "whole_keys": the text it is
     * made from. "tap_by_hand": the solver may tap its lands for mana one by one. "show_hands", "show_library": the solver is
     * told the opponents' hands and the order of its own library.
     */
    static JsonObject run(JsonObject cmd, BridgeProtocol protocol) {
        JsonObject saved = cmd.getAsJsonObject("state");
        long seed = cmd.has("seed") ? cmd.get("seed").getAsLong() : 1;
        int solverSeat = cmd.get("solver").getAsInt();
        MyRandom.setRandom(new CloneableRandom(seed));

        List<RegisteredPlayer> players = new ArrayList<>();
        List<LlmLobbyPlayer> lobbies = new ArrayList<>();
        for (JsonElement name : saved.getAsJsonArray("names")) {
            LlmLobbyPlayer lp = new LlmLobbyPlayer(name.getAsString(), Collections.emptySet(), protocol, players.size());
            RegisteredPlayer rp = new RegisteredPlayer(new Deck(name.getAsString()));
            rp.setStartingLife(saved.has("starting_life") ? saved.get("starting_life").getAsInt() : 40);
            rp.setStartingHand(0); // no cards to draw: the position brings them
            rp.setPlayer(lp);
            lobbies.add(lp);
            players.add(rp);
        }
        GameRules rules = new GameRules(GameType.Puzzle); // no mulligans; the rules of play are Commander's
        rules.setAppliedVariants(EnumSet.of(GameType.Commander));
        rules.setGamesPerMatch(1);
        Match match = new Match(rules, players, "puzzle");
        Game game = match.createGame();
        List<Player> seats = new ArrayList<>(game.getPlayers());
        Player solver = seats.get(solverSeat);
        long limitMs = 1000L * (cmd.has("timeout_seconds") ? cmd.get("timeout_seconds").getAsInt() : 120);
        long waitedAtStart = protocol.waitedMillis();
        boolean survive = saved.has("goal") && "survive".equals(saved.get("goal").getAsString());
        Referee referee = new Referee(game, solver, survive, Loader.turns(saved), GameTracker.clockMs() + limitMs, () -> protocol.waitedMillis() - waitedAtStart);
        game.subscribeToEvents(referee);
        lobbies.forEach(lp -> lp.getLastController().setMuted(true)); // what is asked while the cards are put back

        PositionKey.whole = cmd.has("whole_keys");
        PuzzleReplay earlier = cmd.has("lean") && cmd.get("lean").getAsBoolean() && !cmd.has("no_replay") ? PuzzleReplay.of(cmd.toString()) : null;

        LlmPlayerController.undone = false;
        LlmPlayerController.opener = null;
        JsonObject res = new JsonObject();
        res.addProperty("kind", "puzzle_result");
        String error = null;
        try {
            match.startGame(game, () -> {
                new Loader(saved).deal(game);
                LlmPlayerController pilot = lobbies.get(solverSeat).getLastController();
                if (cmd.has("show_hands") && cmd.get("show_hands").getAsBoolean()) {
                    seats.stream().filter(p -> p != solver).forEach(p -> pilot.tell(p.getCardsIn(ZoneType.Hand)));
                }
                if (cmd.has("show_library") && cmd.get("show_library").getAsBoolean()) {
                    seats.stream().filter(p -> p == solver || Loader.turns(saved) > 1).forEach(p -> pilot.tell(p.getCardsIn(ZoneType.Library)));
                }
                lobbies.forEach(lp -> {
                    lp.getLastController().setMuted(false);
                    lp.getLastController().offerEveryMana();
                    lp.getLastController().setLean(cmd.has("lean") && cmd.get("lean").getAsBoolean());
                    lp.getLastController().setWithBoard(cmd.has("with_board") && cmd.get("with_board").getAsBoolean());
                    lp.getLastController().replays(earlier);
                });
                if (cmd.has("tap_by_hand") && cmd.get("tap_by_hand").getAsBoolean()) {
                    pilot.tapByHand();
                }
                if (game.getPhaseHandler().getPhase() == PhaseType.UPKEEP) {
                    lobbies.forEach(lp -> lp.getLastController().askInUpkeep());
                }
                if (!cmd.has("lean")) {
                    JsonArray views = new JsonArray();
                    lobbies.forEach(lp -> views.add(lp.getLastController().view()));
                    res.add("views", views);
                }
                lobbies.forEach(lp -> lp.getLastController().skipLog());
                if (saved.has("opening")) {
                    List<String> plays = new ArrayList<>();
                    saved.getAsJsonArray("opening").forEach(play -> plays.add(play.getAsString()));
                    lobbies.get(seats.indexOf(game.getPhaseHandler().getPlayerTurn())).getLastController().opens(plays);
                }
                referee.turnOf = game.getPhaseHandler().getPlayerTurn();
                referee.live = true;
            });
        } catch (Throwable t) {
            t.printStackTrace(System.err);
            error = t.getClass().getSimpleName() + ": " + t.getMessage();
        }
        GameTracker.forget(game);
        forge.ai.AiCache.clear();
        for (LlmLobbyPlayer lp : lobbies) {
            if (error == null && lp.getLastController().unopened() != null) {
                error = "the opening was not played: " + lp.getLastController().unopened();
            }
        }
        if (error != null) {
            res.addProperty("error", error);
        }
        boolean won = referee.survived || referee.stopped == null && error == null && game.getOutcome() != null && !game.getOutcome().isDraw()
                && game.getOutcome().getWinningLobbyPlayer() == lobbies.get(solverSeat);
        res.addProperty("won", won);
        res.addProperty("ended", referee.stopped != null ? referee.stopped : won ? "won" : "lost");
        res.addProperty("shuffles", referee.shuffles);
        res.addProperty("extra_turns", referee.extraTurns);
        res.add("combat_damage", referee.combat);
        res.add("noncombat_damage", referee.noncombat);
        JsonObject out = new JsonObject();
        for (Player p : seats) {
            PlayerOutcome o = p.getOutcome();
            JsonObject po = new JsonObject();
            po.addProperty("life", p.getLife());
            if (o != null && o.lossState != null) {
                po.addProperty("lost", o.lossState.name());
                if (o.loseConditionSpell != null) {
                    po.addProperty("by", o.loseConditionSpell);
                }
            }
            if (o != null && o.altWinSourceName != null) {
                po.addProperty("won_by", o.altWinSourceName);
            }
            out.add(p.getName(), po);
        }
        res.add("players", out);
        JsonObject fallbacks = new JsonObject();
        for (LlmLobbyPlayer lp : lobbies) {
            lp.getLastController().getFallbackReasons().forEach((why, n) -> fallbacks.addProperty(lp.getName() + ": " + why, n));
        }
        res.add("fallback_reasons", fallbacks);
        if (cmd.has("include_log") && cmd.get("include_log").getAsBoolean()) {
            JsonArray log = new JsonArray();
            for (GameLogEntry entry : game.getGameLog().getAllEntries()) {
                if (entry.message() != null && !entry.message().isEmpty()) {
                    log.add(entry.message());
                }
            }
            res.add("log", log);
        }
        return res;
    }
}
