package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import forge.game.Game;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.combat.Combat;
import forge.game.combat.CombatUtil;
import forge.game.keyword.Keyword;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.zone.ZoneType;
import forge.item.IPaperCard;

import java.text.Normalizer;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Compiled Deck Brain: a strictly validated, card-checked strategic ruleset synthesized offline for a deck
 * and executed inside {@link SearchPlayerController} at zero runtime token cost.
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
    static final double MAX_SYNERGY_UTILITY = 0.5;

    private static final Set<String> TOP_LEVEL_KEYS = Set.of(
            "schema_version", "deck_name", "commanders", "notes", "deck_digest",
            "mulligan", "tutors", "synergy_weights", "timing_guards", "priority_whitelist", "combo_loops"
    );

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

    // ---- Card Name Normalization & DFC/MDFC/Adventure Alias Matching -----------------------------

    static String norm(String raw) {
        if (raw == null) return "";
        String s = raw.trim();
        boolean needsFix = false;
        for (int i = 0; i < s.length(); i++) {
            char ch = s.charAt(i);
            if (ch >= 128) {
                needsFix = true;
                break;
            }
        }
        if (needsFix) {
            s = s.replace('\u2019', '\'').replace('\u2018', '\'');
            s = Normalizer.normalize(s, Normalizer.Form.NFKD).replaceAll("\\p{M}", "");
        }
        return s.toLowerCase(Locale.ROOT);
    }

    /** Full normalized name plus every individual face name around {@code " // "} (handles DFC, MDFC, split, adventure). */
    static Set<String> aliases(String raw) {
        if (raw == null || raw.isBlank()) return Collections.emptySet();
        Set<String> out = new HashSet<>();
        out.add(norm(raw));
        if (raw.contains(" // ")) {
            for (String part : raw.split(" // ")) {
                String p = norm(part);
                if (!p.isEmpty()) out.add(p);
            }
        }
        return Collections.unmodifiableSet(out);
    }

    static boolean matchesCard(Card c, Set<String> cardAliases) {
        if (c == null || cardAliases == null || cardAliases.isEmpty()) return false;
        if (cardAliases.contains(norm(c.getName()))) return true;
        IPaperCard pc = c.getPaperCard();
        if (pc != null) {
            if (cardAliases.contains(norm(pc.getName()))) return true;
            if (pc.getDisplayName() != null && cardAliases.contains(norm(pc.getDisplayName()))) return true;
        }
        return false;
    }

    static boolean matchesAnyKey(Card c, Set<String> aliasSet) {
        return matchesCard(c, aliasSet);
    }

    static <T> T lookupByCard(Card c, Map<String, T> byAlias) {
        if (c == null || byAlias.isEmpty()) return null;
        T found = byAlias.get(norm(c.getName()));
        if (found != null) return found;
        IPaperCard pc = c.getPaperCard();
        if (pc != null) {
            found = byAlias.get(norm(pc.getName()));
            if (found != null) return found;
        }
        return null;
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
        checkAllowedKeys(json, TOP_LEVEL_KEYS, "root");
        if (json.has("schema_version") && !json.get("schema_version").isJsonNull()) {
            int ver = requireInt(json.get("schema_version"), "schema_version");
            if (ver != SCHEMA_VERSION) {
                throw new IllegalArgumentException("Unsupported DeckBrain schema_version: " + ver);
            }
        }
        Set<String> allowed = null;
        if (deckCards != null) {
            allowed = new HashSet<>();
            for (String card : deckCards) {
                allowed.addAll(aliases(card));
            }
        }

        String deckName = optStr(json, "deck_name", "");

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
                whitelist.addAll(requireCardAliases(el.getAsString(), allowed, "priority_whitelist"));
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

    private static void checkAllowedKeys(JsonObject obj, Set<String> valid, String where) {
        for (String key : obj.keySet()) {
            if (!valid.contains(key)) {
                throw new IllegalArgumentException("DeckBrain " + where + " has unknown key: " + key);
            }
        }
    }

    private static Set<String> requireCardAliases(String raw, Set<String> allowed, String where) {
        if (raw == null || raw.isBlank()) {
            throw new IllegalArgumentException("DeckBrain " + where + " has empty card name");
        }
        Set<String> al = aliases(raw);
        if (allowed != null) {
            boolean found = false;
            for (String a : al) {
                if (allowed.contains(a)) {
                    found = true;
                    break;
                }
            }
            if (!found) {
                throw new IllegalArgumentException("DeckBrain " + where + " references card not in deck: " + raw);
            }
        }
        return al;
    }

    private static List<Set<String>> cardAliasList(JsonObject obj, String field, Set<String> allowed, String where) {
        List<Set<String>> out = new ArrayList<>();
        if (obj.has(field) && obj.get(field).isJsonArray()) {
            for (JsonElement el : obj.getAsJsonArray(field)) {
                out.add(requireCardAliases(el.getAsString(), allowed, where + "." + field));
            }
        }
        return Collections.unmodifiableList(out);
    }

    private static Set<String> flatCardAliasSet(JsonObject obj, String field, Set<String> allowed, String where) {
        Set<String> out = new HashSet<>();
        for (Set<String> al : cardAliasList(obj, field, allowed, where)) {
            out.addAll(al);
        }
        return Collections.unmodifiableSet(out);
    }

    private static int requireInt(JsonElement el, String where) {
        if (el == null || !el.isJsonPrimitive()) {
            throw new IllegalArgumentException("DeckBrain " + where + " must be an integer");
        }
        JsonPrimitive p = el.getAsJsonPrimitive();
        if (!p.isNumber()) {
            throw new IllegalArgumentException("DeckBrain " + where + " must be an integer");
        }
        double d = p.getAsDouble();
        if (!Double.isFinite(d) || d != Math.rint(d) || d < Integer.MIN_VALUE || d > Integer.MAX_VALUE) {
            throw new IllegalArgumentException("DeckBrain " + where + " must be an integral 32-bit number, got " + p);
        }
        return (int) d;
    }

    private static int optInt(JsonObject o, String key, int def) {
        if (!o.has(key) || o.get(key).isJsonNull()) return def;
        return requireInt(o.get(key), key);
    }

    private static double optDouble(JsonObject o, String key, double def) {
        if (!o.has(key) || o.get(key).isJsonNull()) return def;
        JsonElement el = o.get(key);
        if (!el.isJsonPrimitive() || !el.getAsJsonPrimitive().isNumber()) {
            throw new IllegalArgumentException("DeckBrain field " + key + " must be a number");
        }
        double v = el.getAsDouble();
        if (!Double.isFinite(v)) {
            throw new IllegalArgumentException("DeckBrain field " + key + " must be finite");
        }
        return v;
    }

    private static boolean optBool(JsonObject o, String key, boolean def) {
        if (!o.has(key) || o.get(key).isJsonNull()) return def;
        JsonElement el = o.get(key);
        if (!el.isJsonPrimitive() || !el.getAsJsonPrimitive().isBoolean()) {
            throw new IllegalArgumentException("DeckBrain field " + key + " must be a boolean");
        }
        return el.getAsBoolean();
    }

    private static String optStr(JsonObject o, String key, String def) {
        if (!o.has(key) || o.get(key).isJsonNull()) return def;
        JsonElement el = o.get(key);
        if (!el.isJsonPrimitive() || !el.getAsJsonPrimitive().isString()) {
            throw new IllegalArgumentException("DeckBrain field " + key + " must be a string");
        }
        return el.getAsString();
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
        private static final Set<String> KEYS = Set.of("op", "card", "type", "value");

        final ConditionOp op;
        final Set<String> cardAliases;
        final String typeSpec;
        final int intVal;
        final boolean boolVal;

        Condition(ConditionOp op, Set<String> cardAliases, String typeSpec, int intVal, boolean boolVal) {
            this.op = op;
            this.cardAliases = cardAliases;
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
            checkAllowedKeys(o, KEYS, where);
            ConditionOp op = ConditionOp.parse(optStr(o, "op", ""));
            Set<String> cardAliases = null;
            String typeSpec = null;
            int intVal = 0;
            boolean boolVal = true;
            switch (op) {
                case IN_HAND, NOT_IN_HAND, IN_PLAY, NOT_IN_PLAY, IN_GRAVEYARD, NOT_IN_GRAVEYARD,
                        IN_LIBRARY, NOT_IN_LIBRARY, IN_EXILE, NOT_IN_EXILE ->
                        cardAliases = requireCardAliases(optStr(o, "card", ""), allowed, where);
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
                    intVal = requireInt(o.get("value"), where + ".value");
                }
            }
            return new Condition(op, cardAliases, typeSpec, intVal, boolVal);
        }

        boolean matches(Game game, Player me) {
            return switch (op) {
                case IN_HAND -> hasCardInZone(me, ZoneType.Hand, cardAliases);
                case NOT_IN_HAND -> !hasCardInZone(me, ZoneType.Hand, cardAliases);
                case IN_PLAY -> hasCardInZone(me, ZoneType.Battlefield, cardAliases);
                case NOT_IN_PLAY -> !hasCardInZone(me, ZoneType.Battlefield, cardAliases);
                case IN_GRAVEYARD -> hasCardInZone(me, ZoneType.Graveyard, cardAliases);
                case NOT_IN_GRAVEYARD -> !hasCardInZone(me, ZoneType.Graveyard, cardAliases);
                case IN_LIBRARY -> hasCardInZone(me, ZoneType.Library, cardAliases);
                case NOT_IN_LIBRARY -> !hasCardInZone(me, ZoneType.Library, cardAliases);
                case IN_EXILE -> hasCardInZone(me, ZoneType.Exile, cardAliases);
                case NOT_IN_EXILE -> !hasCardInZone(me, ZoneType.Exile, cardAliases);
                case COMMANDER_OUT -> isCommanderOut(me) == boolVal;
                case IS_MY_TURN -> game.getPhaseHandler().isPlayerTurn(me) == boolVal;
                case STACK_EMPTY -> game.getStack().isEmpty() == boolVal;
                case OPP_STACK_THREAT -> hasOpponentStackThreat(game, me) == boolVal;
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
                case OPP_CREATURES_GE -> countOppCreatures(me, false) >= intVal;
                case OPP_CREATURES_LT -> countOppCreatures(me, false) < intVal;
                case MAX_OPP_CREATURES_GE -> maxOppCreatures(me, false) >= intVal;
                case MY_CREATURES_GE -> me.getCreaturesInPlay().size() >= intVal;
                case MY_CREATURES_LT -> me.getCreaturesInPlay().size() < intVal;
                case TYPE_IN_PLAY_GE -> countMatchingTypesInZone(me, ZoneType.Battlefield, typeSpec, false) >= intVal;
                case TYPE_IN_PLAY_LT -> countMatchingTypesInZone(me, ZoneType.Battlefield, typeSpec, false) < intVal;
                case IN_GRAVEYARD_TYPE_GE -> countMatchingTypesInZone(me, ZoneType.Graveyard, typeSpec, true) >= intVal;
                case MIN_OPP_LIFE_LE -> minOppLife(me) <= intVal;
                case MIN_OPP_LIFE_GE -> minOppLife(me) >= intVal;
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

    static boolean hasCardInZone(Player me, ZoneType zone, Set<String> cardAliases) {
        for (Card c : me.getCardsIn(zone)) {
            if (zone == ZoneType.Battlefield && c.isPhasedOut()) continue;
            if (matchesCard(c, cardAliases)) return true;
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

    /**
     * Whether an opponent has a real threat on the stack: any opponent spell, OR an opponent ability targeting
     * us or a permanent we control (avoids false positives on incidental triggers like Rhystic Study).
     */
    static boolean hasOpponentStackThreat(Game game, Player me) {
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (si.getActivatingPlayer() == null || me.equals(si.getActivatingPlayer())) {
                continue;
            }
            if (si.isSpell()) {
                return true;
            }
            if (si.getTargetChoices() != null) {
                for (Player tp : si.getTargetChoices().getTargetPlayers()) {
                    if (me.equals(tp)) return true;
                }
                for (Card tc : si.getTargetChoices().getTargetCards()) {
                    if (me.equals(tc.getController())) return true;
                }
            }
        }
        return false;
    }

    static boolean hasOwnStackEntry(Game game, Player me) {
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (me.equals(si.getActivatingPlayer()) && si.isSpell()) {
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

    static int countOppCreatures(Player me, boolean nonlegendaryOnly) {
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

    static int maxOppCreatures(Player me, boolean nonlegendaryOnly) {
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

    static int countOppNonlands(Player me, boolean nonlegendaryOnly) {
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

    static int minOppLife(Player me) {
        int min = Integer.MAX_VALUE;
        for (Player opp : me.getOpponents()) {
            if (opp.isInGame()) {
                min = Math.min(min, opp.getLife());
            }
        }
        return min == Integer.MAX_VALUE ? 40 : min;
    }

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

    /**
     * Conservative lethal check: in combat, checks declared attackers' power against their defending player;
     * outside combat, checks whether our attackable creatures can deal lethal through each opponent's untapped blockers.
     */
    static boolean hasLethalAttack(Game game, Player me) {
        PhaseType phase = game.getPhaseHandler().getPhase();
        Combat combat = game.getPhaseHandler().getCombat();
        if (phase != null && phase.name().startsWith("COMBAT_") && combat != null && !combat.getAttackers().isEmpty()) {
            Map<Player, Integer> dmgByPlayer = new HashMap<>();
            for (Card a : combat.getAttackers()) {
                if (!me.equals(a.getController())) continue;
                if (combat.getDefenderByAttacker(a) instanceof Player def && def.isInGame()) {
                    boolean blocked = !combat.getBlockers(a).isEmpty();
                    if (!blocked || a.hasKeyword(Keyword.TRAMPLE)) {
                        int power = Math.max(0, a.getNetPower());
                        if (blocked) {
                            int blkT = 0;
                            for (Card b : combat.getBlockers(a)) blkT += Math.max(0, b.getNetToughness());
                            power = Math.max(0, power - blkT);
                        }
                        dmgByPlayer.merge(def, power, Integer::sum);
                    }
                }
            }
            for (Map.Entry<Player, Integer> e : dmgByPlayer.entrySet()) {
                if (e.getValue() >= e.getKey().getLife()) return true;
            }
            return false;
        }
        List<Card> attackers = new ArrayList<>();
        for (Card c : me.getCreaturesInPlay()) {
            if (!c.isPhasedOut() && !c.isTapped() && CombatUtil.canAttack(c) && c.getNetPower() > 0) {
                attackers.add(c);
            }
        }
        if (attackers.isEmpty()) return false;
        for (Player opp : me.getOpponents()) {
            if (!opp.isInGame()) continue;
            int flyBlockers = 0;
            int groundBlockers = 0;
            for (Card b : opp.getCreaturesInPlay()) {
                if (b.isPhasedOut() || b.isTapped()) continue;
                if (b.hasKeyword(Keyword.FLYING) || b.hasKeyword(Keyword.REACH)) {
                    flyBlockers++;
                } else {
                    groundBlockers++;
                }
            }
            List<Integer> fliers = new ArrayList<>();
            List<Integer> ground = new ArrayList<>();
            for (Card a : attackers) {
                if (a.hasKeyword(Keyword.FLYING)) fliers.add(a.getNetPower());
                else ground.add(a.getNetPower());
            }
            fliers.sort(Collections.reverseOrder());
            ground.sort(Collections.reverseOrder());
            int flyBlocked = Math.min(flyBlockers, fliers.size());
            int spareFly = flyBlockers - flyBlocked;
            int groundBlocked = Math.min(groundBlockers + spareFly, ground.size());
            int unblockedDmg = 0;
            for (int i = flyBlocked; i < fliers.size(); i++) unblockedDmg += fliers.get(i);
            for (int i = groundBlocked; i < ground.size(); i++) unblockedDmg += ground.get(i);
            if (unblockedDmg >= opp.getLife()) {
                return true;
            }
        }
        return false;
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
        private static final Set<String> KEYS = Set.of(
                "min_lands", "max_lands", "min_colors", "required_colors", "keep_score", "keep_at_cards",
                "ramp_cards", "early_plays", "engine_cards", "avoid_in_opener", "bottom_priority", "keep_priority"
        );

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
        final List<Set<String>> bottomPriority;
        final List<Set<String>> keepPriority;

        MulliganRule(int minLands, int maxLands, int minColors, Set<String> requiredColors,
                     double keepScore, int keepAtCards, Set<String> rampCards, Set<String> earlyPlays,
                     Set<String> engineCards, Set<String> avoidInOpener,
                     List<Set<String>> bottomPriority, List<Set<String>> keepPriority) {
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
            checkAllowedKeys(o, KEYS, "mulligan");
            int minLands = Math.max(0, optInt(o, "min_lands", 2));
            int maxLands = Math.max(minLands, optInt(o, "max_lands", 5));
            int minColors = Math.max(0, Math.min(5, optInt(o, "min_colors", 1)));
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
            Set<String> ramp = flatCardAliasSet(o, "ramp_cards", allowed, "mulligan");
            Set<String> early = flatCardAliasSet(o, "early_plays", allowed, "mulligan");
            Set<String> engine = flatCardAliasSet(o, "engine_cards", allowed, "mulligan");
            Set<String> avoid = flatCardAliasSet(o, "avoid_in_opener", allowed, "mulligan");
            List<Set<String>> bottom = cardAliasList(o, "bottom_priority", allowed, "mulligan");
            List<Set<String>> keep = cardAliasList(o, "keep_priority", allowed, "mulligan");
            return new MulliganRule(minLands, maxLands, minColors, Collections.unmodifiableSet(reqColors),
                    keepScore, keepAtCards, ramp, early, engine, avoid, bottom, keep);
        }

        MulliganDecision evaluate(Player me, int cardsToReturn) {
            CardCollectionView hand = me.getCardsIn(ZoneType.Hand);
            int handSize = hand.size();
            int tuck = Math.max(0, cardsToReturn);
            int effectiveSize = handSize - tuck;
            int lands = 0;
            Set<String> colors = new HashSet<>();
            boolean hasAnyColor = false;
            int flexLands = 0;
            int rampHits = 0;
            int earlyHits = 0;
            int engineHits = 0;
            int cheapOther = 0;
            int avoidHits = 0;

            for (Card c : hand) {
                if (c.isLand()) {
                    lands++;
                    int kind = collectSourceColors(c, colors);
                    if (kind == 2) hasAnyColor = true;
                    else if (kind == 1) flexLands++;
                    continue;
                }
                boolean isRamp = matchesAnyKey(c, rampCards);
                boolean isEarly = matchesAnyKey(c, earlyPlays);
                boolean isEngine = matchesAnyKey(c, engineCards);
                boolean isAvoid = matchesAnyKey(c, avoidInOpener);
                if (isRamp) {
                    rampHits++;
                    // Cheap color-fixing mana rocks (Signets, Talismans) contribute to color coverage
                    if (c.getCMC() <= 2 && collectSourceColors(c, colors) == 2) {
                        hasAnyColor = true;
                    }
                }
                if (isEarly) earlyHits++;
                if (isEngine) engineHits++;
                if (isAvoid) avoidHits++;
                if (!isRamp && !isEarly && !isEngine && !isAvoid && c.getCMC() <= 3) {
                    cheapOther++;
                }
            }

            // Account for lands we can bottom on mulligans (e.g., 6 lands at mull-to-5 -> keep 4 lands)
            int landFloor = Math.max(minLands, Math.min(3, lands));
            int projectedLands = lands - Math.min(tuck, Math.max(0, lands - landFloor));

            if (effectiveSize <= 4) {
                return new MulliganDecision(true, Double.NaN, "auto-keep at " + effectiveSize + " cards");
            }
            if (effectiveSize <= keepAtCards && projectedLands >= 1 && projectedLands <= maxLands) {
                return new MulliganDecision(true, Double.NaN, "auto-keep playable " + effectiveSize + "-card hand (" + projectedLands + " lands)");
            }
            if (lands < minLands) {
                return new MulliganDecision(false, Double.NaN, "too few lands (" + lands + " < " + minLands + ")");
            }
            if (projectedLands > maxLands) {
                return new MulliganDecision(false, Double.NaN, "too many lands (" + projectedLands + " > " + maxLands + ")");
            }

            int missingRequired = 0;
            if (!hasAnyColor) {
                for (String req : requiredColors) {
                    if (!colors.contains(req)) missingRequired++;
                }
                missingRequired = Math.max(0, missingRequired - flexLands);
            }
            if (missingRequired > 0) {
                return new MulliganDecision(false, Double.NaN, "missing required color(s)");
            }

            int distinctColors = hasAnyColor
                    ? Math.max(colors.size(), Math.max(minColors, requiredColors.size()))
                    : Math.min(5, colors.size() + flexLands);

            double score = 0.0;
            if (projectedLands >= 3 && projectedLands <= 4) {
                score += 1.0;
            }
            if (distinctColors < minColors) {
                score -= 1.5; // soft penalty instead of hard veto so Sol Ring + cantrips on 3 Islands can still keep
            }
            score += 1.5 * rampHits;
            score += 1.0 * earlyHits;
            score += 1.0 * engineHits;
            score += 0.5 * cheapOther;
            int excessAvoid = Math.max(0, avoidHits - tuck);
            score -= 0.75 * excessAvoid;

            double threshold = keepScore - 0.5 * tuck;
            boolean keep = score >= threshold;
            String why = String.format(Locale.ROOT, "score=%.2f %s %.2f (lands=%d, colors=%d, ramp=%d, early=%d, engine=%d)",
                    score, keep ? ">=" : "<", threshold, projectedLands, distinctColors, rampHits, earlyHits, engineHits);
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
                    int s = bottomScore(c, remaining, curLands, landFloor);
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

        private boolean removingDropsRequiredColor(Card candidate, List<Card> remaining) {
            if (requiredColors.isEmpty()) return false;
            Set<String> colsWithout = new HashSet<>();
            boolean anyWithout = false;
            for (Card other : remaining) {
                if (other == candidate || !other.isLand()) continue;
                if (collectSourceColors(other, colsWithout) == 2) anyWithout = true;
            }
            if (anyWithout) return false;
            Set<String> colsWith = new HashSet<>(colsWithout);
            boolean anyWith = collectSourceColors(candidate, colsWith) == 2;
            for (String req : requiredColors) {
                if (!colsWithout.contains(req) && (anyWith || colsWith.contains(req))) {
                    return true;
                }
            }
            return false;
        }

        private int bottomScore(Card c, List<Card> remaining, int currentLands, int landFloor) {
            if (c.isLand()) {
                if (currentLands <= landFloor || removingDropsRequiredColor(c, remaining)) {
                    return -1000;
                }
                if (currentLands > Math.max(3, maxLands - 1)) {
                    Set<String> cols = new HashSet<>();
                    boolean any = collectSourceColors(c, cols) == 2;
                    return any ? 120 : (cols.size() <= 1 ? 260 : 180);
                }
                return -250;
            }
            int bp = indexIn(bottomPriority, c);
            if (bp >= 0) {
                return 500 - Math.min(bp, 200);
            }
            int kp = indexIn(keepPriority, c);
            if (kp >= 0) {
                return -400 + Math.min(kp, 100);
            }
            int score = c.getCMC() * 15;
            if (matchesAnyKey(c, avoidInOpener)) score += 300;
            if (matchesAnyKey(c, rampCards)) score -= 300;
            if (matchesAnyKey(c, earlyPlays)) score -= 200;
            if (matchesAnyKey(c, engineCards)) score -= 150;
            return score;
        }

        private static int indexIn(List<Set<String>> list, Card c) {
            for (int i = 0; i < list.size(); i++) {
                if (matchesCard(c, list.get(i))) return i;
            }
            return -1;
        }

        /**
         * Collect mana colors producible by a land or cheap mana rock.
         * Returns: 2 if true any-color source, 1 if basic-land fetch (flex +1 color), 0 otherwise.
         */
        private static int collectSourceColors(Card card, Set<String> out) {
            boolean any = false;
            boolean basicFetch = false;
            if (card.getType().hasSubtype("Plains")) out.add("W");
            if (card.getType().hasSubtype("Island")) out.add("U");
            if (card.getType().hasSubtype("Swamp")) out.add("B");
            if (card.getType().hasSubtype("Mountain")) out.add("R");
            if (card.getType().hasSubtype("Forest")) out.add("G");
            for (SpellAbility ma : card.getManaAbilities()) {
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
            String text = card.getOracleText();
            if (text != null && !text.isEmpty()) {
                String lower = text.toLowerCase(Locale.ROOT);
                if (lower.contains("add one mana of any color") || lower.contains("commander's color identity")) {
                    any = true;
                }
                if (lower.contains("search your library for")) {
                    if (lower.contains("basic land")) {
                        basicFetch = true;
                    }
                    if (text.contains("Plains")) out.add("W");
                    if (text.contains("Island")) out.add("U");
                    if (text.contains("Swamp")) out.add("B");
                    if (text.contains("Mountain")) out.add("R");
                    if (text.contains("Forest")) out.add("G");
                }
            }
            return any ? 2 : (basicFetch ? 1 : 0);
        }
    }

    // ---- Primitive 2: Tutor Decision Trees & Gifts Piles -----------------------------------------

    static final class TutorRule {
        private static final Set<String> KEYS = Set.of("name", "source", "when", "gifts_pile", "targets");

        final String name;
        final boolean wildcardSource;
        final Set<String> sourceAliases;
        final List<Condition> when;
        final List<Set<String>> giftsPile;
        final List<Set<String>> targets;

        TutorRule(String name, boolean wildcardSource, Set<String> sourceAliases, List<Condition> when,
                  List<Set<String>> giftsPile, List<Set<String>> targets) {
            this.name = name;
            this.wildcardSource = wildcardSource;
            this.sourceAliases = sourceAliases;
            this.when = when;
            this.giftsPile = giftsPile;
            this.targets = targets;
        }

        static TutorRule fromJson(JsonObject o, Set<String> allowed) {
            checkAllowedKeys(o, KEYS, "tutors");
            String name = optStr(o, "name", "");
            String src = optStr(o, "source", "*").trim();
            boolean wildcard = src.isEmpty() || "*".equals(src);
            Set<String> srcAliases = wildcard ? Collections.emptySet() : requireCardAliases(src, allowed, "tutors.source");
            List<Condition> when = Condition.listFromJson(o, "when", allowed, "tutors");
            List<Set<String>> giftsPile = cardAliasList(o, "gifts_pile", allowed, "tutors");
            if (giftsPile.size() > 4) {
                throw new IllegalArgumentException("DeckBrain tutors.gifts_pile may contain at most 4 cards");
            }
            List<Set<String>> targets = cardAliasList(o, "targets", allowed, "tutors");
            if (giftsPile.isEmpty() && targets.isEmpty()) {
                throw new IllegalArgumentException("DeckBrain tutor rule '" + name + "' has no targets or gifts_pile");
            }
            return new TutorRule(name, wildcard, srcAliases, when, giftsPile, targets);
        }

        boolean matchesSource(SpellAbility sa, boolean allowWildcard) {
            if (wildcardSource) return allowWildcard;
            if (sa == null || sa.getHostCard() == null) return false;
            return matchesCard(sa.getHostCard(), sourceAliases);
        }

        Card pickFirstFrom(List<Card> fetchList) {
            Card found = firstMatch(giftsPile, fetchList);
            if (found != null) return found;
            return firstMatch(targets, fetchList);
        }
    }

    /** Find the first tutor rule matching {@code sa} and game state that has a legal target in {@code fetchList}. */
    TutorRule matchTutorRule(Game game, Player me, SpellAbility sa, List<Card> fetchList, boolean allowWildcard) {
        if (tutors.isEmpty() || fetchList == null || fetchList.isEmpty()) return null;
        for (TutorRule rule : tutors) {
            if (!rule.matchesSource(sa, allowWildcard)) continue;
            if (!allMatch(rule.when, game, me)) continue;
            if (rule.pickFirstFrom(fetchList) != null) {
                return rule;
            }
        }
        return null;
    }

    /** Pick a single card from {@code fetchList} using the first matching tutor rule, or {@code null} if none matches. */
    Card chooseSingleTutor(Game game, Player me, SpellAbility sa, List<Card> fetchList) {
        TutorRule rule = matchTutorRule(game, me, sa, fetchList, true);
        return rule != null ? rule.pickFirstFrom(fetchList) : null;
    }

    /**
     * Pick {@code min..max} cards from {@code fetchList} using the first matching tutor rule, or {@code null} if
     * no rule supplies at least {@code min} valid picks (never back-fills arbitrary library cards).
     */
    List<Card> chooseMultiTutor(Game game, Player me, SpellAbility sa, List<Card> fetchList,
                                int min, int max, boolean differentNames, boolean allowWildcard) {
        if (tutors.isEmpty() || fetchList == null || fetchList.isEmpty() || max <= 0) return null;
        for (TutorRule rule : tutors) {
            if (!rule.matchesSource(sa, allowWildcard)) continue;
            if (!allMatch(rule.when, game, me)) continue;
            List<Card> picked = new ArrayList<>();
            Set<String> seenNames = new HashSet<>();
            collectMatches(rule.giftsPile, fetchList, picked, seenNames, max, differentNames);
            collectMatches(rule.targets, fetchList, picked, seenNames, max, differentNames);
            if (!picked.isEmpty() && picked.size() >= min) {
                return picked;
            }
        }
        return null;
    }

    private static Card firstMatch(List<Set<String>> priority, List<Card> fetchList) {
        for (Set<String> want : priority) {
            for (Card c : fetchList) {
                if (matchesCard(c, want)) return c;
            }
        }
        return null;
    }

    private static void collectMatches(List<Set<String>> priority, List<Card> fetchList, List<Card> out,
                                       Set<String> seenNames, int max, boolean differentNames) {
        for (Set<String> want : priority) {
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

    enum SynergyZone {
        BATTLEFIELD, HAND, GRAVEYARD, ANY;

        static SynergyZone parse(String raw) {
            return switch (raw.trim().toLowerCase(Locale.ROOT)) {
                case "battlefield" -> BATTLEFIELD;
                case "hand" -> HAND;
                case "graveyard" -> GRAVEYARD;
                case "any" -> ANY;
                default -> throw new IllegalArgumentException("Invalid synergy_weights zone: " + raw);
            };
        }
    }

    static final class SynergyWeight {
        private static final Set<String> KEYS = Set.of("card", "zone", "base", "target_bonus", "when");

        final Set<String> cardAliases;
        final SynergyZone zone;
        final double base;
        final int targetBonus;
        final List<Condition> when;

        SynergyWeight(Set<String> cardAliases, SynergyZone zone, double base, int targetBonus, List<Condition> when) {
            this.cardAliases = cardAliases;
            this.zone = zone;
            this.base = base;
            this.targetBonus = targetBonus;
            this.when = when;
        }

        static SynergyWeight fromJson(JsonObject o, Set<String> allowed) {
            checkAllowedKeys(o, KEYS, "synergy_weights");
            Set<String> cardAliases = requireCardAliases(optStr(o, "card", ""), allowed, "synergy_weights.card");
            SynergyZone zone = SynergyZone.parse(optStr(o, "zone", "battlefield"));
            double base = Math.max(-1.0, Math.min(1.0, optDouble(o, "base", 0.0)));
            int targetBonus = o.has("target_bonus") && !o.get("target_bonus").isJsonNull()
                    ? Math.max(-500, Math.min(500, requireInt(o.get("target_bonus"), "synergy_weights.target_bonus")))
                    : (int) Math.round(base * 600.0);
            List<Condition> when = Condition.listFromJson(o, "when", allowed, "synergy_weights");
            return new SynergyWeight(cardAliases, zone, base, targetBonus, when);
        }

        boolean cardPresentForEval(Player me) {
            // Hand weights are never applied to rollout utility (avoids rewarding hoarding spells over casting them).
            return switch (zone) {
                case BATTLEFIELD -> hasCardInZone(me, ZoneType.Battlefield, cardAliases);
                case GRAVEYARD -> hasCardInZone(me, ZoneType.Graveyard, cardAliases);
                case ANY -> hasCardInZone(me, ZoneType.Battlefield, cardAliases)
                        || hasCardInZone(me, ZoneType.Graveyard, cardAliases);
                case HAND -> false;
            };
        }

        boolean zoneMatchesCard(Card c) {
            if (zone == SynergyZone.ANY || c.getZone() == null) return true;
            ZoneType z = c.getZone().getZoneType();
            return switch (zone) {
                case BATTLEFIELD -> z == ZoneType.Battlefield;
                case HAND -> z == ZoneType.Hand;
                case GRAVEYARD -> z == ZoneType.Graveyard;
                case ANY -> true;
            };
        }
    }

    /** Additive log-odds synergy bonus for {@code me} in {@link SearchEval}, clamped to {@code [-0.5, 0.5]}. */
    double evaluateSynergyUtility(Game game, Player me) {
        if (synergyWeights.isEmpty() || me == null || !me.isInGame()) return 0.0;
        double sum = 0.0;
        for (SynergyWeight w : synergyWeights) {
            if (w.base == 0.0 || w.zone == SynergyZone.HAND) continue;
            if (w.cardPresentForEval(me) && allMatch(w.when, game, me)) {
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
            if (matchesCard(c, w.cardAliases) && w.zoneMatchesCard(c) && allMatch(w.when, game, me)) {
                bonus += w.targetBonus;
            }
        }
        return bonus;
    }

    // ---- Primitive 4: Timing Guards --------------------------------------------------------------

    static final class HoldRule {
        private static final Set<String> KEYS = Set.of(
                "card", "allow_if_lethal", "allow_if_stack_threat", "allow_on_own_stack",
                "allow_in_combat", "allow_if_opp_creatures_ge", "allow_if_life_le"
        );

        final Set<String> cardAliases;
        final boolean allowIfLethal;
        final boolean allowIfStackThreat;
        final boolean allowOnOwnStack;
        final boolean allowInCombat;
        final int allowIfOppCreaturesGe;
        final int allowIfLifeLe;

        HoldRule(Set<String> cardAliases, boolean allowIfLethal, boolean allowIfStackThreat, boolean allowOnOwnStack,
                 boolean allowInCombat, int allowIfOppCreaturesGe, int allowIfLifeLe) {
            this.cardAliases = cardAliases;
            this.allowIfLethal = allowIfLethal;
            this.allowIfStackThreat = allowIfStackThreat;
            this.allowOnOwnStack = allowOnOwnStack;
            this.allowInCombat = allowInCombat;
            this.allowIfOppCreaturesGe = allowIfOppCreaturesGe;
            this.allowIfLifeLe = allowIfLifeLe;
        }

        static HoldRule fromJson(JsonObject o, Set<String> allowed) {
            checkAllowedKeys(o, KEYS, "timing_guards.hold_for_opponent_turn");
            Set<String> cardAliases = requireCardAliases(optStr(o, "card", ""), allowed, "timing_guards.hold_for_opponent_turn");
            return new HoldRule(
                    cardAliases,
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
                if (allowIfStackThreat && hasOpponentStackThreat(game, me)) return false;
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
            if (allowIfOppCreaturesGe < Integer.MAX_VALUE && countOppCreatures(me, false) >= allowIfOppCreaturesGe) {
                return false;
            }
            return true;
        }
    }

    enum SweeperAffects {
        ALL_CREATURES, ALL_NONLAND, ALL_NONLAND_NONLEGENDARY, TARGET_PLAYER;

        static SweeperAffects parse(String raw) {
            return switch (raw.trim().toLowerCase(Locale.ROOT)) {
                case "all_creatures" -> ALL_CREATURES;
                case "all_nonland" -> ALL_NONLAND;
                case "all_nonland_nonlegendary" -> ALL_NONLAND_NONLEGENDARY;
                case "target_player" -> TARGET_PLAYER;
                default -> throw new IllegalArgumentException("Invalid sweeper_restraint affects: " + raw);
            };
        }
    }

    static final class SweeperRule {
        private static final Set<String> KEYS = Set.of(
                "card", "affects", "min_opp_creatures", "min_opp_nonlands",
                "max_own_advantage", "nonlegendary_only", "ignore_if_life_le"
        );

        final Set<String> cardAliases;
        final SweeperAffects affects;
        final int minOppCreatures;  // -1 if unset
        final int minOppNonlands;   // -1 if unset
        final int maxOwnAdvantage;
        final int ignoreIfLifeLe;

        SweeperRule(Set<String> cardAliases, SweeperAffects affects, int minOppCreatures, int minOppNonlands,
                    int maxOwnAdvantage, int ignoreIfLifeLe) {
            this.cardAliases = cardAliases;
            this.affects = affects;
            this.minOppCreatures = minOppCreatures;
            this.minOppNonlands = minOppNonlands;
            this.maxOwnAdvantage = maxOwnAdvantage;
            this.ignoreIfLifeLe = ignoreIfLifeLe;
        }

        static SweeperRule fromJson(JsonObject o, Set<String> allowed) {
            checkAllowedKeys(o, KEYS, "timing_guards.sweeper_restraint");
            Set<String> cardAliases = requireCardAliases(optStr(o, "card", ""), allowed, "timing_guards.sweeper_restraint");
            boolean nonleg = optBool(o, "nonlegendary_only", false);
            SweeperAffects affects = o.has("affects") && !o.get("affects").isJsonNull()
                    ? SweeperAffects.parse(optStr(o, "affects", "all_creatures"))
                    : (nonleg ? SweeperAffects.ALL_NONLAND_NONLEGENDARY : SweeperAffects.ALL_CREATURES);
            int minCreatures = o.has("min_opp_creatures") && !o.get("min_opp_creatures").isJsonNull()
                    ? Math.max(0, requireInt(o.get("min_opp_creatures"), "min_opp_creatures")) : -1;
            int minNonlands = o.has("min_opp_nonlands") && !o.get("min_opp_nonlands").isJsonNull()
                    ? Math.max(0, requireInt(o.get("min_opp_nonlands"), "min_opp_nonlands")) : -1;
            if (minCreatures < 0 && minNonlands < 0) {
                minCreatures = 2; // default only when neither threshold was specified
            }
            return new SweeperRule(
                    cardAliases,
                    affects,
                    minCreatures,
                    minNonlands,
                    optInt(o, "max_own_advantage", 1),
                    Math.max(0, optInt(o, "ignore_if_life_le", 15))
            );
        }

        private boolean cardAffected(Card c) {
            if (c.isPhasedOut() || c.isLand()) return false;
            return switch (affects) {
                case ALL_CREATURES -> c.isCreature();
                case ALL_NONLAND, TARGET_PLAYER -> true;
                case ALL_NONLAND_NONLEGENDARY -> !c.getType().isLegendary();
            };
        }

        private int countAffected(Player p) {
            int n = 0;
            for (Card c : p.getCardsIn(ZoneType.Battlefield)) {
                if (cardAffected(c)) n++;
            }
            return n;
        }

        boolean shouldRestrain(Player me) {
            if (me.getLife() <= ignoreIfLifeLe) {
                return false;
            }
            boolean nonleg = affects == SweeperAffects.ALL_NONLAND_NONLEGENDARY;
            int totalOppCreatures = countOppCreatures(me, nonleg);
            int totalOppNonlands = countOppNonlands(me, nonleg);
            int maxOppNonlands = 0;
            int maxOppAffected = 0;
            for (Player opp : me.getOpponents()) {
                if (!opp.isInGame()) continue;
                int aff = countAffected(opp);
                if (aff > maxOppAffected) maxOppAffected = aff;
                int nl = 0;
                for (Card c : opp.getCardsIn(ZoneType.Battlefield)) {
                    if (!c.isPhasedOut() && !c.isLand() && (!nonleg || !c.getType().isLegendary())) nl++;
                }
                if (nl > maxOppNonlands) maxOppNonlands = nl;
            }

            if (minOppCreatures >= 0 && totalOppCreatures < minOppCreatures) {
                return true;
            }
            if (minOppNonlands >= 0) {
                int compareNonlands = affects == SweeperAffects.TARGET_PLAYER ? maxOppNonlands : totalOppNonlands;
                if (compareNonlands < minOppNonlands) {
                    return true;
                }
            }
            if (affects == SweeperAffects.TARGET_PLAYER) {
                return false; // one-sided sweeper never damages our own board
            }
            int myAffected = countAffected(me);
            return (myAffected - maxOppAffected) > maxOwnAdvantage;
        }
    }

    static final class TimingGuards {
        static final TimingGuards EMPTY = new TimingGuards(Collections.emptyMap(), Collections.emptyMap());
        private static final Set<String> KEYS = Set.of("hold_for_opponent_turn", "sweeper_restraint");

        final Map<String, HoldRule> holdRules;
        final Map<String, SweeperRule> sweeperRules;

        TimingGuards(Map<String, HoldRule> holdRules, Map<String, SweeperRule> sweeperRules) {
            this.holdRules = holdRules;
            this.sweeperRules = sweeperRules;
        }

        static TimingGuards fromJson(JsonObject o, Set<String> allowed) {
            checkAllowedKeys(o, KEYS, "timing_guards");
            Map<String, HoldRule> hold = new HashMap<>();
            if (o.has("hold_for_opponent_turn") && o.get("hold_for_opponent_turn").isJsonArray()) {
                for (JsonElement el : o.getAsJsonArray("hold_for_opponent_turn")) {
                    HoldRule r;
                    if (el.isJsonPrimitive()) {
                        Set<String> al = requireCardAliases(el.getAsString(), allowed, "timing_guards.hold_for_opponent_turn");
                        r = new HoldRule(al, true, true, false, false, Integer.MAX_VALUE, 0);
                    } else {
                        r = HoldRule.fromJson(el.getAsJsonObject(), allowed);
                    }
                    for (String a : r.cardAliases) hold.put(a, r);
                }
            }
            Map<String, SweeperRule> sweep = new HashMap<>();
            if (o.has("sweeper_restraint") && o.get("sweeper_restraint").isJsonArray()) {
                for (JsonElement el : o.getAsJsonArray("sweeper_restraint")) {
                    SweeperRule r;
                    if (el.isJsonPrimitive()) {
                        Set<String> al = requireCardAliases(el.getAsString(), allowed, "timing_guards.sweeper_restraint");
                        r = new SweeperRule(al, SweeperAffects.ALL_CREATURES, 2, -1, 1, 15);
                    } else {
                        r = SweeperRule.fromJson(el.getAsJsonObject(), allowed);
                    }
                    for (String a : r.cardAliases) sweep.put(a, r);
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
        int turn = game.getPhaseHandler().getTurn();
        HoldRule hr = lookupByCard(host, timingGuards.holdRules);
        if (hr != null && hr.shouldHold(game, me)) {
            if (stats != null) stats.recordTimingGuard(turn, host.getId());
            return true;
        }
        SweeperRule sr = lookupByCard(host, timingGuards.sweeperRules);
        if (sr != null && sr.shouldRestrain(me)) {
            if (stats != null) stats.recordSweeperGuard(turn, host.getId());
            return true;
        }
        return false;
    }

    // ---- Primitive 5: Priority Whitelist ---------------------------------------------------------

    boolean isPriorityWhitelisted(SpellAbility sa) {
        if (priorityWhitelist.isEmpty() || sa == null || sa.getHostCard() == null || sa.isLandAbility()) {
            return false;
        }
        return matchesCard(sa.getHostCard(), priorityWhitelist);
    }

    // ---- Primitive 6: Combo Loops ----------------------------------------------------------------

    static final class ComboStepSpec {
        private static final Set<String> KEYS = Set.of("card", "ability_contains", "is_spell", "target_opponent");

        final Set<String> cardAliases;
        final String abilityContains;
        final boolean isSpell;
        final boolean targetOpponent;

        ComboStepSpec(Set<String> cardAliases, String abilityContains, boolean isSpell, boolean targetOpponent) {
            this.cardAliases = cardAliases;
            this.abilityContains = abilityContains;
            this.isSpell = isSpell;
            this.targetOpponent = targetOpponent;
        }

        static ComboStepSpec fromJson(JsonObject o, Set<String> allowed) {
            checkAllowedKeys(o, KEYS, "combo_loops.steps");
            Set<String> card = requireCardAliases(optStr(o, "card", ""), allowed, "combo_loops.steps.card");
            String contains = optStr(o, "ability_contains", "").trim().toLowerCase(Locale.ROOT);
            boolean isSpell = optBool(o, "is_spell", false);
            boolean targetOpp = optBool(o, "target_opponent", false);
            return new ComboStepSpec(card, contains, isSpell, targetOpp);
        }

        boolean matches(SpellAbility sa) {
            if (sa == null || sa.getHostCard() == null) return false;
            if (sa.isSpell() != isSpell) return false;
            if (!matchesCard(sa.getHostCard(), cardAliases)) return false;
            if (!abilityContains.isEmpty()) {
                String desc = sa.getDescription() != null ? sa.getDescription().toLowerCase(Locale.ROOT) : "";
                return desc.contains(abilityContains);
            }
            return true;
        }
    }

    static final class ComboLoopRule {
        private static final Set<String> KEYS = Set.of(
                "name", "requires_in_play", "requires_in_hand", "when", "steps",
                "repeat", "float_mana", "only_my_main", "stop_at_pool_mana",
                "max_triggers_per_turn", "max_triggers_per_game"
        );

        final String name;
        final List<Set<String>> requiresInPlay;
        final List<Set<String>> requiresInHand;
        final List<Condition> when;
        final List<ComboStepSpec> steps;
        final int repeat;
        final boolean floatMana;
        final boolean onlyMyMain;
        final int stopAtPoolMana;
        final int maxTriggersPerTurn;
        final int maxTriggersPerGame;

        ComboLoopRule(String name, List<Set<String>> requiresInPlay, List<Set<String>> requiresInHand,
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
            checkAllowedKeys(o, KEYS, "combo_loops");
            String name = optStr(o, "name", "loop");
            List<Set<String>> reqPlay = cardAliasList(o, "requires_in_play", allowed, "combo_loops");
            List<Set<String>> reqHand = cardAliasList(o, "requires_in_hand", allowed, "combo_loops");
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
            for (Set<String> req : requiresInPlay) {
                if (!hasCardInZone(me, ZoneType.Battlefield, req)) return false;
            }
            for (Set<String> req : requiresInHand) {
                if (!hasCardInZone(me, ZoneType.Hand, req)) return false;
            }
            return allMatch(when, game, me);
        }
    }

    // ---- Telemetry (deduplicated per turn + card for guard/whitelist counters) -------------------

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

        private final Set<Long> countedGuards = new HashSet<>();
        private final Set<Long> countedSweepers = new HashSet<>();
        private final Set<Long> countedWhitelist = new HashSet<>();

        private static long eventKey(int turn, int cardId) {
            return (((long) turn) << 32) ^ (cardId & 0xFFFFFFFFL);
        }

        void recordTimingGuard(int turn, int cardId) {
            if (countedGuards.add(eventKey(turn, cardId))) {
                timingGuardsFired++;
            }
        }

        void recordSweeperGuard(int turn, int cardId) {
            recordTimingGuard(turn, cardId);
            if (countedSweepers.add(eventKey(turn, cardId))) {
                sweeperGuardsFired++;
            }
        }

        void recordWhitelist(int turn, int cardId) {
            if (countedWhitelist.add(eventKey(turn, cardId))) {
                whitelistPromotions++;
            }
        }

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
