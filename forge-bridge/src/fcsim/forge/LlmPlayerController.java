package fcsim.forge;

import com.google.common.collect.ListMultimap;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import forge.LobbyPlayer;
import forge.ai.AiCostDecision;
import forge.ai.ComputerUtil;
import forge.ai.ComputerUtilAbility;
import forge.ai.ComputerUtilCost;
import forge.ai.ComputerUtilMana;
import forge.ai.PlayerControllerAi;
import forge.card.ColorSet;
import forge.card.MagicColor;
import forge.game.Game;
import forge.game.GameEntity;
import forge.game.GameObject;
import forge.game.ability.AbilityUtils;
import forge.game.ability.ApiType;
import forge.game.ability.effects.CharmEffect;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.card.CardLists;
import forge.game.combat.AttackConstraints;
import forge.game.combat.AttackRequirement;
import forge.game.combat.Combat;
import forge.game.combat.CombatUtil;
import forge.game.cost.Cost;
import forge.game.cost.CostDecisionMakerBase;
import forge.game.cost.CostDiscard;
import forge.game.cost.CostExile;
import forge.game.cost.CostPart;
import forge.game.cost.CostPartMana;
import forge.game.cost.CostPayLife;
import forge.game.cost.CostPayment;
import forge.game.cost.CostSacrifice;
import forge.game.cost.CostTap;
import forge.game.cost.PaymentDecision;
import forge.game.keyword.KeywordInterface;
import forge.game.phase.PhaseType;
import forge.game.player.DelayedReveal;
import forge.game.player.Player;
import forge.game.player.PlayerActionConfirmMode;
import forge.game.spellability.AbilitySub;
import forge.game.spellability.LandAbility;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetChoices;
import forge.game.spellability.TargetRestrictions;
import forge.game.trigger.WrappedAbility;
import forge.game.zone.ZoneType;
import forge.util.ITriggerEvent;
import forge.util.collect.FCollectionView;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Predicate;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Hybrid Forge + LLM PlayerController.
 *
 * Extends PlayerControllerAi so Forge's rules engine + heuristic AI handle System-1 mechanics
 * (mana tapping, mandatory triggers, rollback, simulation copies, exotic card fallbacks), while
 * delegating high-level System-2 decisions (mulligans, priority actions, combat, modes, targets,
 * tutors, key confirms) over JSON-RPC to Python fcsim agents.
 */
public final class LlmPlayerController extends PlayerControllerAi {
    private final Game game;
    private final BridgeProtocol protocol;
    private final int seatIndex;
    private final String scope; // "tactical" or "full"

    private int lastLogIndex = 0;
    private int llmCalls = 0;
    private int llmAnswers = 0;
    private int aiFallbacks = 0;
    // Why the bridge fell back on its own: an answer it could not carry out. A fallback the pilot asks for is written down,
    // with its reason, on the Python side. These were once only printed to stderr, which nobody kept.
    private final Map<String, Integer> fallbackReasons = new LinkedHashMap<>();
    /** Casts from an effect that the bridge did not make, by reason: the pilot chose a spell it could not cast, often one it would have had to pay for. */
    private final Map<String, Integer> droppedCasts = new LinkedHashMap<>();
    private int autoPasses = 0;

    // Anti-loop & smart auto-pass state
    private String lastStateKey = "";
    private final Set<String> failedKeysInState = new HashSet<>();
    private final Set<String> failedCardIdsInPhase = new HashSet<>();
    private String lastPhaseKey = "";
    private final Set<String> passedStateKeys = new HashSet<>();
    private final Set<String> passedTriggerKeys = new HashSet<>();
    private boolean passUntilMyTurn = false;
    private int passUntilTurnNumber = -1;
    private int passUntilOppCastsSnapshot = 0;
    private int passUntilTopStackId = -1;
    private String passedStackSignature = null;
    private int actionsTakenThisTurn = 0;
    private int actionsTurnNumber = -1;
    private static final int MAX_ACTIONS_PER_TURN = 40;
    private static final int MAX_LOOP_ITERATIONS = 100;
    private static final int MAX_LOOP_ACTIONS = 300;
    private ActiveLoop activeLoop = null;

    private static final class LoopStep {
        final int cardId;
        final String cardName;
        final boolean isSpell;
        final String desc;
        final boolean needsTap;
        Integer cachedStackId;
        Integer cachedEntityId;

        LoopStep(int cardId, String cardName, boolean isSpell, String desc, boolean needsTap) {
            this.cardId = cardId;
            this.cardName = cardName;
            this.isSpell = isSpell;
            this.desc = desc;
            this.needsTap = needsTap;
        }
    }

    private static final class ActiveLoop {
        final List<LoopStep> steps;
        final Set<Integer> excludeFromFloat;
        final boolean floatMana;
        final int turn;
        final PhaseType phase;
        final int baseStackSize;
        final Set<Integer> baseStackIds;
        int remainingIterations;
        int stepIdx = 0;
        int actionsRun = 0;
        boolean hasDrawStep = false;

        ActiveLoop(List<LoopStep> steps, Set<Integer> excludeFromFloat, boolean floatMana,
                   int repeat, int turn, PhaseType phase, int baseStackSize, Set<Integer> baseStackIds) {
            this.steps = steps;
            this.excludeFromFloat = excludeFromFloat;
            this.floatMana = floatMana;
            this.remainingIterations = repeat;
            this.turn = turn;
            this.phase = phase;
            this.baseStackSize = baseStackSize;
            this.baseStackIds = baseStackIds;
            for (LoopStep s : steps) {
                if (s.desc != null && s.desc.toLowerCase().contains("draw")) {
                    this.hasDrawStep = true;
                }
            }
        }
    }

    public LlmPlayerController(Game game, Player player, LobbyPlayer lp, BridgeProtocol protocol, int seatIndex, String scope) {
        super(game, player, lp);
        this.game = game;
        this.protocol = protocol;
        this.seatIndex = seatIndex;
        this.scope = scope != null ? scope : "tactical";
    }

    /**
     * With {@code --llm-facts sim}: the search, run on this seat's behalf to put a simulated chance to win on the options
     * of the decisions it knows how to play out (priority plays and passing, "you may cast" offers, optional triggers,
     * keeping a hand). It never answers a decision; the pilot does.
     */
    private SearchPlayerController advisor;

    void setAdvisor(SearchPlayerController advisor) { this.advisor = advisor; }
    SearchPlayerController getAdvisor() { return advisor; }

    /** The advisor's facts on a frame's options, by option index; null without an advisor or when it fails. */
    private JsonObject[] facts(java.util.function.Supplier<JsonObject[]> f) {
        if (advisor == null) {
            return null;
        }
        try {
            return f.get();
        } catch (RuntimeException e) {
            System.err.println("[fcsim-bridge] facts: " + e);
            advisor.stats.skip("facts: " + e.getClass().getSimpleName());
            return null;
        }
    }

    /** Puts the facts on the options they are for: one line for the pilot, and the numbers for the record. */
    private static void addFacts(JsonArray opts, JsonObject[] facts) {
        if (facts == null) {
            return;
        }
        for (int i = 0; i < facts.length && i < opts.size(); i++) {
            if (facts[i] != null) {
                JsonObject o = opts.get(i).getAsJsonObject();
                JsonObject sim = facts[i].deepCopy();
                o.addProperty("simulated_win_chance", sim.remove("shown").getAsString());
                o.add("sim", sim);
            }
        }
    }

    public int getLlmCalls() { return llmCalls; }
    int getLlmAnswers() { return llmAnswers; }
    public int getAiFallbacks() { return aiFallbacks; }
    public Map<String, Integer> getFallbackReasons() { return fallbackReasons; }
    public Map<String, Integer> getDroppedCasts() { return droppedCasts; }

    private void dropped(String why) {
        String key = why.length() > 160 ? why.substring(0, 160) : why;
        if (droppedCasts.size() >= 50 && !droppedCasts.containsKey(key)) {
            key = "other";
        }
        droppedCasts.merge(key, 1, Integer::sum);
    }

    /** Forge's AI answers this one; `why` is null when the pilot asked for it. */
    private void fallback(String why) {
        aiFallbacks++;
        if (why == null) {
            return;
        }
        String key = why.length() > 160 ? why.substring(0, 160) : why;
        if (fallbackReasons.size() >= 50 && !fallbackReasons.containsKey(key)) {
            key = "other";
        }
        fallbackReasons.merge(key, 1, Integer::sum);
    }
    public int getAutoPasses() { return autoPasses; }

    private boolean bypassLlm() {
        return game == null || game.isSimulationCopy() || game.isGameOver() || protocol == null;
    }

    private String currentStateKey() {
        int turn = game.getPhaseHandler().getTurn();
        String phase = game.getPhaseHandler().getPhase() != null ? game.getPhaseHandler().getPhase().name() : "";
        int stackSize = game.getStack().size();
        int topId = stackSize > 0 ? game.getStack().peek().getId() : 0;
        int handSize = player.getCardsIn(ZoneType.Hand).size();
        int bfSize = game.getCardsIn(ZoneType.Battlefield).size();
        int landsPlayed = player.getLandsPlayedThisTurn();
        int poolMana = player.getManaPool().totalMana();
        return turn + "|" + phase + "|" + stackSize + "|" + topId + "|" + handSize + "|" + bfSize + "|" + landsPlayed + "|" + poolMana;
    }

    private String stackSignature() {
        StringBuilder sb = new StringBuilder();
        for (SpellAbilityStackInstance si : game.getStack()) {
            sb.append(si.getId()).append(',');
        }
        return sb.toString();
    }

    private void syncStateKey() {
        String key = currentStateKey();
        if (!key.equals(lastStateKey)) {
            lastStateKey = key;
            failedKeysInState.clear();
        }
        String phaseKey = game.getPhaseHandler().getTurn() + "|"
                + (game.getPhaseHandler().getPhase() != null ? game.getPhaseHandler().getPhase().name() : "") + "|"
                + player.getLandsPlayedThisTurn() + "|" + game.getCardsIn(ZoneType.Battlefield).size() + "|"
                + game.getStack().getSpellsCastThisTurn().size() + "|" + player.getCardsIn(ZoneType.Graveyard).size();
        if (!phaseKey.equals(lastPhaseKey)) {
            lastPhaseKey = phaseKey;
            failedCardIdsInPhase.clear();
        }
        int turn = game.getPhaseHandler().getTurn();
        if (turn != actionsTurnNumber) {
            actionsTurnNumber = turn;
            actionsTakenThisTurn = 0;
            passedStateKeys.clear();
            passedTriggerKeys.clear();
            passedStackSignature = null;
        }
        if (game.getPhaseHandler().isPlayerTurn(player) && turn != passUntilTurnNumber) {
            passUntilMyTurn = false;
        }
    }

    private JsonObject askLlm(String decisionType, JsonObject extra) {
        JsonObject req = new JsonObject();
        req.addProperty("seat", seatIndex);
        req.addProperty("seat_name", player.getName());
        req.addProperty("decision", decisionType);
        JsonObject state = StateSerializer.serialize(game, player, lastLogIndex);
        req.add("state", state);
        if (state.has("log_size")) {
            lastLogIndex = state.get("log_size").getAsInt();
        }
        if (extra != null) {
            for (Map.Entry<String, JsonElement> e : extra.entrySet()) {
                req.add(e.getKey(), e.getValue());
            }
        }
        llmCalls++;
        JsonObject resp = protocol.request(req);
        if (resp == null) {
            fallback("bridge: no reply from the pilot");
            return null;
        }
        if (resp.has("fallback_ai") && resp.get("fallback_ai").getAsBoolean()) {
            fallback(null);
            return null;
        }
        return resp;
    }

    // ---- The protocol: every decision is a list of options the engine enumerated -----------------
    //
    // A frame is {decision, source, title, description?, options: [{index, label, ...facts}], min, max} beside the state,
    // and every answer is {"choices": [option indices], "why"}. Labels are built from engine data; Forge's own message, when
    // there is one, is only the description. Two shapes extend it:
    //   - combat: "groups" lists the creatures, each option names its "group", and the answer takes one option per group;
    //   - a number from a range wider than MAX_LISTED_NUMBERS values: no options, "number_min"/"number_max", and the answer
    //     is {"number": n}. X for Blue Sun's Zenith runs to 95: a hundred lines of "X = n" say nothing the range does not.
    // "repeats" lets an index be chosen more than once (modes that may repeat, the steps of a loop); "ordered" says the
    // order of the choices is the order they are carried out.

    static final int MAX_LISTED_NUMBERS = 30;
    private static final int MAX_LOOP_STEPS = 10;

    private static JsonObject option(JsonArray options, String label) {
        JsonObject o = new JsonObject();
        o.addProperty("index", options.size());
        o.addProperty("label", label);
        options.add(o);
        return o;
    }

    private static JsonObject frame(String source, String title, String description, JsonArray options, int min, int max) {
        JsonObject f = new JsonObject();
        f.addProperty("source", source != null ? source : "");
        f.addProperty("title", title);
        if (description != null && !description.isEmpty()) {
            f.addProperty("description", description);
        }
        f.add("options", options);
        f.addProperty("max", Math.max(0, max));
        f.addProperty("min", Math.max(0, Math.min(min, max)));
        return f;
    }

    /** Clamp a frame's bounds to what its options allow, unless an index may repeat. */
    private static JsonObject bounded(JsonObject f) {
        int n = f.getAsJsonArray("options").size();
        boolean repeats = f.has("repeats") && f.get("repeats").getAsBoolean();
        int max = f.get("max").getAsInt();
        if (!repeats) {
            max = Math.min(max, n);
        }
        f.addProperty("max", max);
        f.addProperty("min", Math.min(f.get("min").getAsInt(), max));
        return f;
    }

    private static String sourceName(SpellAbility sa) {
        return sa != null && sa.getHostCard() != null ? sa.getHostCard().getName() : "";
    }

    /** The pilot's choices, checked against the frame's own rules; null when there are none to carry out (counted). */
    private List<Integer> choose(String kind, JsonObject f) {
        bounded(f);
        JsonObject resp = askLlm(kind, f);
        if (resp == null) {
            return null;
        }
        String bad = checkChoices(f, resp);
        if (bad != null) {
            fallback("bridge: " + kind + ": " + bad);
            return null;
        }
        List<Integer> out = new ArrayList<>();
        for (JsonElement el : resp.getAsJsonArray("choices")) {
            out.add(el.getAsInt());
        }
        llmAnswers++;
        return out;
    }

    /** Why the answer breaks the frame's rules, or null when it keeps them. */
    static String checkChoices(JsonObject f, JsonObject resp) {
        if (!resp.has("choices") || !resp.get("choices").isJsonArray()) {
            return "the answer has no list of choices";
        }
        JsonArray opts = f.getAsJsonArray("options");
        int n = opts.size();
        boolean repeats = f.has("repeats") && f.get("repeats").getAsBoolean();
        Set<Integer> seen = new HashSet<>();
        Map<Integer, Integer> perGroup = new HashMap<>();
        int count = 0;
        for (JsonElement el : resp.getAsJsonArray("choices")) {
            if (!el.isJsonPrimitive() || !el.getAsJsonPrimitive().isNumber()) {
                return "a choice is not an option index";
            }
            int i = el.getAsInt();
            if (i < 0 || i >= n) {
                return "choice " + i + " is not one of the " + n + " options";
            }
            if (!seen.add(i) && !repeats) {
                return "choice " + i + " was given twice";
            }
            JsonObject o = opts.get(i).getAsJsonObject();
            if (o.has("group")) {
                perGroup.merge(o.get("group").getAsInt(), 1, Integer::sum);
            }
            count++;
        }
        if (f.has("groups")) {
            int groups = f.getAsJsonArray("groups").size();
            for (int g = 0; g < groups; g++) {
                if (perGroup.getOrDefault(g, 0) != 1) {
                    return "group " + g + " needs exactly one choice, got " + perGroup.getOrDefault(g, 0);
                }
            }
            return null;
        }
        int min = f.get("min").getAsInt();
        int max = f.get("max").getAsInt();
        if (count < min || count > max) {
            return count + " choices where the frame allows " + min + " to " + max;
        }
        return null;
    }

    /** A number from min to max: listed as options when there are few, else asked as a bounded number. Null: no answer. */
    private Integer chooseNumberIn(String source, String title, String description, int min, int max) {
        if (max - min + 1 <= MAX_LISTED_NUMBERS) {
            JsonArray opts = new JsonArray();
            for (int v = min; v <= max; v++) {
                option(opts, String.valueOf(v)).addProperty("value", v);
            }
            List<Integer> picked = choose("choose_number", frame(source, title, description, opts, 1, 1));
            return picked == null ? null : min + picked.get(0);
        }
        JsonObject f = new JsonObject();
        f.addProperty("source", source != null ? source : "");
        f.addProperty("title", title);
        if (description != null && !description.isEmpty()) {
            f.addProperty("description", description);
        }
        f.addProperty("number_min", min);
        f.addProperty("number_max", max);
        JsonObject resp = askLlm("choose_number", f);
        if (resp == null) {
            return null;
        }
        if (!resp.has("number") || !resp.get("number").isJsonPrimitive() || !resp.get("number").getAsJsonPrimitive().isNumber()) {
            fallback("bridge: choose_number: the answer has no number");
            return null;
        }
        int v = resp.get("number").getAsInt();
        if (v < min || v > max) {
            fallback("bridge: choose_number: " + v + " is outside " + min + " to " + max);
            return null;
        }
        llmAnswers++;
        return v;
    }

    /** Two options, the first carrying out the effect: confirms become a choice between them. Null: no answer. */
    private Boolean chooseYesNo(String source, String title, String description, String yes, String no) {
        return chooseYesNo(source, title, description, yes, no, null);
    }

    /** As above, with the advisor's facts on yes (index 0) and no (index 1). */
    private Boolean chooseYesNo(String source, String title, String description, String yes, String no, JsonObject[] facts) {
        JsonArray opts = new JsonArray();
        option(opts, yes);
        option(opts, no);
        addFacts(opts, facts);
        List<Integer> picked = choose("confirm", frame(source, title, description, opts, 1, 1));
        return picked == null ? null : picked.get(0) == 0;
    }

    /** Forge's cost text says what to do ("Pay 7 life", "Sacrifice a creature") unless it is only mana ("{2}"). */
    private static String payLabel(String cost) {
        return cost.startsWith("{") || (!cost.isEmpty() && Character.isDigit(cost.charAt(0))) ? "Pay " + cost : cost;
    }

    /** One of a list of named things (types, colors, piles, votes, numbers); "Choose none" last when optional. -1 is none. */
    private Integer chooseLabel(String source, String title, List<String> labels, boolean optional) {
        JsonArray opts = new JsonArray();
        for (String label : labels) {
            option(opts, label);
        }
        if (optional) {
            option(opts, "Choose none").addProperty("decline", true);
        }
        List<Integer> picked = choose("choose_entity", frame(source, title, null, opts, 1, 1));
        if (picked == null) {
            return null;
        }
        return picked.get(0) < labels.size() ? picked.get(0) : -1;
    }

    // ---- Labels and facts, from engine data ------------------------------------------------------

    private String playerLabel(Player p) {
        return p.getName() + (p.equals(player) ? " (you)" : "") + ", " + p.getLife() + " life";
    }

    private static String ptText(Card c) {
        return c.isCreature() ? " " + c.getNetPower() + "/" + c.getNetToughness() : "";
    }

    private static String keywordsText(Card c) {
        List<String> kws = new ArrayList<>();
        for (KeywordInterface kw : c.getKeywords()) {
            String s = kw.getOriginal();
            if (s != null && !s.isEmpty() && s.length() <= 32 && kws.size() < 5) {
                kws.add(s);
            }
        }
        return kws.isEmpty() ? "" : " [" + String.join(", ", kws) + "]";
    }

    /** A creature in combat: name, power/toughness and keywords. */
    private static String creatureLabel(Card c) {
        return c.getName() + ptText(c) + keywordsText(c);
    }

    private String entityLabel(GameEntity ge) {
        if (ge instanceof Player p) {
            return playerLabel(p);
        }
        if (ge instanceof Card c) {
            String ctrl = c.getController() != null ? (c.getController().equals(player) ? "yours" : c.getController().getName() + "'s") : "";
            String zone = c.getZone() != null ? c.getZone().getZoneType().name() : "";
            return c.getName() + ptText(c) + " (" + ctrl + ", " + zone + ")";
        }
        return ge.getName();
    }

    private void entityOption(JsonArray opts, GameEntity ge) {
        JsonObject o = option(opts, entityLabel(ge));
        o.addProperty("id", ge.getId());
        if (ge instanceof Card c) {
            o.addProperty("types", c.getType().toString());
        }
    }

    private void stackOption(JsonArray opts, SpellAbilityStackInstance si) {
        String ctrl = si.getActivatingPlayer() != null ? si.getActivatingPlayer().getName() + "'s " : "";
        String src = si.getSourceCard() != null ? si.getSourceCard().getName() : "ability";
        boolean copied = si.getSpellAbility() != null && si.getSpellAbility().isCopied();
        JsonObject o = option(opts, ctrl + src + (copied ? " (a copy)" : "") + " on the stack");
        o.addProperty("id", si.getId());
        o.addProperty("text", StateSerializer.clip(si.getStackDescription(), 220));
    }

    /** A card to choose: name, mana cost and types; its text when the list is short enough to read. */
    private static void cardOption(JsonArray opts, Card c, boolean withText) {
        String cost = c.getManaCost() != null && !c.getManaCost().isNoCost() ? " " + c.getManaCost() : "";
        JsonObject o = option(opts, c.getName() + cost + " — " + c.getType());
        o.addProperty("id", c.getId());
        o.addProperty("mana_value", c.getCMC());
        if (withText) {
            o.addProperty("text", StateSerializer.clip(c.getOracleText(), 220));
        }
    }

    /** A play to make with priority: what it is, what it costs, where the card is. */
    private static void playOption(JsonArray opts, SpellAbility sa) {
        Card host = sa.getHostCard();
        String name = host != null ? host.getName() : "ability";
        ZoneType zone = host != null && host.getZone() != null ? host.getZone().getZoneType() : null;
        String from = zone != null && zone != ZoneType.Hand && zone != ZoneType.Battlefield ? " from " + zone.name().toLowerCase() : "";
        String desc = StateSerializer.clip(sa.getDescription(), 260);
        JsonObject o;
        if (sa.isLandAbility()) {
            o = option(opts, "Play " + name + from);
        } else if (sa.isSpell()) {
            String cost = sa.getPayCosts() != null ? sa.getPayCosts().toSimpleString() : "";
            o = option(opts, "Cast " + name + " " + (cost == null || cost.isBlank() ? "(no cost)" : cost) + from);
            o.addProperty("text", desc);
        } else {
            o = option(opts, "Activate " + name + from + ": " + desc);
        }
        o.addProperty("kind", sa.isLandAbility() ? "play_land" : sa.isSpell() ? "cast" : "activate");
        o.addProperty("card_id", host != null ? host.getId() : -1);
    }

    /** The "you may cast/play" effect among sa and its sub-abilities (or the ability a trigger wraps). */
    private static SpellAbility playEffect(SpellAbility sa) {
        for (SpellAbility cur = sa; cur != null; cur = cur.getSubAbility()) {
            if (cur.getApi() == ApiType.Play) {
                return cur;
            }
            if (cur instanceof WrappedAbility wa && wa.getWrappedAbility() != null) {
                SpellAbility inner = playEffect(wa.getWrappedAbility());
                if (inner != null) {
                    return inner;
                }
            }
        }
        return null;
    }

    private static final Pattern CMC_LIMIT = Pattern.compile("cmc(LE|LT|EQ)([A-Za-z0-9]+)");

    /**
     * The highest mana value a "you may cast" effect allows, as Forge computes it now: a cmc bound in each of its ValidSA or
     * Valid entries ("Spell.Instant+cmcLEX", X from the host's SVars), and a total limit Forge passes as CMCLimit. Null
     * when some entry has no bound.
     */
    private static Integer manaValueLimit(SpellAbility play, Map<String, Object> params) {
        Integer limit = params != null && params.get("CMCLimit") instanceof Integer total ? total : null;
        if (play == null) {
            return limit;
        }
        for (String key : new String[]{"ValidSA", "Valid"}) {
            if (!play.hasParam(key)) {
                continue;
            }
            Integer widest = null;
            boolean unbounded = false;
            for (String entry : play.getParam(key).split(",")) {
                Matcher m = CMC_LIMIT.matcher(entry);
                if (!m.find()) {
                    unbounded = true;
                    break;
                }
                int v = AbilityUtils.calculateAmount(play.getHostCard(), m.group(2), play);
                if ("LT".equals(m.group(1))) {
                    v -= 1;
                }
                widest = widest == null ? v : Math.max(widest, v);
            }
            if (!unbounded && widest != null) {
                limit = limit == null ? widest : Math.min(limit, widest);
            }
        }
        return limit;
    }

    /** A card a "you may cast/play" effect offers, with what casting it costs and the effect's limit as Forge computes it. */
    private void playOffer(JsonArray opts, Card c, SpellAbility play, Map<String, Object> params) {
        boolean free = play != null && play.hasParam("WithoutManaCost");
        String verb = c.isLand() ? "Play " : "Cast ";
        String how;
        if (c.isLand()) {
            how = "";
        } else if (free) {
            how = " without paying its mana cost";
        } else if (play != null && play.hasParam("PlayCost") && !"ManaCost".equals(play.getParam("PlayCost"))) {
            how = ", paying " + play.getParam("PlayCost");
        } else {
            how = ", paying its mana cost " + (c.getManaCost() != null ? c.getManaCost().toString() : "");
        }
        JsonObject o = option(opts, verb + c.getName() + how);
        o.addProperty("id", c.getId());
        o.addProperty("mana_value", c.getCMC());
        Integer limit = manaValueLimit(play, params);
        if (limit != null) {
            o.addProperty("max_mana_value", limit);
        }
        o.addProperty("free", free);
        // Forge offers only cards that meet the effect's conditions (type, zone, mana value); the bridge has checked the
        // card has the targets it needs. A paid cast may still find no mana.
        o.addProperty("legal_now", true);
        o.addProperty("text", StateSerializer.clip(c.getOracleText(), 280));
    }

    // ---- Mulligans ------------------------------------------------------------------

    @Override
    public boolean mulliganKeepHand(Player firstPlayer, int cardsToReturn) {
        if (bypassLlm()) {
            return super.mulliganKeepHand(firstPlayer, cardsToReturn);
        }
        try {
            JsonArray opts = new JsonArray();
            option(opts, cardsToReturn > 0
                    ? "Keep this hand, then put " + cardsToReturn + " of its cards on the bottom of your library"
                    : "Keep this hand").addProperty("cards_to_bottom", cardsToReturn);
            option(opts, "Mulligan: shuffle this hand into your library and draw a new one");
            addFacts(opts, facts(() -> advisor.mulliganFacts(firstPlayer, cardsToReturn)));
            String first = firstPlayer != null ? "First player: " + firstPlayer.getName() + "." : "";
            List<Integer> picked = choose("mulligan", frame("", "Keep or mulligan your opening hand", first, opts, 1, 1));
            if (picked != null) {
                return picked.get(0) == 0;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] mulligan fallback: " + e);
            fallback("bridge: mulligan: " + e);
        }
        return super.mulliganKeepHand(firstPlayer, cardsToReturn);
    }

    @Override
    public CardCollectionView tuckCardsViaMulligan(CardCollectionView hand, int cardsToReturn) {
        if (bypassLlm() || cardsToReturn <= 0 || hand.size() <= cardsToReturn) {
            return super.tuckCardsViaMulligan(hand, cardsToReturn);
        }
        try {
            List<Card> handList = new ArrayList<>();
            JsonArray opts = new JsonArray();
            for (Card c : hand) {
                handList.add(c);
                cardOption(opts, c, false);
            }
            String title = "Put " + cardsToReturn + " card(s) from your hand on the bottom of your library";
            List<Integer> picked = choose("mulligan_bottom", frame("", title, null, opts, cardsToReturn, cardsToReturn));
            if (picked != null) {
                CardCollection chosen = new CardCollection();
                for (int i : picked) {
                    chosen.add(handList.get(i));
                }
                return chosen;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] mulligan_bottom fallback: " + e);
            fallback("bridge: mulligan_bottom: " + e);
        }
        return super.tuckCardsViaMulligan(hand, cardsToReturn);
    }

    // ---- Priority / Playing Spells, Lands, and Abilities ----------------------------

    /**
     * Whether a target can only be a spell or ability on the stack: counterspells, Redirect. "Target spell or permanent"
     * (Venser, Shaper Savant; Sink into Stupor; Jeskai Revelation) can also be a permanent, so it takes the general path,
     * whose candidates include the cards on the stack. Until 2026-12-13 those three were offered only while an
     * opponent's spell was on the stack, and Gandalf's free Sink into Stupor was dropped without a word.
     */
    private static boolean onlyStackTargets(TargetRestrictions tgt) {
        return tgt != null && tgt.getZone() != null && !tgt.getZone().isEmpty()
                && tgt.getZone().stream().allMatch(z -> z == ZoneType.Stack);
    }

    private List<SpellAbilityStackInstance> getLegalStackTargets(SpellAbility sa) {
        List<SpellAbilityStackInstance> out = new ArrayList<>();
        if (sa == null || game.getStack().isEmpty()) {
            return out;
        }
        for (SpellAbilityStackInstance si : game.getStack()) {
            SpellAbility targetSa = si.getSpellAbility();
            if (targetSa != null && sa.canTarget(targetSa)) {
                out.add(si);
            }
        }
        return out;
    }

    /** The mana ability of an untapped permanent that floats safely: only a {T} cost, no damage to you; the biggest one. */
    private SpellAbility floatableManaAbility(Card c, Set<Integer> excludeCardIds) {
        if (c.isTapped() || (excludeCardIds != null && excludeCardIds.contains(c.getId()))) {
            return null;
        }
        if (c.isCreature() && c.isSick() && !c.hasKeyword("Haste")) {
            return null;
        }
        List<SpellAbility> manaAbilities = ComputerUtilMana.getAIPlayableMana(c);
        if (manaAbilities == null || manaAbilities.isEmpty()) {
            return null;
        }
        SpellAbility best = null;
        int bestScore = -1;
        for (SpellAbility ma : manaAbilities) {
            if (ma == null || !ma.isManaAbility()) continue;
            try {
                ma.setActivatingPlayer(player);
                if (!ma.canPlay()) continue;
                if (ma.getPayCosts() == null || !ma.getPayCosts().hasOnlySpecificCostType(CostTap.class)) {
                    continue;
                }
                if (ComputerUtilMana.estimateTapDamage(player, ma) > 0) {
                    continue;
                }
                String prod = ma.getManaPart() != null ? ma.getManaPart().getOrigProduced() : "";
                int amount = 1;
                if (ma.getManaPart() != null && ma.getParam("Amount") != null) {
                    try {
                        amount = Integer.parseInt(ma.getParam("Amount"));
                    } catch (NumberFormatException ignored) {
                        amount = Math.max(1, prod.split(" ").length);
                    }
                } else if (prod != null && !prod.isEmpty()) {
                    // e.g. "C C C" -> 3, "U" -> 1
                    String trimmed = prod.trim();
                    if (trimmed.contains(" ")) {
                        amount = trimmed.split("\\s+").length;
                    }
                }
                boolean hasColor = prod != null && (prod.contains("U") || prod.contains("B") || prod.contains("W") || prod.contains("R") || prod.contains("G") || prod.contains("Any"));
                int score = amount * 10 + (hasColor ? 2 : 0);
                if (score > bestScore) {
                    bestScore = score;
                    best = ma;
                }
            } catch (Exception ignored) {
            }
        }
        return best;
    }

    private boolean hasFloatableMana() {
        for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
            if (floatableManaAbility(c, null) != null) {
                return true;
            }
        }
        return false;
    }

    private int floatSafeManaSources(Set<Integer> excludeCardIds) {
        int before = player.getManaPool().totalMana();
        List<Card> perms = new ArrayList<>();
        for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
            perms.add(c);
        }
        for (Card c : perms) {
            SpellAbility best = floatableManaAbility(c, excludeCardIds);
            if (best != null) {
                try {
                    best.setActivatingPlayer(player);
                    ComputerUtil.playNoStack(player, best, game, false);
                } catch (Exception ignored) {
                }
            }
        }
        return Math.max(0, player.getManaPool().totalMana() - before);
    }

    private List<SpellAbility> collectPlayableOptions() {
        return collectPlayableOptions(false);
    }

    private List<SpellAbility> collectPlayableOptions(boolean ignoreFailedPhase) {
        List<SpellAbility> results = new ArrayList<>();
        Set<String> seen = new HashSet<>();

        // 1. Playable lands (including MDFC land backs when legal)
        CardCollection lands = ComputerUtilAbility.getAvailableLandsToPlay(game, player);
        if (lands != null) {
            for (Card land : lands) {
                for (SpellAbility sa : land.getAllPossibleAbilities(player, true)) {
                    if (sa.isLandAbility()) {
                        sa.setActivatingPlayer(player);
                        if (sa.canPlay()) {
                            String key = saKey(sa);
                            if (!failedKeysInState.contains(key) && seen.add(key)) {
                                results.add(sa);
                            }
                        }
                    }
                }
            }
        }

        // 2. Playable non-mana spells and activated abilities
        CardCollection available = ComputerUtilAbility.getAvailableCards(game, player);
        List<SpellAbility> raw = ComputerUtilAbility.getSpellAbilities(available, player);
        List<SpellAbility> all = ComputerUtilAbility.getOriginalAndAltCostAbilities(raw, player);
        for (SpellAbility sa : all) {
            if (sa == null || sa.isManaAbility() || sa.isLandAbility()) {
                continue;
            }
            try {
                sa.setActivatingPlayer(player);
                if (!sa.canPlay()) {
                    continue;
                }
                if (!ComputerUtilCost.canPayCost(sa, player, false)) {
                    continue;
                }
                // If spell requires targets, verify at least one legal target exists (handles both stack & non-stack targets)
                if (sa.usesTargeting()) {
                    TargetRestrictions tgt = sa.getTargetRestrictions();
                    if (tgt != null && tgt.getMinTargets(sa.getHostCard(), sa) > 0) {
                        int minT = tgt.getMinTargets(sa.getHostCard(), sa);
                        boolean stackTarget = onlyStackTargets(tgt);
                        if (stackTarget) {
                            List<SpellAbilityStackInstance> stackCands = getLegalStackTargets(sa);
                            if (stackCands.size() < minT) {
                                continue;
                            }
                        } else {
                            List<GameEntity> cands = tgt.getAllCandidates(sa, false);
                            if (cands == null || cands.size() < minT) {
                                continue;
                            }
                            // Skip no-op Equip onto the only creature already equipped by this Equipment
                            Card host = sa.getHostCard();
                            if (host != null && host.isEquipment() && sa.getApi() == ApiType.Attach
                                    && host.isEquipping() && cands.size() == 1 && cands.get(0).equals(host.getEquipping())) {
                                continue;
                            }
                        }
                    }
                }
                String key = saKey(sa);
                String cardKey = sa.getHostCard() != null ? (sa.getHostCard().getId() + ":" + sa.isSpell()) : key;
                boolean blocked = !ignoreFailedPhase && (failedKeysInState.contains(key) || failedCardIdsInPhase.contains(cardKey));
                if (!blocked && seen.add(key)) {
                    results.add(sa);
                }
            } catch (Exception ignored) {
                // Skip abilities that throw during speculative legality checks
            }
        }
        return results;
    }

    private static String saKey(SpellAbility sa) {
        Card host = sa.getHostCard();
        String hostId = host != null ? String.valueOf(host.getId()) : "none";
        String desc = sa.getDescription() != null ? sa.getDescription() : sa.toString();
        return hostId + "::" + (sa.isLandAbility() ? "LAND" : sa.isSpell() ? "SPELL" : "ACT") + "::" + desc;
    }

    private boolean stackThreatensMe() {
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (si.getActivatingPlayer() != null && !si.getActivatingPlayer().equals(player)) {
                if (si.getTargetChoices() != null) {
                    for (Player tp : si.getTargetChoices().getTargetPlayers()) {
                        if (player.equals(tp)) return true;
                    }
                    for (Card tc : si.getTargetChoices().getTargetCards()) {
                        if (player.equals(tc.getController())) return true;
                    }
                }
            }
        }
        return false;
    }

    private boolean populateStepTargets(SpellAbility chosen, LoopStep step) {
        chosen.setActivatingPlayer(player);
        SpellAbility cur = chosen;
        boolean isFirst = true;
        while (cur != null) {
            if (cur.usesTargeting() && cur.getTargets().isEmpty()) {
                cur.setActivatingPlayer(player);
                TargetRestrictions tgt = cur.getTargetRestrictions();
                boolean stackTarget = onlyStackTargets(tgt);
                if (isFirst && step != null) {
                    if (stackTarget && step.cachedStackId != null) {
                        for (SpellAbilityStackInstance si : getLegalStackTargets(cur)) {
                            if (si.getId() == step.cachedStackId) {
                                cur.resetTargets();
                                cur.getTargets().add(si.getSpellAbility());
                                break;
                            }
                        }
                    } else if (!stackTarget && step.cachedEntityId != null && tgt != null) {
                        for (GameEntity ge : tgt.getAllCandidates(cur, false)) {
                            if (ge.getId() == step.cachedEntityId) {
                                cur.resetTargets();
                                cur.getTargets().add(ge);
                                break;
                            }
                        }
                    }
                }
                if (cur.getTargets().isEmpty()) {
                    if (!chooseTargetsFor(cur)) {
                        return false;
                    }
                    if (isFirst && step != null) {
                        if (stackTarget && cur.getTargets().getFirstTargetedSpell() != null) {
                            SpellAbility ts = cur.getTargets().getFirstTargetedSpell();
                            for (SpellAbilityStackInstance si : game.getStack()) {
                                if (si.getSpellAbility() == ts) {
                                    step.cachedStackId = si.getId();
                                    break;
                                }
                            }
                        } else if (!stackTarget && cur.getTargets().getFirstTargetedCard() != null) {
                            step.cachedEntityId = cur.getTargets().getFirstTargetedCard().getId();
                        } else if (!stackTarget && cur.getTargets().getFirstTargetedPlayer() != null) {
                            step.cachedEntityId = cur.getTargets().getFirstTargetedPlayer().getId();
                        }
                    }
                }
            }
            isFirst = false;
            cur = cur.getSubAbility();
        }
        return true;
    }

    private SpellAbility matchLoopStep(LoopStep step, List<SpellAbility> options) {
        // Exact match by card ID + description first
        for (SpellAbility sa : options) {
            Card host = sa.getHostCard();
            String desc = sa.getDescription() != null ? sa.getDescription() : sa.toString();
            if (host != null && host.getId() == step.cardId && sa.isSpell() == step.isSpell && desc.equals(step.desc)) {
                return sa;
            }
        }
        // Fallback match by card name + description (e.g. Hullbreaker Horror zone-changing loops)
        for (SpellAbility sa : options) {
            Card host = sa.getHostCard();
            String desc = sa.getDescription() != null ? sa.getDescription() : sa.toString();
            if (host != null && host.getName().equals(step.cardName) && sa.isSpell() == step.isSpell && desc.equals(step.desc)) {
                return sa;
            }
        }
        return null;
    }

    /**
     * Advance an active deterministic loop through Forge's real rules engine.
     * Returns:
     *   - a singleton list with the next SpellAbility to execute,
     *   - Collections.emptyList() to auto-pass while our own loop items resolve on the stack,
     *   - null if the loop finished or aborted (caller should fall through to normal LLM prompt).
     */
    private List<SpellAbility> stepActiveLoop() {
        if (activeLoop == null) {
            return null;
        }
        // Safety aborts: phase/turn change, iteration limit, self-deck protection, or opponent interaction!
        if (activeLoop.remainingIterations <= 0
                || activeLoop.actionsRun >= MAX_LOOP_ACTIONS
                || game.getPhaseHandler().getTurn() != activeLoop.turn
                || game.getPhaseHandler().getPhase() != activeLoop.phase) {
            activeLoop = null;
            return null;
        }
        if (activeLoop.hasDrawStep && player.getCardsIn(ZoneType.Library).size() <= 3) {
            activeLoop = null;
            return null;
        }
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (!activeLoop.baseStackIds.contains(si.getId()) && !player.equals(si.getActivatingPlayer())) {
                // An opponent responded to our loop! Abort immediately and wake up LLM!
                activeLoop = null;
                return null;
            }
        }
        // Let our own loop step / trigger resolve on the stack before starting the next step
        if (game.getStack().size() > activeLoop.baseStackSize) {
            autoPasses++;
            return Collections.emptyList();
        }
        // Top of a loop iteration: float safe painless {T} mana sources
        if (activeLoop.stepIdx == 0 && activeLoop.floatMana) {
            floatSafeManaSources(activeLoop.excludeFromFloat);
        }
        LoopStep step = activeLoop.steps.get(activeLoop.stepIdx);
        List<SpellAbility> opts = collectPlayableOptions(true);
        SpellAbility chosen = matchLoopStep(step, opts);
        if (chosen == null) {
            activeLoop = null;
            return null;
        }
        if (!populateStepTargets(chosen, step)) {
            activeLoop = null;
            return null;
        }
        activeLoop.actionsRun++;
        activeLoop.stepIdx++;
        if (activeLoop.stepIdx >= activeLoop.steps.size()) {
            activeLoop.stepIdx = 0;
            activeLoop.remainingIterations--;
        }
        passedStackSignature = null;
        passedStateKeys.clear();
        return Collections.singletonList(chosen);
    }

    boolean hasActiveLoop() {
        return activeLoop != null;
    }

    /** True when the pilot previously latched a pass covering this state/stack/turn. */
    boolean isPriorityLatched() {
        syncStateKey();
        if (actionsTakenThisTurn >= MAX_ACTIONS_PER_TURN) {
            return true;
        }
        boolean isMyTurn = game.getPhaseHandler().isPlayerTurn(player);
        PhaseType phase = game.getPhaseHandler().getPhase();
        boolean isMyMain = isMyTurn && (phase == PhaseType.MAIN1 || phase == PhaseType.MAIN2) && game.getStack().isEmpty();
        if (!isMyTurn && passUntilMyTurn) {
            int oppCasts = game.getStack().getSpellsCastThisTurn().size();
            int topId = game.getStack().isEmpty() ? -1 : game.getStack().peek().getId();
            boolean newThreat = topId != passUntilTopStackId && stackThreatensMe();
            boolean newBigSpell = topId != passUntilTopStackId && oppCasts >= Math.max(3, passUntilOppCastsSnapshot + 1);
            if (!newThreat && !newBigSpell) {
                return true;
            }
            passUntilMyTurn = false;
        }
        String stackSig = stackSignature();
        if (!isMyMain && passedStackSignature != null && passedStackSignature.equals(stackSig) && !stackSig.isEmpty()) {
            return true;
        }
        if (!game.getStack().isEmpty()) {
            SpellAbilityStackInstance topSi = game.getStack().peek();
            if (topSi.isTrigger() && topSi.getSourceCard() != null) {
                String topTriggerKey = game.getPhaseHandler().getTurn() + "|"
                        + (phase != null ? phase.name() : "") + "|"
                        + topSi.getSourceCard().getName() + "|"
                        + StateSerializer.clip(topSi.getStackDescription(), 80);
                if (passedTriggerKeys.contains(topTriggerKey)) {
                    return true;
                }
            }
        }
        return passedStateKeys.contains(lastStateKey);
    }

    /** True in tactical scope on empty-stack phases where Commander pilots routinely pass. */
    boolean isTacticalQuietPhase() {
        if (!"tactical".equals(scope) || !game.getStack().isEmpty()) {
            return false;
        }
        boolean isMyTurn = game.getPhaseHandler().isPlayerTurn(player);
        PhaseType phase = game.getPhaseHandler().getPhase();
        boolean hasAttackers = game.getPhaseHandler().getCombat() != null
                && !game.getPhaseHandler().getCombat().getAttackers().isEmpty();
        boolean activePhase = isMyTurn
                ? (phase == PhaseType.MAIN1 || phase == PhaseType.MAIN2
                   || (phase == PhaseType.COMBAT_DECLARE_ATTACKERS && hasAttackers))
                : (phase == PhaseType.END_OF_TURN
                   || (phase == PhaseType.COMBAT_DECLARE_ATTACKERS && hasAttackers));
        return !activePhase;
    }

    @Override
    public List<SpellAbility> chooseSpellAbilityToPlay() {
        return chooseSpellAbilityToPlayWithFacts(null, true);
    }

    List<SpellAbility> chooseSpellAbilityToPlayWithFacts(SearchPlayerController.SearchOutcome precomputed, boolean fallbackToAi) {
        if (bypassLlm()) {
            return fallbackToAi ? super.chooseSpellAbilityToPlay() : null;
        }
        syncStateKey();

        // Execute an active deterministic combo loop before normal priority guards
        if (activeLoop != null) {
            List<SpellAbility> loopAction = stepActiveLoop();
            if (loopAction != null) {
                return loopAction.isEmpty() ? null : loopAction;
            }
            // Loop just finished or aborted — refresh state key and wake up LLM cleanly!
            syncStateKey();
            passedStateKeys.remove(lastStateKey);
            passedStackSignature = null;
        }

        // Guard against runaway activation loops on one turn
        if (actionsTakenThisTurn >= MAX_ACTIONS_PER_TURN) {
            autoPasses++;
            return null;
        }

        boolean isMyTurn = game.getPhaseHandler().isPlayerTurn(player);
        PhaseType phase = game.getPhaseHandler().getPhase();
        boolean isMyMain = isMyTurn && (phase == PhaseType.MAIN1 || phase == PhaseType.MAIN2) && game.getStack().isEmpty();

        // Respect pass_until_my_turn latch unless a NEW threat targets me or a NEW spell is cast on a big opponent turn
        if (!isMyTurn && passUntilMyTurn) {
            int oppCasts = game.getStack().getSpellsCastThisTurn().size();
            int topId = game.getStack().isEmpty() ? -1 : game.getStack().peek().getId();
            boolean newThreat = topId != passUntilTopStackId && stackThreatensMe();
            boolean newBigSpell = topId != passUntilTopStackId && oppCasts >= Math.max(3, passUntilOppCastsSnapshot + 1);
            if (!newThreat && !newBigSpell) {
                autoPasses++;
                return null;
            }
            passUntilMyTurn = false;
        }

        // Respect stack-pass latch
        String stackSig = stackSignature();
        if (!isMyMain && passedStackSignature != null && passedStackSignature.equals(stackSig) && !stackSig.isEmpty()) {
            autoPasses++;
            return null;
        }

        // Collapse repeated passes on identical triggers in the same phase (e.g. 5x Dictate of Erebos triggers)
        String topTriggerKey = null;
        if (!game.getStack().isEmpty()) {
            SpellAbilityStackInstance topSi = game.getStack().peek();
            if (topSi.isTrigger() && topSi.getSourceCard() != null) {
                topTriggerKey = game.getPhaseHandler().getTurn() + "|"
                        + (phase != null ? phase.name() : "") + "|"
                        + topSi.getSourceCard().getName() + "|"
                        + StateSerializer.clip(topSi.getStackDescription(), 80);
                if (passedTriggerKeys.contains(topTriggerKey)) {
                    autoPasses++;
                    return null;
                }
            }
        }

        // Already passed in this exact state
        if (passedStateKeys.contains(lastStateKey)) {
            autoPasses++;
            return null;
        }

        List<SpellAbility> options = collectPlayableOptions();
        if (options.isEmpty()) {
            autoPasses++;
            return null;
        }

        // In tactical scope, skip empty-stack phases where Commander players almost never act:
        // - On your own turn: ask in MAIN1, MAIN2, and COMBAT_DECLARE_ATTACKERS (if attackers exist)
        // - On opponents' turns: ask in END_OF_TURN, or COMBAT_DECLARE_ATTACKERS (if attackers exist)
        if ("tactical".equals(scope) && game.getStack().isEmpty()) {
            boolean hasAttackers = game.getPhaseHandler().getCombat() != null
                    && !game.getPhaseHandler().getCombat().getAttackers().isEmpty();
            boolean activePhase = isMyTurn
                    ? (phase == PhaseType.MAIN1 || phase == PhaseType.MAIN2
                       || (phase == PhaseType.COMBAT_DECLARE_ATTACKERS && hasAttackers))
                    : (phase == PhaseType.END_OF_TURN
                       || (phase == PhaseType.COMBAT_DECLARE_ATTACKERS && hasAttackers));
            if (!activePhase) {
                autoPasses++;
                return null;
            }
        }

        try {
            for (int floatAttempts = 0; floatAttempts < 2; floatAttempts++) {
                // The plays by their option index, and passing after them (index options.size()), as the advisor sees
                // them; again after floating mana, which changes the plays
                List<SpellAbility> plays = options;
                JsonObject[] simFacts = (floatAttempts == 0 && precomputed != null)
                        ? SearchPlayerController.projectPriorityFacts(precomputed, plays)
                        : facts(() -> advisor.playFacts(plays));
                JsonArray opts = new JsonArray();
                for (SpellAbility sa : options) {
                    playOption(opts, sa);
                }
                int nPlays = options.size();
                List<String> actions = new ArrayList<>();
                actionOption(opts, actions, "pass", isMyMain ? "Pass priority (go on to the next step)" : "Pass priority");
                if (!stackSig.isEmpty()) {
                    actionOption(opts, actions, "pass_stack", "Pass until the stack has resolved");
                }
                if (!isMyTurn) {
                    actionOption(opts, actions, "pass_until_my_turn", "Pass until your next turn (you are asked again if a new "
                            + "spell or ability targets you or your permanents, or a third spell is cast this turn)");
                }
                if (floatAttempts == 0 && hasFloatableMana()) {
                    actionOption(opts, actions, "float_mana", "Tap your untapped mana sources whose only cost is {T} and that "
                            + "deal you no damage, keep the mana in your pool, and choose again");
                }
                actionOption(opts, actions, "loop", "Repeat a sequence of the plays above (you choose the steps, then the "
                        + "number of times; it stops if an opponent responds)");
                addFacts(opts, simFacts);
                String active = game.getPhaseHandler().getPlayerTurn() != null ? game.getPhaseHandler().getPlayerTurn().getName() : "";
                String title = isMyMain ? "Your main phase, the stack is empty: choose a play or pass"
                        : isMyTurn ? "You have priority on your turn: choose a play or pass"
                        : "You have priority on " + active + "'s turn: choose a play or pass";
                JsonObject f = frame("", title, null, opts, 1, 1);
                f.addProperty("is_my_main", isMyMain);
                f.addProperty("stack_size", game.getStack().size());

                List<Integer> picked = choose("choose_action", f);
                if (picked == null) {
                    return fallbackToAi ? super.chooseSpellAbilityToPlay() : null;
                }
                int k = picked.get(0);
                if (k < nPlays) {
                    SpellAbility chosen = options.get(k);
                    chooseXValueIfNeeded(chosen);
                    if (!populateStepTargets(chosen, null)) {
                        failedKeysInState.add(saKey(chosen));
                        return null;
                    }
                    actionsTakenThisTurn++;
                    passedStackSignature = null;
                    failedKeysInState.add(saKey(chosen));
                    if (chosen.isSpell() && chosen.getHostCard() != null) {
                        failedCardIdsInPhase.add(chosen.getHostCard().getId() + ":true");
                    }
                    return Collections.singletonList(chosen);
                }
                String action = actions.get(k - nPlays);
                if ("pass_until_my_turn".equals(action)) {
                    passUntilMyTurn = true;
                    passUntilTurnNumber = game.getPhaseHandler().getTurn();
                    passUntilOppCastsSnapshot = game.getStack().getSpellsCastThisTurn().size();
                    passUntilTopStackId = game.getStack().isEmpty() ? -1 : game.getStack().peek().getId();
                    passedStateKeys.add(lastStateKey);
                    return null;
                }
                if ("pass_stack".equals(action)) {
                    passedStackSignature = stackSig;
                    passedStateKeys.add(lastStateKey);
                    return null;
                }
                if ("float_mana".equals(action)) {
                    int added = floatSafeManaSources(Collections.emptySet());
                    if (added == 0) {
                        passedStateKeys.add(lastStateKey);
                        return null;
                    }
                    // Stay in the SAME phase (do NOT return null, which passes priority and empties the pool!)
                    syncStateKey();
                    passedStackSignature = null;
                    failedKeysInState.clear();
                    options = collectPlayableOptions();
                    if (options.isEmpty()) {
                        return null;
                    }
                    continue;
                }
                if ("loop".equals(action)) {
                    List<SpellAbility> first = startLoop(options);
                    if (first != null) {
                        return first.isEmpty() ? null : first;
                    }
                    passedStateKeys.add(lastStateKey);
                    return null;
                }
                // pass
                passedStateKeys.add(lastStateKey);
                if (topTriggerKey != null) {
                    passedTriggerKeys.add(topTriggerKey);
                }
                return null;
            }
            return null;
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseSpellAbilityToPlay fallback: " + e);
            fallback("bridge: chooseSpellAbilityToPlay: " + e);
            return fallbackToAi ? super.chooseSpellAbilityToPlay() : null;
        }
    }

    private static void actionOption(JsonArray opts, List<String> actions, String action, String label) {
        option(opts, label).addProperty("action", action);
        actions.add(action);
    }

    /**
     * A loop is two more questions: the steps, in order, from the plays on offer (a play may come more than once), then
     * how many times. Safe {T} mana is floated before each pass through the steps. Null when no loop was started.
     */
    private List<SpellAbility> startLoop(List<SpellAbility> options) {
        JsonArray opts = new JsonArray();
        for (SpellAbility sa : options) {
            playOption(opts, sa);
        }
        JsonObject f = frame("", "The steps of one pass through the loop, in order", null, opts, 1, MAX_LOOP_STEPS);
        f.addProperty("ordered", true);
        f.addProperty("repeats", true);
        List<Integer> picked = choose("choose_loop", f);
        if (picked == null) {
            return null;
        }
        Integer repeat = chooseNumberIn("", "How many times to run the loop", null, 1, MAX_LOOP_ITERATIONS);
        if (repeat == null) {
            return null;
        }
        List<LoopStep> steps = new ArrayList<>();
        Set<Integer> excludeFloat = new HashSet<>();
        for (int idx : picked) {
            SpellAbility sa = options.get(idx);
            Card host = sa.getHostCard();
            if (host != null) {
                String desc = sa.getDescription() != null ? sa.getDescription() : sa.toString();
                boolean needsTap = sa.getPayCosts() != null && sa.getPayCosts().hasTapCost();
                steps.add(new LoopStep(host.getId(), host.getName(), sa.isSpell(), desc, needsTap));
                if (needsTap) {
                    excludeFloat.add(host.getId());
                }
            }
        }
        if (steps.isEmpty()) {
            return null;
        }
        Set<Integer> baseIds = new HashSet<>();
        for (SpellAbilityStackInstance si : game.getStack()) {
            baseIds.add(si.getId());
        }
        activeLoop = new ActiveLoop(steps, excludeFloat, true, repeat, game.getPhaseHandler().getTurn(),
                game.getPhaseHandler().getPhase(), game.getStack().size(), baseIds);
        return stepActiveLoop();
    }

    // ---- Combat: Attackers & Blockers -----------------------------------------------

    @Override
    public void declareAttackers(Player attackingPlayer, Combat combat) {
        declareAttackersWithFacts(attackingPlayer, combat, null, true);
    }

    void declareAttackersWithFacts(Player attackingPlayer, Combat combat, SearchPlayerController.SearchOutcome precomputed, boolean fallbackToAi) {
        if (bypassLlm() || !player.equals(attackingPlayer)) {
            if (fallbackToAi) {
                super.declareAttackers(attackingPlayer, combat);
            }
            return;
        }
        FCollectionView<GameEntity> defenders = CombatUtil.getAllPossibleDefenders(attackingPlayer);
        if (defenders == null || defenders.isEmpty()) {
            return;
        }
        List<Card> legalAttackers = new ArrayList<>();
        for (Card c : attackingPlayer.getCreaturesInPlay()) {
            if (CombatUtil.canAttack(c)) {
                boolean canHitAny = false;
                for (GameEntity d : defenders) {
                    if (CombatUtil.canAttack(c, d)) {
                        canHitAny = true;
                        break;
                    }
                }
                if (canHitAny) {
                    legalAttackers.add(c);
                }
            }
        }
        if (legalAttackers.isEmpty()) {
            autoPasses++;
            return;
        }

        try {
            // One group per creature: not attacking, or each defender it may attack. A creature that must attack (goad,
            // "attacks each combat if able") is offered only the choices that break the fewest of its own requirements; a
            // defender behind an attack cost stays on offer, since a requirement never obliges paying one.
            AttackConstraints constraints = combat.getAttackConstraints();
            JsonArray groups = new JsonArray();
            JsonArray opts = new JsonArray();
            List<Card> optAttacker = new ArrayList<>();
            List<GameEntity> optDefender = new ArrayList<>();
            for (Card c : legalAttackers) {
                int g = groups.size();
                JsonObject grp = new JsonObject();
                grp.addProperty("group", g);
                grp.addProperty("label", creatureLabel(c));
                grp.addProperty("id", c.getId());
                groups.add(grp);
                List<GameEntity> choices = new ArrayList<>();
                choices.add(null);
                for (GameEntity d : defenders) {
                    if (CombatUtil.canAttack(c, d)) {
                        choices.add(d);
                    }
                }
                AttackRequirement req = constraints.getRequirements().get(c);
                int fewest = Integer.MAX_VALUE;
                if (req != null && req.hasRequirement()) {
                    for (GameEntity d : choices) {
                        if (d == null || CombatUtil.getAttackCost(game, c, d) == null) {
                            fewest = Math.min(fewest, req.countOwnViolations(d));
                        }
                    }
                }
                for (GameEntity d : choices) {
                    Cost cost = d != null ? CombatUtil.getAttackCost(game, c, d) : null;
                    if (fewest != Integer.MAX_VALUE && cost == null && req.countOwnViolations(d) > fewest) {
                        continue;
                    }
                    JsonObject o = option(opts, d == null ? "Don't attack" : "Attack " + defenderLabel(d));
                    o.addProperty("group", g);
                    if (d != null) {
                        o.addProperty("defender_id", d.getId());
                    }
                    if (cost != null) {
                        o.addProperty("attack_cost", cost.toSimpleString());
                    }
                    optAttacker.add(c);
                    optDefender.add(d);
                }
            }
            SearchPlayerController.CombatFacts combatFacts = null;
            if (precomputed != null) {
                combatFacts = SearchPlayerController.projectAttackFacts(precomputed, optAttacker, optDefender);
            } else if (advisor != null) {
                try {
                    combatFacts = advisor.attackFacts(attackingPlayer, combat, optAttacker, optDefender);
                } catch (RuntimeException e) {
                    System.err.println("[fcsim-bridge] attack facts: " + e);
                    advisor.stats.skip("facts: " + e.getClass().getSimpleName());
                }
            }
            if (combatFacts != null) {
                addFacts(opts, combatFacts.optionFacts);
            }
            JsonObject f = frame("", "Declare attackers: one choice for each creature that can attack",
                    combatFacts != null ? combatFacts.summary : null, opts,
                    groups.size(), groups.size());
            f.add("groups", groups);
            if (combatFacts != null && combatFacts.planFacts != null && combatFacts.planFacts.size() > 0) {
                f.add("sim_plans", combatFacts.planFacts);
            }

            List<Integer> picked = choose("declare_attackers", f);
            if (picked == null) {
                if (fallbackToAi) {
                    super.declareAttackers(attackingPlayer, combat);
                }
                return;
            }
            for (int i : picked) {
                if (optDefender.get(i) != null) {
                    combat.addAttacker(optAttacker.get(i), optDefender.get(i));
                }
            }
            // Rules across creatures ("can't attack alone", "no more than two creatures can attack you") are checked here.
            if (!CombatUtil.validateAttackers(combat)) {
                combat.clearAttackers();
                fallback("bridge: declare_attackers: the attack broke a rule Forge checks across creatures");
                if (fallbackToAi) {
                    super.declareAttackers(attackingPlayer, combat);
                }
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] declareAttackers fallback: " + e);
            fallback("bridge: declareAttackers: " + e);
            if (fallbackToAi) {
                super.declareAttackers(attackingPlayer, combat);
            }
        }
    }

    private String defenderLabel(GameEntity d) {
        if (d instanceof Player p) {
            int untapped = 0;
            for (Card bc : p.getCreaturesInPlay()) {
                if (!bc.isTapped()) untapped++;
            }
            return playerLabel(p) + ", " + untapped + " untapped creature(s)";
        }
        if (d instanceof Card c) {
            String kind = c.isPlaneswalker() ? "planeswalker, " + c.getCurrentLoyalty() + " loyalty"
                    : c.isBattle() ? "battle, " + c.getCurrentDefense() + " defense" : c.getType().toString();
            return c.getName() + " (" + c.getController().getName() + "'s " + kind + ")";
        }
        return d.getName();
    }

    @Override
    public void declareBlockers(Player defender, Combat combat) {
        declareBlockersWithFacts(defender, combat, null, true);
    }

    void declareBlockersWithFacts(Player defender, Combat combat, SearchPlayerController.SearchOutcome precomputed, boolean fallbackToAi) {
        if (bypassLlm() || !player.equals(defender)) {
            if (fallbackToAi) {
                super.declareBlockers(defender, combat);
            }
            return;
        }
        // Gather attackers aimed at this player or their planeswalkers
        List<Card> incoming = new ArrayList<>();
        for (GameEntity def : combat.getDefendersControlledBy(defender)) {
            incoming.addAll(combat.getAttackersOf(def));
        }
        if (incoming.isEmpty()) {
            return;
        }
        List<Card> eligibleBlockers = new ArrayList<>();
        for (Card c : defender.getCreaturesInPlay()) {
            if (CombatUtil.canBlockAtLeastOne(c, incoming)) {
                eligibleBlockers.add(c);
            }
        }
        if (eligibleBlockers.isEmpty()) {
            autoPasses++;
            return;
        }

        try {
            // One group per creature that can block: not blocking, or each attacker it can block.
            JsonArray groups = new JsonArray();
            JsonArray opts = new JsonArray();
            List<Card> optBlocker = new ArrayList<>();
            List<Card> optAttacker = new ArrayList<>();
            for (Card b : eligibleBlockers) {
                int g = groups.size();
                JsonObject grp = new JsonObject();
                grp.addProperty("group", g);
                grp.addProperty("label", creatureLabel(b));
                grp.addProperty("id", b.getId());
                groups.add(grp);
                option(opts, "Don't block").addProperty("group", g);
                optBlocker.add(b);
                optAttacker.add(null);
                for (Card a : incoming) {
                    if (!CombatUtil.canBlock(a, b, combat)) {
                        continue;
                    }
                    GameEntity target = combat.getDefenderByAttacker(a);
                    String at = target == null ? "" : target.equals(defender) ? " (attacking you)" : " (attacking " + target.getName() + ")";
                    JsonObject o = option(opts, "Block " + a.getController().getName() + "'s " + creatureLabel(a) + at);
                    o.addProperty("group", g);
                    o.addProperty("attacker_id", a.getId());
                    int need = CombatUtil.getMinNumBlockersForAttacker(a, defender);
                    if (need > 1) {
                        o.addProperty("blockers_needed", need);
                    }
                    optBlocker.add(b);
                    optAttacker.add(a);
                }
            }
            SearchPlayerController.CombatFacts combatFacts = null;
            if (precomputed != null) {
                combatFacts = SearchPlayerController.projectBlockFacts(precomputed, optBlocker, optAttacker);
            } else if (advisor != null) {
                try {
                    combatFacts = advisor.blockFacts(defender, combat, optBlocker, optAttacker);
                } catch (RuntimeException e) {
                    System.err.println("[fcsim-bridge] block facts: " + e);
                    advisor.stats.skip("facts: " + e.getClass().getSimpleName());
                }
            }
            if (combatFacts != null) {
                addFacts(opts, combatFacts.optionFacts);
            }
            JsonObject f = frame("", "Declare blockers: one choice for each creature that can block",
                    combatFacts != null ? combatFacts.summary : null, opts,
                    groups.size(), groups.size());
            f.add("groups", groups);
            if (combatFacts != null && combatFacts.planFacts != null && combatFacts.planFacts.size() > 0) {
                f.add("sim_plans", combatFacts.planFacts);
            }

            List<Integer> picked = choose("declare_blockers", f);
            if (picked == null) {
                if (fallbackToAi) {
                    super.declareBlockers(defender, combat);
                }
                return;
            }
            for (int i : picked) {
                if (optAttacker.get(i) != null) {
                    combat.addBlocker(optAttacker.get(i), optBlocker.get(i));
                }
            }
            // A block one creature cannot make alone (menace, "can't be blocked except by three or more") is dropped: it
            // is the one rule across creatures that a creature-by-creature choice cannot see.
            String err = CombatUtil.validateBlocks(combat, defender);
            if (err != null) {
                for (Card a : incoming) {
                    CardCollection blockers = combat.getBlockers(a);
                    if (!blockers.isEmpty() && !CombatUtil.canAttackerBeBlockedWithAmount(a, blockers.size(), combat)) {
                        System.err.println("[fcsim-bridge] declare_blockers: too few blockers for " + a + ", dropped " + blockers);
                        dropped("block on " + a.getName() + ": too few blockers");
                        for (Card blk : blockers) {
                            combat.removeBlockAssignment(a, blk);
                        }
                    }
                }
                err = CombatUtil.validateBlocks(combat, defender);
            }
            if (err != null) {
                for (Card b : eligibleBlockers) {
                    combat.undoBlockingAssignment(b);
                }
                fallback("bridge: declare_blockers: " + err);
                if (fallbackToAi) {
                    super.declareBlockers(defender, combat);
                }
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] declareBlockers fallback: " + e);
            fallback("bridge: declareBlockers: " + e);
            if (fallbackToAi) {
                super.declareBlockers(defender, combat);
            }
        }
    }

    // ---- Targeting, Modes, Tutors, and Optional Triggers ----------------------------

    @Override
    public boolean playSaFromPlayEffect(SpellAbility sa) {
        if (bypassLlm() || sa == null) {
            return super.playSaFromPlayEffect(sa);
        }
        try {
            sa.setActivatingPlayer(player);
            // Note: do NOT call sa.canPlay() here — during PlayEffect resolution nobody has priority,
            // so Forge already validated legality before calling playSaFromPlayEffect.
            // Modal (Charm) spells (e.g. Savage Beating, Will of the Jeskai, Flame of Anor) MUST choose modes
            // before ComputerUtil.playStack(), otherwise they resolve with zero chosen modes as a no-op!
            for (SpellAbility cur = sa; cur != null; cur = cur.getSubAbility()) {
                cur.setActivatingPlayer(player);
                if (cur.getApi() == ApiType.Charm) {
                    if (!CharmEffect.makeChoices(cur)) {
                        dropped("no modes chosen: " + sa.getHostCard().getName());
                        return false;
                    }
                }
            }
            chooseXValueIfNeeded(sa);
            if (!populateStepTargets(sa, null)) {
                dropped("no legal targets: " + sa.getHostCard().getName());
                return false;
            }
            boolean canPay = ComputerUtilCost.canPayCost(sa, player, false);
            if (!canPay) {
                dropped("cost unpayable: " + sa.getHostCard().getName());
                return false;
            }
            boolean ok = ComputerUtil.playStack(sa, player, game);
            if (!ok) {
                System.err.println("[fcsim-bridge] playSaFromPlayEffect: playStack=false for " + sa.getHostCard() + " targets=" + sa.getTargets() + " restrictions=" + sa.checkRestrictions(player));
            }
            return ok;
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] playSaFromPlayEffect fallback: " + e);
            fallback("bridge: playSaFromPlayEffect: " + e);
            return super.playSaFromPlayEffect(sa);
        }
    }

    @Override
    public boolean chooseTargetsFor(SpellAbility sa) {
        if (bypassLlm() || sa == null || !sa.usesTargeting()) {
            return super.chooseTargetsFor(sa);
        }
        // Divided-as-you-choose effects (e.g. Ral, Leyline Prodigy -2, Forked Bolt) require Forge's
        // divided damage allocation map alongside targets; delegate to AI to prevent null getDividedValue NPE.
        if (sa.isDividedAsYouChoose()) {
            return super.chooseTargetsFor(sa);
        }
        try {
            TargetRestrictions tgt = sa.getTargetRestrictions();
            if (tgt == null) return super.chooseTargetsFor(sa);
            int min = tgt.getMinTargets(sa.getHostCard(), sa);
            int max = tgt.getMaxTargets(sa.getHostCard(), sa);
            boolean stackTarget = onlyStackTargets(tgt);
            if (stackTarget) {
                List<SpellAbilityStackInstance> stackCands = getLegalStackTargets(sa);
                if (stackCands.size() < min) {
                    return false;
                }
                if (stackCands.size() <= 1 && min == stackCands.size()) {
                    sa.resetTargets();
                    for (SpellAbilityStackInstance si : stackCands) {
                        sa.getTargets().add(si.getSpellAbility());
                    }
                    return true;
                }
                JsonArray opts = new JsonArray();
                for (SpellAbilityStackInstance si : stackCands) {
                    stackOption(opts, si);
                }
                List<Integer> picked = choose("choose_targets", targetFrame(sa, null, opts, min, max));
                if (picked != null) {
                    sa.resetTargets();
                    for (int idx : picked) {
                        sa.getTargets().add(stackCands.get(idx).getSpellAbility());
                    }
                    return true;
                }
                return super.chooseTargetsFor(sa);
            }
            List<GameEntity> cands = tgt.getAllCandidates(sa, false);
            if (cands == null || cands.size() < min) {
                return false;
            }
            if (cands.size() <= 1 && min == cands.size()) {
                sa.resetTargets();
                for (GameEntity ge : cands) sa.getTargets().add(ge);
                return true;
            }
            if (cands.size() > 35) {
                // In 4-player Commander, "target permanent" spells easily exceed 35 candidates because of basic lands.
                // Keep all nonland permanents and players (plus nonbasic lands if room) so the LLM still chooses!
                List<GameEntity> filtered = new ArrayList<>();
                for (GameEntity ge : cands) {
                    if (!(ge instanceof Card c) || !c.isLand()) {
                        filtered.add(ge);
                    }
                }
                if (filtered.size() >= min) {
                    cands = filtered.size() > 35 ? filtered.subList(0, 35) : filtered;
                } else {
                    cands = cands.subList(0, 35);
                }
            }
            JsonArray opts = new JsonArray();
            for (GameEntity ge : cands) {
                entityOption(opts, ge);
            }
            List<Integer> picked = choose("choose_targets", targetFrame(sa, null, opts, min, max));
            if (picked != null) {
                sa.resetTargets();
                for (int idx : picked) {
                    sa.getTargets().add(cands.get(idx));
                }
                return true;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseTargetsFor fallback: " + e);
            fallback("bridge: chooseTargetsFor: " + e);
        }
        return super.chooseTargetsFor(sa);
    }

    private static JsonObject targetFrame(SpellAbility sa, String prefix, JsonArray opts, int min, int max) {
        String desc = StateSerializer.clip(sa.getDescription(), 260);
        return frame(sourceName(sa), prefix != null ? prefix : "Choose targets", desc, opts, min, max);
    }

    @Override
    public List<AbilitySub> chooseModeForAbility(SpellAbility sa, List<AbilitySub> possible, int min, int num, boolean allowRepeat) {
        if (bypassLlm() || possible == null || possible.isEmpty() || (possible.size() <= min && !allowRepeat)) {
            return super.chooseModeForAbility(sa, possible, min, num, allowRepeat);
        }
        try {
            JsonArray opts = new JsonArray();
            for (AbilitySub mode : possible) {
                option(opts, StateSerializer.clip(mode.getDescription(), 240));
            }
            JsonObject f = frame(sourceName(sa), "Choose modes", null, opts, min, num);
            f.addProperty("repeats", allowRepeat);
            List<Integer> picked = choose("choose_modes", f);
            if (picked != null) {
                List<AbilitySub> chosen = new ArrayList<>();
                for (int idx : picked) {
                    chosen.add(possible.get(idx));
                }
                return chosen;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseModeForAbility fallback: " + e);
            fallback("bridge: chooseModeForAbility: " + e);
        }
        return super.chooseModeForAbility(sa, possible, min, num, allowRepeat);
    }

    @Override
    public CardCollectionView chooseCardsForEffect(CardCollectionView sourceList, SpellAbility sa, String title,
                                                   int min, int max, boolean isOptional, Map<String, Object> params) {
        if (bypassLlm() || sourceList == null || sourceList.isEmpty() || (sourceList.size() <= min && !isOptional)) {
            return super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
        }
        try {
            // Deduplicate by card name when choosing from a large pool (e.g. library tutor / fetchland)
            List<Card> uniqueList = new ArrayList<>();
            if (sourceList.size() > 25) {
                Set<String> seenNames = new HashSet<>();
                for (Card c : sourceList) {
                    if (seenNames.add(c.getName())) {
                        uniqueList.add(c);
                    }
                }
            } else {
                for (Card c : sourceList) uniqueList.add(c);
            }
            if (uniqueList.size() <= 1 && !isOptional && min <= 1) {
                return super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
            }
            if (uniqueList.size() > 120) {
                return super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
            }
            JsonArray opts = new JsonArray();
            for (Card c : uniqueList) {
                cardOption(opts, c, uniqueList.size() <= 15);
            }
            String t = title != null && !title.isEmpty() ? title : "Choose cards";
            List<Integer> picked = choose("choose_cards", frame(sourceName(sa), t, null, opts, isOptional ? 0 : min, max));
            if (picked != null) {
                CardCollection chosen = new CardCollection();
                for (int idx : picked) {
                    chosen.add(uniqueList.get(idx));
                }
                return chosen;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseCardsForEffect fallback: " + e);
            fallback("bridge: chooseCardsForEffect: " + e);
        }
        return super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
    }

    @Override
    public <T extends GameEntity> T chooseSingleEntityForEffect(FCollectionView<T> optionList, DelayedReveal delayedReveal,
                                                                SpellAbility sa, String title, boolean isOptional,
                                                                Player targetedPlayer, Map<String, Object> params) {
        return chooseSingleEntityForEffectWithFacts(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params, null, true);
    }

    <T extends GameEntity> T chooseSingleEntityForEffectWithFacts(FCollectionView<T> optionList, DelayedReveal delayedReveal,
                                                                  SpellAbility sa, String title, boolean isOptional,
                                                                  Player targetedPlayer, Map<String, Object> params,
                                                                  SearchPlayerController.SearchOutcome precomputed,
                                                                  boolean fallbackToAi) {
        if (bypassLlm() || optionList == null || optionList.isEmpty()) {
            return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
        }
        if (optionList.size() == 1 && !isOptional) {
            // Never delegate single-card PlayEffect choices (e.g. Mizzix's Mastery -> Surge to Victory)
            // to PlayAi.chooseSingleCard, which can silently return null when ChangeZoneAi vetoes own-GY exile!
            if (hasPlayApi(sa)) {
                return optionList.iterator().next();
            }
            return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
        }
        if (!"full".equals(scope) && optionList.size() > 60) {
            return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
        }
        try {
            SpellAbility play = playEffect(sa);
            List<T> list = new ArrayList<>();
            for (T item : optionList) {
                // A "you may cast" effect offers only cards it can cast now: one without a legal target is left out.
                if (play == null || !(item instanceof Card c) || hasCastableSpell(c)) {
                    list.add(item);
                }
            }
            if (list.isEmpty()) {
                if (isOptional) {
                    return null;
                }
                for (T item : optionList) list.add(item);
            }
            if (list.size() == 1 && !isOptional && play != null) {
                return list.get(0);
            }
            JsonArray opts = new JsonArray();
            for (T item : list) {
                if (play != null && item instanceof Card c) {
                    playOffer(opts, c, play, params);
                } else {
                    entityOption(opts, item);
                }
            }
            if (isOptional) {
                option(opts, play != null ? "Decline: cast nothing" : "Choose none").addProperty("decline", true);
            }
            if (play != null && list.stream().allMatch(item -> item instanceof Card)) {
                List<Card> cards = new ArrayList<>();
                list.forEach(item -> cards.add((Card) item));
                JsonObject[] offerFacts = precomputed != null
                        ? SearchPlayerController.projectOfferFacts(precomputed, cards, isOptional)
                        : facts(() -> advisor.offerFacts(cards, isOptional, sa));
                addFacts(opts, offerFacts);
            }
            String t = title != null && !title.isEmpty() ? title : "Choose one";
            List<Integer> picked = choose("choose_entity", frame(sourceName(sa), t, null, opts, 1, 1));
            if (picked != null) {
                int idx = picked.get(0);
                return idx < list.size() ? list.get(idx) : null;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseSingleEntityForEffect fallback: " + e);
            fallback("bridge: chooseSingleEntityForEffect: " + e);
        }
        return fallbackToAi
                ? super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params)
                : null;
    }

    @Override
    public SpellAbility getAbilityToPlay(Card hostCard, List<SpellAbility> abilities, ITriggerEvent triggerEvent) {
        if (bypassLlm() || abilities == null || abilities.isEmpty()) {
            return super.getAbilityToPlay(hostCard, abilities, triggerEvent);
        }
        if (abilities.size() == 1) {
            return abilities.get(0);
        }
        // Multiple playable faces/abilities on a chosen PlayEffect card (e.g. split card / adventure): pick first playable spell or ask LLM
        for (SpellAbility sa : abilities) {
            if (sa.isSpell()) {
                return sa;
            }
        }
        return abilities.get(0);
    }

    /** Whether some spell of the card has the targets it needs right now (a spell without targets always does). */
    private boolean hasCastableSpell(Card card) {
        for (SpellAbility sp : card.getSpells()) {
            sp.setActivatingPlayer(player);
            if (!sp.usesTargeting()) return true;
            TargetRestrictions tgt = sp.getTargetRestrictions();
            if (tgt == null) return true;
            int min = tgt.getMinTargets(card, sp);
            if (min == 0) return true;
            int found = onlyStackTargets(tgt) ? getLegalStackTargets(sp).size() : tgt.getAllCandidates(sp, false).size();
            if (found >= min) return true;
        }
        return false;
    }

    static boolean hasPlayApi(SpellAbility sa) {
        return playEffect(sa) != null;
    }

    private static boolean isStrategicConfirm(SpellAbility sa, String message) {
        String src = sa != null && sa.getHostCard() != null ? sa.getHostCard().getName().toLowerCase() : "";
        String msg = message != null ? message.toLowerCase() : "";
        if (src.contains("lim-d") || src.contains("ponder") || src.contains("ashling")
                || src.contains("raff") || src.contains("baral") || src.contains("sakashima")
                || src.contains("necropotence") || src.contains("ad nauseam") || src.contains("bolas's citadel")
                || src.contains("sylvan library") || src.contains("chrome mox")) {
            return true;
        }
        return msg.contains("pay ") || msg.contains("discard") || msg.contains("sacrifice")
                || msg.contains("exile") || msg.contains("shuffle") || msg.contains("transform")
                || msg.contains("tap ") || msg.contains("copy ") || msg.contains("life");
    }

    @Override
    public boolean confirmAction(SpellAbility sa, PlayerActionConfirmMode mode, String message,
                                 List<String> options, Card cardToShow, Map<String, Object> params) {
        return confirmActionWithFacts(sa, mode, message, options, cardToShow, params, null, true);
    }

    boolean confirmActionWithFacts(SpellAbility sa, PlayerActionConfirmMode mode, String message,
                                   List<String> options, Card cardToShow, Map<String, Object> params,
                                   SearchPlayerController.SearchOutcome precomputed, boolean fallbackToAi) {
        if (bypassLlm() || activeLoop != null) {
            return super.confirmAction(sa, mode, message, options, cardToShow, params);
        }
        // A "you may cast" effect (Gandalf, Party Guest; Gale; Surge to Victory's copies) asks this only when one card fits,
        // and then nobody has chosen it: chooseSingleEntityForEffect handed over the lone card without asking. So ask the
        // pilot, unless the card has no legal target and could not be cast anyway. Until 2026-12-13 this said yes for the
        // pilot, so a lone fitting card was cast even when the pilot meant to keep it.
        boolean playPrompt = hasPlayApi(sa);
        if (playPrompt && cardToShow != null && !hasCastableSpell(cardToShow)) {
            return false;
        }
        if (!playPrompt && !"full".equals(scope) && !isStrategicConfirm(sa, message)) {
            return super.confirmAction(sa, mode, message, options, cardToShow, params);
        }
        try {
            String msg = message != null ? StateSerializer.clip(message, 260) : "";
            if (msg.isEmpty() && sa != null && sa.getHostCard() != null) {
                msg = StateSerializer.clip(sa.getHostCard().getOracleText(), 260);
            }
            if (playPrompt && cardToShow != null) {
                JsonArray opts = new JsonArray();
                playOffer(opts, cardToShow, playEffect(sa), params);
                option(opts, "Decline: cast nothing").addProperty("decline", true);
                JsonObject[] offerFacts = precomputed != null
                        ? SearchPlayerController.projectOfferFacts(precomputed, List.of(cardToShow), true)
                        : facts(() -> advisor.offerFacts(List.of(cardToShow), true, sa));
                addFacts(opts, offerFacts);
                List<Integer> picked = choose("confirm", frame(sourceName(sa), "Cast the card this effect offers, or decline", null, opts, 1, 1));
                if (picked != null) {
                    return picked.get(0) == 0;
                }
            } else {
                boolean forgeLabels = options != null && options.size() == 2;
                Boolean yes = chooseYesNo(sourceName(sa), "Yes or no", msg,
                        forgeLabels ? options.get(0) : "Yes", forgeLabels ? options.get(1) : "No");
                if (yes != null) {
                    return yes;
                }
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] confirmAction fallback: " + e);
            fallback("bridge: confirmAction: " + e);
        }
        return fallbackToAi && super.confirmAction(sa, mode, message, options, cardToShow, params);
    }

    @Override
    public boolean confirmTrigger(WrappedAbility wrapper) {
        return confirmTriggerWithFacts(wrapper, null, true);
    }

    boolean confirmTriggerWithFacts(WrappedAbility wrapper, SearchPlayerController.SearchOutcome precomputed, boolean fallbackToAi) {
        if (bypassLlm() || wrapper == null || activeLoop != null) {
            return super.confirmTrigger(wrapper);
        }
        // Always accept optional Play triggers (e.g. Gandalf, Party Guest, Suspend, Cascade/Discover)
        // so the LLM gets to choose (or decline) the spell in chooseSingleEntityForEffect instead of
        // letting Forge AI silently veto the trigger.
        if (hasPlayApi(wrapper)) {
            return true;
        }
        if (!"full".equals(scope) && !isStrategicConfirm(wrapper, wrapper.getDescription())) {
            return super.confirmTrigger(wrapper);
        }
        try {
            String msg = StateSerializer.clip(wrapper.getDescription(), 260);
            if (msg.isEmpty() && wrapper.getHostCard() != null) {
                msg = StateSerializer.clip(wrapper.getHostCard().getOracleText(), 260);
            }
            JsonObject[] trigFacts = precomputed != null
                    ? SearchPlayerController.projectTriggerFacts(precomputed)
                    : facts(() -> advisor.triggerFacts(wrapper));
            Boolean yes = chooseYesNo(sourceName(wrapper), "Use this optional triggered ability", msg,
                    "Yes: put it on the stack", "No: skip it", trigFacts);
            if (yes != null) {
                return yes;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] confirmTrigger fallback: " + e);
            fallback("bridge: confirmTrigger: " + e);
        }
        return fallbackToAi && super.confirmTrigger(wrapper);
    }

    @Override
    public List<SpellAbility> orderSimultaneousSa(List<SpellAbility> activePlayerSAs) {
        List<SpellAbility> ordered = super.orderSimultaneousSa(activePlayerSAs);
        if (ordered == null || ordered.size() < 2) {
            return ordered;
        }
        // LIFO stack: index 0 is pushed FIRST (bottom = resolves LAST), last index is pushed LAST (top = resolves FIRST).
        boolean isMyTurn = game.getPhaseHandler().isPlayerTurn(player);
        List<SpellAbility> copy = new ArrayList<>(ordered);
        copy.sort((a, b) -> Integer.compare(simultaneousTriggerPriority(a, isMyTurn), simultaneousTriggerPriority(b, isMyTurn)));
        return copy;
    }

    private static int simultaneousTriggerPriority(SpellAbility sa, boolean isMyTurn) {
        String name = sa != null && sa.getHostCard() != null ? sa.getHostCard().getName() : "";
        String desc = sa != null && sa.getDescription() != null ? sa.getDescription().toLowerCase() : "";
        if (isMyTurn) {
            // Your upkeep: Pact/upkeep payments & Ring life loss go on BOTTOM (resolve LAST),
            // Sands of Time resolves BEFORE them to untap lands/rocks, and Thran Turbine & Tangle Wire
            // resolve BEFORE Sands (Turbine gives {C}{C} for first copy; Wire taps before Sands untaps!).
            if (name.contains("Pact") || desc.contains("you lose the game")) {
                return 10;
            }
            if ("The One Ring".equals(name) || "Mystic Remora".equals(name) || "Mana Vault".equals(name)) {
                return 20;
            }
            if ("Sands of Time".equals(name)) {
                return 70;
            }
            if ("Tangle Wire".equals(name)) {
                return 80;
            }
            if ("Thran Turbine".equals(name)) {
                return 90;
            }
            return 50;
        } else {
            // Opponent's upkeep: Sands of Time resolves FIRST (untaps their board), THEN Tangle Wire taps 4!
            if ("Tangle Wire".equals(name)) {
                return 20;
            }
            if ("Sands of Time".equals(name)) {
                return 80;
            }
            return 50;
        }
    }

    // ---- X-Cost Selection, Library Tutors, Discards, Sacrifices, Types --------------

    /** What a spell or ability does, in Forge's words: its description, or its card's text. */
    private static String spellText(SpellAbility sa) {
        if (sa == null) {
            return "";
        }
        String d = StateSerializer.clip(sa.getDescription(), 260);
        return d.isEmpty() && sa.getHostCard() != null ? StateSerializer.clip(sa.getHostCard().getOracleText(), 280) : d;
    }

    private void chooseXValueIfNeeded(SpellAbility sa) {
        if (bypassLlm() || sa == null || sa.getPayCosts() == null) {
            return;
        }
        if (!sa.getPayCosts().hasXInAnyCostPart() || sa.getXManaCostPaid() != null) {
            return;
        }
        try {
            sa.setActivatingPlayer(player);
            Card host = sa.getHostCard();
            int minX = 0;
            int maxX = -1;
            CostPartMana cpm = sa.getPayCosts().getCostMana();
            if (cpm != null && cpm.getAmountOfX() > 0) {
                minX = Math.max(0, cpm.getXMin());
                int leftover = ComputerUtilMana.determineLeftoverMana(sa, player, false);
                // Add non-mana untapped artifacts/creatures for Improvise/Convoke (e.g. Whir of Invention)
                if (host != null && host.hasKeyword("Improvise")) {
                    for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
                        if (!c.isTapped() && c.isArtifact() && !c.isLand() && ComputerUtilMana.getAIPlayableMana(c).isEmpty()) {
                            leftover++;
                        }
                    }
                }
                if (host != null && host.hasKeyword("Convoke")) {
                    for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
                        if (!c.isTapped() && c.isCreature() && ComputerUtilMana.getAIPlayableMana(c).isEmpty()) {
                            leftover++;
                        }
                    }
                }
                maxX = Math.max(minX, leftover / cpm.getAmountOfX());
            } else {
                Integer nonManaMax = sa.getPayCosts().getMaxForNonManaX(sa, player, false);
                if (nonManaMax != null) {
                    maxX = nonManaMax;
                    if (sa.getPayCosts().hasSpecificCostType(CostPayLife.class)) {
                        maxX = Math.min(maxX, Math.max(0, player.getLife() - 1));
                    }
                }
            }
            if (maxX < minX) {
                return;
            }
            if (maxX == minX || activeLoop != null) {
                sa.setXManaCostPaid(maxX);
                return;
            }
            Integer val = chooseNumberIn(host != null ? host.getName() : "", "Choose X", spellText(sa), minX, maxX);
            sa.setXManaCostPaid(val != null ? val : maxX);
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseXValueIfNeeded fallback: " + e);
            fallback("bridge: chooseXValueIfNeeded: " + e);
        }
    }

    @Override
    public Integer announceRequirements(SpellAbility ability, int min, int max, String announce) {
        if (bypassLlm() || activeLoop != null || max <= min) {
            return super.announceRequirements(ability, min, max, announce);
        }
        try {
            String what = announce != null && !announce.isEmpty() ? announce : "X";
            Integer val = chooseNumberIn(sourceName(ability), "Choose " + what, spellText(ability), min, max);
            if (val != null) {
                return val;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] announceRequirements fallback: " + e);
            fallback("bridge: announceRequirements: " + e);
        }
        return super.announceRequirements(ability, min, max, announce);
    }

    private static boolean isPureBasicLandFetch(List<ZoneType> origin, CardCollection fetchList) {
        if (origin == null || !origin.contains(ZoneType.Library) || fetchList == null || fetchList.isEmpty()) {
            return false;
        }
        for (Card c : fetchList) {
            if (!c.isLand()) {
                return false;
            }
            boolean hasBasicType = c.isBasicLand()
                    || c.getType().hasSubtype("Plains")
                    || c.getType().hasSubtype("Island")
                    || c.getType().hasSubtype("Swamp")
                    || c.getType().hasSubtype("Mountain")
                    || c.getType().hasSubtype("Forest");
            if (!hasBasicType) {
                return false;
            }
        }
        return true;
    }

    private List<Card> askLlmChooseCardsFromList(List<Card> sourceList, SpellAbility sa, String title,
                                                 int min, int max, boolean isOptional, boolean sortAlphabetically) {
        if (sourceList == null || sourceList.isEmpty()) {
            return null;
        }
        List<Card> uniqueList = new ArrayList<>();
        if (sourceList.size() > 25 || sortAlphabetically) {
            Set<String> seenNames = new HashSet<>();
            for (Card c : sourceList) {
                if (seenNames.add(c.getName())) {
                    uniqueList.add(c);
                }
            }
        } else {
            uniqueList.addAll(sourceList);
        }
        if (sortAlphabetically) {
            uniqueList.sort(Comparator.comparing(Card::getName));
        }
        if (uniqueList.size() > 120) {
            return null;
        }
        JsonArray opts = new JsonArray();
        for (Card c : uniqueList) {
            cardOption(opts, c, uniqueList.size() <= 15);
        }
        String t = title != null && !title.isEmpty() ? title : "Choose cards";
        List<Integer> picked = choose("choose_cards", frame(sourceName(sa), t, null, opts, isOptional ? 0 : min, max));
        if (picked == null) {
            return null;
        }
        List<Card> chosen = new ArrayList<>();
        for (int idx : picked) {
            chosen.add(uniqueList.get(idx));
        }
        return chosen;
    }

    @Override
    public Card chooseSingleCardForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                              CardCollection fetchList, DelayedReveal delayedReveal,
                                              String selectPrompt, boolean isOptional, Player decider) {
        if (bypassLlm() || activeLoop != null || fetchList == null || fetchList.isEmpty()
                || (fetchList.size() == 1 && !isOptional)
                || isPureBasicLandFetch(origin, fetchList)) {
            return super.chooseSingleCardForZoneChange(destination, origin, sa, fetchList, delayedReveal, selectPrompt, isOptional, decider);
        }
        if (delayedReveal != null) {
            reveal(delayedReveal);
        }
        try {
            boolean fromLib = origin != null && origin.contains(ZoneType.Library);
            String title = (selectPrompt != null && !selectPrompt.isEmpty())
                    ? selectPrompt
                    : ("Choose a card to move to " + (destination != null ? destination.name() : "zone"));
            List<Card> chosen = askLlmChooseCardsFromList(fetchList, sa, title, isOptional ? 0 : 1, 1, isOptional, fromLib);
            if (chosen != null) {
                if (chosen.isEmpty() && isOptional) {
                    return null;
                }
                if (!chosen.isEmpty()) {
                    return chosen.get(0);
                }
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseSingleCardForZoneChange fallback: " + e);
            fallback("bridge: chooseSingleCardForZoneChange: " + e);
        }
        return super.chooseSingleCardForZoneChange(destination, origin, sa, fetchList, delayedReveal, selectPrompt, isOptional, decider);
    }

    @Override
    public List<Card> chooseCardsForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                               CardCollection fetchList, int min, int max, DelayedReveal delayedReveal,
                                               String selectPrompt, Player decider) {
        if (bypassLlm() || activeLoop != null || fetchList == null || fetchList.isEmpty()
                || (fetchList.size() <= min && min > 0)
                || isPureBasicLandFetch(origin, fetchList)) {
            return super.chooseCardsForZoneChange(destination, origin, sa, fetchList, min, max, delayedReveal, selectPrompt, decider);
        }
        if (delayedReveal != null) {
            reveal(delayedReveal);
        }
        try {
            boolean fromLib = origin != null && origin.contains(ZoneType.Library);
            String title = (selectPrompt != null && !selectPrompt.isEmpty())
                    ? selectPrompt
                    : ("Choose " + min + " to " + max + " card(s) to move to " + (destination != null ? destination.name() : "zone"));
            List<Card> chosen = askLlmChooseCardsFromList(fetchList, sa, title, min, max, min == 0, fromLib);
            if (chosen != null && chosen.size() >= min) {
                return chosen;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseCardsForZoneChange fallback: " + e);
            fallback("bridge: chooseCardsForZoneChange: " + e);
        }
        return super.chooseCardsForZoneChange(destination, origin, sa, fetchList, min, max, delayedReveal, selectPrompt, decider);
    }

    @Override
    public <T extends GameEntity> List<T> chooseEntitiesForEffect(FCollectionView<T> optionList, int min, int max,
                                                                  DelayedReveal delayedReveal, SpellAbility sa, String title,
                                                                  Player targetedPlayer, Map<String, Object> params) {
        if (bypassLlm() || activeLoop != null || optionList == null || optionList.isEmpty()
                || (optionList.size() <= min && min > 0) || optionList.size() > 60) {
            return super.chooseEntitiesForEffect(optionList, min, max, delayedReveal, sa, title, targetedPlayer, params);
        }
        try {
            List<T> list = new ArrayList<>();
            for (T item : optionList) list.add(item);
            JsonArray opts = new JsonArray();
            for (T item : list) {
                if (item instanceof Card c) {
                    cardOption(opts, c, list.size() <= 15);
                } else {
                    entityOption(opts, item);
                }
            }
            String t = title != null && !title.isEmpty() ? title : "Choose";
            List<Integer> picked = choose("choose_cards", frame(sourceName(sa), t, null, opts, min, max));
            if (picked != null) {
                List<T> chosen = new ArrayList<>();
                for (int idx : picked) {
                    chosen.add(list.get(idx));
                }
                return chosen;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseEntitiesForEffect fallback: " + e);
            fallback("bridge: chooseEntitiesForEffect: " + e);
        }
        return super.chooseEntitiesForEffect(optionList, min, max, delayedReveal, sa, title, targetedPlayer, params);
    }

    @Override
    public CardCollectionView choosePermanentsToSacrifice(SpellAbility sa, int min, int max,
                                                          CardCollectionView valid, String message) {
        if (bypassLlm() || activeLoop != null || valid == null || valid.isEmpty() || (valid.size() <= min && min > 0)) {
            return super.choosePermanentsToSacrifice(sa, min, max, valid, message);
        }
        try {
            List<Card> list = new ArrayList<>();
            for (Card c : valid) list.add(c);
            String title = (message != null && !message.isEmpty())
                    ? ("Sacrifice " + min + (max > min ? " to " + max : "") + " " + message)
                    : "Choose permanent(s) to sacrifice";
            List<Card> chosen = askLlmChooseCardsFromList(list, sa, title, min, max, min == 0, false);
            if (chosen != null && chosen.size() >= min) {
                return new CardCollection(chosen);
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] choosePermanentsToSacrifice fallback: " + e);
            fallback("bridge: choosePermanentsToSacrifice: " + e);
        }
        return super.choosePermanentsToSacrifice(sa, min, max, valid, message);
    }

    @Override
    public String chooseSomeType(String kindOfType, SpellAbility sa, Collection<String> validTypes, boolean isOptional) {
        if (bypassLlm() || activeLoop != null || validTypes == null || validTypes.size() <= 1) {
            return super.chooseSomeType(kindOfType, sa, validTypes, isOptional);
        }
        try {
            List<String> candidates = new ArrayList<>();
            if (validTypes.size() <= 25) {
                candidates.addAll(validTypes);
            } else {
                // Narrow 250+ creature types to types present on our battlefield, command zone, or hand
                Set<String> relevant = new LinkedHashSet<>();
                for (ZoneType z : new ZoneType[]{ZoneType.Battlefield, ZoneType.Command, ZoneType.Hand}) {
                    for (Card c : player.getCardsIn(z)) {
                        for (String sub : c.getType().getSubtypes()) {
                            if (validTypes.contains(sub)) {
                                relevant.add(sub);
                            }
                        }
                    }
                }
                if (relevant.size() <= 1) {
                    return super.chooseSomeType(kindOfType, sa, validTypes, isOptional);
                }
                candidates.addAll(relevant);
            }
            Integer idx = chooseLabel(sourceName(sa), "Choose a " + (kindOfType != null ? kindOfType : "type"), candidates, isOptional);
            if (idx != null) {
                return idx >= 0 ? candidates.get(idx) : null;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseSomeType fallback: " + e);
            fallback("bridge: chooseSomeType: " + e);
        }
        return super.chooseSomeType(kindOfType, sa, validTypes, isOptional);
    }

    @Override
    public CardCollectionView chooseCardsToDiscardToMaximumHandSize(int numDiscard) {
        CardCollection hand = new CardCollection(player.getCardsIn(ZoneType.Hand));
        if (bypassLlm() || activeLoop != null || numDiscard <= 0 || hand.size() <= numDiscard) {
            return super.chooseCardsToDiscardToMaximumHandSize(numDiscard);
        }
        try {
            List<Card> chosen = askLlmChooseCardsFromList(
                    hand, null, "Cleanup: discard " + numDiscard + " card(s) to maximum hand size",
                    numDiscard, numDiscard, false, false
            );
            if (chosen != null && chosen.size() == numDiscard) {
                return new CardCollection(chosen);
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseCardsToDiscardToMaximumHandSize fallback: " + e);
            fallback("bridge: chooseCardsToDiscardToMaximumHandSize: " + e);
        }
        return super.chooseCardsToDiscardToMaximumHandSize(numDiscard);
    }

    @Override
    public CardCollection chooseCardsToDiscardFrom(Player p, SpellAbility sa, CardCollection validCards,
                                                   int min, int max, DelayedReveal delayedReveal) {
        if (activeLoop != null && player.equals(p) && validCards != null && !validCards.isEmpty() && min > 0) {
            // During a loot loop (e.g. Vohar + Sands of Time), never discard finishers or free protection!
            List<Card> ranked = new ArrayList<>(validCards);
            ranked.sort((a, b) -> Integer.compare(loopDiscardScore(b), loopDiscardScore(a)));
            CardCollection out = new CardCollection();
            for (int i = 0; i < Math.min(min, ranked.size()); i++) {
                out.add(ranked.get(i));
            }
            return out;
        }
        if (!bypassLlm() && player.equals(p) && validCards != null && !validCards.isEmpty()
                && (validCards.size() > min || min < max)) {
            try {
                String title = "Choose " + min + (max > min ? " to " + max : "") + " card(s) to discard";
                List<Card> chosen = askLlmChooseCardsFromList(validCards, sa, title, min, max, min == 0, false);
                if (chosen != null && chosen.size() >= min) {
                    return new CardCollection(chosen);
                }
            } catch (Exception e) {
                System.err.println("[fcsim-bridge] chooseCardsToDiscardFrom fallback: " + e);
                fallback("bridge: chooseCardsToDiscardFrom: " + e);
            }
        }
        return super.chooseCardsToDiscardFrom(p, sa, validCards, min, max, delayedReveal);
    }

    private static int loopDiscardScore(Card c) {
        String name = c.getName();
        // Highest score = discard first; negative score = protect at all costs
        if ("Blue Sun's Zenith".equals(name) || "Walking Ballista".equals(name)
                || "Urza, Lord High Artificer".equals(name) || "Tezzeret's Simulacrum".equals(name)
                || "Thassa's Oracle".equals(name)) {
            return -100;
        }
        if ("Force of Will".equals(name) || "Fierce Guardianship".equals(name)
                || "Pact of Negation".equals(name) || "Swan Song".equals(name)
                || "Flusterstorm".equals(name) || "Force of Negation".equals(name)) {
            return -50;
        }
        if ("Sands of Time".equals(name) || "Abstruse Archaic".equals(name)
                || "Strionic Resonator".equals(name) || "Lithoform Engine".equals(name)
                || "Gogo, Master of Mimicry".equals(name)) {
            return -40;
        }
        if (c.isLand()) {
            return 80;
        }
        // Discarding extra instants/sorceries also drains 1 life each via Vohar!
        if (c.isInstant() || c.isSorcery()) {
            return 60;
        }
        return 40;
    }

    // ---- Additional PlayerControllerAi Overrides (Numbers, Payments, Costs, Retargets, Piles, Votes, Colors) ----

    @Override
    public int chooseNumber(SpellAbility sa, String title, int min, int max) {
        return chooseNumber(sa, title, min, max, null);
    }

    @Override
    public int chooseNumber(SpellAbility sa, String title, int min, int max, Map<String, Object> params) {
        if (bypassLlm() || activeLoop != null || max <= min) {
            return super.chooseNumber(sa, title, min, max, params);
        }
        try {
            String t = title != null && !title.isEmpty() ? title : "Choose a number";
            Integer val = chooseNumberIn(sourceName(sa), t, spellText(sa), min, max);
            if (val != null) {
                return val;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseNumber fallback: " + e);
            fallback("bridge: chooseNumber: " + e);
        }
        return super.chooseNumber(sa, title, min, max, params);
    }

    @Override
    public int chooseNumber(SpellAbility sa, String title, List<Integer> values, Player targetedPlayer) {
        if (bypassLlm() || activeLoop != null || values == null || values.size() <= 1) {
            return super.chooseNumber(sa, title, values, targetedPlayer);
        }
        try {
            JsonArray opts = new JsonArray();
            for (int v : values) {
                option(opts, String.valueOf(v)).addProperty("value", v);
            }
            String t = title != null && !title.isEmpty() ? title : "Choose a number";
            List<Integer> picked = choose("choose_number", frame(sourceName(sa), t, spellText(sa), opts, 1, 1));
            if (picked != null) {
                return values.get(picked.get(0));
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseNumber(list) fallback: " + e);
            fallback("bridge: chooseNumber(list): " + e);
        }
        return super.chooseNumber(sa, title, values, targetedPlayer);
    }

    @Override
    public boolean payCostToPreventEffect(Cost cost, SpellAbility sa, boolean alreadyPaid, FCollectionView<Player> allPayers) {
        if (bypassLlm() || activeLoop != null || cost == null || alreadyPaid) {
            return super.payCostToPreventEffect(cost, sa, alreadyPaid, allPayers);
        }
        try {
            if (!ComputerUtilCost.canPayCost(cost, sa, player, true)) {
                return false;
            }
            Card host = sa != null ? sa.getHostCard() : null;
            String costDesc = cost.toSimpleString();
            String saDesc = sa != null ? StateSerializer.clip(sa.getDescription(), 200) : "";
            if (saDesc.isEmpty() && host != null) {
                saDesc = StateSerializer.clip(host.getOracleText(), 200);
            }
            String msg = "Pay " + (costDesc != null && !costDesc.isEmpty() ? costDesc : cost.toString())
                    + " to prevent effect" + (!saDesc.isEmpty() ? (": " + saDesc) : "");
            String what = costDesc != null && !costDesc.isEmpty() ? costDesc : cost.toString();
            Boolean pay = chooseYesNo(host != null ? host.getName() : "", "Pay to prevent an effect", saDesc, payLabel(what), "Don't pay");
            if (pay != null) {
                if (!pay) {
                    return false;
                }
                CostPayment payment = new CostPayment(cost, sa);
                return payment.payCost(getCostDecisionMaker(player, sa, true, msg));
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] payCostToPreventEffect fallback: " + e);
            fallback("bridge: payCostToPreventEffect: " + e);
        }
        return super.payCostToPreventEffect(cost, sa, alreadyPaid, allPayers);
    }

    @Override
    public boolean confirmPayment(CostPart costPart, String prompt, SpellAbility sa) {
        if (bypassLlm() || activeLoop != null || costPart == null) {
            return super.confirmPayment(costPart, prompt, sa);
        }
        try {
            if (!costPart.canPay(sa, player, false)) {
                return false;
            }
            Card host = sa != null ? sa.getHostCard() : null;
            String what = StateSerializer.clip(costPart.toString(), 200);
            Boolean pay = chooseYesNo(sourceName(sa), "Pay an optional cost", prompt != null ? StateSerializer.clip(prompt, 260) : "",
                    payLabel(what), "Don't pay");
            if (pay != null) {
                return pay;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] confirmPayment fallback: " + e);
            fallback("bridge: confirmPayment: " + e);
        }
        return super.confirmPayment(costPart, prompt, sa);
    }

    @Override
    public CostDecisionMakerBase getCostDecisionMaker(Player p, SpellAbility sa, boolean effect, String prompt) {
        if (bypassLlm() || activeLoop != null || effect || !player.equals(p)) {
            return super.getCostDecisionMaker(p, sa, effect, prompt);
        }
        return new LlmCostDecision(p, sa, effect);
    }

    private final class LlmCostDecision extends AiCostDecision {
        LlmCostDecision(Player p, SpellAbility sa, boolean effect) {
            super(p, sa, effect);
        }

        @Override
        public PaymentDecision visit(CostExile part) {
            try {
                if (!part.payCostFromSource() && part.getFrom() != null
                        && part.getFrom().size() == 1 && part.getFrom().contains(ZoneType.Hand)) {
                    int amt = part.getAbilityAmount(ability);
                    if (amt > 0) {
                        List<Card> valid = CardLists.getValidCardsAsList(
                                player.getCardsIn(ZoneType.Hand), part.getType(), player, ability.getHostCard(), ability
                        );
                        valid.remove(ability.getHostCard());
                        if (valid.size() > amt) {
                            List<Card> chosen = askLlmChooseCardsFromList(
                                    valid, ability, "Exile " + amt + " card(s) from hand to pay cost", amt, amt, false, false
                            );
                            if (chosen != null && chosen.size() == amt) {
                                return PaymentDecision.card(chosen);
                            }
                        }
                    }
                }
            } catch (Exception e) {
                System.err.println("[fcsim-bridge] LlmCostDecision(CostExile) fallback: " + e);
                fallback("bridge: LlmCostDecision(CostExile): " + e);
            }
            return super.visit(part);
        }

        @Override
        public PaymentDecision visit(CostSacrifice part) {
            try {
                if (!part.payCostFromSource()) {
                    int amt = part.getAbilityAmount(ability);
                    if (amt > 0) {
                        List<Card> valid = CardLists.getValidCardsAsList(
                                player.getCardsIn(ZoneType.Battlefield), part.getType(), player, ability.getHostCard(), ability
                        );
                        if (valid.size() > amt) {
                            List<Card> chosen = askLlmChooseCardsFromList(
                                    valid, ability, "Sacrifice " + amt + " permanent(s) to pay cost", amt, amt, false, false
                            );
                            if (chosen != null && chosen.size() == amt) {
                                return PaymentDecision.card(chosen);
                            }
                        }
                    }
                }
            } catch (Exception e) {
                System.err.println("[fcsim-bridge] LlmCostDecision(CostSacrifice) fallback: " + e);
                fallback("bridge: LlmCostDecision(CostSacrifice): " + e);
            }
            return super.visit(part);
        }

        @Override
        public PaymentDecision visit(CostDiscard part) {
            try {
                if (!part.payCostFromSource() && !"Random".equalsIgnoreCase(part.getType())) {
                    int amt = part.getAbilityAmount(ability);
                    if (amt > 0) {
                        List<Card> valid = CardLists.getValidCardsAsList(
                                player.getCardsIn(ZoneType.Hand), part.getType(), player, ability.getHostCard(), ability
                        );
                        valid.remove(ability.getHostCard());
                        if (valid.size() > amt) {
                            List<Card> chosen = askLlmChooseCardsFromList(
                                    valid, ability, "Discard " + amt + " card(s) to pay cost", amt, amt, false, false
                            );
                            if (chosen != null && chosen.size() == amt) {
                                return PaymentDecision.card(chosen);
                            }
                        }
                    }
                }
            } catch (Exception e) {
                System.err.println("[fcsim-bridge] LlmCostDecision(CostDiscard) fallback: " + e);
                fallback("bridge: LlmCostDecision(CostDiscard): " + e);
            }
            return super.visit(part);
        }
    }

    @Override
    public CardCollectionView choosePermanentsToDestroy(SpellAbility sa, int min, int max,
                                                        CardCollectionView valid, String message) {
        if (bypassLlm() || activeLoop != null || valid == null || valid.isEmpty() || (valid.size() <= min && min > 0)) {
            return super.choosePermanentsToDestroy(sa, min, max, valid, message);
        }
        try {
            List<Card> list = new ArrayList<>();
            for (Card c : valid) list.add(c);
            String title = (message != null && !message.isEmpty())
                    ? ("Destroy " + min + (max > min ? " to " + max : "") + " " + message)
                    : "Choose permanent(s) to destroy";
            List<Card> chosen = askLlmChooseCardsFromList(list, sa, title, min, max, min == 0, false);
            if (chosen != null && chosen.size() >= min) {
                return new CardCollection(chosen);
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] choosePermanentsToDestroy fallback: " + e);
            fallback("bridge: choosePermanentsToDestroy: " + e);
        }
        return super.choosePermanentsToDestroy(sa, min, max, valid, message);
    }

    @Override
    public SpellAbility chooseSingleSpellForEffect(List<SpellAbility> spells, SpellAbility sa, String title,
                                                   Map<String, Object> params) {
        if (bypassLlm() || activeLoop != null || spells == null || spells.size() <= 1) {
            return super.chooseSingleSpellForEffect(spells, sa, title, params);
        }
        try {
            List<String> labels = new ArrayList<>();
            for (SpellAbility sp : spells) {
                labels.add((sp.getHostCard() != null ? sp.getHostCard().getName() : "Ability") + ": " + StateSerializer.clip(sp.getDescription(), 180));
            }
            String t = title != null && !title.isEmpty() ? title : "Choose a spell or ability";
            Integer idx = chooseLabel(sourceName(sa), t, labels, false);
            if (idx != null && idx >= 0) {
                return spells.get(idx);
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseSingleSpellForEffect fallback: " + e);
            fallback("bridge: chooseSingleSpellForEffect: " + e);
        }
        return super.chooseSingleSpellForEffect(spells, sa, title, params);
    }

    @Override
    public List<SpellAbility> chooseSpellAbilitiesForEffect(List<SpellAbility> spells, SpellAbility sa, String title,
                                                            int num, Map<String, Object> params) {
        if (bypassLlm() || activeLoop != null || spells == null || spells.size() <= num) {
            return super.chooseSpellAbilitiesForEffect(spells, sa, title, num, params);
        }
        try {
            JsonArray opts = new JsonArray();
            for (SpellAbility sp : spells) {
                option(opts, (sp.getHostCard() != null ? sp.getHostCard().getName() : "Ability") + ": " + StateSerializer.clip(sp.getDescription(), 200));
            }
            int n = Math.min(num, spells.size());
            String t = title != null && !title.isEmpty() ? title : "Choose spells or abilities";
            List<Integer> picked = choose("choose_modes", frame(sourceName(sa), t, null, opts, n, n));
            if (picked != null) {
                List<SpellAbility> chosen = new ArrayList<>();
                for (int idx : picked) {
                    chosen.add(spells.get(idx));
                }
                return chosen;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseSpellAbilitiesForEffect fallback: " + e);
            fallback("bridge: chooseSpellAbilitiesForEffect: " + e);
        }
        return super.chooseSpellAbilitiesForEffect(spells, sa, title, num, params);
    }

    @Override
    public TargetChoices chooseNewTargetsFor(SpellAbility ability, Predicate<GameObject> filter, boolean optional) {
        if (bypassLlm() || activeLoop != null || ability == null || !ability.usesTargeting()
                || ability.isDividedAsYouChoose()) {
            return super.chooseNewTargetsFor(ability, filter, optional);
        }
        try {
            TargetRestrictions tgt = ability.getTargetRestrictions();
            if (tgt == null) return super.chooseNewTargetsFor(ability, filter, optional);
            int min = tgt.getMinTargets(ability.getHostCard(), ability);
            int max = tgt.getMaxTargets(ability.getHostCard(), ability);
            boolean stackTarget = onlyStackTargets(tgt);
            if (stackTarget) {
                List<SpellAbilityStackInstance> stackCands = new ArrayList<>();
                for (SpellAbilityStackInstance si : getLegalStackTargets(ability)) {
                    if (filter == null || filter.test(si.getSpellAbility())) {
                        stackCands.add(si);
                    }
                }
                if (stackCands.size() < min || stackCands.size() <= 1) {
                    return super.chooseNewTargetsFor(ability, filter, optional);
                }
                JsonArray opts = new JsonArray();
                for (SpellAbilityStackInstance si : stackCands) {
                    stackOption(opts, si);
                }
                List<Integer> picked = choose("choose_targets", targetFrame(ability, "Choose new targets", opts, min, max));
                if (picked != null) {
                    TargetChoices tc = new TargetChoices();
                    for (int idx : picked) {
                        tc.add(stackCands.get(idx).getSpellAbility());
                    }
                    return tc;
                }
            } else {
                List<GameEntity> allCands = tgt.getAllCandidates(ability, false);
                List<GameEntity> cands = new ArrayList<>();
                if (allCands != null) {
                    for (GameEntity ge : allCands) {
                        if (filter == null || filter.test(ge)) {
                            cands.add(ge);
                        }
                    }
                }
                if (cands.size() < min || cands.size() <= 1) {
                    return super.chooseNewTargetsFor(ability, filter, optional);
                }
                if (cands.size() > 35) {
                    List<GameEntity> nonlands = new ArrayList<>();
                    for (GameEntity ge : cands) {
                        if (!(ge instanceof Card c) || !c.isLand()) nonlands.add(ge);
                    }
                    cands = nonlands.size() >= min ? nonlands.subList(0, Math.min(35, nonlands.size())) : cands.subList(0, 35);
                }
                JsonArray opts = new JsonArray();
                for (GameEntity ge : cands) {
                    entityOption(opts, ge);
                }
                List<Integer> picked = choose("choose_targets", targetFrame(ability, "Choose new targets", opts, min, max));
                if (picked != null) {
                    TargetChoices tc = new TargetChoices();
                    for (int idx : picked) {
                        tc.add(cands.get(idx));
                    }
                    return tc;
                }
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseNewTargetsFor fallback: " + e);
            fallback("bridge: chooseNewTargetsFor: " + e);
        }
        return super.chooseNewTargetsFor(ability, filter, optional);
    }

    /**
     * A copy of a spell that "may choose new targets" (the copies of Narset's Reversal, Alania, Twincast): the pilot
     * chooses among the legal targets, the copy's current ones marked. Until 2026-12-16 Forge's AI chose them, so a pilot
     * could never aim a copy at another of its own spells, as Alania's copy of Narset's Reversal aimed at the original
     * Reversal, the loop that returns Reversal and an extra-turn spell to hand each turn. A copy whose targets are in more
     * than its first ability, or chosen by another player, stays with the AI.
     */
    @Override
    protected void chooseNewTargetsForCopy(SpellAbility copy) {
        if (bypassLlm() || activeLoop != null || copy == null || !copy.usesTargeting() || copy.isDividedAsYouChoose()
                || copy.hasParam("TargetingPlayer")) {
            super.chooseNewTargetsForCopy(copy);
            return;
        }
        for (SpellAbility s = copy.getSubAbility(); s != null; s = s.getSubAbility()) {
            if (s.usesTargeting()) {
                super.chooseNewTargetsForCopy(copy);
                return;
            }
        }
        try {
            TargetRestrictions tgt = copy.getTargetRestrictions();
            if (tgt != null) {
                int min = tgt.getMinTargets(copy.getHostCard(), copy);
                int max = tgt.getMaxTargets(copy.getHostCard(), copy);
                TargetChoices current = copy.getTargets();
                List<GameObject> cands = new ArrayList<>();
                JsonArray opts = new JsonArray();
                if (onlyStackTargets(tgt)) {
                    for (SpellAbilityStackInstance si : getLegalStackTargets(copy)) {
                        cands.add(si.getSpellAbility());
                        stackOption(opts, si);
                    }
                } else {
                    List<GameEntity> all = tgt.getAllCandidates(copy, false);
                    List<GameEntity> list = all != null ? new ArrayList<>(all) : new ArrayList<>();
                    if (list.size() > 35) {
                        List<GameEntity> nonlands = new ArrayList<>();
                        for (GameEntity ge : list) {
                            if (!(ge instanceof Card c) || !c.isLand() || (current != null && current.contains(ge))) {
                                nonlands.add(ge);
                            }
                        }
                        list = nonlands.size() >= min ? nonlands.subList(0, Math.min(35, nonlands.size())) : list.subList(0, 35);
                    }
                    for (GameEntity ge : list) {
                        cands.add(ge);
                        entityOption(opts, ge);
                    }
                }
                for (int i = 0; i < cands.size(); i++) {
                    if (current != null && current.contains(cands.get(i))) {
                        opts.get(i).getAsJsonObject().addProperty("current_target", true);
                    }
                }
                if (cands.size() >= Math.max(2, min)) {
                    List<Integer> picked = choose("choose_targets",
                            targetFrame(copy, "Choose the copy's targets (it may keep its current ones)", opts, min, max));
                    if (picked != null) {
                        TargetChoices tc = new TargetChoices();
                        for (int idx : picked) {
                            tc.add(cands.get(idx));
                        }
                        copy.setTargets(tc);
                        return;
                    }
                }
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseNewTargetsForCopy fallback: " + e);
            fallback("bridge: chooseNewTargetsForCopy: " + e);
        }
        super.chooseNewTargetsForCopy(copy);
    }

    @Override
    public boolean chooseCardsPile(SpellAbility sa, CardCollectionView pile1, CardCollectionView pile2, String faceUp) {
        if (bypassLlm() || activeLoop != null) {
            return super.chooseCardsPile(sa, pile1, pile2, faceUp);
        }
        try {
            StringBuilder p1 = new StringBuilder();
            for (Card c : pile1) {
                if (p1.length() > 0) p1.append(", ");
                p1.append(c.getName());
            }
            StringBuilder p2 = new StringBuilder();
            for (Card c : pile2) {
                if (p2.length() > 0) p2.append(", ");
                p2.append(c.getName());
            }
            List<String> labels = List.of("Pile 1: " + (p1.length() > 0 ? p1.toString() : "empty"),
                    "Pile 2: " + (p2.length() > 0 ? p2.toString() : "empty"));
            Integer idx = chooseLabel(sourceName(sa), "Choose a pile", labels, false);
            if (idx != null && idx >= 0) {
                return idx == 0;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseCardsPile fallback: " + e);
            fallback("bridge: chooseCardsPile: " + e);
        }
        return super.chooseCardsPile(sa, pile1, pile2, faceUp);
    }

    @Override
    public Object vote(SpellAbility sa, String prompt, List<Object> options, ListMultimap<Object, Player> votes,
                       Player forPlayer, boolean optional) {
        if (bypassLlm() || activeLoop != null || options == null || options.size() <= 1) {
            return super.vote(sa, prompt, options, votes, forPlayer, optional);
        }
        try {
            List<String> labels = new ArrayList<>();
            for (Object o : options) {
                labels.add(String.valueOf(o));
            }
            String t = prompt != null && !prompt.isEmpty() ? StateSerializer.clip(prompt, 200) : "Vote";
            Integer idx = chooseLabel(sourceName(sa), t, labels, optional);
            if (idx != null) {
                return idx >= 0 ? options.get(idx) : null;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] vote fallback: " + e);
            fallback("bridge: vote: " + e);
        }
        return super.vote(sa, prompt, options, votes, forPlayer, optional);
    }

    @Override
    public byte chooseColor(String message, SpellAbility sa, ColorSet colors) {
        if (bypassLlm() || activeLoop != null || colors == null) {
            return super.chooseColor(message, sa, colors);
        }
        List<MagicColor.Color> list = new ArrayList<>();
        for (MagicColor.Color c : colors) list.add(c);
        if (list.size() <= 1) {
            return super.chooseColor(message, sa, colors);
        }
        try {
            List<String> labels = new ArrayList<>();
            for (MagicColor.Color c : list) {
                labels.add(c.getName());
            }
            String t = message != null && !message.isEmpty() ? StateSerializer.clip(message, 200) : "Choose a color";
            Integer idx = chooseLabel(sourceName(sa), t, labels, false);
            if (idx != null && idx >= 0) {
                return list.get(idx).getColorMask();
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseColor fallback: " + e);
            fallback("bridge: chooseColor: " + e);
        }
        return super.chooseColor(message, sa, colors);
    }

    @Override
    public byte chooseColorAllowColorless(String message, Card card, ColorSet colors) {
        if (bypassLlm() || activeLoop != null || colors == null) {
            return super.chooseColorAllowColorless(message, card, colors);
        }
        List<MagicColor.Color> list = new ArrayList<>();
        for (MagicColor.Color c : colors) list.add(c);
        if (list.size() <= 1) {
            return super.chooseColorAllowColorless(message, card, colors);
        }
        try {
            List<String> labels = new ArrayList<>();
            for (MagicColor.Color c : list) {
                labels.add(c.getName());
            }
            String t = message != null && !message.isEmpty() ? StateSerializer.clip(message, 200) : "Choose a color";
            Integer idx = chooseLabel(card != null ? card.getName() : "", t, labels, false);
            if (idx != null && idx >= 0) {
                return list.get(idx).getColorMask();
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseColorAllowColorless fallback: " + e);
            fallback("bridge: chooseColorAllowColorless: " + e);
        }
        return super.chooseColorAllowColorless(message, card, colors);
    }

    @Override
    public String chooseProtectionType(SpellAbility sa, List<String> choices) {
        if (bypassLlm() || activeLoop != null || choices == null || choices.size() <= 1) {
            return super.chooseProtectionType(sa, choices);
        }
        try {
            Integer idx = chooseLabel(sourceName(sa), "Choose protection from", choices, false);
            if (idx != null && idx >= 0) {
                return choices.get(idx);
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseProtectionType fallback: " + e);
            fallback("bridge: chooseProtectionType: " + e);
        }
        return super.chooseProtectionType(sa, choices);
    }
}
