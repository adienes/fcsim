package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

/**
 * The learned evaluator: a conditional logit over the living players, P(i wins) = softmax_i(u(x_i)), with x_i player i's
 * {@link PositionFeatures} and u fitted on recorded games. Every seat uses the same u: nothing in it names a seat or a
 * deck. Two forms of u:
 * <ul>
 * <li>"gbm" (forge-bridge/eval/position-gbm.json, scripts/fit_search_eval_gbm.py): a sum of regression trees, monotone
 * in the features a player is never worse off for having more of. The file carries a few rows with the utility the
 * fitting library gave them, checked here on load.</li>
 * <li>linear (forge-bridge/eval/position-weights.json, scripts/fit_search_eval.py): sum_k w_k (x_k - m_k) / s_k.</li>
 * </ul>
 */
final class LearnedEval {
    final String[] features;
    /** For each model feature, its index in {@link PositionFeatures#NAMES}. */
    final int[] at;
    private final double[] mean;
    private final double[] scale;
    private final double[] weights;
    private final Tree[] trees;

    private LearnedEval(String[] features, double[] mean, double[] scale, double[] weights, Tree[] trees) {
        this.features = features;
        this.mean = mean;
        this.scale = scale;
        this.weights = weights;
        this.trees = trees;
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

    /** One regression tree: internal nodes 0.., a child below 0 is the leaf ~child; x goes left when x[f] <= threshold. */
    private record Tree(int[] feature, double[] threshold, int[] left, int[] right, double[] leaf) {
        double value(double[] x) {
            if (feature.length == 0) return leaf[0];
            int n = 0;
            while (true) {
                int next = x[feature[n]] <= threshold[n] ? left[n] : right[n];
                if (next < 0) return leaf[~next];
                n = next;
            }
        }
    }

    /** A weights file's content: {"kind": "gbm", "features", "trees", "check"} or {"features", "mean", "scale", "weights"}. */
    static LearnedEval fromJson(JsonObject o) {
        JsonArray f = o.getAsJsonArray("features");
        int d = f.size();
        String[] names = new String[d];
        for (int k = 0; k < d; k++) names[k] = f.get(k).getAsString();
        if (o.has("kind") && "gbm".equals(o.get("kind").getAsString())) {
            JsonArray tj = o.getAsJsonArray("trees");
            Tree[] trees = new Tree[tj.size()];
            for (int t = 0; t < trees.length; t++) {
                JsonObject j = tj.get(t).getAsJsonObject();
                Tree tree = new Tree(ints(j.getAsJsonArray("feature")), doubles(j.getAsJsonArray("threshold")),
                        ints(j.getAsJsonArray("left")), ints(j.getAsJsonArray("right")), doubles(j.getAsJsonArray("leaf")));
                for (int fi : tree.feature) {
                    if (fi < 0 || fi >= d) throw new IllegalArgumentException("evaluator tree " + t + " splits on feature " + fi);
                }
                trees[t] = tree;
            }
            LearnedEval e = new LearnedEval(names, null, null, null, trees);
            if (o.has("check")) {
                for (JsonElement el : o.getAsJsonArray("check")) {
                    JsonObject c = el.getAsJsonObject();
                    double got = e.modelUtility(doubles(c.getAsJsonArray("x")));
                    double want = c.get("u").getAsDouble();
                    if (Math.abs(got - want) > 1e-6 * Math.max(1, Math.abs(want))) {
                        throw new IllegalArgumentException("evaluator trees give " + got + " where the fit gave " + want);
                    }
                }
            }
            return e;
        }
        double[] mean = new double[d], scale = new double[d], w = new double[d];
        JsonArray m = o.getAsJsonArray("mean"), s = o.getAsJsonArray("scale"), ws = o.getAsJsonArray("weights");
        if (m.size() != d || s.size() != d || ws.size() != d) {
            throw new IllegalArgumentException("evaluator weights: features, mean, scale and weights differ in length");
        }
        for (int k = 0; k < d; k++) {
            mean[k] = m.get(k).getAsDouble();
            scale[k] = s.get(k).getAsDouble();
            if (scale[k] == 0) scale[k] = 1;
            w[k] = ws.get(k).getAsDouble();
        }
        return new LearnedEval(names, mean, scale, w, null);
    }

    private static int[] ints(JsonArray a) {
        int[] out = new int[a.size()];
        for (int i = 0; i < out.length; i++) out[i] = a.get(i).getAsInt();
        return out;
    }

    private static double[] doubles(JsonArray a) {
        double[] out = new double[a.size()];
        for (int i = 0; i < out.length; i++) out[i] = a.get(i).getAsDouble();
        return out;
    }

    /** The utility of one player's feature row (as {@link PositionFeatures#table} gives it). */
    double utility(double[] x) {
        double[] xm = new double[at.length];
        for (int k = 0; k < at.length; k++) xm[k] = x[at[k]];
        return modelUtility(xm);
    }

    /** Whether any feature used by this model inspects the contents (not just count) of a player's hand. */
    boolean usesHandContents() {
        for (String f : features) {
            if ("mana_next".equals(f) || "castable_next".equals(f) || "instants_in_hand".equals(f)) {
                return true;
            }
        }
        return false;
    }

    /** The utility of a row of the model's own features, in {@link #features} order. */
    private double modelUtility(double[] xm) {
        double u = 0;
        if (trees != null) {
            for (Tree t : trees) u += t.value(xm);
            return u;
        }
        for (int k = 0; k < weights.length; k++) {
            u += weights[k] * (xm[k] - mean[k]) / scale[k];
        }
        return u;
    }
}
