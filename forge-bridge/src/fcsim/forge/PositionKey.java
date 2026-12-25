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
import java.util.List;
import java.util.Map;

/**
 * A key of a whole position, hidden cards included, for a search that comes to the same position by several ways: equal
 * for equal positions, whatever the order things came about in and whatever ids the cards have. It leaves out what the
 * board does not show, such as a delayed trigger, so what a search concludes from it is played out before it is believed.
 */
final class PositionKey {
    private PositionKey() {}

    static String of(Game game) {
        StringBuilder all = new StringBuilder(2048);
        PhaseHandler ph = game.getPhaseHandler();
        all.append(ph.getPhase()).append('|').append(ph.getPlayerTurn()).append('|').append(ph.getPriorityPlayer()).append('|')
                .append(passesLast(ph)).append('|');
        List<String> cast = new ArrayList<>();
        game.getStack().getSpellsCastThisTurn().forEach(c -> cast.add(c.getName()));
        Collections.sort(cast);
        List<String> left = new ArrayList<>();
        game.getLeftBattlefieldThisTurn().forEach(c -> left.add(c.getName()));
        Collections.sort(left);
        all.append(cast).append(left).append(toCome(game));
        boolean first = firstTargets(game);
        for (Player p : game.getRegisteredPlayers()) {
            all.append("\n").append(p.getName()).append(p.hasLost()).append(p.getLife()).append(p.getCounters())
                    .append(p.getLandsPlayedThisTurn()).append('m');
            for (byte color : new byte[] {1, 2, 4, 8, 16, 32}) {
                all.append(p.getManaPool().getAmountOfColor(color)).append(',');
            }
            all.append(p.getLifeGainedThisTurn()).append(',').append(p.getLifeLostThisTurn()).append(',').append(p.getSacrificedThisTurn().size())
                    .append(',').append(p.getDiscardedThisTurn().size()).append(',');
            all.append(p.getNumDrawnThisTurn()).append('t').append(ph.getExtraTurnForPlayer(p));
            all.append(turn(p));
            for (Map.Entry<Card, Integer> e : p.getCommanderDamage()) {
                all.append(e.getKey().getName()).append(e.getValue());
            }
            for (ZoneType z : new ZoneType[] {ZoneType.Hand, ZoneType.Graveyard, ZoneType.Exile, ZoneType.Command}) {
                List<String> names = new ArrayList<>();
                for (Card c : p.getCardsIn(z)) {
                    names.add(name(c) + (c.isImmutable() ? c.getOracleText() + remembered(c) : "") + counters(c) + (c.isFaceDown() ? "?" : "") + given(c));
                }
                Collections.sort(names);
                all.append(z).append(names);
            }
            all.append("library");
            p.getCardsIn(ZoneType.Library).forEach(c -> all.append(c.getName()).append(';'));
            List<String> board = new ArrayList<>();
            for (Card c : p.getCardsIn(ZoneType.Battlefield)) {
                board.add(permanent(c) + (first && c.hasBecomeTargetThisTurn() ? "^" : ""));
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
                combat.getBlockers(a).forEach(b -> by.add(permanent(b)));
                Collections.sort(by);
                fights.add(permanent(a) + ">" + plain(String.valueOf(combat.getDefenderByAttacker(a))) + combat.isBlocked(a) + by);
            }
            Collections.sort(fights);
            all.append("\n!").append(fights);
        }
        return java.util.UUID.nameUUIDFromBytes(all.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8)).toString();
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

    /** What a player has done this turn that cards ask about and the table need not show. */
    private static String turn(Player p) {
        List<String> attacked = new ArrayList<>();
        p.getCreaturesAttackedThisTurn().forEach(c -> attacked.add(c.getName()));
        Collections.sort(attacked);
        int[] counts = {p.getLifeGainedTimesThisTurn(), p.getNumTokenCreatedThisTurn(), p.getScryThisTurn(), p.getSurveilThisTurn(), p.getInvestigateNumThisTurn(),
                p.getNumExploredThisTurn(), p.getNumForetoldThisTurn(), p.getVenturedThisTurn(), p.getCommittedCrimeThisTurn(), p.getExpentThisTurn(),
                p.getNumFlipsThisTurn(), p.getNumRollsThisTurn(), p.hasBeenDealtCombatDamageSinceLastTurn() ? 1 : 0};
        return attacked + java.util.Arrays.toString(counts);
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
        Collections.sort(all);
        return all.isEmpty() ? "" : all.toString();
    }

    /** What was paid for it beside mana: Birthing Pod looks at the creature that was sacrificed, Fling at its power. Until
     *  2026-12-24 this, how damage is divided and what set a trigger off were left out, and a search went on in the wrong game. */
    private static String paid(SpellAbility sa) {
        List<String> all = new ArrayList<>();
        sa.getOptionalCosts().forEach(o -> all.add(String.valueOf(o)));
        if (sa.getPaidHash() != null) {
            sa.getPaidHash().cellSet().forEach(e -> e.getValue().forEach(c -> all.add(e.getRowKey() + permanent(c))));
        }
        Collections.sort(all);
        return all.isEmpty() ? "" : all.toString();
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
        List<String> all = new ArrayList<>();
        for (Object o : c.getRemembered()) {
            all.add(o instanceof Card r ? r.getController() + r.getName() : plain(String.valueOf(o)));
        }
        Collections.sort(all);
        return all.isEmpty() ? "" : all.toString();
    }

    /** A card's name, also face down: until 2026-12-24 any two face-down creatures were the same one. */
    private static String name(Card c) {
        return c.isFaceDown() ? "?" + c.getName(c.getState(forge.card.CardStateName.Original)) : c.getName();
    }

    static String permanent(Card c) {
        return permanent(c, true);
    }

    /** `now`: whether it is tapped or has just come, which is nothing to a trigger that it set off, and often is over by then. */
    private static String permanent(Card c, boolean now) {
        StringBuilder s = new StringBuilder(name(c));
        s.append(c.isToken() ? "#" : "").append(remembered(c));
        for (Object chosen : new Object[] {c.getChosenMode(), c.getChosenNumber(), c.getChosenPlayer(), c.getNamedCard(), c.isMonstrous() ? "M" : "",
                c.isRingBearer() ? "R" : "", c.isGoaded() ? "G" : "", c.getShieldCount() > 0 ? "s" + c.getShieldCount() : "", c.getClassLevel() > 1 ? "l" + c.getClassLevel() : ""}) {
            if (chosen != null && !"".equals(chosen)) {
                s.append(chosen).append('~');
            }
        }
        c.getChosenCards().forEach(o -> s.append(o.getName()).append('~'));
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
        s.append(c.hasDealtDamageToOpponentThisTurn() ? "D" : "").append(c.getExertedThisTurn() > 0 ? "E" : "");
        s.append(c.getChosenType()).append(c.getChosenColors()).append(c.isPhasedOut() ? "P" : "");
        c.getImprintedCards().forEach(i -> s.append(i.getName()));
        if (c.getCastSA() != null) {
            c.getCastSA().getOptionalCosts().forEach(s::append); // kicked: its enter trigger is still to come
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

    /** Without card ids, which differ between two ways to the same position. */
    private static String plain(String text) {
        return text == null ? "" : text.replaceAll("\\(\\d+\\)", "");
    }
}
