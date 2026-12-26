package fcsim.forge;

import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.player.DelayedReveal;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;
import org.apache.commons.lang3.tuple.ImmutablePair;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.function.Consumer;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import static fcsim.forge.Labels.or;
import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;
import static fcsim.forge.StateSerializer.clip;

/** Cards that go from one zone to another: which of them, and in what order into a library. Each gives null where Forge's AI
 *  has to choose. */
final class CardMoves {
    private final Questions ask;
    private final Consumer<DelayedReveal> reveal;

    /** The pilot just chose no card to move. */
    private boolean declined = false;

    /** A pick of several asked one at a time: its step, "(2 / 4)", and the earlier picks of the sequence. */
    private static final Pattern PICK_STEP = Pattern.compile("\\((\\d+) ?/ ?\\d+\\)\\s*$");
    private String sequence = "";
    private final List<String> pickedInSequence = new ArrayList<>();

    // Cards chosen to go into a library are chosen in the order they go there (Brainstorm's two, one at a time, as
    // Forge asks its AI), so the order is not asked again when Forge then asks for it.
    private SpellAbility libraryPicksFor;
    private final List<Card> libraryPicks = new ArrayList<>();

    CardMoves(Questions ask, Consumer<DelayedReveal> reveal) {
        this.ask = ask;
        this.reveal = reveal;
    }

    /** The card the pilot moves, in a list, empty for none. */
    List<Card> pickOne(ZoneType destination, SpellAbility sa, CardCollection from, DelayedReveal seen, String prompt, boolean optional) {
        declined = false;
        if (ask.off() || from == null || from.isEmpty() || from.size() == 1 && !optional || ask.inLoop("a card to move")) {
            return null;
        }
        show(seen);
        List<Card> chosen = ask.guarded("chooseSingleCardForZoneChange", () -> {
            String title = or(prompt, "Choose a card to move to " + name(destination));
            // the order note is for cards put into the library from elsewhere: Cultivate and Gifts Ungiven move cards
            // "from library to library" as they are chosen, and were shown the note instead of their text (until 2026-12-19)
            boolean intoLibrary = destination == ZoneType.Library && from.anyMatch(c -> !c.isInZone(ZoneType.Library));
            String description = spellText(sa) + (intoLibrary ? " If you put more than one card into your library this way, "
                    + "they go in the order you choose them: the first one ends on top." : "") + alreadyChosen(sa, title);
            return ask.cards(sourceName(sa), title, description, from, optional ? 0 : 1, 1, false);
        });
        if (chosen != null) {
            chosen.forEach(c -> pickedInSequence.add(ask.labels.card(c)));
            declined = chosen.isEmpty();
        }
        return chosen;
    }

    private void show(DelayedReveal seen) {
        if (seen != null) {
            reveal.accept(seen);
        }
    }

    private static String name(ZoneType zone) {
        return zone != null ? zone.name() : "zone";
    }

    /** Of a pick of several, asked one at a time ("(2 / 4)"): the ones already chosen, which until 2026-12-19 the pilot was not
     *  told (Brainstorm's second card to put back, with the first still listed in hand). */
    private String alreadyChosen(SpellAbility sa, String title) {
        Matcher step = PICK_STEP.matcher(title);
        boolean stepped = step.find();
        String of = sourceName(sa) + "|" + (stepped ? title.substring(0, step.start()) : title);
        if (!stepped || Integer.parseInt(step.group(1)) <= 1 || !of.equals(sequence)) {
            sequence = of;
            pickedInSequence.clear();
        }
        return pickedInSequence.isEmpty() ? "" : " Already chosen: " + String.join(", ", pickedInSequence) + ".";
    }

    /** Whether the pilot just chose no card, so that Forge's "stop searching?" that follows is answered yes. */
    boolean stopsSearching() {
        boolean stops = declined;
        declined = false;
        return stops;
    }

    /** Min to max cards the pilot moves together. */
    List<Card> pick(ZoneType destination, SpellAbility sa, CardCollection from, int min, int max, DelayedReveal seen, String prompt) {
        if (ask.off() || from == null || from.isEmpty() || ask.inLoop("cards to move")) {
            return null;
        }
        show(seen);
        boolean toLibrary = destination == ZoneType.Library;
        List<Card> chosen = ask.guarded("chooseCardsForZoneChange", () ->
                ask.cards(sourceName(sa), or(prompt, "Choose " + min + " to " + max + " card(s) to move to " + name(destination)),
                        toLibrary ? "In order: the first you list ends on top." : spellText(sa), from, min, max, toLibrary));
        return chosen == null || chosen.size() < Math.min(min, from.size()) ? null : chosen;
    }

    /** Takes note of cards chosen, whoever chose them. */
    void chosen(ZoneType destination, SpellAbility sa, List<Card> cards) {
        if (destination != ZoneType.Library) {
            return;
        }
        if (sa != libraryPicksFor) {
            libraryPicksFor = sa;
            libraryPicks.clear();
        }
        libraryPicks.addAll(cards);
    }

    /**
     * The order of cards put on top of a library, top first: as the pilot chose them, or asked now. Until 2026-12-16
     * Forge's AI ordered them (Ponder's three, Brainstorm's two). Cards put on the bottom, or into a graveyard, go in
     * Forge's order: nothing the pilot plays draws from there.
     */
    CardCollectionView order(CardCollectionView cards, ZoneType destination, SpellAbility source, boolean onTop) {
        List<Card> noted = new ArrayList<>(libraryPicks);
        libraryPicks.clear();
        libraryPicksFor = null;
        if (ask.off() || cards == null || cards.size() < 2 || destination != ZoneType.Library || !onTop && !withinReach(cards)
                || Alike.groups(cards, ask.player).size() == 1) {
            return null;
        }
        List<Card> top = noted.size() == cards.size() && new HashSet<>(noted).equals(new HashSet<>(cards)) ? noted
                : ask.asked("orderMoveToZoneList", "the order of cards put into a library", () ->
                ask.cards(sourceName(source), "Put these cards on " + (onTop ? "top" : "the bottom") + " of the library in the order "
                        + "you choose: list all of them, the top" + (onTop ? "" : "most") + " card first", null, cards, cards.size(), cards.size(), true));
        if (top == null) {
            return null;
        }
        List<Card> moves = new ArrayList<>(top);
        if (onTop) {
            Collections.reverse(moves); // moved onto the top one at a time: the last one moved ends on top
        }
        return new CardCollection(moves);
    }

    /** Whether cards that go to the bottom of a library may soon be drawn: with three others above them their order is not asked for. */
    private static boolean withinReach(CardCollectionView cards) {
        CardCollection others = new CardCollection(cards.getFirst().getOwner().getCardsIn(ZoneType.Library));
        others.removeAll(cards);
        return others.size() < 3;
    }

    /**
     * Scry: the pilot keeps on top the cards it lists, top first, and the rest go to the bottom. Until 2026-12-16 Forge's
     * AI scried and surveilled for the pilot.
     */
    ImmutablePair<CardCollection, CardCollection> scry(CardCollection top) {
        return keepOnTop(top, "Scry", "on the bottom of your library");
    }

    ImmutablePair<CardCollection, CardCollection> surveil(CardCollection top) {
        return keepOnTop(top, "Surveil", "into your graveyard");
    }

    /** The cards of the top of the library the pilot keeps there, in order from the top, and the rest. */
    private ImmutablePair<CardCollection, CardCollection> keepOnTop(CardCollection top, String verb, String elsewhere) {
        return top == null || top.isEmpty() ? null : ask.asked(verb, verb.toLowerCase(), () -> {
            List<Card> keep;
            if (top.size() == 1) {
                Boolean stays = staysOnTop(verb + " 1: ", top.get(0), elsewhere);
                keep = stays == null ? null : stays ? top : List.of();
            } else {
                keep = ask.cards("", verb + " " + top.size() + ": choose the cards to keep on top of your library, in order "
                        + "from the top; the rest go " + elsewhere, null, top, 0, top.size(), true);
            }
            if (keep == null) {
                return null;
            }
            CardCollection rest = new CardCollection(top);
            rest.removeAll(keep);
            return ImmutablePair.of(new CardCollection(keep), rest);
        });
    }

    /** Clash: the revealed card stays on top, or goes to the bottom. */
    Boolean clash(Card c) {
        return ask.off() || c == null || ask.inLoop("a clash") ? null : staysOnTop("Clash: ", c, "on the bottom of your library");
    }

    private Boolean staysOnTop(String why, Card c, String elsewhere) {
        return ask.yesNo("", why + c.getName(), clip(c.getOracleText(), 260), "Keep " + c.getName() + " on top of your library",
                "Put " + c.getName() + " " + elsewhere);
    }
}
