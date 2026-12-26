package fcsim.forge;

import forge.game.keyword.Keyword;
import forge.game.mana.ManaConversionMatrix;
import com.google.common.collect.ListMultimap;
import com.google.gson.JsonObject;
import forge.LobbyPlayer;
import forge.StaticData;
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
import forge.game.combat.Combat;
import forge.game.cost.Cost;
import forge.game.cost.CostDecisionMakerBase;
import forge.game.cost.CostEnlist;
import forge.game.cost.CostPart;
import forge.game.cost.CostPartMana;
import forge.game.cost.CostPayLife;
import forge.game.cost.CostPayment;
import forge.game.cost.CostSacrifice;
import forge.game.cost.CostTap;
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
import forge.util.Localizer;
import forge.util.collect.FCollectionView;
import org.apache.commons.lang3.tuple.ImmutablePair;
import org.apache.commons.lang3.tuple.Pair;

import forge.game.staticability.StaticAbilityMode;

import static fcsim.forge.Labels.amountIn;
import static fcsim.forge.Labels.inWords;
import static fcsim.forge.Labels.or;
import static fcsim.forge.Labels.payLabel;
import static fcsim.forge.Labels.shortText;
import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;
import static fcsim.forge.StateSerializer.clip;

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
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.function.Predicate;
import java.util.function.Supplier;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

/**
 * Hybrid Forge + LLM PlayerController.
 *
 * Extends PlayerControllerAi so Forge's rules engine + heuristic AI handle System-1 mechanics
 * (mana tapping, mandatory triggers, rollback, simulation copies, exotic card fallbacks), while
 * delegating high-level System-2 decisions (mulligans, priority actions, combat, modes, targets,
 * tutors, key confirms) over JSON-RPC to Python fcsim agents.
 */
public final class LlmPlayerController extends PlayerControllerAi {
    /** Asks the seat's pilot about this player's decisions. */
    final Questions ask;
    private final Game game;
    private final Combats combats;
    private final CardMoves moves;
    private final Triggers triggers;

    LlmPlayerController(Game game, Player player, LobbyPlayer lobby, Seat seat, PuzzleMode puzzle) {
        this(player, lobby, new Questions(game, player, seat, puzzle));
    }

    private LlmPlayerController(Player player, LobbyPlayer lobby, Questions ask) {
        super(ask.game, player, lobby);
        this.ask = ask;
        this.game = ask.game;
        this.combats = new Combats(ask);
        this.moves = new CardMoves(ask, this::reveal);
        this.triggers = new Triggers(ask);
    }

    /** What makes another player's decisions for this seat: its questions are about that player, and go to this seat's pilot. */
    LlmPlayerController decidingFor(Player controlled) {
        Questions own = controlled.getController() instanceof LlmPlayerController llm ? llm.ask : null;
        return new LlmPlayerController(controlled, getLobbyPlayer(), ask.about(controlled, own));
    }

    private int stackUsedAtBegin = -1; // the turn in whose beginning of combat this seat saw something on the stack

    // Anti-loop & smart auto-pass state
    private String lastStateKey = "";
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

    @Override
    public void reveal(CardCollectionView cards, ZoneType zone, Player owner, String messagePrefix, boolean addSuffix) {
        ask.memory.saw(cards);
        super.reveal(cards, zone, owner, messagePrefix, addSuffix);
    }

    @Override
    public void reveal(List<forge.game.card.CardView> cards, ZoneType zone, forge.game.player.PlayerView owner, String messagePrefix,
                       boolean addSuffix) {
        if (cards != null) {
            cards.forEach(cv -> ask.memory.saw(cv.getId()));
        }
        super.reveal(cards, zone, owner, messagePrefix, addSuffix);
    }

    /** The pilot decides what a play is worth: Forge's AI kept back a planeswalker's last loyalty, by the toss of a coin (2026-12-25). */
    @Override
    public boolean weighsCosts() {
        return ask.off();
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
            ask.underway.tried.clear();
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

    private static final int MAX_LOOP_STEPS = 10;

    // ---- Mulligans and the opening hand ------------------------------------------------------------------------------

    @Override
    public boolean mulliganKeepHand(Player firstPlayer, int cardsToReturn) {
        Boolean keep = ask.alwaysAsked("mulligan", () -> {
            Frame f = new Frame();
            f.option(cardsToReturn > 0
                    ? "Keep this hand, then put " + cardsToReturn + " of its cards on the bottom of your library"
                    : "Keep this hand").addProperty("cards_to_bottom", cardsToReturn);
            f.option("Mulligan: shuffle this hand into your library and draw a new one");
            String first = firstPlayer != null ? "First player: " + firstPlayer.getName() + "." : "";
            return ask.pickOne("mulligan", f.ask("", "Keep or mulligan your opening hand", first, 1, 1), List.of(true, false));
        });
        return keep != null ? keep : super.mulliganKeepHand(firstPlayer, cardsToReturn);
    }

    @Override
    public CardCollectionView tuckCardsViaMulligan(CardCollectionView hand, int cardsToReturn) {
        List<Card> chosen = cardsToReturn <= 0 || hand.size() <= cardsToReturn ? null : ask.alwaysAsked("mulligan_bottom", () -> {
            Frame f = new Frame();
            hand.forEach(c -> ask.labels.cardOption(f, c, false));
            String title = "Put " + cardsToReturn + " card(s) from your hand on the bottom of your library";
            return ask.pick("mulligan_bottom", f.ask("", title, null, cardsToReturn, cardsToReturn), new ArrayList<>(hand));
        });
        return chosen != null ? new CardCollection(chosen) : super.tuckCardsViaMulligan(hand, cardsToReturn);
    }

    /** What to do with cards in the opening hand that may act before the game (Leyline, Chancellor, Gemstone Caverns). */
    @Override
    public List<SpellAbility> chooseSaToActivateFromOpeningHand(List<SpellAbility> usable) {
        List<SpellAbility> chosen = usable == null || usable.isEmpty() ? null : ask.alwaysAsked("chooseSaToActivateFromOpeningHand", () ->
                ask.some("choose_cards", "", "Before the game: choose which of these to use", null, usable,
                        sa -> sourceName(sa) + ": " + clip(sa.getDescription(), 220), 0, usable.size()));
        return chosen != null ? chosen : super.chooseSaToActivateFromOpeningHand(usable);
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
                ask.seat.fellBack("bridge: the mana of " + c.getName() + ": " + e);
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
                    ask.seat.fellBack("bridge: tapping " + c.getName() + ": " + e);
                }
            }
        }
        return Math.max(0, player.getManaPool().totalMana() - before);
    }

    private List<SpellAbility> collectPlayableOptions() {
        return collectPlayableOptions(false);
    }

    private List<SpellAbility> collectPlayableOptions(boolean ignoreFailedPhase) {
        List<PuzzleReplay.Play> known = ask.puzzle.replay == null ? null : ask.puzzle.replay.next();
        List<SpellAbility> again = known == null ? null : playableAgain(known);
        if (again != null) {
            return again;
        }
        Map<SpellAbility, PuzzleReplay.Play> told = new java.util.IdentityHashMap<>();
        List<SpellAbility> found = workOutPlayableOptions(ignoreFailedPhase, told);
        if (ask.puzzle.replay != null && known == null) {
            ask.puzzle.replay.found(found.stream().map(told::get).toList());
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
                            if (!ask.underway.tried.contains(key) && seen.add(key)) {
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
            if (!c.isInPlay() || !c.isToken() || alike.merge(Alike.key(c), 1, Integer::sum) <= 10) {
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
                            if (!ignoreFailedPhase && !ask.puzzle.everyMana && !sa.isSpell() && sa.getApi() == ApiType.Untap
                                    && sa.getSubAbility() == null && !ManaAbilities.givesUpMore(sa)) {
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
                boolean blocked = !ignoreFailedPhase && (ask.underway.tried.contains(key) || failedCardIdsInPhase.contains(cardKey));
                if (!blocked && seen.add(key)) {
                    results.add(sa);
                }
            } catch (Exception e) {
                ask.seat.fellBack("bridge: whether to offer " + sourceName(sa) + ": " + e);
            }
        }
        // Mana abilities that cost more than a tap are plays too: what they give up is the point of them (Ashnod's Altar in a
        // loop, a Food for Gilded Goose under Ygra), and Vivi Ornitier's {0} is mana Forge's payer does not find. Until
        // 2026-12-23 they were only ever used by that payer, on creatures of its choosing. They wake the pilot by
        // themselves only on its own turn, or in a puzzle, where every answer of an opponent is to be tried.
        boolean mine = game.getPhaseHandler().isPlayerTurn(player);
        if (!results.isEmpty() || mine || ask.puzzle.everyMana) {
            boolean worthTapping = !results.isEmpty() || mayTapInAnswer();
            Set<String> alikeMana = new HashSet<>();
            for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
                for (SpellAbility ma : c.getManaAbilities()) {
                    try {
                        ma.setActivatingPlayer(player);
                        told.put(ma, new PuzzleReplay.Play(c.getId(), PuzzleReplay.Kind.MANA, saKey(ma), met.merge("mana " + saKey(ma), 1, Integer::sum) - 1));
                        boolean ownWay = ManaAbilities.givesUpMore(ma);
                        boolean byHand = ask.puzzle.tapsByHand(ask.seat) && worthTapping;
                        // one that sacrifices its source asks too where every mana ability is offered: Heart of Ramos may be
                        // worth more in the graveyard (2026-12-24)
                        // and a land that hurts or feeds someone when it is tapped: at exactly 10 life an opponent's Adarkar
                        // Wastes is an answer to Hidetsugu's Second Rite (2026-12-24)
                        boolean forItself = ask.puzzle.everyMana && ManaAbilities.doesMore(ma);
                        if (!ownWay && !byHand && !forItself && !(ManaAbilities.sacrificesItself(ma) && (ask.puzzle.everyMana || !results.isEmpty())) || ask.underway.tried.contains(saKey(ma))
                                || !ma.canPlay() || ma.isForbidden(player) || !ComputerUtilCost.canPayCost(ma, player, false)
                                || !alikeMana.add(Alike.key(c) + ma.getDescription())) {
                            continue;
                        }
                        results.add(ma);
                    } catch (Exception e) {
                        ask.seat.fellBack("bridge: whether to offer the mana of " + c.getName() + ": " + e);
                    }
                }
            }
        }
        // Plays the pilot cannot tell apart are offered once: two "you may play" permissions on one card (Flameshape's)
        // made two options "Cast Narset's Reversal (face down) {U}{U} from exile" (pod 1302, 2026-12-19 Haiku suite).
        Set<String> shown = new HashSet<>();
        results.removeIf(sa -> {
            JsonObject o = ask.plays.option(new Frame(), sa);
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

    /** In a puzzle that begins in the upkeep, that step is one to act in like any other. */
    private boolean asksInUpkeep = false;

    void askInUpkeep() { asksInUpkeep = true; }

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
        if (costs.isEmpty() || ask.inLoop("optional costs")) {
            return sa;
        }
        Frame f = new Frame();
        for (OptionalCostValue v : costs) {
            f.option("Pay " + v.toString());
        }
        List<Integer> picked = ask.choose("choose_modes", f.ask(sourceName(sa), "Choose the optional costs to pay, if any",
                spellText(sa), 0, costs.size()));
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
        if (ask.off() || max <= 0 || ask.inLoop("how often to pay a keyword's cost")) {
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
        Integer n = ask.numberIn(sourceName(sa), "How many times to pay " + what + " (" + cost.toSimpleString() + " each)",
                prompt != null ? clip(prompt, 260) : spellText(sa), 0, most);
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

    private void endLoop() {
        activeLoop = null;
        ask.underway.looping = false;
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
            endLoop();
            return null;
        }
        if (activeLoop.hasDrawStep && player.getCardsIn(ZoneType.Library).size() <= 3) {
            endLoop();
            return null;
        }
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (!activeLoop.baseStackIds.contains(si.getId()) && !player.equals(si.getActivatingPlayer())) {
                // An opponent responded to our loop! Abort immediately and wake up LLM!
                endLoop();
                return null;
            }
        }
        // Let our own loop step / trigger resolve on the stack before starting the next step
        if (game.getStack().size() > activeLoop.baseStackSize) {
            ask.seat.passedUnasked();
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
            endLoop();
            return null;
        }
        if (!populateStepTargets(chosen, step)) {
            endLoop();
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
        if (ask.off()) {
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
            ask.seat.passedUnasked();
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
                ask.seat.passedUnasked();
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
                ask.seat.passedUnasked();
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
            ask.seat.passedUnasked();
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
                        + clip(topSi.getStackDescription(), 80);
                if (passedTriggerKeys.contains(topTriggerKey) && !ask.puzzle.everyMana) {
                    ask.seat.passedUnasked();
                    return null;
                }
            }
        }

        // Already passed in this exact state
        if (passedStateKeys.contains(lastStateKey)) {
            ask.seat.passedUnasked();
            return null;
        }

        // A priority window is skipped only when there is nothing the seat could play in it. Until 2026-12-16 the pilot
        // was asked only in its main phases, at declare attackers and in an opponent's end step, so it could not cast
        // Savage Beating after blocks or flash in Venser on an opponent's main phase.
        List<SpellAbility> options = collectPlayableOptions();
        if (options.isEmpty()) {
            ask.seat.passedUnasked();
            return null;
        }

        // Auto-pass holding priority on our own stack when no opponent is on the stack and we have no stack-targeting play.
        // In a puzzle to answer one's own spell may be what wins (Blasphemous Act, and in answer to it the end of one's own elf).
        if (isMyTurn && !game.getStack().isEmpty() && !ask.puzzle.everyMana && shouldAutoPassOwnStack(phase, options)) {
            ask.seat.passedUnasked();
            return null;
        }

        // Auto-pass empty-stack own-turn transition steps (UPKEEP without top-of-library plays, DRAW before MAIN1,
        // COMBAT_BEGIN without Crew, post-damage combat steps before MAIN2) unless a phase-restricted play is available
        // (e.g. Savage Beating, Ninjutsu). Non-empty stacks (upkeep/combat triggers, opponent responses) always wake up.
        if (isMyTurn && game.getStack().isEmpty() && !hasPhaseRestrictedPlay(options)) {
            if (phase == PhaseType.DRAW
                    || phase == PhaseType.COMBAT_FIRST_STRIKE_DAMAGE && !ask.puzzle.everyMana
                    || phase == PhaseType.COMBAT_DAMAGE
                    || phase == PhaseType.COMBAT_END) {
                ask.seat.passedUnasked();
                return null;
            }
            // with no card left to draw, this is the last the seat gets to do
            if (phase == PhaseType.UPKEEP && !asksInUpkeep && !hasPreDrawLibraryPlay(options) && !player.getCardsIn(ZoneType.Library).isEmpty()) {
                ask.seat.passedUnasked();
                return null;
            }
            // where something was done in this step the seat may answer to what came of it: Peacekeeper was brought back here,
            // and it was not asked again before attackers (2026-12-24)
            if (phase == PhaseType.COMBAT_BEGIN && !hasCrewPlay(options) && stackUsedAtBegin != game.getPhaseHandler().getTurn()) {
                ask.seat.passedUnasked();
                return null;
            }
        }

        try {
            for (int floatAttempts = 0; floatAttempts < 2; floatAttempts++) {
                Frame f = ask.plays.options(options);
                int nPlays = options.size();
                List<String> actions = new ArrayList<>();
                actionOption(f, actions, "pass", isMyMain ? "Pass priority (go on to the next step)" : "Pass priority");
                if (!game.getStack().isEmpty()) {
                    actionOption(f, actions, "pass_stack", "Pass until the stack has resolved (you are asked again if a "
                            + "new spell or another kind of ability goes on it)");
                }
                if (isMyTurn && (phase == PhaseType.UPKEEP || phase == PhaseType.DRAW)) {
                    actionOption(f, actions, "pass_to_main1",
                            "Pass until your first main phase (wakes up if an opponent acts)");
                } else if (isMyTurn && (phase == PhaseType.MAIN1 || isCombatPhase(phase))) {
                    actionOption(f, actions, "pass_to_main2",
                            "Pass until your second main phase (wakes up if an opponent acts or blockers are declared)");
                }
                if (!isMyTurn || phase == PhaseType.MAIN2 || phase == PhaseType.END_OF_TURN) {
                    actionOption(f, actions, "pass_until_my_turn", "Pass until your next turn (you are asked again if a new "
                            + "spell or ability targets you or your permanents, or a third spell is cast this turn)");
                }
                if (floatAttempts == 0 && hasFloatableMana()) {
                    actionOption(f, actions, "float_mana", "Tap your untapped mana sources whose only cost is {T} and that "
                            + "deal you no damage, keep the mana in your pool, and choose again");
                }
                actionOption(f, actions, "loop", "Repeat a sequence of the plays above (you choose the steps, then the "
                        + "number of times; it stops if an opponent responds)");
                String active = game.getPhaseHandler().getPlayerTurn() != null ? game.getPhaseHandler().getPlayerTurn().getName() : "";
                String title = isMyMain ? "Your main phase, the stack is empty: choose a play or pass"
                        : isMyTurn ? "You have priority on your turn: choose a play or pass"
                        : "You have priority on " + active + "'s turn: choose a play or pass";
                f.ask("", title, null, 1, 1);
                f.facts.addProperty("is_my_main", isMyMain);
                f.facts.addProperty("stack_size", game.getStack().size());

                List<Integer> picked = ask.choose("choose_action", f);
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
                    ask.underway.tried.add(saKey(chosen));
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
                    ask.underway.tried.clear();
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
            ask.seat.failed("chooseSpellAbilityToPlay", e);
            return super.chooseSpellAbilityToPlay();
        }
    }

    private static void actionOption(Frame f, List<String> actions, String action, String label) {
        f.option(label).addProperty("action", action);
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
        if (ask.off() || sa == null || sa.isLandAbility()) {
            return super.playChosenSpellAbility(sa);
        }
        ask.underway.casting = sa.getHostCard();
        ask.underway.givenUp = null;
        try {
            if (!playWithRollback(sa, this::aimChain)) {
                ask.puzzle.undone = true;
            }
        } finally {
            ask.underway.casting = null;
            ask.underway.givenUp = null;
        }
        return true;
    }

    /** What is spliced onto a spell: Forge's AI added all that it liked of what could be paid for, unasked, until 2026-12-24. */
    @Override
    public List<Card> chooseCardsForSplice(SpellAbility sa, List<Card> cards) {
        if (ask.off() || ask.underway.casting == null || ask.inLoop("what to splice")) {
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
        List<Card> chosen = ask.cards(sa.getHostCard().getName(), "Splice: reveal any number of these cards, pay their splice costs too and "
                + "add their effects to the spell; they stay in your hand", null, payable, 0, payable.size(), false);
        return chosen == null ? List.of() : chosen;
    }

    /** Delve: which cards of the graveyard pay for generic mana, and how many (the rest is paid with mana). */
    @Override
    public CardCollectionView chooseCardsToDelve(int genericAmount, CardCollection grave) {
        // of a copy: Forge's AI takes what it would exile out of the list, and until 2026-12-23 the pilot was offered the rest
        CardCollectionView ai = super.chooseCardsToDelve(genericAmount, grave == null ? null : new CardCollection(grave));
        if (ask.off() || ask.underway.casting == null || grave == null || grave.isEmpty() || genericAmount <= 0
                || ask.inLoop("the cards to delve")) {
            return ai;
        }
        int most = Math.min(grave.size(), genericAmount);
        try {
            List<Card> chosen = ask.cards(ask.underway.casting.getName(), "Delve: exile up to " + most + " card(s) from your graveyard, each "
                    + "paying {1}", "The generic mana you do not delve is paid with mana; Forge's AI would exile " + ai.size() + ".",
                    grave, 0, most, false);
            if (chosen != null) {
                return new CardCollection(chosen);
            }
        } catch (Exception e) {
            ask.seat.failed("chooseCardsToDelve", e);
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
        if (ask.off() || ask.underway.casting != null && ask.inLoop("what to tap for the cost")) {
            return super.chooseCardsForConvokeOrImprovise(sa, cost, untapped, artifacts, creatures, most);
        }
        boolean colors = creatures && !artifacts;
        int limit = most != null ? most : Integer.MAX_VALUE;
        if (ask.underway.casting == null) { // could it be paid for? With everything that does not make mana anyway
            return tapped(cost, CardLists.filter(untapped, c -> c.getManaAbilities().stream().noneMatch(SpellAbility::canPlay)), colors, limit);
        }
        int max = Math.min(limit, tapped(cost, untapped, colors, limit).size());
        if (max == 0) {
            return new HashMap<>();
        }
        try {
            String how = colors ? "Convoke: tap up to " + max + " of your creatures, each paying {1} or one mana of its color"
                    : (creatures ? "Tap up to " + max + " of your artifacts and creatures" : "Improvise: tap up to " + max + " of your artifacts") + ", each paying {1}";
            List<Card> chosen = ask.cards(ask.underway.casting.getName(), how, "The cost is " + cost + ". What you do not pay this way is paid with mana, of which you "
                    + "can make about " + ComputerUtilMana.getAvailableManaEstimate(player, true) + "; if that is too little, the spell is not cast.",
                    untapped, 0, max, false);
            if (chosen != null) {
                return tapped(cost, chosen, colors, limit);
            }
        } catch (Exception e) {
            ask.seat.failed("chooseCardsForConvokeOrImprovise", e);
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
        if (ask.off()) {
            return super.prepareSingleSa(host, sa, isMandatory);
        }
        if (sa.getApi() != ApiType.Charm && !chainTargets(sa)) {
            return super.prepareSingleSa(host, sa, true);
        }
        if (ask.inLoop("the modes and targets of a trigger")) {
            return super.prepareSingleSa(host, sa, isMandatory);
        }
        try {
            if (sa.getApi() == ApiType.Charm && !CharmEffect.makeChoices(sa)) {
                return false;
            }
            return aimChain(sa);
        } catch (RuntimeException e) {
            ask.seat.failed("prepareSingleSa", e);
            return super.prepareSingleSa(host, sa, isMandatory);
        }
    }

    /** An ability resolved without the stack (a replacement effect's, an opening hand's): the pilot aims it. */
    @Override
    public void playSpellAbilityNoStack(SpellAbility effectSA, boolean canSetupTargets) {
        if (ask.off() || !canSetupTargets || !chainTargets(effectSA) || ask.inLoop("the targets of an ability without the stack")) {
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
        Frame f = ask.plays.options(options);
        f.ask("", "The steps of one pass through the loop, in order", null, 1, MAX_LOOP_STEPS);
        f.facts.addProperty("ordered", true);
        f.facts.addProperty("repeats", true);
        List<Integer> picked = ask.choose("choose_loop", f);
        if (picked == null) {
            return null;
        }
        Integer repeat = ask.numberIn("", "How many times to run the loop", null, 1, MAX_LOOP_ITERATIONS);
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
        ask.underway.looping = true;
        activeLoop = new ActiveLoop(steps, excludeFloat, true, repeat, game.getPhaseHandler().getTurn(),
                game.getPhaseHandler().getPhase(), game.getStack().size(), baseIds);
        return stepActiveLoop();
    }

    // ---- Combat ------------------------------------------------------------------------------------------------------

    @Override
    public void declareAttackers(Player attackingPlayer, Combat combat) {
        if (ask.off() || !player.equals(attackingPlayer) || !combats.attack(attackingPlayer, combat)) {
            super.declareAttackers(attackingPlayer, combat);
        }
    }

    @Override
    public void declareBlockers(Player defender, Combat combat) {
        if (ask.off() || !player.equals(defender) || !combats.block(defender, combat)) {
            super.declareBlockers(defender, combat);
        }
    }

    @Override
    public Map<Card, Integer> assignCombatDamage(Card attacker, CardCollectionView blockers, CardCollectionView remaining,
                                                 int damageDealt, GameEntity defender, boolean overrideOrder) {
        Map<Card, Integer> divided = combats.divideDamage(attacker, blockers, damageDealt, defender);
        return divided != null ? divided : super.assignCombatDamage(attacker, blockers, remaining, damageDealt, defender, overrideOrder);
    }

    @Override
    public Map<GameEntity, Integer> divideShield(Card source, Map<GameEntity, Integer> affected, int shield) {
        Map<GameEntity, Integer> divided = combats.divideShield(source, affected, shield);
        return divided != null ? divided : super.divideShield(source, affected, shield);
    }

    @Override
    public List<Card> exertAttackers(List<Card> attackers) {
        List<Card> chosen = ask.asked("exertAttackers", () -> ask.cards("", "Choose the attackers to exert, if any",
                "An exerted creature won't untap during your next untap step.", attackers, 0, attackers.size(), false));
        return chosen != null ? chosen : super.exertAttackers(attackers);
    }

    @Override
    public List<Card> enlistAttackers(List<Card> attackers) {
        int most = Math.min(attackers.size(), CostEnlist.getCardsForEnlisting(player).size());
        List<Card> chosen = most == 0 ? List.of() : ask.asked("enlistAttackers", () -> ask.cards("", "Choose the attackers that enlist, if any",
                "As it attacks, tap a nonattacking creature you control without summoning sickness; the attacker gets that creature's power added until end of turn.",
                attackers, 0, most, false));
        return chosen != null ? chosen : super.enlistAttackers(attackers);
    }

    // ---- Cards that go from one zone to another ----------------------------------------------------------------------

    /**
     * A card to move, from a search or another zone. Every search is the pilot's: until 2026-12-16 a search whose cards
     * all had a basic land type went to Forge's AI, and shocks and triomes have them, so fetchlands, Land Tax and
     * landcycling fetched what the AI chose.
     */
    @Override
    public Card chooseSingleCardForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                              CardCollection fetchList, DelayedReveal delayedReveal,
                                              String selectPrompt, boolean isOptional, Player decider) {
        List<Card> one = moves.pickOne(destination, sa, fetchList, delayedReveal, selectPrompt, isOptional);
        Card picked = one == null
                ? super.chooseSingleCardForZoneChange(destination, origin, sa, fetchList, delayedReveal, selectPrompt, isOptional, decider)
                : one.isEmpty() ? null : one.get(0);
        if (picked != null) {
            moves.chosen(destination, sa, List.of(picked));
        }
        return picked;
    }

    @Override
    public List<Card> chooseCardsForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                               CardCollection fetchList, int min, int max, DelayedReveal delayedReveal,
                                               String selectPrompt, Player decider) {
        List<Card> chosen = moves.pick(destination, sa, fetchList, min, max, delayedReveal, selectPrompt);
        if (chosen == null) {
            chosen = super.chooseCardsForZoneChange(destination, origin, sa, fetchList, min, max, delayedReveal, selectPrompt, decider);
        }
        if (chosen != null) {
            moves.chosen(destination, sa, chosen);
        }
        return chosen;
    }

    @Override
    public CardCollectionView orderMoveToZoneList(CardCollectionView cards, ZoneType destinationZone, SpellAbility source) {
        CardCollectionView ordered = moves.order(cards, destinationZone, source, orderedMoveToTopOfLibrary(destinationZone, source));
        return ordered != null ? ordered : super.orderMoveToZoneList(cards, destinationZone, source);
    }

    @Override
    public ImmutablePair<CardCollection, CardCollection> arrangeForScry(CardCollection topN) {
        ImmutablePair<CardCollection, CardCollection> split = moves.scry(topN);
        return split != null ? split : super.arrangeForScry(topN);
    }

    @Override
    public ImmutablePair<CardCollection, CardCollection> arrangeForSurveil(CardCollection topN) {
        ImmutablePair<CardCollection, CardCollection> split = moves.surveil(topN);
        return split != null ? split : super.arrangeForSurveil(topN);
    }

    @Override
    public boolean willPutCardOnTop(Card c) {
        Boolean top = moves.clash(c);
        return top != null ? top : super.willPutCardOnTop(c);
    }

    @Override
    public List<SpellAbility> orderSimultaneousSa(List<SpellAbility> activePlayerSAs) {
        List<SpellAbility> ordered = triggers.order(activePlayerSAs);
        return ordered != null ? ordered : super.orderSimultaneousSa(activePlayerSAs);
    }

    @Override
    public CostDecisionMakerBase getCostDecisionMaker(Player p, SpellAbility sa, boolean effect, String prompt) {
        return ask.off() || !player.equals(p) ? super.getCostDecisionMaker(p, sa, effect, prompt) : new LlmCostDecision(p, sa, effect, ask);
    }

    // ---- Targeting, Modes, Tutors, and Optional Triggers ----------------------------

    @Override
    public boolean playSaFromPlayEffect(SpellAbility sa) {
        if (ask.off() || sa == null) {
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
                        ask.seat.dropped("no modes chosen: " + sa.getHostCard().getName());
                        return false;
                    }
                }
            }
            announceIfNeeded(sa);
            if (!aimChain(sa)) {
                ask.seat.dropped("no legal targets: " + sa.getHostCard().getName());
                return false;
            }
            boolean canPay = ComputerUtilCost.canPayCost(sa, player, false);
            if (!canPay) {
                ask.seat.dropped("cost unpayable: " + sa.getHostCard().getName() + unpayable(sa));
                return false;
            }
            boolean ok;
            ask.underway.casting = sa.getHostCard();
            try {
                ok = ComputerUtil.playStack(sa, player, game);
            } finally {
                ask.underway.casting = null;
            }
            if (!ok) {
                System.err.println("[fcsim-bridge] playSaFromPlayEffect: playStack=false for " + sa.getHostCard() + " targets=" + sa.getTargets() + " restrictions=" + sa.checkRestrictions(player));
            }
            return ok;
        } catch (Exception e) {
            ask.seat.failed("playSaFromPlayEffect", e);
            return super.playSaFromPlayEffect(sa);
        }
    }

    /**
     * What Forge makes a cast cost and which part of it can't be paid, for the record of a dropped cast. A dropped cast
     * of Surge to Victory's free Time Warp copies took a game ask.puzzle.replay to explain (God-Pharaoh's Statue's {2}).
     */
    private String unpayable(SpellAbility sa) {
        try {
            boolean mana = ComputerUtilMana.canPayManaCost(sa, player, 0, false);
            boolean other = CostPayment.canPayAdditionalCosts(sa.getPayCosts(), sa, false, player);
            return " (costs " + Prices.symbols(Prices.due(sa, player)) + (mana ? "" : "; the mana can't be paid")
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

    /**
     * The pilot's targets, min to max of the candidates (interchangeable cards grouped), those in `current` marked; in
     * the order chosen. Null when there is no answer (counted).
     */
    private List<GameObject> pickTargets(SpellAbility sa, String title, List<GameObject> cands, int min, int max,
                                         Collection<GameObject> current) {
        List<List<GameObject>> groups = Alike.groups(cands, player);
        Frame f = new Frame();
        for (List<GameObject> g : groups) {
            ask.labels.targetOption(f, g.get(0));
            if (current != null && g.stream().anyMatch(current::contains)) {
                f.option(f.size() - 1).addProperty("current_target", true);
            }
        }
        f.tellApart(Alike.firsts(groups));
        List<Integer> picked = ask.choose("choose_targets", f.ask(sourceName(sa), title != null ? title : "Choose targets", spellText(sa), min, max)
                .withCopies(groups));
        return picked == null ? null : Alike.expand(picked, groups);
    }

    /**
     * The targets of one part of an ability. The pilot chooses them unless the legal ones are no more than the part
     * needs; and for an amount divided among them (Ral's -2, Fiery Confluence's damage), how much each one gets.
     * Until 2026-12-16 divided amounts were left to Forge's AI, targets and all.
     */
    @Override
    public boolean chooseTargetsFor(SpellAbility sa) {
        if (ask.off() || sa == null || !sa.usesTargeting() || sa.getTargetRestrictions() == null) {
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
            if (sa.getHostCard().equals(ask.underway.casting) && max == 1 && !chainTargets(sa.getSubAbility()) && !sa.isTrigger() && pricedByTarget(sa.getRootAbility())) {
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
                    ask.seat.fellBack("bridge: choose_targets: a target broke a rule across the targets of " + sourceName(sa));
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
            ask.seat.failed("chooseTargetsFor", e);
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
                String what = t instanceof GameEntity ge ? ask.labels.entity(ge) : String.valueOf(t);
                Integer v = ask.numberIn(sourceName(sa), "Divide " + total + ": how much goes to " + what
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
                return player.getCardsIn(ZoneType.Battlefield).stream().filter(c -> tried.add(Alike.key(c))).anyMatch(c -> {
                    ask.underway.givenUp = c;
                    return ComputerUtilCost.canPayCost(sa, player, false);
                });
            } finally {
                ask.underway.givenUp = null;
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
        if (!ask.off() && possible != null) {
            Modes payable = payableModes(sa, possible, min, num);
            if (!payable.modes().isEmpty()) {
                possible = payable.modes();
                num = payable.most();
            }
        }
        if (ask.forced(possible, min) && !allowRepeat) {
            return new ArrayList<>(possible); // "choose both" went to Forge's AI, which chose none, until 2026-12-25: Go Nuts! with teamwork did nothing
        }
        if (ask.off() || possible == null || possible.isEmpty()) {
            return super.chooseModeForAbility(sa, possible, min, num, allowRepeat);
        }
        try {
            Frame f = new Frame();
            for (AbilitySub mode : possible) {
                f.option(clip(mode.getDescription(), 240));
            }
            f.ask(sourceName(sa), "Choose modes", null, min, num);
            f.facts.addProperty("repeats", allowRepeat);
            List<Integer> picked = ask.choose("choose_modes", f);
            if (picked != null) {
                List<AbilitySub> chosen = new ArrayList<>();
                for (int idx : picked) {
                    chosen.add(possible.get(idx));
                }
                return chosen;
            }
        } catch (Exception e) {
            ask.seat.failed("chooseModeForAbility", e);
        }
        return super.chooseModeForAbility(sa, possible, min, num, allowRepeat);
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

    @Override
    public void orderAndPlaySimultaneousSa(List<SpellAbility> activePlayerSAs) {
        List<SpellAbility> before = ask.underway.waiting;
        ask.underway.waiting = List.copyOf(activePlayerSAs);
        try {
            super.orderAndPlaySimultaneousSa(activePlayerSAs);
        } finally {
            ask.underway.waiting = before;
        }
    }

    // ---- X-Cost Selection, Library Tutors, Discards, Sacrifices, Types --------------

    /**
     * What a play announces as it is cast (CR 601.2b): the variables its script names ("Announce"), then X. Forge's AI
     * leaves its own numbers on a play while it looks at it, and the pilot's play carried them for every variable but X.
     */
    private void announceIfNeeded(SpellAbility sa) {
        if (ask.off() || sa == null || sa.isCopied()) {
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
                    Integer v = max <= min ? Integer.valueOf(min) : ask.numberIn(sourceName(sa), "Choose " + var, spellText(sa), min, max);
                    if (v != null) {
                        sa.setSVar(var, v.toString());
                        sa.getHostCard().setSVar(var, v.toString());
                    }
                }
            } catch (RuntimeException e) {
                ask.seat.failed("announce", e);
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
        if (ask.off() || sa == null || sa.getPayCosts() == null) {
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
            Integer val = values.size() == 1 || ask.inLoop("X") ? null : ask.numberOf(sourceName(sa), "Choose X", spellText(sa), values);
            sa.setXManaCostPaid(val != null ? val : most);
        } catch (Exception e) {
            ask.seat.failed("chooseXValueIfNeeded", e);
        }
    }

    /**
     * What an emerge spell or an offering takes. Forge asks each time it works out what such a spell costs, so until
     * 2026-12-25 a pilot with one in hand was asked for a sacrifice at every turn, and several times as it was cast.
     */
    private Card sacrificeToCast(SpellAbility sa, CardCollectionView valid) {
        if (ask.underway.givenUp != null && valid.contains(ask.underway.givenUp)) {
            return ask.underway.givenUp;
        }
        Card dearest = valid.stream().max(Comparator.comparingInt(Card::getCMC)).get();
        if (ask.underway.casting == null) {
            return dearest;
        }
        List<Card> payable = new ArrayList<>();
        for (Card c : valid) {
            ask.underway.givenUp = c;
            if (ComputerUtilCost.canPayCost(sa, player, false)) {
                payable.add(c);
            }
        }
        List<Card> chosen = payable.size() < 2 ? payable
                : ask.cards(sa, "Sacrifice this to cast the spell, which then costs less by what it cost", payable, 1, 1);
        return ask.underway.givenUp = chosen == null || chosen.isEmpty() ? dearest : chosen.get(0);
    }

    /** During a loot loop (e.g. Vohar + Sands of Time), never discard finishers or free protection! */
    private static CardCollection loopDiscards(CardCollection cards, int n) {
        List<Card> ranked = new ArrayList<>(cards);
        ranked.sort((a, b) -> Integer.compare(loopDiscardScore(b), loopDiscardScore(a)));
        return new CardCollection(ranked.subList(0, Math.min(n, ranked.size())));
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
        while (ask.puzzle.everyMana && !ask.off() && !ComputerUtilMana.canPayManaCost(new ManaCostBeingPaid(due), sa, player, effect)) {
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
                        && ComputerUtilCost.canPayCost(ma, player, false) && alike.add(Alike.key(c) + ma.getDescription())) {
                    ways.add(ma);
                }
            }
        }
        return ways;
    }

    /** At most this much more mana can be made while a cost is paid: each permanent is given up once, for the most it brings. */
    private int manaFromSacrifices() {
        Map<Card, Integer> worth = new HashMap<>();
        for (SpellAbility ma : ask.puzzle.everyMana ? sacrificesForMana() : List.<SpellAbility>of()) {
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
        if (!ask.puzzle.everyMana || !sa.isSpell()) {
            return false;
        }
        Card host = sa.getHostCard();
        return (host.isInstant() || host.isSorcery()) && host.getType().isLegendary()
                || Prices.due(sa, player).getConvertedManaCost() < sa.getPayCosts().getTotalMana().getCMC();
    }

    /** Whether a spell the mana at hand does not pay for can be paid for with what is sacrificed for mana as it is cast (CR
     *  601.2g): Squee for the last of Jaya's Immolating Inferno, or an artifact, to Krark-Clan Ironworks, that affinity has
     *  counted. Until 2026-12-25 one could only sacrifice before (PS_DOM6). */
    private boolean paysAsItIsCast(SpellAbility sa) {
        int more = dependsOnTheBoard(sa) ? manaFromSacrifices() : 0;
        if (more == 0) {
            return false;
        }
        ManaCostBeingPaid rest = Prices.due(sa, player);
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
        Frame f = new Frame();
        for (SpellAbility ma : ways) {
            f.option(sourceName(ma) + ": " + clip(ma.getDescription(), 160));
        }
        List<Integer> picked = ask.choose("choose_modes", f.ask(sourceName(sa), "Choose a mana ability to go on paying " + due + " with", spellText(sa), 1, 1));
        return picked == null ? null : ways.get(picked.get(0));
    }

    /** Phyrexian mana, or {B} with K'rrik: which of it is paid with life. Forge's payer took mana wherever there was some. */
    @Override
    public List<ManaCostShard> chooseShardsToPayWithLife(SpellAbility sa, ManaCostBeingPaid cost, List<List<ManaCostShard>> ways) {
        if (ask.off() || sa.isManaAbility() || ask.inLoop("life for mana")) {
            return super.chooseShardsToPayWithLife(sa, cost, ways);
        }
        Frame f = new Frame();
        for (List<ManaCostShard> way : ways) {
            ManaCostBeingPaid rest = new ManaCostBeingPaid(cost);
            way.forEach(shard -> rest.decreaseShard(shard, 1));
            String mana = rest.isPaid() ? "" : rest.toString().replace("/P}", "}");
            f.option("Pay " + (way.isEmpty() ? mana : (mana.isEmpty() ? "" : mana + " and ") + 2 * way.size() + " life"));
        }
        List<Integer> picked = ask.choose("choose_modes", f.ask(sourceName(sa), "What to pay for " + cost, spellText(sa), 1, 1));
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
        if (ask.off() || pool.totalMana() < 2) {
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
        Frame f = new Frame();
        for (Map<Byte, Integer> way : ways) {
            Map<Byte, Integer> goes = new java.util.TreeMap<>(floats);
            way.forEach((c, n) -> goes.computeIfPresent(c, (k, all) -> all > n ? all - n : null));
            f.option("Pay with " + symbols(goes) + ", keep " + symbols(way));
        }
        List<Integer> picked = ask.choose("choose_modes", f.ask(sourceName(sa), "Which of your floating mana pays " + toPay, null, 1, 1));
        return picked == null ? null : ways.get(picked.get(0));
    }

    private static String symbols(Map<Byte, Integer> mana) {
        StringBuilder out = new StringBuilder();
        mana.forEach((color, n) -> out.append(("{" + forge.card.MagicColor.toShortString(color) + "}").repeat(n)));
        return out.toString();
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
        if (ask.off() || sa == null || !sa.usesTargeting() || sa.getTargetRestrictions() == null
                || ask.inLoop("new targets")) {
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
                        ask.seat.fellBack("bridge: new targets: a target broke a rule across the targets of " + sourceName(sa));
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
            ask.seat.failed("chooseNewTargetsFor", e);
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
        if (ask.off() || copy == null || targetingPlayer || !chainTargets(copy) || ask.inLoop("a copy's targets")) {
            super.chooseNewTargetsForCopy(copy);
            return;
        }
        for (SpellAbility s = copy; s != null; s = s.getSubAbility()) {
            if (s.usesTargeting()) {
                chooseNewTargetsFor(s, null, true);
            }
        }
    }

    // ---- Cards and players for an effect -----------------------------------------------------------------------------

    @Override
    public CardCollectionView chooseCardsForEffect(CardCollectionView sourceList, SpellAbility sa, String title,
                                                   int min, int max, boolean isOptional, Map<String, Object> params) {
        if (!isOptional && ask.forced(sourceList, min)) {
            return new CardCollection(sourceList);
        }
        List<Card> chosen = sourceList == null || sourceList.isEmpty() ? null : ask.asked("chooseCardsForEffect", "cards for an effect", () ->
                ask.cards(sa, or(title, "Choose cards"), sourceList, isOptional ? 0 : min, max));
        return chosen != null ? new CardCollection(chosen) : super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
    }

    /** One card of each kind ("a creature card and a land card") from the cards looked at. */
    @Override
    public CardCollection chooseCardsForEffectMultiple(Map<String, CardCollection> kinds, SpellAbility sa, String title, boolean optional) {
        CardCollection chosen = ask.asked("chooseCardsForEffectMultiple", () -> {
            CardCollection all = new CardCollection();
            for (Map.Entry<String, CardCollection> kind : new TreeMap<>(kinds).entrySet()) {
                List<Card> cards = new ArrayList<>(kind.getValue());
                cards.removeAll(all);
                List<Card> one = cards.isEmpty() ? cards
                        : ask.cards(sa, "Choose a card: " + kind.getKey().replace('.', ' ').toLowerCase(), cards, optional ? 0 : 1, 1);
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
    public <T extends GameEntity> T chooseSingleEntityForEffect(FCollectionView<T> optionList, DelayedReveal delayedReveal,
                                                                SpellAbility sa, String title, boolean isOptional,
                                                                Player targetedPlayer, Map<String, Object> params) {
        List<T> chosen = null;
        if (!ask.off() && optionList != null && !optionList.isEmpty()) {
            SpellAbility play = PlayLabels.playEffect(sa);
            if (optionList.size() > 1 || isOptional) {
                chosen = ask.guarded("chooseSingleEntityForEffect", () -> oneEntity(optionList, sa, play, or(title, "Choose one"), isOptional, params));
            } else if (play != null) {
                // Never delegate single-card PlayEffect choices (e.g. Mizzix's Mastery -> Surge to Victory)
                // to PlayAi.chooseSingleCard, which can silently return null when ChangeZoneAi vetoes own-GY exile!
                return optionList.iterator().next();
            }
        }
        return chosen == null ? super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params)
                : chosen.isEmpty() ? null : chosen.get(0);
    }

    /** One of them, in a list, or none; `play`: the effect that lets the pilot cast the one it chooses, or null. */
    private <T extends GameEntity> List<T> oneEntity(FCollectionView<T> optionList, SpellAbility sa, SpellAbility play, String title,
                                                     boolean isOptional, Map<String, Object> params) {
        List<T> list = new ArrayList<>(optionList);
        if (play != null) {
            // A "you may cast" effect offers only cards it can cast now: one without a legal target is left out.
            list.removeIf(item -> item instanceof Card c && !hasCastableSpell(c));
            if (list.isEmpty()) {
                if (isOptional) {
                    return list;
                }
                list.addAll(optionList);
            }
        } else {
            // one of interchangeable cards is any of them: one option each kind (a search of 40 lands, 9 of them Islands)
            list = Alike.firsts(Alike.groups(list, player));
        }
        if (list.size() == 1 && !isOptional) {
            return list;
        }
        Frame f = new Frame();
        for (T item : list) {
            if (play != null && item instanceof Card c) {
                ask.plays.offer(f, c, play, params);
            } else {
                ask.labels.entityOption(f, item);
            }
        }
        f.tellApart(list);
        if (isOptional) {
            return ask.oneOrNone(f, sourceName(sa), title, list, play != null ? "Decline: cast nothing" : "Choose none");
        }
        return ask.pick("choose_entity", f.ask(sourceName(sa), title, null, 1, 1), list);
    }

    /** Players or cards an effect has this seat choose, as many as it allows; interchangeable cards are grouped. */
    @Override
    public <T extends GameEntity> List<T> chooseEntitiesForEffect(FCollectionView<T> optionList, int min, int max,
                                                                  DelayedReveal delayedReveal, SpellAbility sa, String title,
                                                                  Player targetedPlayer, Map<String, Object> params) {
        boolean forced = ask.forced(optionList, min);
        if (ask.off() || optionList == null || optionList.isEmpty() || !forced && ask.inLoop("players or cards for an effect")) {
            return super.chooseEntitiesForEffect(optionList, min, max, delayedReveal, sa, title, targetedPlayer, params);
        }
        if (delayedReveal != null) {
            reveal(delayedReveal);
        }
        if (forced) {
            return new ArrayList<>(optionList);
        }
        List<T> chosen = ask.guarded("chooseEntitiesForEffect", () -> {
            List<T> list = new ArrayList<>(optionList);
            List<List<T>> groups = Alike.groups(list, player);
            if (groups.size() == 1 && min >= Math.min(max, list.size())) {
                return new ArrayList<>(list.subList(0, Math.min(min, list.size()))); // copies alike
            }
            Frame f = new Frame().ask(sourceName(sa), or(title, "Choose"), spellText(sa), min, Math.min(max, list.size()));
            for (T item : Alike.firsts(groups)) {
                if (item instanceof Card c) {
                    ask.labels.cardOption(f, c, groups.size() <= 15);
                } else {
                    ask.labels.entityOption(f, item);
                }
            }
            return ask.pickGrouped("choose_cards", f, groups);
        });
        return chosen != null ? chosen
                : super.chooseEntitiesForEffect(optionList, min, max, delayedReveal, sa, title, targetedPlayer, params);
    }

    @Override
    public CardCollectionView choosePermanentsToSacrifice(SpellAbility sa, int min, int max,
                                                          CardCollectionView valid, String message) {
        if (!ask.off() && sa != null && sa.isSpell() && (sa.isEmerge() || sa.isOffering()) && valid != null && !valid.isEmpty()) {
            return new CardCollection(sacrificeToCast(sa, valid));
        }
        CardCollectionView chosen = permanents("choosePermanentsToSacrifice", "Sacrifice", sa, min, max, valid, message);
        return chosen != null ? chosen : super.choosePermanentsToSacrifice(sa, min, max, valid, message);
    }

    @Override
    public CardCollectionView choosePermanentsToDestroy(SpellAbility sa, int min, int max,
                                                        CardCollectionView valid, String message) {
        CardCollectionView chosen = permanents("choosePermanentsToDestroy", "Destroy", sa, min, max, valid, message);
        return chosen != null ? chosen : super.choosePermanentsToDestroy(sa, min, max, valid, message);
    }

    private CardCollectionView permanents(String what, String verb, SpellAbility sa, int min, int max, CardCollectionView valid, String message) {
        if (ask.forced(valid, min)) {
            return new CardCollection(valid);
        }
        String title = message != null && !message.isEmpty() ? verb + " " + min + (max > min ? " to " + max : "") + " " + message
                : "Choose permanent(s) to " + verb.toLowerCase();
        List<Card> chosen = valid == null || valid.isEmpty() ? null : ask.asked(what, () -> ask.cards(sa, title, valid, min, max));
        return chosen != null && chosen.size() >= min ? new CardCollection(chosen) : null;
    }

    @Override
    public CardCollectionView chooseCardsToDiscardToMaximumHandSize(int numDiscard) {
        CardCollection hand = new CardCollection(player.getCardsIn(ZoneType.Hand));
        List<Card> chosen = numDiscard <= 0 || hand.size() <= numDiscard ? null : ask.asked("chooseCardsToDiscardToMaximumHandSize", () ->
                ask.cards(null, "Cleanup: discard " + numDiscard + " card(s) to maximum hand size", hand, numDiscard, numDiscard));
        return chosen != null && chosen.size() == numDiscard ? new CardCollection(chosen) : super.chooseCardsToDiscardToMaximumHandSize(numDiscard);
    }

    @Override
    public CardCollection chooseCardsToDiscardFrom(Player p, SpellAbility sa, CardCollection validCards,
                                                   int min, int max, DelayedReveal delayedReveal) {
        boolean any = validCards != null && !validCards.isEmpty();
        if (ask.underway.looping && player.equals(p) && any && min > 0) {
            return loopDiscards(validCards, min);
        }
        // the pilot's own discards, and an opponent's that it chooses (Thoughtseize, Duress): until 2026-12-16 Forge's AI
        // chose from an opponent's hand
        List<Card> chosen = !any || validCards.size() <= min && min >= max ? null : ask.alwaysAsked("chooseCardsToDiscardFrom", () ->
                ask.cards(sa, "Choose " + min + (max > min ? " to " + max : "") + " card(s) to discard"
                        + (player.equals(p) ? "" : " from " + p.getName() + "'s hand"), validCards, min, max));
        return chosen != null && chosen.size() >= min ? new CardCollection(chosen)
                : super.chooseCardsToDiscardFrom(p, sa, validCards, min, max, delayedReveal);
    }

    /** "Discard two cards unless you discard an artifact card." */
    @Override
    public CardCollectionView chooseCardsToDiscardUnlessType(int num, CardCollectionView hand, String[] types, SpellAbility sa) {
        List<Card> fits = CardLists.filter(hand, CardPredicates.restriction(types, sa.getActivatingPlayer(), sa.getHostCard(), sa));
        List<Card> chosen = ask.asked("chooseCardsToDiscardUnlessType", () -> {
            Boolean one = fits.isEmpty() || hand.size() < 2 ? Boolean.valueOf(!fits.isEmpty()) : ask.yesNo(sourceName(sa), "Choose what to discard", spellText(sa),
                    "Discard one card: " + String.join(" or ", types).toLowerCase(), "Discard " + num + " cards");
            return one == null ? null : one ? ask.cards(sa, "Choose the card to discard", fits, 1, 1)
                    : ask.cards(sa, "Choose " + num + " cards to discard", new ArrayList<>(hand), Math.min(num, hand.size()), num);
        });
        return chosen != null ? new CardCollection(chosen) : super.chooseCardsToDiscardUnlessType(num, hand, types, sa);
    }

    @Override
    public boolean chooseCardsPile(SpellAbility sa, CardCollectionView pile1, CardCollectionView pile2, String faceUp) {
        CardCollectionView chosen = ask.asked("chooseCardsPile", () -> ask.one("choose_entity", sourceName(sa), "Choose a pile", null, List.of(pile1, pile2),
                pile -> (pile == pile1 ? "Pile 1: " : "Pile 2: ")
                        + (pile.isEmpty() ? "empty" : pile.stream().map(Card::getName).collect(Collectors.joining(", ")))));
        return chosen != null ? chosen == pile1 : super.chooseCardsPile(sa, pile1, pile2, faceUp);
    }

    // ---- Spells, faces, names, numbers and other things an effect has one choose ---------------------------------------

    /** Which face or way to cast a card an effect lets it play (a split card's halves, an adventure, a land or a
     *  spell): until 2026-12-16 the first spell was taken. */
    @Override
    public SpellAbility getAbilityToPlay(Card hostCard, List<SpellAbility> abilities, ITriggerEvent triggerEvent) {
        SpellAbility way = abilities == null || abilities.size() < 2 ? null : ask.asked("getAbilityToPlay", "which way to play a card", () ->
                ask.pickOne("choose_entity", ask.plays.options(abilities).ask(hostCard != null ? hostCard.getName() : "",
                        "Choose how to play this card", null, 1, 1), abilities));
        return way != null ? way : super.getAbilityToPlay(hostCard, abilities, triggerEvent);
    }

    @Override
    public SpellAbility chooseSingleSpellForEffect(List<SpellAbility> spells, SpellAbility sa, String title,
                                                   Map<String, Object> params) {
        SpellAbility chosen = spells == null || spells.size() <= 1 ? null : ask.asked("chooseSingleSpellForEffect", () ->
                ask.one("choose_entity", sourceName(sa), or(title, "Choose a spell or ability"), null, spells,
                        sp -> abilityLabel(sp, 180)));
        return chosen != null ? chosen : super.chooseSingleSpellForEffect(spells, sa, title, params);
    }

    @Override
    public List<SpellAbility> chooseSpellAbilitiesForEffect(List<SpellAbility> spells, SpellAbility sa, String title,
                                                            int num, Map<String, Object> params) {
        List<SpellAbility> chosen = spells == null || spells.size() <= num ? null : ask.asked("chooseSpellAbilitiesForEffect", () ->
                ask.some("choose_modes", sourceName(sa), or(title, "Choose spells or abilities"), null, spells,
                        sp -> abilityLabel(sp, 200), num, num));
        return chosen != null ? chosen : super.chooseSpellAbilitiesForEffect(spells, sa, title, num, params);
    }

    private static String abilityLabel(SpellAbility sa, int most) {
        return (sa.getHostCard() != null ? sourceName(sa) : "Ability") + ": " + clip(sa.getDescription(), most);
    }

    /** Which of a spell's targets Spellskite and the like take over. */
    @Override
    public Pair<SpellAbilityStackInstance, GameObject> chooseTarget(SpellAbility sa, List<Pair<SpellAbilityStackInstance, GameObject>> all) {
        Pair<SpellAbilityStackInstance, GameObject> chosen = all.size() < 2 ? null : ask.asked("chooseTarget", () ->
                ask.one("choose_entity", sourceName(sa), "Choose the target to change", null, all, p -> sourceName(p.getKey().getSpellAbility())
                        + " targeting " + (p.getValue() instanceof Player who ? ask.labels.player(who) : String.valueOf(p.getValue()))));
        return chosen != null ? chosen : super.chooseTarget(sa, all);
    }

    /** The room of a dungeon to go on to, or the dungeon. */
    @Override
    public ICardFace chooseSingleCardFace(SpellAbility sa, List<ICardFace> faces, String message) {
        ICardFace chosen = faces.size() < 2 ? null : ask.asked("chooseSingleCardFace", () -> ask.one("choose_entity", sourceName(sa), clip(message, 200), null, faces,
                f -> f.getName() + (f.getOracleText() == null || f.getOracleText().isEmpty() ? "" : ": " + clip(f.getOracleText(), 400))));
        return chosen != null ? chosen : super.chooseSingleCardFace(sa, faces, message);
    }

    /** Which door of a Room to unlock or to lock. */
    @Override
    public CardState chooseSingleCardState(SpellAbility sa, List<CardState> states, String message, Map<String, Object> params) {
        CardState chosen = states.size() < 2 ? null : ask.asked("chooseSingleCardState", () ->
                ask.one("choose_entity", sourceName(sa), message, null, states, CardState::getName));
        return chosen != null ? chosen : super.chooseSingleCardState(sa, states, message, params);
    }

    /**
     * A card name to choose (Pithing Needle, Demonic Consultation, Meddling Mage, Cabal Therapy): the pilot picks among the
     * names that fit of the cards it has seen, its own, those in public zones and hidden ones it was shown, or writes any
     * other card's name. Until 2026-12-23 no card seen in a hand was offered, and "another name" was Forge's AI's to choose.
     * The puzzle solver may name what any card in the game is called, for either side.
     */
    @Override
    public String chooseCardName(SpellAbility sa, Predicate<ICardFace> cpp, String valid, String message) {
        String name = ask.asked("chooseCardName", "a card name", () -> nameOfCard(sa, cpp != null ? cpp : face -> true, message));
        return name != null ? name : super.chooseCardName(sa, cpp, valid, message);
    }

    private String nameOfCard(SpellAbility sa, Predicate<ICardFace> fits, String message) {
        List<String> names = new ArrayList<>(knownNames(fits));
        boolean lean = ask.puzzle.lean;
        if (!names.isEmpty() || !lean) {
            Frame f = new Frame();
            names.forEach(f::option);
            if (!lean) {
                f.option("Another card, its name written in `name`").addProperty("write", true);
            }
            List<Integer> picked = ask.choose("choose_entity", f.ask(sourceName(sa), or(message, 200, "Name a card"), spellText(sa), 1, 1));
            if (picked != null && picked.get(0) < names.size()) {
                return names.get(picked.get(0));
            }
            if (picked != null) {
                String written = ask.written();
                ICardFace face = written.isEmpty() ? null : StaticData.instance().getCommonCards().getFaceByName(written.split(" // ")[0].trim());
                if (face != null && fits.test(face)) {
                    return face.getName();
                }
                ask.seat.fellBack("name: " + (face == null ? "no card is called " : "this may not be named: ") + written);
                return null;
            }
        }
        ask.seat.fellBack("name: Forge's AI names a card");
        return null;
    }

    /** The names that fit of the cards this seat has seen, in alphabetical order. */
    private Set<String> knownNames(Predicate<ICardFace> fits) {
        Game game = ask.game;
        ask.memory.attach(game);
        ask.memory.observe(game);
        Set<String> names = new TreeSet<>();
        for (Card c : game.getCardsInGame()) {
            ZoneType z = c.getZone() != null ? c.getZone().getZoneType() : null;
            boolean known = ask.puzzle.lean || player.equals(c.getOwner()) || ask.memory.knows(c) || (z != null && !z.isHidden() && !(z == ZoneType.Exile && c.isFaceDown()));
            if (!known || c.isToken() || c.getRules() == null) {
                continue;
            }
            for (ICardFace face : c.getRules().getAllFaces()) {
                if (face != null && fits.test(face)) {
                    names.add(face.getName());
                }
            }
        }
        return names;
    }

    @Override
    public String chooseCardName(SpellAbility sa, List<ICardFace> faces, String message) {
        ICardFace chosen = faces == null || faces.size() < 2 ? null : ask.asked("chooseCardName", "a card name", () -> {
            Frame f = new Frame();
            faces.forEach(face -> f.option(face.getName()).addProperty("text", clip(face.getOracleText(), 200)));
            return ask.pickOne("choose_entity", f.ask(sourceName(sa), or(message, 200, "Name a card"), spellText(sa), 1, 1), faces);
        });
        return chosen != null ? chosen.getName() : super.chooseCardName(sa, faces, message);
    }

    @Override
    public String chooseSomeType(String kindOfType, SpellAbility sa, Collection<String> validTypes, boolean isOptional) {
        List<String> chosen = validTypes == null || validTypes.size() <= 1 ? null : ask.asked("chooseSomeType", () -> {
            List<String> types = validTypes.size() <= 25 ? new ArrayList<>(validTypes) : typesAtHand(validTypes);
            String title = "Choose a " + (kindOfType != null ? kindOfType : "type");
            return types.size() <= 1 ? null : isOptional ? ask.oneOrNone(sourceName(sa), title, types, t -> t)
                    : ask.some("choose_entity", sourceName(sa), title, null, types, t -> t, 1, 1);
        });
        return chosen == null ? super.chooseSomeType(kindOfType, sa, validTypes, isOptional) : chosen.isEmpty() ? null : chosen.get(0);
    }

    /** Of 250 and more creature types those of the cards on our battlefield, command zone, or hand. */
    private List<String> typesAtHand(Collection<String> validTypes) {
        Set<String> relevant = new LinkedHashSet<>();
        for (Card c : player.getCardsIn(List.of(ZoneType.Battlefield, ZoneType.Command, ZoneType.Hand))) {
            for (String sub : c.getType().getSubtypes()) {
                if (validTypes.contains(sub)) {
                    relevant.add(sub);
                }
            }
        }
        return new ArrayList<>(relevant);
    }

    @Override
    public String chooseKeywordForPump(List<String> options, SpellAbility sa, String prompt, Card tgtCard) {
        String chosen = options.size() < 2 ? null : ask.asked("chooseKeywordForPump", () -> ask.one("choose_entity", sourceName(sa),
                "Choose the ability " + (tgtCard != null ? tgtCard.getName() + " " : "") + "gains", null, options, k -> k));
        return chosen != null ? chosen : super.chooseKeywordForPump(options, sa, prompt, tgtCard);
    }

    @Override
    public String chooseProtectionType(SpellAbility sa, List<String> choices) {
        String chosen = choices == null || choices.size() <= 1 ? null : ask.asked("chooseProtectionType", () ->
                ask.one("choose_entity", sourceName(sa), "Choose protection from", null, choices, c -> c));
        return chosen != null ? chosen : super.chooseProtectionType(sa, choices);
    }

    /** Which kind of counter, when an effect lets this seat choose. */
    @Override
    public CounterType chooseCounterType(List<CounterType> options, SpellAbility sa, String prompt, Map<String, Object> params) {
        CounterType chosen = options == null || options.size() < 2 ? null : ask.asked("chooseCounterType", "a kind of counter", () ->
                ask.one("choose_entity", sourceName(sa), or(prompt, 200, "Choose a kind of counter"), spellText(sa), options, CounterType::getName));
        return chosen != null ? chosen : super.chooseCounterType(options, sa, prompt, params);
    }

    @Override
    public int chooseNumber(SpellAbility sa, String title, int min, int max) {
        return chooseNumber(sa, title, min, max, null);
    }

    @Override
    public int chooseNumber(SpellAbility sa, String title, int min, int max, Map<String, Object> params) {
        Integer n = max <= min ? null : ask.asked("chooseNumber", () -> ask.numberIn(sourceName(sa), or(title, "Choose a number"), spellText(sa), min, max));
        return n != null ? n : super.chooseNumber(sa, title, min, max, params);
    }

    @Override
    public int chooseNumber(SpellAbility sa, String title, List<Integer> values, Player targetedPlayer) {
        Integer n = values == null || values.size() <= 1 ? null : ask.asked("chooseNumber(list)", "chooseNumber", () ->
                ask.listedNumber(sourceName(sa), or(title, "Choose a number"), spellText(sa), values));
        return n != null ? n : super.chooseNumber(sa, title, values, targetedPlayer);
    }

    @Override
    public Object vote(SpellAbility sa, String prompt, List<Object> options, ListMultimap<Object, Player> votes,
                       Player forPlayer, boolean optional) {
        List<Object> chosen = options == null || options.size() <= 1 ? null : ask.asked("vote", () -> {
            String title = or(prompt, 200, "Vote");
            return optional ? ask.oneOrNone(sourceName(sa), title, options, String::valueOf)
                    : ask.some("choose_entity", sourceName(sa), title, null, options, String::valueOf, 1, 1);
        });
        return chosen == null ? super.vote(sa, prompt, options, votes, forPlayer, optional) : chosen.isEmpty() ? null : chosen.get(0);
    }

    /** A two-way choice an effect gives (odd or even, heads or tails, tap or untap...). */
    @Override
    public boolean chooseBinary(SpellAbility sa, String question, BinaryChoiceType kindOfChoice, Boolean defaultVal) {
        if (ask.off() || kindOfChoice == null || ask.inLoop("a two-way choice")) {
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
        Boolean first = ask.yesNo(sourceName(sa), question != null ? clip(question, 200) : "Choose one", spellText(sa), labels[0], labels[1]);
        return first != null ? first : super.chooseBinary(sa, question, kindOfChoice, defaultVal);
    }

    // ---- Colors ------------------------------------------------------------------------------------------------------

    @Override
    public byte chooseColor(String message, SpellAbility sa, ColorSet colors) {
        MagicColor.Color chosen = oneColor("chooseColor", sourceName(sa), message, colors);
        return chosen != null ? chosen.getColorMask() : super.chooseColor(message, sa, colors);
    }

    @Override
    public byte chooseColorAllowColorless(String message, Card card, ColorSet colors) {
        MagicColor.Color chosen = oneColor("chooseColorAllowColorless", card != null ? card.getName() : "", message, colors);
        return chosen != null ? chosen.getColorMask() : super.chooseColorAllowColorless(message, card, colors);
    }

    private MagicColor.Color oneColor(String what, String source, String message, ColorSet colors) {
        return colors == null ? null : ask.asked(what, () -> {
            List<MagicColor.Color> list = listOf(colors);
            return list.size() <= 1 ? null
                    : ask.one("choose_entity", source, or(message, 200, "Choose a color"), null, list, MagicColor.Color::getName);
        });
    }

    private static List<MagicColor.Color> listOf(ColorSet colors) {
        List<MagicColor.Color> list = new ArrayList<>();
        colors.forEach(list::add);
        return list;
    }

    /** Distorting Lens, Iona, Painter's Servant: every "choose a color" of an effect. */
    @Override
    public ColorSet chooseColors(String message, SpellAbility sa, int min, int max, ColorSet options) {
        List<MagicColor.Color> list = listOf(options);
        List<MagicColor.Color> chosen = list.size() <= min ? null : ask.asked("chooseColors", () ->
                ask.some("choose_entity", sourceName(sa), max == 1 ? "Choose a color" : clip(message, 200), spellText(sa), list,
                        MagicColor.Color::getName, min, max));
        return chosen != null ? ColorSet.fromNames(chosen.stream().map(MagicColor.Color::getName).toList())
                : super.chooseColors(message, sa, min, max, options);
    }

    /**
     * The colors of mana added "in any combination of colors": one question for all of it. Forge's default asks a color
     * at a time, so Klauth, Unrivaled Ancient attacking with 8 power was 8 questions (111 in the 2026-12-19 Sonnet suite).
     */
    @Override
    public Map<Byte, Integer> specifyManaCombo(SpellAbility sa, ColorSet colorSet, int manaAmount, boolean different) {
        List<MagicColor.Color> list = colorSet == null ? List.of() : listOf(colorSet);
        List<MagicColor.Color> chosen = manaAmount < 2 || list.size() < 2 || different && list.size() < manaAmount ? null
                : ask.asked("specifyManaCombo", () -> {
            Frame f = new Frame().ask(sourceName(sa), "Choose the colors of " + manaAmount + " mana",
                    different ? "Each a different color." : "One color for each mana; a color may be chosen more than once.", manaAmount, manaAmount);
            list.forEach(c -> f.option(c.getName()));
            if (!different) {
                f.facts.addProperty("repeats", true);
            }
            return ask.pick("choose_entity", f, list);
        });
        if (chosen == null || chosen.size() != manaAmount) {
            return super.specifyManaCombo(sa, colorSet, manaAmount, different);
        }
        Map<Byte, Integer> out = new HashMap<>();
        chosen.forEach(c -> out.merge(c.getColorMask(), 1, Integer::sum));
        return out;
    }

    // ---- Whether to: confirms, replacements, optional costs ----------------------------------------------------------

    @Override
    public boolean confirmAction(SpellAbility sa, PlayerActionConfirmMode mode, String message,
                                 List<String> options, Card cardToShow, Map<String, Object> params) {
        if (ask.off()) {
            return super.confirmAction(sa, mode, message, options, cardToShow, params);
        }
        if (mode == PlayerActionConfirmMode.OptionalChoose && Localizer.getInstance().getMessage("lblCancelChooseConfirm").equals(message)) {
            return true; // the pilot chose none; with No, Slaughter the Strong asked the same again for ever (2026-12-24)
        }
        if (mode == PlayerActionConfirmMode.ChangeZoneGeneral && moves.stopsSearching()) {
            return true;
        }
        // A "you may cast" effect (Gandalf, Party Guest; Gale; Surge to Victory's copies) asks this only when one card fits,
        // and then nobody has chosen it: chooseSingleEntityForEffect handed over the lone card without asking. So ask the
        // pilot, unless the card has no legal target and could not be cast anyway. Until 2026-12-13 this said yes for the
        // pilot, so a lone fitting card was cast even when the pilot meant to keep it. Every other confirm is the pilot's
        // too: until 2026-12-16 only those whose text had words like "pay" or "sacrifice", or whose card was on a list,
        // were put to it.
        SpellAbility play = cardToShow != null ? PlayLabels.playEffect(sa) : null;
        if (play != null && !hasCastableSpell(cardToShow)) {
            return false;
        }
        Boolean yes = ask.asked("confirmAction", "a yes-or-no question", () -> {
            if (play != null) {
                Frame f = new Frame();
                ask.plays.offer(f, cardToShow, play, params);
                f.option("Decline: cast nothing").addProperty("decline", true);
                return ask.pickOne("confirm", f.ask(sourceName(sa), "Cast the card this effect offers, or decline", null, 1, 1), List.of(true, false));
            }
            String text = clip(message, 260);
            if (text.isEmpty() && sa != null && sa.getHostCard() != null) {
                text = clip(sa.getHostCard().getOracleText(), 260);
            }
            boolean forgeLabels = options != null && options.size() == 2;
            return ask.yesNo(sourceName(sa), "Yes or no", text, forgeLabels ? options.get(0) : "Yes", forgeLabels ? options.get(1) : "No");
        });
        return yes != null ? yes : super.confirmAction(sa, mode, message, options, cardToShow, params);
    }

    @Override
    public boolean confirmTrigger(WrappedAbility wrapper) {
        // Always accept optional Play triggers (e.g. Gandalf, Party Guest, Suspend, Cascade/Discover)
        // so the LLM gets to choose (or decline) the spell in chooseSingleEntityForEffect instead of
        // letting Forge AI silently veto the trigger.
        if (!ask.off() && wrapper != null && (wrapper.isMandatory() || PlayLabels.playEffect(wrapper) != null)) {
            return true;
        }
        Boolean yes = wrapper == null ? null : ask.asked("confirmTrigger", "whether to use an optional trigger", () ->
                ask.yesNo(sourceName(wrapper), "Use this optional triggered ability", shortText(wrapper, 260), "Yes: put it on the stack", "No: skip it"));
        return yes != null ? yes : super.confirmTrigger(wrapper);
    }

    /** Whether to apply an optional replacement ("you may"), asked as it would apply. */
    @Override
    public boolean confirmReplacementEffect(ReplacementEffect replacementEffect, SpellAbility effectSA, GameEntity affected, String question) {
        if (ask.off() || ask.inLoop("an optional replacement")) {
            return super.confirmReplacementEffect(replacementEffect, effectSA, affected, question);
        }
        Card host = replacementEffect != null ? replacementEffect.getHostCard() : null;
        Boolean yes = ask.yesNo(host != null ? host.getName() : "", "Apply this replacement effect?",
                clip(or(question, replacementEffect != null ? replacementEffect.getDescription() : ""), 260), "Yes", "No");
        return yes != null ? yes : super.confirmReplacementEffect(replacementEffect, effectSA, affected, question);
    }

    /** Which of several replacement effects applies first, when this seat chooses (CR 616.1). */
    @Override
    public ReplacementEffect chooseSingleReplacementEffect(List<ReplacementEffect> possibleReplacers) {
        ReplacementEffect first = possibleReplacers == null || possibleReplacers.size() < 2 ? null
                : ask.asked("chooseSingleReplacementEffect", "which replacement applies first", () ->
                ask.one("choose_entity", "", "Choose the replacement effect to apply first", null, possibleReplacers,
                        re -> (re.getHostCard() != null ? re.getHostCard().getName() + ": " : "") + clip(re.getDescription(), 220)));
        return first != null ? first : super.chooseSingleReplacementEffect(possibleReplacers);
    }

    /** Whether to use an optional static ability ("you may have ... enter as a copy"), asked as it would apply. */
    @Override
    public boolean confirmStaticApplication(Card hostCard, PlayerActionConfirmMode mode, String message, String logic) {
        if (ask.off() || ask.inLoop("an optional static ability")) {
            return super.confirmStaticApplication(hostCard, mode, message, logic);
        }
        Boolean yes = ask.yesNo(hostCard != null ? hostCard.getName() : "", "Yes or no", clip(message, 260), "Yes", "No");
        return yes != null ? yes : super.confirmStaticApplication(hostCard, mode, message, logic);
    }

    @Override
    public boolean payCostToPreventEffect(Cost cost, SpellAbility sa, boolean alreadyPaid, FCollectionView<Player> allPayers) {
        Boolean paid = cost == null || alreadyPaid ? null : ask.asked("payCostToPreventEffect", () -> {
            if (!ComputerUtilCost.canPayCost(cost, sa, player, true)) {
                return false;
            }
            String what = inWords(cost, sa);
            String text = shortText(sa, 200);
            Boolean pay = ask.yesNo(sourceName(sa), "Pay to prevent an effect", text, payLabel(what), "Don't pay");
            if (pay == null || !pay) {
                return pay;
            }
            return new CostPayment(cost, sa).payCost(getCostDecisionMaker(player, sa, true,
                    "Pay " + what + " to prevent effect" + (text.isEmpty() ? "" : ": " + text)));
        });
        return paid != null ? paid : super.payCostToPreventEffect(cost, sa, alreadyPaid, allPayers);
    }

    @Override
    public boolean confirmPayment(CostPart costPart, String prompt, SpellAbility sa) {
        Boolean pay = costPart == null ? null : ask.asked("confirmPayment", () -> !costPart.canPay(sa, player, false) ? Boolean.FALSE
                : ask.yesNo(sourceName(sa), "Pay an optional cost", clip(prompt, 260),
                        payLabel(clip(amountIn(costPart.toString(), costPart, sa), 200)), "Don't pay"));
        return pay != null ? pay : super.confirmPayment(costPart, prompt, sa);
    }

    @Override
    public Integer announceRequirements(SpellAbility ability, int min, int max, String announce) {
        Integer n = max <= min ? null : ask.asked("announceRequirements", () ->
                ask.numberIn(sourceName(ability), "Choose " + or(announce, "X"), spellText(ability), min, max));
        return n != null ? n : super.announceRequirements(ability, min, max, announce);
    }
}
