package fcsim.forge;

import com.google.gson.JsonObject;

/**
 * The budget and the evaluator of the search pilot, the same for every seat of a game. The budget is counted in rollouts,
 * not in time, so a game plays the same way however busy the machine is; the wall-clock caps only guard against a
 * runaway rollout and are counted whenever they fire.
 */
final class SearchConfig {
    /** C: candidates compared at one decision (the heuristic's own choice first). */
    int maxCandidates = 8;
    /** R: rollouts per candidate. Every candidate is played on the same R seeds (common random numbers). */
    int rolloutsPerCandidate = 4;
    /**
     * Softmax temperature, in evaluator points, turning each player's score into a probability of winning. Fitted on
     * the end-of-turn scores of five all-search games (155 turns): no temperature predicted the winner better than a
     * uniform guess, and at 400 the softmax saturated (the median spread between seats is about 1500 points), so a
     * seat far behind saw 0 for every line. At 2000 the value is close to linear in the seat's lead over the table,
     * which still ranks the lines.
     */
    double temperature = 2000;
    /**
     * How a rollout's end is judged: the learned evaluator ({@link LearnedEval}, weights fitted on recorded games) when
     * weights were given, else Forge's GameStateEvaluator and a softmax at {@link #temperature}.
     */
    LearnedEval learned;
    /**
     * The floor: the gain in this seat's probability of winning, over the heuristic's own choice and paired seed by seed,
     * that a candidate's lower confidence bound (at {@link #z}) must exceed to replace it. With z = 0 the bound is the mean,
     * and the floor is a fixed margin.
     */
    double margin = 0;
    /**
     * The confidence of the override, as a normal quantile: a candidate replaces the heuristic's choice when its mean
     * gain minus t * SE is above the floor (Student's t at this level, SearchRace). 0 compares the mean with the floor.
     */
    double z = 0;
    /**
     * Seeds a decision may use in all: past the first {@link #rolloutsPerCandidate}, only the heuristic's choice and the
     * challengers still unresolved are played on more seeds, until each is resolved. At most R (the default), none.
     */
    int maxRollouts = 0;
    /** Unresolved challengers played on each extra seed, the most promising first. */
    int contenders = 2;
    /**
     * How far a rollout plays before it is judged, in rounds: to the end of this turn (0), or on through every seat's
     * whole turns until the deciding seat's next turn is the one to come (1: the full round, so what the opponents do
     * on their turns, the crack-back included, is seen), and so on, judged at the cleanup of the last turn played.
     * Longer sees more of what a play does, at the cost of time and of more of the heuristic's own play in the result.
     */
    int horizon = 0;
    /** Extra turns the active player is owed are played out before a rollout is judged, up to this many. */
    int extraTurns = 3;
    /** Evaluator points per extra turn a player has coming when a rollout ends (Forge's evaluator only). */
    double extraTurnValue = 300;
    /** Which decisions besides priority plays and attacks are searched: the modes and targets of a play ... */
    boolean searchChoices = true;
    /** ... a "you may cast" offer (a Play effect) ... */
    boolean searchOffers = true;
    /** ... the "you may" of an optional trigger ... */
    boolean searchTriggers = true;
    /** ... blocks ... */
    boolean searchBlocks = true;
    /** ... and mulligans: keeping a hand or not, and which cards go to the bottom (off by default: slow 3-turn rollouts). */
    boolean searchMulligans = false;
    /**
     * How far a mulligan rollout plays before it is judged: through the deciding seat's this-many-th turn (every seat's
     * whole turns, from the first player's first), long enough for a hand to show what it does.
     */
    int mulliganTurns = 3;
    /** Seeds every mulligan candidate is played on first (a hand's worth is noisier than a play's). */
    int mulliganRollouts = 4;
    /** Seeds a mulligan decision may use in all, past the first, for the candidates still unresolved. */
    int mulliganMaxRollouts = 12;
    /** Targets tried for a targeted play's first targeting part, best first by a cheap pre-score. */
    int targetsPerPlay = 2;
    /** Plays the heuristic AI makes per main phase in a rollout. */
    int maxPlaysPerMain = 8;
    /** Searched decisions per seat per turn; past it the heuristic decides alone (counted). */
    int maxSearchesPerTurn = 40;
    /** Safety cap on one decision; past it completed rollouts are scored (or heuristic stands if none finished). */
    long decisionCapMs = 25_000;
    /** Safety cap on one rollout, checked between steps; past it the rollout is a failure (counted). */
    long rolloutCapMs = 5_000;
    /** Forge's own per-decision AI timeout inside a rollout copy. */
    int copyAiTimeoutSeconds = 2;
    /** Tactical priority gating: stateful pass latches, low-yield empty-stack phase gating (keeping UPKEEP), empty-hand fast-path. */
    boolean tacticalGating = true;
    /** Reuse seed r=0 value when r=0 touched no RNG or hidden info and no opponent could respond. */
    boolean skipDeterministicRollouts = true;
    /** Greedily cast free PlayEffect offers inside rollouts so MAIN1 search values free-cast engines (e.g. Gandalf). */
    boolean rolloutPlayOffers = true;
    /** Search new targets for spell copies (chooseNewTargetsForCopy, e.g. Alania + Narset's Reversal). */
    boolean searchCopyTargets = true;
    /** Propose bounded X-value candidates for unapproved mana-X spells instead of unconditionally skipping them. */
    boolean searchXSpells = true;
    /** Anti-kingmaking survivability tie-breaker epsilon when win probability is near zero (0 disables). */
    double survivalTieBreaker = 0.005;
    /** The game seed, from which every rollout seed is derived. */
    long seed;

    static SearchConfig fromJson(JsonObject o, long seed) {
        SearchConfig c = new SearchConfig();
        c.seed = seed;
        if (o == null) {
            return c;
        }
        if (o.has("candidates")) c.maxCandidates = Math.max(1, o.get("candidates").getAsInt());
        if (o.has("rollouts")) c.rolloutsPerCandidate = Math.max(1, o.get("rollouts").getAsInt());
        if (o.has("temperature")) c.temperature = o.get("temperature").getAsDouble();
        if (o.has("margin")) c.margin = o.get("margin").getAsDouble();
        if (o.has("z")) c.z = Math.max(0, o.get("z").getAsDouble());
        if (o.has("max_rollouts")) c.maxRollouts = Math.max(0, o.get("max_rollouts").getAsInt());
        if (o.has("contenders")) c.contenders = Math.max(1, o.get("contenders").getAsInt());
        if (o.has("horizon")) c.horizon = Math.max(0, o.get("horizon").getAsInt());
        if (o.has("extra_turns")) c.extraTurns = Math.max(0, o.get("extra_turns").getAsInt());
        if (o.has("eval_weights") && !"forge".equals(o.has("evaluator") ? o.get("evaluator").getAsString() : "learned")) {
            c.learned = LearnedEval.fromJson(o.getAsJsonObject("eval_weights"));
        }
        if (o.has("extra_turn_value")) c.extraTurnValue = o.get("extra_turn_value").getAsDouble();
        if (o.has("decisions")) {
            java.util.Set<String> d = new java.util.HashSet<>();
            for (String s : o.get("decisions").getAsString().split(",")) {
                d.add(s.trim());
            }
            boolean all = d.contains("all");
            c.searchChoices = all || d.contains("choices");
            c.searchOffers = all || d.contains("offers");
            c.searchTriggers = all || d.contains("triggers");
            c.searchBlocks = all || d.contains("blocks");
            c.searchMulligans = all || d.contains("mulligans");
            c.searchCopyTargets = c.searchChoices || d.contains("copy");
        }
        if (o.has("mulligan_turns")) c.mulliganTurns = Math.max(1, o.get("mulligan_turns").getAsInt());
        if (o.has("mulligan_rollouts")) c.mulliganRollouts = Math.max(2, o.get("mulligan_rollouts").getAsInt());
        if (o.has("mulligan_max_rollouts")) c.mulliganMaxRollouts = Math.max(0, o.get("mulligan_max_rollouts").getAsInt());
        if (o.has("targets")) c.targetsPerPlay = Math.max(1, o.get("targets").getAsInt());
        if (o.has("max_plays_per_main")) c.maxPlaysPerMain = o.get("max_plays_per_main").getAsInt();
        if (o.has("max_searches_per_turn")) c.maxSearchesPerTurn = o.get("max_searches_per_turn").getAsInt();
        if (o.has("decision_cap_ms")) c.decisionCapMs = o.get("decision_cap_ms").getAsLong();
        if (o.has("rollout_cap_ms")) c.rolloutCapMs = o.get("rollout_cap_ms").getAsLong();
        if (o.has("copy_ai_timeout_seconds")) c.copyAiTimeoutSeconds = o.get("copy_ai_timeout_seconds").getAsInt();
        if (o.has("tactical_gating")) c.tacticalGating = o.get("tactical_gating").getAsBoolean();
        if (o.has("skip_deterministic_rollouts")) c.skipDeterministicRollouts = o.get("skip_deterministic_rollouts").getAsBoolean();
        if (o.has("rollout_play_offers")) c.rolloutPlayOffers = o.get("rollout_play_offers").getAsBoolean();
        if (o.has("copy_targets")) c.searchCopyTargets = o.get("copy_targets").getAsBoolean();
        if (o.has("search_x_spells")) c.searchXSpells = o.get("search_x_spells").getAsBoolean();
        if (o.has("survival_tie_breaker")) c.survivalTieBreaker = Math.max(0, o.get("survival_tie_breaker").getAsDouble());
        return c;
    }

    JsonObject toJson() {
        JsonObject o = new JsonObject();
        o.addProperty("candidates", maxCandidates);
        o.addProperty("rollouts", rolloutsPerCandidate);
        o.addProperty("evaluator", learned != null ? "learned" : "forge");
        if (learned != null) o.addProperty("eval_features", learned.features.length);
        o.addProperty("temperature", temperature);
        o.addProperty("margin", margin);
        o.addProperty("z", z);
        o.addProperty("max_rollouts", Math.max(rolloutsPerCandidate, maxRollouts));
        o.addProperty("contenders", contenders);
        o.addProperty("horizon", horizon);
        o.addProperty("extra_turn_value", extraTurnValue);
        o.addProperty("max_plays_per_main", maxPlaysPerMain);
        o.addProperty("extra_turns", extraTurns);
        java.util.List<String> d = new java.util.ArrayList<>();
        if (searchChoices) d.add("choices");
        if (searchOffers) d.add("offers");
        if (searchTriggers) d.add("triggers");
        if (searchBlocks) d.add("blocks");
        if (searchMulligans) d.add("mulligans");
        o.addProperty("decisions", d.isEmpty() ? "none" : String.join(",", d));
        o.addProperty("targets", targetsPerPlay);
        o.addProperty("mulligan_turns", mulliganTurns);
        o.addProperty("mulligan_rollouts", mulliganRollouts);
        o.addProperty("mulligan_max_rollouts", Math.max(mulliganRollouts, mulliganMaxRollouts));
        o.addProperty("max_searches_per_turn", maxSearchesPerTurn);
        o.addProperty("decision_cap_ms", decisionCapMs);
        o.addProperty("rollout_cap_ms", rolloutCapMs);
        o.addProperty("copy_ai_timeout_seconds", copyAiTimeoutSeconds);
        o.addProperty("tactical_gating", tacticalGating);
        o.addProperty("skip_deterministic_rollouts", skipDeterministicRollouts);
        o.addProperty("rollout_play_offers", rolloutPlayOffers);
        o.addProperty("copy_targets", searchCopyTargets);
        o.addProperty("search_x_spells", searchXSpells);
        o.addProperty("survival_tie_breaker", survivalTieBreaker);
        return o;
    }
}
