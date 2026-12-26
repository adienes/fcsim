package fcsim.forge;

import com.google.common.collect.ListMultimap;
import forge.LobbyPlayer;
import forge.ai.ComputerUtil;
import forge.ai.ComputerUtilCost;
import forge.ai.PlayerControllerAi;
import forge.card.ColorSet;
import forge.card.ICardFace;
import forge.card.MagicColor;
import forge.card.mana.ManaCost;
import forge.card.mana.ManaCostShard;
import forge.game.Game;
import forge.game.GameEntity;
import forge.game.GameObject;
import forge.game.ability.ApiType;
import forge.game.ability.effects.RollDiceEffect;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.card.CardLists;
import forge.game.card.CardPredicates;
import forge.game.card.CardState;
import forge.game.card.CardView;
import forge.game.card.CounterType;
import forge.game.combat.Combat;
import forge.game.cost.Cost;
import forge.game.cost.CostDecisionMakerBase;
import forge.game.cost.CostEnlist;
import forge.game.cost.CostPart;
import forge.game.cost.CostPartMana;
import forge.game.cost.CostPayment;
import forge.game.keyword.KeywordInterface;
import forge.game.mana.Mana;
import forge.game.mana.ManaConversionMatrix;
import forge.game.mana.ManaCostBeingPaid;
import forge.game.player.DelayedReveal;
import forge.game.player.Player;
import forge.game.player.PlayerActionConfirmMode;
import forge.game.player.PlayerView;
import forge.game.replacement.ReplacementEffect;
import forge.game.spellability.AbilitySub;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetChoices;
import forge.game.trigger.WrappedAbility;
import forge.game.zone.ZoneType;
import forge.util.ITriggerEvent;
import forge.util.Localizer;
import forge.util.collect.FCollectionView;
import org.apache.commons.lang3.tuple.ImmutablePair;
import org.apache.commons.lang3.tuple.Pair;

import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.function.Predicate;
import java.util.stream.Collectors;

import static fcsim.forge.Labels.amountIn;
import static fcsim.forge.Labels.inWords;
import static fcsim.forge.Labels.or;
import static fcsim.forge.Labels.payLabel;
import static fcsim.forge.Labels.shortText;
import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;
import static fcsim.forge.StateSerializer.clip;

/**
 * A player of Forge whose decisions a model makes, the seat's pilot: each override here puts one of Forge's questions to it.
 *
 * It extends Forge's AI, which does what is no decision (tapping lands for a cost, taking back a cast that failed, playing
 * copies of the game) and which answers where the pilot gave none that can be carried out: what the classes this one hands
 * on to say with null.
 *
 * A choice without an override here is the AI's, and nobody is told: until 2026-12-24 it exerted and enlisted, unlocked a
 * Room's doors, went on through a dungeon and chose the colors, keywords and protections of effects.
 */
public final class LlmPlayerController extends PlayerControllerAi {
    /** Asks the seat's pilot about this player's decisions. */
    final Questions ask;
    private final Passing passing;
    private final Priority priority;
    private final Aiming aiming;
    private final Casting casting;
    private final ManaChoices mana;
    private final Combats combats;
    private final CardMoves moves;
    private final Triggers triggers;
    private final Names names;
    /** What the pilot called for a coin the last time. */
    private Boolean calledHeads = null;

    LlmPlayerController(Game game, Player player, LobbyPlayer lobby, Seat seat, PuzzleMode puzzle) {
        this(player, lobby, new Questions(game, player, seat, puzzle));
    }

    private LlmPlayerController(Player player, LobbyPlayer lobby, Questions ask) {
        super(ask.game, player, lobby);
        this.ask = ask;
        Payable payable = new Payable(ask);
        XCosts xs = new XCosts(player, payable);
        this.aiming = new Aiming(ask, payable, this);
        this.casting = new Casting(ask, xs, aiming, this);
        Plays plays = new Plays(ask, payable, xs);
        this.mana = new ManaChoices(ask, payable, new Sparing(ask, plays, payable));
        ManaMaking making = new ManaMaking(ask);
        this.passing = new Passing(ask);
        this.priority = new Priority(ask, plays, passing, new Loops(ask, plays, passing, making, casting), making, casting);
        this.combats = new Combats(ask);
        this.moves = new CardMoves(ask, this::reveal);
        this.triggers = new Triggers(ask);
        this.names = new Names(ask);
    }

    /** What makes another player's decisions for this seat: its questions are about that player, and go to this seat's pilot. */
    LlmPlayerController decidingFor(Player controlled) {
        Questions own = controlled.getController() instanceof LlmPlayerController llm ? llm.ask : null;
        LlmPlayerController deciding = new LlmPlayerController(controlled, getLobbyPlayer(), ask.about(controlled, own));
        deciding.passing.asksInUpkeep = passing.asksInUpkeep;
        return deciding;
    }

    /** In a puzzle that begins in the upkeep, that step is one to act in like any other. */
    void askInUpkeep() {
        passing.asksInUpkeep = true;
    }

    @Override
    public void reveal(CardCollectionView cards, ZoneType zone, Player owner, String messagePrefix, boolean addSuffix) {
        ask.memory.saw(cards);
        super.reveal(cards, zone, owner, messagePrefix, addSuffix);
    }

    @Override
    public void reveal(List<CardView> cards, ZoneType zone, PlayerView owner, String messagePrefix,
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

    // ---- Mulligans and the opening hand ------------------------------------------------------------------------------

    @Override
    public boolean mulliganKeepHand(Player firstPlayer, int cardsToReturn) {
        Boolean keep = ask.asked("mulligan", () -> {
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
        List<Card> chosen = cardsToReturn <= 0 || hand.size() <= cardsToReturn ? null : ask.asked("mulligan_bottom", () -> {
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
        List<SpellAbility> chosen = usable == null || usable.isEmpty() ? null : ask.asked("chooseSaToActivateFromOpeningHand", () ->
                ask.some("choose_cards", "", "Before the game: choose which of these to use", null, usable,
                        sa -> sourceName(sa) + ": " + clip(sa.getDescription(), 220), 0, usable.size()));
        return chosen != null ? chosen : super.chooseSaToActivateFromOpeningHand(usable);
    }

    // ---- Playing a land, casting a spell or activating an ability ----------------------------------------------------

    @Override
    public List<SpellAbility> chooseSpellAbilityToPlay() {
        List<SpellAbility> chosen = ask.asked("chooseSpellAbilityToPlay", priority::choose);
        return chosen == null ? super.chooseSpellAbilityToPlay() : chosen.isEmpty() ? null : chosen;
    }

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
        Integer times = ask.asked("chooseNumberForKeywordCost", () -> casting.timesToPay(sa, cost, keyword, prompt, max));
        return times != null ? times : super.chooseNumberForKeywordCost(sa, cost, keyword, prompt, max);
    }

    @Override
    public List<Card> chooseCardsForSplice(SpellAbility sa, List<Card> cards) {
        List<Card> spliced = ask.asked("chooseCardsForSplice", () -> casting.splice(sa, cards));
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
        List<ManaCostShard> paid = sa.isManaAbility() ? null : ask.asked("chooseShardsToPayWithLife", () -> mana.paidWithLife(sa, cost, ways));
        return paid != null ? paid : super.chooseShardsToPayWithLife(sa, cost, ways);
    }

    @Override
    public CostDecisionMakerBase getCostDecisionMaker(Player p, SpellAbility sa, boolean effect, String prompt) {
        return ask.off() || !player.equals(p) ? super.getCostDecisionMaker(p, sa, effect, prompt) : new LlmCostDecision(p, sa, effect, ask);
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
        Boolean ready = ask.asked("prepareSingleSa", () -> aiming.ready(sa));
        return ready != null ? ready : super.prepareSingleSa(host, sa, isMandatory);
    }

    /** An ability resolved without the stack (a replacement effect's, an opening hand's): the pilot aims it. */
    @Override
    public void playSpellAbilityNoStack(SpellAbility effectSA, boolean canSetupTargets) {
        if (ask.off() || !canSetupTargets || !Targets.hasAny(effectSA)) {
            super.playSpellAbilityNoStack(effectSA, canSetupTargets);
            return;
        }
        Aiming.reset(effectSA);
        aiming.aimAll(effectSA);
        ComputerUtil.playNoStack(player, effectSA, ask.game, true);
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

    @Override
    public List<SpellAbility> orderSimultaneousSa(List<SpellAbility> activePlayerSAs) {
        List<SpellAbility> ordered = triggers.order(activePlayerSAs);
        return ordered != null ? ordered : super.orderSimultaneousSa(activePlayerSAs);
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
        Map<GameEntity, Integer> divided = ask.asked("divideShield", () -> combats.divideShield(source, affected, shield));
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
        Boolean top = c == null ? null : ask.asked("willPutCardOnTop", () -> moves.clash(c));
        return top != null ? top : super.willPutCardOnTop(c);
    }

    // ---- Cards and players for an effect -----------------------------------------------------------------------------

    @Override
    public CardCollectionView chooseCardsForEffect(CardCollectionView sourceList, SpellAbility sa, String title,
                                                   int min, int max, boolean isOptional, Map<String, Object> params) {
        if (!isOptional && ask.forced(sourceList, min)) {
            return new CardCollection(sourceList);
        }
        List<Card> chosen = sourceList == null || sourceList.isEmpty() ? null : ask.asked("chooseCardsForEffect", () ->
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
            // A "you may cast" effect offers only cards it can cast now: one without a legal target, or that something forbids, is left out.
            list.removeIf(item -> item instanceof Card c && !Targets.canCast(c, play, player));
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
                ask.playLabels.offer(f, c, play, params);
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
        if (ask.off() || optionList == null || optionList.isEmpty()) {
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
        // the pilot's own discards, and an opponent's that it chooses (Thoughtseize, Duress): until 2026-12-16 Forge's AI
        // chose from an opponent's hand
        List<Card> chosen = !any || validCards.size() <= min && min >= max ? null : ask.asked("chooseCardsToDiscardFrom", () ->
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
        SpellAbility way = abilities == null || abilities.size() < 2 ? null : ask.asked("getAbilityToPlay", () ->
                ask.pickOne("choose_entity", ask.playLabels.options(abilities).ask(hostCard != null ? hostCard.getName() : "",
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

    @Override
    public String chooseCardName(SpellAbility sa, Predicate<ICardFace> cpp, String valid, String message) {
        String name = names.card(sa, cpp != null ? cpp : face -> true, message);
        return name != null ? name : super.chooseCardName(sa, cpp, valid, message);
    }

    @Override
    public String chooseCardName(SpellAbility sa, List<ICardFace> faces, String message) {
        String name = names.card(sa, faces, message);
        return name != null ? name : super.chooseCardName(sa, faces, message);
    }

    @Override
    public String chooseSomeType(String kindOfType, SpellAbility sa, Collection<String> validTypes, boolean isOptional) {
        List<String> chosen = names.type(sa, kindOfType, validTypes, isOptional);
        return chosen == null ? super.chooseSomeType(kindOfType, sa, validTypes, isOptional) : chosen.isEmpty() ? null : chosen.get(0);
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
        CounterType chosen = options == null || options.size() < 2 ? null : ask.asked("chooseCounterType", () ->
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
        Integer n = values == null || values.size() <= 1 ? null : ask.asked("chooseNumber(list)", () ->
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

    // ---- Coins, dice and bids: Forge's AI took one at random until 2026-12-25, and never paid for a die ---------------------

    /** Of two coins that came up differently (Krark's Thumb), the one that counts. */
    @Override
    public boolean chooseFlipResult(SpellAbility sa, Player flipper, boolean call) {
        Boolean heads = ask.asked("chooseFlipResult", () -> {
            String[] comesTo = !call || calledHeads == null ? new String[]{"", ""}
                    : calledHeads ? new String[]{" (you win the flip)", " (you lose the flip)"} : new String[]{" (you lose the flip)", " (you win the flip)"};
            return ask.yesNo(sourceName(sa), "The coins came up differently: choose the one that counts", spellText(sa), "Heads" + comesTo[0], "Tails" + comesTo[1]);
        });
        return heads != null ? heads : super.chooseFlipResult(sa, flipper, call);
    }

    @Override
    public Integer chooseRollToIgnore(List<Integer> rolls) {
        Integer roll = rolls.size() < 2 ? null : ask.asked("chooseRollToIgnore", () ->
                ask.one("choose_entity", sourceName(ask.resolving()), "Choose the roll to ignore", null, rolls, String::valueOf));
        return roll != null ? roll : super.chooseRollToIgnore(rolls);
    }

    @Override
    public List<Integer> chooseDiceToReroll(List<Integer> rolls) {
        List<Integer> again = ask.asked("chooseDiceToReroll", () ->
                ask.some("choose_cards", sourceName(ask.resolving()), "Choose the dice to pay for rolling again, if any", null, rolls, String::valueOf, 0, rolls.size()));
        return again != null ? again : super.chooseDiceToReroll(rolls);
    }

    @Override
    public Integer chooseRollToModify(List<Integer> rolls) {
        List<Integer> roll = ask.asked("chooseRollToModify", () ->
                ask.oneOrNone(sourceName(ask.resolving()), "Choose a roll to pay for changing by 1, if any", rolls, String::valueOf));
        return roll != null && !roll.isEmpty() ? roll.get(0) : null;
    }

    @Override
    public RollDiceEffect.DieRollResult chooseRollToSwap(List<RollDiceEffect.DieRollResult> rolls) {
        List<RollDiceEffect.DieRollResult> roll = ask.asked("chooseRollToSwap", () ->
                ask.oneOrNone(sourceName(ask.resolving()), "Choose a roll to exchange with a creature's power or toughness, if any", rolls, r -> String.valueOf(r.getModifiedValue())));
        return roll != null && !roll.isEmpty() ? roll.get(0) : null;
    }

    @Override
    public String chooseRollSwapValue(List<String> choices, Integer roll, int power, int toughness) {
        String value = ask.asked("chooseRollSwapValue", () ->
                ask.one("choose_entity", sourceName(ask.resolving()), "Exchange the roll of " + roll + " with which value of the " + power + "/" + toughness, null, choices, String::valueOf));
        return value != null ? value : super.chooseRollSwapValue(choices, roll, power, toughness);
    }

    /** The cost of a change to a roll that the pilot has just chosen. */
    @Override
    public boolean payCostDuringRoll(Cost cost, SpellAbility sa) {
        Boolean paid = ask.asked("payCostDuringRoll", () -> {
            boolean pays = ComputerUtilCost.canPayCost(cost, sa, player, true)
                    && new CostPayment(cost, sa).payCost(getCostDecisionMaker(player, sa, true, "Pay for the roll"));
            if (!pays) {
                ask.underway.tell("You could not pay " + inWords(cost, sa) + " to change the roll of your dice, which stays as it was.");
            }
            return pays;
        });
        return paid != null ? paid : super.payCostDuringRoll(cost, sa);
    }

    @Override
    public boolean confirmBidAction(SpellAbility sa, PlayerActionConfirmMode mode, String question, int bid, Player winner) {
        Boolean higher = ask.asked("confirmBidAction", () -> ask.yesNo(sourceName(sa), "Bid more than " + bid + "?",
                "The highest bid so far is " + bid + ", by " + (player.equals(winner) ? "you" : winner.getName()) + ". " + spellText(sa), "Bid more", "Don't bid"));
        return higher != null ? higher : super.confirmBidAction(sa, mode, question, bid, winner);
    }

    @Override
    public CardCollectionView chooseCardsToRevealFromHand(int min, int max, CardCollectionView valid) {
        List<Card> chosen = valid.size() <= min || max <= 0 ? null : ask.asked("chooseCardsToRevealFromHand", () ->
                ask.cards(ask.resolving(), "Choose the cards to reveal from your hand", new CardCollection(valid), min, max));
        return chosen != null ? new CardCollection(chosen) : super.chooseCardsToRevealFromHand(min, max, valid);
    }

    @Override
    public String chooseSector(Card assignee, String ai, List<String> sectors) {
        String sector = sectors.size() < 2 ? null : ask.asked("chooseSector", () ->
                ask.one("choose_entity", assignee == null ? "" : assignee.getName(), "Choose a sector", null, sectors, String::valueOf));
        return sector != null ? sector : super.chooseSector(assignee, ai, sectors);
    }

    /** A two-way choice an effect gives (odd or even, heads or tails, tap or untap...). */
    @Override
    public boolean chooseBinary(SpellAbility sa, String question, BinaryChoiceType kindOfChoice, Boolean defaultVal) {
        if (kindOfChoice == null) {
            return super.chooseBinary(sa, question, null, defaultVal);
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
        Boolean first = ask.asked("chooseBinary", () ->
                ask.yesNo(sourceName(sa), question != null ? clip(question, 200) : "Choose one", spellText(sa), labels[0], labels[1]));
        calledHeads = kindOfChoice == BinaryChoiceType.HeadsOrTails ? first : calledHeads;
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
        // pilot, unless the card could not be cast anyway. Until 2026-12-13 this said yes for the
        // pilot, so a lone fitting card was cast even when the pilot meant to keep it. Every other confirm is the pilot's
        // too: until 2026-12-16 only those whose text had words like "pay" or "sacrifice", or whose card was on a list,
        // were put to it.
        SpellAbility play = cardToShow != null ? PlayLabels.playEffect(sa) : null;
        if (play != null && !Targets.canCast(cardToShow, play, player)) {
            return false;
        }
        Boolean yes = ask.asked("confirmAction", () -> {
            if (play != null) {
                Frame f = new Frame();
                ask.playLabels.offer(f, cardToShow, play, params);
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
        Boolean yes = wrapper == null ? null : ask.asked("confirmTrigger", () ->
                ask.yesNo(sourceName(wrapper), "Use this optional triggered ability", shortText(wrapper, 260), "Yes: put it on the stack", "No: skip it"));
        return yes != null ? yes : super.confirmTrigger(wrapper);
    }

    /** Whether to apply an optional replacement ("you may"), asked as it would apply. */
    @Override
    public boolean confirmReplacementEffect(ReplacementEffect replacementEffect, SpellAbility effectSA, GameEntity affected, String question) {
        Card host = replacementEffect != null ? replacementEffect.getHostCard() : null;
        Boolean yes = ask.asked("confirmReplacementEffect", () -> ask.yesNo(host != null ? host.getName() : "", "Apply this replacement effect?",
                clip(or(question, replacementEffect != null ? replacementEffect.getDescription() : ""), 260), "Yes", "No"));
        return yes != null ? yes : super.confirmReplacementEffect(replacementEffect, effectSA, affected, question);
    }

    /** Which of several replacement effects applies first, when this seat chooses (CR 616.1). */
    @Override
    public ReplacementEffect chooseSingleReplacementEffect(List<ReplacementEffect> possibleReplacers) {
        ReplacementEffect first = possibleReplacers == null || possibleReplacers.size() < 2 ? null
                : ask.asked("chooseSingleReplacementEffect", () ->
                ask.one("choose_entity", "", "Choose the replacement effect to apply first", null, possibleReplacers,
                        re -> (re.getHostCard() != null ? re.getHostCard().getName() + ": " : "") + clip(re.getDescription(), 220)));
        return first != null ? first : super.chooseSingleReplacementEffect(possibleReplacers);
    }

    /** Whether to use an optional static ability ("you may have ... enter as a copy"), asked as it would apply. */
    @Override
    public boolean confirmStaticApplication(Card hostCard, PlayerActionConfirmMode mode, String message, String logic) {
        Boolean yes = ask.asked("confirmStaticApplication", () ->
                ask.yesNo(hostCard != null ? hostCard.getName() : "", "Yes or no", clip(message, 260), "Yes", "No"));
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
