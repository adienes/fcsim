package fcsim.forge;

import forge.ai.simulation.GameStateEvaluator;
import forge.game.Game;
import forge.game.player.Player;

import java.util.List;

/**
 * The search pilot's evaluation: a probability of winning for every player (max-n), not one score for the seat that
 * decides. By default the probabilities come from the learned evaluator ({@link LearnedEval}): each living player's
 * {@link PositionFeatures} weighed by weights fitted on who won recorded games, and a softmax over the living. The older
 * path scores each living player from its own side with Forge's {@link GameStateEvaluator}, plus a fixed value per extra
 * turn it has coming, and a softmax at a temperature. A finished game gives everything to its winner. A seat then picks
 * what is best for itself, which is what makes the seats turn on whoever is ahead, as players at a real table do.
 */
final class SearchEval {
    private SearchEval() {}

    /**
     * @param scores      each player's score (ignored for players not alive)
     * @param alive       which players are still in the game
     * @param winner      the index of the winner of a finished game, or -1
     * @param temperature softmax temperature, in score points
     * @return probabilities, summing to 1 over the living players (or the winner alone); 0 for the eliminated
     */
    static double[] probabilities(double[] scores, boolean[] alive, int winner, double temperature) {
        int n = scores.length;
        double[] p = new double[n];
        if (winner >= 0) {
            p[winner] = 1;
            return p;
        }
        double max = Double.NEGATIVE_INFINITY;
        int living = 0;
        for (int i = 0; i < n; i++) {
            if (alive[i]) {
                max = Math.max(max, scores[i]);
                living++;
            }
        }
        if (living == 0) {
            return p;
        }
        double t = temperature > 0 ? temperature : 1;
        double sum = 0;
        for (int i = 0; i < n; i++) {
            if (alive[i]) {
                p[i] = Math.exp((scores[i] - max) / t);
                sum += p[i];
            }
        }
        for (int i = 0; i < n; i++) {
            p[i] /= sum;
        }
        return p;
    }

    /** Every registered player's score in this game (NaN for the eliminated), in registration order. */
    static double[] scores(Game game, double extraTurnValue) {
        List<Player> players = game.getRegisteredPlayers();
        double[] s = new double[players.size()];
        GameStateEvaluator eval = new GameStateEvaluator();
        for (int i = 0; i < players.size(); i++) {
            Player p = players.get(i);
            if (!p.isInGame()) {
                s[i] = Double.NaN;
                continue;
            }
            s[i] = eval.getScoreForGameState(game, p).value
                    + extraTurnValue * game.getPhaseHandler().getExtraTurnForPlayer(p);
        }
        return s;
    }

    /** The probability vector of a game as it stands, in registration order. */
    static double[] evaluate(Game game, SearchConfig cfg) {
        return evaluate(game, cfg, -1, null);
    }

    /**
     * The probability vector of a game as it stands, in registration order, with an optional additive
     * {@link DeckBrain} synergy utility bonus for {@code brainSeat} (never distorting {@link PositionFeatures}).
     */
    static double[] evaluate(Game game, SearchConfig cfg, int brainSeat, DeckBrain brain) {
        List<Player> players = game.getRegisteredPlayers();
        int n = players.size();
        boolean[] alive = new boolean[n];
        int winner = -1;
        if (game.isGameOver()) {
            int winners = 0;
            for (int i = 0; i < n; i++) {
                if (players.get(i).hasWon()) {
                    winner = i;
                    winners++;
                }
            }
            if (winners != 1) {
                // a draw: whoever had not lost shares it
                winner = -1;
                double[] p = new double[n];
                int left = 0;
                for (int i = 0; i < n; i++) {
                    if (!players.get(i).hasLost()) {
                        left++;
                    }
                }
                for (int i = 0; i < n && left > 0; i++) {
                    if (!players.get(i).hasLost()) {
                        p[i] = 1.0 / left;
                    }
                }
                return p;
            }
            return probabilities(new double[n], alive, winner, cfg.temperature);
        }
        double bonus = (brain != null && !brain.synergyWeights.isEmpty()
                && brainSeat >= 0 && brainSeat < n && players.get(brainSeat).isInGame())
                ? brain.evaluateSynergyUtility(game, players.get(brainSeat))
                : 0.0;
        if (cfg.learned != null) {
            return learned(game, cfg.learned, brainSeat, bonus);
        }
        double[] s = scores(game, cfg.extraTurnValue);
        for (int i = 0; i < n; i++) {
            alive[i] = !Double.isNaN(s[i]);
        }
        if (bonus != 0.0 && brainSeat >= 0 && brainSeat < n && alive[brainSeat]) {
            double t = cfg.temperature > 0 ? cfg.temperature : 1.0;
            s[brainSeat] += bonus * t;
        }
        return probabilities(s, alive, -1, cfg.temperature);
    }

    /** The learned evaluator's probabilities for a game still going, in registration order. */
    static double[] learned(Game game, LearnedEval model) {
        return learned(game, model, null, -1, 0.0);
    }

    /** Learned probabilities from {@code viewer}'s visible information (never peeking at hidden opponent hands). */
    static double[] learned(Game game, LearnedEval model, Player viewer) {
        return learned(game, model, viewer, -1, 0.0);
    }

    static double[] learned(Game game, LearnedEval model, int bonusSeat, double bonus) {
        return learned(game, model, null, bonusSeat, bonus);
    }

    static double[] learned(Game game, LearnedEval model, Player viewer, int bonusSeat, double bonus) {
        double[][] f = PositionFeatures.table(game, game.getPhaseHandler().getPlayerTurn(), viewer);
        double[] u = new double[f.length];
        boolean[] alive = new boolean[f.length];
        for (int i = 0; i < f.length; i++) {
            alive[i] = f[i] != null;
            u[i] = alive[i] ? model.utility(f[i]) : 0;
        }
        if (bonus != 0.0 && bonusSeat >= 0 && bonusSeat < u.length && alive[bonusSeat]) {
            u[bonusSeat] += bonus;
        }
        return probabilities(u, alive, -1, 1.0);
    }

    /**
     * Anti-kingmaking survivability nudge for a single seat's rollout utility: when the game is still going and
     * {@code winProb} is near zero ({@code < 0.10}), adds a small smooth bonus for staying alive with higher life and
     * board presence ({@code U = P(win) + eps * weight(P(win)) * aliveAndBoard}), strictly monotone in {@code winProb}
     * for a fixed board. Finished games, eliminated seats, and competitive positions ({@code winProb >= 0.10}) return
     * {@code winProb} unchanged.
     */
    static double withSurvivalTieBreaker(Game game, Player me, double winProb, double eps) {
        if (eps <= 0 || game.isGameOver() || me == null || !me.isInGame() || winProb >= 0.10) {
            return winProb;
        }
        double lifeScore = Math.min(1.0, Math.max(0.0, me.getLife()) / 40.0);
        int permanents = me.getCardsIn(forge.game.zone.ZoneType.Battlefield).size();
        int hand = me.getCardsIn(forge.game.zone.ZoneType.Hand).size();
        double boardScore = Math.min(1.0, (permanents + hand) / 20.0);
        double aliveAndBoard = 0.5 * lifeScore + 0.5 * boardScore;
        double weight = Math.max(0.0, 1.0 - winProb / 0.10);
        // Clamp eps so dU/d(winProb) = 1 - (eps/0.10)*aliveAndBoard stays strictly positive.
        double safeEps = Math.min(eps, 0.05);
        return Math.min(0.999999, winProb + safeEps * weight * aliveAndBoard);
    }

    /** The index of this player among the game's registered players (copies keep player ids). */
    static int indexOf(Game game, Player p) {
        List<Player> players = game.getRegisteredPlayers();
        for (int i = 0; i < players.size(); i++) {
            if (players.get(i).getId() == p.getId()) {
                return i;
            }
        }
        return -1;
    }
}
