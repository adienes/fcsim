package fcsim.forge;

import com.google.common.collect.Multiset;
import forge.game.CardTraitBase;
import forge.game.Game;
import forge.game.card.Card;
import forge.game.card.CounterType;
import forge.game.combat.Combat;
import forge.game.keyword.KeywordInterface;
import forge.game.phase.PhaseHandler;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.trigger.Trigger;
import forge.game.trigger.TriggerType;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.BiConsumer;
import java.util.function.Function;
import java.util.regex.Pattern;

/**
 * A key of a whole position, hidden cards included, for a search that comes to the same position by several ways: equal
 * for equal positions, whatever the order things came about in and whatever ids the cards have. It leaves out what the
 * board does not show, such as a delayed trigger, so what a search concludes from it is played out before it is believed.
 */
final class PositionKey {
    private PositionKey() {}

    /** Whether a key is given as the text it is made from, for finding out what tells two positions apart (see the "strays" of solve.py). */
    static boolean whole = false;

    private static Game lookedAt = null;
    private static boolean asksWhatWasSpent = false;

    /** What a card in any zone has about it that its name does not say. */
    private static final Map<String, Function<Card, Object>> OF_CARD = new LinkedHashMap<>();
    /** What a permanent has been told, has become and has done, that its size, its words and its abilities do not say. */
    private static final Map<String, Function<Card, Object>> OF_PERMANENT = new LinkedHashMap<>();
    /** What a player has done or has, beside life, mana, counters and cards. */
    private static final Map<String, Function<Player, Object>> OF_PLAYER = new LinkedHashMap<>();
    private static final Map<String, Function<Game, Object>> OF_GAME = new LinkedHashMap<>();

    // Everything Forge's cards can ask about that the table need not show, gone through field by field on 2026-12-25: until then a key left
    // out whatever had not gone wrong yet, last the creatures that crewed a vehicle, of which Getaway Car returns one. What only
    // ever grows is told as far as any card asks: a loop would come to a new position every time round.
    static {
        OF_CARD.put("new", Card::enteredThisTurn);
        OF_CARD.put("drawn", Card::getDrawnThisTurn);
        OF_CARD.put("foretold", Card::isForetold);
        OF_CARD.put("plotted", Card::isPlotted);
        OF_CARD.put("size", c -> c.isCreature() && !c.isInPlay() ? c.getNetPower() + "/" + c.getNetToughness() : null); // Ravenous Pursuit adds to one in hand
        OF_CARD.put("exiled with", Card::getExiledWith);
        OF_CARD.put("room", Card::getCurrentRoom);
        OF_CARD.put("encoding", Card::getEncodingCard);
        OF_CARD.put("haunting", Card::getHaunting);

        OF_PERMANENT.put("mode", Card::getChosenMode);
        OF_PERMANENT.put("number", Card::getChosenNumber);
        OF_PERMANENT.put("player", Card::getChosenPlayer);
        OF_PERMANENT.put("name", Card::getNamedCard);
        OF_PERMANENT.put("cards", Card::getChosenCards);
        OF_PERMANENT.put("type", Card::getChosenType);
        OF_PERMANENT.put("other type", Card::getChosenType2);
        OF_PERMANENT.put("types", Card::getNotedTypes);
        OF_PERMANENT.put("colors", Card::getChosenColors);
        OF_PERMANENT.put("parity", Card::getChosenEvenOdd);
        OF_PERMANENT.put("direction", Card::getChosenDirection);
        OF_PERMANENT.put("for each", Card::getChosenMap);
        OF_PERMANENT.put("gift", Card::getPromisedGift);
        OF_PERMANENT.put("protector", Card::getProtectingPlayer);
        OF_PERMANENT.put("sector", Card::getSector);
        OF_PERMANENT.put("sprocket", Card::getSprocket);
        OF_PERMANENT.put("rooms", Card::getUnlockedRooms);
        OF_PERMANENT.put("imprinted", Card::getImprintedCards);
        OF_PERMANENT.put("attached", Card::getAttachedCards); // an Aura says only the name of what it is on
        OF_PERMANENT.put("paired", Card::getPairedWith);
        OF_PERMANENT.put("encoded", Card::getEncodedCards);
        OF_PERMANENT.put("until it leaves", Card::getUntilLeavesBattlefield);
        OF_PERMANENT.put("has to block", Card::getMustBlockCards);
        OF_PERMANENT.put("blocks more", Card::canBlockAdditional);
        OF_PERMANENT.put("blocks any", Card::canBlockAny);
        OF_PERMANENT.put("class", c -> c.getClassLevel() > 1 ? c.getClassLevel() : 0);
        OF_PERMANENT.put("shields", Card::getShieldCount);
        OF_PERMANENT.put("monstrous", Card::isMonstrous);
        OF_PERMANENT.put("ring", Card::isRingBearer);
        OF_PERMANENT.put("goaded", Card::isGoaded);
        OF_PERMANENT.put("detained", Card::isDetained);
        OF_PERMANENT.put("renowned", Card::isRenowned);
        OF_PERMANENT.put("solved", Card::isSolved);
        OF_PERMANENT.put("harnessed", Card::isHarnessed);
        OF_PERMANENT.put("suspected", Card::isSuspected);
        OF_PERMANENT.put("prepared", Card::isPrepared);
        OF_PERMANENT.put("saddled", Card::isSaddled);
        OF_PERMANENT.put("bestowed", Card::isBestowed);
        OF_PERMANENT.put("unearthed", Card::isUnearthed);
        OF_PERMANENT.put("tribute", Card::isTributed);
        OF_PERMANENT.put("phased out", Card::isPhasedOut);
        OF_PERMANENT.put("to pay echo", Card::cameUnderControlSinceLastUpkeep);
        OF_PERMANENT.put("X", Card::getXManaCostPaid);
        OF_PERMANENT.put("cast from", c -> c.getCastFrom() == null ? null : c.getCastFrom().getZoneType());
        OF_PERMANENT.put("kicked", c -> c.getCastSA() == null ? null : c.getCastSA().getOptionalCosts()); // its enter trigger is still to come
        OF_PERMANENT.put("spent", c -> c.getCastSA() == null ? null : spent(c.getCastSA()));
        OF_PERMANENT.put("crewed by", Card::getCrewedByThisTurn);
        OF_PERMANENT.put("saddled by", Card::getSaddledByThisTurn);
        OF_PERMANENT.put("blocked", Card::getBlockedThisTurn);
        OF_PERMANENT.put("blocked by", Card::getBlockedByThisTurn);
        OF_PERMANENT.put("attacked", c -> Math.min(2, c.getDamageHistory().getCreatureAttacksThisTurn()));
        OF_PERMANENT.put("damaged", c -> c.getDamageHistory().getThisCombatDamaged());
        OF_PERMANENT.put("damaged an opponent", Card::hasDealtDamageToOpponentThisTurn);
        OF_PERMANENT.put("exerted", c -> c.getExertedThisTurn() > 0);
        OF_PERMANENT.put("fought", Card::getFoughtThisTurn);
        OF_PERMANENT.put("enlisted", Card::getEnlistedThisCombat);
        OF_PERMANENT.put("turned up", Card::wasTurnedFaceUpThisTurn);
        OF_PERMANENT.put("deathtouched", Card::hasBeenDealtDeathtouchDamage);
        OF_PERMANENT.put("excess", Card::hasBeenDealtExcessDamageThisTurn);

        OF_PLAYER.put("sacrificed", Player::getSacrificedThisTurn);
        OF_PLAYER.put("discarded", Player::getDiscardedThisTurn);
        OF_PLAYER.put("attacked with", Player::getCreaturesAttackedThisTurn);
        OF_PLAYER.put("drawn", Player::getNumDrawnThisTurn);
        OF_PLAYER.put("lands", Player::getLandsPlayedThisTurn);
        OF_PLAYER.put("gained", Player::getLifeGainedThisTurn);
        OF_PLAYER.put("times gained", Player::getLifeGainedTimesThisTurn);
        OF_PLAYER.put("lost", Player::getLifeLostThisTurn);
        OF_PLAYER.put("lost before", Player::getLifeLostLastTurn);
        OF_PLAYER.put("damage", Player::getAssignedDamage);
        OF_PLAYER.put("combat damage", Player::hasBeenDealtCombatDamageSinceLastTurn);
        OF_PLAYER.put("cast before", Player::getSpellsCastLastTurn);
        OF_PLAYER.put("tokens", Player::getNumTokenCreatedThisTurn);
        OF_PLAYER.put("scry", Player::getScryThisTurn);
        OF_PLAYER.put("surveil", Player::getSurveilThisTurn);
        OF_PLAYER.put("clues", Player::getInvestigateNumThisTurn);
        OF_PLAYER.put("explored", Player::getNumExploredThisTurn);
        OF_PLAYER.put("foretold", Player::getNumForetoldThisTurn);
        OF_PLAYER.put("ventured", Player::getVenturedThisTurn);
        OF_PLAYER.put("dungeons", Player::getCompletedDungeons);
        OF_PLAYER.put("crimes", Player::getCommittedCrimeThisTurn);
        OF_PLAYER.put("expent", Player::getExpentThisTurn);
        OF_PLAYER.put("flips", Player::getNumFlipsThisTurn);
        OF_PLAYER.put("rolls", Player::getDiceRollsThisTurn);
        OF_PLAYER.put("descended", Player::getDescended);
        OF_PLAYER.put("speed", Player::getSpeed);
        OF_PLAYER.put("ring", Player::getNumRingTemptedYou);
        OF_PLAYER.put("tapped a land", Player::hasTappedLandForManaThisTurn);

        OF_GAME.put("cast", g -> g.getStack().getSpellsCastThisTurn());
        OF_GAME.put("left play", Game::getLeftBattlefieldThisTurn);
        OF_GAME.put("left graveyards", Game::getLeftGraveyardThisTurn);
        OF_GAME.put("monarch", Game::getMonarch);
        OF_GAME.put("initiative", Game::getHasInitiative);
        OF_GAME.put("day", Game::getDayTime);
        OF_GAME.put("combats", g -> Math.min(2, g.getPhaseHandler().getNumCombat())); // cards ask for the first
        OF_GAME.put("ends", g -> Math.min(2, g.getPhaseHandler().getNumEndOfTurn()));
    }

    /** What there is to say of it, by its table: nothing where the answer is no, none or nothing. */
    private static <T> String about(T it, Map<String, Function<T, Object>> table) {
        StringBuilder s = new StringBuilder();
        table.forEach((what, of) -> {
            Object value = of.apply(it);
            String said = say(value);
            if (!said.isEmpty() && (!said.equals("false") || it instanceof Game) && !said.equals("0")) {
                s.append(' ').append(what).append(' ').append(said).append('~');
            }
        });
        return s.toString();
    }

    private static String say(Object value) {
        if (value instanceof Card c) {
            return c.getController() + name(c);
        }
        if (value instanceof Map<?, ?> m) {
            return say(m.entrySet().stream().map(e -> say(e.getKey()) + "=" + say(e.getValue())).toList());
        }
        if (value instanceof Iterable<?> several) {
            List<String> all = new ArrayList<>();
            several.forEach(o -> all.add(say(o)));
            Collections.sort(all);
            return all.isEmpty() ? "" : all.toString();
        }
        return value == null ? "" : plain(String.valueOf(value));
    }

    static String of(Game game) {
        StringBuilder all = new StringBuilder(2048);
        PhaseHandler ph = game.getPhaseHandler();
        all.append(ph.getPhase()).append('|').append(ph.getPlayerTurn()).append('|').append(ph.getPriorityPlayer()).append('|')
                .append(passesLast(ph)).append('|');
        all.append(about(game, OF_GAME)).append(toCome(game));
        boolean first = firstTargets(game);
        Map<Card, List<String>> pointedAt = pointedAt(game);
        for (Player p : game.getRegisteredPlayers()) {
            all.append("\n").append(p.getName()).append(p.hasLost()).append(p.getLife()).append(p.getCounters()).append('m');
            for (byte color : new byte[] {1, 2, 4, 8, 16, 32}) {
                all.append(p.getManaPool().getAmountOfColor(color)).append(',');
            }
            all.append('t').append(ph.getExtraTurnForPlayer(p)).append(about(p, OF_PLAYER));
            for (Map.Entry<Card, Integer> e : p.getCommanderDamage()) {
                all.append(e.getKey().getName()).append(e.getValue());
            }
            for (ZoneType z : new ZoneType[] {ZoneType.Hand, ZoneType.Graveyard, ZoneType.Exile, ZoneType.Command}) {
                List<String> names = new ArrayList<>();
                for (Card c : p.getCardsIn(z)) {
                    names.add(name(c) + (c.isImmutable() ? c.getOracleText() + remembered(c) : "") + counters(c) + (c.isFaceDown() ? "?" : "") + given(c) + about(c, OF_CARD));
                }
                Collections.sort(names);
                all.append(z).append(names);
            }
            all.append("library");
            p.getCardsIn(ZoneType.Library).forEach(c -> all.append(c.getName()).append(';'));
            List<String> board = new ArrayList<>();
            for (Card c : p.getCardsIn(ZoneType.Battlefield)) {
                board.add(permanent(c) + (first && c.hasBecomeTargetThisTurn() ? "^" : "") + pointedAt.getOrDefault(c, List.of()));
            }
            Collections.sort(board);
            all.append(board);
        }
        for (SpellAbilityStackInstance si : game.getStack()) {
            Card from = si.getSourceCard(); // in play it matters which: of two lands alike, the one about to be a creature
            all.append("\n^").append(from == null ? "" : from.isInPlay() ? from.getController() + permanent(from) : from.getName()).append(si.getActivatingPlayer())
                    .append(plain(si.getStackDescription()));
            for (SpellAbility sa = si.getSpellAbility(); sa != null; sa = sa.getSubAbility()) {
                SpellAbility part = sa;
                all.append(sa.getXManaCostPaid()).append(paid(sa)).append(setOff(sa));
                if (sa.usesTargeting()) {
                    sa.getTargets().forEach(t -> all.append(t instanceof Card c ? c.getController() + permanent(c) : onStack(game, t))
                            .append(part.isDividedAsYouChoose() ? "=" + part.getDividedValue(t) : ""));
                }
            }
        }
        Combat combat = ph.getCombat();
        if (combat != null) {
            List<String> fights = new ArrayList<>();
            for (Card a : combat.getAttackers()) {
                List<String> by = new ArrayList<>();
                combat.getBlockers(a).forEach(b -> by.add(permanent(b) + pointedAt.get(b)));
                Collections.sort(by);
                fights.add(permanent(a) + pointedAt.get(a) + ">" + plain(String.valueOf(combat.getDefenderByAttacker(a))) + combat.isBlocked(a) + by);
            }
            Collections.sort(fights);
            all.append("\n!").append(fights);
        }
        return whole ? all.toString() : java.util.UUID.nameUUIDFromBytes(all.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8)).toString();
    }

    /** What on the stack and in combat refers to a card: that tells apart two that are alike. Whether a second Ghostly Flicker had the
     *  Swamp of the first for a target or the other Swamp was the same position until 2026-12-25, and what came of it was not. */
    private static Map<Card, List<String>> pointedAt(Game game) {
        Map<Card, List<String>> all = new HashMap<>();
        BiConsumer<Object, String> mark = (what, how) -> {
            if (what instanceof Card c) {
                all.computeIfAbsent(c, k -> new ArrayList<>()).add(game.getCardState(c).equalsWithGameTimestamp(c) ? how : how + " gone"); // it has left and come back
            }
        };
        int place = 0;
        for (SpellAbilityStackInstance si : game.getStack()) {
            String at = "^" + place++;
            mark.accept(si.getSourceCard(), at + "of");
            for (SpellAbility sa = si.getSpellAbility(); sa != null; sa = sa.getSubAbility()) {
                if (sa.usesTargeting()) {
                    sa.getTargets().forEach(t -> mark.accept(t, at));
                }
                sa.getTriggeringObjects().forEach((k, o) -> mark.accept(o, at + k));
            }
        }
        Combat combat = game.getCombat();
        if (combat != null) {
            for (Card a : combat.getAttackers()) {
                mark.accept(a, "!" + plain(String.valueOf(combat.getDefenderByAttacker(a))) + combat.getBlockers(a).size());
                combat.getBlockers(a).forEach(b -> mark.accept(b, "!" + name(a)));
            }
        }
        all.values().forEach(Collections::sort);
        return all;
    }

    private static final java.lang.reflect.Field FIRST = hidden(PhaseHandler.class, "pFirstPriority");
    private static final java.lang.reflect.Field PHASES = hidden(PhaseHandler.class, "extraPhases");
    private static final java.lang.reflect.Field DELAYED = hidden(forge.game.trigger.TriggerHandler.class, "delayedTriggers");

    private static java.lang.reflect.Field hidden(Class<?> of, String name) {
        try {
            java.lang.reflect.Field f = of.getDeclaredField(name);
            f.setAccessible(true);
            return f;
        } catch (NoSuchFieldException e) {
            throw new IllegalStateException(e);
        }
    }

    /** What is still to happen that no card on the table shows: more combats this turn, and what waits for a later step. Two
     *  ways to one board, one with a combat to come and one without, were taken for the same position (2026-12-23). */
    private static String toCome(Game game) {
        List<String> all = new ArrayList<>();
        try {
            for (Map.Entry<?, ?> e : ((Map<?, ?>) PHASES.get(game.getPhaseHandler())).entrySet()) {
                for (Object extra : (List<?>) e.getValue()) {
                    all.add("after " + e.getKey() + " " + ((forge.game.phase.ExtraPhase) extra).getPhase() + waiting(((forge.game.phase.ExtraPhase) extra).getDelayedTriggers()));
                }
            }
            all.add(waiting((List<?>) DELAYED.get(game.getTriggerHandler())));
        } catch (IllegalAccessException e) {
            throw new IllegalStateException(e);
        }
        Collections.sort(all);
        return all.toString();
    }

    private static String waiting(List<?> triggers) {
        List<String> all = new ArrayList<>();
        for (Object o : triggers) {
            forge.game.trigger.Trigger t = (forge.game.trigger.Trigger) o;
            List<String> about = new ArrayList<>();
            t.getTriggerRemembered().forEach(r -> about.add(r instanceof Card c ? c.getController() + c.getName() : plain(String.valueOf(r))));
            Collections.sort(about);
            all.add(t.getHostCard().getName() + t.getMode() + t.getParam("Phase") + about);
        }
        Collections.sort(all);
        return all.toString();
    }

    /** The player whose turn to pass ends the round of passing: with the same stack and the same player asked, a pass can
     *  resolve the top of it or only hand priority on. */
    private static Object passesLast(PhaseHandler ph) {
        try {
            return FIRST.get(ph);
        } catch (IllegalAccessException e) {
            throw new IllegalStateException(e);
        }
    }

    /** Whether anything on the table asks if a creature has been a target before this turn, as Kira does. A key that always said so
     *  would keep apart what a countered spell had been aimed at. */
    private static boolean firstTargets(Game game) {
        for (Card c : game.getCardsIn(ZoneType.Battlefield)) {
            for (Trigger t : c.getTriggers()) {
                if (t.getMode() == TriggerType.BecomesTarget && t.hasParam("FirstTime")) {
                    return true;
                }
            }
        }
        return false;
    }

    /** What a card has that is not its own, as from Feign Death or Snapcaster Mage: a position did not say which card had it (2026-12-24). */
    private static String given(Card c) {
        List<String> all = new ArrayList<>();
        for (KeywordInterface k : c.getKeywords()) {
            if (!k.isIntrinsic()) {
                all.add(k.getOriginal());
            }
        }
        for (Iterable<? extends CardTraitBase> traits : List.of(c.getTriggers(), c.getStaticAbilities(), c.getReplacementEffects(), c.getSpellAbilities())) {
            traits.forEach(t -> {
                if (!t.isIntrinsic() && !(t instanceof SpellAbility sa && sa.isLandAbility())) {
                    all.add(plain(String.valueOf(t)));
                }
            });
        }
        if (!c.getCloneStates().isEmpty()) { // "except it has this ability" is a copy's own: until 2026-12-25 it was the creature it copied
            StateSerializer.gained(c).forEach(t -> all.add(plain(t)));
        }
        Collections.sort(all);
        return all.isEmpty() ? "" : all.toString();
    }

    /** What was paid for it beside mana: Birthing Pod looks at the creature that was sacrificed, Fling at its power. Until
     *  2026-12-24 this, how damage is divided and what set a trigger off were left out, and a search went on in the wrong game. */
    private static String paid(SpellAbility sa) {
        List<String> all = new ArrayList<>();
        sa.getOptionalCosts().forEach(o -> all.add(String.valueOf(o)));
        if (sa.isSpell()) {
            all.add(spent(sa));
        }
        if (sa.getPaidHash() != null) {
            sa.getPaidHash().cellSet().forEach(e -> e.getValue().forEach(c -> all.add(e.getRowKey() + permanent(c))));
        }
        Collections.sort(all);
        return all.isEmpty() ? "" : all.toString();
    }

    /** The mana that paid for it, by its colors, if any card in the game asks: Springmantle Cleric does, and what becomes a copy of it. */
    private static String spent(SpellAbility sa) {
        Game game = sa.getHostCard().getGame();
        if (game != lookedAt) {
            lookedAt = game;
            asksWhatWasSpent = game.getCardsInGame().stream().anyMatch(c -> c.getOracleText().contains("spent"));
        }
        return !asksWhatWasSpent ? "" : say(sa.getPayingMana().stream().map(m -> m.getColor()).toList());
    }

    /** What set a trigger off, as far as it is a card, a player or a number. */
    static String setOff(SpellAbility sa) {
        List<String> all = new ArrayList<>();
        sa.getTriggeringObjects().forEach((k, o) -> {
            if (o instanceof Card c) {
                all.add(k + permanent(c, false));
            } else if (o instanceof Player || o instanceof Number || o instanceof String) {
                all.add(k + plain(String.valueOf(o)));
            }
        });
        Collections.sort(all);
        return all.isEmpty() ? "" : all.toString();
    }

    /** What an effect or a permanent has been told to remember: what it acts on later. */
    private static String remembered(Card c) {
        return say(c.getRemembered());
    }

    /** A card's name, also face down: until 2026-12-24 any two face-down creatures were the same one. An effect may be called by
     *  its ability's number ("Static Effect #44783", of Arbiter of the Ideal), which is another in every game; whose it is, is not. */
    private static String name(Card c) {
        if (c.isImmutable()) {
            return c.getName().replaceAll("#\\d+", "") + (c.getEffectSource() == null ? "" : " of " + c.getEffectSource().getName());
        }
        return c.isFaceDown() ? "?" + c.getName(c.getState(forge.card.CardStateName.Original)) : c.getName();
    }

    static String permanent(Card c) {
        return permanent(c, true);
    }

    /** `now`: whether it is tapped or has just come, which is nothing to a trigger that it set off, and often is over by then. */
    private static String permanent(Card c, boolean now) {
        StringBuilder s = new StringBuilder(name(c));
        s.append(c.isToken() ? "#" : "").append(remembered(c)).append(about(c, OF_CARD)).append(about(c, OF_PERMANENT));
        s.append(now && c.isTapped() ? "T" : "").append(now && c.isSick() ? "S" : "").append(c.getOwner());
        if (c.isCreature()) {
            s.append(c.getNetPower()).append('/').append(c.getNetToughness()).append('d').append(c.getDamage());
        }
        s.append(counters(c)).append(c.getType());
        List<String> words = new ArrayList<>();
        for (KeywordInterface k : c.getKeywords()) {
            words.add(k.getOriginal());
        }
        c.getHiddenExtrinsicKeywords().forEach(words::add); // "can't block this turn": until 2026-12-23 whichever creature it was said of
        Collections.sort(words);
        s.append(words).append(given(c)).append(c.getColor());
        if (c.getEntityAttachedTo() != null) {
            s.append("on").append(c.getEntityAttachedTo() instanceof Card on ? on.getController() : "").append(c.getEntityAttachedTo().getName());
        }
        for (SpellAbility sa : c.getSpellAbilities()) {
            if (sa.getActivationsThisGame() > 0 && counted(sa)) {
                s.append('a').append(sa.getActivationsThisTurn()).append('/').append(sa.getActivationsThisGame());
            }
        }
        for (Trigger t : c.getTriggers()) { // once a turn, once a game
            if ((t.hasParam("ActivationLimit") || t.hasParam("GameActivationLimit") || t.hasParam("ResolvedLimit")) && t.getOverridingAbility() != null) {
                s.append('t').append(t.getActivationsThisTurn()).append(t.getActivationsThisGame()).append(c.getAbilityResolvedThisTurn(t.getOverridingAbility()));
            }
        }
        return s.toString();
    }

    /** Whether it matters how often it has been activated: once a turn, once a game, a loyalty ability, or Dragon Whelp's. Of any
     *  other it says nothing: until 2026-12-25 moving Lightning Greaves there and back came to a new position every time. */
    private static boolean counted(SpellAbility ability) {
        for (SpellAbility sa = ability; sa != null; sa = sa.getSubAbility()) {
            boolean limited = sa.getRestrictions() != null && (sa.getRestrictions().getLimitToCheck() != null || sa.getRestrictions().getGameLimitToCheck() != null);
            if (limited || sa.isPwAbility() || sa.isBoast() || sa.isExhaust() || sa.isPowerUp() || sa.getConditions() != null && sa.getConditions().getLimitToCheck() != null) {
                return true;
            }
        }
        return false;
    }

    private static String counters(Card c) {
        StringBuilder s = new StringBuilder();
        for (Multiset.Entry<CounterType> e : c.getCounters().entrySet()) {
            s.append(e.getElement().getName()).append(e.getCount());
        }
        return s.toString();
    }

    /** A spell that is aimed at, by its place: both players may have a Lightning Bolt on the stack. */
    private static String onStack(Game game, Object target) {
        int place = 0;
        for (SpellAbilityStackInstance si : game.getStack()) {
            if (si.getSpellAbility() == target) {
                return "^" + place;
            }
            place++;
        }
        return plain(String.valueOf(target));
    }

    private static final Pattern CARD_ID = Pattern.compile("\\(\\d+\\)");

    /** Without card ids, which differ between two ways to the same position. Asked of every text on the board at every question:
     *  most have no parenthesis, and are looked through once for one. */
    private static String plain(String text) {
        return text == null ? "" : text.indexOf('(') < 0 ? text : CARD_ID.matcher(text).replaceAll("");
    }
}
