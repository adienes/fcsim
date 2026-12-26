package fcsim.forge;

import com.google.gson.JsonObject;
import forge.ai.ComputerUtilCost;
import forge.ai.ComputerUtilMana;
import forge.game.ability.AbilityUtils;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.cost.CostTap;
import forge.game.mana.ManaCostBeingPaid;
import forge.game.player.Player;
import forge.game.spellability.OptionalCost;
import forge.game.spellability.SpellAbility;
import forge.game.trigger.WrappedAbility;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import static fcsim.forge.StateSerializer.clip;

/** How a play reads as an option: what it is, what it costs, where the card is. */
final class PlayLabels {
    private final Player player;

    PlayLabels(Player player) {
        this.player = player;
    }

    /** Plays to choose from. Abilities of permanents that share a name are told apart by what else is true of these: an animated
     * Mutavault read like the one beside it until 2026-12-24, and a search tried only the first. */
    Frame options(List<SpellAbility> plays) {
        Frame f = new Frame();
        for (SpellAbility sa : plays) {
            option(f, sa);
        }
        return f.tellApart(plays.stream().map(SpellAbility::getHostCard).toList());
    }

    JsonObject option(Frame f, SpellAbility sa) {
        Card host = sa.getHostCard();
        String name = host != null ? name(sa, host) : "ability";
        ZoneType zone = host != null && host.getZone() != null ? host.getZone().getZoneType() : null;
        String from = zone != null && zone != ZoneType.Hand && zone != ZoneType.Battlefield ? " from " + zone.name().toLowerCase() : "";
        String desc = clip(sa.getDescription(), 260);
        JsonObject o;
        if (sa.isLandAbility()) {
            o = f.option("Play " + name + from);
        } else if (sa.isSpell()) {
            o = f.option("Cast " + name + withPaid(sa) + " " + printedCost(sa) + from);
            o.addProperty("text", desc);
            addCostNow(o, sa);
        } else {
            o = f.option("Activate " + name + from + ": " + desc + (paysWithItself(sa) ? " (tapping it for the mana)" : ""));
        }
        o.addProperty("kind", sa.isLandAbility() ? "play_land" : sa.isSpell() ? "cast" : sa.isManaAbility() ? "mana" : "activate");
        o.addProperty("card_id", host != null ? host.getId() : -1);
        if (sa.isManaAbility() && sa.getPayCosts() != null && sa.getPayCosts().hasOnlySpecificCostType(CostTap.class) && !ManaAbilities.doesMore(sa)) {
            o.addProperty("by_hand", true); // a land tapped for its mana: a search leaves these to Forge's payer
        }
        return o;
    }

    private static String withPaid(SpellAbility sa) {
        List<String> paid = new ArrayList<>();
        for (OptionalCost oc : sa.getOptionalCosts()) {
            paid.add(oc.getName().isEmpty() ? oc.name() : oc.getName());
        }
        return paid.isEmpty() ? "" : " with " + String.join(" and ", paid);
    }

    private static String printedCost(SpellAbility sa) {
        String cost = sa.getPayCosts() != null ? sa.getPayCosts().toSimpleString() : "";
        return cost == null || cost.isBlank() ? "(no cost)" : cost;
    }

    /** The mana it takes now, when that is not the printed cost: commander tax, Thalia, Sapphire Medallion. Until
     *  2026-12-19 a commander's recast was offered at its printed cost (the reviewer of 1210: six paid for four). */
    private void addCostNow(JsonObject o, SpellAbility sa) {
        try {
            if (sa.getPayCosts() != null && !sa.costHasManaX()) {
                ManaCostBeingPaid due = ComputerUtilMana.calculateManaCost(sa.getPayCosts(), sa, player, true, 0, false);
                if ((due.isPaid() ? 0 : due.getConvertedManaCost()) != sa.getPayCosts().getTotalMana().getCMC()) {
                    o.addProperty("costs_now", Prices.symbols(due));
                }
            }
        } catch (Exception ignored) {
            // what it costs now is left out, not the play
        }
    }

    /** Whether an ability that does not tap its source can be paid for only by tapping it: Needle Spires, animated with its own
     *  mana, is a creature that cannot attack. */
    private boolean paysWithItself(SpellAbility sa) {
        Card host = sa.getHostCard();
        if (host == null || !host.isInPlay() || host.isTapped() || !sa.getPayCosts().hasManaCost() || sa.getPayCosts().hasTapCost() || sa.costHasManaX() || host.getManaAbilities().isEmpty()) {
            return false;
        }
        ManaCostBeingPaid due = ComputerUtilMana.calculateManaCost(sa.getPayCosts(), sa, player, true, 0, false);
        return ComputerUtilMana.getManaSourcesToPayCost(due, sa, player, false).contains(host);
    }

    /**
     * What a play is called: the card's name, or for an adventure, a split card's half or a modal double-faced card's back
     * face, that part's name with the card's. Until 2026-12-19 Flameshape was offered as "Cast Gandalf, Goblins' Bane
     * {1}{R}" beside the creature's "Cast Gandalf, Goblins' Bane {2}{R}".
     */
    private String name(SpellAbility sa, Card host) {
        String name = StateSerializer.knownName(host, player);
        if (host.isFaceDown() || sa.getCardState() == null) {
            return name;
        }
        String part = sa.getCardState().getName();
        return part == null || part.isEmpty() || part.equals(host.getName()) ? name : part + " (" + name + ")";
    }

    /** A card a "you may cast/play" effect offers, with what casting it costs and the effect's limit as Forge computes it. */
    void offer(Frame f, Card c, SpellAbility play, Map<String, Object> params) {
        boolean free = play != null && play.hasParam("WithoutManaCost");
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
        JsonObject o = f.option((c.isLand() ? "Play " : "Cast ") + c.getName() + how);
        o.addProperty("id", c.getId());
        o.addProperty("mana_value", c.getCMC());
        Integer limit = manaValueLimit(play, params);
        if (limit != null) {
            o.addProperty("max_mana_value", limit);
        }
        o.addProperty("free", free);
        // Forge offers only cards that meet the effect's conditions (type, zone, mana value); the bridge has checked the
        // card has the targets it needs and that nothing forbids it. A paid cast may still find no mana: said, since "legal
        // now" alone led a pilot tapped out to cast Gale's Brainstorm, which was dropped (2026-12-19 Sonnet suite).
        o.addProperty("legal_now", true);
        // What the cast costs now, increases and reductions applied, and whether it can be paid: a free cast is not free
        // under a tax (God-Pharaoh's Statue, Thalia), which applies to a spell cast without paying its mana cost (CR
        // 601.2f). Surge to Victory's two free Time Warps cost {2} each under the Statue and were refused with Gandalf
        // tapped out (pod 1209 of the 2026-12-19 Sonnet suite); offered as "free", the tax went unsaid.
        if (!c.isLand() && c.getFirstSpellAbility() != null) {
            SpellAbility spell = c.getFirstSpellAbility();
            spell.setActivatingPlayer(player);
            SpellAbility cast = free ? spell.copyWithNoManaCost(player) : spell;
            o.addProperty("costs_now", Prices.symbols(Prices.due(cast, player)));
            o.addProperty("payable_now", ComputerUtilCost.canPayCost(cast, player, false));
        }
        o.addProperty("text", clip(c.getOracleText(), 280));
    }

    /** The "you may cast/play" effect among sa and its sub-abilities (or the ability a trigger wraps). */
    static SpellAbility playEffect(SpellAbility sa) {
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
}
