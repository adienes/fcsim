package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import forge.game.Game;
import forge.game.GameEndReason;
import forge.game.card.Card;
import forge.game.card.CardCollectionView;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.concurrent.Callable;
import java.util.function.Function;
import java.util.function.ToIntFunction;
import java.util.stream.IntStream;

import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;

/**
 * Puts the questions about one player's decisions to a seat's pilot and checks the answers. Where there is no answer to carry
 * out (counted, with the reason) each of these gives null, and Forge's AI decides.
 */
final class Questions {
    final Game game;
    /** Whose decisions these are: the seat's own player, or one whom that player controls for a turn (Mindslaver). */
    final Player player;
    final Seat seat;
    final PuzzleMode puzzle;
    /** The hidden cards this seat knows, shown with every question whatever the pilot's model keeps of its conversation. */
    final SeatMemory memory;
    final Labels labels;
    final PlayLabels playLabels;
    final Underway underway = new Underway();
    private final boolean forAnother;
    /** The card name that came with the last answer, for the option that says to write one. */

    Questions(Game game, Player player, Seat seat, PuzzleMode puzzle) {
        this(game, player, seat, puzzle, new SeatMemory(player), false);
    }

    private Questions(Game game, Player player, Seat seat, PuzzleMode puzzle, SeatMemory memory, boolean forAnother) {
        this.game = game;
        this.player = player;
        this.seat = seat;
        this.puzzle = puzzle;
        this.memory = memory;
        this.labels = new Labels(player);
        this.playLabels = new PlayLabels(player);
        this.forAnother = forAnother;
    }

    /** The same seat's questions about another player, whose own pilot had these (or null). */
    Questions about(Player other, Questions own) {
        return new Questions(game, other, seat, puzzle, memory.lookingAs(other, own != null ? own.memory : null), true);
    }

    /** Whether Forge's AI decides without the pilot: in a copy of the game, or when it is over. */
    boolean off() {
        return puzzle.muted || game.isSimulationCopy() || game.isGameOver();
    }

    <T> T asked(String what, Callable<T> question) {
        return off() ? null : guarded(what, question);
    }

    /** What goes wrong in the question is counted as Forge's AI's to decide. */
    <T> T guarded(String what, Callable<T> question) {
        try {
            return question.call();
        } catch (Exception e) {
            seat.failed(what, e);
            return null;
        }
    }

    /** Whether all there are have to be chosen, so that nobody need be asked: Forge's AI, which was, may decline or choose fewer. */
    boolean forced(Collection<?> choices, int min) {
        return !off() && choices != null && !choices.isEmpty() && choices.size() <= min;
    }

    /** What is resolving, for a question Forge asks without saying for what; or null. */
    SpellAbility resolving() {
        return game.getStack().isResolving() && !game.getStack().isEmpty() ? game.getStack().peekAbility() : null;
    }

    private static final String IN_LOOP = "(This comes up inside your loop: what you answer is done again in each later pass, and you are asked again only where it can't be.)";
    private static final String REPEATED = "in a loop: answered as the pilot did in an earlier pass";

    // ---- One question ------------------------------------------------------------------------------------------------

    List<Integer> choose(String kind, Frame f) {
        if (puzzle.opening != null && puzzle.opening.answers(this, kind)) {
            return puzzle.opening.choose(f, game);
        }
        Repeats repeats = underway.repeats;
        String key = repeats == null ? null : repeats.key(kind, f.question());
        List<Integer> again = repeats == null ? null : repeats.again(key, f);
        if (again != null) {
            seat.did(REPEATED);
            return again;
        }
        JsonObject answer = send(kind, (repeats == null ? f : f.also(IN_LOOP)).json());
        if (answer == null) {
            return null;
        }
        String bad = f.check(answer);
        if (bad != null) {
            seat.fellBack("bridge: " + kind + ": " + bad);
            return null;
        }
        List<Integer> out = new ArrayList<>();
        answer.getAsJsonArray("choices").forEach(i -> out.add(i.getAsInt()));
        f.written = answer.has("name") && answer.get("name").isJsonPrimitive() ? answer.get("name").getAsString().trim() : "";
        if (repeats != null) {
            repeats.note(key, f, out);
        }
        return out;
    }

    private JsonObject send(String kind, JsonObject question) {
        List<Card> held = underway.held; // shown untapped, as they are
        held.forEach(c -> c.setTapped(false));
        JsonObject req;
        try {
            req = request(kind, question);
        } finally {
            held.forEach(c -> c.setTapped(true));
        }
        seat.asked();
        JsonObject answer = seat.protocol.request(req);
        if (answer != null && answer.has("end_game")) { // the caller has what it came for: the game is over, as a draw
            game.setGameOver(GameEndReason.Draw);
            return null;
        }
        if (answer == null) {
            seat.fellBack("bridge: no reply from the pilot");
            return null;
        }
        if (answer.has("fallback_ai") && answer.get("fallback_ai").getAsBoolean()) {
            seat.fellBack(null);
            return null;
        }
        if (puzzle.replay != null) {
            puzzle.replay.answered(answer.toString());
        }
        return answer;
    }

    /** The question with the game as the pilot sees it. */
    private JsonObject request(String kind, JsonObject question) {
        JsonObject req = new JsonObject();
        req.addProperty("seat", seat.index);
        req.addProperty("seat_name", seat.name);
        if (forAnother) {
            req.addProperty("acting_for", player.getName());
        }
        req.addProperty("decision", kind);
        StateSerializer.watch(game);
        if (puzzle.lean) {
            req.addProperty("key", PositionKey.of(game) + (forAnother ? "|for " + player.getName() : "") + underway.key());
            req.addProperty("phase", String.valueOf(game.getPhaseHandler().getPhase()));
            if (puzzle.withBoard) {
                req.add("board", board());
            }
            if (puzzle.undone) {
                req.addProperty("undone", true);
                puzzle.undone = false;
            }
        } else {
            memory.attach(game);
            memory.observe(game);
            memory.observeOptions(game, question);
            JsonObject state = StateSerializer.serialize(game, player, seat.logShown);
            memory.addTo(state, game);
            req.add("state", state);
            seat.logShown = state.get("log_size").getAsInt();
        }
        question.entrySet().forEach(e -> req.add(e.getKey(), e.getValue()));
        return req;
    }

    private JsonObject board() {
        JsonObject o = new JsonObject();
        o.addProperty("turn", game.getPhaseHandler().getTurn());
        JsonArray sides = new JsonArray();
        for (Player p : game.getRegisteredPlayers()) {
            JsonObject side = new JsonObject();
            side.addProperty("name", p.getName());
            side.addProperty("life", p.getLife());
            JsonArray creatures = new JsonArray();
            for (Card c : p.getCreaturesInPlay()) {
                creatures.add((c.isTapped() ? "tapped " : "") + c.getName());
            }
            side.add("creatures", creatures);
            sides.add(side);
        }
        o.add("sides", sides);
        return o;
    }

    // ---- A choice of things ------------------------------------------------------------------------------------------

    /** The items chosen, in that order, whose options the frame has, each in the place of its item. */
    <T> List<T> pick(String kind, Frame f, List<T> items) {
        List<Integer> picked = choose(kind, f);
        if (picked == null) {
            return null;
        }
        List<T> out = new ArrayList<>();
        picked.forEach(i -> out.add(items.get(i)));
        return out;
    }

    <T> T pickOne(String kind, Frame f, List<T> items) {
        List<T> picked = pick(kind, f, items);
        return picked == null ? null : picked.get(0);
    }

    /** Min to max of the items, each called by its label. */
    <T> List<T> some(String kind, String source, String title, String description, List<T> items, Function<T, String> label, int min, int max) {
        return pick(kind, labelled(items, label).ask(source, title, description, min, max), items);
    }

    <T> T one(String kind, String source, String title, String description, List<T> items, Function<T, String> label) {
        return pickOne(kind, labelled(items, label).ask(source, title, description, 1, 1), items);
    }

    private static <T> Frame labelled(List<T> items, Function<T, String> label) {
        Frame f = new Frame();
        items.forEach(i -> f.option(label.apply(i)));
        return f;
    }

    /** One of the items, whose options the frame has, in a list; an empty one where the pilot chose `none`, the last option. */
    <T> List<T> oneOrNone(Frame f, String source, String title, List<T> items, String none) {
        f.option(none).addProperty("decline", true);
        List<Integer> picked = choose("choose_entity", f.ask(source, title, null, 1, 1));
        return picked == null ? null : picked.get(0) < items.size() ? List.of(items.get(picked.get(0))) : List.of();
    }

    <T> List<T> oneOrNone(String source, String title, List<T> items, Function<T, String> label) {
        return oneOrNone(labelled(items, label), source, title, items, "Choose none");
    }

    /** Two options, the first carrying out the effect: confirms become a choice between them. */
    Boolean yesNo(String source, String title, String description, String yes, String no) {
        return one("confirm", source, title, description, List.of(true, false), is -> is ? yes : no);
    }

    /** The items chosen where the interchangeable ones are one option, a group's in its place. */
    <T> List<T> pickGrouped(String kind, Frame f, List<List<T>> groups) {
        List<Integer> picked = choose(kind, f.tellApart(Alike.firsts(groups)).withCopies(groups));
        return picked == null ? null : Alike.expand(picked, groups);
    }

    /** Min to max of the cards, grouped (a card's text shown when there are few); in the order chosen. */
    List<Card> cards(String source, String title, String description, Collection<Card> cards, int min, int max, boolean ordered) {
        List<List<Card>> groups = Alike.groups(cards, player);
        max = Math.min(max, cards.size());
        min = Math.min(min, max);
        if (min == max && (groups.size() == 1 || min == cards.size() && !ordered)) {
            return new ArrayList<>(cards).subList(0, min); // all of them, or copies alike
        }
        Frame f = new Frame().ask(source, title, description, min, max);
        for (List<Card> g : groups) {
            labels.cardOption(f, g.get(0), groups.size() <= 15);
        }
        if (ordered) {
            f.facts.addProperty("ordered", true);
        }
        return pickGrouped("choose_cards", f, groups);
    }

    /** Min to max of the cards for what a spell or ability does. */
    List<Card> cards(SpellAbility sa, String title, Collection<Card> cards, int min, int max) {
        return cards(sourceName(sa), title, spellText(sa), cards, min, max, false);
    }

    /**
     * The cards the pilot chooses that together are worth at least so much: creatures of so much power to crew with, cards of
     * so much mana value as evidence. Null where it gave no answer, or one worth less.
     */
    List<Card> worth(String source, String title, Collection<Card> cards, int least, String word, ToIntFunction<Card> worth) {
        List<List<Card>> groups = Alike.groups(cards, player);
        Frame f = new Frame().ask(source, title, "Any number of them, of total " + word + " " + least + " or more.", 1, cards.size());
        f.facts.addProperty("least", least);
        for (List<Card> g : groups) {
            JsonObject o = labels.cardOption(f, g.get(0), groups.size() <= 15);
            int each = worth.applyAsInt(g.get(0));
            o.addProperty("label", o.get("label").getAsString() + ", " + word + " " + each);
            o.addProperty("worth", each);
        }
        List<Card> chosen = pickGrouped("choose_cards", f, groups);
        if (chosen != null && chosen.stream().mapToInt(worth).sum() < least) {
            seat.fellBack("cost: the cards chosen are of less than total " + word + " " + least);
            return null;
        }
        return chosen;
    }

    // ---- A number ----------------------------------------------------------------------------------------------------

    /** One of these numbers, in ascending order; where they are many, any between the first and the last. */
    Integer numberOf(String source, String title, String description, List<Integer> values) {
        return values.size() > Frame.MAX_LISTED_NUMBERS ? numberIn(source, title, description, values.get(0), values.get(values.size() - 1))
                : listedNumber(source, title, description, values);
    }

    /** One of these numbers, however many there are. */
    Integer listedNumber(String source, String title, String description, List<Integer> values) {
        Frame f = new Frame();
        for (int v : values) {
            f.option(String.valueOf(v)).addProperty("value", v);
        }
        return pickOne("choose_number", f.ask(source, title, description, 1, 1), values);
    }

    /** A number from min to max: listed as options when there are few, else asked as a bounded number. */
    Integer numberIn(String source, String title, String description, int min, int max) {
        // in long: Forge asks how often to pay multikicker with a maximum of Integer.MAX_VALUE, and max - min + 1 in int wrapped
        // to a negative count, which listed two billion options until the JVM ran out of memory (pod 1302 of the 2026-12-19
        // Sonnet suite, Urza casting Everflowing Chalice)
        if ((long) max - min + 1 <= Frame.MAX_LISTED_NUMBERS) {
            return listedNumber(source, title, description, IntStream.rangeClosed(min, max).boxed().toList());
        }
        Repeats repeats = underway.repeats;
        String key = repeats == null ? null : repeats.key("choose_number", source + "|" + title);
        Integer again = repeats == null ? null : repeats.number(key, min, max);
        if (again != null) {
            seat.did(REPEATED);
            return again;
        }
        String said = repeats == null ? description : (description == null ? "" : description + " ") + IN_LOOP;
        JsonObject answer = send("choose_number", Frame.number(source, title, said, min, max));
        if (answer == null) {
            return null;
        }
        JsonElement number = answer.get("number");
        if (number == null || !number.isJsonPrimitive() || !number.getAsJsonPrimitive().isNumber()) {
            seat.fellBack("bridge: choose_number: the answer has no number");
            return null;
        }
        int v = number.getAsInt();
        if (v < min || v > max) {
            seat.fellBack("bridge: choose_number: " + v + " is outside " + min + " to " + max);
            return null;
        }
        if (repeats != null) {
            repeats.note(key, v);
        }
        return v;
    }

    // ---- What a puzzle tells -----------------------------------------------------------------------------------------

    /** Hidden cards the seat is told of at the start of a puzzle, known from then on as cards it has seen. */
    void tell(CardCollectionView cards) {
        memory.attach(game);
        memory.saw(cards);
        memory.showAll();
    }

    /** What the log says so far is not news to this seat: how a saved position was put back is none of its business. */
    void skipLog() {
        seat.logShown = game.getGameLog().getAllEntries().size();
    }

    /** The board as this seat is shown it now, with the hidden cards it knows. */
    JsonObject view() {
        JsonObject state = StateSerializer.serialize(game, player, Integer.MAX_VALUE);
        memory.addTo(state, game);
        return state;
    }
}
