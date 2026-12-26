package fcsim.forge;

import forge.game.mana.ManaConversionMatrix;
import com.google.common.collect.ListMultimap;
import com.google.gson.JsonObject;
import forge.LobbyPlayer;
import forge.StaticData;
import forge.ai.ComputerUtil;
import forge.ai.ComputerUtilAbility;
import forge.ai.ComputerUtilCost;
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
import forge.game.cost.CostPayment;
import forge.game.keyword.KeywordInterface;
import forge.game.phase.PhaseType;
import forge.game.player.DelayedReveal;
import forge.game.player.Player;
import forge.game.player.PlayerActionConfirmMode;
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
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.function.Predicate;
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
    private final Payable payable;
    private final XCosts xs;
    private final Aiming aiming;
    private final Casting casting;
    private final ManaChoices mana;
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
        this.payable = new Payable(ask);
        this.xs = new XCosts(player, payable);
        this.aiming = new Aiming(ask, payable, this);
        this.casting = new Casting(ask, xs, aiming, this);
        this.mana = new ManaChoices(ask, payable);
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
                if (!payable.inSomeWay(sa) || lacksModeOrX(sa) || lacksLaterTarget(sa)) {
                    continue;
                }
                int needed = Targets.needed(sa);
                if (needed > 0) {
                    List<GameObject> cands = xs.targets(sa, needed);
                    if (cands.size() < needed) {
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
                            && sa.getSubAbility() == null && !ManaAbilities.givesUpMore(sa)
                            && cands.stream().noneMatch(o -> o instanceof Card c && c.isTapped())) {
                        continue;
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
            for (SpellAbility cur = Targets.unwrap(sa); cur != null; cur = cur.getSubAbility()) {
                ApiType api = cur.getApi();
                if (api == ApiType.CopySpellAbility || api == ApiType.ChangeTargets) {
                    return true;
                }
                if (cur.usesTargeting()) {
                    TargetRestrictions tgt = cur.getTargetRestrictions();
                    if (tgt != null && tgt.getZone() != null && tgt.getZone().contains(ZoneType.Stack)
                            && !Targets.onStack(cur).isEmpty()) {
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
                for (SpellAbility cur = Targets.unwrap(si.getSpellAbility()); cur != null; cur = cur.getSubAbility()) {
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
            for (SpellAbility cur = Targets.unwrap(sa); cur != null; cur = cur.getSubAbility()) {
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
                boolean stackTarget = Targets.onlyOnStack(tgt);
                if (isFirst && step != null) {
                    if (stackTarget && step.cachedStackId != null) {
                        for (SpellAbilityStackInstance si : Targets.onStack(cur)) {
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
            mana.floatAll(activeLoop.excludeFromFloat);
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
                if (floatAttempts == 0 && mana.canFloat()) {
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
                    casting.announce(chosen);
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
                    int added = mana.floatAll(Collections.emptySet());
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

    // ---- Casting a spell or activating an ability ---------------------------------------------------------------------

    @Override
    public boolean playChosenSpellAbility(SpellAbility sa) {
        if (ask.off() || sa == null || sa.isLandAbility()) {
            return super.playChosenSpellAbility(sa);
        }
        casting.play(sa);
        return true;
    }

    @Override
    public boolean playSaFromPlayEffect(SpellAbility sa) {
        SpellAbility way = ask.off() || sa == null ? null : ask.guarded("playSaFromPlayEffect", () -> casting.withOptionalCosts(sa));
        Boolean cast = way == null ? null : ask.guarded("playSaFromPlayEffect", () -> casting.playFromEffect(way));
        return cast != null ? cast : super.playSaFromPlayEffect(way != null ? way : sa);
    }

    @Override
    public int chooseNumberForKeywordCost(SpellAbility sa, Cost cost, KeywordInterface keyword, String prompt, int max) {
        Integer times = casting.timesToPay(sa, cost, keyword, prompt, max);
        return times != null ? times : super.chooseNumberForKeywordCost(sa, cost, keyword, prompt, max);
    }

    @Override
    public List<Card> chooseCardsForSplice(SpellAbility sa, List<Card> cards) {
        List<Card> spliced = casting.splice(sa, cards);
        return spliced != null ? spliced : super.chooseCardsForSplice(sa, cards);
    }

    @Override
    public CardCollectionView chooseCardsToDelve(int genericAmount, CardCollection grave) {
        // of a copy: Forge's AI takes what it would exile out of the list, and until 2026-12-23 the pilot was offered the rest
        return casting.delve(genericAmount, grave, super.chooseCardsToDelve(genericAmount, grave == null ? null : new CardCollection(grave)));
    }

    @Override
    public Map<Card, ManaCostShard> chooseCardsForConvokeOrImprovise(SpellAbility sa, ManaCost cost, CardCollectionView untapped, boolean artifacts,
                                                                     boolean creatures, Integer most) {
        Map<Card, ManaCostShard> tapped = casting.tapFor(cost, untapped, artifacts, creatures, most);
        return tapped != null ? tapped : super.chooseCardsForConvokeOrImprovise(sa, cost, untapped, artifacts, creatures, most);
    }

    @Override
    public Mana chooseManaFromPool(List<Mana> choices) {
        return mana.fromPool(choices);
    }

    @Override
    public boolean payManaCost(ManaCost toPay, CostPartMana costPartMana, SpellAbility sa, String prompt, ManaConversionMatrix matrix, boolean effect) {
        return mana.pay(toPay, sa, effect);
    }

    @Override
    public List<ManaCostShard> chooseShardsToPayWithLife(SpellAbility sa, ManaCostBeingPaid cost, List<List<ManaCostShard>> ways) {
        List<ManaCostShard> paid = mana.paidWithLife(sa, cost, ways);
        return paid != null ? paid : super.chooseShardsToPayWithLife(sa, cost, ways);
    }

    // ---- Modes and targets -------------------------------------------------------------------------------------------

    @Override
    public List<AbilitySub> chooseModeForAbility(SpellAbility sa, List<AbilitySub> possible, int min, int num, boolean allowRepeat) {
        Payable.Modes offered = aiming.offered(sa, possible, min, num);
        List<AbilitySub> chosen = aiming.modes(sa, offered, min, allowRepeat);
        return chosen != null ? chosen : super.chooseModeForAbility(sa, offered.modes(), min, offered.most(), allowRepeat);
    }

    @Override
    public boolean chooseTargetsFor(SpellAbility sa) {
        Boolean aimed = aiming.aim(sa);
        return aimed != null ? aimed : super.chooseTargetsFor(sa);
    }

    @Override
    public TargetChoices chooseNewTargetsFor(SpellAbility ability, Predicate<GameObject> filter, boolean optional) {
        TargetChoices anew = aiming.aimAnew(ability, filter, optional);
        return anew != null ? anew : super.chooseNewTargetsFor(ability, filter, optional);
    }

    @Override
    protected void chooseNewTargetsForCopy(SpellAbility copy) {
        if (!aiming.aimCopy(copy)) {
            super.chooseNewTargetsForCopy(copy);
        }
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
        if (!ask.off() && sa.getApi() != ApiType.Charm && !Targets.hasAny(sa)) {
            return super.prepareSingleSa(host, sa, true);
        }
        Boolean ready = ask.asked("prepareSingleSa", "the modes and targets of a trigger", () -> aiming.ready(sa));
        return ready != null ? ready : super.prepareSingleSa(host, sa, isMandatory);
    }

    /** An ability resolved without the stack (a replacement effect's, an opening hand's): the pilot aims it. */
    @Override
    public void playSpellAbilityNoStack(SpellAbility effectSA, boolean canSetupTargets) {
        if (ask.off() || !canSetupTargets || !Targets.hasAny(effectSA) || ask.inLoop("the targets of an ability without the stack")) {
            super.playSpellAbilityNoStack(effectSA, canSetupTargets);
            return;
        }
        Aiming.reset(effectSA);
        aiming.aimAll(effectSA);
        ComputerUtil.playNoStack(player, effectSA, game, true);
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

    /** Whether the play cannot be made because there is no mode with a target that can be paid for, or no X: Red Elemental
     *  Blast was offered with nothing blue in sight, and Gogo's {X}{X} (X can't be 0) with one land, until 2026-12-25. */
    private boolean lacksModeOrX(SpellAbility sa) {
        if (XCosts.isChosen(sa)) {
            return xs.values(sa).isEmpty();
        }
        if (sa.getApi() != ApiType.Charm || sa.hasParam("CanRepeatModes") || sa.hasParam("Optional")) {
            return false;
        }
        String num = sa.getParamOrDefault("CharmNum", "1");
        int most = AbilityUtils.calculateAmount(sa.getHostCard(), num, sa);
        int least = AbilityUtils.calculateAmount(sa.getHostCard(), sa.getParamOrDefault("MinCharmNum", num), sa);
        List<AbilitySub> possible = CharmEffect.makePossibleOptions(sa);
        return least > 0 && (possible.size() < least || payable.modes(sa, possible, least, most).modes().isEmpty());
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
            if (Targets.of(part).isEmpty()) {
                return true;
            }
        }
        return false;
    }

    // ---- X-Cost Selection, Library Tutors, Discards, Sacrifices, Types --------------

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
            list.removeIf(item -> item instanceof Card c && !Targets.canCast(c, player));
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
            return new CardCollection(casting.giveUp(sa, valid));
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
        if (play != null && !Targets.canCast(cardToShow, player)) {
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
