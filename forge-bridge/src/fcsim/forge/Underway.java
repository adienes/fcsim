package fcsim.forge;

import forge.game.card.Card;
import forge.game.spellability.SpellAbility;

import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;

/** What a player is in the middle of, which the board does not show; in a search it tells a position from another that looks
 *  the same. */
final class Underway {
    /** The plays made since the game was last in another state, by their keys: they did not work, and are not offered again. */
    final Set<String> tried = new HashSet<>();
    /** The cards of which a spell was cast or tried in this step, since the board was last another: none of theirs is offered again. */
    final Set<Integer> spellsTried = new HashSet<>();

    /**
     * The card being cast by the pilot's play, while it is cast: a choice made while paying for it (delve) is asked only
     * then, and not when Forge works out whether a play could be paid for.
     */
    Card casting;

    /** In a cast with emerge or an offering, or in working out whether it could be paid for: what is sacrificed for it. */
    Card givenUp;

    /** What is not to be tapped for the cost being paid, and is tapped meanwhile so that Forge's payer leaves it alone. */
    List<Card> held = List.of();

    /** The triggers on their way to the stack, while they are ordered and given targets. */
    List<SpellAbility> waiting = List.of();

    /** While a loop the pilot started runs, what it answered in it so far; else null. */
    Repeats repeats;

    /** The pilot's last play could not be made and was taken back. */
    boolean undone = false;

    /** What came of the pilot's last play that it would not know of otherwise, told with the next question at priority; or null. */
    String news;

    void tell(String what) {
        news = news == null ? what : news + " " + what;
    }

    String takeNews() {
        String told = news;
        news = null;
        return told;
    }

    String key() {
        // by name: a card's id tells which way the position was come to
        List<String> names = tried.stream().map(k -> k.replaceFirst("^\\d+::", "")).sorted().toList();
        // of two permanents with one name, whose ability is it that asks
        StringBuilder triggers = new StringBuilder(); // they are not on the stack yet: until 2026-12-24 a creature died with the power of another game
        waiting.forEach(sa -> triggers.append(Labels.sourceName(sa)).append(PositionKey.setOff(sa)));
        return "|" + names + (casting == null ? "" : PositionKey.permanent(casting))
                + (triggers.isEmpty() ? "" : UUID.nameUUIDFromBytes(triggers.toString().getBytes(StandardCharsets.UTF_8)));
    }
}
