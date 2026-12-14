package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import forge.LobbyPlayer;
import forge.ai.AiCostDecision;
import forge.ai.AiPlayDecision;
import forge.ai.ComputerUtilAbility;
import forge.ai.ComputerUtilCost;
import forge.ai.PlayerControllerAi;
import forge.ai.simulation.GameSimulator;
import forge.ai.simulation.HiddenInfoShuffler;
import forge.game.Game;
import forge.game.GameEntity;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.combat.Combat;
import forge.game.combat.CombatUtil;
import forge.game.cost.Cost;
import forge.game.cost.CostPart;
import forge.game.cost.CostPartMana;
import forge.game.phase.PhaseHandler;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.TargetRestrictions;
import forge.game.zone.ZoneType;
import forge.util.AITimeoutTracker;
import forge.util.MyRandom;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;

/**
 * The search pilot: the same program in every seat. It searches two kinds of decision, which play to make (or to pass)
 * whenever it has priority, and which attack to declare; every other decision (targets, modes, blocks, triggers,
 * mulligans) is Forge's heuristic AI's, the same for every seat.
 * <p>
 * A searched decision compares at most C candidates, the heuristic's own choice first. Each is played in R copies of
 * the game, the same R seeds for every candidate, each copy re-dealing the cards this seat cannot see (no peeking).
 * After the candidate the heuristic AI plays every seat to the end of the current turn, and the position is scored as a
 * probability of winning for every player ({@link SearchEval}). The seat takes the candidate with its own best mean.
 * Everything is derived from the game seed, so a game plays the same way however busy the machine is; the wall-clock
 * caps only stop a runaway, and are counted whenever they fire.
 */
public final class SearchPlayerController extends PlayerControllerAi {
    private static final long HIDDEN_INFO_SALT = 0x2545F4914F6CDD1DL;

    private final Game game;
    private final SearchConfig cfg;
    private final int seatIndex;
    final Stats stats = new Stats();

    private int decisionCounter;
    private int searchesThisTurn;
    private int turnOfSearchCount = -1;
    /** Plays chosen by the search that did not change the game: not offered again while it stays the same. */
    private final Set<String> failedInState = new HashSet<>();
    private String lastStateKey = "";
    private String lastChosenKey;
    private int scoreSampleTurn = -1;
    /** The last searched decision: each candidate's label and mean value for this seat, and the one taken (for probes). */
    JsonObject lastDecision;

    SearchPlayerController(Game game, Player p, LobbyPlayer lp, SearchConfig cfg, int seatIndex) {
        super(game, p, lp);
        this.game = game;
        this.cfg = cfg;
        this.seatIndex = seatIndex;
    }

    private boolean inCopy() {
        return game == null || game.isSimulationCopy() || game.isGameOver();
    }

    // ---- What is searched ---------------------------------------------------------------------------------------

    @Override
    public List<SpellAbility> chooseSpellAbilityToPlay() {
        if (inCopy()) {
            return super.chooseSpellAbilityToPlay();
        }
        syncState();
        sampleScores();
        List<SpellAbility> heuristic = super.chooseSpellAbilityToPlay();
        if (heuristic != null && heuristic.size() > 1) {
            stats.unsearched++;
            return heuristic;
        }
        SpellAbility h = heuristic == null || heuristic.isEmpty() ? null : heuristic.get(0);
        List<Candidate> cands = priorityCandidates(h);
        if (cands.size() < 2) {
            stats.single++;
            return heuristic;
        }
        if (searchesThisTurn >= cfg.maxSearchesPerTurn) {
            stats.cappedTurns++;
            return heuristic;
        }
        searchesThisTurn++;
        int best = search(cands, false);
        if (best <= 0) {
            return heuristic;
        }
        Candidate c = cands.get(best);
        if (c.isPass()) {
            return null;
        }
        if (c.approved) {
            try {
                getAi().canPlaySa(c.sa); // the targets and choices it approved the play with, for the play itself
            } catch (RuntimeException ignored) {
                // played as it stands
            }
        }
        lastChosenKey = saKey(c.sa);
        List<SpellAbility> out = new ArrayList<>();
        out.add(c.sa);
        return out;
    }

    @Override
    public void declareAttackers(Player attacker, Combat combat) {
        super.declareAttackers(attacker, combat);
        if (inCopy() || !player.equals(attacker)) {
            return;
        }
        Map<Card, GameEntity> heuristic = planOf(combat);
        List<Candidate> cands = attackCandidates(attacker, heuristic);
        if (cands.size() < 2) {
            stats.single++;
            return;
        }
        int best = search(cands, true);
        if (best <= 0) {
            return;
        }
        combat.clearAttackers();
        for (Map.Entry<Card, GameEntity> e : cands.get(best).attack.entrySet()) {
            if (CombatUtil.canAttack(e.getKey(), e.getValue())) {
                combat.addAttacker(e.getKey(), e.getValue());
            }
        }
        if (!CombatUtil.validateAttackers(combat)) {
            combat.clearAttackers();
            for (Map.Entry<Card, GameEntity> e : heuristic.entrySet()) {
                combat.addAttacker(e.getKey(), e.getValue());
            }
            stats.fallback("attack broke a rule across creatures");
        }
    }

    // ---- Candidates ----------------------------------------------------------------------------------------------

    static final class Candidate {
        final SpellAbility sa;            // a play; null for pass (priority) or for an attack
        final Map<Card, GameEntity> attack; // an attack plan; null for priority candidates
        final boolean approved;           // the heuristic approved the play (and set its targets)
        final String label;

        private Candidate(SpellAbility sa, Map<Card, GameEntity> attack, boolean approved, String label) {
            this.sa = sa;
            this.attack = attack;
            this.approved = approved;
            this.label = label;
        }

        static Candidate pass() {
            return new Candidate(null, null, false, "pass");
        }

        static Candidate play(SpellAbility sa, boolean approved) {
            Card host = sa.getHostCard();
            String name = host != null ? host.getName() : "?";
            String what = sa.isLandAbility() ? "play " + name : (sa.isSpell() ? "cast " + name : "activate " + name);
            return new Candidate(sa, null, approved, what);
        }

        static Candidate attack(Map<Card, GameEntity> plan, String label) {
            return new Candidate(null, plan, false, label);
        }

        boolean isPass() {
            return sa == null && attack == null;
        }
    }

    /** The heuristic's choice first, then passing, then the plays it approves of, then the ones it doesn't that need no targets. */
    private List<Candidate> priorityCandidates(SpellAbility heuristic) {
        List<Candidate> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        if (heuristic == null) {
            out.add(Candidate.pass());
        } else {
            out.add(Candidate.play(heuristic, true));
            seen.add(saKey(heuristic));
            out.add(Candidate.pass());
        }
        List<Candidate> approved = new ArrayList<>();
        List<Candidate> unaimed = new ArrayList<>();
        for (SpellAbility sa : legalPlays()) {
            String key = saKey(sa);
            if (seen.contains(key) || failedInState.contains(key)) {
                continue;
            }
            seen.add(key);
            if (sa.isLandAbility()) {
                approved.add(Candidate.play(sa, false));
                continue;
            }
            if (costDeclined(sa)) {
                stats.skip("its cost is one Forge's AI declines to pay");
                continue;
            }
            AiPlayDecision d;
            try {
                d = getAi().canPlaySa(sa);
            } catch (RuntimeException e) {
                continue;
            }
            if (d == AiPlayDecision.WillPlay) {
                approved.add(Candidate.play(sa, true));
            } else if (sa.getApi() == ApiType.Charm) {
                // its modes are chosen by Forge's AI, in the copy as in the game, and it found none to choose
                stats.skip("a modal play Forge's AI does not approve (it chooses the modes)");
            } else if (!needsTargets(sa) && !sa.costHasManaX()) {
                unaimed.add(Candidate.play(sa, false));
            }
        }
        for (List<Candidate> group : List.of(approved, unaimed)) {
            for (Candidate c : group) {
                if (out.size() >= cfg.maxCandidates) {
                    return out;
                }
                out.add(c);
            }
        }
        return out;
    }

    /** Every land, spell and non-mana ability this seat could play now, with the targets it needs available. */
    private List<SpellAbility> legalPlays() {
        List<SpellAbility> results = new ArrayList<>();
        CardCollection lands = ComputerUtilAbility.getAvailableLandsToPlay(game, player);
        if (lands != null) {
            for (Card land : lands) {
                for (SpellAbility sa : land.getAllPossibleAbilities(player, true)) {
                    if (sa.isLandAbility()) {
                        sa.setActivatingPlayer(player);
                        if (sa.canPlay()) {
                            results.add(sa);
                        }
                    }
                }
            }
        }
        CardCollection available = ComputerUtilAbility.getAvailableCards(game, player);
        List<SpellAbility> all = ComputerUtilAbility.getOriginalAndAltCostAbilities(
                ComputerUtilAbility.getSpellAbilities(available, player), player);
        for (SpellAbility sa : all) {
            if (sa == null || sa.isManaAbility() || sa.isLandAbility()) {
                continue;
            }
            try {
                sa.setActivatingPlayer(player);
                if (!sa.canPlay() || !ComputerUtilCost.canPayCost(sa, player, false)) {
                    continue;
                }
                if (sa.usesTargeting()) {
                    TargetRestrictions tgt = sa.getTargetRestrictions();
                    if (tgt != null) {
                        int min = tgt.getMinTargets(sa.getHostCard(), sa);
                        if (min > 0) {
                            List<GameEntity> cands = tgt.getAllCandidates(sa, false);
                            boolean stackOnly = cands == null || cands.isEmpty();
                            if (stackOnly && game.getStack().isEmpty()) {
                                continue;
                            }
                            if (!stackOnly && cands.size() < min) {
                                continue;
                            }
                        }
                    }
                }
                results.add(sa);
            } catch (RuntimeException ignored) {
                // a speculative legality check that throws is not a play
            }
        }
        return forge.ai.simulation.FlatMonteCarloPicker.dedupePlays(results);
    }

    /**
     * A play whose cost this program would not pay: Forge's AI declines a part of it (counters it values, a creature it
     * will not sacrifice). Its rollouts fail in every copy, as choosing it would in the game, so it is no candidate.
     * Mana is left out: canPayCost has checked it.
     */
    private boolean costDeclined(SpellAbility sa) {
        Cost cost = sa.getPayCosts();
        if (cost == null) {
            return false;
        }
        AiCostDecision decider = new AiCostDecision(player, sa, false);
        try {
            for (CostPart part : cost.getCostParts()) {
                if (!(part instanceof CostPartMana) && part.accept(decider) == null) {
                    return true;
                }
            }
        } catch (RuntimeException e) {
            return false; // undecidable here: let the rollout find out
        }
        return false;
    }

    private static boolean needsTargets(SpellAbility sa) {
        for (SpellAbility a = sa; a != null; a = a.getSubAbility()) {
            if (a.usesTargeting()) {
                return true;
            }
        }
        return false;
    }

    /** The heuristic's attack, attacking with nothing, everything at each opponent, and the heuristic's attackers at the leader. */
    private List<Candidate> attackCandidates(Player attacker, Map<Card, GameEntity> heuristic) {
        List<Candidate> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        addPlan(out, seen, heuristic, "the heuristic's attack");
        addPlan(out, seen, new LinkedHashMap<>(), "no attack");
        List<Card> able = new ArrayList<>();
        for (Card c : attacker.getCreaturesInPlay()) {
            if (CombatUtil.canAttack(c)) {
                able.add(c);
            }
        }
        if (able.isEmpty()) {
            return out;
        }
        List<Player> opponents = new ArrayList<>();
        for (Player o : attacker.getOpponents()) {
            if (o.isInGame()) {
                opponents.add(o);
            }
        }
        for (Player o : opponents) {
            Map<Card, GameEntity> all = new LinkedHashMap<>();
            for (Card c : able) {
                if (CombatUtil.canAttack(c, o) && CombatUtil.getAttackCost(game, c, o) == null) {
                    all.put(c, o);
                }
            }
            addPlan(out, seen, all, "everything at " + o.getName());
        }
        Player leader = leader(opponents);
        if (leader != null && !heuristic.isEmpty()) {
            Map<Card, GameEntity> redirected = new LinkedHashMap<>();
            for (Card c : heuristic.keySet()) {
                if (CombatUtil.canAttack(c, leader)) {
                    redirected.put(c, leader);
                }
            }
            addPlan(out, seen, redirected, "the heuristic's attackers at " + leader.getName());
        }
        while (out.size() > cfg.maxCandidates) {
            out.remove(out.size() - 1);
        }
        return out;
    }

    private void addPlan(List<Candidate> out, Set<String> seen, Map<Card, GameEntity> plan, String label) {
        List<String> ids = new ArrayList<>();
        for (Map.Entry<Card, GameEntity> e : plan.entrySet()) {
            ids.add(e.getKey().getId() + ">" + e.getValue().getId());
        }
        java.util.Collections.sort(ids);
        if (seen.add(String.join(",", ids))) {
            out.add(Candidate.attack(plan, label));
        }
    }

    /** The opponent the evaluator rates highest now. */
    private Player leader(List<Player> opponents) {
        Player best = null;
        double bestScore = Double.NEGATIVE_INFINITY;
        forge.ai.simulation.GameStateEvaluator eval = new forge.ai.simulation.GameStateEvaluator();
        for (Player o : opponents) {
            double s;
            try {
                s = eval.getScoreForGameState(game, o).value;
            } catch (RuntimeException e) {
                continue;
            }
            if (s > bestScore) {
                bestScore = s;
                best = o;
            }
        }
        return best;
    }

    private static Map<Card, GameEntity> planOf(Combat combat) {
        Map<Card, GameEntity> plan = new LinkedHashMap<>();
        for (Card c : combat.getAttackers()) {
            GameEntity d = combat.getDefenderByAttacker(c);
            if (d != null) {
                plan.put(c, d);
            }
        }
        return plan;
    }

    // ---- The search ----------------------------------------------------------------------------------------------

    /** @return the index of the candidate to take (0, the heuristic's, also when the search could not decide) */
    private int search(List<Candidate> cands, boolean attack) {
        long start = System.nanoTime();
        long capNanos = cfg.decisionCapMs * 1_000_000L;
        int n = cands.size();
        int rolls = cfg.rolloutsPerCandidate;
        double[] sum = new double[n];
        int[] ok = new int[n];
        double[][] val = new double[n][rolls];
        int me = SearchEval.indexOf(game, player);
        int decision = decisionCounter++;
        boolean stackWasEmpty = game.getStack().isEmpty();
        for (int r = 0; r < rolls; r++) {
            long seed = mix(cfg.seed, seatIndex, decision, r);
            for (int i = 0; i < n; i++) {
                if (System.nanoTime() - start > capNanos) {
                    stats.fallback("decision over its wall-clock cap");
                    stats.decisionNanos.add(System.nanoTime() - start);
                    return 0;
                }
                double[] p = rollout(cands.get(i), seed, attack, stackWasEmpty);
                val[i][r] = p != null && me >= 0 ? p[me] : Double.NaN;
                if (p != null && me >= 0) {
                    sum[i] += p[me];
                    ok[i]++;
                }
            }
        }
        int need = Math.max(1, rolls / 2);
        int best = -1;
        double bestValue = Double.NEGATIVE_INFINITY;
        for (int i = 0; i < n; i++) {
            if (ok[i] >= need && sum[i] / ok[i] > bestValue) {
                bestValue = sum[i] / ok[i];
                best = i;
            }
        }
        // Against the heuristic's own choice, seed by seed (common random numbers): the search overrides it only for a
        // gain larger than the margin. The paired standard errors are kept, to set the margin from the noise.
        if (best > 0 && ok[0] >= need) {
            double[] gain = pairedGain(val[best], val[0]);
            for (int i = 1; i < n; i++) {
                double[] g = pairedGain(val[i], val[0]);
                if (!Double.isNaN(g[1])) {
                    stats.pairedSe.add(g[1]);
                }
            }
            if (!Double.isNaN(gain[0])) {
                stats.bestGain.add(gain[0]);
            }
            if (!(gain[0] > cfg.margin)) {
                stats.withinMargin++;
                best = 0;
            }
        }
        stats.decisionNanos.add(System.nanoTime() - start);
        lastDecision = new JsonObject();
        JsonArray labels = new JsonArray();
        JsonArray values = new JsonArray();
        for (int i = 0; i < n; i++) {
            labels.add(cands.get(i).label);
            values.add(ok[i] > 0 ? Math.round(sum[i] / ok[i] * 1e6) / 1e6 : null);
        }
        lastDecision.add("labels", labels);
        lastDecision.add("values", values);
        lastDecision.addProperty("chosen", best < 0 ? 0 : best);
        trace(attack, cands, best, System.nanoTime() - start, lastDecision);
        if (best < 0) {
            stats.fallback("no candidate could be simulated");
            return 0;
        }
        if (attack) {
            stats.attackSearched++;
        } else {
            stats.prioritySearched++;
        }
        stats.candidates += n;
        if (best != 0) {
            stats.deviations++;
            stats.note(cands.get(0).label, cands.get(best).label);
        }
        return best;
    }

    /**
     * The mean of a - b over the seeds both were simulated on, and its standard error (NaN with fewer than two pairs).
     */
    static double[] pairedGain(double[] a, double[] b) {
        int k = 0;
        double s = 0;
        double ss = 0;
        for (int r = 0; r < a.length; r++) {
            if (!Double.isNaN(a[r]) && !Double.isNaN(b[r])) {
                double d = a[r] - b[r];
                s += d;
                ss += d * d;
                k++;
            }
        }
        if (k == 0) {
            return new double[]{Double.NaN, Double.NaN};
        }
        double mean = s / k;
        double se = k < 2 ? Double.NaN : Math.sqrt(Math.max(0, (ss - k * mean * mean) / (k - 1)) / k);
        return new double[]{mean, se};
    }

    /** One sample of one candidate: the probability vector at the end of this turn, or null if it could not be played. */
    private double[] rollout(Candidate cand, long seed, boolean attack, boolean stackWasEmpty) {
        stats.rollouts++;
        Random saved = MyRandom.getRandom();
        long t0 = System.nanoTime();
        try {
            MyRandom.setRandom(new Random(seed));
            GameSimulator sim = GameSimulator.forRollout(game, player, !game.getStack().isEmpty());
            stats.copyNanos.add(System.nanoTime() - t0);
            stats.stack(game, sim.getGameCopier());
            Game g = sim.getSimulatedGameState();
            Player meSim = sim.getSimulatedAiPlayer();
            g.AI_TIMEOUT = Math.min(g.AI_TIMEOUT, cfg.copyAiTimeoutSeconds);
            HiddenInfoShuffler.shuffle(g, sim.getGameCopier(), player, new Random(seed ^ HIDDEN_INFO_SALT));
            long deadline = t0 + cfg.rolloutCapMs * 1_000_000L;
            boolean phaseEnds = false;
            if (attack) {
                PhaseHandler ph = g.getPhaseHandler();
                Combat simCombat = ph.getCombat();
                if (simCombat == null || !ph.is(PhaseType.COMBAT_DECLARE_ATTACKERS)
                        || !(meSim.getController() instanceof PlayerControllerAi pc)) {
                    stats.failure("attack: no combat in the copy");
                    return null;
                }
                Map<Card, GameEntity> mapped = new LinkedHashMap<>();
                for (Map.Entry<Card, GameEntity> e : cand.attack.entrySet()) {
                    Card c = sim.getGameCopier().find(e.getKey());
                    GameEntity d = sim.getGameCopier().find(e.getValue());
                    if (c == null || d == null) {
                        stats.failure("attack: not found in the copy");
                        return null;
                    }
                    mapped.put(c, d);
                }
                simCombat.clearAttackers();
                pc.getAi().setAttackOverride(mapped);
                ph.devDeclareAttackers();
            } else if (cand.isPass()) {
                phaseEnds = stackWasEmpty;
            } else if (!sim.applySpellAbility(cand.sa, false)) {
                stats.failure("the play could not be made in the copy: " + whyNotPlayable(cand.sa, sim, meSim));
                return null;
            }
            Player turnOwner = g.getPhaseHandler().getPlayerTurn();
            resolveAll(g, deadline);
            playToEndOfTurn(g, phaseEnds, deadline);
            playOwedExtraTurns(g, turnOwner, deadline);
            playOnToTurnsOf(g, meSim, cfg.horizon, deadline);
            long te = System.nanoTime();
            double[] p = SearchEval.evaluate(g, cfg);
            stats.evalNanos.add(System.nanoTime() - te);
            stats.rolloutNanos.add(System.nanoTime() - t0);
            return p;
        } catch (RolloutTooSlow e) {
            stats.failure("over its wall-clock cap");
            return null;
        } catch (AITimeoutTracker.Expired e) {
            stats.failure("Forge's AI timed out");
            return null;
        } catch (RuntimeException e) {
            stats.failure(describe(e));
            return null;
        } catch (StackOverflowError | OutOfMemoryError e) {
            stats.failure(describe(e));
            return null;
        } finally {
            MyRandom.setRandom(saved);
        }
    }

    /**
     * Why a play of the game could not be made in a copy: the card's zone and face, and whether the copy's card has the
     * ability at all (found by its description, as GameSimulator looks it up) or has it but could not play or pay for it.
     */
    private static String whyNotPlayable(SpellAbility sa, GameSimulator sim, Player meSim) {
        Card host = sa.getHostCard();
        String name = host == null ? "?" : host.getName().isEmpty() ? "(face down)" : host.getName();
        String zone = host == null || host.getZone() == null ? "?" : host.getZone().getZoneType().name();
        String found;
        try {
            Card simHost = sim.getGameCopier().find(host);
            String desc = sa.getDescription();
            boolean filtered = false;
            boolean any = false;
            for (SpellAbility s : simHost.getAllPossibleAbilities(meSim, true)) {
                filtered |= desc.equals(s.getDescription()) || desc.startsWith(s.getDescription());
            }
            for (SpellAbility s : simHost.getAllPossibleAbilities(meSim, false)) {
                any |= desc.equals(s.getDescription()) || desc.startsWith(s.getDescription());
            }
            String simZone = simHost.getZone() == null ? "?" : simHost.getZone().getZoneType().name();
            found = filtered ? "found, not played or paid" : any ? "found but not playable in the copy (" + simZone
                    + (simHost.isFaceDown() ? ", face down" : "") + ")" : "not found in the copy (" + simZone + ")";
        } catch (RuntimeException e) {
            found = "host not in the copy";
        }
        String kind = sa.isLandAbility() ? "land" : sa.isSpell() ? "spell" : "ability";
        // what grants a play from another zone, as the description names it ("... by Flameshape"), without the card id
        String desc = sa.getDescription() == null ? "" : sa.getDescription();
        int by = desc.lastIndexOf(" by ");
        String grant = by < 0 ? "" : ", granted" + desc.substring(by).replaceAll(" \\(\\d+\\)", "");
        return name + " [" + kind + " from " + zone + (host != null && host.isFaceDown() ? ", face down" : "") + grant + "]: "
                + found;
    }

    /** An error in a rollout, with where Forge threw it, so a recurring one can be found. */
    private static String describe(Throwable e) {
        // the first six frames in Forge or the bridge: where it was thrown and what called it
        StringBuilder where = new StringBuilder();
        int frames = 0;
        for (StackTraceElement f : e.getStackTrace()) {
            if (frames < 6 && (f.getClassName().startsWith("forge.") || f.getClassName().startsWith("fcsim."))) {
                where.append(frames++ == 0 ? " at " : " < ")
                        .append(f.getClassName().substring(f.getClassName().lastIndexOf('.') + 1)).append('.')
                        .append(f.getMethodName()).append(':').append(f.getLineNumber());
            }
        }
        // the message without the identity hash, so one fault on one card counts as one reason
        String msg = e.getMessage() == null ? "" : ": " + e.getMessage().replaceAll("\\s+", " ").replaceAll("/\\d+$", "");
        if (msg.length() > 70) {
            msg = msg.substring(0, 70);
        }
        return "error: " + e.getClass().getSimpleName() + where + msg;
    }

    private static final class RolloutTooSlow extends RuntimeException {
        RolloutTooSlow() {
            super(null, null, false, false);
        }
    }

    private static void checkDeadline(long deadline) {
        if (System.nanoTime() > deadline) {
            throw new RolloutTooSlow();
        }
    }

    /** The heuristic AI plays the rest of this turn for every seat: the active player's main phases, combat, the end. */
    private void playToEndOfTurn(Game g, boolean phaseEnds, long deadline) {
        PhaseHandler ph = g.getPhaseHandler();
        Player active = ph.getPlayerTurn();
        if (g.isGameOver() || active == null) {
            return;
        }
        if (!phaseEnds && ph.getPhase() != null && ph.getPhase().isMain()) {
            playOut(g, active, deadline);
        }
        Runnable resolver = () -> resolveAll(g, deadline);
        for (PhaseType t : new PhaseType[]{PhaseType.MAIN1, PhaseType.MAIN2, PhaseType.CLEANUP}) {
            if (g.isGameOver() || ph.getPhase() == null || !ph.getPhase().isBefore(t)) {
                continue;
            }
            checkDeadline(deadline);
            if (!ph.devAdvanceToPhase(t, resolver) || g.isGameOver() || ph.getPlayerTurn() != active) {
                return;
            }
            if (t != PhaseType.CLEANUP) {
                playOut(g, active, deadline);
            }
        }
    }

    /**
     * A turn is not over while its player is owed extra turns: they are played out (up to {@code cfg.extraTurns}) before
     * the rollout is judged, so an extra turn is valued by what is done with it, as the turn it extends is. The same rule
     * for every seat; it costs nothing when no extra turn is owed.
     */
    private void playOwedExtraTurns(Game g, Player owner, long deadline) {
        if (owner == null) {
            return;
        }
        PhaseHandler ph = g.getPhaseHandler();
        Runnable resolver = () -> resolveAll(g, deadline);
        for (int i = 0; i < cfg.extraTurns && !g.isGameOver() && owner.isInGame()
                && ph.getExtraTurnForPlayer(owner) > 0; i++) {
            checkDeadline(deadline);
            if (!ph.devAdvanceThroughTurnEnd(PhaseType.MAIN1, resolver) || g.isGameOver() || ph.getPlayerTurn() != owner) {
                return;
            }
            stats.extraTurnsPlayed++;
            playToEndOfTurn(g, false, deadline);
        }
    }

    /**
     * Past the end of this turn, the heuristic plays every seat's whole turn (upkeep, draw, main phases, combat, end) until
     * {@code turns} more turns of {@code me} have ended, or the game has. An extra turn of its own is one of them.
     */
    private void playOnToTurnsOf(Game g, Player me, int turns, long deadline) {
        PhaseHandler ph = g.getPhaseHandler();
        Runnable resolver = () -> resolveAll(g, deadline);
        for (int done = 0, guard = 0; done < turns && !g.isGameOver() && me.isInGame() && guard < 12; guard++) {
            checkDeadline(deadline);
            if (!ph.devAdvanceThroughTurnEnd(PhaseType.MAIN1, resolver) || g.isGameOver()) {
                return;
            }
            Player active = ph.getPlayerTurn();
            playToEndOfTurn(g, false, deadline);
            if (active == me) {
                done++;
            }
        }
    }

    private void playOut(Game g, Player active, long deadline) {
        if (!(active.getController() instanceof PlayerControllerAi pc) || !active.isInGame()) {
            return;
        }
        for (int i = 0; i < cfg.maxPlaysPerMain && !g.isGameOver(); i++) {
            checkDeadline(deadline);
            List<SpellAbility> next = pc.chooseSpellAbilityToPlay();
            if (next == null || next.isEmpty()) {
                return;
            }
            pc.playChosenSpellAbility(next.get(0));
            resolveAll(g, deadline);
        }
    }

    /** Resolves the whole stack with the controllers the copy has (heuristic AIs), checking state-based actions. */
    private static void resolveAll(Game g, long deadline) {
        Set<Card> affected = new HashSet<>();
        g.getAction().checkStateEffects(false, affected);
        g.getStack().addAllTriggeredAbilitiesToStack();
        int guard = 0;
        while (!g.getStack().isEmpty() && !g.isGameOver()) {
            if (++guard > 300) {
                throw new RolloutTooSlow();
            }
            checkDeadline(deadline);
            g.getStack().resolveStack();
            g.getAction().checkStateEffects(false, affected);
            g.getStack().addAllTriggeredAbilitiesToStack();
        }
    }

    /** With FCSIM_SEARCH_TRACE set to a file, one JSON line per searched decision is appended to it. */
    private static final String TRACE = System.getenv("FCSIM_SEARCH_TRACE");

    private void trace(boolean attack, List<Candidate> cands, int best, long nanos, JsonObject decision) {
        if (TRACE == null || TRACE.isEmpty()) {
            return;
        }
        JsonObject o = decision.deepCopy();
        o.addProperty("seat", player.getName());
        o.addProperty("turn", game.getPhaseHandler().getTurn());
        o.addProperty("phase", String.valueOf(game.getPhaseHandler().getPhase()));
        o.addProperty("kind", attack ? "attack" : "priority");
        o.addProperty("ms", nanos / 1_000_000);
        try (java.io.FileWriter w = new java.io.FileWriter(TRACE, true)) {
            w.write(o.toString() + "\n");
        } catch (java.io.IOException ignored) {
            // the trace is only a convenience
        }
    }

    static long mix(long seed, int seat, int decision, int rollout) {
        long h = seed * 0x9E3779B97F4A7C15L;
        h ^= (seat + 1) * 0xC2B2AE3D27D4EB4FL;
        h = Long.rotateLeft(h, 31) * 0x165667B19E3779F9L;
        h ^= (decision + 1L) * 0xD6E8FEB86659FD93L;
        h = Long.rotateLeft(h, 27) * 0x9E3779B97F4A7C15L;
        h ^= (rollout + 1L) * 0xFF51AFD7ED558CCDL;
        h ^= h >>> 33;
        return h;
    }

    // ---- Bookkeeping -----------------------------------------------------------------------------------------------

    private void syncState() {
        int turn = game.getPhaseHandler().getTurn();
        if (turn != turnOfSearchCount) {
            turnOfSearchCount = turn;
            searchesThisTurn = 0;
        }
        String key = turn + "|" + game.getPhaseHandler().getPhase() + "|" + game.getStack().size() + "|"
                + player.getCardsIn(ZoneType.Hand).size() + "|" + game.getCardsIn(ZoneType.Battlefield).size() + "|"
                + player.getLandsPlayedThisTurn() + "|" + player.getManaPool().totalMana() + "|"
                + player.getCardsIn(ZoneType.Graveyard).size();
        if (key.equals(lastStateKey)) {
            if (lastChosenKey != null) {
                failedInState.add(lastChosenKey); // it was chosen and nothing changed: it did not go through
                stats.repeated++;
            }
        } else {
            lastStateKey = key;
            failedInState.clear();
        }
        lastChosenKey = null;
    }

    /** Once a turn, after combat: every player's evaluator score, for calibrating the softmax temperature. */
    private void sampleScores() {
        PhaseHandler ph = game.getPhaseHandler();
        int turn = ph.getTurn();
        if (turn == scoreSampleTurn || ph.getPhase() == null || !ph.getPhase().isAfter(PhaseType.COMBAT_DAMAGE)) {
            return;
        }
        scoreSampleTurn = turn;
        try {
            double[] s = SearchEval.scores(game, 0);
            JsonArray row = new JsonArray();
            row.add(turn);
            for (double v : s) {
                if (Double.isNaN(v)) {
                    row.add((Number) null);
                } else {
                    row.add(Math.round(v));
                }
            }
            stats.scoreSamples.add(row);
        } catch (RuntimeException ignored) {
            // a sample is not worth a crash
        }
    }

    private static String saKey(SpellAbility sa) {
        Card host = sa.getHostCard();
        return (host != null ? host.getId() : -1) + "::" + (sa.isLandAbility() ? "LAND" : sa.isSpell() ? "SPELL" : "ACT")
                + "::" + sa.getDescription();
    }

    /** What the search did in one seat over a game. */
    static final class Stats {
        int prioritySearched;
        int attackSearched;
        int single;
        int unsearched;
        int cappedTurns;
        int repeated;
        int deviations;
        /** Decisions where the best candidate beat the heuristic's choice by no more than the margin, so it stood. */
        int withinMargin;
        /** The paired standard error of each candidate's gain over the heuristic's choice (for setting the margin). */
        final List<Double> pairedSe = new ArrayList<>();
        /** At each decision where another candidate scored best, its paired gain over the heuristic's choice. */
        final List<Double> bestGain = new ArrayList<>();

        private static JsonObject quantiles(List<Double> values) {
            double[] a = values.stream().mapToDouble(Double::doubleValue).sorted().toArray();
            JsonObject q = new JsonObject();
            q.addProperty("n", a.length);
            for (double f : new double[]{0.1, 0.25, 0.5, 0.75, 0.9}) {
                q.addProperty("p" + Math.round(f * 100), Math.round(a[Math.min(a.length - 1, (int) (a.length * f))] * 1e5) / 1e5);
            }
            return q;
        }
        long candidates;
        long rollouts;
        long extraTurnsPlayed;
        int fallbacks;
        final Map<String, Integer> fallbackReasons = new LinkedHashMap<>();
        int failures;
        final Map<String, Integer> skipped = new LinkedHashMap<>();
        final Map<String, Integer> failureReasons = new LinkedHashMap<>();
        final Map<String, Integer> deviationKinds = new LinkedHashMap<>();
        long stackEntries;
        long stackAbilities;
        long stackCopied;
        final Map<String, Integer> stackDropReasons = new LinkedHashMap<>();
        final List<Long> copyNanos = new ArrayList<>();
        final List<Long> rolloutNanos = new ArrayList<>();
        final List<Long> evalNanos = new ArrayList<>();
        final List<Long> decisionNanos = new ArrayList<>();
        final JsonArray scoreSamples = new JsonArray();

        void fallback(String why) {
            fallbacks++;
            fallbackReasons.merge(why, 1, Integer::sum);
        }

        /** A legal play left out of the candidates because its rollouts could not make it (see priorityCandidates). */
        void skip(String why) {
            skipped.merge(why, 1, Integer::sum);
        }

        /** What a rollout's copy kept of the stack: entries, how many of them abilities, how many copied. */
        void stack(Game game, forge.ai.simulation.GameCopier copier) {
            if (game.getStack().isEmpty()) {
                return;
            }
            for (forge.game.spellability.SpellAbilityStackInstance si : game.getStack()) {
                stackEntries++;
                if (!si.isSpell()) {
                    stackAbilities++;
                }
            }
            stackCopied += copier.getStackEntriesCopied();
            if (copier.getStackEntriesDropped() > 0) {
                String why = String.valueOf(copier.getLastStackDropReason()).replaceAll("\\(\\d+\\)", "(N)");
                why = why.length() > 120 ? why.substring(0, 120) : why;
                String key = stackDropReasons.size() < 15 || stackDropReasons.containsKey(why) ? why : "other";
                stackDropReasons.merge(key, copier.getStackEntriesDropped(), Integer::sum);
            }
        }

        void failure(String why) {
            failures++;
            String key = failureReasons.size() < 25 || failureReasons.containsKey(why) ? why : "other";
            failureReasons.merge(key, 1, Integer::sum);
        }

        void note(String heuristic, String chosen) {
            String kind = kindOf(heuristic) + " -> " + kindOf(chosen);
            if (deviationKinds.size() < 30 || deviationKinds.containsKey(kind)) {
                deviationKinds.merge(kind, 1, Integer::sum);
            }
        }

        private static String kindOf(String label) {
            int sp = label.indexOf(' ');
            if (label.startsWith("the heuristic's attack") || label.startsWith("no attack") || label.startsWith("pass")) {
                return label.startsWith("the heuristic's attackers at") ? "heuristic attackers redirected" : label;
            }
            if (label.startsWith("everything at")) {
                return "everything at one opponent";
            }
            return sp > 0 ? label.substring(0, sp) : label;
        }

        /** Like {@link #timing}, in microseconds: an evaluation is far quicker than a rollout. */
        private static JsonObject timingMicros(List<Long> nanos) {
            JsonObject o = new JsonObject();
            o.addProperty("n", nanos.size());
            if (nanos.isEmpty()) {
                return o;
            }
            long[] a = nanos.stream().mapToLong(Long::longValue).toArray();
            Arrays.sort(a);
            o.addProperty("median_us", Math.round(a[a.length / 2] / 1e3));
            o.addProperty("p90_us", Math.round(a[Math.min(a.length - 1, (int) Math.floor(a.length * 0.9))] / 1e3));
            o.addProperty("max_us", Math.round(a[a.length - 1] / 1e3));
            return o;
        }

        private static JsonObject timing(List<Long> nanos) {
            JsonObject o = new JsonObject();
            o.addProperty("n", nanos.size());
            if (nanos.isEmpty()) {
                return o;
            }
            long[] a = nanos.stream().mapToLong(Long::longValue).toArray();
            Arrays.sort(a);
            long total = 0;
            for (long v : a) {
                total += v;
            }
            o.addProperty("median_ms", Math.round(a[a.length / 2] / 1e5) / 10.0);
            o.addProperty("p90_ms", Math.round(a[Math.min(a.length - 1, (int) Math.floor(a.length * 0.9))] / 1e5) / 10.0);
            o.addProperty("max_ms", Math.round(a[a.length - 1] / 1e5) / 10.0);
            o.addProperty("total_s", Math.round(total / 1e8) / 10.0);
            return o;
        }

        JsonObject toJson() {
            JsonObject o = new JsonObject();
            o.addProperty("priority_searched", prioritySearched);
            o.addProperty("attack_searched", attackSearched);
            o.addProperty("single_candidate", single);
            o.addProperty("unsearched", unsearched);
            o.addProperty("over_turn_cap", cappedTurns);
            o.addProperty("repeated_state", repeated);
            o.addProperty("extra_turns_played", extraTurnsPlayed);
            o.addProperty("deviations_from_heuristic", deviations);
            o.addProperty("within_margin", withinMargin);
            if (!pairedSe.isEmpty()) {
                o.add("paired_se", quantiles(pairedSe));
            }
            if (!bestGain.isEmpty()) {
                o.add("best_gain", quantiles(bestGain));
            }
            o.addProperty("candidates", candidates);
            o.addProperty("rollouts", rollouts);
            o.addProperty("rollout_failures", failures);
            JsonObject sk = new JsonObject();
            skipped.forEach(sk::addProperty);
            o.add("candidates_skipped", sk);
            JsonObject fr = new JsonObject();
            failureReasons.forEach(fr::addProperty);
            o.add("rollout_failure_reasons", fr);
            o.addProperty("stack_entries", stackEntries);
            o.addProperty("stack_abilities", stackAbilities);
            o.addProperty("stack_entries_copied", stackCopied);
            JsonObject sd = new JsonObject();
            stackDropReasons.forEach(sd::addProperty);
            o.add("stack_drop_reasons", sd);
            o.addProperty("fallbacks", fallbacks);
            JsonObject fb = new JsonObject();
            fallbackReasons.forEach(fb::addProperty);
            o.add("fallback_reasons", fb);
            JsonObject dk = new JsonObject();
            deviationKinds.forEach(dk::addProperty);
            o.add("deviation_kinds", dk);
            o.add("copy", timing(copyNanos));
            o.add("rollout", timing(rolloutNanos));
            o.add("evaluation", timingMicros(evalNanos));
            o.add("decision", timing(decisionNanos));
            o.add("score_samples", scoreSamples);
            return o;
        }
    }
}
