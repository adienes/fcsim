package fcsim.forge;

import forge.game.keyword.Keyword;
import forge.game.mana.ManaConversionMatrix;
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
import forge.card.ICardFace;
import forge.card.MagicColor;
import forge.card.mana.ManaCost;
import forge.card.mana.ManaCostShard;
import forge.game.Game;
import forge.game.GameActionUtil;
import forge.game.GameEntity;
import forge.game.GameEntityCounterTable;
import forge.game.GameObject;
import forge.game.ability.AbilityUtils;
import forge.game.ability.ApiType;
import forge.game.ability.effects.CharmEffect;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.card.CardLists;
import forge.game.card.CardPredicates;
import forge.game.card.CardState;
import forge.game.card.CounterType;
import forge.game.mana.Mana;
import forge.game.mana.ManaCostBeingPaid;
import forge.game.combat.AttackConstraints;
import forge.game.combat.AttackRequirement;
import forge.game.combat.AttackRestriction;
import forge.game.combat.AttackRestrictionType;
import forge.game.combat.Combat;
import forge.game.combat.CombatUtil;
import forge.game.combat.GlobalAttackRestrictions;
import forge.game.cost.Cost;
import forge.game.cost.CostBehold;
import forge.game.cost.CostBeholdExile;
import forge.game.cost.CostCollectEvidence;
import forge.game.cost.CostDecisionMakerBase;
import forge.game.cost.CostDiscard;
import forge.game.cost.CostEnlist;
import forge.game.cost.CostExert;
import forge.game.cost.CostExile;
import forge.game.cost.CostExiledMoveToGrave;
import forge.game.cost.CostForage;
import forge.game.cost.CostGainControl;
import forge.game.cost.CostPart;
import forge.game.cost.CostPartMana;
import forge.game.cost.CostPartWithList;
import forge.game.cost.CostPayLife;
import forge.game.cost.CostPayment;
import forge.game.cost.CostPutCardToLib;
import forge.game.cost.CostPutCounter;
import forge.game.cost.CostRemoveAnyCounter;
import forge.game.cost.CostRemoveCounter;
import forge.game.cost.CostReturn;
import forge.game.cost.CostReveal;
import forge.game.cost.CostSacrifice;
import forge.game.cost.CostTap;
import forge.game.cost.CostTapType;
import forge.game.cost.CostUnattach;
import forge.game.cost.CostUntapType;
import forge.game.cost.PaymentDecision;
import forge.game.keyword.KeywordInterface;
import forge.game.phase.PhaseType;
import forge.game.player.DelayedReveal;
import forge.game.player.Player;
import forge.game.player.PlayerActionConfirmMode;
import forge.game.player.PlayerCollection;
import forge.game.player.PlayerController;
import forge.game.replacement.ReplacementEffect;
import forge.game.spellability.AbilitySub;
import forge.game.spellability.OptionalCost;
import forge.game.spellability.OptionalCostValue;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetChoices;
import forge.game.spellability.TargetRestrictions;
import forge.game.trigger.WrappedAbility;
import forge.game.zone.ZoneType;
import forge.util.ITriggerEvent;
import forge.util.collect.FCollectionView;
import org.apache.commons.lang3.tuple.ImmutablePair;
import org.apache.commons.lang3.tuple.Pair;

import forge.game.staticability.StaticAbilityBlockRestrict;
import forge.game.staticability.StaticAbilityMode;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.TreeMap;
import java.util.function.Predicate;
import java.util.function.Supplier;
import java.util.function.ToIntFunction;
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
    private int stackUsedAtBegin = -1; // the turn in whose beginning of combat this seat saw something on the stack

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
    private boolean passUntilNextMain = false;
    private int passUntilNextMainTurn = -1;
    private PhaseType passUntilTargetMain = null;
    private int passUntilNextMainStackId = -1;
    /** The stack this seat passed "until it has resolved": what was on it, and the kinds of abilities it has seen there. */
    private final Set<Integer> passedStackIds = new HashSet<>();
    private final Set<String> passedStackKinds = new HashSet<>();
    private int actionsTakenThisTurn = 0;
    private int actionsTurnNumber = -1;
    /** After so many plays a turn goes on only as long as it gets somewhere: what positions it has come to since, and how often. */
    private static final int LONG_TURN = 40;
    private static final int MOST_RETURNS = 3;
    private final Map<String, Integer> comeTo = new HashMap<>();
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

    public LlmPlayerController(Game game, Player player, LobbyPlayer lp, BridgeProtocol protocol, int seatIndex) {
        super(game, player, lp);
        this.game = game;
        this.protocol = protocol;
        this.seatIndex = seatIndex;
        this.memory = new SeatMemory(player);
        this.seat = this;
    }

    /** Whose pilot this asks: its own player's, or that of the player who controls it for a turn (Mindslaver). */
    private final LlmPlayerController seat;

    private LlmPlayerController(LlmPlayerController seat, Player controlled) {
        super(seat.game, controlled, seat.getLobbyPlayer());
        this.game = seat.game;
        this.protocol = seat.protocol;
        this.seatIndex = seat.seatIndex;
        this.seat = seat;
        PlayerController own = controlled.getController();
        this.memory = seat.memory.lookingAs(controlled, own instanceof LlmPlayerController llm ? llm.memory : null);
        this.muted = seat.muted;
        this.offersEveryMana = seat.offersEveryMana;
        this.lean = seat.lean;
        this.withBoard = seat.withBoard;
        this.replay = seat.replay;
        this.tapsByHand = seat.tapsByHand;
    }

    /** What makes another player's decisions for this seat: its questions are about that player, and go to this seat's pilot. */
    LlmPlayerController decidingFor(Player controlled) {
        return new LlmPlayerController(seat, controlled);
    }

    /** The hidden cards this seat knows, shown with every question whatever the pilot's model keeps of its conversation. */
    private final SeatMemory memory;

    @Override
    public void reveal(CardCollectionView cards, ZoneType zone, Player owner, String messagePrefix, boolean addSuffix) {
        memory.saw(cards);
        super.reveal(cards, zone, owner, messagePrefix, addSuffix);
    }

    @Override
    public void reveal(List<forge.game.card.CardView> cards, ZoneType zone, forge.game.player.PlayerView owner, String messagePrefix,
                       boolean addSuffix) {
        if (cards != null) {
            cards.forEach(cv -> memory.saw(cv.getId()));
        }
        super.reveal(cards, zone, owner, messagePrefix, addSuffix);
    }

    public int getLlmCalls() { return llmCalls; }
    int getLlmAnswers() { return llmAnswers; }
    public int getAiFallbacks() { return aiFallbacks; }
    public Map<String, Integer> getFallbackReasons() { return fallbackReasons; }
    public Map<String, Integer> getDroppedCasts() { return droppedCasts; }

    private void dropped(String why) {
        String key = why.length() > 160 ? why.substring(0, 160) : why;
        if (seat.droppedCasts.size() >= 50 && !seat.droppedCasts.containsKey(key)) {
            key = "other";
        }
        seat.droppedCasts.merge(key, 1, Integer::sum);
    }

    /** Forge's AI answers this one; `why` is null when the pilot asked for it. */
    private void fallback(String why) {
        seat.aiFallbacks++;
        if (why == null) {
            return;
        }
        String key = why.length() > 160 ? why.substring(0, 160) : why;
        if (seat.fallbackReasons.size() >= 50 && !seat.fallbackReasons.containsKey(key)) {
            key = "other";
        }
        seat.fallbackReasons.merge(key, 1, Integer::sum);
    }
    public int getAutoPasses() { return autoPasses; }

    /**
     * While a loop the pilot started runs, Forge's AI makes the choices inside it, so that a loop of a hundred steps is
     * not a hundred questions: the pilot chose the loop. Each such choice is counted with what it was.
     */
    private boolean inLoop(String what) {
        if (activeLoop == null) {
            return false;
        }
        fallback("loop: Forge's AI chooses " + what + " inside the pilot's loop");
        return true;
    }

    /** While a saved position is dealt (BridgePuzzle), what its cards ask as they enter is not the pilot's to answer. */
    private boolean muted = false;

    void setMuted(boolean muted) { this.muted = muted; }

    /** Hidden cards the seat is told of at the start of a puzzle, known from then on as cards it has seen. */
    void tell(CardCollectionView cards) {
        memory.attach(game);
        memory.saw(cards);
        memory.showAll();
    }

    /** What the log says so far is not news to this seat: how a saved position was put back is none of its business. */
    void skipLog() {
        lastLogIndex = game.getGameLog().getAllEntries().size();
    }

    /** The board as this seat is shown it now, with the hidden cards it knows. */
    JsonObject view() {
        JsonObject state = StateSerializer.serialize(game, player, Integer.MAX_VALUE);
        memory.addTo(state, game);
        return state;
    }

    /** The pilot decides what a play is worth: Forge's AI kept back a planeswalker's last loyalty, by the toss of a coin (2026-12-25). */
    @Override
    public boolean weighsCosts() {
        return bypassLlm();
    }

    private boolean bypassLlm() {
        return muted || game == null || game.isSimulationCopy() || game.isGameOver() || protocol == null;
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
        // What has happened since: a seat that passed was not asked again after an opponent's Giant Growth had resolved, nor in
        // a second combat, since hands and battlefield were as large as before (2026-12-23)
        int happened = game.getStack().getSpellsCastThisTurn().size() + game.getStack().getAbilityActivatedThisTurn().size();
        return turn + "|" + phase + "|" + stackSize + "|" + topId + "|" + handSize + "|" + bfSize + "|" + landsPlayed + "|" + poolMana
                + "|" + happened + "|" + game.getPhaseHandler().getNumCombat();
    }

    /** What an ability on the stack is to a seat that passed: whose, from what card, and whether it targets this seat. */
    private String stackKind(SpellAbilityStackInstance si) {
        Player by = si.getActivatingPlayer();
        SpellAbility sa = si.getSpellAbility();
        String what = sa == null ? "" : sa.getTrigger() != null ? sa.getTrigger().toString() : String.valueOf(sa.getDescription());
        return (by != null ? by.getName() : "") + "|" + (si.getSourceCard() != null ? si.getSourceCard().getName() : "") + "|"
                + what + "|" + threatensMe(si);
    }

    private void passStack() {
        for (SpellAbilityStackInstance si : game.getStack()) {
            passedStackIds.add(si.getId());
            passedStackKinds.add(stackKind(si));
        }
    }

    private void forgetPassedStack() {
        passedStackIds.clear();
        passedStackKinds.clear();
    }

    /**
     * Whether the seat's "pass until the stack has resolved" still holds: something it passed is on the stack, and all
     * that came after is more of the same abilities (a trigger of a kind it has seen), not a new spell or a new kind.
     * Until 2026-12-21 it held only while the stack stayed exactly as it was, so the pilot was asked again after each
     * item resolved: 11% of all questions in 72 Haiku games, and 416 in one turn of a landfall deck's.
     */
    private boolean passingStack() {
        if (passedStackIds.isEmpty()) {
            return false;
        }
        boolean old = false;
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (passedStackIds.contains(si.getId())) {
                old = true;
            } else if (si.isSpell() || !passedStackKinds.contains(stackKind(si))) {
                forgetPassedStack();
                return false;
            }
        }
        if (!old) {
            forgetPassedStack(); // it has resolved
            return false;
        }
        passStack(); // what the passed items put on the stack is part of it
        return true;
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
            comeTo.clear();
            passedStateKeys.clear();
            passedTriggerKeys.clear();
            forgetPassedStack();
            passUntilNextMain = false;
            passUntilTargetMain = null;
        }
        if (game.getPhaseHandler().isPlayerTurn(player) && turn != passUntilTurnNumber) {
            passUntilMyTurn = false;
        }
        if (passUntilNextMain && (!game.getPhaseHandler().isPlayerTurn(player) || turn != passUntilNextMainTurn
                || game.getPhaseHandler().getPhase() == passUntilTargetMain)) {
            passUntilNextMain = false;
            passUntilTargetMain = null;
        }
    }

    private String positionKey() {
        List<String> tried = new ArrayList<>(); // by name: a card's id tells which way the position was come to
        failedKeysInState.forEach(k -> tried.add(k.replaceFirst("^\\d+::", "")));
        Collections.sort(tried);
        // of two permanents with one name, whose ability is it that asks
        StringBuilder triggers = new StringBuilder(); // they are not on the stack yet: until 2026-12-24 a creature died with the power of another game
        waiting.forEach(sa -> triggers.append(sourceName(sa)).append(PositionKey.setOff(sa)));
        return PositionKey.of(game) + (seat == this ? "" : "|for " + player.getName()) + "|" + tried + (casting == null ? "" : PositionKey.permanent(casting)) + (triggers.isEmpty() ? "" : java.util.UUID.nameUUIDFromBytes(triggers.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8)));
    }

    private JsonObject askLlm(String decisionType, JsonObject extra) {
        JsonObject req = new JsonObject();
        req.addProperty("seat", seatIndex);
        req.addProperty("seat_name", seat.player.getName());
        if (seat != this) {
            req.addProperty("acting_for", player.getName());
        }
        req.addProperty("decision", decisionType);
        StateSerializer.watch(game);
        if (lean) {
            req.addProperty("key", positionKey());
            req.addProperty("phase", String.valueOf(game.getPhaseHandler().getPhase()));
            if (withBoard) {
                req.add("board", board());
            }
            if (undone) {
                req.addProperty("undone", true);
                undone = false;
            }
        } else {
            memory.attach(game);
            memory.observe(game);
            memory.observeOptions(game, extra);
            JsonObject state = StateSerializer.serialize(game, player, seat.lastLogIndex);
            memory.addTo(state, game);
            req.add("state", state);
            if (state.has("log_size")) {
                seat.lastLogIndex = state.get("log_size").getAsInt();
            }
        }
        if (extra != null) {
            for (Map.Entry<String, JsonElement> e : extra.entrySet()) {
                req.add(e.getKey(), e.getValue());
            }
        }
        seat.llmCalls++;
        JsonObject resp = protocol.request(req);
        if (resp != null && resp.has("end_game")) { // the caller has what it came for: the game is over, as a draw
            game.setGameOver(forge.game.GameEndReason.Draw);
            return null;
        }
        if (resp == null) {
            fallback("bridge: no reply from the pilot");
            return null;
        }
        if (resp.has("fallback_ai") && resp.get("fallback_ai").getAsBoolean()) {
            fallback(null);
            return null;
        }
        if (replay != null) {
            replay.answered(resp.toString());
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
    // "repeats" lets an index be chosen more than once (modes that may repeat, the steps of a loop), at most its "copies"
    // times when an option has them (interchangeable cards); "ordered" says the order of the choices is the order they
    // are carried out.

    static final int MAX_LISTED_NUMBERS = 30;
    /** The most simultaneous triggers a pilot orders one by one; more are ordered by kind. */
    static final int MAX_LISTED_TRIGGERS = 20;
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
        int copies = 0;
        boolean counted = false;
        for (JsonElement o : f.getAsJsonArray("options")) {
            JsonObject opt = o.getAsJsonObject();
            counted |= opt.has("copies");
            copies += opt.has("copies") ? opt.get("copies").getAsInt() : 1;
        }
        if (counted) {
            max = Math.min(max, copies);
        }
        f.addProperty("max", max);
        f.addProperty("min", Math.min(f.get("min").getAsInt(), max));
        return f;
    }

    private static String sourceName(SpellAbility sa) {
        return sa != null && sa.getHostCard() != null ? sa.getHostCard().getName() : "";
    }

    /** The card name that came with the last answer, for the option that says to write one. */
    private String written = "";

    /**
     * The one whose turn it is as a puzzle begins, until another is asked anything: it does what is left of `opening`, each a
     * part of the label to choose, and then passes.
     */
    static LlmPlayerController opener;

    private final java.util.Deque<String> opening = new java.util.ArrayDeque<>();

    void opens(List<String> plays) {
        opener = this;
        opening.addAll(plays);
    }

    /** What could not be done of it, and then the puzzle is not the one that was written; or null. */
    String unopened() { return opening.isEmpty() ? null : String.join("; ", opening); }

    private List<Integer> open(JsonObject f) {
        String[] parts = opening.isEmpty() ? new String[] {"Pass priority"} : opening.peek().split(" \\+ ");
        List<String> labels = new ArrayList<>();
        f.getAsJsonArray("options").forEach(o -> labels.add(o.getAsJsonObject().get("label").getAsString()));
        List<Integer> picked = new ArrayList<>();
        for (String part : parts) {
            for (int i = 0; i < labels.size(); i++) {
                if (!picked.contains(i) && labels.get(i).toLowerCase().contains(part.toLowerCase())) {
                    picked.add(i);
                    break;
                }
            }
        }
        if (picked.size() < parts.length) {
            opening.addFirst("of " + labels + " none is");
            game.setGameOver(forge.game.GameEndReason.Draw);
            return null;
        }
        opening.poll();
        return picked;
    }

    /** The pilot's choices, checked against the frame's own rules; null when there are none to carry out (counted). */
    private List<Integer> choose(String kind, JsonObject f) {
        if (opener == this && (!opening.isEmpty() || kind.equals("choose_action"))) {
            return open(f);
        }
        opener = null;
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
        written = resp.has("name") && resp.get("name").isJsonPrimitive() ? resp.get("name").getAsString().trim() : "";
        seat.llmAnswers++;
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
        Map<Integer, Integer> perIndex = new HashMap<>();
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
            int times = perIndex.merge(i, 1, Integer::sum);
            if (o.has("copies") && times > o.get("copies").getAsInt()) {
                return "choice " + i + " was given " + times + " times, and it has " + o.get("copies").getAsInt() + " copies";
            }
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

    /** One of these numbers, in ascending order; where they are many, any between the first and the last. Null: no answer. */
    private Integer chooseNumberOf(String source, String title, String description, List<Integer> values) {
        if (values.size() > MAX_LISTED_NUMBERS) {
            return chooseNumberIn(source, title, description, values.get(0), values.get(values.size() - 1));
        }
        JsonArray opts = new JsonArray();
        for (int v : values) {
            option(opts, String.valueOf(v)).addProperty("value", v);
        }
        List<Integer> picked = choose("choose_number", frame(source, title, description, opts, 1, 1));
        return picked == null ? null : values.get(picked.get(0));
    }

    /** A number from min to max: listed as options when there are few, else asked as a bounded number. Null: no answer. */
    private Integer chooseNumberIn(String source, String title, String description, int min, int max) {
        // in long: Forge asks how often to pay multikicker with a maximum of Integer.MAX_VALUE, and max - min + 1 in int wrapped
        // to a negative count, which listed two billion options until the JVM ran out of memory (pod 1302 of the 2026-12-19
        // Sonnet suite, Urza casting Everflowing Chalice)
        if ((long) max - min + 1 <= MAX_LISTED_NUMBERS) {
            return chooseNumberOf(source, title, description, java.util.stream.IntStream.rangeClosed(min, max).boxed().toList());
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
        seat.llmAnswers++;
        return v;
    }

    /** Two options, the first carrying out the effect: confirms become a choice between them. Null: no answer. */
    private Boolean chooseYesNo(String source, String title, String description, String yes, String no) {
        JsonArray opts = new JsonArray();
        option(opts, yes);
        option(opts, no);
        List<Integer> picked = choose("confirm", frame(source, title, description, opts, 1, 1));
        return picked == null ? null : picked.get(0) == 0;
    }

    /** Forge's cost text says what to do ("Pay 7 life", "Sacrifice a creature") unless it is only mana ("{2}"). */
    private static String payLabel(String cost) {
        return cost.startsWith("{") || (!cost.isEmpty() && Character.isDigit(cost.charAt(0))) ? "Pay " + cost : cost;
    }

    /** What a cost comes to: Killing Wave's was "Pay Y life", which tells the one who has to pay nothing (2026-12-24). */
    private static String amountIn(String words, CostPart part, SpellAbility sa) {
        String amount = part.getAmount();
        if (words == null || sa == null || part instanceof CostPartMana || amount == null || !amount.matches("[A-Za-z]\\w*")) {
            return words;
        }
        return words.replaceAll("\\b" + amount + "\\b", String.valueOf(part.getAbilityAmount(sa)));
    }

    private static String inWords(Cost cost, SpellAbility sa) {
        String simple = cost.toSimpleString();
        String words = simple != null && !simple.isEmpty() ? simple : cost.toString();
        for (CostPart part : cost.getCostParts()) {
            words = amountIn(words, part, sa);
        }
        return words;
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
        List<String> kws = StateSerializer.keywords(c);
        return kws.isEmpty() ? "" : " [" + String.join(", ", kws.subList(0, Math.min(5, kws.size()))) + "]";
    }

    /** A creature in combat: name, power/toughness and keywords. */
    private String creatureLabel(Card c) {
        return StateSerializer.knownName(c, player) + ptText(c) + keywordsText(c);
    }

    private String entityLabel(GameEntity ge) {
        if (ge instanceof Player p) {
            return playerLabel(p);
        }
        if (ge instanceof Card c) {
            String ctrl = c.getController() != null ? (c.getController().equals(player) ? "yours" : c.getController().getName() + "'s") : "";
            String zone = c.getZone() != null ? c.getZone().getZoneType().name() : "";
            return StateSerializer.knownName(c, player) + ptText(c) + " (" + ctrl + ", " + zone + ")";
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
    private void cardOption(JsonArray opts, Card c, boolean withText) {
        String cost = c.getManaCost() != null && !c.getManaCost().isNoCost() ? " " + c.getManaCost() : "";
        JsonObject o = option(opts, StateSerializer.knownName(c, player) + cost + " — " + c.getType());
        o.addProperty("id", c.getId());
        o.addProperty("mana_value", c.getCMC());
        if (withText) {
            o.addProperty("text", StateSerializer.clip(c.getOracleText(), 220));
        }
    }

    // ---- Interchangeable cards: one option with "copies" --------------------------------------------------------
    //
    // Cards that nothing tells apart are one option the pilot may choose up to its number of copies: a library search
    // shows each name once, and an opponent's twelve untapped Islands are one target option, not twelve. Nothing is left
    // out: until 2026-12-16 lists over 35 targets were cut, and a search of more than 25 cards kept one card of each name,
    // so a frame could ask for more cards than it offered.

    /** What makes a card one of a kind among others to choose from; cards with the same key are interchangeable. */
    private static String sameKey(Card c) {
        ZoneType zone = c.getZone() != null ? c.getZone().getZoneType() : null;
        String owner = c.getOwner() != null ? String.valueOf(c.getOwner().getId()) : "";
        if (zone == ZoneType.Library || zone == ZoneType.Hand || zone == ZoneType.Graveyard
                || (zone == ZoneType.Exile && !c.isFaceDown())) {
            return c.getName() + "|" + owner + "|" + zone;
        }
        if (zone == ZoneType.Battlefield && !c.isFaceDown()) {
            return marks(c) + PositionKey.permanent(c);
        }
        return "#" + c.getId();
    }

    /**
     * What there is to say of a permanent beside its name: permanents with the same marks are interchangeable, and options
     * that would read alike are told apart by the marks they do not share. Until 2026-12-23 an attacker that was blocked and
     * one that was not were two copies of one target, and what the pilot aimed at them hit whichever came first.
     */
    private static List<String> marks(Card c) {
        List<String> out = new ArrayList<>();
        ZoneType zone = c.getZone() != null ? c.getZone().getZoneType() : null;
        if (zone != ZoneType.Battlefield) {
            out.add(c.getOwner() + "'s");
            return out;
        }
        out.add(c.getController() + "'s");
        if (c.getOwner() != c.getController()) out.add("owned by " + c.getOwner());
        if (c.isCommander()) out.add("commander");
        if (c.isToken()) out.add("token");
        if (c.isTapped()) out.add("tapped");
        if (c.isCreature() && c.isSick()) out.add("summoning sick");
        if (c.getDamage() > 0) out.add(c.getDamage() + " damage");
        if (c.hasCounters()) out.add(StateSerializer.countersOf(c));
        out.add(c.getType().toString());
        out.add(c.getColor().toString());
        for (KeywordInterface k : c.getKeywords()) {
            out.add(k.getOriginal());
        }
        Set<String> rules = new TreeSet<>(); // each once: "can't block" twice over is no more than once
        c.getHiddenExtrinsicKeywords().forEach(k -> rules.add(k.replace("CARDNAME ", "").replace("This card ", "").replaceAll("\\.$", "")));
        out.addAll(rules);
        StateSerializer.gained(c).forEach(t -> out.add("has: " + StateSerializer.clip(t, 60)));
        out.addAll(inCombat(c));
        if (c.getEntityAttachedTo() != null) {
            GameEntity on = c.getEntityAttachedTo();
            out.add("on " + on.getName() + (on instanceof Card host ? inCombat(host) : ""));
        }
        List<String> with = new ArrayList<>();
        c.getAttachedCards().forEach(a -> with.add(a.getName()));
        Collections.sort(with);
        with.forEach(a -> out.add("with " + a));
        // of two creatures alike, the one a spell on the stack is aimed at is another matter to aim at (2026-12-24)
        for (SpellAbilityStackInstance on : c.getGame().getStack()) {
            if (on.getSourceCard() == c && on.getSpellAbility().isActivatedAbility()) {
                out.add("its ability is on the stack"); // a Mutavault about to come alive read like the one beside it (2026-12-24)
            }
            for (SpellAbility sa = on.getSpellAbility(); sa != null; sa = sa.getSubAbility()) {
                if (sa.usesTargeting() && sa.getTargets() != null && sa.getTargets().contains(c)) {
                    out.add("targeted by " + on.getSourceCard().getName());
                }
            }
        }
        return out;
    }

    private static List<String> inCombat(Card c) {
        Combat combat = c.getGame().getCombat();
        if (combat == null) {
            return List.of();
        }
        if (combat.isAttacking(c)) {
            GameEntity at = combat.getDefenderByAttacker(c);
            String attacks = "attacking" + (at == null ? "" : " " + at.getName());
            if (c.getGame().getPhaseHandler().getPhase().isBefore(forge.game.phase.PhaseType.COMBAT_DECLARE_BLOCKERS)) {
                return List.of(attacks); // no blocks yet
            }
            return List.of(attacks, combat.isBlocked(c) ? "blocked" + named(" by ", combat.getBlockers(c)) : "unblocked");
        }
        return combat.isBlocking(c) ? List.of("blocking" + named(" ", combat.getAttackersBlockedBy(c))) : List.of();
    }

    private static String named(String before, Collection<Card> cards) {
        return cards.isEmpty() ? "" : before + cards.stream().map(Card::getName).sorted().collect(java.util.stream.Collectors.joining(" and "));
    }

    /** What tells each of these apart from the others that read the same, or "" where nothing need be said or can be. */
    private static List<String> apart(List<String> labels, List<?> items, List<String> texts) {
        Map<String, List<Integer>> alike = new LinkedHashMap<>();
        for (int i = 0; i < labels.size(); i++) {
            alike.computeIfAbsent(labels.get(i), k -> new ArrayList<>()).add(i);
        }
        List<String> out = new ArrayList<>(Collections.nCopies(labels.size(), ""));
        for (List<Integer> same : alike.values()) {
            if (same.size() < 2) {
                continue;
            }
            List<List<String>> marks = new ArrayList<>();
            for (int i : same) {
                marks.add(items.get(i) instanceof Card c ? marks(c) : List.of(ENGINE_TAG.matcher(texts.get(i)).replaceFirst("").replaceAll(" ?\\(\\d+\\)", "").trim()));
            }
            Map<List<String>, List<String>> kinds = new HashMap<>(); // the cards of the same marks, by what they are
            for (int n = 0; n < same.size(); n++) {
                List<String> own = new ArrayList<>(marks.get(n));
                own.removeIf(m -> marks.stream().allMatch(other -> other.contains(m)));
                String said = String.join(", ", own);
                String number = "";
                if (items.get(same.get(n)) instanceof Card c) {
                    List<String> kind = kinds.computeIfAbsent(marks.get(n), k -> new ArrayList<>());
                    if (!kind.contains(sameKey(c))) {
                        kind.add(sameKey(c));
                    }
                    // two face-down creatures read the same and are not: until 2026-12-24 a search aimed at the first only
                    number = kind.size() > 1 ? " #" + (kind.indexOf(sameKey(c)) + 1) : "";
                }
                out.set(same.get(n), (said.isEmpty() ? "" : items.get(same.get(n)) instanceof Card ? " [" + said + "]" : ": " + said) + number);
            }
        }
        return out;
    }

    private static void tellApart(JsonArray opts, List<?> items) {
        List<String> labels = new ArrayList<>(), texts = new ArrayList<>();
        for (int i = 0; i < items.size(); i++) {
            JsonObject o = opts.get(i).getAsJsonObject();
            labels.add(o.get("label").getAsString());
            texts.add(o.has("text") ? o.get("text").getAsString() : "");
        }
        List<String> apart = apart(labels, items, texts);
        for (int i = 0; i < items.size(); i++) {
            if (!apart.get(i).isEmpty()) {
                opts.get(i).getAsJsonObject().addProperty("label", labels.get(i) + apart.get(i));
            }
        }
    }

    private static <T> List<T> firsts(List<List<T>> groups) {
        List<T> out = new ArrayList<>();
        groups.forEach(g -> out.add(g.get(0)));
        return out;
    }

    // ---- Boards of hundreds of creatures alike (Scute Swarm doubles with every land) ----------------------------------
    //
    // A combat of more than MAX_LISTED_CREATURES asks for creatures nothing tells apart in batches that act alike, at most
    // MAX_BATCHES of a kind, so that one can stay home while others attack. Until 2026-12-21 each was a choice of its own:
    // 1,828 attackers with 5,484 options, and blockers against them with 9,135, in a game that then ran out of memory.

    static final int MAX_LISTED_CREATURES = 40;
    static final int MAX_BATCHES = 6;

    /** What makes creatures alike in combat: as `sameKey`, but counters and keywords count for what they are. */
    private static String combatKey(Card c) {
        if (c.isFaceDown() || c.isAttachedToEntity() || c.hasCardAttachments() || c.getDamage() > 0) {
            return "#" + c.getId();
        }
        return c.getController().getId() + "|" + c.getName() + "|" + c.isTapped() + "|" + c.isToken() + "|" + c.isSick() + "|"
                + ptText(c) + keywordsText(c) + "|" + StateSerializer.countersOf(c);
    }

    /** The creatures as the pilot is asked about them: each alone in a combat of ordinary size, else in batches alike. */
    static List<List<Card>> batches(Collection<Card> creatures, Predicate<Card> alone) {
        List<List<Card>> out = new ArrayList<>();
        if (creatures.size() <= MAX_LISTED_CREATURES) {
            creatures.forEach(c -> out.add(List.of(c)));
            return out;
        }
        for (List<Card> kind : kinds(creatures, alone)) {
            int n = Math.min(kind.size(), MAX_BATCHES);
            for (int b = 0; b < n; b++) {
                out.add(kind.subList(kind.size() * b / n, kind.size() * (b + 1) / n));
            }
        }
        return out;
    }

    private static List<List<Card>> kinds(Collection<Card> creatures, Predicate<Card> alone) {
        Map<String, List<Card>> byKey = new LinkedHashMap<>();
        for (Card c : creatures) {
            byKey.computeIfAbsent(alone.test(c) ? "#" + c.getId() : combatKey(c), k -> new ArrayList<>()).add(c);
        }
        return new ArrayList<>(byKey.values());
    }

    private String batchLabel(List<Card> batch) {
        return creatureLabel(batch.get(0)) + (batch.size() > 1 ? " x" + batch.size() + " (they all do the same)" : "");
    }

    /** The same objects with the players, and the cards by who controls them, in turn order from this seat; the rest keep their places. */
    private <T> List<T> fromHere(Collection<T> items) {
        List<Player> seats = StateSerializer.fromSeat(game, player);
        List<T> out = new ArrayList<>(items);
        for (Class<?> kind : List.of(Player.class, Card.class)) {
            Iterator<T> next = out.stream().filter(kind::isInstance)
                    .sorted(Comparator.comparingInt((T o) -> seats.indexOf(o instanceof Card c ? c.getController() : o)))
                    .toList().iterator();
            out.replaceAll(o -> kind.isInstance(o) ? next.next() : o);
        }
        return out;
    }

    /** Whether all there are have to be chosen, so that nobody need be asked: Forge's AI, which was, may decline or choose fewer. */
    private static boolean forced(Collection<?> choices, int min) {
        return choices != null && !choices.isEmpty() && choices.size() <= min;
    }

    /** The objects in groups of interchangeable cards, in the order first met from this seat; anything else is a group of its own. */
    private <T> List<List<T>> groupSame(Collection<T> items) {
        Map<String, List<T>> groups = new LinkedHashMap<>();
        int n = 0;
        for (T item : fromHere(items)) {
            String key = item instanceof Card c ? sameKey(c) : "@" + n;
            groups.computeIfAbsent(key, k -> new ArrayList<>()).add(item);
            n++;
        }
        return new ArrayList<>(groups.values());
    }

    /** Marks the options of groups with more than one object with their copies, and lets the frame repeat them. */
    private static JsonObject withCopies(JsonObject f, List<? extends List<?>> groups) {
        boolean any = groups.stream().anyMatch(g -> g.size() > 1);
        if (!any) {
            return f;
        }
        JsonArray opts = f.getAsJsonArray("options");
        for (int i = 0; i < groups.size() && i < opts.size(); i++) {
            JsonObject o = opts.get(i).getAsJsonObject();
            int n = groups.get(i).size();
            o.addProperty("copies", n);
            if (n > 1) {
                o.addProperty("label", o.get("label").getAsString() + " (" + n + " copies)");
            }
        }
        f.addProperty("repeats", true);
        return f;
    }

    /** The objects the pilot's choices name, each choice of a group taking its next copy. */
    private static <T> List<T> expand(List<Integer> picked, List<List<T>> groups) {
        int[] used = new int[groups.size()];
        List<T> out = new ArrayList<>();
        for (int i : picked) {
            out.add(groups.get(i).get(used[i]++));
        }
        return out;
    }

    /**
     * The pilot's choice of min to max of the cards, grouped (a card's text shown when there are few); in the order
     * chosen. Null when there is no answer (counted).
     */
    private List<Card> pickCards(String source, String title, String description, Collection<Card> cards, int min, int max,
                                 boolean ordered) {
        List<List<Card>> groups = groupSame(cards);
        max = Math.min(max, cards.size());
        min = Math.min(min, max);
        if (min == max && (groups.size() == 1 || min == cards.size() && !ordered)) {
            return new ArrayList<>(cards).subList(0, min); // all of them, or copies alike
        }
        JsonArray opts = new JsonArray();
        for (List<Card> g : groups) {
            cardOption(opts, g.get(0), groups.size() <= 15);
        }
        tellApart(opts, firsts(groups));
        JsonObject f = frame(source, title, description, opts, min, max);
        if (ordered) {
            f.addProperty("ordered", true);
        }
        List<Integer> picked = choose("choose_cards", withCopies(f, groups));
        return picked == null ? null : expand(picked, groups);
    }

    /**
     * The cards the pilot chooses that together are worth at least so much: creatures of so much power to crew with, cards of
     * so much mana value as evidence. Null where it gave no answer, or one worth less.
     */
    private List<Card> pickWorth(String source, String title, Collection<Card> cards, int least, String word, ToIntFunction<Card> worth) {
        List<List<Card>> groups = groupSame(cards);
        JsonArray opts = new JsonArray();
        for (List<Card> g : groups) {
            cardOption(opts, g.get(0), groups.size() <= 15);
            JsonObject o = opts.get(opts.size() - 1).getAsJsonObject();
            int each = worth.applyAsInt(g.get(0));
            o.addProperty("label", o.get("label").getAsString() + ", " + word + " " + each);
            o.addProperty("worth", each);
        }
        tellApart(opts, firsts(groups));
        JsonObject f = frame(source, title, "Any number of them, of total " + word + " " + least + " or more.", opts, 1, cards.size());
        f.addProperty("least", least);
        List<Integer> picked = choose("choose_cards", withCopies(f, groups));
        List<Card> chosen = picked == null ? null : expand(picked, groups);
        if (chosen != null && chosen.stream().mapToInt(worth).sum() < least) {
            fallback("cost: the cards chosen are of less than total " + word + " " + least);
            return null;
        }
        return chosen;
    }

    /** A play to make with priority: what it is, what it costs, where the card is. */
    private static void playOption(JsonArray opts, SpellAbility sa, Player viewer) {
        Card host = sa.getHostCard();
        String name = host != null ? playName(sa, host, viewer) : "ability";
        ZoneType zone = host != null && host.getZone() != null ? host.getZone().getZoneType() : null;
        String from = zone != null && zone != ZoneType.Hand && zone != ZoneType.Battlefield ? " from " + zone.name().toLowerCase() : "";
        String desc = StateSerializer.clip(sa.getDescription(), 260);
        JsonObject o;
        if (sa.isLandAbility()) {
            o = option(opts, "Play " + name + from);
        } else if (sa.isSpell()) {
            String cost = sa.getPayCosts() != null ? sa.getPayCosts().toSimpleString() : "";
            List<String> paid = new ArrayList<>();
            for (OptionalCost oc : sa.getOptionalCosts()) {
                paid.add(oc.getName().isEmpty() ? oc.name() : oc.getName());
            }
            String with = paid.isEmpty() ? "" : " with " + String.join(" and ", paid);
            o = option(opts, "Cast " + name + with + " " + (cost == null || cost.isBlank() ? "(no cost)" : cost) + from);
            o.addProperty("text", desc);
            // the mana it takes now, when that is not the printed cost: commander tax, Thalia, Sapphire Medallion. Until
            // 2026-12-19 a commander's recast was offered at its printed cost (the reviewer of 1210: six paid for four)
            try {
                if (sa.getPayCosts() != null && !sa.costHasManaX()) {
                    ManaCostBeingPaid due = ComputerUtilMana.calculateManaCost(sa.getPayCosts(), sa, viewer, true, 0, false);
                    int printed = sa.getPayCosts().getTotalMana().getCMC();
                    String now = due.isPaid() ? "{0}" : due.toString();
                    if (manaValueOf(due) != printed) {
                        o.addProperty("costs_now", now);
                    }
                }
            } catch (Exception ignored) {
                // what it costs now is left out, not the play
            }
        } else {
            o = option(opts, "Activate " + name + from + ": " + desc + (paysWithItself(sa, viewer) ? " (tapping it for the mana)" : ""));
        }
        o.addProperty("kind", sa.isLandAbility() ? "play_land" : sa.isSpell() ? "cast" : sa.isManaAbility() ? "mana" : "activate");
        o.addProperty("card_id", host != null ? host.getId() : -1);
        if (sa.isManaAbility() && sa.getPayCosts() != null && sa.getPayCosts().hasOnlySpecificCostType(CostTap.class) && !doesMore(sa)) {
            o.addProperty("by_hand", true); // a land tapped for its mana: a search leaves these to Forge's payer
        }
    }

    /** Whether an ability that does not tap its source can be paid for only by tapping it: Needle Spires, animated with its own
     *  mana, is a creature that cannot attack. */
    private static boolean paysWithItself(SpellAbility sa, Player viewer) {
        Card host = sa.getHostCard();
        if (host == null || !host.isInPlay() || host.isTapped() || !sa.getPayCosts().hasManaCost() || sa.getPayCosts().hasTapCost() || sa.costHasManaX() || host.getManaAbilities().isEmpty()) {
            return false;
        }
        ManaCostBeingPaid due = ComputerUtilMana.calculateManaCost(sa.getPayCosts(), sa, viewer, true, 0, false);
        return ComputerUtilMana.getManaSourcesToPayCost(due, sa, viewer, false).contains(host);
    }

    /** Plays to choose from. Abilities of permanents that share a name are told apart by what else is true of these: an animated
     * Mutavault read like the one beside it until 2026-12-24, and a search tried only the first. */
    private static void playOptions(JsonArray opts, List<SpellAbility> plays, Player viewer) {
        for (SpellAbility sa : plays) {
            playOption(opts, sa, viewer);
        }
        tellApart(opts, plays.stream().map(SpellAbility::getHostCard).toList());
    }

    /** The mana value of a cost still to pay. */
    private static int manaValueOf(ManaCostBeingPaid due) {
        return due.isPaid() ? 0 : due.getConvertedManaCost();
    }

    /**
     * What a play is called: the card's name, or for an adventure, a split card's half or a modal double-faced card's back
     * face, that part's name with the card's. Until 2026-12-19 Flameshape was offered as "Cast Gandalf, Goblins' Bane
     * {1}{R}" beside the creature's "Cast Gandalf, Goblins' Bane {2}{R}".
     */
    private static String playName(SpellAbility sa, Card host, Player viewer) {
        String name = StateSerializer.knownName(host, viewer);
        if (host.isFaceDown() || sa.getCardState() == null) {
            return name;
        }
        String part = sa.getCardState().getName();
        return part == null || part.isEmpty() || part.equals(host.getName()) ? name : part + " (" + name + ")";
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
        // card has the targets it needs. A paid cast may still find no mana: said, since "legal now" alone led a pilot
        // tapped out to cast Gale's Brainstorm, which was dropped (2026-12-19 Sonnet suite).
        o.addProperty("legal_now", true);
        // What the cast costs now, increases and reductions applied, and whether it can be paid: a free cast is not free
        // under a tax (God-Pharaoh's Statue, Thalia), which applies to a spell cast without paying its mana cost (CR
        // 601.2f). Surge to Victory's two free Time Warps cost {2} each under the Statue and were refused with Gandalf
        // tapped out (pod 1209 of the 2026-12-19 Sonnet suite); offered as "free", the tax went unsaid.
        if (!c.isLand() && c.getFirstSpellAbility() != null) {
            SpellAbility spell = c.getFirstSpellAbility();
            spell.setActivatingPlayer(player);
            SpellAbility cast = free ? spell.copyWithNoManaCost(player) : spell;
            o.addProperty("costs_now", costNow(cast));
            o.addProperty("payable_now", ComputerUtilCost.canPayCost(cast, player, false));
        }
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
                if (!ma.canPlay() || ma.isForbidden(player)) continue;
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
            } catch (Exception e) {
                fallback("bridge: the mana of " + c.getName() + ": " + e);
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
                } catch (Exception e) {
                    fallback("bridge: tapping " + c.getName() + ": " + e);
                }
            }
        }
        return Math.max(0, player.getManaPool().totalMana() - before);
    }

    private List<SpellAbility> collectPlayableOptions() {
        return collectPlayableOptions(false);
    }

    private List<SpellAbility> collectPlayableOptions(boolean ignoreFailedPhase) {
        List<PuzzleReplay.Play> known = replay == null ? null : replay.next();
        List<SpellAbility> again = known == null ? null : playableAgain(known);
        if (again != null) {
            return again;
        }
        Map<SpellAbility, PuzzleReplay.Play> told = new java.util.IdentityHashMap<>();
        List<SpellAbility> found = workOutPlayableOptions(ignoreFailedPhase, told);
        if (replay != null && known == null) {
            replay.found(found.stream().map(told::get).toList());
        }
        return found;
    }

    /** The cards this seat may find a play on: Forge's list, and what is on the stack (Lightning Storm is added to there). */
    private CardCollection availableCards() {
        CardCollection all = new CardCollection(ComputerUtilAbility.getAvailableCards(game, player));
        for (Card c : game.getCardsIn(ZoneType.Stack)) {
            if (!all.contains(c) && c.getSpellAbilities().anyMatch(sa -> sa.isActivatedAbility())) {
                all.add(c);
            }
        }
        return all;
    }

    /** What earlier games of the same puzzle found out, null outside of a search. */
    private PuzzleReplay replay = null;

    void replays(PuzzleReplay earlier) { replay = earlier; }

    /** The plays an earlier game with the same answers had here, or null if one of them is not to be found. */
    private List<SpellAbility> playableAgain(List<PuzzleReplay.Play> known) {
        List<SpellAbility> again = new ArrayList<>();
        Map<Integer, Card> cards = new HashMap<>();
        if (!known.isEmpty()) {
            availableCards().forEach(c -> cards.put(c.getId(), c));
        }
        Map<String, List<SpellAbility>> by = new HashMap<>();
        for (PuzzleReplay.Play play : known) {
            Card c = cards.get(play.card());
            if (c == null) {
                return null;
            }
            List<SpellAbility> all = by.computeIfAbsent(play.kind() + ":" + c.getId(), k -> switch (play.kind()) {
                case LAND -> c.getAllPossibleAbilities(player, true).stream().filter(SpellAbility::isLandAbility).toList();
                case SPELL -> waysToPlay(ComputerUtilAbility.getSpellAbilities(new CardCollection(c), player));
                case MANA -> new ArrayList<>(c.getManaAbilities());
            });
            int nth = 0;
            SpellAbility it = null;
            for (SpellAbility sa : all) {
                if (sa != null && saKey(sa).equals(play.key()) && nth++ == play.nth()) {
                    it = sa;
                    break;
                }
            }
            if (it == null) {
                return null;
            }
            it.setActivatingPlayer(player);
            again.add(it);
        }
        return again;
    }

    /** Each spell or ability with every way to pay for it. */
    private List<SpellAbility> waysToPlay(List<SpellAbility> raw) {
        List<SpellAbility> all = new ArrayList<>();
        for (SpellAbility base : raw) {
            base.setActivatingPlayer(player);
            for (SpellAbility form : GameActionUtil.getAdditionalCostSpell(base)) {
                List<SpellAbility> ways = new ArrayList<>();
                ways.add(form);
                ways.addAll(GameActionUtil.getAlternativeCosts(form, player, false));
                for (SpellAbility way : ways) {
                    way.setActivatingPlayer(player);
                    all.addAll(castVariants(way));
                }
            }
        }
        return all;
    }

    /** `told`: for each of the results, how to find it again. */
    private List<SpellAbility> workOutPlayableOptions(boolean ignoreFailedPhase, Map<SpellAbility, PuzzleReplay.Play> told) {
        List<SpellAbility> results = new ArrayList<>();
        Map<String, Integer> met = new HashMap<>();
        Set<String> seen = new HashSet<>();

        // 1. Playable lands (including MDFC land backs when legal)
        CardCollection lands = ComputerUtilAbility.getAvailableLandsToPlay(game, player);
        if (lands != null) {
            for (Card land : lands) {
                for (SpellAbility sa : land.getAllPossibleAbilities(player, true)) {
                    if (sa.isLandAbility()) {
                        sa.setActivatingPlayer(player);
                        told.put(sa, new PuzzleReplay.Play(land.getId(), PuzzleReplay.Kind.LAND, saKey(sa), met.merge("land " + saKey(sa), 1, Integer::sum) - 1));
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
        CardCollection available = new CardCollection();
        Map<String, Integer> alike = new HashMap<>();
        for (Card c : availableCards()) {
            // ten of a kind are enough to choose plays from: going through 1,800 tokens took minutes at each priority
            if (!c.isInPlay() || !c.isToken() || alike.merge(sameKey(c), 1, Integer::sum) <= 10) {
                available.add(c);
            }
        }
        List<SpellAbility> raw = ComputerUtilAbility.getSpellAbilities(available, player);
        List<SpellAbility> all = waysToPlay(raw);
        for (SpellAbility sa : all) {
            if (sa != null && sa.getHostCard() != null) {
                String key = saKey(sa);
                told.put(sa, new PuzzleReplay.Play(sa.getHostCard().getId(), PuzzleReplay.Kind.SPELL, key, met.merge("spell " + key, 1, Integer::sum) - 1));
            }
            if (sa == null || sa.isManaAbility() || sa.isLandAbility()) {
                continue;
            }
            try {
                sa.setActivatingPlayer(player);
                if (!sa.canPlay() || sa.isForbidden(player)) {
                    continue;
                }
                if (!payableInSomeWay(sa) || lacksModeOrX(sa) || lacksLaterTarget(sa)) {
                    continue;
                }
                // If spell requires targets, verify at least one legal target exists (handles both stack & non-stack targets)
                if (sa.usesTargeting()) {
                    TargetRestrictions tgt = sa.getTargetRestrictions();
                    if (tgt != null && tgt.getMinTargets(sa.getHostCard(), sa) > 0) {
                        int minT = tgt.getMinTargets(sa.getHostCard(), sa);
                        boolean stackTarget = onlyStackTargets(tgt);
                        if (stackTarget) {
                            if (targetsWithSomeX(sa, minT, () -> getLegalStackTargets(sa)).size() < minT) {
                                continue;
                            }
                        } else {
                            List<GameEntity> cands = targetsWithSomeX(sa, minT, () -> tgt.getAllCandidates(sa, false));
                            if (cands == null || cands.size() < minT) {
                                continue;
                            }
                            // Skip no-op Equip onto the only creature already equipped by this Equipment
                            Card host = sa.getHostCard();
                            if (host != null && host.isEquipment() && sa.getApi() == ApiType.Attach
                                    && host.isEquipping() && cands.size() == 1 && cands.get(0).equals(host.getEquipping())) {
                                continue;
                            }
                            // Skip no-op activated Untap (e.g. Voltaic Key) when no legal target is tapped; what else it costs may
                            // be the point of it (Quirion Ranger's Forest)
                            if (!ignoreFailedPhase && !offersEveryMana && !sa.isSpell() && sa.getApi() == ApiType.Untap
                                    && sa.getSubAbility() == null && !givesUpMore(sa)) {
                                boolean anyTapped = false;
                                for (GameEntity cand : cands) {
                                    if (cand instanceof Card cc && cc.isTapped()) {
                                        anyTapped = true;
                                        break;
                                    }
                                }
                                if (!anyTapped) {
                                    continue;
                                }
                            }
                        }
                    }
                }
                // Skip no-op instant/sorcery discount activations (e.g. Kaza) when no instant/sorcery is available to cast
                if (!ignoreFailedPhase && !sa.isSpell() && sa.getApi() == ApiType.Effect
                        && sa.getDescription() != null
                        && sa.getDescription().toLowerCase().contains("next instant or sorcery spell you cast this turn costs")
                        && !hasCastableInstantOrSorcery()) {
                    continue;
                }
                // Skip Crew on opponents' non-combat empty-stack phases (still offered during combat, end step, or non-empty stack)
                if (!ignoreFailedPhase && sa.isCrew() && !game.getPhaseHandler().isPlayerTurn(player)
                        && game.getStack().isEmpty()) {
                    PhaseType curPhase = game.getPhaseHandler().getPhase();
                    if (curPhase == PhaseType.UPKEEP || curPhase == PhaseType.DRAW
                            || curPhase == PhaseType.MAIN1 || curPhase == PhaseType.MAIN2) {
                        continue;
                    }
                }
                String key = saKey(sa);
                String cardKey = sa.getHostCard() != null ? (sa.getHostCard().getId() + ":" + sa.isSpell()) : key;
                boolean blocked = !ignoreFailedPhase && (failedKeysInState.contains(key) || failedCardIdsInPhase.contains(cardKey));
                if (!blocked && seen.add(key)) {
                    results.add(sa);
                }
            } catch (Exception e) {
                fallback("bridge: whether to offer " + sourceName(sa) + ": " + e);
            }
        }
        // Mana abilities that cost more than a tap are plays too: what they give up is the point of them (Ashnod's Altar in a
        // loop, a Food for Gilded Goose under Ygra), and Vivi Ornitier's {0} is mana Forge's payer does not find. Until
        // 2026-12-23 they were only ever used by that payer, on creatures of its choosing. They wake the pilot by
        // themselves only on its own turn, or in a puzzle, where every answer of an opponent is to be tried.
        boolean mine = game.getPhaseHandler().isPlayerTurn(player);
        if (!results.isEmpty() || mine || offersEveryMana) {
            boolean worthTapping = !results.isEmpty() || mayTapInAnswer();
            Set<String> alikeMana = new HashSet<>();
            for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
                for (SpellAbility ma : c.getManaAbilities()) {
                    try {
                        ma.setActivatingPlayer(player);
                        told.put(ma, new PuzzleReplay.Play(c.getId(), PuzzleReplay.Kind.MANA, saKey(ma), met.merge("mana " + saKey(ma), 1, Integer::sum) - 1));
                        boolean ownWay = givesUpMore(ma);
                        boolean byHand = tapsByHand && worthTapping;
                        // one that sacrifices its source asks too where every mana ability is offered: Heart of Ramos may be
                        // worth more in the graveyard (2026-12-24)
                        // and a land that hurts or feeds someone when it is tapped: at exactly 10 life an opponent's Adarkar
                        // Wastes is an answer to Hidetsugu's Second Rite (2026-12-24)
                        boolean forItself = offersEveryMana && doesMore(ma);
                        if (!ownWay && !byHand && !forItself && !(sacrificesItself(ma) && (offersEveryMana || !results.isEmpty())) || failedKeysInState.contains(saKey(ma))
                                || !ma.canPlay() || ma.isForbidden(player) || !ComputerUtilCost.canPayCost(ma, player, false)
                                || !alikeMana.add(sameKey(c) + ma.getDescription())) {
                            continue;
                        }
                        results.add(ma);
                    } catch (Exception e) {
                        fallback("bridge: whether to offer the mana of " + c.getName() + ": " + e);
                    }
                }
            }
        }
        // Plays the pilot cannot tell apart are offered once: two "you may play" permissions on one card (Flameshape's)
        // made two options "Cast Narset's Reversal (face down) {U}{U} from exile" (pod 1302, 2026-12-19 Haiku suite).
        Set<String> shown = new HashSet<>();
        results.removeIf(sa -> {
            JsonArray scratch = new JsonArray();
            playOption(scratch, sa, player);
            JsonObject o = scratch.get(0).getAsJsonObject();
            return !shown.add(o.get("card_id").getAsInt() + "|" + o.get("label").getAsString());
        });
        return results;
    }

    // an EnumSet, which may be asked for null: a spell cast face down has no api, and Set.of() threw (2026-12-25)
    private static final Set<ApiType> UNTAPS = java.util.EnumSet.of(ApiType.Untap, ApiType.UntapAll, ApiType.TapOrUntap, ApiType.TapOrUntapAll);

    /** Whether to tap lands before something on the stack resolves may be worth it: it is not one's own, and may do anything to
     *  them, or it untaps permanents, also between two such (Early Harvest and its copy). For the rest of one's own they could
     *  be tapped before it was cast. */
    private boolean mayTapInAnswer() {
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (si.getActivatingPlayer() != player) {
                return true;
            }
            for (SpellAbility part = si.getSpellAbility(); part != null; part = part.getSubAbility()) {
                if (UNTAPS.contains(part.getApi())) {
                    return true;
                }
            }
        }
        return false;
    }

    /** In a puzzle every seat is offered its mana abilities whenever it has priority. */
    private boolean offersEveryMana = false;

    void offerEveryMana() { offersEveryMana = true; }

    /** For a search of a puzzle: questions come with a key of the whole position in place of what a pilot would be shown. */
    private boolean lean = false;

    /** Whether a lean question also tells the board in a few words, for a strategy that goes by it. */
    void setWithBoard(boolean told) {
        withBoard = told;
    }

    private boolean withBoard = false;

    private JsonObject board() {
        JsonObject o = new JsonObject();
        o.addProperty("turn", game.getPhaseHandler().getTurn());
        JsonArray sides = new JsonArray();
        for (Player p : game.getRegisteredPlayers()) {
            JsonObject side = new JsonObject();
            side.addProperty("name", p.getName());
            side.addProperty("life", p.getLife());
            JsonArray creatures = new JsonArray();
            for (Card c : p.getCreaturesInPlay()) {
                creatures.add((c.isTapped() ? "tapped " : "") + c.getName());
            }
            side.add("creatures", creatures);
            sides.add(side);
        }
        o.add("sides", sides);
        return o;
    }

    void setLean(boolean lean) { this.lean = lean; }

    /** In a puzzle its solver may tap a land for its mana, to say itself what pays for what: Forge's payer cannot know what
     *  the pilot means to cast next. */
    private boolean tapsByHand = false;

    void tapByHand() { tapsByHand = true; }

    /** In a puzzle that begins in the upkeep, that step is one to act in like any other. */
    private boolean asksInUpkeep = false;

    void askInUpkeep() { asksInUpkeep = true; }

    /** Whether a mana ability costs something other than a tap, mana, or its own source: another card, life, counters
     *  without a tap (Workhorse) or as many as one likes (Calciform Pools), or nothing at all. */
    private static boolean givesUpMore(SpellAbility ma) {
        Cost cost = ma.getPayCosts();
        if (cost == null || cost.isFree() && !cost.hasTapCost()) {
            return cost != null; // Vivi Ornitier's {0}
        }
        for (forge.game.cost.CostPart part : cost.getCostParts()) {
            if (part instanceof CostPartWithList && !part.payCostFromSource() && !(part instanceof CostTapType)
                    || !(part instanceof CostPartMana) && "X".equals(part.getAmount())
                    // Workhorse: again and again, and Forge's payer counts it once
                    || part instanceof CostRemoveCounter && !cost.hasTapCost()) {
                return true;
            }
        }
        return false;
    }

    /** Whether tapping it for its mana does something else besides. */
    private static boolean doesMore(SpellAbility ma) {
        Cost cost = ma.getPayCosts();
        return ma.getSubAbility() != null || cost != null && cost.getCostParts().stream().anyMatch(p -> p instanceof CostPayLife)
                || ma.getHostCard().getTriggers().stream().anyMatch(t -> t.getMode() == forge.game.trigger.TriggerType.Taps || t.getMode() == forge.game.trigger.TriggerType.TapsForMana);
    }

    private static boolean sacrificesItself(SpellAbility ma) {
        Cost cost = ma.getPayCosts();
        return cost != null && !cost.hasManaCost() && cost.getCostParts().stream().anyMatch(p -> p instanceof CostSacrifice && p.payCostFromSource());
    }

    private static String saKey(SpellAbility sa) {
        Card host = sa.getHostCard();
        String hostId = host != null ? String.valueOf(host.getId()) : "none";
        String desc = sa.getDescription() != null ? sa.getDescription() : sa.toString();
        StringBuilder costs = new StringBuilder();
        for (OptionalCost oc : sa.getOptionalCosts()) {
            costs.append('+').append(oc.name());
        }
        if (sa.getAlternativeCost() != null) {
            costs.append("+alt:").append(sa.getAlternativeCost().name());
        }
        return hostId + "::" + (sa.isLandAbility() ? "LAND" : sa.isSpell() ? "SPELL" : "ACT") + "::" + desc + costs;
    }

    /**
     * A play and the same play with each choice of its optional costs (kicker, entwine, buyback, jump-start...), each its
     * own option: whether to pay them is the pilot's choice, made with the plays in view. Until 2026-12-16 Forge's AI
     * chose them for every play listed (Savage Beating was offered entwined or not as the AI liked).
     */
    private static List<SpellAbility> castVariants(SpellAbility sa) {
        List<SpellAbility> out = new ArrayList<>();
        out.add(sa);
        List<OptionalCostValue> costs = GameActionUtil.getOptionalCostValues(sa);
        int k = Math.min(costs.size(), 3); // more than three optional costs on one spell: the rest are not offered
        for (int mask = 1; mask < (1 << k); mask++) {
            List<OptionalCostValue> pick = new ArrayList<>();
            for (int i = 0; i < k; i++) {
                if ((mask & (1 << i)) != 0) {
                    pick.add(costs.get(i));
                }
            }
            SpellAbility v = GameActionUtil.addOptionalCosts(sa, pick);
            v.setActivatingPlayer(sa.getActivatingPlayer());
            out.add(v);
        }
        return out;
    }

    /**
     * A spell cast by an effect, with the optional costs the pilot pays: it is asked when there are any. Until
     * 2026-12-16 a spell cast this way never paid them.
     */
    private SpellAbility withOptionalCosts(SpellAbility sa) {
        List<OptionalCostValue> costs = GameActionUtil.getOptionalCostValues(sa);
        if (costs.isEmpty() || inLoop("optional costs")) {
            return sa;
        }
        JsonArray opts = new JsonArray();
        for (OptionalCostValue v : costs) {
            option(opts, "Pay " + v.toString());
        }
        List<Integer> picked = choose("choose_modes", frame(sourceName(sa), "Choose the optional costs to pay, if any",
                spellText(sa), opts, 0, costs.size()));
        if (picked == null || picked.isEmpty()) {
            return sa;
        }
        List<OptionalCostValue> pick = new ArrayList<>();
        for (int i : picked) {
            pick.add(costs.get(i));
        }
        SpellAbility v = GameActionUtil.addOptionalCosts(sa, pick);
        v.setActivatingPlayer(player);
        return v;
    }

    /**
     * How many times to pay a cost a keyword may repeat (multikicker, replicate, escalate...), asked as the spell is cast.
     */
    @Override
    public int chooseNumberForKeywordCost(SpellAbility sa, Cost cost, KeywordInterface keyword, String prompt, int max) {
        if (bypassLlm() || max <= 0 || inLoop("how often to pay a keyword's cost")) {
            return super.chooseNumberForKeywordCost(sa, cost, keyword, prompt, max);
        }
        String what = keyword != null ? keyword.getOriginal().split(":")[0] : "the cost";
        // Forge passes no real limit (Integer.MAX_VALUE). Until 2026-12-25 the limit was all the mana there is, the spell's own
        // cost not counted, and a squad too large took the cast back
        Cost total = sa.getPayCosts().copy();
        int most = 0;
        while (most < Math.min(max, 99) && ComputerUtilCost.canPayCost(total.add(cost), sa, player, false)) {
            most++;
        }
        if (most == 0) {
            return 0; // nothing to choose: not once
        }
        Integer n = chooseNumberIn(sourceName(sa), "How many times to pay " + what + " (" + cost.toSimpleString() + " each)",
                prompt != null ? StateSerializer.clip(prompt, 260) : spellText(sa), 0, most);
        return n != null ? n : super.chooseNumberForKeywordCost(sa, cost, keyword, prompt, max);
    }

    private boolean stackThreatensMe() {
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (threatensMe(si)) return true;
        }
        return false;
    }

    /** Whether an opponent's spell or ability targets this seat or something it controls. */
    private boolean threatensMe(SpellAbilityStackInstance si) {
        if (si.getActivatingPlayer() == null || si.getActivatingPlayer().equals(player) || si.getTargetChoices() == null) {
            return false;
        }
        for (Player tp : si.getTargetChoices().getTargetPlayers()) {
            if (player.equals(tp)) return true;
        }
        for (Card tc : si.getTargetChoices().getTargetCards()) {
            if (player.equals(tc.getController())) return true;
        }
        return false;
    }

    private boolean hasOpponentOnStack() {
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (si.getActivatingPlayer() != null && !si.getActivatingPlayer().equals(player)) {
                return true;
            }
        }
        return false;
    }

    private static boolean isCombatPhase(PhaseType phase) {
        return phase == PhaseType.COMBAT_BEGIN
                || phase == PhaseType.COMBAT_DECLARE_ATTACKERS
                || phase == PhaseType.COMBAT_DECLARE_BLOCKERS
                || phase == PhaseType.COMBAT_FIRST_STRIKE_DAMAGE
                || phase == PhaseType.COMBAT_DAMAGE
                || phase == PhaseType.COMBAT_END;
    }

    private boolean hasCastableInstantOrSorcery() {
        boolean myTurn = game.getPhaseHandler().isPlayerTurn(player);
        for (ZoneType z : new ZoneType[]{ZoneType.Hand, ZoneType.Exile, ZoneType.Graveyard, ZoneType.Command}) {
            for (Card c : player.getCardsIn(z)) {
                if (!c.isInstant() && !c.isSorcery()) {
                    continue;
                }
                if (z == ZoneType.Exile && c.isFaceDown() && c.mayPlay(player).isEmpty()) {
                    continue;
                }
                if (myTurn || c.isInstant() || c.hasKeyword("Flash")) {
                    return true;
                }
            }
        }
        return false;
    }

    /** True if any playable option can target, copy, or redirect something on the stack, or is an ability of a card there
     *  (Lightning Storm: "activate only while this is on the stack"). */
    private boolean hasStackInteraction(List<SpellAbility> options) {
        for (SpellAbility sa : options) {
            if (sa.getHostCard() != null && sa.getHostCard().isInZone(ZoneType.Stack)) {
                return true;
            }
            for (SpellAbility cur = unwrap(sa); cur != null; cur = cur.getSubAbility()) {
                ApiType api = cur.getApi();
                if (api == ApiType.CopySpellAbility || api == ApiType.ChangeTargets) {
                    return true;
                }
                if (cur.usesTargeting()) {
                    TargetRestrictions tgt = cur.getTargetRestrictions();
                    if (tgt != null && tgt.getZone() != null && tgt.getZone().contains(ZoneType.Stack)
                            && !getLegalStackTargets(cur).isEmpty()) {
                        return true;
                    }
                }
            }
        }
        return false;
    }

    /**
     * Auto-pass holding priority on your own stack when no opponent has anything on the stack and none of your
     * options can target, copy, or redirect the stack. Keeps UPKEEP triggers (e.g. Sands of Time) and win-the-game
     * triggers (e.g. Thassa's Oracle) interactive, and wakes immediately if any opponent responds.
     */
    private boolean shouldAutoPassOwnStack(PhaseType phase, List<SpellAbility> options) {
        if (game.getStack().isEmpty() || hasOpponentOnStack() || hasStackInteraction(options)) {
            return false;
        }
        SpellAbilityStackInstance topSi = game.getStack().peek();
        if (topSi.isSpell()) {
            return true;
        }
        if (phase == PhaseType.MAIN1 || phase == PhaseType.MAIN2) {
            for (SpellAbilityStackInstance si : game.getStack()) {
                for (SpellAbility cur = unwrap(si.getSpellAbility()); cur != null; cur = cur.getSubAbility()) {
                    if (cur.getApi() == ApiType.WinsGame || cur.getApi() == ApiType.LosesGame) {
                        return false;
                    }
                }
            }
            return true;
        }
        return false;
    }

    /** True if any playable option manipulates the top of the library before drawing (e.g. Mystical/Vampiric Tutor, Top, Brainstorm, Scry). */
    private static boolean hasPreDrawLibraryPlay(List<SpellAbility> options) {
        for (SpellAbility sa : options) {
            for (SpellAbility cur = unwrap(sa); cur != null; cur = cur.getSubAbility()) {
                ApiType api = cur.getApi();
                if (api == ApiType.Scry || api == ApiType.Surveil || api == ApiType.RearrangeTopOfLibrary || api == ApiType.Dig) {
                    return true;
                }
                if (api == ApiType.ChangeZone || api == ApiType.ChangeZoneAll) {
                    String dest = cur.getParam("Destination");
                    if ("Library".equalsIgnoreCase(dest)) {
                        return true;
                    }
                }
            }
        }
        return false;
    }

    private static boolean hasCrewPlay(List<SpellAbility> options) {
        for (SpellAbility sa : options) {
            if (sa.isCrew()) {
                return true;
            }
        }
        return false;
    }

    /** True if any playable option explicitly restricts casting/activation to specific phases (e.g. Savage Beating, Ninjutsu). */
    private static boolean hasPhaseRestrictedPlay(List<SpellAbility> options) {
        for (SpellAbility sa : options) {
            if (sa.getRestrictions() != null && !sa.getRestrictions().getPhases().isEmpty()) {
                return true;
            }
            if (sa.isSpell() && sa.getDescription() != null) {
                String d = sa.getDescription().toLowerCase();
                if (d.contains("only during combat") || d.contains("only during your draw step")) {
                    return true;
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
            seat.autoPasses++;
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
        forgetPassedStack();
        passedStateKeys.clear();
        return Collections.singletonList(chosen);
    }

    @Override
    public List<SpellAbility> chooseSpellAbilityToPlay() {
        if (bypassLlm()) {
            return super.chooseSpellAbilityToPlay();
        }
        // Forge's AI clears what it worked out about the board as it chooses a play, and never chooses one for a pilot's
        // seat: in a game of pilots alone the cache was kept, stale, and with it every game a worker had played
        forge.ai.AiCache.clear();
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
            forgetPassedStack();
        }

        if (game.getPhaseHandler().getPhase() == PhaseType.COMBAT_BEGIN && !game.getStack().isEmpty()) {
            stackUsedAtBegin = game.getPhaseHandler().getTurn();
        }

        // Going round in circles, as with free equipment. Until 2026-12-25 any turn ended at its 40th play, a storm of spells too
        if (actionsTakenThisTurn >= LONG_TURN && comeTo.merge(PositionKey.of(game), 1, Integer::sum) > MOST_RETURNS) {
            seat.autoPasses++;
            return null;
        }

        boolean isMyTurn = game.getPhaseHandler().isPlayerTurn(player);
        PhaseType phase = game.getPhaseHandler().getPhase();
        boolean isMyMain = isMyTurn && (phase == PhaseType.MAIN1 || phase == PhaseType.MAIN2) && game.getStack().isEmpty();

        // Respect pass_until_my_turn latch (covers opponents' turns and own END_OF_TURN if set in MAIN2/END_OF_TURN)
        // unless a NEW threat targets me or a NEW opponent spell is cast on a big opponent turn.
        boolean wokeFromPassUntilMyTurn = false;
        if (passUntilMyTurn && (!isMyTurn || phase == PhaseType.END_OF_TURN)) {
            int oppCasts = game.getStack().getSpellsCastThisTurn().size();
            boolean stackNonEmpty = !game.getStack().isEmpty();
            SpellAbilityStackInstance topSi = stackNonEmpty ? game.getStack().peek() : null;
            int topId = topSi != null ? topSi.getId() : -1;
            boolean newThreat = stackNonEmpty && topId != passUntilTopStackId && stackThreatensMe();
            boolean newBigSpell = stackNonEmpty && topId != passUntilTopStackId
                    && topSi.isSpell() && !player.equals(topSi.getActivatingPlayer())
                    && oppCasts >= Math.max(3, passUntilOppCastsSnapshot + 1);
            if (!newThreat && !newBigSpell) {
                seat.autoPasses++;
                return null;
            }
            // Keep latch armed across pass/pass_stack; advance snapshots so we only wake again on a NEW threat/spell.
            passUntilTopStackId = topId;
            passUntilOppCastsSnapshot = oppCasts;
            wokeFromPassUntilMyTurn = true;
        }

        // Respect own-turn pass_to_next_main latch unless an opponent acts on the stack or blockers are declared
        if (isMyTurn && passUntilNextMain && game.getPhaseHandler().getTurn() == passUntilNextMainTurn
                && phase != passUntilTargetMain) {
            int topId = game.getStack().isEmpty() ? -1 : game.getStack().peek().getId();
            boolean oppActed = hasOpponentOnStack() && topId != passUntilNextMainStackId;
            boolean blockersDeclared = false;
            if (phase == PhaseType.COMBAT_DECLARE_BLOCKERS) {
                Combat combat = game.getPhaseHandler().getCombat();
                if (combat != null) {
                    for (Card atk : combat.getAttackers()) {
                        if (player.equals(atk.getController()) && !combat.getBlockers(atk).isEmpty()) {
                            blockersDeclared = true;
                            break;
                        }
                    }
                }
            }
            if (!oppActed && !blockersDeclared) {
                seat.autoPasses++;
                return null;
            }
            if (blockersDeclared) {
                passUntilNextMain = false;
                passUntilTargetMain = null;
            } else {
                passUntilNextMainStackId = topId;
            }
        }

        // Respect stack-pass latch
        if (passingStack()) {
            seat.autoPasses++;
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
                if (passedTriggerKeys.contains(topTriggerKey) && !offersEveryMana) {
                    seat.autoPasses++;
                    return null;
                }
            }
        }

        // Already passed in this exact state
        if (passedStateKeys.contains(lastStateKey)) {
            seat.autoPasses++;
            return null;
        }

        // A priority window is skipped only when there is nothing the seat could play in it. Until 2026-12-16 the pilot
        // was asked only in its main phases, at declare attackers and in an opponent's end step, so it could not cast
        // Savage Beating after blocks or flash in Venser on an opponent's main phase.
        List<SpellAbility> options = collectPlayableOptions();
        if (options.isEmpty()) {
            seat.autoPasses++;
            return null;
        }

        // Auto-pass holding priority on our own stack when no opponent is on the stack and we have no stack-targeting play.
        // In a puzzle to answer one's own spell may be what wins (Blasphemous Act, and in answer to it the end of one's own elf).
        if (isMyTurn && !game.getStack().isEmpty() && !offersEveryMana && shouldAutoPassOwnStack(phase, options)) {
            seat.autoPasses++;
            return null;
        }

        // Auto-pass empty-stack own-turn transition steps (UPKEEP without top-of-library plays, DRAW before MAIN1,
        // COMBAT_BEGIN without Crew, post-damage combat steps before MAIN2) unless a phase-restricted play is available
        // (e.g. Savage Beating, Ninjutsu). Non-empty stacks (upkeep/combat triggers, opponent responses) always wake up.
        if (isMyTurn && game.getStack().isEmpty() && !hasPhaseRestrictedPlay(options)) {
            if (phase == PhaseType.DRAW
                    || phase == PhaseType.COMBAT_FIRST_STRIKE_DAMAGE && !offersEveryMana
                    || phase == PhaseType.COMBAT_DAMAGE
                    || phase == PhaseType.COMBAT_END) {
                seat.autoPasses++;
                return null;
            }
            // with no card left to draw, this is the last the seat gets to do
            if (phase == PhaseType.UPKEEP && !asksInUpkeep && !hasPreDrawLibraryPlay(options) && !player.getCardsIn(ZoneType.Library).isEmpty()) {
                seat.autoPasses++;
                return null;
            }
            // where something was done in this step the seat may answer to what came of it: Peacekeeper was brought back here,
            // and it was not asked again before attackers (2026-12-24)
            if (phase == PhaseType.COMBAT_BEGIN && !hasCrewPlay(options) && stackUsedAtBegin != game.getPhaseHandler().getTurn()) {
                seat.autoPasses++;
                return null;
            }
        }

        try {
            for (int floatAttempts = 0; floatAttempts < 2; floatAttempts++) {
                JsonArray opts = new JsonArray();
                playOptions(opts, options, player);
                int nPlays = options.size();
                List<String> actions = new ArrayList<>();
                actionOption(opts, actions, "pass", isMyMain ? "Pass priority (go on to the next step)" : "Pass priority");
                if (!game.getStack().isEmpty()) {
                    actionOption(opts, actions, "pass_stack", "Pass until the stack has resolved (you are asked again if a "
                            + "new spell or another kind of ability goes on it)");
                }
                if (isMyTurn && (phase == PhaseType.UPKEEP || phase == PhaseType.DRAW)) {
                    actionOption(opts, actions, "pass_to_main1",
                            "Pass until your first main phase (wakes up if an opponent acts)");
                } else if (isMyTurn && (phase == PhaseType.MAIN1 || isCombatPhase(phase))) {
                    actionOption(opts, actions, "pass_to_main2",
                            "Pass until your second main phase (wakes up if an opponent acts or blockers are declared)");
                }
                if (!isMyTurn || phase == PhaseType.MAIN2 || phase == PhaseType.END_OF_TURN) {
                    actionOption(opts, actions, "pass_until_my_turn", "Pass until your next turn (you are asked again if a new "
                            + "spell or ability targets you or your permanents, or a third spell is cast this turn)");
                }
                if (floatAttempts == 0 && hasFloatableMana()) {
                    actionOption(opts, actions, "float_mana", "Tap your untapped mana sources whose only cost is {T} and that "
                            + "deal you no damage, keep the mana in your pool, and choose again");
                }
                actionOption(opts, actions, "loop", "Repeat a sequence of the plays above (you choose the steps, then the "
                        + "number of times; it stops if an opponent responds)");
                String active = game.getPhaseHandler().getPlayerTurn() != null ? game.getPhaseHandler().getPlayerTurn().getName() : "";
                String title = isMyMain ? "Your main phase, the stack is empty: choose a play or pass"
                        : isMyTurn ? "You have priority on your turn: choose a play or pass"
                        : "You have priority on " + active + "'s turn: choose a play or pass";
                JsonObject f = frame("", title, null, opts, 1, 1);
                f.addProperty("is_my_main", isMyMain);
                f.addProperty("stack_size", game.getStack().size());

                List<Integer> picked = choose("choose_action", f);
                if (picked == null) {
                    return super.chooseSpellAbilityToPlay();
                }
                int k = picked.get(0);
                if (k < nPlays) {
                    SpellAbility chosen = options.get(k);
                    // What Forge's AI left on the play while it looked at it (targets, X) is not the pilot's choice. The
                    // targets are chosen as it is cast (playChosenSpellAbility), after its modes.
                    for (SpellAbility cur = chosen; cur != null; cur = cur.getSubAbility()) {
                        if (cur.usesTargeting()) {
                            cur.resetTargets();
                        }
                    }
                    chosen.setXManaCostPaid(null);
                    announceIfNeeded(chosen);
                    actionsTakenThisTurn++;
                    passUntilMyTurn = false;
                    passUntilNextMain = false;
                    passUntilTargetMain = null;
                    forgetPassedStack();
                    failedKeysInState.add(saKey(chosen));
                    if (chosen.isSpell() && chosen.getHostCard() != null) {
                        failedCardIdsInPhase.add(chosen.getHostCard().getId() + ":true");
                    }
                    return Collections.singletonList(chosen);
                }
                String action = actions.get(k - nPlays);
                if ("pass_to_main1".equals(action) || "pass_to_main2".equals(action)) {
                    passUntilNextMain = true;
                    passUntilNextMainTurn = game.getPhaseHandler().getTurn();
                    passUntilTargetMain = "pass_to_main1".equals(action) ? PhaseType.MAIN1 : PhaseType.MAIN2;
                    passUntilNextMainStackId = game.getStack().isEmpty() ? -1 : game.getStack().peek().getId();
                    passedStateKeys.add(lastStateKey);
                    return null;
                }
                if ("pass_until_my_turn".equals(action)) {
                    passUntilMyTurn = true;
                    passUntilTurnNumber = game.getPhaseHandler().getTurn();
                    passUntilOppCastsSnapshot = game.getStack().getSpellsCastThisTurn().size();
                    passUntilTopStackId = game.getStack().isEmpty() ? -1 : game.getStack().peek().getId();
                    passedStateKeys.add(lastStateKey);
                    return null;
                }
                if ("pass_stack".equals(action)) {
                    forgetPassedStack();
                    passStack();
                    passedStateKeys.add(lastStateKey);
                    return null;
                }
                if ("float_mana".equals(action)) {
                    passUntilMyTurn = false;
                    passUntilNextMain = false;
                    passUntilTargetMain = null;
                    int added = floatSafeManaSources(Collections.emptySet());
                    if (added == 0) {
                        passedStateKeys.add(lastStateKey);
                        return null;
                    }
                    // Stay in the SAME phase (do NOT return null, which passes priority and empties the pool!)
                    syncStateKey();
                    forgetPassedStack();
                    failedKeysInState.clear();
                    options = collectPlayableOptions();
                    if (options.isEmpty()) {
                        return null;
                    }
                    continue;
                }
                if ("loop".equals(action)) {
                    passUntilMyTurn = false;
                    passUntilNextMain = false;
                    passUntilTargetMain = null;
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
                if (wokeFromPassUntilMyTurn) {
                    // Stay latched on pass_until_my_turn after declining to respond to a wakeup
                    passUntilTopStackId = game.getStack().isEmpty() ? -1 : game.getStack().peek().getId();
                    passUntilOppCastsSnapshot = game.getStack().getSpellsCastThisTurn().size();
                }
                return null;
            }
            return null;
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseSpellAbilityToPlay fallback: " + e);
            fallback("bridge: chooseSpellAbilityToPlay: " + e);
            return super.chooseSpellAbilityToPlay();
        }
    }

    private static void actionOption(JsonArray opts, List<String> actions, String action, String label) {
        option(opts, label).addProperty("action", action);
        actions.add(action);
    }

    /**
     * Casts or activates the play the pilot chose, in the rules' order: Forge chooses the modes as it casts (the pilot
     * answers), then the pilot chooses each part's targets, then the costs are paid (CR 601.2b-h). Until 2026-12-16 the
     * targets were chosen before the cast, and the modes of a modal spell, made afresh as it was cast, had none: Flame of
     * Anor and Mystic Confluence failed to target after the pilot had chosen their modes and paid for them.
     */
    @Override
    public boolean playChosenSpellAbility(SpellAbility sa) {
        if (bypassLlm() || sa == null || sa.isLandAbility()) {
            return super.playChosenSpellAbility(sa);
        }
        casting = sa.getHostCard();
        givenUp = null;
        try {
            if (!playWithRollback(sa, this::aimChain)) {
                undone = true;
            }
        } finally {
            casting = null;
            givenUp = null;
        }
        return true;
    }

    /**
     * The card being cast by the pilot's play, while it is cast: a choice made while paying for it (delve) is asked only
     * then, and not when Forge works out whether a play could be paid for.
     */
    private Card casting;

    /** In a search: a play could not be made after all and was taken back, since the last question. */
    static boolean undone;

    /** What is spliced onto a spell: Forge's AI added all that it liked of what could be paid for, unasked, until 2026-12-24. */
    @Override
    public List<Card> chooseCardsForSplice(SpellAbility sa, List<Card> cards) {
        if (bypassLlm() || casting == null || inLoop("what to splice")) {
            return super.chooseCardsForSplice(sa, cards);
        }
        List<Card> payable = new ArrayList<>();
        for (Card c : cards) {
            SpellAbility with = sa.copy();
            forge.game.ability.AbilityUtils.addSpliceEffect(with, c);
            with.setActivatingPlayer(player);
            if (ComputerUtilCost.canPayCost(with, player, false)) {
                payable.add(c);
            }
        }
        if (payable.isEmpty()) {
            return List.of();
        }
        List<Card> chosen = pickCards(sa.getHostCard().getName(), "Splice: reveal any number of these cards, pay their splice costs too and "
                + "add their effects to the spell; they stay in your hand", null, payable, 0, payable.size(), false);
        return chosen == null ? List.of() : chosen;
    }

    /** Delve: which cards of the graveyard pay for generic mana, and how many (the rest is paid with mana). */
    @Override
    public CardCollectionView chooseCardsToDelve(int genericAmount, CardCollection grave) {
        // of a copy: Forge's AI takes what it would exile out of the list, and until 2026-12-23 the pilot was offered the rest
        CardCollectionView ai = super.chooseCardsToDelve(genericAmount, grave == null ? null : new CardCollection(grave));
        if (bypassLlm() || casting == null || grave == null || grave.isEmpty() || genericAmount <= 0
                || inLoop("the cards to delve")) {
            return ai;
        }
        int most = Math.min(grave.size(), genericAmount);
        try {
            List<Card> chosen = pickCards(casting.getName(), "Delve: exile up to " + most + " card(s) from your graveyard, each "
                    + "paying {1}", "The generic mana you do not delve is paid with mana; Forge's AI would exile " + ai.size() + ".",
                    grave, 0, most, false);
            if (chosen != null) {
                return new CardCollection(chosen);
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseCardsToDelve fallback: " + e);
            fallback("bridge: chooseCardsToDelve: " + e);
        }
        return ai;
    }

    /**
     * Convoke, improvise, waterbend: which creatures or artifacts are tapped to pay, and how many. Forge's AI chose them until
     * 2026-12-24, after the lands, and kept its likely blockers out, so that a spell they could pay for was not offered.
     */
    @Override
    public Map<Card, ManaCostShard> chooseCardsForConvokeOrImprovise(SpellAbility sa, ManaCost cost, CardCollectionView untapped, boolean artifacts,
                                                                     boolean creatures, Integer most) {
        if (bypassLlm() || casting != null && inLoop("what to tap for the cost")) {
            return super.chooseCardsForConvokeOrImprovise(sa, cost, untapped, artifacts, creatures, most);
        }
        boolean colors = creatures && !artifacts;
        int limit = most != null ? most : Integer.MAX_VALUE;
        if (casting == null) { // could it be paid for? With everything that does not make mana anyway
            return tapped(cost, CardLists.filter(untapped, c -> c.getManaAbilities().stream().noneMatch(SpellAbility::canPlay)), colors, limit);
        }
        int max = Math.min(limit, tapped(cost, untapped, colors, limit).size());
        if (max == 0) {
            return new HashMap<>();
        }
        try {
            String how = colors ? "Convoke: tap up to " + max + " of your creatures, each paying {1} or one mana of its color"
                    : (creatures ? "Tap up to " + max + " of your artifacts and creatures" : "Improvise: tap up to " + max + " of your artifacts") + ", each paying {1}";
            List<Card> chosen = pickCards(casting.getName(), how, "The cost is " + cost + ". What you do not pay this way is paid with mana, of which you "
                    + "can make about " + ComputerUtilMana.getAvailableManaEstimate(player, true) + "; if that is too little, the spell is not cast.",
                    untapped, 0, max, false);
            if (chosen != null) {
                return tapped(cost, chosen, colors, limit);
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseCardsForConvokeOrImprovise fallback: " + e);
            fallback("bridge: chooseCardsForConvokeOrImprovise: " + e);
        }
        return super.chooseCardsForConvokeOrImprovise(sa, cost, untapped, artifacts, creatures, most);
    }

    /** What each of these pays: colored mana first, as many of them as can, and {1} with the others. */
    private static Map<Card, ManaCostShard> tapped(ManaCost cost, Iterable<Card> cards, boolean colors, int most) {
        List<ManaCostShard> colored = new ArrayList<>();
        if (colors) {
            for (ManaCostShard shard : cost) {
                if (!shard.isSnow() && !shard.isColorless() && shard.getColorMask() != 0) {
                    colored.add(shard);
                }
            }
        }
        Card[] payer = new Card[colored.size()];
        List<Card> others = new ArrayList<>();
        int paying = 0;
        for (Card c : cards) {
            if (paying < most && pays(c, colored, payer, new HashSet<>())) {
                paying++;
            } else {
                others.add(c);
            }
        }
        Map<Card, ManaCostShard> pays = new LinkedHashMap<>();
        for (int i = 0; i < payer.length; i++) {
            if (payer[i] != null) {
                pays.put(payer[i], colored.get(i));
            }
        }
        others.stream().limit(Math.max(0, Math.min(cost.getGenericCost(), most - paying))).forEach(c -> pays.put(c, ManaCostShard.GENERIC));
        return pays;
    }

    /** Finds a colored mana for a card to pay, moving those that pay already to others they can pay. */
    private static boolean pays(Card c, List<ManaCostShard> colored, Card[] payer, Set<Integer> tried) {
        for (int i = 0; i < payer.length; i++) {
            if ((c.getColor().getColor() & colored.get(i).getColorMask()) != 0 && tried.add(i)
                    && (payer[i] == null || pays(payer[i], colored, payer, tried))) {
                payer[i] = c;
                return true;
            }
        }
        return false;
    }

    /** Whether some part of the ability (or of the ability a trigger wraps) has targets. */
    private static boolean chainTargets(SpellAbility sa) {
        for (SpellAbility cur = unwrap(sa); cur != null; cur = cur.getSubAbility()) {
            if (cur.usesTargeting()) {
                return true;
            }
        }
        return false;
    }

    private static SpellAbility unwrap(SpellAbility sa) {
        return sa instanceof WrappedAbility wa && wa.getWrappedAbility() != null ? wa.getWrappedAbility() : sa;
    }

    /**
     * The targets of each part of an ability that has none yet: the root, each mode (a part of its own once chosen) and
     * each sub-ability. A part that another player aims ("TargetingPlayer") is that player's to aim. False when a part
     * cannot have the targets it needs.
     */
    private boolean aimChain(SpellAbility root) {
        for (SpellAbility cur = unwrap(root); cur != null; cur = cur.getSubAbility()) {
            if (!cur.usesTargeting() || !cur.getTargets().isEmpty()) {
                continue;
            }
            cur.setActivatingPlayer(player);
            if (cur.hasParam("TargetingPlayer")) {
                PlayerCollection choosers = AbilityUtils.getDefinedPlayers(cur.getHostCard(), cur.getParam("TargetingPlayer"), cur);
                Player chooser = choosers.size() == 1 ? choosers.get(0)
                        : chooseSingleEntityForEffect(choosers, null, cur, "Choose the player who chooses the targets", false, null, null);
                if (chooser == null) {
                    return false;
                }
                cur.setTargetingPlayer(chooser);
                if (!chooser.getController().chooseTargetsFor(cur)) {
                    return false;
                }
            } else if (!chooseTargetsFor(cur)) {
                return false;
            }
        }
        return true;
    }

    /**
     * A triggered ability of this seat, as it goes on the stack (or resolves, a static trigger): the pilot chooses its
     * modes and the targets of each part. Until 2026-12-16 Forge's AI aimed them all (Venser's bounce, Waterdeep
     * Prodigy's card, the targets of doubled triggers), a modal trigger lost the targets of the modes the pilot chose,
     * and the AI could veto an optional static trigger before the pilot was asked about it. An ability with nothing to
     * aim is readied by Forge, which does no more than that when the ability must go on the stack.
     */
    @Override
    protected boolean prepareSingleSa(Card host, SpellAbility sa, boolean isMandatory) {
        if (bypassLlm()) {
            return super.prepareSingleSa(host, sa, isMandatory);
        }
        if (sa.getApi() != ApiType.Charm && !chainTargets(sa)) {
            return super.prepareSingleSa(host, sa, true);
        }
        if (inLoop("the modes and targets of a trigger")) {
            return super.prepareSingleSa(host, sa, isMandatory);
        }
        try {
            if (sa.getApi() == ApiType.Charm && !CharmEffect.makeChoices(sa)) {
                return false;
            }
            return aimChain(sa);
        } catch (RuntimeException e) {
            System.err.println("[fcsim-bridge] prepareSingleSa fallback: " + e);
            fallback("bridge: prepareSingleSa: " + e);
            return super.prepareSingleSa(host, sa, isMandatory);
        }
    }

    /** An ability resolved without the stack (a replacement effect's, an opening hand's): the pilot aims it. */
    @Override
    public void playSpellAbilityNoStack(SpellAbility effectSA, boolean canSetupTargets) {
        if (bypassLlm() || !canSetupTargets || !chainTargets(effectSA) || inLoop("the targets of an ability without the stack")) {
            super.playSpellAbilityNoStack(effectSA, canSetupTargets);
            return;
        }
        for (SpellAbility cur = unwrap(effectSA); cur != null; cur = cur.getSubAbility()) {
            if (cur.usesTargeting()) {
                cur.resetTargets(); // the ability is the card's own, and may keep the targets of its last use
            }
        }
        aimChain(effectSA);
        ComputerUtil.playNoStack(player, effectSA, game, true);
    }

    /**
     * A loop is two more questions: the steps, in order, from the plays on offer (a play may come more than once), then
     * how many times. Safe {T} mana is floated before each pass through the steps. Null when no loop was started.
     */
    private List<SpellAbility> startLoop(List<SpellAbility> options) {
        JsonArray opts = new JsonArray();
        playOptions(opts, options, player);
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
        if (bypassLlm() || !player.equals(attackingPlayer)) {
            super.declareAttackers(attackingPlayer, combat);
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
            seat.autoPasses++;
            return;
        }

        try {
            // One group per creature: not attacking, or each defender it may attack. A creature that must attack (goad,
            // "attacks each combat if able") is offered only the choices that break the fewest of its own requirements; a
            // defender behind an attack cost stays on offer, since a requirement never obliges paying one.
            AttackConstraints constraints = combat.getAttackConstraints();
            JsonArray groups = new JsonArray();
            JsonArray opts = new JsonArray();
            List<List<Card>> optAttackers = new ArrayList<>();
            List<GameEntity> optDefender = new ArrayList<>();
            List<List<Card>> batches = batches(legalAttackers, c -> {
                AttackRequirement own = constraints.getRequirements().get(c);
                return own != null && own.hasRequirement();
            });
            for (List<Card> batch : batches) {
                Card c = batch.get(0);
                int g = groups.size();
                JsonObject grp = new JsonObject();
                grp.addProperty("group", g);
                grp.addProperty("label", batchLabel(batch));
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
                        o.addProperty("attack_cost", cost.toSimpleString() + (batch.size() > 1 ? " for each" : ""));
                    }
                    optAttackers.add(batch);
                    optDefender.add(d);
                }
            }
            tellApart(groups, firsts(batches));
            // Rules across creatures ("no more than one creature can attack each combat", "can't attack alone") are said
            // up front, since each creature is a choice of its own, and an attack that still breaks one is asked again with
            // Forge's reason. Handing it to Forge's AI instead played 6 combats in one game of the 2026-12-19 Sonnet suite.
            String rules = attackRules(constraints);
            String err = null;
            for (int ask = 0; ask <= COMBAT_REASKS; ask++) {
                String again = err == null ? null : "Your last answer, " + StateSerializer.clip(declared(combat), 1500)
                        + ", was not allowed: " + err + " Choose again.";
                undone |= err != null;
                combat.clearAttackers();
                JsonObject f = frame("", "Declare attackers: one choice for each creature that can attack",
                        joined(rules, again), opts, groups.size(), groups.size());
                f.add("groups", groups);
                List<Integer> picked = choose("declare_attackers", f);
                if (picked == null) {
                    super.declareAttackers(attackingPlayer, combat);
                    return;
                }
                for (int i : picked) {
                    if (optDefender.get(i) != null) {
                        for (Card c : optAttackers.get(i)) {
                            combat.addAttacker(c, optDefender.get(i));
                        }
                    }
                }
                err = attackError(combat);
                if (err == null) {
                    return;
                }
            }
            combat.clearAttackers();
            fallback("bridge: declare_attackers: " + err);
            super.declareAttackers(attackingPlayer, combat);
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] declareAttackers fallback: " + e);
            fallback("bridge: declareAttackers: " + e);
            super.declareAttackers(attackingPlayer, combat);
        }
    }

    /** How many times a combat Forge refuses as a whole is put back to the pilot, with Forge's reason, before Forge's AI declares it. */
    static final int COMBAT_REASKS = 2;

    private static String joined(String a, String b) {
        return a == null ? b : b == null ? a : a + " " + b;
    }

    private static String plural(int n, String one) {
        return n + " " + one + (n == 1 ? "" : "s");
    }

    /** The rules across this combat's attackers, in Forge's words, or null when there are none. */
    private static String attackRules(AttackConstraints constraints) {
        List<String> rules = new ArrayList<>();
        GlobalAttackRestrictions global = constraints.getGlobalRestrictions();
        if (global.getMax() != null) {
            rules.add("No more than " + plural(global.getMax(), "creature") + " can attack this combat.");
        }
        for (Map.Entry<GameEntity, Integer> e : global.getDefenderMax().entrySet()) {
            rules.add("No more than " + plural(e.getValue(), "creature") + " can attack " + e.getKey().getName() + ".");
        }
        for (Map.Entry<Card, AttackRestriction> e : constraints.getRestrictions().entrySet()) {
            for (AttackRestrictionType t : e.getValue().getTypes()) {
                String keyword = e.getValue().getKeyword(t);
                if (keyword != null) {
                    rules.add(keyword.replace("CARDNAME", e.getKey().getName()));
                }
            }
        }
        return rules.isEmpty() ? null : String.join(" ", rules);
    }

    /** Why Forge refuses this attack as a whole, or null when it is legal. */
    static String attackError(Combat combat) {
        if (CombatUtil.validateAttackers(combat)) {
            return null;
        }
        AttackConstraints constraints = combat.getAttackConstraints();
        Map<Card, GameEntity> attackers = combat.getAttackersAndDefenders();
        if (constraints.countViolations(attackers) != -1) {
            return "creatures that must attack if able (goaded, or \"attacks each combat if able\") were held back: an attack must "
                    + "break as few of those requirements as it can.";
        }
        GlobalAttackRestrictions global = constraints.getGlobalRestrictions();
        if (global.getMax() != null && attackers.size() > global.getMax()) {
            return "no more than " + plural(global.getMax(), "creature") + " can attack this combat.";
        }
        for (Map.Entry<GameEntity, Integer> e : global.getDefenderMax().entrySet()) {
            long n = attackers.values().stream().filter(d -> d == e.getKey()).count();
            if (n > e.getValue()) {
                return "no more than " + plural(e.getValue(), "creature") + " can attack " + e.getKey().getName() + ".";
            }
        }
        for (Card c : attackers.keySet()) {
            AttackRestriction r = constraints.getRestrictions().get(c);
            if (r != null) {
                for (AttackRestrictionType t : r.getViolation(attackers)) {
                    String keyword = r.getKeyword(t);
                    return keyword != null ? keyword.replace("CARDNAME", c.getName()) : c.getName() + " can't attack with the others.";
                }
            }
        }
        return "the attack breaks a rule across creatures.";
    }

    private static String declared(Combat combat) {
        List<String> out = new ArrayList<>();
        for (Map.Entry<Card, GameEntity> e : combat.getAttackersAndDefenders().entrySet()) {
            out.add(e.getKey().getName() + " attacks " + e.getValue().getName());
        }
        return out.isEmpty() ? "no attack" : String.join(", ", out);
    }

    /** The rules across this combat's blockers, in Forge's words, or null when there are none. */
    private static String blockRules(Player defender, List<Card> blockers) {
        List<String> rules = new ArrayList<>();
        int max = StaticAbilityBlockRestrict.blockRestrictNum(defender);
        if (max != Integer.MAX_VALUE) {
            rules.add("No more than " + plural(max, "creature") + " can block this combat.");
        }
        for (Card b : blockers) {
            for (String keyword : List.of("CARDNAME can't attack or block alone.", "CARDNAME can't block alone.",
                    "CARDNAME can't block unless at least two other creatures block.",
                    "CARDNAME can't block unless a creature with greater power also blocks.")) {
                if (b.hasKeyword(keyword)) {
                    rules.add(keyword.replace("CARDNAME", b.getName()));
                }
            }
        }
        return rules.isEmpty() ? null : String.join(" ", rules);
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
        if (bypassLlm() || !player.equals(defender)) {
            super.declareBlockers(defender, combat);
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
            seat.autoPasses++;
            return;
        }

        try {
            // One group per creature that can block: not blocking, or each attacker it can block. Attackers alike are one
            // option when there are many, and the blockers that choose it take different ones.
            JsonArray groups = new JsonArray();
            JsonArray opts = new JsonArray();
            List<List<Card>> optBlockers = new ArrayList<>();
            List<List<Card>> optAttackers = new ArrayList<>();
            List<List<Card>> attackerKinds = new ArrayList<>();
            if (incoming.size() <= MAX_LISTED_CREATURES) {
                incoming.forEach(a -> attackerKinds.add(List.of(a)));
            } else {
                for (GameEntity def : combat.getDefendersControlledBy(defender)) {
                    attackerKinds.addAll(kinds(combat.getAttackersOf(def), a -> combat.isBlocked(a)));
                }
            }
            List<String> eachKind = apart(attackerKinds.stream().map(k -> creatureLabel(k.get(0))).toList(), firsts(attackerKinds), null);
            // Attackers nothing tells apart get a number: two blockers on one of them is another defence than one on each. Until
            // 2026-12-24 both read the same, and a search that tries every defence tried only the first.
            Map<String, Integer> times = new HashMap<>(), nth = new HashMap<>();
            List<String> names = new ArrayList<>();
            for (int k = 0; k < attackerKinds.size(); k++) {
                Card a = attackerKinds.get(k).get(0);
                names.add(a.getController().getName() + "'s " + creatureLabel(a) + eachKind.get(k));
                times.merge(names.get(k), 1, Integer::sum);
            }
            for (int k = 0; k < names.size(); k++) {
                String name = names.get(k);
                if (times.get(name) > 1) {
                    names.set(k, name + " #" + nth.merge(name, 1, Integer::sum));
                }
            }
            for (List<Card> batch : batches(eligibleBlockers, b -> false)) {
                Card b = batch.get(0);
                int g = groups.size();
                JsonObject grp = new JsonObject();
                grp.addProperty("group", g);
                grp.addProperty("label", batchLabel(batch));
                grp.addProperty("id", b.getId());
                groups.add(grp);
                option(opts, "Don't block").addProperty("group", g);
                optBlockers.add(batch);
                optAttackers.add(null);
                for (List<Card> kind : attackerKinds) {
                    Card a = kind.get(0);
                    if (!CombatUtil.canBlock(a, b, combat)) {
                        continue;
                    }
                    GameEntity target = combat.getDefenderByAttacker(a);
                    String at = target == null ? "" : target.equals(defender) ? " (attacking you)" : " (attacking " + target.getName() + ")";
                    String alike = kind.size() > 1 ? ", one of " + kind.size() + " alike (each blocker takes another)" : "";
                    JsonObject o = option(opts, "Block " + names.get(attackerKinds.indexOf(kind)) + at + alike);
                    o.addProperty("group", g);
                    o.addProperty("attacker_id", a.getId());
                    int need = CombatUtil.getMinNumBlockersForAttacker(a, defender);
                    if (need > 1) {
                        o.addProperty("blockers_needed", need);
                    }
                    optBlockers.add(batch);
                    optAttackers.add(kind);
                }
            }
            tellApart(groups, firsts(batches(eligibleBlockers, b -> false)));
            // As for attackers: the rules across blockers are said up front, and a block Forge refuses ("no more than one
            // creature can block each combat", too few blockers for menace, a creature that must block) is asked again.
            String rules = blockRules(defender, eligibleBlockers);
            String err = null;
            String last = null;
            for (int ask = 0; ask <= COMBAT_REASKS; ask++) {
                String again = err == null ? null : "Your last answer, " + last + ", was not allowed: " + err + " Choose again.";
                undone |= err != null; // for a search, a block that is not allowed is none
                JsonObject f = frame("", "Declare blockers: one choice for each creature that can block",
                        joined(rules, again), opts, groups.size(), groups.size());
                f.add("groups", groups);
                List<Integer> picked = choose("declare_blockers", f);
                if (picked == null) {
                    super.declareBlockers(defender, combat);
                    return;
                }
                List<String> blocks = new ArrayList<>();
                Map<List<Card>, Integer> taken = new java.util.IdentityHashMap<>(); // blockers so far on each kind of attacker
                for (int i : picked) {
                    List<Card> kind = optAttackers.get(i);
                    if (kind == null) {
                        continue;
                    }
                    int need = Math.max(1, CombatUtil.getMinNumBlockersForAttacker(kind.get(0), defender));
                    for (Card b : optBlockers.get(i)) {
                        int n = taken.merge(kind, 1, Integer::sum) - 1;
                        combat.addBlocker(kind.get(n / need % kind.size()), b);
                    }
                    blocks.add(batchLabel(optBlockers.get(i)) + " blocks " + StateSerializer.knownName(kind.get(0), player));
                }
                last = blocks.isEmpty() ? "no blocks" : StateSerializer.clip(String.join(", ", blocks), 1500);
                err = CombatUtil.validateBlocks(combat, defender);
                if (err == null) {
                    return;
                }
                for (Card b : eligibleBlockers) {
                    combat.undoBlockingAssignment(b);
                }
            }
            fallback("bridge: declare_blockers: " + err);
            super.declareBlockers(defender, combat);
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] declareBlockers fallback: " + e);
            fallback("bridge: declareBlockers: " + e);
            super.declareBlockers(defender, combat);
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
            sa = withOptionalCosts(sa);
            for (SpellAbility cur = sa; cur != null; cur = cur.getSubAbility()) {
                cur.setActivatingPlayer(player);
                if (cur.usesTargeting()) {
                    cur.resetTargets(); // the card's own spell may keep the targets Forge's AI gave it while looking at it
                }
            }
            // Modal (Charm) spells (e.g. Savage Beating, Will of the Jeskai, Flame of Anor) MUST choose modes
            // before ComputerUtil.playStack(), otherwise they resolve with zero chosen modes as a no-op!
            for (SpellAbility cur = sa; cur != null; cur = cur.getSubAbility()) {
                if (cur.getApi() == ApiType.Charm) {
                    if (!CharmEffect.makeChoices(cur)) {
                        dropped("no modes chosen: " + sa.getHostCard().getName());
                        return false;
                    }
                }
            }
            announceIfNeeded(sa);
            if (!aimChain(sa)) {
                dropped("no legal targets: " + sa.getHostCard().getName());
                return false;
            }
            boolean canPay = ComputerUtilCost.canPayCost(sa, player, false);
            if (!canPay) {
                dropped("cost unpayable: " + sa.getHostCard().getName() + unpayable(sa));
                return false;
            }
            boolean ok;
            casting = sa.getHostCard();
            try {
                ok = ComputerUtil.playStack(sa, player, game);
            } finally {
                casting = null;
            }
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

    /** What mana a play costs, worked out without leaving a mark on what would be sacrificed for it. */
    private ManaCostBeingPaid priceOf(SpellAbility sa) {
        ManaCostBeingPaid price = ComputerUtilMana.calculateManaCost(sa.getPayCosts(), sa, player, true, 0, false);
        CostPayment.handleOfferings(sa, true, false);
        return price;
    }

    /** The mana a cast costs now, as Forge charges it: its cost or alternative cost with every increase and reduction. */
    private String costNow(SpellAbility sa) {
        ManaCostBeingPaid due = priceOf(sa);
        return due.isPaid() ? "{0}" : due.toString();
    }

    /**
     * What Forge makes a cast cost and which part of it can't be paid, for the record of a dropped cast. A dropped cast
     * of Surge to Victory's free Time Warp copies took a game replay to explain (God-Pharaoh's Statue's {2}).
     */
    private String unpayable(SpellAbility sa) {
        try {
            boolean mana = ComputerUtilMana.canPayManaCost(sa, player, 0, false);
            boolean other = CostPayment.canPayAdditionalCosts(sa.getPayCosts(), sa, false, player);
            return " (costs " + costNow(sa) + (mana ? "" : "; the mana can't be paid")
                    + (other ? "" : "; a cost other than mana can't be paid") + (mana && other ? "; Forge's AI check refused it" : "") + ")";
        } catch (Exception e) {
            return " (" + e + ")";
        }
    }

    /**
     * The legal targets of a part of an ability, passing the filter: the spells and abilities on the stack for a part that
     * can target only those (counterspells), else the players and cards Forge lists (which include spells on the stack
     * for "target spell or permanent").
     */
    private List<GameObject> targetCandidates(SpellAbility sa, Predicate<GameObject> filter) {
        TargetRestrictions tgt = sa.getTargetRestrictions();
        List<GameObject> out = new ArrayList<>();
        if (tgt == null) {
            return out;
        }
        if (onlyStackTargets(tgt)) {
            for (SpellAbilityStackInstance si : getLegalStackTargets(sa)) {
                if (filter == null || filter.test(si.getSpellAbility())) {
                    out.add(si.getSpellAbility());
                }
            }
        } else {
            for (GameEntity ge : tgt.getAllCandidates(sa, false)) {
                if (filter == null || filter.test(ge)) {
                    out.add(ge);
                }
            }
        }
        return out;
    }

    /** A target as an option: a spell or ability on the stack, a player, or a card where it is. */
    private void targetOption(JsonArray opts, GameObject o) {
        if (o instanceof SpellAbility tsa) {
            for (SpellAbilityStackInstance si : game.getStack()) {
                if (si.getSpellAbility() == tsa) {
                    stackOption(opts, si);
                    return;
                }
            }
            option(opts, tsa.getHostCard() != null ? tsa.getHostCard().getName() : "ability").addProperty("text",
                    StateSerializer.clip(tsa.getStackDescription(), 220));
        } else if (o instanceof GameEntity ge) {
            entityOption(opts, ge);
        }
    }

    /**
     * The pilot's targets, min to max of the candidates (interchangeable cards grouped), those in `current` marked; in
     * the order chosen. Null when there is no answer (counted).
     */
    private List<GameObject> pickTargets(SpellAbility sa, String title, List<GameObject> cands, int min, int max,
                                         Collection<GameObject> current) {
        List<List<GameObject>> groups = groupSame(cands);
        JsonArray opts = new JsonArray();
        for (List<GameObject> g : groups) {
            targetOption(opts, g.get(0));
            if (current != null && g.stream().anyMatch(current::contains)) {
                opts.get(opts.size() - 1).getAsJsonObject().addProperty("current_target", true);
            }
        }
        tellApart(opts, firsts(groups));
        List<Integer> picked = choose("choose_targets", withCopies(targetFrame(sa, title, opts, min, max), groups));
        return picked == null ? null : expand(picked, groups);
    }

    /**
     * The targets of one part of an ability. The pilot chooses them unless the legal ones are no more than the part
     * needs; and for an amount divided among them (Ral's -2, Fiery Confluence's damage), how much each one gets.
     * Until 2026-12-16 divided amounts were left to Forge's AI, targets and all.
     */
    @Override
    public boolean chooseTargetsFor(SpellAbility sa) {
        if (bypassLlm() || sa == null || !sa.usesTargeting() || sa.getTargetRestrictions() == null) {
            return super.chooseTargetsFor(sa);
        }
        try {
            TargetRestrictions tgt = sa.getTargetRestrictions();
            int min = tgt.getMinTargets(sa.getHostCard(), sa);
            int max = tgt.getMaxTargets(sa.getHostCard(), sa);
            sa.clearTargets(); // and, for a divided amount, works it out
            if (sa.isDividedAsYouChoose() && sa.getDividedValue() != null) {
                max = Math.min(max, Math.max(1, sa.getDividedValue())); // at least one to each target
            }
            List<GameObject> cands = targetCandidates(sa, null);
            if (sa.getHostCard().equals(casting) && max == 1 && !chainTargets(sa.getSubAbility()) && !sa.isTrigger() && pricedByTarget(sa.getRootAbility())) {
                cands = payableTargets(sa, cands);
            }
            if (cands.size() < min) {
                return false;
            }
            List<GameObject> picked = cands.size() <= min ? cands : pickTargets(sa, null, cands, min, max, null);
            if (picked == null) {
                return super.chooseTargetsFor(sa);
            }
            for (GameObject o : picked) {
                // each was legal alone; a rule across targets (different controllers, names) is checked as they are added
                if (!sa.canTarget(o)) {
                    sa.clearTargets();
                    fallback("bridge: choose_targets: a target broke a rule across the targets of " + sourceName(sa));
                    return super.chooseTargetsFor(sa);
                }
                sa.getTargets().add(o);
            }
            if (sa.isDividedAsYouChoose() && !picked.isEmpty() && !divideAmong(sa, picked, sa.getDividedValue())) {
                sa.clearTargets();
                return super.chooseTargetsFor(sa);
            }
            return true;
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseTargetsFor fallback: " + e);
            fallback("bridge: chooseTargetsFor: " + e);
        }
        return super.chooseTargetsFor(sa);
    }

    /**
     * An amount divided among the chosen targets, at least one each (CR 601.2d): the pilot says what each target but the
     * last gets, and the last gets the rest. False when there is no answer (counted).
     */
    private boolean divideAmong(SpellAbility sa, List<GameObject> targets, Integer total) {
        if (total == null) {
            return false;
        }
        int left = total;
        for (int i = 0; i < targets.size(); i++) {
            GameObject t = targets.get(i);
            int after = targets.size() - 1 - i;
            int amount = left - after;
            if (after > 0 && amount > 1) {
                String what = t instanceof GameEntity ge ? entityLabel(ge) : String.valueOf(t);
                Integer v = chooseNumberIn(sourceName(sa), "Divide " + total + ": how much goes to " + what
                        + " (" + left + " left for it and the " + after + " target(s) after it)", spellText(sa), 1, amount);
                if (v == null) {
                    return false;
                }
                amount = v;
            }
            sa.addDividedAllocation(t, amount);
            left -= amount;
        }
        return true;
    }

    private static JsonObject targetFrame(SpellAbility sa, String prefix, JsonArray opts, int min, int max) {
        // until 2026-12-19 a triggered ability's targets came with no text (Venser, Shaper Savant: 34 options, no word of
        // what happens to the one chosen)
        String desc = spellText(sa);
        return frame(sourceName(sa), prefix != null ? prefix : "Choose targets", desc, opts, min, max);
    }

    /** Modes to choose from, and how many at most. */
    private record Modes(List<AbilitySub> modes, int most) { }

    /** Of modes that cost more mana (spree, tiered, escalate), those that can be paid for in some allowed choice. Until
     *  2026-12-25 all of them were offered, and a choice that was too dear took the whole cast back. */
    private Modes payableModes(SpellAbility sa, List<AbilitySub> possible, int min, int num) {
        boolean priced = sa.getHostCard().hasKeyword(Keyword.ESCALATE) || possible.stream().anyMatch(m -> m.hasParam("ModeCost"));
        if (!priced || sa.isCopied() || possible.size() > 6) {
            return new Modes(possible, num);
        }
        Set<AbilitySub> some = new HashSet<>();
        int most = 0;
        for (int set = 1; set < 1 << possible.size(); set++) {
            if (Integer.bitCount(set) < min || Integer.bitCount(set) > num) {
                continue;
            }
            List<AbilitySub> chosen = new ArrayList<>();
            for (int i = 0; i < possible.size(); i++) {
                if ((set >> i & 1) == 1) {
                    chosen.add(possible.get(i));
                }
            }
            SpellAbility tried = sa.copy(player);
            tried.setSubAbility(null);
            CharmEffect.chainAbilities(tried, new ArrayList<>(chosen));
            if (ComputerUtilCost.canPayCost(tried, player, false)) {
                some.addAll(chosen);
                most = Math.max(most, chosen.size());
            }
        }
        return new Modes(possible.stream().filter(some::contains).toList(), most);
    }

    /** Whether the play cannot be made because there is no mode with a target that can be paid for, or no X: Red Elemental
     *  Blast was offered with nothing blue in sight, and Gogo's {X}{X} (X can't be 0) with one land, until 2026-12-25. */
    private boolean lacksModeOrX(SpellAbility sa) {
        if (choosesX(sa)) {
            return valuesOfX(sa).isEmpty();
        }
        if (sa.getApi() != ApiType.Charm || sa.hasParam("CanRepeatModes") || sa.hasParam("Optional")) {
            return false;
        }
        String num = sa.getParamOrDefault("CharmNum", "1");
        int most = AbilityUtils.calculateAmount(sa.getHostCard(), num, sa);
        int least = AbilityUtils.calculateAmount(sa.getHostCard(), sa.getParamOrDefault("MinCharmNum", num), sa);
        List<AbilitySub> possible = CharmEffect.makePossibleOptions(sa);
        return least > 0 && (possible.size() < least || payableModes(sa, possible, least, most).modes().isEmpty());
    }

    /** Whether a play can be paid for, with some target where they set its price. */
    private boolean payableInSomeWay(SpellAbility sa) {
        if (sa.isEmerge() || sa.isOffering()) {
            Set<String> tried = new HashSet<>();
            try {
                return player.getCardsIn(ZoneType.Battlefield).stream().filter(c -> tried.add(sameKey(c))).anyMatch(c -> {
                    givenUp = c;
                    return ComputerUtilCost.canPayCost(sa, player, false);
                });
            } finally {
                givenUp = null;
            }
        }
        if (!pricedByTarget(sa)) {
            return ComputerUtilCost.canPayCost(sa, player, false) || paysAsItIsCast(sa);
        }
        List<SpellAbility> ways = new ArrayList<>();
        if (sa.getApi() == ApiType.Charm) {
            for (AbilitySub mode : CharmEffect.makePossibleOptions(sa)) {
                SpellAbility tried = sa.copy(player);
                tried.setSubAbility(null);
                CharmEffect.chainAbilities(tried, new ArrayList<>(List.of(mode)));
                ways.add(tried);
            }
        } else {
            ways.add(sa);
        }
        for (SpellAbility way : ways) {
            boolean aims = false;
            for (SpellAbility part = way; part != null; part = part.getSubAbility()) {
                part.setActivatingPlayer(player);
                if (part.usesTargeting()) {
                    aims |= part.getTargetRestrictions().getMinTargets(part.getHostCard(), part) > 0;
                    if (!payableTargets(part, targetCandidates(part, null)).isEmpty()) {
                        return true;
                    }
                }
            }
            if (!aims && (ComputerUtilCost.canPayCost(way, player, false) || paysAsItIsCast(way))) {
                return true;
            }
        }
        return false;
    }

    /** Whether what a play costs depends on its targets: Belt of Giant Strength equips a creature of power 10 for nothing, and to
     *  aim at Charix costs {2} more. Until 2026-12-25 the first was offered only to one who could pay the full price, and the
     *  second to one who could not, whose play was then taken back. */
    private boolean pricedByTarget(SpellAbility sa) {
        if (sa.getApi() != ApiType.Charm && !chainTargets(sa)) {
            return false;
        }
        if (sa.hasParam("ReduceCost") && sa.getSVar(sa.getParam("ReduceCost")).contains("Targeted")) {
            return true;
        }
        CardCollection pricing = new CardCollection(game.getCardsIn(List.of(ZoneType.Battlefield, ZoneType.Stack, ZoneType.Command)));
        pricing.add(sa.getHostCard());
        return pricing.stream().anyMatch(c -> c.getStaticAbilities().stream().anyMatch(st ->
                (st.checkMode(StaticAbilityMode.ReduceCost) || st.checkMode(StaticAbilityMode.RaiseCost))
                        && (st.hasParam("ValidTarget") || st.hasParam("UnlessValidTarget") || st.getSVar(st.getParamOrDefault("Amount", "")).contains("Targeted"))));
    }

    /** Those of the targets with one of which the play can be paid for. */
    private List<GameObject> payableTargets(SpellAbility part, List<GameObject> targets) {
        TargetChoices before = part.getTargets();
        List<GameObject> payable = new ArrayList<>();
        try {
            for (GameObject target : targets) {
                part.setTargets(new TargetChoices());
                part.getTargets().add(target);
                SpellAbility play = part.getRootAbility();
                if (ComputerUtilCost.canPayCost(play, player, false) || paysAsItIsCast(play)) {
                    payable.add(target);
                }
            }
        } finally {
            part.setTargets(before);
        }
        return payable;
    }

    /** Of a later target's description: it says something of the earlier ones, of X, or of what is known only as it resolves. */
    private static final Pattern SEEN_LATER = Pattern.compile("Target|Remembered|Chosen|Imprinted|Triggered|Defined|(EQ|LE|GE|LT|GT|NE)\\D");

    /** Whether a later part of the play needs a target and there is none: Judge Unworthy scries first and then damages an
     *  attacking or blocking creature. It was offered in the main phase until 2026-12-25. */
    private boolean lacksLaterTarget(SpellAbility sa) {
        for (SpellAbility part = sa.getSubAbility(); part != null; part = part.getSubAbility()) {
            TargetRestrictions tgt = part.usesTargeting() ? part.getTargetRestrictions() : null;
            if (tgt == null || part.hasParam("TargetingPlayer") || !part.getParamOrDefault("TargetMin", "1").matches("[1-9]\\d*")
                    || part.getMapParams().entrySet().stream().anyMatch(p -> p.getKey().startsWith("Targets"))
                    || SEEN_LATER.matcher(String.join(",", tgt.getValidTgts())).find()) {
                continue;
            }
            part.setActivatingPlayer(player);
            if (onlyStackTargets(tgt) ? getLegalStackTargets(part).isEmpty() : tgt.getAllCandidates(part, false).isEmpty()) {
                return true;
            }
        }
        return false;
    }

    @Override
    public List<AbilitySub> chooseModeForAbility(SpellAbility sa, List<AbilitySub> possible, int min, int num, boolean allowRepeat) {
        if (!bypassLlm() && possible != null) {
            Modes payable = payableModes(sa, possible, min, num);
            if (!payable.modes().isEmpty()) {
                possible = payable.modes();
                num = payable.most();
            }
        }
        if (!bypassLlm() && forced(possible, min) && !allowRepeat) {
            return new ArrayList<>(possible); // "choose both" went to Forge's AI, which chose none, until 2026-12-25: Go Nuts! with teamwork did nothing
        }
        if (bypassLlm() || possible == null || possible.isEmpty()) {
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
        if (!bypassLlm() && forced(sourceList, min) && !isOptional) {
            return new CardCollection(sourceList);
        }
        if (bypassLlm() || sourceList == null || sourceList.isEmpty() || inLoop("cards for an effect")) {
            return super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
        }
        try {
            String t = title != null && !title.isEmpty() ? title : "Choose cards";
            List<Card> chosen = pickCards(sourceName(sa), t, spellText(sa), sourceList, isOptional ? 0 : min, max, false);
            if (chosen != null) {
                return new CardCollection(chosen);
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
            if (play == null) {
                // one of interchangeable cards is any of them: one option each kind (a search of 40 lands, 9 of them Islands)
                List<T> kinds = new ArrayList<>();
                groupSame(list).forEach(g -> kinds.add(g.get(0)));
                if (kinds.size() == 1 && !isOptional) {
                    return kinds.get(0);
                }
                list = kinds;
            }
            JsonArray opts = new JsonArray();
            for (T item : list) {
                if (play != null && item instanceof Card c) {
                    playOffer(opts, c, play, params);
                } else {
                    entityOption(opts, item);
                }
            }
            tellApart(opts, list);
            if (isOptional) {
                option(opts, play != null ? "Decline: cast nothing" : "Choose none").addProperty("decline", true);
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
        return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
    }

    @Override
    public SpellAbility getAbilityToPlay(Card hostCard, List<SpellAbility> abilities, ITriggerEvent triggerEvent) {
        if (bypassLlm() || abilities == null || abilities.isEmpty()) {
            return super.getAbilityToPlay(hostCard, abilities, triggerEvent);
        }
        if (abilities.size() == 1) {
            return abilities.get(0);
        }
        // Which face or way to cast a card an effect lets it play (a split card's halves, an adventure, a land or a
        // spell): until 2026-12-16 the first spell was taken.
        if (inLoop("which way to play a card")) {
            return super.getAbilityToPlay(hostCard, abilities, triggerEvent);
        }
        try {
            JsonArray opts = new JsonArray();
            playOptions(opts, abilities, player);
            List<Integer> picked = choose("choose_entity", frame(hostCard != null ? hostCard.getName() : "",
                    "Choose how to play this card", null, opts, 1, 1));
            if (picked != null) {
                return abilities.get(picked.get(0));
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] getAbilityToPlay fallback: " + e);
            fallback("bridge: getAbilityToPlay: " + e);
        }
        return super.getAbilityToPlay(hostCard, abilities, triggerEvent);
    }

    /**
     * How an attacker's combat damage is divided among its blockers (and, with trample, the player or planeswalker it
     * attacks): the pilot says what each but the last gets, the last gets the rest. Until 2026-12-16 Forge's AI did.
     * With trample the pilot first says how much goes past the blockers, at most what is left once each has lethal
     * (CR 702.19c); then, if any does, each blocker is asked from its lethal up. Until 2026-12-19 the pilot was asked
     * blocker by blocker with the rest to the player, and an answer that left a blocker short was handed to Forge's AI
     * (twice in the 2026-12-19 Haiku suite), checked on the blockers' total, not each one.
     */
    @Override
    public Map<Card, Integer> assignCombatDamage(Card attacker, CardCollectionView blockers, CardCollectionView remaining,
                                                 int damageDealt, GameEntity defender, boolean overrideOrder) {
        boolean trample = defender != null && attacker.hasKeyword(forge.game.keyword.Keyword.TRAMPLE);
        int recipients = (blockers != null ? blockers.size() : 0) + (trample ? 1 : 0);
        if (bypassLlm() || recipients < 2 || damageDealt <= 0 || inLoop("combat damage assignment")) {
            return super.assignCombatDamage(attacker, blockers, remaining, damageDealt, defender, overrideOrder);
        }
        try {
            boolean deathtouch = attacker.hasKeyword(forge.game.keyword.Keyword.DEATHTOUCH);
            List<Card> list = new ArrayList<>(blockers);
            // in one order, however the blocks were declared: a recorded line did not fit when it was another (PS_GRN4, 2026-12-25)
            list.sort(Comparator.comparing((Card b) -> entityLabel(b)).thenComparing(Card::getId));
            int[] lethal = new int[list.size()];
            int lethalAll = 0;
            for (int i = 0; i < list.size(); i++) {
                lethal[i] = deathtouch ? 1 : Math.max(0, list.get(i).getLethalDamage());
                lethalAll += lethal[i];
            }
            int past = 0;
            if (trample && damageDealt > lethalAll) {
                Integer v = chooseNumberIn(attacker.getName(), "Combat damage: " + damageDealt + " to divide. How much tramples over to "
                        + entityLabel(defender) + "?", "The blockers need " + lethalAll + " between them for lethal damage to each; "
                        + "the rest is divided among them next.", 0, damageDealt - lethalAll);
                if (v == null) {
                    return super.assignCombatDamage(attacker, blockers, remaining, damageDealt, defender, overrideOrder);
                }
                past = v;
            }
            Map<Card, Integer> out = new LinkedHashMap<>();
            int left = damageDealt - past;
            int lethalAfter = lethalAll; // what the blockers after this one need, when damage goes past them
            for (int i = 0; i < list.size(); i++) {
                Card b = list.get(i);
                lethalAfter -= lethal[i];
                int min = past > 0 ? lethal[i] : 0;
                int max = past > 0 ? left - lethalAfter : left;
                int amount = left;
                if (i < list.size() - 1 && min < max) {
                    Integer v = chooseNumberIn(attacker.getName(), "Combat damage: " + (damageDealt - past) + " to divide among the "
                            + "blockers. How much to " + entityLabel(b) + " (lethal is " + lethal[i] + ")?", left
                            + " left for it and the rest", min, max);
                    if (v == null) {
                        return super.assignCombatDamage(attacker, blockers, remaining, damageDealt, defender, overrideOrder);
                    }
                    amount = v;
                } else if (i < list.size() - 1) {
                    amount = min;
                }
                out.put(b, amount);
                left -= amount;
            }
            if (trample) {
                out.put(null, past);
            }
            return out;
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] assignCombatDamage fallback: " + e);
            fallback("bridge: assignCombatDamage: " + e);
        }
        return super.assignCombatDamage(attacker, blockers, remaining, damageDealt, defender, overrideOrder);
    }

    /** Whose damage a shield takes that is too small for all of it (Harm's Way under Cave-In): the pilot says for each but the last. */
    @Override
    public Map<GameEntity, Integer> divideShield(Card source, Map<GameEntity, Integer> affected, int shield) {
        if (bypassLlm() || inLoop("division of a shield")) {
            return super.divideShield(source, affected, shield);
        }
        List<GameEntity> list = new ArrayList<>(affected.keySet());
        list.sort(Comparator.comparing((GameEntity ge) -> ge instanceof Card).thenComparing(GameEntity::getId));
        Map<GameEntity, Integer> out = new LinkedHashMap<>();
        int left = shield;
        int after = affected.values().stream().mapToInt(Integer::intValue).sum();
        for (GameEntity ge : list) {
            int damage = affected.get(ge);
            after -= damage;
            int min = Math.max(0, left - after);
            int max = Math.min(damage, left);
            Integer v = min >= max ? Integer.valueOf(min) : chooseNumberIn(source.getName(), "It takes " + shield + " of the damage. How much of the "
                    + damage + " to " + entityLabel(ge) + "?", left + " left for it and the rest", min, max);
            if (v == null) {
                return super.divideShield(source, affected, shield);
            }
            out.put(ge, v);
            left -= v;
        }
        return out;
    }

    /** What to do with cards in the opening hand that may act before the game (Leyline, Chancellor, Gemstone Caverns). */
    @Override
    public List<SpellAbility> chooseSaToActivateFromOpeningHand(List<SpellAbility> usable) {
        if (bypassLlm() || usable == null || usable.isEmpty()) {
            return super.chooseSaToActivateFromOpeningHand(usable);
        }
        try {
            JsonArray opts = new JsonArray();
            for (SpellAbility sa : usable) {
                option(opts, sourceName(sa) + ": " + StateSerializer.clip(sa.getDescription(), 220));
            }
            List<Integer> picked = choose("choose_cards", frame("", "Before the game: choose which of these to use",
                    null, opts, 0, usable.size()));
            if (picked != null) {
                List<SpellAbility> out = new ArrayList<>();
                for (int i : picked) {
                    out.add(usable.get(i));
                }
                return out;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseSaToActivateFromOpeningHand fallback: " + e);
            fallback("bridge: chooseSaToActivateFromOpeningHand: " + e);
        }
        return super.chooseSaToActivateFromOpeningHand(usable);
    }

    /** Whether to apply an optional replacement ("you may"), asked as it would apply. */
    @Override
    public boolean confirmReplacementEffect(ReplacementEffect replacementEffect, SpellAbility effectSA, GameEntity affected, String question) {
        if (bypassLlm() || inLoop("an optional replacement")) {
            return super.confirmReplacementEffect(replacementEffect, effectSA, affected, question);
        }
        Card host = replacementEffect != null ? replacementEffect.getHostCard() : null;
        Boolean yes = chooseYesNo(host != null ? host.getName() : "", "Apply this replacement effect?",
                StateSerializer.clip(question != null && !question.isEmpty() ? question
                        : replacementEffect != null ? replacementEffect.getDescription() : "", 260), "Yes", "No");
        return yes != null ? yes : super.confirmReplacementEffect(replacementEffect, effectSA, affected, question);
    }

    /** Which of several replacement effects applies first, when this seat chooses (CR 616.1). */
    @Override
    public ReplacementEffect chooseSingleReplacementEffect(List<ReplacementEffect> possibleReplacers) {
        if (bypassLlm() || possibleReplacers == null || possibleReplacers.size() < 2 || inLoop("which replacement applies first")) {
            return super.chooseSingleReplacementEffect(possibleReplacers);
        }
        try {
            JsonArray opts = new JsonArray();
            for (ReplacementEffect re : possibleReplacers) {
                Card host = re.getHostCard();
                option(opts, (host != null ? host.getName() + ": " : "") + StateSerializer.clip(re.getDescription(), 220));
            }
            List<Integer> picked = choose("choose_entity", frame("", "Choose the replacement effect to apply first",
                    null, opts, 1, 1));
            if (picked != null) {
                return possibleReplacers.get(picked.get(0));
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseSingleReplacementEffect fallback: " + e);
            fallback("bridge: chooseSingleReplacementEffect: " + e);
        }
        return super.chooseSingleReplacementEffect(possibleReplacers);
    }

    /**
     * A card name to choose (Pithing Needle, Demonic Consultation, Meddling Mage, Cabal Therapy): the pilot picks among the
     * names that fit of the cards it has seen, its own, those in public zones and hidden ones it was shown, or writes any
     * other card's name. Until 2026-12-23 no card seen in a hand was offered, and "another name" was Forge's AI's to choose.
     * The puzzle solver may name what any card in the game is called, for either side.
     */
    @Override
    public String chooseCardName(SpellAbility sa, Predicate<ICardFace> cpp, String valid, String message) {
        if (bypassLlm() || inLoop("a card name")) {
            return super.chooseCardName(sa, cpp, valid, message);
        }
        try {
            Map<String, ICardFace> seen = new TreeMap<>();
            memory.attach(game);
            memory.observe(game);
            for (Card c : game.getCardsInGame()) {
                ZoneType z = c.getZone() != null ? c.getZone().getZoneType() : null;
                boolean known = lean || player.equals(c.getOwner()) || memory.knows(c) || (z != null && !z.isHidden() && !(z == ZoneType.Exile && c.isFaceDown()));
                if (!known || c.isToken() || c.getRules() == null) {
                    continue;
                }
                for (ICardFace face : c.getRules().getAllFaces()) {
                    if (face != null && (cpp == null || cpp.test(face))) {
                        seen.putIfAbsent(face.getName(), face);
                    }
                }
            }
            if (!seen.isEmpty() || !lean) {
                List<String> names = new ArrayList<>(seen.keySet());
                JsonArray opts = new JsonArray();
                for (String n : names) {
                    option(opts, n);
                }
                if (!lean) {
                    option(opts, "Another card, its name written in `name`").addProperty("write", true);
                }
                List<Integer> picked = choose("choose_entity", frame(sourceName(sa), message != null && !message.isEmpty()
                        ? StateSerializer.clip(message, 200) : "Name a card", spellText(sa), opts, 1, 1));
                if (picked != null && picked.get(0) < names.size()) {
                    return names.get(picked.get(0));
                }
                if (picked != null) {
                    ICardFace face = written.isEmpty() ? null : forge.StaticData.instance().getCommonCards().getFaceByName(written.split(" // ")[0].trim());
                    if (face != null && (cpp == null || cpp.test(face))) {
                        return face.getName();
                    }
                    fallback("name: " + (face == null ? "no card is called " : "this may not be named: ") + written);
                    return super.chooseCardName(sa, cpp, valid, message);
                }
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseCardName fallback: " + e);
            fallback("bridge: chooseCardName: " + e);
            return super.chooseCardName(sa, cpp, valid, message);
        }
        fallback("name: Forge's AI names a card");
        return super.chooseCardName(sa, cpp, valid, message);
    }

    @Override
    public String chooseCardName(SpellAbility sa, List<ICardFace> faces, String message) {
        if (bypassLlm() || faces == null || faces.size() < 2 || inLoop("a card name")) {
            return super.chooseCardName(sa, faces, message);
        }
        try {
            JsonArray opts = new JsonArray();
            for (ICardFace face : faces) {
                option(opts, face.getName()).addProperty("text", StateSerializer.clip(face.getOracleText(), 200));
            }
            List<Integer> picked = choose("choose_entity", frame(sourceName(sa), message != null && !message.isEmpty()
                    ? StateSerializer.clip(message, 200) : "Name a card", spellText(sa), opts, 1, 1));
            if (picked != null) {
                return faces.get(picked.get(0)).getName();
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseCardName fallback: " + e);
            fallback("bridge: chooseCardName: " + e);
        }
        return super.chooseCardName(sa, faces, message);
    }

    /** A two-way choice an effect gives (odd or even, heads or tails, tap or untap...). */
    @Override
    public boolean chooseBinary(SpellAbility sa, String question, BinaryChoiceType kindOfChoice, Boolean defaultVal) {
        if (bypassLlm() || kindOfChoice == null || inLoop("a two-way choice")) {
            return super.chooseBinary(sa, question, kindOfChoice, defaultVal);
        }
        String[] labels = switch (kindOfChoice) {
            case HeadsOrTails -> new String[]{"Heads", "Tails"};
            case TapOrUntap -> new String[]{"Tap", "Untap"};
            case OddsOrEvens -> new String[]{"Odd", "Even"};
            case UntapOrLeaveTapped -> new String[]{"Untap", "Leave tapped"};
            case PlayOrDraw -> new String[]{"Play", "Draw"};
            case LeftOrRight -> new String[]{"Left", "Right"};
            case AddOrRemove -> new String[]{"Add", "Remove"};
            case IncreaseOrDecrease -> new String[]{"Increase", "Decrease"};
        };
        Boolean first = chooseYesNo(sourceName(sa), question != null ? StateSerializer.clip(question, 200) : "Choose one",
                spellText(sa), labels[0], labels[1]);
        return first != null ? first : super.chooseBinary(sa, question, kindOfChoice, defaultVal);
    }

    /** Which kind of counter, when an effect lets this seat choose. */
    @Override
    public CounterType chooseCounterType(List<CounterType> options, SpellAbility sa, String prompt, Map<String, Object> params) {
        if (bypassLlm() || options == null || options.size() < 2 || inLoop("a kind of counter")) {
            return super.chooseCounterType(options, sa, prompt, params);
        }
        try {
            JsonArray opts = new JsonArray();
            for (CounterType ct : options) {
                option(opts, ct.getName());
            }
            List<Integer> picked = choose("choose_entity", frame(sourceName(sa), prompt != null && !prompt.isEmpty()
                    ? StateSerializer.clip(prompt, 200) : "Choose a kind of counter", spellText(sa), opts, 1, 1));
            if (picked != null) {
                return options.get(picked.get(0));
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseCounterType fallback: " + e);
            fallback("bridge: chooseCounterType: " + e);
        }
        return super.chooseCounterType(options, sa, prompt, params);
    }

    /** Whether to use an optional static ability ("you may have ... enter as a copy"), asked as it would apply. */
    @Override
    public boolean confirmStaticApplication(Card hostCard, PlayerActionConfirmMode mode, String message, String logic) {
        if (bypassLlm() || inLoop("an optional static ability")) {
            return super.confirmStaticApplication(hostCard, mode, message, logic);
        }
        Boolean yes = chooseYesNo(hostCard != null ? hostCard.getName() : "", "Yes or no",
                StateSerializer.clip(message != null ? message : "", 260), "Yes", "No");
        return yes != null ? yes : super.confirmStaticApplication(hostCard, mode, message, logic);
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

    @Override
    public boolean confirmAction(SpellAbility sa, PlayerActionConfirmMode mode, String message,
                                 List<String> options, Card cardToShow, Map<String, Object> params) {
        if (bypassLlm()) {
            return super.confirmAction(sa, mode, message, options, cardToShow, params);
        }
        if (mode == PlayerActionConfirmMode.OptionalChoose && forge.util.Localizer.getInstance().getMessage("lblCancelChooseConfirm").equals(message)) {
            return true; // the pilot chose none; with No, Slaughter the Strong asked the same again for ever (2026-12-24)
        }
        if (mode == PlayerActionConfirmMode.ChangeZoneGeneral && declinedMove) {
            declinedMove = false;
            return true; // the pilot chose no card: it stops searching
        }
        // A "you may cast" effect (Gandalf, Party Guest; Gale; Surge to Victory's copies) asks this only when one card fits,
        // and then nobody has chosen it: chooseSingleEntityForEffect handed over the lone card without asking. So ask the
        // pilot, unless the card has no legal target and could not be cast anyway. Until 2026-12-13 this said yes for the
        // pilot, so a lone fitting card was cast even when the pilot meant to keep it. Every other confirm is the pilot's
        // too: until 2026-12-16 only those whose text had words like "pay" or "sacrifice", or whose card was on a list,
        // were put to it.
        boolean playPrompt = hasPlayApi(sa);
        if (playPrompt && cardToShow != null && !hasCastableSpell(cardToShow)) {
            return false;
        }
        if (inLoop("a yes-or-no question")) {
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
        return super.confirmAction(sa, mode, message, options, cardToShow, params);
    }

    @Override
    public boolean confirmTrigger(WrappedAbility wrapper) {
        if (bypassLlm() || wrapper == null) {
            return super.confirmTrigger(wrapper);
        }
        // Always accept optional Play triggers (e.g. Gandalf, Party Guest, Suspend, Cascade/Discover)
        // so the LLM gets to choose (or decline) the spell in chooseSingleEntityForEffect instead of
        // letting Forge AI silently veto the trigger.
        if (wrapper.isMandatory() || hasPlayApi(wrapper)) {
            return true;
        }
        if (inLoop("whether to use an optional trigger")) {
            return super.confirmTrigger(wrapper);
        }
        try {
            String msg = StateSerializer.clip(wrapper.getDescription(), 260);
            if (msg.isEmpty() && wrapper.getHostCard() != null) {
                msg = StateSerializer.clip(wrapper.getHostCard().getOracleText(), 260);
            }
            Boolean yes = chooseYesNo(sourceName(wrapper), "Use this optional triggered ability", msg,
                    "Yes: put it on the stack", "No: skip it");
            if (yes != null) {
                return yes;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] confirmTrigger fallback: " + e);
            fallback("bridge: confirmTrigger: " + e);
        }
        return super.confirmTrigger(wrapper);
    }

    /**
     * The order this seat's simultaneous triggers and copies go on the stack: the pilot gives the order they resolve in,
     * the first to resolve first; identical ones are one option with copies. Until 2026-12-16 a list of card names (Sands
     * of Time, Tangle Wire, Pacts) ordered them.
     */
    /** The engine's trailing note on a trigger's text of what set it off: "[Card: ...]", "[Attacker: ...]". */
    private static final java.util.regex.Pattern ENGINE_TAG =
            java.util.regex.Pattern.compile("\\s*\\[[A-Z][A-Za-z ]*: .*\\]\\s*$", java.util.regex.Pattern.DOTALL);

    /** The triggers on their way to the stack, while they are ordered and given targets. */
    private List<SpellAbility> waiting = List.of();

    @Override
    public void orderAndPlaySimultaneousSa(List<SpellAbility> activePlayerSAs) {
        List<SpellAbility> before = waiting;
        waiting = List.copyOf(activePlayerSAs);
        try {
            super.orderAndPlaySimultaneousSa(activePlayerSAs);
        } finally {
            waiting = before;
        }
    }

    @Override
    public List<SpellAbility> orderSimultaneousSa(List<SpellAbility> activePlayerSAs) {
        if (bypassLlm() || activePlayerSAs == null || activePlayerSAs.size() < 2) {
            return super.orderSimultaneousSa(activePlayerSAs);
        }
        Map<String, List<SpellAbility>> byText = new LinkedHashMap<>();
        for (SpellAbility sa : activePlayerSAs) {
            String src = sourceName(sa);
            String desc = sa.getStackDescription() != null ? sa.getStackDescription() : "";
            // the engine's note of what set a trigger off ("[Attacker: Grizzly Bears (12)]") made copies of one ability
            // look different, and the pilot was asked to order 76-135 lists of identical triggers a suite (2026-12-19)
            desc = ENGINE_TAG.matcher(desc).replaceFirst("");
            String normDesc = !src.isEmpty() ? desc.replace(src, "CARDNAME") : desc;
            String text = sa.isCopied() + "|" + normDesc;
            byText.computeIfAbsent(text, k -> new ArrayList<>()).add(sa);
        }
        if (byText.size() < 2 || inLoop("the order of simultaneous triggers")) {
            return super.orderSimultaneousSa(activePlayerSAs);
        }
        try {
            List<List<SpellAbility>> groups = new ArrayList<>(byText.values());
            JsonArray opts = new JsonArray();
            for (List<SpellAbility> g : groups) {
                SpellAbility sa = g.get(0);
                JsonObject o = option(opts, sourceName(sa) + (sa.isCopied() ? " (a copy)" : sa.isTrigger() ? " (trigger)" : ""));
                String said = sa.getStackDescription();
                if (said == null || said.isBlank() || said.contains("take no action")) {
                    said = spellText(sa); // a modal or reflexive trigger reads "<take no action>" until its modes are chosen
                }
                o.addProperty("text", StateSerializer.clip(said, 400));
            }
            tellApart(opts, firsts(groups));
            int n = activePlayerSAs.size();
            if (n > MAX_LISTED_TRIGGERS) {
                // by kind: a pilot asked to list 546 triggers of five kinds (2026-12-21) could not finish its answer
                for (int i = 0; i < groups.size(); i++) {
                    JsonObject o = opts.get(i).getAsJsonObject();
                    o.addProperty("label", o.get("label").getAsString() + " x" + groups.get(i).size());
                }
                JsonObject byKind = frame("", "Order your simultaneous triggers: list each kind once, the first to resolve first "
                        + "(all of a kind resolve together)", null, opts, groups.size(), groups.size());
                byKind.addProperty("ordered", true);
                List<Integer> picked = choose("choose_cards", byKind);
                if (picked == null) {
                    return super.orderSimultaneousSa(activePlayerSAs);
                }
                List<SpellAbility> resolveOrder = new ArrayList<>();
                picked.forEach(i -> resolveOrder.addAll(groups.get(i)));
                Collections.reverse(resolveOrder);
                return resolveOrder;
            }
            JsonObject f = frame("", "Order your simultaneous triggers: list all of them, the first to resolve first", null, opts, n, n);
            f.addProperty("ordered", true);
            List<Integer> picked = choose("choose_cards", withCopies(f, groups));
            if (picked != null) {
                List<SpellAbility> resolveOrder = expand(picked, groups);
                Collections.reverse(resolveOrder); // the last to resolve goes on the stack first
                return resolveOrder;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] orderSimultaneousSa fallback: " + e);
            fallback("bridge: orderSimultaneousSa: " + e);
        }
        return super.orderSimultaneousSa(activePlayerSAs);
    }

    // ---- X-Cost Selection, Library Tutors, Discards, Sacrifices, Types --------------

    /** What a spell or ability does, in Forge's words: its description, or its card's text. */
    private static String spellText(SpellAbility sa) {
        if (sa == null) {
            return "";
        }
        String d = StateSerializer.clip(sa.getDescription(), 260);
        if (d.isEmpty() && sa.getTrigger() != null) {
            d = StateSerializer.clip(sa.getTrigger().toString(), 400); // a trigger's ability has no description of its own
        }
        return d.isEmpty() && sa.getHostCard() != null ? StateSerializer.clip(sa.getHostCard().getOracleText(), 280) : d;
    }

    /**
     * What a play announces as it is cast (CR 601.2b): the variables its script names ("Announce"), then X. Forge's AI
     * leaves its own numbers on a play while it looks at it, and the pilot's play carried them for every variable but X.
     */
    private void announceIfNeeded(SpellAbility sa) {
        if (bypassLlm() || sa == null || sa.isCopied()) {
            return;
        }
        String announce = sa.getParam("Announce");
        if (announce != null) {
            try {
                for (String aVar : announce.split(",")) {
                    String var = aVar.trim();
                    if (var.isEmpty() || "X".equalsIgnoreCase(var)) {
                        continue; // X: as for any X, from the mana there is
                    }
                    org.apache.commons.lang3.Range<Integer> range = AbilityUtils.getAnnouncementBounds(sa, var);
                    int min = range.getMinimum();
                    int max = range.getMaximum() == Integer.MAX_VALUE ? min + 20 : range.getMaximum();
                    Integer v = max <= min ? Integer.valueOf(min) : chooseNumberIn(sourceName(sa), "Choose " + var, spellText(sa), min, max);
                    if (v != null) {
                        sa.setSVar(var, v.toString());
                        sa.getHostCard().setSVar(var, v.toString());
                    }
                }
            } catch (RuntimeException e) {
                System.err.println("[fcsim-bridge] announce fallback: " + e);
                fallback("bridge: announce: " + e);
            }
        }
        chooseXValueIfNeeded(sa);
    }

    /** Whether X in the cost is the player's to choose, as in Forge's PlaySpellAbility: of an artifact under Bludgeon Brawl the
     *  equip cost {X} is its mana value (we asked until 2026-12-25). */
    private static boolean choosesX(SpellAbility sa) {
        String x = sa.getParamOrDefault("XAlternative", sa.getSVar("X"));
        return ComputerUtilCost.paysWithManaValueX(sa) || sa.getPayCosts().hasXInAnyCostPart() && (x.isEmpty() || "Count$xPaid".equals(x));
    }

    /** Every X that the play can be paid with and has targets for, in ascending order. */
    private List<Integer> valuesOfX(SpellAbility sa) {
        Card host = sa.getHostCard();
        List<Integer> values = new ArrayList<>();
        CostPartMana cpm = sa.getPayCosts().getCostMana();
        if (ComputerUtilCost.paysWithManaValueX(sa)) {
            values = ComputerUtilCost.payableX(sa, player); // Nahiri's Sacrifice was cast for 0 and undone again until 2026-12-25
        } else if (cpm != null && cpm.getAmountOfX() > 0) {
            // the largest X there is mana for: for {X}{X} Forge has counted two mana a step already. It was divided by the
            // number of X's once more until 2026-12-23, and Crackle with Power was cast for 0 with seven lands, unasked
            int byMana = ComputerUtilMana.determineLeftoverMana(sa, player, false) + (dependsOnTheBoard(sa) ? manaFromSacrifices() : 0) / cpm.getAmountOfX();
            int helpers = 0;
            // Add non-mana untapped artifacts/creatures for Improvise/Convoke (e.g. Whir of Invention)
            if (host != null && host.hasKeyword("Improvise")) {
                for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
                    if (!c.isTapped() && c.isArtifact() && !c.isLand() && ComputerUtilMana.getAIPlayableMana(c).isEmpty()) {
                        helpers++;
                    }
                }
            }
            if (host != null && host.hasKeyword("Convoke")) {
                for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
                    if (!c.isTapped() && c.isCreature() && ComputerUtilMana.getAIPlayableMana(c).isEmpty()) {
                        helpers++;
                    }
                }
            }
            Integer byCards = sa.getPayCosts().getMaxForNonManaX(sa, player, false); // Necron Overlord: {X}, {T}, tap X artifacts
            int most = byMana + helpers / cpm.getAmountOfX();
            for (int x = Math.max(0, cpm.getXMin()); x <= (byCards == null ? most : Math.min(most, byCards)); x++) {
                values.add(x);
            }
        } else {
            Integer most = sa.getPayCosts().getMaxForNonManaX(sa, player, false);
            if (most != null && sa.getPayCosts().hasSpecificCostType(CostPayLife.class)) {
                most = Math.min(most, Math.max(0, player.getLife() - 1));
            }
            List<Integer> payable = ComputerUtilCost.payableX(sa, player); // Torgaar: too few sacrificed, and it costs too much
            int least = cpm == null ? 0 : Math.max(0, cpm.getXMin()); // craft with four or more
            for (int x = payable.isEmpty() ? least : Math.max(least, payable.get(0)); most != null && x <= most; x++) {
                values.add(x);
            }
        }
        values.removeIf(x -> !hasTargetsWith(sa, x));
        return values;
    }

    private boolean hasTargetsWith(SpellAbility sa, int x) {
        TargetRestrictions tgt = sa.usesTargeting() ? sa.getTargetRestrictions() : null;
        if (tgt == null) {
            return true;
        }
        sa.setXManaCostPaid(x);
        try {
            int needed = tgt.getMinTargets(sa.getHostCard(), sa);
            return needed <= 0 || needed <= (onlyStackTargets(tgt) ? getLegalStackTargets(sa).size() : tgt.getAllCandidates(sa, false).size());
        } finally {
            sa.setXManaCostPaid(null);
        }
    }

    /** The targets there are, where they depend on X with the first X that has enough: Postmortem Lunge was offered only with a
     *  creature of mana value 0 in the graveyard, until 2026-12-25. */
    private <T> List<T> targetsWithSomeX(SpellAbility sa, int needed, Supplier<List<T>> targets) {
        List<T> found = targets.get();
        if (found != null && found.size() >= needed || sa.getPayCosts() == null || !choosesX(sa) || sa.getXManaCostPaid() != null) {
            return found;
        }
        List<Integer> values = valuesOfX(sa);
        if (values.isEmpty()) {
            return found;
        }
        sa.setXManaCostPaid(values.get(0));
        try {
            return targets.get();
        } finally {
            sa.setXManaCostPaid(null);
        }
    }

    private void chooseXValueIfNeeded(SpellAbility sa) {
        if (bypassLlm() || sa == null || sa.getPayCosts() == null) {
            return;
        }
        if (!choosesX(sa) || sa.getXManaCostPaid() != null) {
            return;
        }
        try {
            sa.setActivatingPlayer(player);
            List<Integer> values = valuesOfX(sa);
            if (values.isEmpty()) {
                return;
            }
            int most = values.get(values.size() - 1);
            Integer val = values.size() == 1 || inLoop("X") ? null : chooseNumberOf(sourceName(sa), "Choose X", spellText(sa), values);
            sa.setXManaCostPaid(val != null ? val : most);
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseXValueIfNeeded fallback: " + e);
            fallback("bridge: chooseXValueIfNeeded: " + e);
        }
    }

    @Override
    public Integer announceRequirements(SpellAbility ability, int min, int max, String announce) {
        if (bypassLlm() || max <= min || inLoop("announceRequirements")) {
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

    private List<Card> askLlmChooseCardsFromList(Collection<Card> sourceList, SpellAbility sa, String title,
                                                 int min, int max, boolean isOptional) {
        String t = title != null && !title.isEmpty() ? title : "Choose cards";
        return pickCards(sourceName(sa), t, spellText(sa), sourceList, isOptional ? 0 : min, max, false);
    }

    /**
     * A card to move, from a search or another zone. Every search is the pilot's: until 2026-12-16 a search whose cards
     * all had a basic land type went to Forge's AI, and shocks and triomes have them, so fetchlands, Land Tax and
     * landcycling fetched what the AI chose.
     */
    @Override
    public Card chooseSingleCardForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                              CardCollection fetchList, DelayedReveal delayedReveal,
                                              String selectPrompt, boolean isOptional, Player decider) {
        List<Card> one = pickCardToMove(destination, sa, fetchList, delayedReveal, selectPrompt, isOptional);
        Card picked = one == null
                ? super.chooseSingleCardForZoneChange(destination, origin, sa, fetchList, delayedReveal, selectPrompt, isOptional, decider)
                : one.isEmpty() ? null : one.get(0);
        declinedMove = one != null && one.isEmpty();
        if (destination == ZoneType.Library && picked != null) {
            noteLibraryPicks(sa, List.of(picked));
        }
        return picked;
    }

    /** The pilot just chose no card to move: Forge's "stop searching?" that follows is answered yes. */
    private boolean declinedMove;

    /** A pick of several asked one at a time: its step, "(2 / 4)", and the earlier picks of the sequence. */
    private static final java.util.regex.Pattern PICK_STEP = java.util.regex.Pattern.compile("\\((\\d+) ?/ ?\\d+\\)\\s*$");
    private String pickSequence = "";
    private final List<String> pickedInSequence = new ArrayList<>();

    /** The card the pilot moves, in a list: empty for none, null for no answer. */
    private List<Card> pickCardToMove(ZoneType destination, SpellAbility sa, CardCollection fetchList, DelayedReveal delayedReveal,
                                String selectPrompt, boolean isOptional) {
        if (bypassLlm() || fetchList == null || fetchList.isEmpty() || (fetchList.size() == 1 && !isOptional)
                || inLoop("a card to move")) {
            return null;
        }
        if (delayedReveal != null) {
            reveal(delayedReveal);
        }
        try {
            String title = (selectPrompt != null && !selectPrompt.isEmpty())
                    ? selectPrompt
                    : ("Choose a card to move to " + (destination != null ? destination.name() : "zone"));
            // the order note is for cards put into the library from elsewhere: Cultivate and Gifts Ungiven move cards
            // "from library to library" as they are chosen, and were shown the note instead of their text (until 2026-12-19)
            boolean intoLibrary = destination == ZoneType.Library && fetchList.anyMatch(c -> !c.isInZone(ZoneType.Library));
            String description = spellText(sa) + (intoLibrary ? " If you put more than one card into your library this way, "
                    + "they go in the order you choose them: the first one ends on top." : "");
            // a pick of several, asked one at a time ("(2 / 4)"): the ones already chosen, which until 2026-12-19 the
            // pilot was not told (Brainstorm's second card to put back, with the first still listed in hand)
            java.util.regex.Matcher step = PICK_STEP.matcher(title);
            boolean stepped = step.find();
            String sequence = sourceName(sa) + "|" + (stepped ? title.substring(0, step.start()) : title);
            if (!stepped || Integer.parseInt(step.group(1)) <= 1 || !sequence.equals(pickSequence)) {
                pickSequence = sequence;
                pickedInSequence.clear();
            }
            if (!pickedInSequence.isEmpty()) {
                description += " Already chosen: " + String.join(", ", pickedInSequence) + ".";
            }
            List<Card> chosen = pickCards(sourceName(sa), title, description, fetchList, isOptional ? 0 : 1, 1, false);
            if (chosen != null) {
                chosen.forEach(c -> pickedInSequence.add(StateSerializer.knownName(c, player)));
                return chosen;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseSingleCardForZoneChange fallback: " + e);
            fallback("bridge: chooseSingleCardForZoneChange: " + e);
        }
        return null;
    }

    @Override
    public List<Card> chooseCardsForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                               CardCollection fetchList, int min, int max, DelayedReveal delayedReveal,
                                               String selectPrompt, Player decider) {
        List<Card> chosen = null;
        if (!bypassLlm() && fetchList != null && !fetchList.isEmpty() && !inLoop("cards to move")) {
            if (delayedReveal != null) {
                reveal(delayedReveal);
            }
            try {
                String title = (selectPrompt != null && !selectPrompt.isEmpty())
                        ? selectPrompt
                        : ("Choose " + min + " to " + max + " card(s) to move to " + (destination != null ? destination.name() : "zone"));
                boolean toLibrary = destination == ZoneType.Library;
                chosen = pickCards(sourceName(sa), title, toLibrary ? "In order: the first you list ends on top." : spellText(sa),
                        fetchList, min, max, toLibrary);
            } catch (Exception e) {
                System.err.println("[fcsim-bridge] chooseCardsForZoneChange fallback: " + e);
                fallback("bridge: chooseCardsForZoneChange: " + e);
            }
        }
        if (chosen == null || chosen.size() < Math.min(min, fetchList.size())) {
            chosen = super.chooseCardsForZoneChange(destination, origin, sa, fetchList, min, max, delayedReveal, selectPrompt, decider);
        }
        if (destination == ZoneType.Library && chosen != null) {
            noteLibraryPicks(sa, chosen);
        }
        return chosen;
    }

    // Cards chosen to go into a library are chosen in the order they go there (Brainstorm's two, one at a time, as
    // Forge asks its AI), so the order is not asked again when Forge then asks for it.
    private SpellAbility libraryPicksFor;
    private final List<Card> libraryPicks = new ArrayList<>();

    private void noteLibraryPicks(SpellAbility sa, List<Card> picked) {
        if (sa != libraryPicksFor) {
            libraryPicksFor = sa;
            libraryPicks.clear();
        }
        libraryPicks.addAll(picked);
    }

    /**
     * The order of cards put on top of a library, top first: as the pilot chose them, or asked now. Until 2026-12-16
     * Forge's AI ordered them (Ponder's three, Brainstorm's two). Cards put on the bottom, or into a graveyard, go in
     * Forge's order: nothing the pilot plays draws from there.
     */
    @Override
    public CardCollectionView orderMoveToZoneList(CardCollectionView cards, ZoneType destinationZone, SpellAbility source) {
        List<Card> noted = new ArrayList<>(libraryPicks);
        libraryPicks.clear();
        libraryPicksFor = null;
        boolean onTop = orderedMoveToTopOfLibrary(destinationZone, source);
        if (bypassLlm() || cards == null || cards.size() < 2 || destinationZone != ZoneType.Library || !onTop && !withinReach(cards)
                || groupSame(cards).size() == 1) {
            return super.orderMoveToZoneList(cards, destinationZone, source);
        }
        List<Card> top = noted.size() == cards.size() && new HashSet<>(noted).equals(new HashSet<>(cards)) ? noted : null;
        if (top == null) {
            if (inLoop("the order of cards put into a library")) {
                return super.orderMoveToZoneList(cards, destinationZone, source);
            }
            try {
                top = pickCards(sourceName(source), "Put these cards on " + (onTop ? "top" : "the bottom") + " of the library in the order "
                        + "you choose: list all of them, the top" + (onTop ? "" : "most") + " card first", null, cards, cards.size(), cards.size(), true);
            } catch (Exception e) {
                System.err.println("[fcsim-bridge] orderMoveToZoneList fallback: " + e);
                fallback("bridge: orderMoveToZoneList: " + e);
            }
            if (top == null) {
                return super.orderMoveToZoneList(cards, destinationZone, source);
            }
        }
        List<Card> moves = new ArrayList<>(top);
        if (onTop) {
            Collections.reverse(moves); // moved onto the top one at a time: the last one moved ends on top
        }
        return new CardCollection(moves);
    }

    /** Whether cards that go to the bottom of a library may soon be drawn: with three others above them their order is not asked for. */
    private static boolean withinReach(CardCollectionView cards) {
        CardCollection others = new CardCollection(cards.getFirst().getOwner().getCardsIn(ZoneType.Library));
        others.removeAll(cards);
        return others.size() < 3;
    }

    /**
     * Scry: the pilot keeps on top the cards it lists, top first, and the rest go to the bottom. Until 2026-12-16 Forge's
     * AI scried and surveilled for the pilot.
     */
    @Override
    public ImmutablePair<CardCollection, CardCollection> arrangeForScry(CardCollection topN) {
        ImmutablePair<CardCollection, CardCollection> split = keepOnTop(topN, "Scry", "on the bottom of your library");
        return split != null ? split : super.arrangeForScry(topN);
    }

    @Override
    public ImmutablePair<CardCollection, CardCollection> arrangeForSurveil(CardCollection topN) {
        ImmutablePair<CardCollection, CardCollection> split = keepOnTop(topN, "Surveil", "into your graveyard");
        return split != null ? split : super.arrangeForSurveil(topN);
    }

    /** The cards of the top of the library the pilot keeps there, in order from the top, and the rest; null: no answer. */
    private ImmutablePair<CardCollection, CardCollection> keepOnTop(CardCollection topN, String verb, String elsewhere) {
        if (bypassLlm() || topN == null || topN.isEmpty() || inLoop(verb.toLowerCase())) {
            return null;
        }
        try {
            List<Card> keep;
            if (topN.size() == 1) {
                Card c = topN.get(0);
                Boolean top = chooseYesNo("", verb + " 1: " + c.getName(), StateSerializer.clip(c.getOracleText(), 260),
                        "Keep " + c.getName() + " on top of your library", "Put " + c.getName() + " " + elsewhere);
                if (top == null) {
                    return null;
                }
                keep = top ? List.of(c) : List.of();
            } else {
                keep = pickCards("", verb + " " + topN.size() + ": choose the cards to keep on top of your library, in order "
                        + "from the top; the rest go " + elsewhere, null, topN, 0, topN.size(), true);
                if (keep == null) {
                    return null;
                }
            }
            CardCollection rest = new CardCollection(topN);
            rest.removeAll(keep);
            return ImmutablePair.of(new CardCollection(keep), rest);
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] " + verb + " fallback: " + e);
            fallback("bridge: " + verb + ": " + e);
            return null;
        }
    }

    /** Clash: the revealed card stays on top, or goes to the bottom. */
    @Override
    public boolean willPutCardOnTop(Card c) {
        if (bypassLlm() || c == null || inLoop("a clash")) {
            return super.willPutCardOnTop(c);
        }
        Boolean top = chooseYesNo("", "Clash: " + c.getName(), StateSerializer.clip(c.getOracleText(), 260),
                "Keep " + c.getName() + " on top of your library", "Put " + c.getName() + " on the bottom of your library");
        return top != null ? top : super.willPutCardOnTop(c);
    }

    /** Players or cards an effect has this seat choose, as many as it allows; interchangeable cards are grouped. */
    @Override
    public <T extends GameEntity> List<T> chooseEntitiesForEffect(FCollectionView<T> optionList, int min, int max,
                                                                  DelayedReveal delayedReveal, SpellAbility sa, String title,
                                                                  Player targetedPlayer, Map<String, Object> params) {
        if (bypassLlm() || optionList == null || optionList.isEmpty() || !forced(optionList, min) && inLoop("players or cards for an effect")) {
            return super.chooseEntitiesForEffect(optionList, min, max, delayedReveal, sa, title, targetedPlayer, params);
        }
        if (delayedReveal != null) {
            reveal(delayedReveal);
        }
        if (forced(optionList, min)) {
            return new ArrayList<>(optionList);
        }
        try {
            List<T> list = new ArrayList<>(optionList);
            List<List<T>> groups = groupSame(list);
            if (groups.size() == 1 && min >= Math.min(max, list.size())) {
                return new ArrayList<>(list.subList(0, Math.min(min, list.size()))); // copies alike
            }
            JsonArray opts = new JsonArray();
            for (List<T> g : groups) {
                T item = g.get(0);
                if (item instanceof Card c) {
                    cardOption(opts, c, groups.size() <= 15);
                } else {
                    entityOption(opts, item);
                }
            }
            tellApart(opts, firsts(groups));
            String t = title != null && !title.isEmpty() ? title : "Choose";
            List<Integer> picked = choose("choose_cards", withCopies(frame(sourceName(sa), t, spellText(sa), opts, min,
                    Math.min(max, list.size())), groups));
            if (picked != null) {
                return expand(picked, groups);
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseEntitiesForEffect fallback: " + e);
            fallback("bridge: chooseEntitiesForEffect: " + e);
        }
        return super.chooseEntitiesForEffect(optionList, min, max, delayedReveal, sa, title, targetedPlayer, params);
    }

    /** In a cast with emerge or an offering, or in working out whether it could be paid for: what is sacrificed for it. */
    private Card givenUp;

    /**
     * What an emerge spell or an offering takes. Forge asks each time it works out what such a spell costs, so until
     * 2026-12-25 a pilot with one in hand was asked for a sacrifice at every turn, and several times as it was cast.
     */
    private Card sacrificeToCast(SpellAbility sa, CardCollectionView valid) {
        if (givenUp != null && valid.contains(givenUp)) {
            return givenUp;
        }
        Card dearest = valid.stream().max(Comparator.comparingInt(Card::getCMC)).get();
        if (casting == null) {
            return dearest;
        }
        List<Card> payable = new ArrayList<>();
        for (Card c : valid) {
            givenUp = c;
            if (ComputerUtilCost.canPayCost(sa, player, false)) {
                payable.add(c);
            }
        }
        List<Card> chosen = payable.size() < 2 ? payable
                : askLlmChooseCardsFromList(payable, sa, "Sacrifice this to cast the spell, which then costs less by what it cost", 1, 1, false);
        return givenUp = chosen == null || chosen.isEmpty() ? dearest : chosen.get(0);
    }

    @Override
    public CardCollectionView choosePermanentsToSacrifice(SpellAbility sa, int min, int max,
                                                          CardCollectionView valid, String message) {
        if (!bypassLlm() && sa != null && sa.isSpell() && (sa.isEmerge() || sa.isOffering()) && valid != null && !valid.isEmpty()) {
            return new CardCollection(sacrificeToCast(sa, valid));
        }
        if (!bypassLlm() && forced(valid, min)) {
            return new CardCollection(valid);
        }
        if (bypassLlm() || valid == null || valid.isEmpty() || inLoop("choosePermanentsToSacrifice")) {
            return super.choosePermanentsToSacrifice(sa, min, max, valid, message);
        }
        try {
            List<Card> list = new ArrayList<>();
            for (Card c : valid) list.add(c);
            String title = (message != null && !message.isEmpty())
                    ? ("Sacrifice " + min + (max > min ? " to " + max : "") + " " + message)
                    : "Choose permanent(s) to sacrifice";
            List<Card> chosen = askLlmChooseCardsFromList(list, sa, title, min, max, min == 0);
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
        if (bypassLlm() || validTypes == null || validTypes.size() <= 1 || inLoop("chooseSomeType")) {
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
        if (bypassLlm() || numDiscard <= 0 || hand.size() <= numDiscard || inLoop("chooseCardsToDiscardToMaximumHandSize")) {
            return super.chooseCardsToDiscardToMaximumHandSize(numDiscard);
        }
        try {
            List<Card> chosen = askLlmChooseCardsFromList(
                    hand, null, "Cleanup: discard " + numDiscard + " card(s) to maximum hand size",
                    numDiscard, numDiscard, false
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
        // the pilot's own discards, and an opponent's that it chooses (Thoughtseize, Duress): until 2026-12-16 Forge's AI
        // chose from an opponent's hand
        if (!bypassLlm() && validCards != null && !validCards.isEmpty()
                && (validCards.size() > min || min < max)) {
            try {
                String whose = player.equals(p) ? "" : " from " + p.getName() + "'s hand";
                String title = "Choose " + min + (max > min ? " to " + max : "") + " card(s) to discard" + whose;
                List<Card> chosen = askLlmChooseCardsFromList(validCards, sa, title, min, max, min == 0);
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
        if (bypassLlm() || max <= min || inLoop("chooseNumber")) {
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
        if (bypassLlm() || values == null || values.size() <= 1 || inLoop("chooseNumber")) {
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

    /** What the pilot said goes ({@link #staysOf}); else the first by colour and source: Forge's AI takes the first in the pool,
     *  and trying whether a spell can be paid for changes that order (2026-12-24). */
    @Override
    public Mana chooseManaFromPool(List<Mana> choices) {
        List<Mana> goes = new ArrayList<>(choices);
        if (stays != null) {
            goes.removeIf(m -> player.getManaPool().getAmountOfColor(m.getColor()) <= stays.getOrDefault(m.getColor(), 0));
        }
        return Collections.min(goes.isEmpty() ? choices : goes, Comparator.comparingInt(Mana::getColor).thenComparing(m -> m.getSourceCard().getName()));
    }

    /** Nothing is paid once the game is over: a sacrifice does nothing then, and Forge's AI went on sacrificing the same
     *  creature for mana for ever, the game having been ended at the question whether to pay for Mana Leak (2026-12-24). */
    @Override
    public boolean payManaCost(ManaCost toPay, CostPartMana costPartMana, SpellAbility sa, String prompt, ManaConversionMatrix matrix, boolean effect) {
        if (game.isGameOver()) {
            return false;
        }
        // worked out once: that taps what convokes, and done for the question and again for the payment it tapped more (2026-12-25)
        ManaCostBeingPaid due = ComputerUtilMana.calculateManaCost(new Cost(toPay, effect), sa, player, false, 0, effect);
        Map<Byte, Integer> before = stays;
        while (offersEveryMana && !bypassLlm() && !ComputerUtilMana.canPayManaCost(new ManaCostBeingPaid(due), sa, player, effect)) {
            SpellAbility more = chooseManaToSacrificeFor(sa, due);
            if (more == null || !ComputerUtil.playNoStack(player, more, game, false)) {
                return false;
            }
        }
        stays = staysOf(toPay, due, sa, effect);
        try {
            return ComputerUtilMana.payManaCost(due, sa, player, effect);
        } finally {
            stays = before;
        }
    }

    /** The mana abilities that sacrifice something else, which Forge's payer leaves alone, each kind once. */
    private List<SpellAbility> sacrificesForMana() {
        List<SpellAbility> ways = new ArrayList<>();
        Set<String> alike = new HashSet<>();
        for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
            for (SpellAbility ma : c.getManaAbilities()) {
                ma.setActivatingPlayer(player);
                CostSacrifice part = ma.getPayCosts().getCostPartByType(CostSacrifice.class);
                if (part != null && !part.payCostFromSource() && ma.canPlay() && !ma.isForbidden(player)
                        && ComputerUtilCost.canPayCost(ma, player, false) && alike.add(sameKey(c) + ma.getDescription())) {
                    ways.add(ma);
                }
            }
        }
        return ways;
    }

    /** At most this much more mana can be made while a cost is paid: each permanent is given up once, for the most it brings. */
    private int manaFromSacrifices() {
        Map<Card, Integer> worth = new HashMap<>();
        for (SpellAbility ma : offersEveryMana ? sacrificesForMana() : List.<SpellAbility>of()) {
            String type = ma.getPayCosts().getCostPartByType(CostSacrifice.class).getType();
            for (Card c : CardLists.getValidCards(player.getCardsIn(ZoneType.Battlefield), type.split(";"), player, ma.getHostCard(), ma)) {
                worth.merge(c, ma.totalAmountOfManaGenerated(null, true), Math::max);
            }
        }
        return worth.values().stream().mapToInt(Integer::intValue).sum();
    }

    /** Whether giving up permanents for mana first may leave a spell uncastable or dearer: a legendary sorcery needs a legendary
     *  creature as it is cast, and affinity counts what is there then. Any other is cast just as well with the mana floating. */
    private boolean dependsOnTheBoard(SpellAbility sa) {
        if (!offersEveryMana || !sa.isSpell()) {
            return false;
        }
        Card host = sa.getHostCard();
        return (host.isInstant() || host.isSorcery()) && host.getType().isLegendary()
                || priceOf(sa).getConvertedManaCost() < sa.getPayCosts().getTotalMana().getCMC();
    }

    /** Whether a spell the mana at hand does not pay for can be paid for with what is sacrificed for mana as it is cast (CR
     *  601.2g): Squee for the last of Jaya's Immolating Inferno, or an artifact, to Krark-Clan Ironworks, that affinity has
     *  counted. Until 2026-12-25 one could only sacrifice before (PS_DOM6). */
    private boolean paysAsItIsCast(SpellAbility sa) {
        int more = dependsOnTheBoard(sa) ? manaFromSacrifices() : 0;
        if (more == 0) {
            return false;
        }
        ManaCostBeingPaid rest = priceOf(sa);
        for (ManaCostShard shard : new ArrayList<>(rest.getUnpaidShards())) {
            if (more-- > 0 && shard != ManaCostShard.X) {
                rest.decreaseShard(shard, 1);
            }
        }
        return ComputerUtilMana.canPayManaCost(rest, sa, player, false) && forge.game.cost.CostPayment.canPayAdditionalCosts(sa.getPayCosts().copyWithNoMana(), sa, false);
    }

    /** What is sacrificed for mana next, in the middle of paying; null where nothing can be. */
    private SpellAbility chooseManaToSacrificeFor(SpellAbility sa, ManaCostBeingPaid due) {
        List<SpellAbility> ways = sacrificesForMana();
        if (ways.size() < 2) {
            return ways.isEmpty() ? null : ways.get(0);
        }
        JsonArray opts = new JsonArray();
        for (SpellAbility ma : ways) {
            option(opts, sourceName(ma) + ": " + StateSerializer.clip(ma.getDescription(), 160));
        }
        List<Integer> picked = choose("choose_modes", frame(sourceName(sa), "Choose a mana ability to go on paying " + due + " with", spellText(sa), opts, 1, 1));
        return picked == null ? null : ways.get(picked.get(0));
    }

    /** Phyrexian mana, or {B} with K'rrik: which of it is paid with life. Forge's payer took mana wherever there was some. */
    @Override
    public List<ManaCostShard> chooseShardsToPayWithLife(SpellAbility sa, ManaCostBeingPaid cost, List<List<ManaCostShard>> ways) {
        if (bypassLlm() || sa.isManaAbility() || inLoop("life for mana")) {
            return super.chooseShardsToPayWithLife(sa, cost, ways);
        }
        JsonArray opts = new JsonArray();
        for (List<ManaCostShard> way : ways) {
            ManaCostBeingPaid rest = new ManaCostBeingPaid(cost);
            way.forEach(shard -> rest.decreaseShard(shard, 1));
            String mana = rest.isPaid() ? "" : rest.toString().replace("/P}", "}");
            option(opts, "Pay " + (way.isEmpty() ? mana : (mana.isEmpty() ? "" : mana + " and ") + 2 * way.size() + " life"));
        }
        List<Integer> picked = choose("choose_modes", frame(sourceName(sa), "What to pay for " + cost, spellText(sa), opts, 1, 1));
        return picked == null ? super.chooseShardsToPayWithLife(sa, cost, ways) : ways.get(picked.get(0));
    }

    /** What the pilot keeps, by colour, of more floating mana than the cost being paid needs; null where it was not asked. */
    private Map<Byte, Integer> stays;

    /**
     * Asks what of the floating mana is to stay, where there is more than the cost takes and it can be paid in different
     * colours. Until 2026-12-24 a rule of thumb always decided, and with blue, green and red floating a generic mana took the
     * red one that Grapeshot was to be cast with.
     */
    private Map<Byte, Integer> staysOf(ManaCost toPay, ManaCostBeingPaid due, SpellAbility sa, boolean effect) {
        forge.game.mana.ManaPool pool = player.getManaPool();
        if (bypassLlm() || pool.totalMana() < 2) {
            return null;
        }
        Map<Byte, Integer> floats = new java.util.TreeMap<>();
        pool.forEach(m -> floats.merge(m.getColor(), 1, Integer::sum));
        if (floats.size() < 2) {
            return null;
        }
        List<ManaCostShard> shards = new ArrayList<>();
        due.getUnpaidShards().forEach(s -> {
            if (s != ManaCostShard.X) {
                shards.add(s);
            }
        });
        if (shards.size() >= pool.totalMana()) {
            return null; // all of it goes
        }
        // what the pool's colours could be spent as in the last payment decided until 2026-12-25 whether there was a question
        ComputerUtilMana.applyManaConversions(sa, player, effect);
        Set<Map<Byte, Integer>> left = new java.util.LinkedHashSet<>(List.of(floats));
        for (ManaCostShard shard : shards) {
            Set<Map<Byte, Integer>> then = new java.util.LinkedHashSet<>();
            for (Map<Byte, Integer> of : left) {
                for (Byte color : of.keySet()) {
                    if (pool.canPayForShardWithColor(shard, color)) {
                        Map<Byte, Integer> less = new java.util.TreeMap<>(of);
                        less.computeIfPresent(color, (c, n) -> n > 1 ? n - 1 : null);
                        then.add(less);
                    }
                }
            }
            left = then;
        }
        if (left.size() < 2) {
            return null;
        }
        List<Map<Byte, Integer>> ways = new ArrayList<>(left);
        JsonArray opts = new JsonArray();
        for (Map<Byte, Integer> way : ways) {
            Map<Byte, Integer> goes = new java.util.TreeMap<>(floats);
            way.forEach((c, n) -> goes.computeIfPresent(c, (k, all) -> all > n ? all - n : null));
            option(opts, "Pay with " + symbols(goes) + ", keep " + symbols(way));
        }
        List<Integer> picked = choose("choose_modes", frame(sourceName(sa), "Which of your floating mana pays " + toPay, null, opts, 1, 1));
        return picked == null ? null : ways.get(picked.get(0));
    }

    private static String symbols(Map<Byte, Integer> mana) {
        StringBuilder out = new StringBuilder();
        mana.forEach((color, n) -> out.append(("{" + forge.card.MagicColor.toShortString(color) + "}").repeat(n)));
        return out.toString();
    }

    @Override
    public boolean payCostToPreventEffect(Cost cost, SpellAbility sa, boolean alreadyPaid, FCollectionView<Player> allPayers) {
        if (bypassLlm() || cost == null || alreadyPaid || inLoop("payCostToPreventEffect")) {
            return super.payCostToPreventEffect(cost, sa, alreadyPaid, allPayers);
        }
        try {
            if (!ComputerUtilCost.canPayCost(cost, sa, player, true)) {
                return false;
            }
            Card host = sa != null ? sa.getHostCard() : null;
            String what = inWords(cost, sa);
            String saDesc = sa != null ? StateSerializer.clip(sa.getDescription(), 200) : "";
            if (saDesc.isEmpty() && host != null) {
                saDesc = StateSerializer.clip(host.getOracleText(), 200);
            }
            String msg = "Pay " + what + " to prevent effect" + (!saDesc.isEmpty() ? (": " + saDesc) : "");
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
        if (bypassLlm() || costPart == null || inLoop("confirmPayment")) {
            return super.confirmPayment(costPart, prompt, sa);
        }
        try {
            if (!costPart.canPay(sa, player, false)) {
                return false;
            }
            Card host = sa != null ? sa.getHostCard() : null;
            String what = StateSerializer.clip(amountIn(costPart.toString(), costPart, sa), 200);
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

    /**
     * The cards this seat pays a cost with (discard, sacrifice, exile, tap or untap creatures, return, put into the
     * library, reveal) are the pilot's, for its own plays and for costs an effect asks it to pay. Mana stays with
     * Forge's AI. Until 2026-12-16 only discard, sacrifice and exile from hand were asked, and only for its own plays.
     */
    @Override
    public CostDecisionMakerBase getCostDecisionMaker(Player p, SpellAbility sa, boolean effect, String prompt) {
        if (bypassLlm() || !player.equals(p)) {
            return super.getCostDecisionMaker(p, sa, effect, prompt);
        }
        return new LlmCostDecision(p, sa, effect);
    }

    private final class LlmCostDecision extends AiCostDecision {
        LlmCostDecision(Player p, SpellAbility sa, boolean effect) {
            super(p, sa, effect);
        }

        /** The cards of the given zones that fit the cost's type: the player's own, or everyone's. */
        private CardCollectionView pool(CostPartWithList part, Iterable<ZoneType> zones, boolean anyones) {
            CardCollectionView cards = anyones ? game.getCardsIn(zones) : player.getCardsIn(zones);
            return CardLists.getValidCards(cards, part.getType().split(";"), player, source, ability);
        }

        /** Until 2026-12-25 any "shares" was taken for one: the card that Dream Halls takes, of the spell's color, was the AI's choice. */
        private static final Pattern ACROSS_CARDS = Pattern.compile(
                "\\+with(Total|Shared|Types|Same|Different)|sharesCreatureTypeWith|^random$", Pattern.CASE_INSENSITIVE);

        /**
         * Forge's AI works out how many cards the cost takes and whether it can be paid; the pilot then chooses which,
         * from the cards that fit. A cost with a rule across its cards (total power, shared names or types) stays with
         * the AI, counted.
         */
        private PaymentDecision pilotPays(CostPartWithList part, PaymentDecision ai, CardCollectionView pool, String verb) {
            String type = part.getType();
            if (ai == null && !part.payCostFromSource() && !ACROSS_CARDS.matcher(type).find()) {
                // the AI does not give up what the ability is aimed at, nor tap what it wants to keep: Slobad's last artifact
                // could not be sacrificed to Slobad (2026-12-24), nor the last creature be tapped for Bramblesnap (2026-12-25)
                int needed = part.getAbilityAmount(ability);
                ai = needed > 0 && pool.size() >= needed ? PaymentDecision.card(new CardCollection(pool.subList(0, needed))) : null;
            }
            if (ai == null || ai.cards.isEmpty() || part.payCostFromSource() || inLoop("the cards a cost is paid with")) {
                return ai;
            }
            int n = ai.cards.size();
            List<Card> cards = new ArrayList<>(pool);
            if (cards.size() <= n || groupSame(cards).size() == 1) {
                return ai; // all of them, or any alike
            }
            if (ACROSS_CARDS.matcher(type).find() || !cards.containsAll(ai.cards)) {
                fallback("cost: Forge's AI chooses the cards " + verb + " for " + part + " (" + type + ")");
                return ai;
            }
            try {
                List<Card> chosen = pickCards(sourceName(ability), verb + " " + n + " to pay: " + part, spellText(ability),
                        cards, n, n, false);
                if (chosen != null && chosen.size() == n) {
                    return PaymentDecision.card(chosen);
                }
            } catch (Exception e) {
                System.err.println("[fcsim-bridge] cost fallback: " + e);
                fallback("bridge: cost " + part.getClass().getSimpleName() + ": " + e);
            }
            return ai;
        }

        @Override
        public PaymentDecision visit(CostDiscard part) {
            if ("Hand".equals(part.getType()) || "LastDrawn".equals(part.getType())) {
                return super.visit(part);
            }
            if (part.getType().contains("+WithSameName")) {
                return discardAlike(part);
            }
            return pilotPays(part, super.visit(part), pool(part, List.of(ZoneType.Hand), false), "Discard");
        }

        /** "Discard two nonland cards with the same name" (Sphinx of the Chimes), which Forge's AI never pays: the pilot says which name. */
        private PaymentDecision discardAlike(CostDiscard part) {
            int n = part.getAbilityAmount(ability);
            CardCollection fit = CardLists.getValidCards(player.getCardsIn(ZoneType.Hand), part.getType().replace("+WithSameName", "").split(";"), player, source, ability);
            Map<String, List<Card>> named = new LinkedHashMap<>();
            fit.forEach(c -> named.computeIfAbsent(c.getName(), k -> new ArrayList<>()).add(c));
            named.values().removeIf(cards -> cards.size() < n);
            if (named.isEmpty()) {
                return null;
            }
            List<Card> one = named.values().stream().map(cards -> cards.get(0)).toList();
            List<Card> said = one.size() == 1 ? one : pickCards(sourceName(ability), "Discard " + n + " with the same name to pay: say which name", spellText(ability), one, 1, 1, false);
            return PaymentDecision.card(new CardCollection(named.get((said == null || said.isEmpty() ? one : said).get(0).getName()).subList(0, n)));
        }

        @Override
        public PaymentDecision visit(CostExile part) {
            if ("All".equals(part.getType()) || part.getType().contains("FromTop")) {
                return super.visit(part);
            }
            // from the payer's own zones, unless the cost says anyone's: until 2026-12-23 Fury's evoke could exile a red card
            // from an opponent's hand, and Force of Will showed the pilot what blue cards the others held
            CardCollectionView pool = CardLists.filter(pool(part, part.getFrom(), part.zoneRestriction != 1),
                    CardPredicates.canExiledBy(ability, isEffect()));
            return pilotPays(part, super.visit(part), pool, "Exile");
        }

        @Override
        public PaymentDecision visit(CostSacrifice part) {
            if ("All".equals(part.getAmount())) {
                // the AI never wants to, so Kaervek's Spite and Soulblast were offered and could not be paid for (2026-12-24)
                CardCollectionView all = CardLists.filter(pool(part, List.of(ZoneType.Battlefield), false), CardPredicates.canBeSacrificedBy(ability, isEffect()));
                return PaymentDecision.card(all);
            }
            CardCollectionView can = CardLists.filter(pool(part, List.of(ZoneType.Battlefield), false), CardPredicates.canBeSacrificedBy(ability, isEffect()));
            return pilotPays(part, super.visit(part), can, "Sacrifice");
        }

        @Override
        public PaymentDecision visit(CostEnlist part) {
            return pilotPays(part, super.visit(part), CostEnlist.getCardsForEnlisting(player), "Tap");
        }

        @Override
        public PaymentDecision visit(CostTapType part) {
            if (part.getType().contains("+withTotalPowerGE")) {
                return crew(part);
            }
            CardCollectionView pool = CardLists.filter(pool(part, List.of(ZoneType.Battlefield), false),
                    ability.isCrew() ? CardPredicates.CAN_CREW : CardPredicates.CAN_TAP);
            return pilotPays(part, super.visit(part), pool, "Tap");
        }

        /** Crew, saddle, teamwork: Forge's AI said which creatures until 2026-12-25, and Llanowar Elves crewed before they gave mana. */
        private PaymentDecision crew(CostTapType part) {
            PaymentDecision ai = super.visit(part);
            String[] type = part.getType().split("\\+withTotalPowerGE");
            List<Card> can = CardLists.filter(CardLists.getValidCards(player.getCardsIn(ZoneType.Battlefield), type[0].split(";"), player, source, ability),
                    ability.isCrew() ? CardPredicates.CAN_CREW : CardPredicates.CAN_TAP);
            int least = Integer.parseInt(type[1]);
            ToIntFunction<Card> power = c -> CardLists.getTotalPower(List.of(c), ability);
            if (ai == null || ai.cards.isEmpty() || can.size() < 2 || can.stream().mapToInt(power).sum() - can.stream().mapToInt(power).min().orElse(0) < least
                    && can.stream().allMatch(c -> power.applyAsInt(c) > 0) || inLoop("the crew")) {
                return ai; // all of them, where none can be left out
            }
            List<Card> chosen = pickWorth(sourceName(ability), "Tap creatures to pay: " + spellText(ability).split(" \\(")[0], can, least, "power", power);
            return chosen == null ? ai : PaymentDecision.card(chosen);
        }

        @Override
        public PaymentDecision visit(CostUntapType part) {
            CardCollectionView pool = CardLists.filter(pool(part, List.of(ZoneType.Battlefield), true), Card::isTapped);
            return pilotPays(part, super.visit(part), pool, "Untap");
        }

        @Override
        public PaymentDecision visit(CostReturn part) {
            return pilotPays(part, super.visit(part), pool(part, List.of(ZoneType.Battlefield), false), "Return");
        }

        @Override
        public PaymentDecision visit(CostPutCardToLib part) {
            return pilotPays(part, super.visit(part), pool(part, List.of(part.getFrom()), part.isSameZone()), "Put into the library");
        }

        @Override
        public PaymentDecision visit(CostReveal part) {
            if ("Hand".equals(part.getType()) || part.getType().contains("SameColor")) {
                return super.visit(part);
            }
            return pilotPays(part, super.visit(part), pool(part, part.getRevealFrom(), false), "Reveal");
        }

        // Those below were Forge's AI's until 2026-12-24, unasked: Murk Strider took the largest card out of exile.

        @Override
        public PaymentDecision visit(CostBehold part) {
            return pilotPays(part, super.visit(part), pool(part, part.getRevealFrom(), false), "Behold");
        }

        @Override
        public PaymentDecision visit(CostBeholdExile part) {
            return pilotPays(part, super.visit(part), pool(part, part.getRevealFrom(), false), "Behold and exile");
        }

        @Override
        public PaymentDecision visit(CostExiledMoveToGrave part) {
            return pilotPays(part, super.visit(part), pool(part, List.of(ZoneType.Exile), true), "Put into the graveyard");
        }

        @Override
        public PaymentDecision visit(CostExert part) {
            return pilotPays(part, super.visit(part), pool(part, List.of(ZoneType.Battlefield), true), "Exert");
        }

        @Override
        public PaymentDecision visit(CostGainControl part) {
            return pilotPays(part, super.visit(part), CardLists.filter(pool(part, List.of(ZoneType.Battlefield), true), c -> c.canBeControlledBy(player)),
                    "Gain control of");
        }

        @Override
        public PaymentDecision visit(CostPutCounter part) {
            if (part.payCostFromSource()) {
                return super.visit(part);
            }
            return pilotPays(part, super.visit(part), CardLists.filter(pool(part, List.of(ZoneType.Battlefield), true),
                    CardPredicates.canReceiveCounters(part.getCounter())), "Put the counter on");
        }

        @Override
        public PaymentDecision visit(CostUnattach part) {
            return pilotPays(part, super.visit(part), part.findCardToUnattach(source, player, ability), "Unattach");
        }

        @Override
        public PaymentDecision visit(CostForage part) {
            CardCollectionView food = CardLists.filter(player.getCardsIn(ZoneType.Battlefield), CardPredicates.isType("Food"),
                    CardPredicates.canBeSacrificedBy(ability, isEffect()));
            CardCollectionView dead = CardLists.filter(player.getCardsIn(ZoneType.Graveyard), CardPredicates.canExiledBy(ability, isEffect()));
            boolean eats = !food.isEmpty();
            if (eats && dead.size() >= 3 && !inLoop("how to forage")) {
                Integer way = chooseLabel(sourceName(ability), "Forage", List.of("Sacrifice a Food", "Exile three cards from your graveyard"), false);
                eats = way == null || way == 0;
            }
            return eats ? pilotPays(part, PaymentDecision.card(food.get(0)), food, "Sacrifice")
                    : dead.size() < 3 ? null : pilotPays(part, PaymentDecision.card(new CardCollection(dead.subList(0, 3))), dead, "Exile");
        }

        @Override
        public PaymentDecision visit(CostCollectEvidence part) {
            PaymentDecision ai = super.visit(part);
            CardCollectionView dead = CardLists.filter(player.getCardsIn(ZoneType.Graveyard), CardPredicates.canExiledBy(ability, isEffect()));
            int least = part.getAbilityAmount(ability);
            if (ai == null || dead.size() == ai.cards.size() || inLoop("the evidence collected")) {
                return ai;
            }
            List<Card> chosen = pickWorth(sourceName(ability), "Exile cards from your graveyard to pay: " + part, dead, least, "mana value", Card::getCMC);
            return chosen == null ? ai : PaymentDecision.card(chosen);
        }

        @Override
        public PaymentDecision visit(CostRemoveCounter part) {
            PaymentDecision ai = super.visit(part);
            if (ai == null || part.payCostFromSource() || part.getType().equals("OriginalHost")) {
                return ai;
            }
            // all of them from one card, as Forge has it
            int n = ai.counterTable.values().stream().mapToInt(java.util.Collection::size).sum();
            List<Card> have = CardLists.filter(CardLists.getValidCards(player.getCardsIn(part.zone), part.getType().split(";"), player, source, ability),
                    c -> c.getCounters(part.counter) >= n);
            if (n == 0 || have.size() < 2 || inLoop("the counters a cost is paid with")) {
                return ai;
            }
            List<Card> chosen = pickCards(sourceName(ability), "Choose where to remove " + n + " " + part.counter.getName() + " counter(s) to pay", spellText(ability),
                    have, 1, 1, false);
            return chosen == null || chosen.isEmpty() ? ai : PaymentDecision.counters(table(Map.of(chosen.get(0), Map.of(part.counter, n))));
        }

        @Override
        public PaymentDecision visit(CostRemoveAnyCounter part) {
            PaymentDecision ai = super.visit(part);
            int n = part.getAbilityAmount(ability);
            CardCollectionView from = part.payCostFromSource() ? new CardCollection(ability.getHostCard())
                    : CardLists.getValidCards(player.getCardsIn(ZoneType.Battlefield), part.getType().split(";"), player, source, ability);
            JsonArray opts = new JsonArray();
            List<Map.Entry<Card, CounterType>> all = new ArrayList<>();
            int have = 0;
            for (Card c : from) {
                List<CounterType> types = new ArrayList<>(c.getCounters().elementSet());
                types.sort(java.util.Comparator.comparing(CounterType::getName)); // the same order every time
                for (CounterType type : types) {
                    if (part.counter == null || part.counter.equals(type)) {
                        JsonObject o = option(opts, type.getName() + " counter of " + c.getName() + " (it has " + c.getCounters(type) + ")");
                        o.addProperty("id", c.getId());
                        o.addProperty("copies", c.getCounters(type));
                        all.add(Map.entry(c, type));
                        have += c.getCounters(type);
                    }
                }
            }
            if (n <= 0 || have < n) {
                return ai;
            }
            if (all.size() > 1 && have > n && inLoop("the counters a cost is paid with") && ai != null) {
                return ai;
            }
            List<Integer> picked = null;
            if (all.size() > 1 && have > n) {
                tellApart(opts, all.stream().map(Map.Entry::getKey).toList());
                JsonObject f = frame(sourceName(ability), "Remove " + n + " counter(s) to pay: " + part, spellText(ability), opts, n, n);
                f.addProperty("repeats", true);
                picked = choose("choose_cards", f);
                if (picked == null && ai != null) {
                    return ai;
                }
            }
            Map<Card, Map<CounterType, Integer>> taken = new LinkedHashMap<>();
            for (int i = 0, left = n; picked == null && i < all.size() && left > 0; i++) { // no choice, or no answer: the first there are
                int take = Math.min(left, opts.get(i).getAsJsonObject().get("copies").getAsInt());
                taken.computeIfAbsent(all.get(i).getKey(), c -> new LinkedHashMap<>()).put(all.get(i).getValue(), take);
                left -= take;
            }
            if (picked != null) {
                picked.forEach(i -> taken.computeIfAbsent(all.get(i).getKey(), c -> new LinkedHashMap<>()).merge(all.get(i).getValue(), 1, Integer::sum));
            }
            return PaymentDecision.counters(table(taken));
        }

        private static GameEntityCounterTable table(Map<Card, Map<CounterType, Integer>> taken) {
            GameEntityCounterTable table = new GameEntityCounterTable();
            taken.forEach((c, counters) -> counters.forEach((type, n) -> table.put(null, c, type, n)));
            return table;
        }
    }

    @Override
    public CardCollectionView choosePermanentsToDestroy(SpellAbility sa, int min, int max,
                                                        CardCollectionView valid, String message) {
        if (!bypassLlm() && forced(valid, min)) {
            return new CardCollection(valid);
        }
        if (bypassLlm() || valid == null || valid.isEmpty() || inLoop("choosePermanentsToDestroy")) {
            return super.choosePermanentsToDestroy(sa, min, max, valid, message);
        }
        try {
            List<Card> list = new ArrayList<>();
            for (Card c : valid) list.add(c);
            String title = (message != null && !message.isEmpty())
                    ? ("Destroy " + min + (max > min ? " to " + max : "") + " " + message)
                    : "Choose permanent(s) to destroy";
            List<Card> chosen = askLlmChooseCardsFromList(list, sa, title, min, max, min == 0);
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
        if (bypassLlm() || spells == null || spells.size() <= 1 || inLoop("chooseSingleSpellForEffect")) {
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
        if (bypassLlm() || spells == null || spells.size() <= num || inLoop("chooseSpellAbilitiesForEffect")) {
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

    /**
     * New targets for one part of a spell or ability, as many as it had (Deflecting Swat, Misdirection, a copy that may
     * choose new targets): the pilot chooses, its current targets marked; an amount divided among them stays divided as
     * it was, in the order the targets are chosen. The targets are set on the part, as Forge expects (it reads them
     * there); until 2026-12-16 they were only returned, so a redirect the pilot chose did not happen.
     */
    @Override
    public TargetChoices chooseNewTargetsFor(SpellAbility ability, Predicate<GameObject> filter, boolean optional) {
        SpellAbility sa = unwrap(ability);
        if (bypassLlm() || sa == null || !sa.usesTargeting() || sa.getTargetRestrictions() == null
                || inLoop("new targets")) {
            return super.chooseNewTargetsFor(ability, filter, optional);
        }
        TargetChoices old = sa.getTargets();
        int n = old.size();
        if (n == 0) {
            return null;
        }
        List<Integer> divided = sa.isDividedAsYouChoose() ? new ArrayList<>(old.getDividedValues()) : null;
        try {
            sa.resetTargets();
            List<GameObject> cands = targetCandidates(sa, filter);
            List<GameObject> current = new ArrayList<>(old);
            if (cands.size() < n || (cands.size() == n && cands.containsAll(current))) {
                sa.setTargets(old);
                return null; // no other choice
            }
            String title = (optional ? "Choose the targets (you may keep the current ones)" : "Choose new targets")
                    + (divided != null ? "; the amounts stay " + divided + ", in the order you choose them" : "");
            List<GameObject> picked = pickTargets(sa, title, cands, n, n, current);
            if (picked != null && picked.size() == n) {
                TargetChoices tc = new TargetChoices();
                for (int i = 0; i < n; i++) {
                    GameObject o = picked.get(i);
                    if (!sa.canTarget(o)) {
                        sa.setTargets(old);
                        fallback("bridge: new targets: a target broke a rule across the targets of " + sourceName(sa));
                        return super.chooseNewTargetsFor(ability, filter, optional);
                    }
                    sa.getTargets().add(o);
                }
                if (divided != null && divided.size() == n) {
                    for (int i = 0; i < n; i++) {
                        sa.addDividedAllocation(picked.get(i), divided.get(i));
                    }
                }
                return sa.getTargets();
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] chooseNewTargetsFor fallback: " + e);
            fallback("bridge: chooseNewTargetsFor: " + e);
        }
        sa.setTargets(old);
        return super.chooseNewTargetsFor(ability, filter, optional);
    }

    /**
     * A copy of a spell that "may choose new targets" (the copies of Narset's Reversal, Alania, Twincast): the pilot
     * chooses the targets of each part of it, a mode of a modal spell and a sub-ability as well, the current ones marked.
     * Until 2026-12-16 Forge's AI chose them, so a pilot could never aim a copy at another of its own spells, as Alania's
     * copy of Narset's Reversal aimed at the original Reversal, the loop that returns Reversal and an extra-turn spell to
     * hand each turn; and later, only the first part of a copy was the pilot's. A copy whose targets another player
     * chooses stays with the AI.
     */
    @Override
    protected void chooseNewTargetsForCopy(SpellAbility copy) {
        boolean targetingPlayer = false;
        for (SpellAbility s = copy; s != null; s = s.getSubAbility()) {
            targetingPlayer |= s.hasParam("TargetingPlayer");
        }
        if (bypassLlm() || copy == null || targetingPlayer || !chainTargets(copy) || inLoop("a copy's targets")) {
            super.chooseNewTargetsForCopy(copy);
            return;
        }
        for (SpellAbility s = copy; s != null; s = s.getSubAbility()) {
            if (s.usesTargeting()) {
                chooseNewTargetsFor(s, null, true);
            }
        }
    }

    @Override
    public boolean chooseCardsPile(SpellAbility sa, CardCollectionView pile1, CardCollectionView pile2, String faceUp) {
        if (bypassLlm() || inLoop("chooseCardsPile")) {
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
        if (bypassLlm() || options == null || options.size() <= 1 || inLoop("vote")) {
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

    /**
     * The colors of mana added "in any combination of colors": one question for all of it. Forge's default asks a color
     * at a time, so Klauth, Unrivaled Ancient attacking with 8 power was 8 questions (111 in the 2026-12-19 Sonnet suite).
     */
    @Override
    public Map<Byte, Integer> specifyManaCombo(SpellAbility sa, ColorSet colorSet, int manaAmount, boolean different) {
        List<MagicColor.Color> list = new ArrayList<>();
        if (colorSet != null) {
            for (MagicColor.Color c : colorSet) list.add(c);
        }
        if (bypassLlm() || manaAmount < 2 || list.size() < 2 || different && list.size() < manaAmount
                || inLoop("specifyManaCombo")) {
            return super.specifyManaCombo(sa, colorSet, manaAmount, different);
        }
        try {
            JsonArray opts = new JsonArray();
            for (MagicColor.Color c : list) {
                option(opts, c.getName());
            }
            JsonObject f = frame(sourceName(sa), "Choose the colors of " + manaAmount + " mana",
                    different ? "Each a different color." : "One color for each mana; a color may be chosen more than once.",
                    opts, manaAmount, manaAmount);
            if (!different) {
                f.addProperty("repeats", true);
            }
            List<Integer> picked = choose("choose_entity", f);
            if (picked != null && picked.size() == manaAmount) {
                Map<Byte, Integer> out = new HashMap<>();
                for (int i : picked) {
                    out.merge(list.get(i).getColorMask(), 1, Integer::sum);
                }
                return out;
            }
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] specifyManaCombo fallback: " + e);
            fallback("bridge: specifyManaCombo: " + e);
        }
        return super.specifyManaCombo(sa, colorSet, manaAmount, different);
    }

    @Override
    public byte chooseColor(String message, SpellAbility sa, ColorSet colors) {
        if (bypassLlm() || colors == null || inLoop("chooseColor")) {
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
        if (bypassLlm() || colors == null || inLoop("chooseColorAllowColorless")) {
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

    // ---- Choices Forge's AI made in silence until 2026-12-24 -------------------------------------------------------

    private interface Asked<T> {
        T ask() throws Exception;
    }

    /** The pilot's answer to `ask`, or null (Forge's AI answers) when there is none; what goes wrong is counted. */
    private <T> T asked(String what, Asked<T> ask) {
        if (bypassLlm() || inLoop(what)) {
            return null;
        }
        try {
            return ask.ask();
        } catch (Exception e) {
            System.err.println("[fcsim-bridge] " + what + " fallback: " + e);
            fallback("bridge: " + what + ": " + e);
            return null;
        }
    }

    /** Distorting Lens, Iona, Painter's Servant: every "choose a color" of an effect. */
    @Override
    public ColorSet chooseColors(String message, SpellAbility sa, int min, int max, ColorSet options) {
        List<MagicColor.Color> list = new ArrayList<>();
        for (MagicColor.Color c : options) list.add(c);
        ColorSet chosen = list.size() <= min ? null : asked("chooseColors", () -> {
            JsonArray opts = new JsonArray();
            for (MagicColor.Color c : list) {
                option(opts, c.getName());
            }
            List<Integer> picked = choose("choose_entity", frame(sourceName(sa), max == 1 ? "Choose a color" : StateSerializer.clip(message, 200),
                    spellText(sa), opts, min, Math.min(max, list.size())));
            return picked == null ? null : ColorSet.fromNames(picked.stream().map(i -> list.get(i).getName()).toList());
        });
        return chosen != null ? chosen : super.chooseColors(message, sa, min, max, options);
    }

    @Override
    public String chooseKeywordForPump(List<String> options, SpellAbility sa, String prompt, Card tgtCard) {
        Integer i = options.size() < 2 ? null : asked("chooseKeywordForPump", () ->
                chooseLabel(sourceName(sa), "Choose the ability " + (tgtCard != null ? tgtCard.getName() + " " : "") + "gains", options, false));
        return i != null ? options.get(i) : super.chooseKeywordForPump(options, sa, prompt, tgtCard);
    }

    /** "Discard two cards unless you discard an artifact card." */
    @Override
    public CardCollectionView chooseCardsToDiscardUnlessType(int num, CardCollectionView hand, String[] types, SpellAbility sa) {
        List<Card> fits = CardLists.filter(hand, CardPredicates.restriction(types, sa.getActivatingPlayer(), sa.getHostCard(), sa));
        List<Card> chosen = asked("chooseCardsToDiscardUnlessType", () -> {
            Boolean one = fits.isEmpty() || hand.size() < 2 ? Boolean.valueOf(!fits.isEmpty()) : chooseYesNo(sourceName(sa), "Choose what to discard", spellText(sa),
                    "Discard one card: " + String.join(" or ", types).toLowerCase(), "Discard " + num + " cards");
            return one == null ? null : one ? pickCards(sourceName(sa), "Choose the card to discard", spellText(sa), fits, 1, 1, false)
                    : pickCards(sourceName(sa), "Choose " + num + " cards to discard", spellText(sa), new ArrayList<>(hand), Math.min(num, hand.size()), num, false);
        });
        return chosen != null ? new CardCollection(chosen) : super.chooseCardsToDiscardUnlessType(num, hand, types, sa);
    }

    /** One card of each kind ("a creature card and a land card") from the cards looked at. */
    @Override
    public CardCollection chooseCardsForEffectMultiple(Map<String, CardCollection> kinds, SpellAbility sa, String title, boolean optional) {
        CardCollection chosen = asked("chooseCardsForEffectMultiple", () -> {
            CardCollection all = new CardCollection();
            for (Map.Entry<String, CardCollection> kind : new TreeMap<>(kinds).entrySet()) {
                List<Card> cards = new ArrayList<>(kind.getValue());
                cards.removeAll(all);
                List<Card> one = cards.isEmpty() ? cards : pickCards(sourceName(sa), "Choose a card: " + kind.getKey().replace('.', ' ').toLowerCase(),
                        spellText(sa), cards, optional ? 0 : 1, 1, false);
                if (one == null) {
                    return null;
                }
                all.addAll(one);
            }
            return all;
        });
        return chosen != null ? chosen : super.chooseCardsForEffectMultiple(kinds, sa, title, optional);
    }

    @Override
    public List<Card> exertAttackers(List<Card> attackers) {
        List<Card> chosen = asked("exertAttackers", () -> pickCards("", "Choose the attackers to exert, if any",
                "An exerted creature won't untap during your next untap step.", attackers, 0, attackers.size(), false));
        return chosen != null ? chosen : super.exertAttackers(attackers);
    }

    @Override
    public List<Card> enlistAttackers(List<Card> attackers) {
        int most = Math.min(attackers.size(), CostEnlist.getCardsForEnlisting(player).size());
        List<Card> chosen = most == 0 ? List.of() : asked("enlistAttackers", () -> pickCards("", "Choose the attackers that enlist, if any",
                "As it attacks, tap a nonattacking creature you control without summoning sickness; the attacker gets that creature's power added until end of turn.",
                attackers, 0, most, false));
        return chosen != null ? chosen : super.enlistAttackers(attackers);
    }

    /** The room of a dungeon to go on to, or the dungeon. */
    @Override
    public ICardFace chooseSingleCardFace(SpellAbility sa, List<ICardFace> faces, String message) {
        Integer i = faces.size() < 2 ? null : asked("chooseSingleCardFace", () -> chooseLabel(sourceName(sa), StateSerializer.clip(message, 200),
                faces.stream().map(f -> f.getName() + (f.getOracleText() == null || f.getOracleText().isEmpty() ? "" : ": " + StateSerializer.clip(f.getOracleText(), 400))).toList(), false));
        return i != null ? faces.get(i) : super.chooseSingleCardFace(sa, faces, message);
    }

    /** Which door of a Room to unlock or to lock. */
    @Override
    public CardState chooseSingleCardState(SpellAbility sa, List<CardState> states, String message, Map<String, Object> params) {
        Integer i = states.size() < 2 ? null : asked("chooseSingleCardState", () ->
                chooseLabel(sourceName(sa), message, states.stream().map(CardState::getName).toList(), false));
        return i != null ? states.get(i) : super.chooseSingleCardState(sa, states, message, params);
    }

    /** Which of a spell's targets Spellskite and the like take over. */
    @Override
    public Pair<SpellAbilityStackInstance, GameObject> chooseTarget(SpellAbility sa, List<Pair<SpellAbilityStackInstance, GameObject>> all) {
        Integer i = all.size() < 2 ? null : asked("chooseTarget", () -> chooseLabel(sourceName(sa), "Choose the target to change",
                all.stream().map(p -> sourceName(p.getKey().getSpellAbility()) + " targeting " + (p.getValue() instanceof Player who ? playerLabel(who) : String.valueOf(p.getValue()))).toList(), false));
        return i != null ? all.get(i) : super.chooseTarget(sa, all);
    }

    @Override
    public String chooseProtectionType(SpellAbility sa, List<String> choices) {
        if (bypassLlm() || choices == null || choices.size() <= 1 || inLoop("chooseProtectionType")) {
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
