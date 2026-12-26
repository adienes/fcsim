package fcsim.forge;

import com.google.gson.JsonObject;

import java.util.LinkedHashMap;
import java.util.Map;

/** A pilot's seat: where its questions go, and the count of what it was asked and of what was decided without it. What it
 *  decides for another player (Mindslaver) is asked and counted here too. */
final class Seat {
    final BridgeProtocol protocol;
    final int index;
    final String name;
    /** So much of the game's log the pilot has been shown. */
    int logShown = 0;

    private int calls = 0;
    private int fallbacks = 0;
    private int autoPasses = 0;
    /** What was decided for the pilot without asking it, by reason: until 2026-12-25 only the number of passes was kept, and nobody
     *  could see which of them had been a decision. */
    private final Map<String, Integer> unasked = new LinkedHashMap<>();
    // Why the bridge fell back on its own: an answer it could not carry out. A fallback the pilot asks for is written down,
    // with its reason, on the Python side. These were once only printed to stderr, which nobody kept.
    private final Map<String, Integer> fallbackReasons = new LinkedHashMap<>();
    /** Casts from an effect that the bridge did not make, by reason: the pilot chose a spell it could not cast, often one it would have had to pay for. */
    private final Map<String, Integer> droppedCasts = new LinkedHashMap<>();

    Seat(BridgeProtocol protocol, int index, String name) {
        this.protocol = protocol;
        this.index = index;
        this.name = name;
    }

    void asked() {
        calls++;
    }

    void passedUnasked(String why) {
        autoPasses++;
        did(why);
    }

    /** Something was decided without a question. */
    void did(String what) {
        count(unasked, what);
    }

    /** Forge's AI answers this one; `why` is null when the pilot asked for it. */
    void fellBack(String why) {
        fallbacks++;
        if (why != null) {
            count(fallbackReasons, why);
        }
    }

    /** Something was thrown while the bridge did this, and Forge's AI does it. */
    void failed(String what, Exception e) {
        System.err.println("[fcsim-bridge] " + what + " fallback: " + e);
        fellBack("bridge: " + what + ": " + e);
    }

    void dropped(String why) {
        count(droppedCasts, why);
    }

    private static void count(Map<String, Integer> counts, String why) {
        String key = why.length() > 160 ? why.substring(0, 160) : why;
        counts.merge(counts.size() >= 50 && !counts.containsKey(key) ? "other" : key, 1, Integer::sum);
    }

    int fallbacks() {
        return fallbacks;
    }

    Map<String, Integer> fallbackReasons() {
        return fallbackReasons;
    }

    /** Adds the counts to what is told of the seat when the game is over. */
    void addTo(JsonObject result) {
        result.addProperty("llm_calls", calls);
        result.addProperty("ai_fallbacks", fallbacks);
        result.add("fallback_reasons", json(fallbackReasons));
        result.add("dropped_casts", json(droppedCasts));
        result.addProperty("auto_passes", autoPasses);
        result.add("unasked", json(unasked));
    }

    private static JsonObject json(Map<String, Integer> counts) {
        JsonObject o = new JsonObject();
        counts.forEach(o::addProperty);
        return o;
    }
}
