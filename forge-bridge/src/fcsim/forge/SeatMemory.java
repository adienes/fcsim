package fcsim.forge;

import com.google.common.eventbus.Subscribe;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import forge.game.Game;
import forge.game.card.Card;
import forge.game.event.GameEventShuffle;
import forge.game.player.Player;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * What one seat knows of hidden cards, as a player at the table would: the cards it has seen (in its hand, face up in a
 * public zone, revealed to it, or shown to it in a question) that are now in a library no one has shuffled since, at
 * their place in it, and those now in another player's hand. Brainstorm's put-backs, Mystic Sanctuary's top card,
 * Expressive Iteration's bottom card, a creature bounced to its owner's hand.
 *
 * Until 2026-12-20 a seat's only memory was its conversation, which the CLI runners restart every --session-turns
 * decisions and the other runners do not keep at all; so what a pilot knew depended on which model it was. Card ids
 * survive zone changes, and a library's shuffle forgets every card in it, so what is shown is exact.
 */
final class SeatMemory {
    /** The most known cards shown for one library, nearest its top or bottom first. */
    static final int MAX_SHOWN = 12;

    private final Player viewer;
    private final Set<Integer> seen;
    private Game subscribed;
    private int shown = MAX_SHOWN;

    SeatMemory(Player viewer) {
        this(viewer, new HashSet<>());
    }

    private SeatMemory(Player viewer, Set<Integer> seen) {
        this.viewer = viewer;
        this.seen = seen;
    }

    /** The memory of whoever decides for another player: what either has seen, and kept when the turn is over. */
    SeatMemory lookingAs(Player other, SeatMemory others) {
        if (others != null) {
            seen.addAll(others.seen);
        }
        saw(viewer.getCardsIn(ZoneType.Hand));
        SeatMemory both = new SeatMemory(other, seen);
        both.shown = shown;
        both.graveyards = graveyards;
        return both;
    }

    /** Watches the game's shuffles from now on (once per game). */
    void attach(Game game) {
        if (subscribed != game) {
            game.subscribeToEvents(this);
            subscribed = game;
        }
    }

    @Subscribe
    public void onShuffle(GameEventShuffle ev) {
        if (subscribed == null || ev.player() == null) {
            return;
        }
        Player p = subscribed.getPlayer(ev.player());
        if (p != null) {
            for (Card c : p.getCardsIn(ZoneType.Library)) {
                seen.remove(c.getId());
            }
        }
    }

    void saw(Iterable<Card> cards) {
        if (cards != null) {
            for (Card c : cards) {
                if (c != null) {
                    seen.add(c.getId());
                }
            }
        }
    }

    /** From now on every known card of a library is shown, and what the cards in the graveyards do: a puzzle may turn on any. */
    void showAll() {
        shown = Integer.MAX_VALUE;
        graveyards = true;
    }

    private boolean graveyards = false;

    void saw(int cardId) {
        seen.add(cardId);
    }

    /** Whether this seat has seen the card, wherever it is now. */
    boolean knows(Card c) {
        return seen.contains(c.getId());
    }

    /** What the seat sees now: its hand, and every face-up card in a public zone. */
    void observe(Game game) {
        saw(viewer.getCardsIn(ZoneType.Hand));
        for (Player p : game.getPlayers()) {
            for (ZoneType z : new ZoneType[] {ZoneType.Battlefield, ZoneType.Graveyard, ZoneType.Exile, ZoneType.Command}) {
                for (Card c : p.getCardsIn(z)) {
                    if (!c.isFaceDown()) {
                        seen.add(c.getId());
                    }
                }
            }
        }
        for (Card c : game.getCardsIn(ZoneType.Stack)) {
            if (!c.isFaceDown()) {
                seen.add(c.getId());
            }
        }
    }

    /** The cards a question shows by name: each option with a card's id whose label names that card. */
    void observeOptions(Game game, JsonObject frame) {
        if (frame == null || !frame.has("options") || !frame.get("options").isJsonArray()) {
            return;
        }
        for (JsonElement e : frame.getAsJsonArray("options")) {
            if (!e.isJsonObject()) {
                continue;
            }
            JsonObject o = e.getAsJsonObject();
            if (!o.has("id") || !o.has("label")) {
                continue;
            }
            Card c = game.findById(o.get("id").getAsInt());
            // an option's id may be a player's: the label names the card when it is one
            if (c != null && !c.isFaceDown() && o.get("label").getAsString().contains(c.getName())) {
                seen.add(c.getId());
            }
        }
    }

    private static void read(JsonObject texts, Card c) {
        if (!c.isFaceDown() && !c.isBasicLand() && !texts.has(c.getName())) {
            JsonObject o = StateSerializer.serializeCardFull(c);
            List<String> faces = new ArrayList<>();
            if (o.has("faces")) {
                o.getAsJsonArray("faces").forEach(f -> faces.add(f.getAsJsonObject().get("name").getAsString() + " " + read(f.getAsJsonObject())));
            }
            texts.addProperty(c.getName(), faces.isEmpty() ? read(o) : String.join(" // ", faces));
        }
    }

    private static String read(JsonObject card) {
        String cost = card.has("mana_cost") ? card.get("mana_cost").getAsString() : "";
        String size = card.has("power") ? " " + card.get("power").getAsString() + "/" + card.get("toughness").getAsString() : "";
        return (cost.isEmpty() || cost.equals("no cost") ? "" : cost + " ") + "[" + card.get("types").getAsString() + size + "] "
                + (card.has("oracle_text") ? card.get("oracle_text").getAsString() : "");
    }

    /** Adds to each player in the state the hidden cards of theirs this seat knows: "known_library", "known_hand"; and to the
     *  state what those cards do, "known_texts": until 2026-12-24 a card shown was a name, and an odd one could not be read. */
    void addTo(JsonObject state, Game game) {
        if (!state.has("players")) {
            return;
        }
        JsonObject texts = new JsonObject();
        for (JsonElement e : state.getAsJsonArray("players")) {
            JsonObject po = e.getAsJsonObject();
            Player p = game.getPlayers().stream().filter(x -> x.getName().equals(po.get("name").getAsString())).findFirst().orElse(null);
            if (p == null) {
                continue;
            }
            List<Card> library = new ArrayList<>(p.getCardsIn(ZoneType.Library)); // top first
            int n = library.size();
            List<JsonObject> known = new ArrayList<>();
            for (int i = 0; i < n; i++) {
                Card c = library.get(i);
                if (seen.contains(c.getId())) {
                    JsonObject k = new JsonObject();
                    k.addProperty("name", c.getName());
                    if (i < n - i) {
                        k.addProperty("from_top", i + 1);
                    } else {
                        k.addProperty("from_bottom", n - i);
                    }
                    known.add(k);
                }
            }
            known.sort(java.util.Comparator.comparingInt(k -> k.has("from_top") ? k.get("from_top").getAsInt() : k.get("from_bottom").getAsInt()));
            if (!known.isEmpty()) {
                JsonArray arr = new JsonArray();
                known.stream().limit(shown).forEach(arr::add);
                List<String> named = known.stream().limit(shown).map(k -> k.get("name").getAsString()).toList();
                library.stream().filter(c -> seen.contains(c.getId()) && named.contains(c.getName())).forEach(c -> read(texts, c));
                po.add("known_library", arr);
            }
            if (p != viewer) {
                JsonArray hand = new JsonArray();
                for (Card c : p.getCardsIn(ZoneType.Hand)) {
                    if (seen.contains(c.getId())) {
                        hand.add(c.getName());
                        read(texts, c);
                    }
                }
                if (hand.size() > 0) {
                    po.add("known_hand", hand);
                }
            }
            if (graveyards) {
                p.getCardsIn(ZoneType.Graveyard).forEach(c -> read(texts, c));
            }
        }
        if (texts.size() > 0) {
            state.add("known_texts", texts);
        }
    }
}
