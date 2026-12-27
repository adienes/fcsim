package fcsim.forge;

import com.google.gson.JsonObject;
import forge.game.spellability.SpellAbility;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;
import static fcsim.forge.StateSerializer.clip;

/** The order of triggers that a player puts on the stack at the same time, those that read the same being of one kind. */
final class Triggers {
    /** The most a pilot orders one by one; more are ordered by kind. */
    private static final int MOST_LISTED = 20;

    private final Questions ask;

    Triggers(Questions ask) {
        this.ask = ask;
    }

    /**
     * As they go on the stack, the last to resolve first: the pilot gives the order they resolve in. Until 2026-12-16 a list
     * of card names (Sands of Time, Tangle Wire, Pacts) ordered them. Null: Forge's AI does.
     */
    List<SpellAbility> order(List<SpellAbility> triggers) {
        if (ask.off() || triggers == null || triggers.size() < 2) {
            return null;
        }
        List<List<SpellAbility>> kinds = new ArrayList<>(kinds(triggers));
        List<SpellAbility> resolve = kinds.size() < 2 ? null : ask.asked("orderSimultaneousSa", () ->
                triggers.size() > MOST_LISTED ? kindByKind(kinds) : oneByOne(kinds, triggers.size()));
        if (resolve != null) {
            Collections.reverse(resolve);
        }
        return resolve;
    }

    private static Collection<List<SpellAbility>> kinds(List<SpellAbility> triggers) {
        Map<String, List<SpellAbility>> byText = new LinkedHashMap<>();
        for (SpellAbility sa : triggers) {
            String source = sourceName(sa);
            // the engine's note of what set a trigger off ("[Attacker: Grizzly Bears (12)]") made copies of one ability
            // look different, and the pilot was asked to order 76-135 lists of identical triggers a suite (2026-12-19)
            String text = Labels.untagged(sa.getStackDescription() != null ? sa.getStackDescription() : "");
            // so did a copied spell's number, each copy being a card of its own: "Opt (43)" and "Opt (44)" (2026-12-27). A permanent's
            // stays, and so does that of what a copy is aimed at: those are different things
            String own = sa.isCopied() && sa.isSpell() ? source + " (" + sa.getHostCard().getId() + ")" : source;
            text = sa.isCopied() + "|" + (source.isEmpty() ? text : text.replace(own, "CARDNAME").replace(source, "CARDNAME"));
            byText.computeIfAbsent(text, k -> new ArrayList<>()).add(sa);
        }
        return byText.values();
    }

    /** One option for each kind. */
    private Frame options(List<List<SpellAbility>> kinds) {
        Frame f = new Frame();
        for (SpellAbility sa : Alike.firsts(kinds)) {
            JsonObject o = f.option(sourceName(sa) + (sa.isCopied() ? " (a copy)" : sa.isTrigger() ? " (trigger)" : ""));
            String said = sa.getStackDescription();
            if (said == null || said.isBlank() || said.contains("take no action")) {
                said = spellText(sa); // a modal or reflexive trigger reads "<take no action>" until its modes are chosen
            }
            o.addProperty("text", clip(said, 400));
        }
        f.facts.addProperty("ordered", true);
        return f.tellApart(Alike.firsts(kinds));
    }

    private List<SpellAbility> oneByOne(List<List<SpellAbility>> kinds, int n) {
        Frame f = options(kinds).ask("", "Order your simultaneous triggers: list all of them, the first to resolve first", null, n, n).withCopies(kinds);
        List<Integer> picked = ask.choose("choose_cards", f);
        return picked == null ? null : Alike.expand(picked, kinds);
    }

    /** A pilot asked to list 546 triggers of five kinds (2026-12-21) could not finish its answer. */
    private List<SpellAbility> kindByKind(List<List<SpellAbility>> kinds) {
        Frame f = options(kinds);
        for (int i = 0; i < kinds.size(); i++) {
            JsonObject o = f.option(i);
            o.addProperty("label", o.get("label").getAsString() + " x" + kinds.get(i).size());
        }
        List<List<SpellAbility>> picked = ask.pick("choose_cards", f.ask("", "Order your simultaneous triggers: list each kind once, the first to resolve first "
                + "(all of a kind resolve together)", null, kinds.size(), kinds.size()), kinds);
        if (picked == null) {
            return null;
        }
        List<SpellAbility> all = new ArrayList<>();
        picked.forEach(all::addAll);
        return all;
    }
}
