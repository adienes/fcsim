package fcsim.forge;

import com.google.gson.JsonObject;
import forge.game.GameEntity;
import forge.game.GameObject;
import forge.game.card.Card;
import forge.game.cost.Cost;
import forge.game.cost.CostPart;
import forge.game.cost.CostPartMana;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;

import java.util.List;
import java.util.regex.Pattern;

import static fcsim.forge.StateSerializer.clip;

/** What players, cards, things on the stack and costs are called in the questions to one player, from engine data. */
final class Labels {
    /** The engine's trailing note on a trigger's text of what set it off: "[Card: ...]", "[Attacker: ...]". */
    private static final Pattern ENGINE_TAG = Pattern.compile("\\s*\\[[A-Z][A-Za-z ]*: .*\\]\\s*$", Pattern.DOTALL);

    private final Player viewer;

    Labels(Player viewer) {
        this.viewer = viewer;
    }

    String player(Player p) {
        return p.getName() + (p.equals(viewer) ? " (you)" : "") + ", " + p.getLife() + " life";
    }

    static String size(Card c) {
        return c.isCreature() ? " " + c.getNetPower() + "/" + c.getNetToughness() : "";
    }

    static String keywords(Card c) {
        List<String> kws = StateSerializer.keywords(c);
        return kws.isEmpty() ? "" : " [" + String.join(", ", kws.subList(0, Math.min(5, kws.size()))) + "]";
    }

    String card(Card c) {
        return StateSerializer.knownName(c, viewer);
    }

    /** A creature in combat: name, power/toughness and keywords. */
    String creature(Card c) {
        return card(c) + size(c) + keywords(c);
    }

    String batch(List<Card> batch) {
        return creature(batch.get(0)) + (batch.size() > 1 ? " x" + batch.size() + " (they all do the same)" : "");
    }

    String entity(GameEntity ge) {
        if (ge instanceof Player p) {
            return player(p);
        }
        if (ge instanceof Card c) {
            String ctrl = c.getController() != null ? (c.getController().equals(viewer) ? "yours" : c.getController().getName() + "'s") : "";
            String zone = c.getZone() != null ? c.getZone().getZoneType().name() : "";
            return card(c) + size(c) + " (" + ctrl + ", " + zone + ")";
        }
        return ge.getName();
    }

    /** Who or what an attack may be aimed at. */
    String defender(GameEntity d) {
        if (d instanceof Player p) {
            long untapped = p.getCreaturesInPlay().stream().filter(c -> !c.isTapped()).count();
            return player(p) + ", " + untapped + " untapped creature(s)";
        }
        if (d instanceof Card c) {
            String kind = c.isPlaneswalker() ? "planeswalker, " + c.getCurrentLoyalty() + " loyalty"
                    : c.isBattle() ? "battle, " + c.getCurrentDefense() + " defense" : c.getType().toString();
            return c.getName() + " (" + c.getController().getName() + "'s " + kind + ")";
        }
        return d.getName();
    }

    void entityOption(Frame f, GameEntity ge) {
        JsonObject o = f.option(entity(ge));
        o.addProperty("id", ge.getId());
        if (ge instanceof Card c) {
            o.addProperty("types", c.getType().toString());
        }
    }

    /** A card to choose: name, mana cost and types; its text when the list is short enough to read. */
    JsonObject cardOption(Frame f, Card c, boolean withText) {
        String cost = c.getManaCost() != null && !c.getManaCost().isNoCost() ? " " + c.getManaCost() : "";
        JsonObject o = f.option(card(c) + cost + " — " + c.getType());
        f.of(c);
        o.addProperty("id", c.getId());
        o.addProperty("mana_value", c.getCMC());
        if (withText) {
            o.addProperty("text", clip(c.getOracleText(), 220));
        }
        return o;
    }

    /** A target as an option: a spell or ability on the stack, a player, or a card where it is. */
    void targetOption(Frame f, GameObject target) {
        if (target instanceof SpellAbility tsa) {
            for (SpellAbilityStackInstance si : viewer.getGame().getStack()) {
                if (si.getSpellAbility() == tsa) {
                    stackOption(f, si);
                    return;
                }
            }
            f.option(tsa.getHostCard() != null ? tsa.getHostCard().getName() : "ability").addProperty("text", clip(tsa.getStackDescription(), 220));
        } else if (target instanceof GameEntity ge) {
            entityOption(f, ge);
        }
    }

    private static void stackOption(Frame f, SpellAbilityStackInstance si) {
        String ctrl = si.getActivatingPlayer() != null ? si.getActivatingPlayer().getName() + "'s " : "";
        String src = si.getSourceCard() != null ? si.getSourceCard().getName() : "ability";
        boolean copied = si.getSpellAbility() != null && si.getSpellAbility().isCopied();
        JsonObject o = f.option(ctrl + src + (copied ? " (a copy)" : "") + " on the stack");
        o.addProperty("id", si.getId());
        o.addProperty("text", clip(si.getStackDescription(), 220));
    }

    static String sourceName(SpellAbility sa) {
        return sa != null && sa.getHostCard() != null ? sa.getHostCard().getName() : "";
    }

    /** What a spell or ability does, in Forge's words: its description, or its card's text. */
    static String spellText(SpellAbility sa) {
        if (sa == null) {
            return "";
        }
        String d = clip(sa.getDescription(), 260);
        if (d.isEmpty() && sa.getTrigger() != null) {
            d = clip(sa.getTrigger().toString(), 400); // a trigger's ability has no description of its own
        }
        return d.isEmpty() && sa.getHostCard() != null ? clip(sa.getHostCard().getOracleText(), 280) : d;
    }

    /** The same in at most so many characters, without a trigger's. */
    static String shortText(SpellAbility sa, int most) {
        if (sa == null) {
            return "";
        }
        String d = clip(sa.getDescription(), most);
        return d.isEmpty() && sa.getHostCard() != null ? clip(sa.getHostCard().getOracleText(), most) : d;
    }

    static String untagged(String text) {
        return ENGINE_TAG.matcher(text).replaceFirst("");
    }

    /** What Forge says, or this where it says nothing. */
    static String or(String said, String otherwise) {
        return said != null && !said.isEmpty() ? said : otherwise;
    }

    static String or(String said, int most, String otherwise) {
        return said != null && !said.isEmpty() ? clip(said, most) : otherwise;
    }

    /** Forge's cost text says what to do ("Pay 7 life", "Sacrifice a creature") unless it is only mana ("{2}"). */
    static String payLabel(String cost) {
        return cost.startsWith("{") || (!cost.isEmpty() && Character.isDigit(cost.charAt(0))) ? "Pay " + cost : cost;
    }

    /** What a cost comes to: Killing Wave's was "Pay Y life", which tells the one who has to pay nothing (2026-12-24). */
    static String amountIn(String words, CostPart part, SpellAbility sa) {
        String amount = part.getAmount();
        if (words == null || sa == null || part instanceof CostPartMana || amount == null || !amount.matches("[A-Za-z]\\w*")) {
            return words;
        }
        return words.replaceAll("\\b" + amount + "\\b", String.valueOf(part.getAbilityAmount(sa)));
    }

    static String inWords(Cost cost, SpellAbility sa) {
        String words = or(cost.toSimpleString(), cost.toString());
        for (CostPart part : cost.getCostParts()) {
            words = amountIn(words, part, sa);
        }
        return words;
    }
}
