package fcsim.forge;

import forge.ai.ComputerUtil;
import forge.ai.ComputerUtilCost;
import forge.ai.ComputerUtilMana;
import forge.ai.PlayerControllerAi;
import forge.card.mana.ManaCost;
import forge.card.mana.ManaCostShard;
import forge.game.GameActionUtil;
import forge.game.ability.AbilityUtils;
import forge.game.ability.ApiType;
import forge.game.ability.effects.CharmEffect;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.card.CardLists;
import forge.game.cost.Cost;
import forge.game.keyword.KeywordInterface;
import forge.game.player.Player;
import forge.game.spellability.OptionalCostValue;
import forge.game.spellability.SpellAbility;
import org.apache.commons.lang3.Range;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;
import static fcsim.forge.StateSerializer.clip;

/** Casts what the pilot chose, and asks what is decided on the way: X, optional costs, and what pays beside mana. */
final class Casting {
    private final Questions ask;
    private final Player player;
    private final Underway underway;
    private final XCosts xs;
    private final Aiming aiming;
    private final PlayerControllerAi forge;

    Casting(Questions ask, XCosts xs, Aiming aiming, PlayerControllerAi forge) {
        this.ask = ask;
        this.player = ask.player;
        this.underway = ask.underway;
        this.xs = xs;
        this.aiming = aiming;
        this.forge = forge;
    }

    /**
     * Casts or activates the play the pilot chose, in the rules' order: Forge chooses the modes as it casts (the pilot
     * answers), then the pilot chooses each part's targets, then the costs are paid (CR 601.2b-h). Until 2026-12-16 the
     * targets were chosen before the cast, and the modes of a modal spell, made afresh as it was cast, had none: Flame of
     * Anor and Mystic Confluence failed to target after the pilot had chosen their modes and paid for them.
     */
    void play(SpellAbility sa) {
        underway.casting = sa.getHostCard();
        underway.givenUp = null;
        try {
            underway.undone = !forge.playWithRollback(sa, aiming::aimAll);
            if (underway.undone) {
                ask.puzzle.undone = true;
                // it is not offered again where nothing has changed; until 2026-12-25 the pilot was not told why it was gone
                underway.tell(sourceName(sa) + " could not be " + (sa.isSpell() ? "cast" : "activated") + ", and that was taken back.");
            }
        } finally {
            underway.casting = null;
            underway.givenUp = null;
        }
    }

    // ---- A spell cast by an effect -----------------------------------------------------------------------------------

    /**
     * A spell cast by an effect, with the optional costs the pilot pays: it is asked when there are any. Until
     * 2026-12-16 a spell cast this way never paid them.
     */
    SpellAbility withOptionalCosts(SpellAbility sa) {
        sa.setActivatingPlayer(player);
        List<OptionalCostValue> costs = GameActionUtil.getOptionalCostValues(sa);
        if (costs.isEmpty()) {
            return sa;
        }
        List<OptionalCostValue> paid = ask.some("choose_modes", sourceName(sa), "Choose the optional costs to pay, if any", spellText(sa),
                costs, cost -> "Pay " + cost, 0, costs.size());
        if (paid == null || paid.isEmpty()) {
            return sa;
        }
        SpellAbility with = GameActionUtil.addOptionalCosts(sa, paid);
        with.setActivatingPlayer(player);
        return with;
    }

    /** Whether it was cast. Note: do NOT call sa.canPlay() here — during PlayEffect resolution nobody has priority, so Forge
     *  already validated legality before calling playSaFromPlayEffect. */
    boolean playFromEffect(SpellAbility sa) {
        Aiming.reset(sa);
        String name = sa.getHostCard().getName();
        // Modal (Charm) spells (e.g. Savage Beating, Will of the Jeskai, Flame of Anor) MUST choose modes
        // before ComputerUtil.playStack(), otherwise they resolve with zero chosen modes as a no-op!
        for (SpellAbility part = sa; part != null; part = part.getSubAbility()) {
            if (part.getApi() == ApiType.Charm && !CharmEffect.makeChoices(part)) {
                ask.seat.dropped("no modes chosen: " + name);
                return false;
            }
        }
        announce(sa);
        if (!aiming.aimAll(sa)) {
            ask.seat.dropped("no legal targets: " + name);
            return false;
        }
        if (!ComputerUtilCost.canPayCost(sa, player, false)) {
            ask.seat.dropped("cost unpayable: " + name + Prices.unpayable(sa, player));
            return false;
        }
        underway.casting = sa.getHostCard();
        underway.givenUp = null;
        try {
            boolean cast = ComputerUtil.playStack(sa, player, ask.game);
            if (!cast) {
                System.err.println("[fcsim-bridge] playSaFromPlayEffect: playStack=false for " + sa.getHostCard() + " targets=" + sa.getTargets()
                        + " restrictions=" + sa.checkRestrictions(player));
            }
            return cast;
        } finally {
            underway.casting = null;
            underway.givenUp = null;
        }
    }

    // ---- Announced as it is cast -------------------------------------------------------------------------------------

    /** Readies a play for the pilot's choices. What Forge's AI left on it while it looked at it (targets, X) is none of them; the
     *  targets are chosen as it is cast ({@link #play}), after its modes. */
    void begin(SpellAbility sa) {
        Aiming.reset(sa);
        sa.setXManaCostPaid(null);
        announce(sa);
    }

    /**
     * What a play announces as it is cast (CR 601.2b): the variables its script names ("Announce"), then X. Forge's AI
     * leaves its own numbers on a play while it looks at it, and the pilot's play carried them for every variable but X.
     */
    void announce(SpellAbility sa) {
        if (ask.off() || sa.isCopied()) {
            return;
        }
        if (sa.hasParam("Announce")) {
            ask.guarded("announce", () -> {
                for (String name : sa.getParam("Announce").split(",")) {
                    announce(sa, name.trim());
                }
                return null;
            });
        }
        if (sa.getPayCosts() != null && XCosts.isChosen(sa) && sa.getXManaCostPaid() == null) {
            ask.guarded("chooseXValueIfNeeded", () -> {
                announceX(sa);
                return null;
            });
        }
    }

    private void announce(SpellAbility sa, String name) {
        if (name.isEmpty() || "X".equalsIgnoreCase(name)) {
            return; // X: as for any X, from the mana there is
        }
        Range<Integer> bounds = AbilityUtils.getAnnouncementBounds(sa, name);
        int min = bounds.getMinimum();
        int max = bounds.getMaximum() == Integer.MAX_VALUE ? min + 20 : bounds.getMaximum();
        Integer v = max <= min ? Integer.valueOf(min) : ask.numberIn(sourceName(sa), "Choose " + name, spellText(sa), min, max);
        if (v != null) {
            sa.setSVar(name, v.toString());
            sa.getHostCard().setSVar(name, v.toString());
        }
    }

    private void announceX(SpellAbility sa) {
        sa.setActivatingPlayer(player);
        List<Integer> values = xs.values(sa);
        if (values.isEmpty()) {
            return;
        }
        Integer x = values.size() == 1 ? null : ask.numberOf(sourceName(sa), "Choose X", spellText(sa), values);
        sa.setXManaCostPaid(x != null ? x : values.get(values.size() - 1));
    }

    /**
     * How many times to pay a cost a keyword may repeat (multikicker, replicate, escalate...), asked as the spell is cast.
     * Null: Forge's AI says.
     */
    Integer timesToPay(SpellAbility sa, Cost cost, KeywordInterface keyword, String prompt, int max) {
        if (max <= 0) {
            return null;
        }
        // Forge passes no real limit (Integer.MAX_VALUE). Until 2026-12-25 the limit was all the mana there is, the spell's own
        // cost not counted, and a squad too large took the cast back
        Cost total = sa.getPayCosts().copy();
        int most = 0;
        while (most < Math.min(max, 99) && ComputerUtilCost.canPayCost(total.add(cost), sa, player, false)) {
            most++;
        }
        String what = keyword != null ? keyword.getOriginal().split(":")[0] : "the cost";
        return most == 0 ? Integer.valueOf(0) : ask.numberIn(sourceName(sa), "How many times to pay " + what + " (" + cost.toSimpleString() + " each)",
                prompt != null ? clip(prompt, 260) : spellText(sa), 0, most);
    }

    // ---- What is given for it beside mana ----------------------------------------------------------------------------

    /** What is spliced onto a spell: Forge's AI added all that it liked of what could be paid for, unasked, until 2026-12-24.
     *  Null: Forge's AI says. */
    List<Card> splice(SpellAbility sa, List<Card> cards) {
        if (underway.casting == null) {
            return null;
        }
        List<Card> payable = new ArrayList<>();
        for (Card c : cards) {
            SpellAbility with = sa.copy();
            AbilityUtils.addSpliceEffect(with, c);
            with.setActivatingPlayer(player);
            if (ComputerUtilCost.canPayCost(with, player, false)) {
                payable.add(c);
            }
        }
        List<Card> chosen = payable.isEmpty() ? null : ask.cards(sa.getHostCard().getName(), "Splice: reveal any number of these cards, pay their splice costs too and "
                + "add their effects to the spell; they stay in your hand", null, payable, 0, payable.size(), false);
        return chosen == null ? List.of() : chosen;
    }

    /** Delve: which cards of the graveyard pay for generic mana, and how many (the rest is paid with mana). `ai`: what Forge's
     *  AI would exile. */
    CardCollectionView delve(int generic, CardCollection grave, CardCollectionView ai) {
        if (underway.casting == null || grave == null || grave.isEmpty() || generic <= 0) {
            return ai;
        }
        int most = Math.min(grave.size(), generic);
        List<Card> chosen = ask.asked("chooseCardsToDelve", () ->
                ask.cards(underway.casting.getName(), "Delve: exile up to " + most + " card(s) from your graveyard, each "
                        + "paying {1}", "The generic mana you do not delve is paid with mana; Forge's AI would exile " + ai.size() + ".",
                        grave, 0, most, false));
        return chosen != null ? new CardCollection(chosen) : ai;
    }

    /**
     * What an emerge spell or an offering takes. Forge asks each time it works out what such a spell costs, so until
     * 2026-12-25 a pilot with one in hand was asked for a sacrifice at every turn, and several times as it was cast.
     */
    Card giveUp(SpellAbility sa, CardCollectionView valid) {
        if (underway.givenUp != null && valid.contains(underway.givenUp)) {
            return underway.givenUp;
        }
        Card dearest = valid.stream().max(Comparator.comparingInt(Card::getCMC)).get();
        if (underway.casting == null) {
            return dearest;
        }
        List<Card> payable = new ArrayList<>();
        for (Card c : valid) {
            underway.givenUp = c;
            if (ComputerUtilCost.canPayCost(sa, player, false)) {
                payable.add(c);
            }
        }
        List<Card> chosen = payable.size() < 2 ? payable : ask.guarded("choosePermanentsToSacrifice", () ->
                ask.cards(sa, "Sacrifice this to cast the spell, which then costs less by what it cost", payable, 1, 1));
        underway.givenUp = chosen == null || chosen.isEmpty() ? dearest : chosen.get(0);
        return underway.givenUp;
    }

    /**
     * Convoke, improvise, waterbend: which creatures or artifacts are tapped to pay, and how many. Forge's AI chose them until
     * 2026-12-24, after the lands, and kept its likely blockers out, so that a spell they could pay for was not offered.
     * Null: Forge's AI chooses.
     */
    Map<Card, ManaCostShard> tapFor(ManaCost cost, CardCollectionView untapped, boolean artifacts, boolean creatures, Integer most) {
        if (ask.off()) {
            return null;
        }
        boolean colors = creatures && !artifacts;
        int limit = most != null ? most : Integer.MAX_VALUE;
        if (underway.casting == null) { // could it be paid for? With everything that does not make mana anyway
            return whatEachPays(cost, CardLists.filter(untapped, c -> c.getManaAbilities().stream().noneMatch(SpellAbility::canPlay)), colors, limit);
        }
        int max = Math.min(limit, whatEachPays(cost, untapped, colors, limit).size());
        if (max == 0) {
            return new HashMap<>();
        }
        List<Card> chosen = ask.guarded("chooseCardsForConvokeOrImprovise", () -> {
            String how = colors ? "Convoke: tap up to " + max + " of your creatures, each paying {1} or one mana of its color"
                    : (creatures ? "Tap up to " + max + " of your artifacts and creatures" : "Improvise: tap up to " + max + " of your artifacts") + ", each paying {1}";
            return ask.cards(underway.casting.getName(), how, "The cost is " + cost + ". What you do not pay this way is paid with mana, of which you "
                    + "can make about " + ComputerUtilMana.getAvailableManaEstimate(player, true) + "; if that is too little, the spell is not cast.",
                    untapped, 0, max, false);
        });
        return chosen == null ? null : whatEachPays(cost, chosen, colors, limit);
    }

    /** Colored mana first, as many of them as can, and {1} with the others. */
    private static Map<Card, ManaCostShard> whatEachPays(ManaCost cost, Iterable<Card> cards, boolean colors, int most) {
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
            if (paying < most && findsShard(c, colored, payer, new HashSet<>())) {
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
    private static boolean findsShard(Card c, List<ManaCostShard> colored, Card[] payer, Set<Integer> tried) {
        for (int i = 0; i < payer.length; i++) {
            if ((c.getColor().getColor() & colored.get(i).getColorMask()) != 0 && tried.add(i)
                    && (payer[i] == null || findsShard(payer[i], colored, payer, tried))) {
                payer[i] = c;
                return true;
            }
        }
        return false;
    }
}
