package fcsim.forge;

import com.google.gson.JsonObject;
import forge.ai.ComputerUtilAbility;
import forge.ai.ComputerUtilCost;
import forge.game.Game;
import forge.game.GameActionUtil;
import forge.game.GameObject;
import forge.game.ability.AbilityUtils;
import forge.game.ability.ApiType;
import forge.game.ability.effects.CharmEffect;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.spellability.AbilitySub;
import forge.game.spellability.OptionalCost;
import forge.game.spellability.OptionalCostValue;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetRestrictions;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.EnumSet;
import java.util.HashMap;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/** What a player can play now: the lands, spells and abilities the pilot is offered at priority. */
final class Plays {
    private final Questions ask;
    private final Game game;
    private final Player player;
    private final Underway underway;
    private final Payable payable;
    private final XCosts xs;

    Plays(Questions ask, Payable payable, XCosts xs) {
        this.ask = ask;
        this.game = ask.game;
        this.player = ask.player;
        this.underway = ask.underway;
        this.payable = payable;
        this.xs = xs;
    }

    /** `inLoop`: also what was tried already and what looks like it would do nothing, since the pilot chose it as a step. */
    List<SpellAbility> now(boolean inLoop) {
        PuzzleReplay replay = ask.puzzle.replay;
        List<PuzzleReplay.Play> known = replay == null ? null : replay.next();
        List<SpellAbility> again = known == null ? null : again(known);
        if (again != null) {
            return again;
        }
        Look look = new Look(inLoop);
        look.forLands();
        look.forSpellsAndAbilities();
        look.forMana();
        look.dropLookAlikes();
        if (replay != null && known == null) {
            replay.found(look.found.stream().map(look.told::get).toList());
        }
        return look.found;
    }

    /** What the pilot was offered last, in which turn, and where each card was. */
    private List<SpellAbility> offered = List.of();
    private final Map<SpellAbility, ZoneType> offeredFrom = new IdentityHashMap<>();
    private int offeredIn = -1;

    void offered(List<SpellAbility> options) {
        offered = List.copyOf(options);
        offeredFrom.clear();
        options.stream().filter(sa -> sa.getHostCard() != null && sa.getHostCard().getZone() != null)
                .forEach(sa -> offeredFrom.put(sa, sa.getHostCard().getZone().getZoneType()));
        offeredIn = game.getPhaseHandler().getTurn();
    }

    /**
     * What else could be played before the player untaps, as this is paid for: what the pilot was offered beside it this turn, and
     * what can be played at any time, also a counterspell with nothing to counter yet. Those that take no mana and tap nothing are
     * left out: they stay possible whatever is tapped.
     */
    List<SpellAbility> besides(SpellAbility paid) {
        List<SpellAbility> all = new ArrayList<>();
        PhaseType phase = game.getPhaseHandler().getPhase();
        if (offeredIn == game.getPhaseHandler().getTurn() && !(game.getPhaseHandler().isPlayerTurn(player) && phase.isAfter(PhaseType.MAIN2))) {
            offered.stream().filter(sa -> offeredFrom.containsKey(sa) && sa.getHostCard().isInZone(offeredFrom.get(sa))).forEach(all::add);
        }
        for (SpellAbility sa : waysToPlay(availableCards())) {
            if (sa.canPlay() && !sa.isForbidden(player) && (sa.isSpell() || hasTargets(sa) && !doesNothing(sa))) {
                all.add(sa);
            }
        }
        Set<String> seen = new HashSet<>();
        Card casting = paid.isSpell() ? paid.getHostCard() : null;
        String itself = key(paid);
        all.removeIf(sa -> sa.isManaAbility() || sa.isLandAbility() || sa.getPayCosts() == null || sa.getHostCard().equals(casting)
                || !sa.getPayCosts().hasManaCost() && !sa.getPayCosts().hasTapCost()
                || key(sa).equals(itself) || !seen.add(Alike.key(sa.getHostCard()) + ofItsCard(sa)));
        return all;
    }

    /** The pilot chose this: if it does not work, it is not offered again where nothing has changed. */
    void tried(SpellAbility sa) {
        underway.tried.add(key(sa));
        if (sa.isSpell() && sa.getHostCard() != null) {
            underway.spellsTried.add(sa.getHostCard().getId());
        }
    }

    private static String key(SpellAbility sa) {
        return (sa.getHostCard() != null ? String.valueOf(sa.getHostCard().getId()) : "none") + "::" + ofItsCard(sa);
    }

    /** Which play of its card it is: also with which optional and alternative costs, of which its description says nothing. */
    static String ofItsCard(SpellAbility sa) {
        StringBuilder costs = new StringBuilder();
        for (OptionalCost oc : sa.getOptionalCosts()) {
            costs.append('+').append(oc.name());
        }
        if (sa.getAlternativeCost() != null) {
            costs.append("+alt:").append(sa.getAlternativeCost().name());
        }
        return (sa.isLandAbility() ? "LAND" : sa.isSpell() ? "SPELL" : "ACT") + "::" + describe(sa) + costs;
    }

    static String describe(SpellAbility sa) {
        return sa.getDescription() != null ? sa.getDescription() : sa.toString();
    }

    /** The plays an earlier game with the same answers had here, or null if one of them is not to be found. */
    private List<SpellAbility> again(List<PuzzleReplay.Play> known) {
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
                case SPELL -> waysToPlay(new CardCollection(c));
                case MANA -> new ArrayList<>(c.getManaAbilities());
            });
            SpellAbility it = all.stream().filter(sa -> key(sa).equals(play.key())).skip(play.nth()).findFirst().orElse(null);
            if (it == null) {
                return null;
            }
            it.setActivatingPlayer(player);
            again.add(it);
        }
        return again;
    }

    /** The cards this seat may find a play on: Forge's list, and what is on the stack (Lightning Storm is added to there). */
    private CardCollection availableCards() {
        CardCollection all = new CardCollection(ComputerUtilAbility.getAvailableCards(game, player));
        for (Card c : game.getCardsIn(ZoneType.Stack)) {
            if (!all.contains(c) && c.getSpellAbilities().anyMatch(SpellAbility::isActivatedAbility)) {
                all.add(c);
            }
        }
        return all;
    }

    /** Each spell or ability of the cards with every way to pay for it. */
    private List<SpellAbility> waysToPlay(CardCollection cards) {
        List<SpellAbility> all = new ArrayList<>();
        for (SpellAbility base : ComputerUtilAbility.getSpellAbilities(cards, player)) {
            base.setActivatingPlayer(player);
            for (SpellAbility form : GameActionUtil.getAdditionalCostSpell(base)) {
                List<SpellAbility> ways = new ArrayList<>();
                ways.add(form);
                ways.addAll(GameActionUtil.getAlternativeCosts(form, player, false));
                for (SpellAbility way : ways) {
                    way.setActivatingPlayer(player);
                    all.add(way);
                    addWithOptionalCosts(way, all);
                }
            }
        }
        return all;
    }

    /**
     * The same play with each choice of its optional costs (kicker, entwine, buyback, jump-start...), each its
     * own option: whether to pay them is the pilot's choice, made with the plays in view. Until 2026-12-16 Forge's AI
     * chose them for every play listed (Savage Beating was offered entwined or not as the AI liked).
     */
    private void addWithOptionalCosts(SpellAbility sa, List<SpellAbility> all) {
        List<OptionalCostValue> costs = GameActionUtil.getOptionalCostValues(sa);
        int k = Math.min(costs.size(), 3); // more than three optional costs on one spell: the rest are not offered
        for (int set = 1; set < 1 << k; set++) {
            List<OptionalCostValue> paid = new ArrayList<>();
            for (int i = 0; i < k; i++) {
                if ((set >> i & 1) == 1) {
                    paid.add(costs.get(i));
                }
            }
            SpellAbility with = GameActionUtil.addOptionalCosts(sa, paid);
            with.setActivatingPlayer(player);
            all.add(with);
        }
    }

    /** One look at everything there may be to play. */
    private final class Look {
        private final boolean inLoop;
        private final List<SpellAbility> found = new ArrayList<>();
        private final Set<String> seen = new HashSet<>();
        /** For a search, how to find each of them again. */
        private final Map<SpellAbility, PuzzleReplay.Play> told = new IdentityHashMap<>();
        private final Map<String, Integer> met = new HashMap<>();

        Look(boolean inLoop) {
            this.inLoop = inLoop;
        }

        private void tell(Card c, PuzzleReplay.Kind kind, SpellAbility sa, String key) {
            if (ask.puzzle.replay != null) {
                told.put(sa, new PuzzleReplay.Play(c.getId(), kind, key, met.merge(kind + " " + key, 1, Integer::sum) - 1));
            }
        }

        /** Also the land on the back of a card, when it may be played. */
        private void forLands() {
            CardCollection lands = ComputerUtilAbility.getAvailableLandsToPlay(game, player); // null where it is no time to play one
            for (Card land : lands == null ? CardCollection.EMPTY : lands) {
                for (SpellAbility sa : land.getAllPossibleAbilities(player, true)) {
                    if (sa.isLandAbility()) {
                        sa.setActivatingPlayer(player);
                        String key = key(sa);
                        tell(land, PuzzleReplay.Kind.LAND, sa, key);
                        if (sa.canPlay() && !underway.tried.contains(key) && seen.add(key)) {
                            found.add(sa);
                        }
                    }
                }
            }
        }

        private void forSpellsAndAbilities() {
            for (SpellAbility sa : waysToPlay(cards())) {
                String key = key(sa);
                if (sa.getHostCard() != null) {
                    tell(sa.getHostCard(), PuzzleReplay.Kind.SPELL, sa, key);
                }
                if (sa.isManaAbility() || sa.isLandAbility()) {
                    continue;
                }
                try {
                    if (canPlay(sa) && (inLoop || !doesNothing(sa) && !wasTried(sa, key)) && seen.add(key)) {
                        found.add(sa);
                    }
                } catch (Exception e) {
                    ask.seat.fellBack("bridge: whether to offer " + Labels.sourceName(sa) + ": " + e);
                }
            }
        }

        private CardCollection cards() {
            CardCollection cards = new CardCollection();
            Map<String, Integer> alike = new HashMap<>();
            for (Card c : availableCards()) {
                // ten of a kind are enough to choose plays from: going through 1,800 tokens took minutes at each priority
                if (!c.isInPlay() || !c.isToken() || alike.merge(Alike.key(c), 1, Integer::sum) <= 10) {
                    cards.add(c);
                }
            }
            return cards;
        }

        private boolean wasTried(SpellAbility sa, String key) {
            return underway.tried.contains(key) || sa.isSpell() && sa.getHostCard() != null && underway.spellsTried.contains(sa.getHostCard().getId());
        }

        // Mana abilities that cost more than a tap are plays too: what they give up is the point of them (Ashnod's Altar in a
        // loop, a Food for Gilded Goose under Ygra), and Vivi Ornitier's {0} is mana Forge's payer does not find. Until
        // 2026-12-23 they were only ever used by that payer, on creatures of its choosing. They wake the pilot by
        // themselves only on its own turn, or in a puzzle, where every answer of an opponent is to be tried.
        private void forMana() {
            boolean others = !found.isEmpty();
            if (!others && !game.getPhaseHandler().isPlayerTurn(player) && !ask.puzzle.everyMana) {
                return;
            }
            boolean byHand = ask.puzzle.tapsByHand(ask.seat) && (others || mayTapInAnswer());
            Set<String> alike = new HashSet<>();
            for (Card c : player.getCardsIn(ZoneType.Battlefield)) {
                for (SpellAbility ma : c.getManaAbilities()) {
                    try {
                        ma.setActivatingPlayer(player);
                        String key = key(ma);
                        tell(c, PuzzleReplay.Kind.MANA, ma, key);
                        if ((byHand || isForItself(ma)) && !underway.tried.contains(key) && ma.canPlay() && !ma.isForbidden(player)
                                && ComputerUtilCost.canPayCost(ma, player, false) && alike.add(Alike.key(c) + ma.getDescription())) {
                            found.add(ma);
                        }
                    } catch (Exception e) {
                        ask.seat.fellBack("bridge: whether to offer the mana of " + c.getName() + ": " + e);
                    }
                }
            }
        }

        /** Whether a mana ability is worth a question for what it takes or does beside the mana. */
        private boolean isForItself(SpellAbility ma) {
            // one that sacrifices its source asks too where every mana ability is offered: Heart of Ramos may be
            // worth more in the graveyard (2026-12-24)
            // and a land that hurts or feeds someone when it is tapped: at exactly 10 life an opponent's Adarkar
            // Wastes is an answer to Hidetsugu's Second Rite (2026-12-24)
            // and one that can be used again and again, though there is nothing to pay for yet (2026-12-25)
            return ManaAbilities.givesUpMore(ma) || !ask.puzzle.everyMana && ManaAbilities.isRepeatable(ma) || ask.puzzle.everyMana && ManaAbilities.doesMore(ma)
                    || (ask.puzzle.everyMana || !found.isEmpty()) && ManaAbilities.sacrificesItself(ma);
        }

        /** Plays the pilot cannot tell apart are offered once: two "you may play" permissions on one card (Flameshape's)
         *  made two options "Cast Narset's Reversal (face down) {U}{U} from exile" (pod 1302, 2026-12-19 Haiku suite). */
        private void dropLookAlikes() {
            Set<String> shown = new HashSet<>();
            found.removeIf(sa -> {
                JsonObject o = ask.playLabels.option(new Frame(), sa);
                return !shown.add(o.get("card_id").getAsInt() + "|" + o.get("label").getAsString());
            });
        }
    }

    // ---- Whether a play can be made ----------------------------------------------------------------------------------

    private boolean canPlay(SpellAbility sa) {
        return sa.canPlay() && !sa.isForbidden(player) && payable.inSomeWay(sa) && !lacksModeOrX(sa) && !lacksLaterTarget(sa) && hasTargets(sa);
    }

    private boolean hasTargets(SpellAbility sa) {
        int needed = Targets.needed(sa);
        if (needed == 0) {
            return true;
        }
        List<GameObject> targets = xs.targets(sa, needed);
        if (targets.size() < needed) {
            return false;
        }
        // Skip no-op Equip onto the only creature already equipped by this Equipment
        Card host = sa.getHostCard();
        return !(sa.getApi() == ApiType.Attach && host.isEquipment() && host.isEquipping() && targets.size() == 1 && targets.get(0).equals(host.getEquipping()));
    }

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

    // ---- Whether it is worth offering --------------------------------------------------------------------------------

    private boolean doesNothing(SpellAbility sa) {
        return untapsNothing(sa) || cheapensNothing(sa) || crewsForNothing(sa);
    }

    /** Skip no-op activated Untap (e.g. Voltaic Key) when no legal target is tapped; what else it costs may
     *  be the point of it (Quirion Ranger's Forest). */
    private boolean untapsNothing(SpellAbility sa) {
        int needed = ask.puzzle.everyMana || sa.isSpell() || sa.getApi() != ApiType.Untap || sa.getSubAbility() != null ? 0 : Targets.needed(sa);
        return needed > 0 && !ManaAbilities.givesUpMore(sa) && xs.targets(sa, needed).stream().noneMatch(o -> o instanceof Card c && c.isTapped());
    }

    /** Skip no-op instant/sorcery discount activations (e.g. Kaza) when no instant/sorcery is available to cast. */
    private boolean cheapensNothing(SpellAbility sa) {
        return !sa.isSpell() && sa.getApi() == ApiType.Effect && sa.getDescription() != null
                && sa.getDescription().toLowerCase().contains("next instant or sorcery spell you cast this turn costs")
                && !hasInstantOrSorcery();
    }

    private boolean hasInstantOrSorcery() {
        boolean mine = game.getPhaseHandler().isPlayerTurn(player);
        return player.getCardsIn(ZoneType.Hand, ZoneType.Exile, ZoneType.Graveyard, ZoneType.Command).anyMatch(c ->
                (c.isInstant() || c.isSorcery() && (mine || c.hasKeyword("Flash")))
                        && !(c.isInZone(ZoneType.Exile) && c.isFaceDown() && c.mayPlay(player).isEmpty()));
    }

    /** Skip Crew on opponents' non-combat empty-stack phases (still offered during combat, end step, or non-empty stack). */
    private boolean crewsForNothing(SpellAbility sa) {
        PhaseType phase = game.getPhaseHandler().getPhase();
        return sa.isCrew() && !game.getPhaseHandler().isPlayerTurn(player) && game.getStack().isEmpty()
                && (phase == PhaseType.UPKEEP || phase == PhaseType.DRAW || phase.isMain());
    }

    // an EnumSet, which may be asked for null: a spell cast face down has no api, and Set.of() threw (2026-12-25)
    private static final Set<ApiType> UNTAPS = EnumSet.of(ApiType.Untap, ApiType.UntapAll, ApiType.TapOrUntap, ApiType.TapOrUntapAll);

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
}
