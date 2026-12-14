package fcsim.forge;

import com.google.common.eventbus.Subscribe;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import forge.ai.simulation.GameStateEvaluator;
import forge.game.Game;
import forge.game.event.GameEventTurnBegan;
import forge.game.event.GameEventTurnPhase;
import forge.game.phase.PhaseType;
import forge.game.player.Player;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Writes down every player's {@link PositionFeatures} at the start of each turn's cleanup step, the moment a search
 * rollout stops and is evaluated, and once more when the game ends. With the game's winner these are the data the
 * learned evaluator is fitted on. It only watches the game, so it works whoever controls the seats. Each row also keeps
 * Forge's own {@link GameStateEvaluator} score of each player, so the learned evaluator can be compared with it.
 */
final class PositionRecorder {
    private final Game game;
    private final JsonArray rows = new JsonArray();
    private final Map<String, Integer> turnsTaken = new HashMap<>();
    private int round = 0;
    private int lastTurnRecorded = -1;
    private final GameStateEvaluator gse = new GameStateEvaluator();

    PositionRecorder(Game game) {
        this.game = game;
    }

    @Subscribe
    public void onTurnBegan(GameEventTurnBegan ev) {
        String owner = ev.turnOwner() != null ? ev.turnOwner().getName() : "";
        int t = turnsTaken.merge(owner, 1, Integer::sum);
        round = Math.max(round, t);
    }

    @Subscribe
    public void onTurnPhase(GameEventTurnPhase ev) {
        if (ev.phase() != PhaseType.CLEANUP || game.isGameOver()) return;
        int turn = game.getPhaseHandler().getTurn();
        if (turn == lastTurnRecorded) return; // a second cleanup step in the same turn
        lastTurnRecorded = turn;
        record(game.getPhaseHandler().getPlayerTurn(), false);
    }

    /** The last row: the game as it ended. */
    void finish() {
        record(game.getPhaseHandler().getPlayerTurn(), true);
    }

    private void record(Player active, boolean last) {
        try {
            double[][] f = PositionFeatures.table(game, active);
            List<Player> players = game.getRegisteredPlayers();
            JsonObject row = new JsonObject();
            row.addProperty("turn", game.getPhaseHandler().getTurn());
            row.addProperty("round", round);
            row.addProperty("active", active != null ? SearchEval.indexOf(game, active) : -1);
            if (last) row.addProperty("final", true);
            JsonArray feats = new JsonArray();
            JsonArray scores = new JsonArray();
            for (int i = 0; i < players.size(); i++) {
                if (f[i] == null) {
                    feats.add(com.google.gson.JsonNull.INSTANCE);
                    scores.add(com.google.gson.JsonNull.INSTANCE);
                    continue;
                }
                JsonArray a = new JsonArray();
                for (double v : f[i]) a.add(Math.round(v * 10000) / 10000.0);
                feats.add(a);
                scores.add(last ? 0 : gse.getScoreForGameState(game, players.get(i)).value);
            }
            row.add("f", feats);
            row.add("gse", scores);
            rows.add(row);
        } catch (RuntimeException e) {
            System.err.println("[fcsim-bridge] position not recorded: " + e);
        }
    }

    JsonObject toJson() {
        JsonObject o = new JsonObject();
        JsonArray names = new JsonArray();
        for (String s : PositionFeatures.NAMES) names.add(s);
        o.add("features", names);
        JsonArray seats = new JsonArray();
        for (Player p : game.getRegisteredPlayers()) seats.add(p.getName());
        o.add("seats", seats);
        o.add("rows", rows);
        return o;
    }
}
