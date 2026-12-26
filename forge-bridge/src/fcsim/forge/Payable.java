package fcsim.forge;

import forge.ai.ComputerUtilCost;
import forge.ai.ComputerUtilMana;
import forge.card.mana.ManaCostShard;
import forge.game.GameObject;
import forge.game.ability.ApiType;
import forge.game.ability.effects.CharmEffect;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardLists;
import forge.game.cost.CostPayment;
import forge.game.cost.CostSacrifice;
import forge.game.keyword.Keyword;
import forge.game.mana.ManaCostBeingPaid;
import forge.game.player.Player;
import forge.game.spellability.AbilitySub;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.TargetChoices;
import forge.game.staticability.StaticAbilityMode;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** What a player can pay for now, and with which targets and modes, where they set the price. */
final class Payable {
    private final Player player;
    private final PuzzleMode puzzle;
    private final Underway underway;

    Payable(Questions ask) {
        this.player = ask.player;
        this.puzzle = ask.puzzle;
        this.underway = ask.underway;
    }

    boolean now(SpellAbility sa) {
        return ComputerUtilCost.canPayCost(sa, player, false) || asItIsCast(sa);
    }

    /** Whether a play can be paid for, with some target where they set its price. */
    boolean inSomeWay(SpellAbility sa) {
        if (sa.isEmerge() || sa.isOffering()) {
            return withSomeSacrifice(sa);
        }
        if (!pricedByTarget(sa)) {
            return now(sa);
        }
        List<SpellAbility> ways = sa.getApi() != ApiType.Charm ? List.of(sa)
                : CharmEffect.makePossibleOptions(sa).stream().map(mode -> withModes(sa, List.of(mode))).toList();
        for (SpellAbility way : ways) {
            way.setActivatingPlayer(player);
            boolean aims = false;
            for (SpellAbility part = way; part != null; part = part.getSubAbility()) {
                if (part.usesTargeting()) {
                    aims |= Targets.needed(part) > 0;
                    if (!withTarget(part, Targets.of(part)).isEmpty()) {
                        return true;
                    }
                }
            }
            if (!aims && now(way)) {
                return true;
            }
        }
        return false;
    }

    private boolean withSomeSacrifice(SpellAbility sa) {
        Set<String> tried = new HashSet<>();
        try {
            return player.getCardsIn(ZoneType.Battlefield).stream().filter(c -> tried.add(Alike.key(c))).anyMatch(c -> {
                underway.givenUp = c;
                return ComputerUtilCost.canPayCost(sa, player, false);
            });
        } finally {
            underway.givenUp = null;
        }
    }

    /** Whether what a play costs depends on its targets: Belt of Giant Strength equips a creature of power 10 for nothing, and to
     *  aim at Charix costs {2} more. Until 2026-12-25 the first was offered only to one who could pay the full price, and the
     *  second to one who could not, whose play was then taken back. */
    boolean pricedByTarget(SpellAbility sa) {
        if (sa.getApi() != ApiType.Charm && !Targets.hasAny(sa)) {
            return false;
        }
        if (sa.hasParam("ReduceCost") && sa.getSVar(sa.getParam("ReduceCost")).contains("Targeted")) {
            return true;
        }
        CardCollection pricing = new CardCollection(player.getGame().getCardsIn(List.of(ZoneType.Battlefield, ZoneType.Stack, ZoneType.Command)));
        pricing.add(sa.getHostCard());
        return pricing.stream().anyMatch(c -> c.getStaticAbilities().stream().anyMatch(st ->
                (st.checkMode(StaticAbilityMode.ReduceCost) || st.checkMode(StaticAbilityMode.RaiseCost))
                        && (st.hasParam("ValidTarget") || st.hasParam("UnlessValidTarget") || st.getSVar(st.getParamOrDefault("Amount", "")).contains("Targeted"))));
    }

    /** Those of the targets with one of which the play can be paid for. */
    List<GameObject> withTarget(SpellAbility part, List<GameObject> targets) {
        TargetChoices before = part.getTargets();
        List<GameObject> payable = new ArrayList<>();
        try {
            for (GameObject target : targets) {
                part.setTargets(new TargetChoices());
                part.getTargets().add(target);
                if (now(part.getRootAbility())) {
                    payable.add(target);
                }
            }
        } finally {
            part.setTargets(before);
        }
        return payable;
    }

    /** Modes to choose from, and how many at most. */
    record Modes(List<AbilitySub> modes, int most) {}

    /** Of modes that cost more mana (spree, tiered, escalate), those that can be paid for in some allowed choice. Until
     *  2026-12-25 all of them were offered, and a choice that was too dear took the whole cast back. */
    Modes modes(SpellAbility sa, List<AbilitySub> possible, int min, int num) {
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
            if (ComputerUtilCost.canPayCost(withModes(sa, chosen), player, false)) {
                some.addAll(chosen);
                most = Math.max(most, chosen.size());
            }
        }
        return new Modes(possible.stream().filter(some::contains).toList(), most);
    }

    private SpellAbility withModes(SpellAbility sa, List<AbilitySub> modes) {
        SpellAbility tried = sa.copy(player);
        tried.setSubAbility(null);
        CharmEffect.chainAbilities(tried, new ArrayList<>(modes));
        return tried;
    }

    // ---- Mana from sacrifices ----------------------------------------------------------------------------------------

    /** Whether a spell the mana at hand does not pay for can be paid for with what is sacrificed for mana as it is cast (CR
     *  601.2g): Squee for the last of Jaya's Immolating Inferno, or an artifact, to Krark-Clan Ironworks, that affinity has
     *  counted. Until 2026-12-25 one could only sacrifice before (PS_DOM6). */
    private boolean asItIsCast(SpellAbility sa) {
        int more = manaAsItIsCast(sa);
        if (more == 0) {
            return false;
        }
        ManaCostBeingPaid rest = Prices.due(sa, player);
        for (ManaCostShard shard : new ArrayList<>(rest.getUnpaidShards())) {
            if (more-- > 0 && shard != ManaCostShard.X) {
                rest.decreaseShard(shard, 1);
            }
        }
        return ComputerUtilMana.canPayManaCost(rest, sa, player, false) && CostPayment.canPayAdditionalCosts(sa.getPayCosts().copyWithNoMana(), sa, false);
    }

    /** At most this much more mana can be made in the middle of casting a spell, where it matters that it is not made before:
     *  each permanent is given up once, for the most it brings. */
    int manaAsItIsCast(SpellAbility sa) {
        if (!dependsOnTheBoard(sa)) {
            return 0;
        }
        Map<Card, Integer> worth = new HashMap<>();
        for (SpellAbility ma : sacrificesForMana()) {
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
        if (!puzzle.everyMana || !sa.isSpell()) {
            return false;
        }
        Card host = sa.getHostCard();
        return (host.isInstant() || host.isSorcery()) && host.getType().isLegendary()
                || Prices.due(sa, player).getConvertedManaCost() < sa.getPayCosts().getTotalMana().getCMC();
    }

    /** The mana abilities that sacrifice something else, which Forge's payer leaves alone, each kind once. */
    List<SpellAbility> sacrificesForMana() {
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
}
