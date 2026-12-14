package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

/**
 * The learned evaluator: a conditional logit over the living players, P(i wins) = softmax_i(sum_k w_k (x_ik - m_k) / s_k),
 * with x_i player i's {@link PositionFeatures} and the weights fitted on recorded games (scripts/fit_search_eval.py,
 * forge-bridge/eval/position-weights.json). Every seat uses the same weights: nothing in them names a seat or a deck.
 */
final class LearnedEval {
    final String[] features;
    /** For each model feature, its index in {@link PositionFeatures#NAMES}. */
    final int[] at;
    final double[] mean;
    final double[] scale;
    final double[] weights;

    private LearnedEval(String[] features, double[] mean, double[] scale, double[] weights) {
        this.features = features;
        this.mean = mean;
        this.scale = scale;
        this.weights = weights;
        this.at = new int[features.length];
        for (int k = 0; k < features.length; k++) {
            at[k] = indexOfName(features[k]);
        }
    }

    private static int indexOfName(String name) {
        for (int i = 0; i < PositionFeatures.NAMES.length; i++) {
            if (PositionFeatures.NAMES[i].equals(name)) return i;
        }
        throw new IllegalArgumentException("the evaluator weights name a feature the bridge does not compute: " + name);
    }

    /** The weights file's content: {"features": [...], "mean": [...], "scale": [...], "weights": [...]}. */
    static LearnedEval fromJson(JsonObject o) {
        JsonArray f = o.getAsJsonArray("features");
        int d = f.size();
        String[] names = new String[d];
        double[] mean = new double[d], scale = new double[d], w = new double[d];
        JsonArray m = o.getAsJsonArray("mean"), s = o.getAsJsonArray("scale"), ws = o.getAsJsonArray("weights");
        if (m.size() != d || s.size() != d || ws.size() != d) {
            throw new IllegalArgumentException("evaluator weights: features, mean, scale and weights differ in length");
        }
        for (int k = 0; k < d; k++) {
            names[k] = f.get(k).getAsString();
            mean[k] = m.get(k).getAsDouble();
            scale[k] = s.get(k).getAsDouble();
            if (scale[k] == 0) scale[k] = 1;
            w[k] = ws.get(k).getAsDouble();
        }
        return new LearnedEval(names, mean, scale, w);
    }

    /** The utility w . x of one player's feature row (as {@link PositionFeatures#table} gives it). */
    double utility(double[] x) {
        double u = 0;
        for (int k = 0; k < weights.length; k++) {
            u += weights[k] * (x[at[k]] - mean[k]) / scale[k];
        }
        return u;
    }
}
