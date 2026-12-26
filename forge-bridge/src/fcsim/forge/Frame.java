package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import forge.game.card.Card;

import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * One question to a pilot: a list of options the engine enumerated.
 *
 * A frame is {decision, source, title, description?, options: [{index, label, ...facts}], min, max} beside the state,
 * and every answer is {"choices": [option indices], "why"}. Labels are built from engine data; Forge's own message, when
 * there is one, is only the description. Two shapes extend it:
 *   - combat: "groups" lists the creatures, each option names its "group", and the answer takes one option per group;
 *   - a number from a range wider than MAX_LISTED_NUMBERS values: no options, "number_min"/"number_max", and the answer
 *     is {"number": n}. X for Blue Sun's Zenith runs to 95: a hundred lines of "X = n" say nothing the range does not.
 * "repeats" lets an index be chosen more than once (modes that may repeat, the steps of a loop), at most its "copies"
 * times when an option has them (interchangeable cards); "ordered" says the order of the choices is the order they
 * are carried out.
 */
final class Frame {
    static final int MAX_LISTED_NUMBERS = 30;

    /** What there is to say of the whole question: its groups, whether it is ordered... */
    final JsonObject facts = new JsonObject();
    /** The name the pilot wrote with its answer (`name`), or none. */
    String written = "";
    private final JsonArray options = new JsonArray();
    /** Of an option whose label does not say it, what choosing it comes to ({@link Repeats}). */
    private final Map<Integer, String> meanings = new HashMap<>();
    private final Map<Integer, Integer> whose = new HashMap<>();
    private String source;
    private String title;
    private String description;
    private int min;
    private int max;

    /** One more option; what there is to say of it beside its label is added to what this returns. */
    JsonObject option(String label) {
        JsonObject o = new JsonObject();
        o.addProperty("index", options.size());
        o.addProperty("label", label);
        options.add(o);
        return o;
    }

    JsonObject option(int index) {
        return options.get(index).getAsJsonObject();
    }

    int size() {
        return options.size();
    }

    Frame ask(String source, String title, String description, int min, int max) {
        this.source = source;
        this.title = title;
        this.description = description;
        this.min = min;
        this.max = max;
        return this;
    }

    /** Says one thing more about the question. */
    Frame also(String said) {
        description = description == null || description.isEmpty() ? said : description + " " + said;
        return this;
    }

    /** What choosing the last option comes to, by which a loop knows it again. */
    Frame meaning(String means) {
        meanings.put(options.size() - 1, means);
        return this;
    }

    /** Of the last option, a card: whose it is, which its label need not say. */
    Frame of(Card c) {
        whose.put(options.size() - 1, c.getController() == null ? null : c.getController().getId());
        return this;
    }

    boolean hasGroups() {
        return facts.has("groups");
    }

    /** The question, by which a loop knows it again. */
    String question() {
        return source + "|" + title;
    }

    /** What an option is known by when the question comes again. */
    Repeats.Sign sign(int index) {
        JsonObject o = option(index);
        Repeats.Mark group = hasGroups() ? mark(facts.getAsJsonArray("groups").get(o.get("group").getAsInt()).getAsJsonObject(), null, null) : null;
        return new Repeats.Sign(group, mark(o, meanings.getOrDefault(index, o.has("value") ? o.get("value").getAsString() : null), whose.get(index)));
    }

    private static Repeats.Mark mark(JsonObject o, String means, Integer whose) {
        String id = o.has("id") ? "id" : "card_id";
        return new Repeats.Mark(means, o.has(id) ? o.get(id).getAsInt() : null, o.get("label").getAsString(), whose);
    }

    /** Tells the options for these items apart where their labels are the same. */
    Frame tellApart(List<?> items) {
        Alike.tellApart(options, items);
        return this;
    }

    /** Marks the options of groups with more than one object with their copies, and lets the frame repeat them. */
    Frame withCopies(List<? extends List<?>> groups) {
        if (groups.stream().noneMatch(g -> g.size() > 1)) {
            return this;
        }
        for (int i = 0; i < groups.size() && i < options.size(); i++) {
            JsonObject o = option(i);
            int n = groups.get(i).size();
            o.addProperty("copies", n);
            if (n > 1) {
                o.addProperty("label", o.get("label").getAsString() + " (" + n + " copies)");
            }
        }
        facts.addProperty("repeats", true);
        return this;
    }

    JsonObject json() {
        JsonObject f = words(source, title, description);
        f.add("options", options);
        f.addProperty("max", most());
        f.addProperty("min", least());
        facts.entrySet().forEach(e -> f.add(e.getKey(), e.getValue()));
        return f;
    }

    /** A number from a range too wide to list. */
    static JsonObject number(String source, String title, String description, int min, int max) {
        JsonObject f = words(source, title, description);
        f.addProperty("number_min", min);
        f.addProperty("number_max", max);
        return f;
    }

    private static JsonObject words(String source, String title, String description) {
        JsonObject f = new JsonObject();
        f.addProperty("source", source != null ? source : "");
        f.addProperty("title", title);
        if (description != null && !description.isEmpty()) {
            f.addProperty("description", description);
        }
        return f;
    }

    private boolean repeats() {
        return facts.has("repeats") && facts.get("repeats").getAsBoolean();
    }

    /** How many may be chosen: no more than there are, unless an index may repeat, and then no more than there are copies. */
    private int most() {
        int most = Math.max(0, max);
        if (!repeats()) {
            most = Math.min(most, options.size());
        }
        int copies = 0;
        boolean counted = false;
        for (JsonElement el : options) {
            JsonObject o = el.getAsJsonObject();
            counted |= o.has("copies");
            copies += o.has("copies") ? o.get("copies").getAsInt() : 1;
        }
        return counted ? Math.min(most, copies) : most;
    }

    private int least() {
        return Math.min(Math.max(0, min), most());
    }

    /** Why the answer breaks the frame's rules, or null when it keeps them. */
    String check(JsonObject answer) {
        if (!answer.has("choices") || !answer.get("choices").isJsonArray()) {
            return "the answer has no list of choices";
        }
        int n = options.size();
        Set<Integer> seen = new HashSet<>();
        Map<Integer, Integer> perGroup = new HashMap<>();
        Map<Integer, Integer> perIndex = new HashMap<>();
        int count = 0;
        for (JsonElement el : answer.getAsJsonArray("choices")) {
            if (!el.isJsonPrimitive() || !el.getAsJsonPrimitive().isNumber()) {
                return "a choice is not an option index";
            }
            int i = el.getAsInt();
            if (i < 0 || i >= n) {
                return "choice " + i + " is not one of the " + n + " options";
            }
            if (!seen.add(i) && !repeats()) {
                return "choice " + i + " was given twice";
            }
            JsonObject o = option(i);
            int times = perIndex.merge(i, 1, Integer::sum);
            if (o.has("copies") && times > o.get("copies").getAsInt()) {
                return "choice " + i + " was given " + times + " times, and it has " + o.get("copies").getAsInt() + " copies";
            }
            if (o.has("group")) {
                perGroup.merge(o.get("group").getAsInt(), 1, Integer::sum);
            }
            count++;
        }
        if (facts.has("groups")) {
            for (int g = 0; g < facts.getAsJsonArray("groups").size(); g++) {
                if (perGroup.getOrDefault(g, 0) != 1) {
                    return "group " + g + " needs exactly one choice, got " + perGroup.getOrDefault(g, 0);
                }
            }
            return null;
        }
        return count < least() || count > most() ? count + " choices where the frame allows " + least() + " to " + most() : null;
    }
}
