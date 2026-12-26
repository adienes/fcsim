package fcsim.forge;

import forge.StaticData;
import forge.card.ICardFace;
import forge.game.card.Card;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import java.util.function.Predicate;

import static fcsim.forge.Labels.or;
import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;
import static fcsim.forge.StateSerializer.clip;

/** What a player names for an effect: a card, or a type. Each gives null where Forge's AI has to. */
final class Names {
    private final Questions ask;
    private final Player player;

    Names(Questions ask) {
        this.ask = ask;
        this.player = ask.player;
    }

    /**
     * A card name to choose (Pithing Needle, Demonic Consultation, Meddling Mage, Cabal Therapy): the pilot picks among the
     * names that fit of the cards it has seen, its own, those in public zones and hidden ones it was shown, or writes any
     * other card's name. Until 2026-12-23 no card seen in a hand was offered, and "another name" was Forge's AI's to choose.
     * The puzzle solver may name what any card in the game is called, for either side.
     */
    String card(SpellAbility sa, Predicate<ICardFace> fits, String message) {
        return ask.asked("chooseCardName", "a card name", () -> {
            List<String> names = new ArrayList<>(known(fits));
            boolean mayWrite = !ask.puzzle.lean;
            Frame f = new Frame();
            names.forEach(f::option);
            if (mayWrite) {
                f.option("Another card, its name written in `name`").addProperty("write", true);
            }
            List<Integer> picked = f.size() == 0 ? null : ask.choose("choose_entity", f.ask(sourceName(sa), title(message), spellText(sa), 1, 1));
            if (picked == null) {
                ask.seat.fellBack("name: Forge's AI names a card");
                return null;
            }
            return picked.get(0) < names.size() ? names.get(picked.get(0)) : written(fits);
        });
    }

    private static String title(String message) {
        return or(message, 200, "Name a card");
    }

    /** The names that fit of the cards this seat has seen, in alphabetical order. */
    private Set<String> known(Predicate<ICardFace> fits) {
        ask.memory.attach(ask.game);
        ask.memory.observe(ask.game);
        Set<String> names = new TreeSet<>();
        for (Card c : ask.game.getCardsInGame()) {
            if (!knows(c) || c.isToken() || c.getRules() == null) {
                continue;
            }
            for (ICardFace face : c.getRules().getAllFaces()) {
                if (face != null && fits.test(face)) {
                    names.add(face.getName());
                }
            }
        }
        return names;
    }

    private boolean knows(Card c) {
        ZoneType zone = c.getZone() != null ? c.getZone().getZoneType() : null;
        return ask.puzzle.lean || player.equals(c.getOwner()) || ask.memory.knows(c)
                || zone != null && !zone.isHidden() && !(zone == ZoneType.Exile && c.isFaceDown());
    }

    /** The name the pilot wrote, as the card has it. */
    private String written(Predicate<ICardFace> fits) {
        String written = ask.written();
        ICardFace face = written.isEmpty() ? null : StaticData.instance().getCommonCards().getFaceByName(written.split(" // ")[0].trim());
        if (face != null && fits.test(face)) {
            return face.getName();
        }
        ask.seat.fellBack("name: " + (face == null ? "no card is called " : "this may not be named: ") + written);
        return null;
    }

    /** One of these. */
    String card(SpellAbility sa, List<ICardFace> faces, String message) {
        ICardFace chosen = faces == null || faces.size() < 2 ? null : ask.asked("chooseCardName", "a card name", () -> {
            Frame f = new Frame();
            faces.forEach(face -> f.option(face.getName()).addProperty("text", clip(face.getOracleText(), 200)));
            return ask.pickOne("choose_entity", f.ask(sourceName(sa), title(message), spellText(sa), 1, 1), faces);
        });
        return chosen == null ? null : chosen.getName();
    }

    /** A type in a list, an empty one where the pilot chose none. */
    List<String> type(SpellAbility sa, String kind, Collection<String> valid, boolean optional) {
        return valid == null || valid.size() <= 1 ? null : ask.asked("chooseSomeType", () -> {
            List<String> types = valid.size() <= 25 ? new ArrayList<>(valid) : typesAtHand(valid);
            String title = "Choose a " + (kind != null ? kind : "type");
            return types.size() <= 1 ? null : optional ? ask.oneOrNone(sourceName(sa), title, types, t -> t)
                    : ask.some("choose_entity", sourceName(sa), title, null, types, t -> t, 1, 1);
        });
    }

    /** Of 250 and more creature types those of the cards on our battlefield, command zone, or hand. */
    private List<String> typesAtHand(Collection<String> valid) {
        Set<String> types = new LinkedHashSet<>();
        for (Card c : player.getCardsIn(List.of(ZoneType.Battlefield, ZoneType.Command, ZoneType.Hand))) {
            c.getType().getSubtypes().forEach(types::add);
        }
        types.retainAll(valid);
        return new ArrayList<>(types);
    }
}
