package fcsim.forge;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

/**
 * The search's rule for one decision: which candidates get more rollouts, and whether a candidate replaces the
 * heuristic's own choice (candidate 0).
 *
 * <p>Every candidate is played on the same seeds (common random numbers), so each challenger is judged by its gain over
 * candidate 0 seed by seed. A challenger replaces candidate 0 when the lower confidence bound of that gain, mean - t * SE,
 * is above a floor. Here t is Student's t at the one-sided level of z, on the pairs' degrees of freedom. Many rollouts to
 * the end of a turn come out the same on every seed, so their gains are exact: then SE is 0 and any gain above the floor
 * counts. A fixed margin turned those down: the evaluator's right choices on cards and tempo (a land drop, a creature
 * deployed) lead by 0.003, below the old 0.01 margin.
 *
 * <p>A challenger still unresolved (its upper bound is above the floor and above the best mean among those already shown
 * better, but its lower bound is not above the floor) gets more seeds, the leading few by upper bound first, together
 * with candidate 0. A decision whose challengers are all resolved stops early. The candidate taken is the one with the
 * highest mean gain among those shown better, else candidate 0.
 */
final class SearchRace {
    private SearchRace() {}

    /** One challenger's paired gain over candidate 0: mean, standard error, the pairs it rests on, and its bounds. */
    record Gain(int index, double mean, double se, int pairs, double lower, double upper) {}

    /**
     * The paired gains of candidates 1..n-1 over candidate 0 on the seeds both were played on ({@code val[i][r]}, NaN
     * where not played or failed), with bounds at {@code z}. With fewer than {@code need} pairs a challenger is left out;
     * with fewer than two pairs its standard error is unknown, so its bounds are infinite.
     */
    static List<Gain> gains(double[][] val, double z, int need) {
        List<Gain> out = new ArrayList<>();
        for (int i = 1; i < val.length; i++) {
            int k = 0;
            double s = 0;
            double ss = 0;
            for (int r = 0; r < val[i].length && r < val[0].length; r++) {
                if (!Double.isNaN(val[i][r]) && !Double.isNaN(val[0][r])) {
                    double d = val[i][r] - val[0][r];
                    s += d;
                    ss += d * d;
                    k++;
                }
            }
            if (k < Math.max(1, need)) {
                continue;
            }
            double mean = s / k;
            double se = k < 2 ? Double.NaN : Math.sqrt(Math.max(0, (ss - k * mean * mean) / (k - 1)) / k);
            double t = studentT(z, k - 1);
            double lower = Double.isNaN(se) ? (z <= 0 ? mean : Double.NEGATIVE_INFINITY) : mean - t * se;
            double upper = Double.isNaN(se) ? (z <= 0 ? mean : Double.POSITIVE_INFINITY) : mean + t * se;
            out.add(new Gain(i, mean, se, k, lower, upper));
        }
        return out;
    }

    /** The challenger to take: the highest mean gain among those whose lower bound is above the floor; -1 for none. */
    static int choice(List<Gain> gains, double floor) {
        Gain best = null;
        for (Gain g : gains) {
            if (g.lower() > floor && (best == null || g.mean() > best.mean())) {
                best = g;
            }
        }
        return best == null ? -1 : best.index();
    }

    /**
     * The challengers that get the next seed, at most {@code max}, highest upper bound first: those not yet shown better
     * whose upper bound is above the floor and above the mean of the current choice. Empty when the decision is resolved.
     */
    static List<Integer> contenders(List<Gain> gains, double floor, int max) {
        int chosen = choice(gains, floor);
        double bar = floor;
        for (Gain g : gains) {
            if (g.index() == chosen) {
                bar = Math.max(bar, g.mean());
            }
        }
        List<Gain> open = new ArrayList<>();
        for (Gain g : gains) {
            if (g.index() != chosen && !(g.lower() > floor && g.mean() <= bar) && g.upper() > bar) {
                open.add(g);
            }
        }
        open.sort(Comparator.comparingDouble(Gain::upper).reversed().thenComparingInt(Gain::index));
        List<Integer> out = new ArrayList<>();
        for (int j = 0; j < open.size() && j < max; j++) {
            out.add(open.get(j).index());
        }
        return out;
    }

    /**
     * Student's t quantile at the one-sided level of the normal quantile {@code z}, on {@code df} degrees of freedom
     * (Cornish-Fisher expansion: 1.81 for z = 1 and one degree of freedom, against 1.84 exactly; 1.32 for two). For df < 1
     * there is no estimate of the spread, and z itself is returned.
     */
    static double studentT(double z, int df) {
        if (z <= 0 || df < 1) {
            return Math.max(0, z);
        }
        double v = df;
        double z3 = z * z * z;
        double z5 = z3 * z * z;
        double z7 = z5 * z * z;
        return z + (z3 + z) / (4 * v) + (5 * z5 + 16 * z3 + 3 * z) / (96 * v * v)
                + (3 * z7 + 19 * z5 + 17 * z3 - 15 * z) / (384 * v * v * v);
    }
}
