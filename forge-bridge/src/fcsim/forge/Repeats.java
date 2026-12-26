package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

/**
 * What the pilot answered while its loop ran: the same question at the same place of a later pass is answered the same, and put
 * to the pilot again only where that cannot be done. Until 2026-12-25 Forge's AI made the choices inside a loop, which does not
 * know what the loop is for: Derevi untapped a talisman in place of the land that paid for the next pass, and a trigger returned
 * another card than the one to cast again.
 */
final class Repeats {
    /** Of an option the pilot chose, what to know it by in a later pass: its group's (of a combat, or mana sources) and its own. */
    record Sign(Mark group, Mark option) {}

    /** `means`: what choosing it comes to, where the label alone does not say it; null: the label does. `whose`: of a card, its controller. */
    record Mark(String means, Integer id, String label, Integer whose) {
        /** The same with its numbers left out: a creature that grows with each pass is the same creature. */
        String rough() {
            return Repeats.rough(label);
        }
    }

    private final Map<String, List<Sign>> choices = new HashMap<>();
    private final Map<String, Integer> numbers = new HashMap<>();
    private final Map<String, String> names = new HashMap<>();
    /** At this place of the loop, how often each question has come up. */
    private final Map<String, Integer> times = new HashMap<>();
    private String place = "";

    static String rough(String label) {
        return label.replaceFirst(" \\(\\d+ copies\\)$", "").replaceAll("\\d+", "#");
    }

    /** The loop goes on to this place of its pass. */
    void at(String place) {
        this.place = place;
        times.clear();
    }

    /** This question here: the second of a kind (of two triggers alike) is another than the first. */
    String key(String kind, String question) {
        String here = place + "|" + kind + "|" + rough(question);
        return here + "|" + times.merge(here, 1, Integer::sum);
    }

    void note(String key, Frame f, List<Integer> picked) {
        choices.put(key, picked.stream().map(f::sign).toList());
        names.put(key, f.written);
    }

    void note(String key, int number) {
        numbers.put(key, number);
    }

    Integer number(String key, int min, int max) {
        Integer n = numbers.get(key);
        return n != null && n >= min && n <= max ? n : null;
    }

    /** The options that are what the pilot chose here the last time; null where it has not been asked, or one is missing. */
    List<Integer> again(String key, Frame f) {
        List<Sign> before = choices.get(key);
        if (before == null) {
            return null;
        }
        List<Sign> now = new ArrayList<>();
        for (int i = 0; i < f.size(); i++) {
            now.add(f.sign(i));
        }
        List<Integer> found = f.hasGroups() ? ofEachGroup(before, now) : new ArrayList<>();
        if (!f.hasGroups()) {
            for (Sign chosen : before) {
                found.add(find(chosen.option, now.stream().map(Sign::option).toList()));
            }
        }
        if (found == null || found.contains(null)) {
            return null;
        }
        JsonObject answer = new JsonObject();
        JsonArray picked = new JsonArray();
        found.forEach(picked::add);
        answer.add("choices", picked);
        if (f.check(answer) != null) {
            return null;
        }
        f.written = names.get(key);
        return found;
    }

    /** For each group there is now, what was chosen for it; a group that is new has to be asked about. */
    private static List<Integer> ofEachGroup(List<Sign> before, List<Sign> now) {
        List<Integer> found = new ArrayList<>();
        List<Mark> groups = now.stream().map(Sign::group).distinct().toList();
        List<Mark> known = before.stream().map(Sign::group).toList();
        for (Mark group : groups) {
            Integer was = find(group, known);
            if (was == null) {
                return null;
            }
            List<Mark> options = now.stream().map(s -> s.group.equals(group) ? s.option : null).toList();
            found.add(find(before.get(was).option, options));
        }
        return found;
    }

    /** Where among these it is: the same object, then what reads the same, then what differs from it only in its numbers. */
    private static Integer find(Mark it, List<Mark> among) {
        if (it.means != null) {
            return only(among, m -> it.means.equals(m.means), false);
        }
        // never another player's card for one's own: only an opponent's Sol Ring may be left to choose
        among = among.stream().map(m -> m != null && Objects.equals(it.whose, m.whose) ? m : null).toList();
        return findCard(it, among);
    }

    private static Integer findCard(Mark it, List<Mark> among) {
        Integer found = only(among, m -> it.id != null && it.id.equals(m.id) && it.rough().equals(m.rough()), false);
        found = found != null ? found : only(among, m -> it.label.equals(m.label), false);
        found = found != null ? found : only(among, m -> it.rough().equals(m.rough()), true);
        return found != null ? found : only(among, m -> it.id != null && it.id.equals(m.id), true);
    }

    /** The first of them, or null where there is none or, if it has to be the only one, another. */
    private static Integer only(List<Mark> among, java.util.function.Predicate<Mark> like, boolean single) {
        Integer first = null;
        for (int i = 0; i < among.size(); i++) {
            if (among.get(i) != null && like.test(among.get(i))) {
                if (first != null) {
                    return null;
                }
                first = i;
                if (!single) {
                    return first;
                }
            }
        }
        return first;
    }
}
