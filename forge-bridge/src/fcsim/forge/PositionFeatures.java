package fcsim.forge;

import forge.ai.simulation.GameStateEvaluator;
import forge.game.Game;
import forge.game.card.Card;
import forge.game.card.CounterEnumType;
import forge.game.keyword.Keyword;
import forge.game.phase.PhaseHandler;
import forge.game.player.Player;
import forge.game.zone.ZoneType;

import java.util.List;
import java.util.Map;

/**
 * Generic features of every player's position, the same for every seat and every deck: life, cards, mana, board and
 * how each compares with the table. They are what the learned evaluator weighs ({@link SearchEval}), and the
 * {@link PositionRecorder} writes them at the end of every turn of a game so the weights can be fitted. Nothing here
 * names a card or a deck.
 */
final class PositionFeatures {
    private PositionFeatures() {}

    /** Per-player features, measured on the player alone. */
    static final String[] RAW = {
            "life", "life_log", "poison", "cmdr_damage_max",
            "hand", "library", "graveyard",
            "lands", "mana_sources", "mana",
            "creatures", "power", "evasive_power", "toughness", "creature_value", "noncreature_value",
            "planeswalkers", "loyalty", "artifacts", "enchantments",
            "commander_out", "commander_casts", "extra_turns",
            "is_active", "turns_to_next",
    };
    /** Features that also enter as the player's share of the living table's total. */
    static final String[] SHARED = {
            "life", "hand", "lands", "mana", "creatures", "power", "evasive_power", "creature_value", "noncreature_value",
            "loyalty",
    };
    /** Features comparing the player with its opponents. */
    static final String[] VERSUS = {"threat_to_me", "my_lethality", "power_over_table_life"};
    /**
     * Sums of the raw counts: "cards", the cards in hand and the permanents counted one by one (lands, creatures,
     * artifacts, enchantments, planeswalkers), so a card cast from the hand onto the battlefield leaves it unchanged.
     */
    static final String[] DERIVED = {"cards"};
    /** Next-turn tempo features: mana and attacking power ready next turn, castable cards in hand, and turn immediacy. */
    static final String[] TEMPO = {"mana_next", "attack_power_next", "castable_next", "turns_soon"};
    /** Held interaction features: open mana right now and instant-speed cards held in hand. */
    static final String[] INTERACTION = {"untapped_mana", "instants_in_hand"};
    private static final String[] CARD_PARTS = {"hand", "lands", "creatures", "artifacts", "enchantments", "planeswalkers"};

    /** Every feature name, in the order {@link #table} fills them. */
    static final String[] NAMES = names();

    private static String[] names() {
        String[] out = new String[RAW.length + SHARED.length + VERSUS.length + DERIVED.length + TEMPO.length + INTERACTION.length];
        int k = 0;
        for (String s : RAW) out[k++] = s;
        for (String s : SHARED) out[k++] = s + "_share";
        for (String s : VERSUS) out[k++] = s;
        for (String s : DERIVED) out[k++] = s;
        for (String s : TEMPO) out[k++] = s;
        for (String s : INTERACTION) out[k++] = s;
        return out;
    }

    private static int rawIndex(String name) {
        for (int i = 0; i < RAW.length; i++) {
            if (RAW[i].equals(name)) return i;
        }
        throw new IllegalArgumentException(name);
    }

    private static final int[] SHARED_AT = sharedAt();

    private static int[] sharedAt() {
        int[] out = new int[SHARED.length];
        for (int i = 0; i < SHARED.length; i++) out[i] = rawIndex(SHARED[i]);
        return out;
    }

    private static final int[] CARD_PARTS_AT = new int[CARD_PARTS.length];

    static {
        for (int i = 0; i < CARD_PARTS.length; i++) CARD_PARTS_AT[i] = rawIndex(CARD_PARTS[i]);
    }

    private static final int LIFE = rawIndex("life");
    private static final int MANA = rawIndex("mana");
    private static final int POWER = rawIndex("power");
    private static final int EXTRA_TURNS = rawIndex("extra_turns");
    private static final int TURNS_TO_NEXT = rawIndex("turns_to_next");

    private static final Keyword[] EVASION = {
            Keyword.FLYING, Keyword.MENACE, Keyword.TRAMPLE, Keyword.FEAR, Keyword.INTIMIDATE, Keyword.SHADOW,
            Keyword.HORSEMANSHIP, Keyword.SKULK,
    };

    /**
     * Features of every registered player, in registration order; null for a player who has left the game.
     *
     * @param active the player whose turn it is (null if none)
     */
    static double[][] table(Game game, Player active) {
        return table(game, active, null);
    }

    /**
     * Features of every registered player, in registration order; null for a player who has left the game.
     * When {@code viewer} is non-null (scoring a real game, e.g. for {@code leader()}), hand-content features
     * ({@code mana_next}, {@code castable_next}, {@code instants_in_hand}) only inspect cards visible to {@code viewer}
     * so hidden opponent hands are never peeked at.
     */
    static double[][] table(Game game, Player active, Player viewer) {
        List<Player> players = game.getRegisteredPlayers();
        int n = players.size();
        double[][] raw = new double[n][];
        GameStateEvaluator eval = new GameStateEvaluator();
        for (int i = 0; i < n; i++) {
            Player p = players.get(i);
            raw[i] = p.isInGame() ? rawOf(game, eval, p, active) : null;
        }
        // turn order distance: active player last, the others 1, 2, ... after it
        if (active != null) {
            Player next = active;
            int d = 0;
            for (int guard = 0; guard < n; guard++) {
                next = game.getNextPlayerAfter(next);
                if (next == null || next == active) break;
                d++;
                int idx = SearchEval.indexOf(game, next);
                if (idx >= 0 && raw[idx] != null) raw[idx][rawIndex("turns_to_next")] = d;
            }
            int ai = SearchEval.indexOf(game, active);
            if (ai >= 0 && raw[ai] != null) raw[ai][rawIndex("turns_to_next")] = d + 1;
        }
        double[] totals = new double[RAW.length];
        int living = 0;
        double minLife = Double.MAX_VALUE;
        double tableLife = 0;
        for (double[] r : raw) {
            if (r == null) continue;
            living++;
            for (int k = 0; k < RAW.length; k++) totals[k] += r[k];
            minLife = Math.min(minLife, r[LIFE]);
            tableLife += Math.max(r[LIFE], 0);
        }
        double[][] out = new double[n][];
        for (int i = 0; i < n; i++) {
            double[] r = raw[i];
            if (r == null) continue;
            double[] f = new double[NAMES.length];
            System.arraycopy(r, 0, f, 0, RAW.length);
            int k = RAW.length;
            for (int s : SHARED_AT) {
                f[k++] = totals[s] > 0 ? r[s] / totals[s] : (living > 0 ? 1.0 / living : 0);
            }
            // the most power any one opponent has against my life; my power against the weakest opponent's life
            double maxOppPower = 0;
            double weakestOppLife = Double.MAX_VALUE;
            for (int j = 0; j < n; j++) {
                if (j == i || raw[j] == null) continue;
                maxOppPower = Math.max(maxOppPower, raw[j][POWER]);
                weakestOppLife = Math.min(weakestOppLife, raw[j][LIFE]);
            }
            f[k++] = Math.min(5, maxOppPower / Math.max(1, r[LIFE]));
            f[k++] = weakestOppLife == Double.MAX_VALUE ? 0 : Math.min(5, r[POWER] / Math.max(1, weakestOppLife));
            f[k++] = Math.min(5, r[POWER] / Math.max(1, tableLife - Math.max(r[LIFE], 0)));
            double cards = 0;
            for (int at : CARD_PARTS_AT) cards += r[at];
            f[k++] = cards;
            fillTempoAndInteraction(players.get(i), r, f, k, viewer);
            out[i] = f;
        }
        return out;
    }

    /** Fills TEMPO (mana_next, attack_power_next, castable_next, turns_soon) and INTERACTION (untapped_mana, instants_in_hand). */
    private static void fillTempoAndInteraction(Player p, double[] r, double[] f, int offset, Player viewer) {
        int attackPowerNext = 0;
        int untappedMana = p.getManaPool().totalMana();
        for (Card c : p.getCardsIn(ZoneType.Battlefield)) {
            if (c.isPhasedOut()) continue;
            if (c.isCreature() && !c.hasKeyword(Keyword.DEFENDER)) {
                attackPowerNext += Math.max(0, c.getNetPower());
            }
            if (!c.isTapped() && !c.getManaAbilities().isEmpty()
                    && (!c.isCreature() || !c.isSick() || c.hasKeyword(Keyword.HASTE))) {
                untappedMana++;
            }
        }
        forge.game.player.PlayerView viewerView = viewer != null ? viewer.getView() : null;
        boolean hasLandInHand = false;
        int instantsInHand = 0;
        for (Card c : p.getCardsIn(ZoneType.Hand)) {
            if (viewerView != null && !c.getView().canBeShownTo(viewerView)) {
                continue;
            }
            if (c.isLand()) {
                hasLandInHand = true;
            }
            if (c.isInstant() || c.hasKeyword(Keyword.FLASH)) {
                instantsInHand++;
            }
        }
        double manaNext = r[MANA] + (hasLandInHand ? 1.0 : 0.0);
        int castableNext = 0;
        for (Card c : p.getCardsIn(ZoneType.Hand)) {
            if (viewerView != null && !c.getView().canBeShownTo(viewerView)) {
                continue;
            }
            if (!c.isLand() && c.getCMC() <= manaNext) {
                castableNext++;
            }
        }
        double extraTurns = r[EXTRA_TURNS];
        double turnsToNext = Math.max(1.0, r[TURNS_TO_NEXT]);
        double turnsSoon = (extraTurns > 0 ? 1.0 + extraTurns : 0.0) + 1.0 / turnsToNext;

        int k = offset;
        f[k++] = manaNext;
        f[k++] = attackPowerNext;
        f[k++] = castableNext;
        f[k++] = turnsSoon;
        f[k++] = untappedMana;
        f[k] = instantsInHand;
    }

    private static double[] rawOf(Game game, GameStateEvaluator eval, Player p, Player active) {
        double[] r = new double[RAW.length];
        int life = p.getLife();
        int cmdrDamage = 0;
        for (Map.Entry<Card, Integer> e : p.getCommanderDamage()) {
            cmdrDamage = Math.max(cmdrDamage, e.getValue());
        }
        int lands = 0, manaSources = 0, mana = 0, creatures = 0, power = 0, evasive = 0, toughness = 0;
        int creatureValue = 0, noncreatureValue = 0, walkers = 0, loyalty = 0, artifacts = 0, enchantments = 0, cmdrOut = 0;
        for (Card c : p.getCardsIn(ZoneType.Battlefield)) {
            if (c.isPhasedOut()) continue;
            boolean producesMana = !c.getManaAbilities().isEmpty();
            if (c.isLand()) {
                lands++;
                if (producesMana) mana++;
            } else if (producesMana) {
                manaSources++;
                mana++;
            }
            if (c.isCreature()) {
                creatures++;
                int pw = Math.max(0, c.getNetPower());
                power += pw;
                toughness += Math.max(0, c.getNetToughness());
                for (Keyword k : EVASION) {
                    if (c.hasKeyword(k)) {
                        evasive += pw;
                        break;
                    }
                }
                creatureValue += eval.evalCard(game, p, c);
            } else if (!c.isLand()) {
                noncreatureValue += eval.evalCard(game, p, c);
                if (c.isArtifact()) artifacts++;
                if (c.isEnchantment()) enchantments++;
            }
            if (c.isPlaneswalker()) {
                walkers++;
                loyalty += c.getCounters(CounterEnumType.LOYALTY);
            }
            if (c.isCommander() && p.getCommanders().contains(c)) cmdrOut++;
        }
        int casts = 0;
        for (Card c : p.getCommanders()) casts += p.getCommanderCast(c);
        PhaseHandler ph = game.getPhaseHandler();
        int k = 0;
        r[k++] = life;
        r[k++] = Math.log1p(Math.max(0, life));
        r[k++] = p.getPoisonCounters();
        r[k++] = cmdrDamage;
        r[k++] = p.getCardsIn(ZoneType.Hand).size();
        r[k++] = p.getCardsIn(ZoneType.Library).size();
        r[k++] = p.getCardsIn(ZoneType.Graveyard).size();
        r[k++] = lands;
        r[k++] = manaSources;
        r[k++] = mana;
        r[k++] = creatures;
        r[k++] = power;
        r[k++] = evasive;
        r[k++] = toughness;
        r[k++] = creatureValue;
        r[k++] = noncreatureValue;
        r[k++] = walkers;
        r[k++] = loyalty;
        r[k++] = artifacts;
        r[k++] = enchantments;
        r[k++] = cmdrOut;
        r[k++] = casts;
        r[k++] = ph.getExtraTurnForPlayer(p);
        r[k++] = active != null && active.getId() == p.getId() ? 1 : 0;
        r[k] = 0; // turns_to_next, filled in by table()
        return r;
    }
}
