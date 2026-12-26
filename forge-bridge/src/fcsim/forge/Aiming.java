package fcsim.forge;

import forge.game.GameEntity;
import forge.game.GameObject;
import forge.game.ability.AbilityUtils;
import forge.game.ability.ApiType;
import forge.game.ability.effects.CharmEffect;
import forge.game.player.Player;
import forge.game.player.PlayerCollection;
import forge.game.player.PlayerController;
import forge.game.spellability.AbilitySub;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.TargetChoices;
import forge.game.spellability.TargetRestrictions;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.function.Predicate;

import static fcsim.forge.Labels.sourceName;
import static fcsim.forge.Labels.spellText;
import static fcsim.forge.StateSerializer.clip;

/** The modes and targets a player chooses for its spells and abilities. */
final class Aiming {
    private final Questions ask;
    private final Payable payable;
    /** Answers with Forge's AI where the pilot does not. */
    private final PlayerController forge;

    Aiming(Questions ask, Payable payable, PlayerController forge) {
        this.ask = ask;
        this.payable = payable;
        this.forge = forge;
    }

    // ---- Modes -------------------------------------------------------------------------------------------------------

    /** The modes a player can choose from and how many: all, where none of them can be paid for. */
    Payable.Modes offered(SpellAbility sa, List<AbilitySub> possible, int min, int num) {
        Payable.Modes all = new Payable.Modes(possible, num);
        if (ask.off() || possible == null) {
            return all;
        }
        Payable.Modes can = payable.modes(sa, possible, min, num);
        return can.modes().isEmpty() ? all : can;
    }

    /** Null: Forge's AI chooses. */
    List<AbilitySub> modes(SpellAbility sa, Payable.Modes offered, int min, boolean mayRepeat) {
        List<AbilitySub> possible = offered.modes();
        if (ask.forced(possible, min) && !mayRepeat) {
            return new ArrayList<>(possible); // "choose both" went to Forge's AI, which chose none, until 2026-12-25: Go Nuts! with teamwork did nothing
        }
        return possible == null || possible.isEmpty() ? null : ask.alwaysAsked("chooseModeForAbility", () -> {
            Frame f = new Frame().ask(sourceName(sa), "Choose modes", null, min, offered.most());
            possible.forEach(mode -> f.option(clip(mode.getDescription(), 240)));
            f.facts.addProperty("repeats", mayRepeat);
            return ask.pick("choose_modes", f, possible);
        });
    }

    // ---- Targets -----------------------------------------------------------------------------------------------------

    /**
     * The targets of one part of an ability. The pilot chooses them unless the legal ones are no more than the part
     * needs; and for an amount divided among them (Ral's -2, Fiery Confluence's damage), how much each one gets.
     * Until 2026-12-16 divided amounts were left to Forge's AI, targets and all. False when there are not enough; null:
     * Forge's AI aims.
     */
    Boolean aim(SpellAbility part) {
        return part == null || !part.usesTargeting() || part.getTargetRestrictions() == null ? null : ask.alwaysAsked("chooseTargetsFor", () -> {
            TargetRestrictions tgt = part.getTargetRestrictions();
            int min = tgt.getMinTargets(part.getHostCard(), part);
            int max = tgt.getMaxTargets(part.getHostCard(), part);
            part.clearTargets(); // and, for a divided amount, works it out
            if (part.isDividedAsYouChoose() && part.getDividedValue() != null) {
                max = Math.min(max, Math.max(1, part.getDividedValue())); // at least one to each target
            }
            List<GameObject> legal = Targets.of(part);
            if (max == 1 && setsThePrice(part)) {
                legal = payable.withTarget(part, legal);
            }
            if (legal.size() < min) {
                return false;
            }
            List<GameObject> picked = legal.size() <= min ? legal : pick(part, "Choose targets", legal, min, max, List.of());
            if (picked == null) {
                return null;
            }
            if (!add(part, picked)) {
                part.clearTargets();
                ask.seat.fellBack("bridge: choose_targets: a target broke a rule across the targets of " + sourceName(part));
                return null;
            }
            if (part.isDividedAsYouChoose() && !picked.isEmpty() && !divide(part, picked, part.getDividedValue())) {
                part.clearTargets();
                return null;
            }
            return true;
        });
    }

    /** Whether what the spell being cast costs depends on this target, the last that it chooses. */
    private boolean setsThePrice(SpellAbility part) {
        return part.getHostCard().equals(ask.underway.casting) && !Targets.hasAny(part.getSubAbility()) && !part.isTrigger()
                && payable.pricedByTarget(part.getRootAbility());
    }

    /** Each was legal alone; a rule across targets (different controllers, names) is checked as they are added. */
    private static boolean add(SpellAbility part, List<GameObject> targets) {
        for (GameObject o : targets) {
            if (!part.canTarget(o)) {
                return false;
            }
            part.getTargets().add(o);
        }
        return true;
    }

    /**
     * The pilot's targets, min to max of the candidates (interchangeable cards grouped), those in `current` marked; in
     * the order chosen. Null when there is no answer (counted).
     */
    private List<GameObject> pick(SpellAbility part, String title, List<GameObject> legal, int min, int max, Collection<GameObject> current) {
        List<List<GameObject>> groups = Alike.groups(legal, ask.player);
        // until 2026-12-19 a triggered ability's targets came with no text (Venser, Shaper Savant: 34 options, no word of what
        // happens to the one chosen)
        Frame f = new Frame().ask(sourceName(part), title, spellText(part), min, max);
        for (List<GameObject> g : groups) {
            ask.labels.targetOption(f, g.get(0));
            if (g.stream().anyMatch(current::contains)) {
                f.option(f.size() - 1).addProperty("current_target", true);
            }
        }
        return ask.pickGrouped("choose_targets", f, groups);
    }

    /**
     * An amount divided among the chosen targets, at least one each (CR 601.2d): the pilot says what each target but the
     * last gets, and the last gets the rest. False when there is no answer (counted).
     */
    private boolean divide(SpellAbility part, List<GameObject> targets, Integer total) {
        if (total == null) {
            return false;
        }
        int left = total;
        for (int i = 0; i < targets.size(); i++) {
            GameObject t = targets.get(i);
            int after = targets.size() - 1 - i;
            Integer amount = left - after;
            if (after > 0 && amount > 1) {
                String what = t instanceof GameEntity ge ? ask.labels.entity(ge) : String.valueOf(t);
                amount = ask.numberIn(sourceName(part), "Divide " + total + ": how much goes to " + what
                        + " (" + left + " left for it and the " + after + " target(s) after it)", spellText(part), 1, amount);
                if (amount == null) {
                    return false;
                }
            }
            part.addDividedAllocation(t, amount);
            left -= amount;
        }
        return true;
    }

    /**
     * The targets of each part of an ability that has none yet: the root, each mode (a part of its own once chosen) and
     * each sub-ability. A part that another player aims ("TargetingPlayer") is that player's to aim. False when a part
     * cannot have the targets it needs.
     */
    boolean aimAll(SpellAbility root) {
        for (SpellAbility part = Targets.unwrap(root); part != null; part = part.getSubAbility()) {
            if (!part.usesTargeting() || !part.getTargets().isEmpty()) {
                continue;
            }
            part.setActivatingPlayer(ask.player);
            PlayerController by = forge;
            if (part.hasParam("TargetingPlayer")) {
                PlayerCollection choosers = AbilityUtils.getDefinedPlayers(part.getHostCard(), part.getParam("TargetingPlayer"), part);
                Player chooser = choosers.size() == 1 ? choosers.get(0)
                        : forge.chooseSingleEntityForEffect(choosers, null, part, "Choose the player who chooses the targets", false, null, null);
                if (chooser == null) {
                    return false;
                }
                part.setTargetingPlayer(chooser);
                by = chooser.getController();
            }
            if (!by.chooseTargetsFor(part)) {
                return false;
            }
        }
        return true;
    }

    /** Readies a trigger that has modes or targets: false when it cannot go on the stack. */
    boolean ready(SpellAbility trigger) {
        return (trigger.getApi() != ApiType.Charm || CharmEffect.makeChoices(trigger)) && aimAll(trigger);
    }

    /** Forgets the targets of an ability: a card's own may keep those of its last use, or of when Forge's AI looked at it. */
    static void reset(SpellAbility root) {
        for (SpellAbility part = Targets.unwrap(root); part != null; part = part.getSubAbility()) {
            if (part.usesTargeting()) {
                part.resetTargets();
            }
        }
    }

    // ---- New targets -------------------------------------------------------------------------------------------------

    /**
     * New targets for one part of a spell or ability, as many as it had (Deflecting Swat, Misdirection, a copy that may
     * choose new targets): the pilot chooses, its current targets marked; an amount divided among them stays divided as
     * it was, in the order the targets are chosen. The targets are set on the part, as Forge expects (it reads them
     * there); until 2026-12-16 they were only returned, so a redirect the pilot chose did not happen. Null when they stay
     * as they are.
     */
    TargetChoices aimAnew(SpellAbility ability, Predicate<GameObject> filter, boolean optional) {
        SpellAbility part = Targets.unwrap(ability);
        if (ask.off() || part == null || !part.usesTargeting() || part.getTargetRestrictions() == null || ask.inLoop("new targets")
                || part.getTargets().size() == 0) {
            return null;
        }
        TargetChoices old = part.getTargets();
        TargetChoices anew = ask.guarded("chooseNewTargetsFor", () -> pickAnew(part, old, filter, optional));
        if (anew == null) {
            part.setTargets(old);
        }
        return anew;
    }

    private TargetChoices pickAnew(SpellAbility part, TargetChoices old, Predicate<GameObject> filter, boolean optional) {
        int n = old.size();
        List<Integer> divided = part.isDividedAsYouChoose() ? new ArrayList<>(old.getDividedValues()) : null;
        part.resetTargets();
        List<GameObject> legal = Targets.of(part);
        if (filter != null) {
            legal.removeIf(filter.negate());
        }
        List<GameObject> current = new ArrayList<>(old);
        if (legal.size() < n || legal.size() == n && legal.containsAll(current)) {
            return null; // no other choice
        }
        String title = (optional ? "Choose the targets (you may keep the current ones)" : "Choose new targets")
                + (divided != null ? "; the amounts stay " + divided + ", in the order you choose them" : "");
        List<GameObject> picked = pick(part, title, legal, n, n, current);
        if (picked == null || picked.size() != n) {
            return null;
        }
        if (!add(part, picked)) {
            ask.seat.fellBack("bridge: new targets: a target broke a rule across the targets of " + sourceName(part));
            return null;
        }
        if (divided != null && divided.size() == n) {
            for (int i = 0; i < n; i++) {
                part.addDividedAllocation(picked.get(i), divided.get(i));
            }
        }
        return part.getTargets();
    }

    /**
     * A copy of a spell that "may choose new targets" (the copies of Narset's Reversal, Alania, Twincast): the pilot
     * chooses the targets of each part of it, a mode of a modal spell and a sub-ability as well, the current ones marked.
     * Until 2026-12-16 Forge's AI chose them, so a pilot could never aim a copy at another of its own spells, as Alania's
     * copy of Narset's Reversal aimed at the original Reversal, the loop that returns Reversal and an extra-turn spell to
     * hand each turn; and later, only the first part of a copy was the pilot's. A copy whose targets another player
     * chooses stays with the AI: then this is false.
     */
    boolean aimCopy(SpellAbility copy) {
        for (SpellAbility part = copy; part != null; part = part.getSubAbility()) {
            if (part.hasParam("TargetingPlayer")) {
                return false;
            }
        }
        if (ask.off() || !Targets.hasAny(copy) || ask.inLoop("a copy's targets")) {
            return false;
        }
        for (SpellAbility part = copy; part != null; part = part.getSubAbility()) {
            if (part.usesTargeting()) {
                aimAnew(part, null, true);
            }
        }
        return true;
    }
}
