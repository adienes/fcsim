package fcsim.forge;

import forge.card.CardStateName;
import forge.game.GameObject;
import forge.game.ability.AbilityUtils;
import forge.game.card.Card;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.spellability.TargetRestrictions;
import forge.game.trigger.WrappedAbility;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.List;

/** What an ability can be aimed at now. */
final class Targets {
    private Targets() {}

    /** The ability a trigger wraps, or the ability itself. */
    static SpellAbility unwrap(SpellAbility sa) {
        return sa instanceof WrappedAbility wa && wa.getWrappedAbility() != null ? wa.getWrappedAbility() : sa;
    }

    /** Whether some part of the ability (or of the ability a trigger wraps) has targets. */
    static boolean hasAny(SpellAbility sa) {
        for (SpellAbility part = unwrap(sa); part != null; part = part.getSubAbility()) {
            if (part.usesTargeting()) {
                return true;
            }
        }
        return false;
    }

    /**
     * Whether a target can only be a spell or ability on the stack: counterspells, Redirect. "Target spell or permanent"
     * (Venser, Shaper Savant; Sink into Stupor; Jeskai Revelation) can also be a permanent, so it takes the general path,
     * whose candidates include the cards on the stack. Until 2026-12-13 those three were offered only while an
     * opponent's spell was on the stack, and Gandalf's free Sink into Stupor was dropped without a word.
     */
    static boolean onlyOnStack(TargetRestrictions tgt) {
        return tgt != null && tgt.getZone() != null && !tgt.getZone().isEmpty()
                && tgt.getZone().stream().allMatch(z -> z == ZoneType.Stack);
    }

    /** The legal targets of a part on the stack. */
    static List<SpellAbilityStackInstance> onStack(SpellAbility part) {
        List<SpellAbilityStackInstance> out = new ArrayList<>();
        for (SpellAbilityStackInstance si : part.getHostCard().getGame().getStack()) {
            if (si.getSpellAbility() != null && part.canTarget(si.getSpellAbility())) {
                out.add(si);
            }
        }
        return out;
    }

    /**
     * The legal targets of a part of an ability: the spells and abilities on the stack for a part that can target only
     * those (counterspells), else the players and cards Forge lists (which include spells on the stack for "target spell
     * or permanent").
     */
    static List<GameObject> of(SpellAbility part) {
        TargetRestrictions tgt = part.getTargetRestrictions();
        if (tgt == null) {
            return new ArrayList<>();
        }
        List<GameObject> out = new ArrayList<>();
        if (onlyOnStack(tgt)) {
            onStack(part).forEach(si -> out.add(si.getSpellAbility()));
        } else {
            out.addAll(tgt.getAllCandidates(part, false));
        }
        return out;
    }

    /** How many targets a part needs. */
    static int needed(SpellAbility part) {
        TargetRestrictions tgt = part.usesTargeting() ? part.getTargetRestrictions() : null;
        return tgt == null ? 0 : Math.max(0, tgt.getMinTargets(part.getHostCard(), part));
    }

    /**
     * Whether a "you may cast" effect could have the card cast, or the land played, right now: some way of casting it that
     * the effect allows has the targets it needs, and nothing forbids it. Forge finds the last out only as it is cast: under
     * Teferi, Time Raveler nothing can be cast while a spell resolves, and the Thud that Finale of Promise was said to cast
     * came to nothing after its target was chosen (2026-12-26).
     */
    static boolean canCast(Card card, SpellAbility effect, Player by) {
        boolean ownCost = !effect.hasParam("WithoutManaCost") && !effect.hasParam("PlayCost"); // or else no alternative one
        for (SpellAbility spell : AbilityUtils.getSpellsFromPlayEffect(card, by, CardStateName.Original, ownCost, null)) {
            int needed = needed(spell);
            if (spell.isLandAbility() || !spell.isForbidden(by) && (needed == 0 || of(spell).size() >= needed)) {
                return true;
            }
        }
        return false;
    }
}
