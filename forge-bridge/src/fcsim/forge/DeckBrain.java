package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import forge.game.Game;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.combat.CombatUtil;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.zone.ZoneType;

import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Compiled Deck Brain: a strictly validated, card-checked strategic ruleset synthesized offline for a deck
 * and executed inside {@link SearchPlayerController} at zero runtime token cost and sub-millisecond latency.
 * <p>
 * Six composable primitives (no arbitrary code execution):
 * <ol>
 *   <li>{@code mulligan}: land/color/ramp/engine rubric and bottoming priority order</li>
 *   <li>{@code tutors}: ordered conditional rules (including 4-card {@code gifts_pile} lists)</li>
 *   <li>{@code synergy_weights}: base &amp; conditional card-value bonuses for targeting and rollout evaluation</li>
 *   <li>{@code timing_guards}: {@code hold_for_opponent_turn} and {@code sweeper_restraint}</li>
 *   <li>{@code priority_whitelist}: combo/key cards promoted into top search candidates</li>
 *   <li>{@code combo_loops}: deterministic repeatable activated-ability loops</li>
 * </ol>
 */
final class DeckBrain {
    static final int SCHEMA_VERSION = 1;
    static final double MAX_SYNERGY_UTILITY = 1.5;

    final String deckName;
    final MulliganRule mulligan;
    final List<TutorRule> tutors;
    final List<SynergyWeight> synergyWeights;
    final TimingGuards timingGuards;
    final Set<String> priorityWhitelist;
    final List<ComboLoopRule> comboLoops;

    private DeckBrain(String deckName, MulliganRule mulligan, List<TutorRule> tutors,
                      List<SynergyWeight> synergyWeights, TimingGuards timingGuards,
                      Set<String> priorityWhitelist, List<ComboLoopRule> comboLoops) {
        this.deckName = deckName;
        this.mulligan = mulligan;
        this.tutors = tutors;
        this.synergyWeights = synergyWeights;
        this.timingGuards = timingGuards;
        this.priorityWhitelist = priorityWhitelist;
        this.comboLoops = comboLoops;
    }

    // ---- Card Name Normalization -----------------------------------------------------------------

    static String norm(String raw) {
        if (raw == null) return "";
        String s = raw.trim();
        boolean ascii = true;
        for (int i = 0; i < s.length(); i++) {
            if (s.charAt(i) >= 128) {
                ascii = false;
                break;
            }
        }
        if (!ascii) {
            s = Normalizer.normalize(s, Normalizer.Form.NFKD).replaceAll("\\p{M}", "");
        }
        return s.toLowerCase(Locale.ROOT);
    }

    static String frontFace(String name) {
        if (name == null) return "";
        int split = name.indexOf(" // ");
        return split > 0 ? name.substring(0, split).trim() : name.trim();
    }

    static boolean matchesCard(Card c, String targetNorm) {
        if (c == null || targetNorm == null || targetNorm.isEmpty()) return false;
        String cn = norm(c.getName());
        if (cn.equals(targetNorm)) return true;
        String cf = norm(frontFace(c.getName()));
        return cf.equals(targetNorm);
    }

    static boolean matchesName(String rawName, String targetNorm) {
        if (rawName == null || targetNorm == null || targetNorm.isEmpty()) return false;
        String n = norm(rawName);
        if (n.equals(targetNorm)) return true;
        return norm(frontFace(rawName)).equals(targetNorm);
    }

    // ---- Strict JSON Loading & Validation --------------------------------------------------------

    /**
     * Parse and strictly validate a {@code brain.json} object.
     *
     * @param json      the parsed brain JSON object
     * @param deckCards set of card names present in the seat's deck (commanders + main), or {@code null} to skip
     *                  deck membership validation (e.g. partial probe setups)
     */
    static DeckBrain fromJson(JsonObject json, Set<String> deckCards) {
        if (json == null) {
            throw new IllegalArgumentException("DeckBrain JSON cannot be null");
        }
        if (json.has("schema_version") && !json.get("schema_version").isJsonNull()) {
            int ver = json.get("schema_version").getAsInt();
            if (ver != SCHEMA_VERSION) {
                throw new IllegalArgumentException("Unsupported DeckBrain schema_version: " + ver);
            }
        }
        Set<String> allowed = null;
        if (deckCards != null) {
            allowed = new HashSet<>();
            for (String card : deckCards) {
                allowed.add(norm(card));
                allowed.add(norm(frontFace(card)));
            }
        }

        String deckName = json.has("deck_name") && !json.get("deck_name").isJsonNull()
                ? json.get("deck_name").getAsString() : "";

        MulliganRule mulligan = json.has("mulligan") && json.get("mulligan").isJsonObject()
                ? MulliganRule.fromJson(json.getAsJsonObject("mulligan"), allowed) : null;

        List<TutorRule> tutors = new ArrayList<>();
        if (json.has("tutors") && json.get("tutors").isJsonArray()) {
            for (JsonElement el : json.getAsJsonArray("tutors")) {
                tutors.add(TutorRule.fromJson(el.getAsJsonObject(), allowed));
            }
        }

        List<SynergyWeight> synergy = new ArrayList<>();
        if (json.has("synergy_weights") && json.get("synergy_weights").isJsonArray()) {
            for (JsonElement el : json.getAsJsonArray("synergy_weights")) {
                synergy.add(SynergyWeight.fromJson(el.getAsJsonObject(), allowed));
            }
        }

        TimingGuards guards = json.has("timing_guards") && json.get("timing_guards").isJsonObject()
                ? TimingGuards.fromJson(json.getAsJsonObject("timing_guards"), allowed)
                : TimingGuards.EMPTY;

        Set<String> whitelist = new HashSet<>();
        if (json.has("priority_whitelist") && json.get("priority_whitelist").isJsonArray()) {
            for (JsonElement el : json.getAsJsonArray("priority_whitelist")) {
                whitelist.add(requireCard(el.getAsString(), allowed, "priority_whitelist"));
            }
        }

        List<ComboLoopRule> loops = new ArrayList<>();
        if (json.has("combo_loops") && json.get("combo_loops").isJsonArray()) {
            for (JsonElement el : json.getAsJsonArray("combo_loops")) {
                loops.add(ComboLoopRule.fromJson(el.getAsJsonObject(), allowed));
            }
        }

        return new DeckBrain(deckName, mulligan, Collections.unmodifiableList(tutors),
                Collections.unmodifiableList(synergy), guards,
                Collections.unmodifiableSet(whitelist), Collections.unmodifiableList(loops));
    }

    private static String requireCard(String raw, Set<String> allowed, String where) {
        if (raw == null || raw.isBlank()) {
            throw new IllegalArgumentException("DeckBrain " + where + " has empty card name");
        }
        String n = norm(raw);
        String f = norm(frontFace(raw));
        if (allowed != null && !allowed.contains(n) && !allowed.contains(f)) {
            throw new IllegalArgumentException("DeckBrain " + where + " references card not in deck: " + raw);
        }
        return n;
    }

    private static List<String> cardList(JsonObject obj, String field, Set<String> allowed, String where) {
        List<String> out = new ArrayList<>();
        if (obj.has(field) && obj.get(field).isJsonArray()) {
            for (JsonElement el : obj.getAsJsonArray(field)) {
                out.add(requireCard(el.getAsString(), allowed, where + "." + field));
            }
        }
        return Collections.unmodifiableList(out);
    }

    private static Set<String> cardSet(JsonObject obj, String field, Set<String> allowed, String where) {
        return Collections.unmodifiableSet(new HashSet<>(cardList(obj, field, allowed, where)));
    }

    private static int optInt(JsonObject o, String key, int def) {
        return o.has(key) && !o.get(key).isJsonNull() ? o.get(key).getAsInt() : def;
    }

    private static double optDouble(JsonObject o, String key, double def) {
        if (!o.has(key) || o.get(key).isJsonNull()) return def;
        double v = o.get(key).getAsDouble();
        if (!Double.isFinite(v)) {
            throw new IllegalArgumentException("DeckBrain field " + key + " must be finite");
        }
        return v;
    }

    private static boolean optBool(JsonObject o, String key, boolean def) {
        return o.has(key) && !o.get(key).isJsonNull() ? o.get(key).getAsBoolean() : def;
    }

    private static String optStr(JsonObject o, String key, String def) {
        return o.has(key) && !o.get(key).isJsonNull() ? o.get(key).getAsString() : def;
    }

    // ---- Shared Condition Language ---------------------------------------------------------------

    enum ConditionOp {
        IN_HAND, NOT_IN_HAND,
        IN_PLAY, NOT_IN_PLAY,
        IN_GRAVEYARD, NOT_IN_GRAVEYARD,
        IN_LIBRARY, NOT_IN_LIBRARY,
        IN_EXILE, NOT_IN_EXILE,
        COMMANDER_OUT, IS_MY_TURN, STACK_EMPTY, OPP_STACK_THREAT,
        LANDS_LT, LANDS_GE,
        MANA_GE, MANA_LT,
        UNTAPPED_MANA_GE, UNTAPPED_MANA_LT,
        POOL_MANA_GE, POOL_MANA_LT,
        TURN_GE, TURN_LT,
        ROUND_GE, ROUND_LT,
        OPP_CREATURES_GE, OPP_CREATURES_LT, MAX_OPP_CREATURES_GE,
        MY_CREATURES_GE, MY_CREATURES_LT,
        TYPE_IN_PLAY_GE, TYPE_IN_PLAY_LT,
        IN_GRAVEYARD_TYPE_GE,
        MIN_OPP_LIFE_LE, MIN_OPP_LIFE_GE,
        MY_LIFE_LE, MY_LIFE_GE,
        HAND_SIZE_LE, HAND_SIZE_GE;

        static ConditionOp parse(String raw) {
            if (raw == null || raw.isBlank()) {
                throw new IllegalArgumentException("DeckBrain condition missing op");
            }
            try {
                return ConditionOp.valueOf(raw.trim().toUpperCase(Locale.ROOT));
            } catch (IllegalArgumentException e) {
                throw new IllegalArgumentException("Unknown DeckBrain condition op: " + raw);
            }
        }
    }

    static final class Condition {
        final ConditionOp op;
        final String cardNorm;
        final String typeSpec;
        final int intVal;
        final boolean boolVal;

        Condition(ConditionOp op, String cardNorm, String typeSpec, int intVal, boolean boolVal) {
            this.op = op;
            this.cardNorm = cardNorm;
            this.typeSpec = typeSpec;
            this.intVal = intVal;
            this.boolVal = boolVal;
        }

        static List<Condition> listFromJson(JsonObject parent, String field, Set<String> allowed, String where) {
            if (!parent.has(field) || !parent.get(field).isJsonArray()) {
                return Collections.emptyList();
            }
            List<Condition> out = new ArrayList<>();
            for (JsonElement el : parent.getAsJsonArray(field)) {
                out.add(fromJson(el.getAsJsonObject(), allowed, where + "." + field));
            }
            return Collections.unmodifiableList(out);
        }

        static Condition fromJson(JsonObject o, Set<String> allowed, String where) {
            ConditionOp op = ConditionOp.parse(optStr(o, "op", ""));
            String cardNorm = null;
            String typeSpec = null;
            int intVal = 0;
            boolean boolVal = true;
            switch (op) {
                case IN_HAND, NOT_IN_HAND, IN_PLAY, NOT_IN_PLAY, IN_GRAVEYARD, NOT_IN_GRAVEYARD,
                        IN_LIBRARY, NOT_IN_LIBRARY, IN_EXILE, NOT_IN_EXILE ->
                        cardNorm = requireCard(optStr(o, "card", ""), allowed, where);
                case COMMANDER_OUT, IS_MY_TURN, STACK_EMPTY, OPP_STACK_THREAT ->
                        boolVal = optBool(o, "value", true);
                case TYPE_IN_PLAY_GE, TYPE_IN_PLAY_LT, IN_GRAVEYARD_TYPE_GE -> {
                    typeSpec = optStr(o, "type", "").trim();
                    if (typeSpec.isEmpty()) {
                        throw new IllegalArgumentException("DeckBrain " + where + " (" + op + ") requires non-empty 'type'");
                    }
                    intVal = optInt(o, "value", 1);
                }
                default -> {
                    if (!o.has("value") || o.get("value").isJsonNull()) {
                        throw new IllegalArgumentException("DeckBrain " + where + " (" + op + ") requires numeric 'value'");
                    }
                    intVal = o.get("value").getAsInt();
                }
            }
            return new Condition(op, cardNorm, typeSpec, intVal, boolVal);
        }

        boolean matches(Game game, Player me) {
            return switch (op) {
                case IN_HAND -> hasCardInZone(me, ZoneType.Hand, cardNorm);
                case NOT_IN_HAND -> !hasCardInZone(me, ZoneType.Hand, cardNorm);
                case IN_PLAY -> hasCardInZone(me, ZoneType.Battlefield, cardNorm);
                case NOT_IN_PLAY -> !hasCardInZone(me, ZoneType.Battlefield, cardNorm);
                case IN_GRAVEYARD -> hasCardInZone(me, ZoneType.Graveyard, cardNorm);
                case NOT_IN_GRAVEYARD -> !hasCardInZone(me, ZoneType.Graveyard, cardNorm);
                case IN_LIBRARY -> hasCardInZone(me, ZoneType.Library, cardNorm);
                case NOT_IN_LIBRARY -> !hasCardInZone(me, ZoneType.Library, cardNorm);
                case IN_EXILE -> hasCardInZone(me, ZoneType.Exile, cardNorm);
                case NOT_IN_EXILE -> !hasCardInZone(me, ZoneType.Exile, cardNorm);
                case COMMANDER_OUT -> isCommanderOut(me) == boolVal;
                case IS_MY_TURN -> game.getPhaseHandler().isPlayerTurn(me) == boolVal;
                case STACK_EMPTY -> game.getStack().isEmpty() == boolVal;
                case OPP_STACK_THREAT -> hasOpponentStackEntry(game, me) == boolVal;
                case LANDS_LT -> countLands(me) < intVal;
                case LANDS_GE -> countLands(me) >= intVal;
                case MANA_GE -> countTotalMana(me) >= intVal;
                case MANA_LT -> countTotalMana(me) < intVal;
                case UNTAPPED_MANA_GE -> countUntappedMana(me) >= intVal;
                case UNTAPPED_MANA_LT -> countUntappedMana(me) < intVal;
                case POOL_MANA_GE -> me.getManaPool().totalMana() >= intVal;
                case POOL_MANA_LT -> me.getManaPool().totalMana() < intVal;
                case TURN_GE -> game.getPhaseHandler().getTurn() >= intVal;
                case TURN_LT -> game.getPhaseHandler().getTurn() < intVal;
                case ROUND_GE -> currentRound(game) >= intVal;
                case ROUND_LT -> currentRound(game) < intVal;
                case OPP_CREATURES_GE -> countOppCreatures(game, me, false) >= intVal;
                case OPP_CREATURES_LT -> countOppCreatures(game, me, false) < intVal;
                case MAX_OPP_CREATURES_GE -> maxOppCreatures(game, me, false) >= intVal;
                case MY_CREATURES_GE -> me.getCreaturesInPlay().size() >= intVal;
                case MY_CREATURES_LT -> me.getCreaturesInPlay().size() < intVal;
                case TYPE_IN_PLAY_GE -> countMatchingTypesInZone(me, ZoneType.Battlefield, typeSpec, false) >= intVal;
                case TYPE_IN_PLAY_LT -> countMatchingTypesInZone(me, ZoneType.Battlefield, typeSpec, false) < intVal;
                case IN_GRAVEYARD_TYPE_GE -> countMatchingTypesInZone(me, ZoneType.Graveyard, typeSpec, true) >= intVal;
                case MIN_OPP_LIFE_LE -> minOppLife(game, me) <= intVal;
                case MIN_OPP_LIFE_GE -> minOppLife(game, me) >= intVal;
                case MY_LIFE_LE -> me.getLife() <= intVal;
                case MY_LIFE_GE -> me.getLife() >= intVal;
                case HAND_SIZE_LE -> me.getCardsIn(ZoneType.Hand).size() <= intVal;
                case HAND_SIZE_GE -> me.getCardsIn(ZoneType.Hand).size() >= intVal;
            };
        }
    }

    static boolean allMatch(List<Condition> conds, Game game, Player me) {
        for (Condition c : conds) {
            if (!c.matches(game, me)) return false;
        }
        return true;
    }

    // ---- Game-State Helpers ----------------------------------------------------------------------

    static boolean hasCardInZone(Player me, ZoneType zone, String cardNorm) {
        for (Card c : me.getCardsIn(zone)) {
            if (zone == ZoneType.Battlefield && c.isPhasedOut()) continue;
            if (matchesCard(c, cardNorm)) return true;
        }
        return false;
    }

    static boolean isCommanderOut(Player me) {
        for (Card c : me.getCardsIn(ZoneType.Battlefield)) {
            if (!c.isPhasedOut() && c.isCommander() && me.getCommanders().contains(c)) {
                return true;
            }
        }
        return false;
    }

    static boolean hasOpponentStackEntry(Game game, Player me) {
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (si.getActivatingPlayer() != null && !me.equals(si.getActivatingPlayer())) {
                return true;
            }
        }
        return false;
    }

    static boolean hasOwnStackEntry(Game game, Player me) {
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (me.equals(si.getActivatingPlayer())) {
                return true;
            }
        }
        return false;
    }

    static int countLands(Player me) {
        int n = 0;
        for (Card c : me.getCardsIn(ZoneType.Battlefield)) {
            if (!c.isPhasedOut() && c.isLand()) n++;
        }
        return n;
    }

    static int countTotalMana(Player me) {
        int n = me.getManaPool().totalMana();
        for (Card c : me.getCardsIn(ZoneType.Battlefield)) {
            if (c.isPhasedOut()) continue;
            if (c.isLand() || !c.getManaAbilities().isEmpty()) {
                n++;
            }
        }
        return n;
    }

    static int countUntappedMana(Player me) {
        int n = me.getManaPool().totalMana();
        for (Card c : me.getCardsIn(ZoneType.Battlefield)) {
            if (c.isPhasedOut() || c.isTapped()) continue;
            if (c.isCreature() && c.isSick() && !c.hasKeyword("Haste")) continue;
            if (c.isLand() || !c.getManaAbilities().isEmpty()) {
                n++;
            }
        }
        return n;
    }

    static int currentRound(Game game) {
        int turn = Math.max(1, game.getPhaseHandler().getTurn());
        int seats = Math.max(1, game.getRegisteredPlayers().size());
        return 1 + (turn - 1) / seats;
    }

    static int countOppCreatures(Game game, Player me, boolean nonlegendaryOnly) {
        int total = 0;
        for (Player opp : me.getOpponents()) {
            if (!opp.isInGame()) continue;
            for (Card c : opp.getCreaturesInPlay()) {
                if (c.isPhasedOut()) continue;
                if (nonlegendaryOnly && c.getType().isLegendary()) continue;
                total++;
            }
        }
        return total;
    }

    static int maxOppCreatures(Game game, Player me, boolean nonlegendaryOnly) {
        int max = 0;
        for (Player opp : me.getOpponents()) {
            if (!opp.isInGame()) continue;
            int cnt = 0;
            for (Card c : opp.getCreaturesInPlay()) {
                if (c.isPhasedOut()) continue;
                if (nonlegendaryOnly && c.getType().isLegendary()) continue;
                cnt++;
            }
            if (cnt > max) max = cnt;
        }
        return max;
    }

    static int countOppNonlands(Game game, Player me, boolean nonlegendaryOnly) {
        int total = 0;
        for (Player opp : me.getOpponents()) {
            if (!opp.isInGame()) continue;
            for (Card c : opp.getCardsIn(ZoneType.Battlefield)) {
                if (c.isPhasedOut() || c.isLand()) continue;
                if (nonlegendaryOnly && c.getType().isLegendary()) continue;
                total++;
            }
        }
        return total;
    }

    static int minOppLife(Game game, Player me) {
        int min = Integer.MAX_VALUE;
        for (Player opp : me.getOpponents()) {
            if (opp.isInGame()) {
                min = Math.min(min, opp.getLife());
            }
        }
        return min == Integer.MAX_VALUE ? 40 : min;
    }

    /**
     * Count cards in {@code zone} matching {@code typeSpec}.
     * When {@code anyCommaAlternative} is true, comma-separated tokens are ORed (e.g. {@code "Instant,Sorcery"});
     * within each clause, whitespace-separated tokens are ANDed (e.g. {@code "Legendary Wizard"}).
     */
    static int countMatchingTypesInZone(Player me, ZoneType zone, String typeSpec, boolean anyCommaAlternative) {
        String[] clauses = anyCommaAlternative ? typeSpec.split(",") : new String[]{typeSpec};
        int count = 0;
        for (Card c : me.getCardsIn(zone)) {
            if (zone == ZoneType.Battlefield && c.isPhasedOut()) continue;
            for (String rawClause : clauses) {
                String clause = rawClause.trim();
                if (clause.isEmpty()) continue;
                boolean ok = true;
                for (String tok : clause.split("\\s+")) {
                    if (!cardHasTypeToken(c, tok)) {
                        ok = false;
                        break;
                    }
                }
                if (ok) {
                    count++;
                    break;
                }
            }
        }
        return count;
    }

    private static boolean cardHasTypeToken(Card c, String tok) {
        if ("Legendary".equalsIgnoreCase(tok)) return c.getType().isLegendary();
        if ("Creature".equalsIgnoreCase(tok)) return c.isCreature();
        if ("Artifact".equalsIgnoreCase(tok)) return c.isArtifact();
        if ("Enchantment".equalsIgnoreCase(tok)) return c.isEnchantment();
        if ("Instant".equalsIgnoreCase(tok)) return c.isInstant();
        if ("Sorcery".equalsIgnoreCase(tok)) return c.isSorcery();
        if ("Planeswalker".equalsIgnoreCase(tok)) return c.isPlaneswalker();
        if ("Land".equalsIgnoreCase(tok)) return c.isLand();
        return c.getType().hasStringType(tok);
    }

    static boolean hasLethalAttack(Game game, Player me) {
        int minLife = minOppLife(game, me);
        if (minLife <= 0) return true;
        int totalPower = 0;
        for (Card c : me.getCreaturesInPlay()) {
            if (!c.isPhasedOut() && !c.isTapped() && CombatUtil.canAttack(c)) {
                totalPower += Math.max(0, c.getNetPower());
            }
        }
        return totalPower >= minLife;
    }

    // ---- Primitive 1: Mulligan Rubric ------------------------------------------------------------

    static final class MulliganDecision {
        final boolean keep;
        final double score;
        final String reason;

        MulliganDecision(boolean keep, double score, String reason) {
            this.keep = keep;
            this.score = score;
            this.reason = reason;
        }
    }

    static final class MulliganRule {
        final int minLands;
        final int maxLands;
        final int minColors;
        final Set<String> requiredColors;
        final double keepScore;
        final int keepAtCards;
        final Set<String> rampCards;
        final Set<String> earlyPlays;
        final Set<String> engineCards;
        final Set<String> avoidInOpener;
        final List<String> bottomPriority;
        final List<String> keepPriority;

        MulliganRule(int minLands, int maxLands, int minColors, Set<String> requiredColors,
                     double keepScore, int keepAtCards, Set<String> rampCards, Set<String> earlyPlays,
                     Set<String> engineCards, Set<String> avoidInOpener,
                     List<String> bottomPriority, List<String> keepPriority) {
            this.minLands = minLands;
            this.maxLands = maxLands;
            this.minColors = minColors;
            this.requiredColors = requiredColors;
            this.keepScore = keepScore;
            this.keepAtCards = keepAtCards;
            this.rampCards = rampCards;
            this.earlyPlays = earlyPlays;
            this.engineCards = engineCards;
            this.avoidInOpener = avoidInOpener;
            this.bottomPriority = bottomPriority;
            this.keepPriority = keepPriority;
        }

        static MulliganRule fromJson(JsonObject o, Set<String> allowed) {
            int minLands = Math.max(0, optInt(o, "min_lands", 2));
            int maxLands = Math.max(minLands, optInt(o, "max_lands", 5));
            int minColors = Math.max(0, optInt(o, "min_colors", 1));
            Set<String> reqColors = new HashSet<>();
            if (o.has("required_colors") && o.get("required_colors").isJsonArray()) {
                for (JsonElement el : o.getAsJsonArray("required_colors")) {
                    String col = el.getAsString().trim().toUpperCase(Locale.ROOT);
                    if (!Set.of("W", "U", "B", "R", "G").contains(col)) {
                        throw new IllegalArgumentException("Invalid required_colors entry: " + col);
                    }
                    reqColors.add(col);
                }
            }
            double keepScore = optDouble(o, "keep_score", 1.5);
            int keepAtCards = Math.max(4, Math.min(7, optInt(o, "keep_at_cards", 5)));
            Set<String> ramp = cardSet(o, "ramp_cards", allowed, "mulligan");
            Set<String> early = cardSet(o, "early_plays", allowed, "mulligan");
            Set<String> engine = cardSet(o, "engine_cards", allowed, "mulligan");
            Set<String> avoid = cardSet(o, "avoid_in_opener", allowed, "mulligan");
            List<String> bottom = cardList(o, "bottom_priority", allowed, "mulligan");
            List<String> keep = cardList(o, "keep_priority", allowed, "mulligan");
            return new MulliganRule(minLands, maxLands, minColors, Collections.unmodifiableSet(reqColors),
                    keepScore, keepAtCards, ramp, early, engine, avoid, bottom, keep);
        }

        MulliganDecision evaluate(Player me, int cardsToReturn) {
            CardCollectionView hand = me.getCardsIn(ZoneType.Hand);
            int handSize = hand.size();
            int effectiveSize = handSize - Math.max(0, cardsToReturn);
            int lands = 0;
            Set<String> colors = new HashSet<>();
            boolean hasAnyColor = false;
            int rampHits = 0;
            int earlyHits = 0;
            int engineHits = 0;
            int cheapOther = 0;
            int avoidHits = 0;

            for (Card c : hand) {
                if (c.isLand()) {
                    lands++;
                    if (collectLandColors(c, colors)) {
                        hasAnyColor = true;
                    }
                    continue;
                }
                String cn = norm(c.getName());
                String cf = norm(frontFace(c.getName()));
                boolean isRamp = rampCards.contains(cn) || rampCards.contains(cf);
                boolean isEarly = earlyPlays.contains(cn) || earlyPlays.contains(cf);
                boolean isEngine = engineCards.contains(cn) || engineCards.contains(cf);
                boolean isAvoid = avoidInOpener.contains(cn) || avoidInOpener.contains(cf);
                if (isRamp) rampHits++;
                if (isEarly) earlyHits++;
                if (isEngine) engineHits++;
                if (isAvoid) avoidHits++;
                if (!isRamp && !isEarly && !isEngine && !isAvoid && c.getCMC() <= 3) {
                    cheapOther++;
                }
            }

            if (effectiveSize <= 4) {
                return new MulliganDecision(true, 10.0, "auto-keep at " + effectiveSize + " cards");
            }
            if (effectiveSize <= keepAtCards && lands >= 1 && lands <= maxLands) {
                return new MulliganDecision(true, 5.0, "auto-keep playable " + effectiveSize + "-card hand (" + lands + " lands)");
            }
            if (lands < minLands) {
                return new MulliganDecision(false, -2.0, "too few lands (" + lands + " < " + minLands + ")");
            }
            if (lands > maxLands) {
                return new MulliganDecision(false, -2.0, "too many lands (" + lands + " > " + maxLands + ")");
            }

            int distinctColors = hasAnyColor ? Math.max(colors.size(), Math.max(minColors, requiredColors.size())) : colors.size();
            if (!hasAnyColor) {
                for (String req : requiredColors) {
                    if (!colors.contains(req)) {
                        return new MulliganDecision(false, -1.5, "missing required color " + req);
                    }
                }
            }
            if (distinctColors < minColors) {
                return new MulliganDecision(false, -1.0, "too few colors (" + distinctColors + " < " + minColors + ")");
            }

            double score = 0.0;
            if (lands >= 3 && lands <= 4) {
                score += 1.0;
            }
            score += 1.5 * rampHits;
            score += 1.0 * earlyHits;
            score += 1.0 * engineHits;
            score += 0.5 * cheapOther;
            int excessAvoid = Math.max(0, avoidHits - Math.max(0, cardsToReturn));
            score -= 0.75 * excessAvoid;

            double threshold = keepScore - 0.5 * Math.max(0, cardsToReturn);
            boolean keep = score >= threshold;
            String why = String.format(Locale.ROOT, "score=%.2f %s %.2f (lands=%d, ramp=%d, early=%d, engine=%d)",
                    score, keep ? ">=" : "<", threshold, lands, rampHits, earlyHits, engineHits);
            return new MulliganDecision(keep, score, why);
        }

        CardCollection chooseBottoms(CardCollectionView hand, int cardsToReturn) {
            List<Card> remaining = new ArrayList<>(hand);
            CardCollection bottomed = new CardCollection();
            int totalLands = 0;
            for (Card c : remaining) {
                if (c.isLand()) totalLands++;
            }
            int landFloor = Math.max(minLands, Math.min(3, totalLands));

            for (int k = 0; k < cardsToReturn && !remaining.isEmpty(); k++) {
                int curLands = 0;
                for (Card c : remaining) {
                    if (c.isLand()) curLands++;
                }
                Card worst = null;
                int worstScore = Integer.MIN_VALUE;
                for (Card c : remaining) {
                    int s = bottomScore(c, curLands, landFloor);
                    if (s > worstScore) {
                        worstScore = s;
                        worst = c;
                    }
                }
                if (worst != null) {
                    remaining.remove(worst);
                    bottomed.add(worst);
                }
            }
            return bottomed;
        }

        private int bottomScore(Card c, int currentLands, int landFloor) {
            String cn = norm(c.getName());
            String cf = norm(frontFace(c.getName()));
            if (c.isLand()) {
                if (currentLands <= landFloor) {
                    return -1000;
                }
                if (currentLands > Math.max(3, maxLands - 1)) {
                    Set<String> cols = new HashSet<>();
                    boolean any = collectLandColors(c, cols);
                    // Bottom excess basics/monocolor before rainbow/dual lands
                    return any ? 120 : (cols.size() <= 1 ? 260 : 180);
                }
                return -250;
            }
            int bp = indexIn(bottomPriority, cn, cf);
            if (bp >= 0) {
                return 500 - Math.min(bp, 200);
            }
            int kp = indexIn(keepPriority, cn, cf);
            if (kp >= 0) {
                return -400 + Math.min(kp, 100);
            }
            int score = c.getCMC() * 15;
            if (avoidInOpener.contains(cn) || avoidInOpener.contains(cf)) score += 300;
            if (rampCards.contains(cn) || rampCards.contains(cf)) score -= 300;
            if (earlyPlays.contains(cn) || earlyPlays.contains(cf)) score -= 200;
            if (engineCards.contains(cn) || engineCards.contains(cf)) score -= 150;
            return score;
        }

        private static int indexIn(List<String> list, String cn, String cf) {
            for (int i = 0; i < list.size(); i++) {
                String x = list.get(i);
                if (x.equals(cn) || x.equals(cf)) return i;
            }
            return -1;
        }

        private static boolean collectLandColors(Card land, Set<String> out) {
            boolean any = false;
            if (land.getType().hasSubtype("Plains")) out.add("W");
            if (land.getType().hasSubtype("Island")) out.add("U");
            if (land.getType().hasSubtype("Swamp")) out.add("B");
            if (land.getType().hasSubtype("Mountain")) out.add("R");
            if (land.getType().hasSubtype("Forest")) out.add("G");
            for (SpellAbility ma : land.getManaAbilities()) {
                if (ma.getManaPart() == null) continue;
                String prod = ma.getManaPart().getOrigProduced();
                if (prod == null) continue;
                if (prod.contains("Any") || prod.contains("All") || prod.contains("Combo")) {
                    any = true;
                }
                if (prod.contains("W")) out.add("W");
                if (prod.contains("U")) out.add("U");
                if (prod.contains("B")) out.add("B");
                if (prod.contains("R")) out.add("R");
                if (prod.contains("G")) out.add("G");
            }
            String text = land.getOracleText();
            if (text != null && !text.isEmpty()) {
                String lower = text.toLowerCase(Locale.ROOT);
                if (lower.contains("any color") || lower.contains("commander's color identity") || lower.contains("basic land")) {
                    any = true;
                }
                if (lower.contains("search your library for")) {
                    if (text.contains("Plains")) out.add("W");
                    if (text.contains("Island")) out.add("U");
                    if (text.contains("Swamp")) out.add("B");
                    if (text.contains("Mountain")) out.add("R");
                    if (text.contains("Forest")) out.add("G");
                }
            }
            return any;
        }
    }

    // ---- Primitive 2: Tutor Decision Trees & Gifts Piles -----------------------------------------

    static final class TutorRule {
        final String name;
        final boolean wildcardSource;
        final String sourceNorm;
        final List<Condition> when;
        final List<String> giftsPile;
        final List<String> targets;

        TutorRule(String name, boolean wildcardSource, String sourceNorm, List<Condition> when,
                  List<String> giftsPile, List<String> targets) {
            this.name = name;
            this.wildcardSource = wildcardSource;
            this.sourceNorm = sourceNorm;
            this.when = when;
            this.giftsPile = giftsPile;
            this.targets = targets;
        }

        static TutorRule fromJson(JsonObject o, Set<String> allowed) {
            String name = optStr(o, "name", "");
            String src = optStr(o, "source", "*").trim();
            boolean wildcard = src.isEmpty() || "*".equals(src);
            String srcNorm = wildcard ? "*" : requireCard(src, allowed, "tutors.source");
            List<Condition> when = Condition.listFromJson(o, "when", allowed, "tutors");
            List<String> giftsPile = cardList(o, "gifts_pile", allowed, "tutors");
            if (giftsPile.size() > 4) {
                throw new IllegalArgumentException("DeckBrain tutors.gifts_pile may contain at most 4 cards");
            }
            List<String> targets = cardList(o, "targets", allowed, "tutors");
            if (giftsPile.isEmpty() && targets.isEmpty()) {
                throw new IllegalArgumentException("DeckBrain tutor rule '" + name + "' has no targets or gifts_pile");
            }
            return new TutorRule(name, wildcard, srcNorm, when, giftsPile, targets);
        }

        boolean matchesSource(SpellAbility sa) {
            if (wildcardSource) return true;
            if (sa == null || sa.getHostCard() == null) return false;
            return matchesCard(sa.getHostCard(), sourceNorm);
        }
    }

    /** Pick a single card from {@code fetchList} using the first matching tutor rule, or {@code null} if none matches. */
    Card chooseSingleTutor(Game game, Player me, SpellAbility sa, List<Card> fetchList) {
        if (tutors.isEmpty() || fetchList == null || fetchList.isEmpty()) return null;
        for (TutorRule rule : tutors) {
            if (!rule.matchesSource(sa)) continue;
            if (!allMatch(rule.when, game, me)) continue;
            Card found = firstMatch(rule.giftsPile, fetchList);
            if (found != null) return found;
            found = firstMatch(rule.targets, fetchList);
            if (found != null) return found;
        }
        return null;
    }

    /** Pick {@code min..max} cards from {@code fetchList} using the first matching tutor rule, or {@code null} if none matches. */
    List<Card> chooseMultiTutor(Game game, Player me, SpellAbility sa, List<Card> fetchList,
                                int min, int max, boolean differentNames) {
        if (tutors.isEmpty() || fetchList == null || fetchList.isEmpty() || max <= 0) return null;
        for (TutorRule rule : tutors) {
            if (!rule.matchesSource(sa)) continue;
            if (!allMatch(rule.when, game, me)) continue;
            List<Card> picked = new ArrayList<>();
            Set<String> seenNames = new HashSet<>();
            collectMatches(rule.giftsPile, fetchList, picked, seenNames, max, differentNames);
            collectMatches(rule.targets, fetchList, picked, seenNames, max, differentNames);
            if (picked.isEmpty()) continue;
            if (picked.size() < min) {
                for (Card c : fetchList) {
                    if (picked.size() >= min) break;
                    if (picked.contains(c)) continue;
                    String cn = norm(c.getName());
                    if (differentNames && seenNames.contains(cn)) continue;
                    picked.add(c);
                    seenNames.add(cn);
                }
            }
            if (picked.size() >= min) {
                return picked;
            }
        }
        return null;
    }

    private static Card firstMatch(List<String> priority, List<Card> fetchList) {
        for (String want : priority) {
            for (Card c : fetchList) {
                if (matchesCard(c, want)) return c;
            }
        }
        return null;
    }

    private static void collectMatches(List<String> priority, List<Card> fetchList, List<Card> out,
                                       Set<String> seenNames, int max, boolean differentNames) {
        for (String want : priority) {
            if (out.size() >= max) return;
            for (Card c : fetchList) {
                if (out.size() >= max) return;
                if (out.contains(c)) continue;
                if (!matchesCard(c, want)) continue;
                String cn = norm(c.getName());
                if (differentNames && seenNames.contains(cn)) continue;
                out.add(c);
                seenNames.add(cn);
                break;
            }
        }
    }

    // ---- Primitive 3: Synergy Weights ------------------------------------------------------------

    static final class SynergyWeight {
        final String cardNorm;
        final String zone; // "battlefield", "hand", "graveyard", "any"
        final double base;
        final int targetBonus;
        final List<Condition> when;

        SynergyWeight(String cardNorm, String zone, double base, int targetBonus, List<Condition> when) {
            this.cardNorm = cardNorm;
            this.zone = zone;
            this.base = base;
            this.targetBonus = targetBonus;
            this.when = when;
        }

        static SynergyWeight fromJson(JsonObject o, Set<String> allowed) {
            String cardNorm = requireCard(optStr(o, "card", ""), allowed, "synergy_weights.card");
            String zone = optStr(o, "zone", "battlefield").trim().toLowerCase(Locale.ROOT);
            if (!Set.of("battlefield", "hand", "graveyard", "any").contains(zone)) {
                throw new IllegalArgumentException("Invalid synergy_weights zone: " + zone);
            }
            double base = Math.max(-1.0, Math.min(1.0, optDouble(o, "base", 0.0)));
            int targetBonus = o.has("target_bonus") && !o.get("target_bonus").isJsonNull()
                    ? o.get("target_bonus").getAsInt()
                    : (int) Math.round(base * 600.0);
            List<Condition> when = Condition.listFromJson(o, "when", allowed, "synergy_weights");
            return new SynergyWeight(cardNorm, zone, base, targetBonus, when);
        }

        boolean cardPresent(Player me) {
            return switch (zone) {
                case "battlefield" -> hasCardInZone(me, ZoneType.Battlefield, cardNorm);
                case "hand" -> hasCardInZone(me, ZoneType.Hand, cardNorm);
                case "graveyard" -> hasCardInZone(me, ZoneType.Graveyard, cardNorm);
                default -> hasCardInZone(me, ZoneType.Battlefield, cardNorm)
                        || hasCardInZone(me, ZoneType.Hand, cardNorm)
                        || hasCardInZone(me, ZoneType.Graveyard, cardNorm);
            };
        }

        boolean zoneMatchesCard(Card c) {
            if ("any".equals(zone) || c.getZone() == null) return true;
            ZoneType z = c.getZone().getZoneType();
            return switch (zone) {
                case "battlefield" -> z == ZoneType.Battlefield;
                case "hand" -> z == ZoneType.Hand;
                case "graveyard" -> z == ZoneType.Graveyard;
                default -> true;
            };
        }
    }

    /** Additive log-odds synergy bonus for {@code me} in {@link SearchEval}, clamped to {@code [-1.5, 1.5]}. */
    double evaluateSynergyUtility(Game game, Player me) {
        if (synergyWeights.isEmpty() || me == null || !me.isInGame()) return 0.0;
        double sum = 0.0;
        for (SynergyWeight w : synergyWeights) {
            if (w.base == 0.0) continue;
            if (w.cardPresent(me) && allMatch(w.when, game, me)) {
                sum += w.base;
            }
        }
        return Math.max(-MAX_SYNERGY_UTILITY, Math.min(MAX_SYNERGY_UTILITY, sum));
    }

    /** Bonus for {@link SearchPlayerController#targetValue} when scoring candidate targets. */
    int targetValueBonus(Game game, Player me, Card c) {
        if (synergyWeights.isEmpty() || c == null || me == null) return 0;
        int bonus = 0;
        for (SynergyWeight w : synergyWeights) {
            if (w.targetBonus == 0) continue;
            if (matchesCard(c, w.cardNorm) && w.zoneMatchesCard(c) && allMatch(w.when, game, me)) {
                bonus += w.targetBonus;
            }
        }
        return bonus;
    }

    // ---- Primitive 4: Timing Guards --------------------------------------------------------------

    static final class HoldRule {
        final String cardNorm;
        final boolean allowIfLethal;
        final boolean allowIfStackThreat;
        final boolean allowOnOwnStack;
        final boolean allowInCombat;
        final int allowIfOppCreaturesGe;
        final int allowIfLifeLe;

        HoldRule(String cardNorm, boolean allowIfLethal, boolean allowIfStackThreat, boolean allowOnOwnStack,
                 boolean allowInCombat, int allowIfOppCreaturesGe, int allowIfLifeLe) {
            this.cardNorm = cardNorm;
            this.allowIfLethal = allowIfLethal;
            this.allowIfStackThreat = allowIfStackThreat;
            this.allowOnOwnStack = allowOnOwnStack;
            this.allowInCombat = allowInCombat;
            this.allowIfOppCreaturesGe = allowIfOppCreaturesGe;
            this.allowIfLifeLe = allowIfLifeLe;
        }

        static HoldRule fromJson(JsonObject o, Set<String> allowed) {
            String card = requireCard(optStr(o, "card", ""), allowed, "timing_guards.hold_for_opponent_turn");
            return new HoldRule(
                    card,
                    optBool(o, "allow_if_lethal", true),
                    optBool(o, "allow_if_stack_threat", true),
                    optBool(o, "allow_on_own_stack", false),
                    optBool(o, "allow_in_combat", false),
                    optInt(o, "allow_if_opp_creatures_ge", Integer.MAX_VALUE),
                    optInt(o, "allow_if_life_le", 0)
            );
        }

        boolean shouldHold(Game game, Player me) {
            if (!game.getPhaseHandler().isPlayerTurn(me)) {
                return false; // opponent's turn: cast freely
            }
            if (!game.getStack().isEmpty()) {
                if (allowIfStackThreat && hasOpponentStackEntry(game, me)) return false;
                if (allowOnOwnStack && hasOwnStackEntry(game, me)) return false;
                return true;
            }
            PhaseType phase = game.getPhaseHandler().getPhase();
            if (allowInCombat && phase != null && phase.name().startsWith("COMBAT_")) {
                return false;
            }
            if (allowIfLethal && hasLethalAttack(game, me)) {
                return false;
            }
            if (allowIfLifeLe > 0 && me.getLife() <= allowIfLifeLe) {
                return false;
            }
            if (allowIfOppCreaturesGe < Integer.MAX_VALUE && countOppCreatures(game, me, false) >= allowIfOppCreaturesGe) {
                return false;
            }
            return true;
        }
    }

    static final class SweeperRule {
        final String cardNorm;
        final int minOppCreatures;
        final int minOppNonlands;
        final int maxOwnAdvantage;
        final boolean nonlegendaryOnly;
        final int ignoreIfLifeLe;

        SweeperRule(String cardNorm, int minOppCreatures, int minOppNonlands, int maxOwnAdvantage,
                    boolean nonlegendaryOnly, int ignoreIfLifeLe) {
            this.cardNorm = cardNorm;
            this.minOppCreatures = minOppCreatures;
            this.minOppNonlands = minOppNonlands;
            this.maxOwnAdvantage = maxOwnAdvantage;
            this.nonlegendaryOnly = nonlegendaryOnly;
            this.ignoreIfLifeLe = ignoreIfLifeLe;
        }

        static SweeperRule fromJson(JsonObject o, Set<String> allowed) {
            String card = requireCard(optStr(o, "card", ""), allowed, "timing_guards.sweeper_restraint");
            return new SweeperRule(
                    card,
                    Math.max(0, optInt(o, "min_opp_creatures", 2)),
                    Math.max(0, optInt(o, "min_opp_nonlands", 0)),
                    optInt(o, "max_own_advantage", 1),
                    optBool(o, "nonlegendary_only", false),
                    optInt(o, "ignore_if_life_le", 15)
            );
        }

        boolean shouldRestrain(Game game, Player me) {
            if (me.getLife() <= ignoreIfLifeLe) {
                return false;
            }
            int oppCreatures = countOppCreatures(game, me, nonlegendaryOnly);
            int maxOpp = maxOppCreatures(game, me, nonlegendaryOnly);
            int oppNonlands = minOppNonlands > 0 ? countOppNonlands(game, me, nonlegendaryOnly) : 0;
            boolean enoughTargets = oppCreatures >= minOppCreatures
                    || (minOppNonlands > 0 && oppNonlands >= minOppNonlands);
            if (!enoughTargets) {
                return true;
            }
            int myAffected = 0;
            for (Card c : me.getCreaturesInPlay()) {
                if (c.isPhasedOut()) continue;
                if (nonlegendaryOnly && c.getType().isLegendary()) continue;
                myAffected++;
            }
            return (myAffected - maxOpp) > maxOwnAdvantage;
        }
    }

    static final class TimingGuards {
        static final TimingGuards EMPTY = new TimingGuards(Collections.emptyMap(), Collections.emptyMap());

        final Map<String, HoldRule> holdRules;
        final Map<String, SweeperRule> sweeperRules;

        TimingGuards(Map<String, HoldRule> holdRules, Map<String, SweeperRule> sweeperRules) {
            this.holdRules = holdRules;
            this.sweeperRules = sweeperRules;
        }

        static TimingGuards fromJson(JsonObject o, Set<String> allowed) {
            Map<String, HoldRule> hold = new HashMap<>();
            if (o.has("hold_for_opponent_turn") && o.get("hold_for_opponent_turn").isJsonArray()) {
                for (JsonElement el : o.getAsJsonArray("hold_for_opponent_turn")) {
                    HoldRule r;
                    if (el.isJsonPrimitive()) {
                        String c = requireCard(el.getAsString(), allowed, "timing_guards.hold_for_opponent_turn");
                        r = new HoldRule(c, true, true, false, false, Integer.MAX_VALUE, 0);
                    } else {
                        r = HoldRule.fromJson(el.getAsJsonObject(), allowed);
                    }
                    hold.put(r.cardNorm, r);
                }
            }
            // Alias hold_until_threat into the same map for convenience
            if (o.has("hold_until_threat") && o.get("hold_until_threat").isJsonArray()) {
                for (JsonElement el : o.getAsJsonArray("hold_until_threat")) {
                    HoldRule r;
                    if (el.isJsonPrimitive()) {
                        String c = requireCard(el.getAsString(), allowed, "timing_guards.hold_until_threat");
                        r = new HoldRule(c, true, true, false, false, Integer.MAX_VALUE, 0);
                    } else {
                        r = HoldRule.fromJson(el.getAsJsonObject(), allowed);
                    }
                    hold.putIfAbsent(r.cardNorm, r);
                }
            }
            Map<String, SweeperRule> sweep = new HashMap<>();
            if (o.has("sweeper_restraint") && o.get("sweeper_restraint").isJsonArray()) {
                for (JsonElement el : o.getAsJsonArray("sweeper_restraint")) {
                    SweeperRule r;
                    if (el.isJsonPrimitive()) {
                        String c = requireCard(el.getAsString(), allowed, "timing_guards.sweeper_restraint");
                        r = new SweeperRule(c, 2, 0, 1, false, 15);
                    } else {
                        r = SweeperRule.fromJson(el.getAsJsonObject(), allowed);
                    }
                    sweep.put(r.cardNorm, r);
                }
            }
            return new TimingGuards(Collections.unmodifiableMap(hold), Collections.unmodifiableMap(sweep));
        }

        boolean isEmpty() {
            return holdRules.isEmpty() && sweeperRules.isEmpty();
        }
    }

    /** Whether a priority play should be held/suppressed by timing guards or sweeper restraint. */
    boolean shouldHoldPlay(Game game, Player me, SpellAbility sa, BrainStats stats) {
        if (timingGuards.isEmpty() || sa == null || sa.getHostCard() == null || sa.isLandAbility()) {
            return false;
        }
        Card host = sa.getHostCard();
        String cn = norm(host.getName());
        String cf = norm(frontFace(host.getName()));
        HoldRule hr = timingGuards.holdRules.get(cn);
        if (hr == null) hr = timingGuards.holdRules.get(cf);
        if (hr != null && hr.shouldHold(game, me)) {
            if (stats != null) stats.timingGuardsFired++;
            return true;
        }
        SweeperRule sr = timingGuards.sweeperRules.get(cn);
        if (sr == null) sr = timingGuards.sweeperRules.get(cf);
        if (sr != null && sr.shouldRestrain(game, me)) {
            if (stats != null) {
                stats.timingGuardsFired++;
                stats.sweeperGuardsFired++;
            }
            return true;
        }
        return false;
    }

    // ---- Primitive 5: Priority Whitelist ---------------------------------------------------------

    boolean isPriorityWhitelisted(SpellAbility sa) {
        if (priorityWhitelist.isEmpty() || sa == null || sa.getHostCard() == null || sa.isLandAbility()) {
            return false;
        }
        Card host = sa.getHostCard();
        return priorityWhitelist.contains(norm(host.getName()))
                || priorityWhitelist.contains(norm(frontFace(host.getName())));
    }

    // ---- Primitive 6: Combo Loops ----------------------------------------------------------------

    static final class ComboStepSpec {
        final String cardNorm;
        final String abilityContains; // lowercase substring match, empty = any non-land ability
        final boolean isSpell;
        final boolean targetOpponent;

        ComboStepSpec(String cardNorm, String abilityContains, boolean isSpell, boolean targetOpponent) {
            this.cardNorm = cardNorm;
            this.abilityContains = abilityContains;
            this.isSpell = isSpell;
            this.targetOpponent = targetOpponent;
        }

        static ComboStepSpec fromJson(JsonObject o, Set<String> allowed) {
            String card = requireCard(optStr(o, "card", ""), allowed, "combo_loops.steps.card");
            String contains = optStr(o, "ability_contains", "").trim().toLowerCase(Locale.ROOT);
            boolean isSpell = optBool(o, "is_spell", false);
            boolean targetOpp = optBool(o, "target_opponent", false);
            return new ComboStepSpec(card, contains, isSpell, targetOpp);
        }

        boolean matches(SpellAbility sa) {
            if (sa == null || sa.getHostCard() == null) return false;
            if (sa.isSpell() != isSpell) return false;
            if (!matchesCard(sa.getHostCard(), cardNorm)) return false;
            if (!abilityContains.isEmpty()) {
                String desc = sa.getDescription() != null ? sa.getDescription().toLowerCase(Locale.ROOT) : "";
                return desc.contains(abilityContains);
            }
            return true;
        }
    }

    static final class ComboLoopRule {
        final String name;
        final List<String> requiresInPlay;
        final List<String> requiresInHand;
        final List<Condition> when;
        final List<ComboStepSpec> steps;
        final int repeat;
        final boolean floatMana;
        final boolean onlyMyMain;
        final int stopAtPoolMana;
        final int maxTriggersPerTurn;
        final int maxTriggersPerGame;

        ComboLoopRule(String name, List<String> requiresInPlay, List<String> requiresInHand,
                      List<Condition> when, List<ComboStepSpec> steps, int repeat, boolean floatMana,
                      boolean onlyMyMain, int stopAtPoolMana, int maxTriggersPerTurn, int maxTriggersPerGame) {
            this.name = name;
            this.requiresInPlay = requiresInPlay;
            this.requiresInHand = requiresInHand;
            this.when = when;
            this.steps = steps;
            this.repeat = repeat;
            this.floatMana = floatMana;
            this.onlyMyMain = onlyMyMain;
            this.stopAtPoolMana = stopAtPoolMana;
            this.maxTriggersPerTurn = maxTriggersPerTurn;
            this.maxTriggersPerGame = maxTriggersPerGame;
        }

        static ComboLoopRule fromJson(JsonObject o, Set<String> allowed) {
            String name = optStr(o, "name", "loop");
            List<String> reqPlay = cardList(o, "requires_in_play", allowed, "combo_loops");
            List<String> reqHand = cardList(o, "requires_in_hand", allowed, "combo_loops");
            List<Condition> when = Condition.listFromJson(o, "when", allowed, "combo_loops");
            List<ComboStepSpec> steps = new ArrayList<>();
            if (o.has("steps") && o.get("steps").isJsonArray()) {
                for (JsonElement el : o.getAsJsonArray("steps")) {
                    steps.add(ComboStepSpec.fromJson(el.getAsJsonObject(), allowed));
                }
            }
            if (steps.isEmpty()) {
                throw new IllegalArgumentException("DeckBrain combo_loops '" + name + "' must define at least one step");
            }
            int repeat = Math.max(1, Math.min(100, optInt(o, "repeat", 10)));
            boolean floatMana = optBool(o, "float_mana", false);
            boolean onlyMyMain = optBool(o, "only_my_main", true);
            int stopPool = Math.max(0, optInt(o, "stop_at_pool_mana", 30));
            int perTurn = Math.max(1, optInt(o, "max_triggers_per_turn", 1));
            int perGame = Math.max(1, optInt(o, "max_triggers_per_game", 3));
            return new ComboLoopRule(name, reqPlay, reqHand, when, Collections.unmodifiableList(steps),
                    repeat, floatMana, onlyMyMain, stopPool, perTurn, perGame);
        }

        boolean canStart(Game game, Player me, int triggersThisTurn, int triggersThisGame) {
            if (triggersThisTurn >= maxTriggersPerTurn || triggersThisGame >= maxTriggersPerGame) {
                return false;
            }
            if (onlyMyMain) {
                PhaseType phase = game.getPhaseHandler().getPhase();
                if (!game.getPhaseHandler().isPlayerTurn(me)
                        || (phase != PhaseType.MAIN1 && phase != PhaseType.MAIN2)
                        || !game.getStack().isEmpty()) {
                    return false;
                }
            }
            if (stopAtPoolMana > 0 && me.getManaPool().totalMana() >= stopAtPoolMana) {
                return false;
            }
            for (String req : requiresInPlay) {
                if (!hasCardInZone(me, ZoneType.Battlefield, req)) return false;
            }
            for (String req : requiresInHand) {
                if (!hasCardInZone(me, ZoneType.Hand, req)) return false;
            }
            return allMatch(when, game, me);
        }
    }

    // ---- Telemetry -------------------------------------------------------------------------------

    static final class BrainStats {
        int mulliganDecisions;
        int mulliganKeeps;
        int mulliganMulls;
        int mulliganBottoms;
        int tutorRulesFired;
        int timingGuardsFired;
        int sweeperGuardsFired;
        int whitelistPromotions;
        int synergyEvals;
        int comboLoopsStarted;
        int comboLoopActions;

        JsonObject toJson() {
            JsonObject o = new JsonObject();
            o.addProperty("mulligan_decisions", mulliganDecisions);
            o.addProperty("mulligan_keeps", mulliganKeeps);
            o.addProperty("mulligan_mulls", mulliganMulls);
            o.addProperty("mulligan_bottoms", mulliganBottoms);
            o.addProperty("tutor_rules_fired", tutorRulesFired);
            o.addProperty("timing_guards_fired", timingGuardsFired);
            o.addProperty("sweeper_guards_fired", sweeperGuardsFired);
            o.addProperty("whitelist_promotions", whitelistPromotions);
            o.addProperty("synergy_evals", synergyEvals);
            o.addProperty("combo_loops_started", comboLoopsStarted);
            o.addProperty("combo_loop_actions", comboLoopActions);
            return o;
        }
    }
}
