package fcsim.forge;

import forge.ai.PlayerControllerAi;
import forge.game.Game;
import forge.game.GameEntity;
import forge.game.ability.ApiType;
import forge.game.card.Card;
import forge.game.combat.Combat;
import forge.game.combat.CombatUtil;
import forge.game.player.DelayedReveal;
import forge.game.player.Player;
import forge.game.player.PlayerActionConfirmMode;
import forge.game.spellability.SpellAbility;
import forge.game.trigger.WrappedAbility;
import forge.util.collect.FCollectionView;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * A seat in a game copy, for the one decision a rollout samples: it answers that decision as the candidate says, once,
 * and is Forge's heuristic AI for everything else. Installed with {@link Player#runWithController} around what asks it:
 * the resolution of a "you may cast" offer (a Play effect) or of an optional trigger, or the declaration of blockers.
 * {@link #consumed} says the decision came up in the copy, {@link #mismatch} that the candidate was not among the copy's
 * options: either way the rollout is not a sample of that candidate.
 */
final class ForcedChoices extends PlayerControllerAi {
    private enum Mode { OFFER, TRIGGER, BLOCKS }

    private final Mode mode;
    /** OFFER: the card to cast from the offer (in the copy), or null to decline it. */
    private final Card offer;
    /** TRIGGER: the answer to "you may". */
    private final boolean answer;
    /** BLOCKS: each blocker (in the copy) and the attacker it blocks. */
    private final Map<Card, Card> blocks;
    private boolean pending = true;
    /** The card picked from an offer, whose cast must go through (Forge's AI may still decline it, see castChosen). */
    private Card castCard;
    boolean consumed;
    boolean mismatch;
    /** OFFER: the candidate's card was picked, and could not be cast (no legal target, say). */
    boolean castFailed;

    private ForcedChoices(Game game, Player p, Mode mode, Card offer, boolean answer, Map<Card, Card> blocks) {
        super(game, p, p.getLobbyPlayer());
        this.mode = mode;
        this.offer = offer;
        this.answer = answer;
        this.blocks = blocks;
    }

    static ForcedChoices offer(Game game, Player p, Card offer) {
        return new ForcedChoices(game, p, Mode.OFFER, offer, false, null);
    }

    static ForcedChoices trigger(Game game, Player p, boolean answer) {
        return new ForcedChoices(game, p, Mode.TRIGGER, null, answer, null);
    }

    static ForcedChoices blocks(Game game, Player p, Map<Card, Card> blocks) {
        return new ForcedChoices(game, p, Mode.BLOCKS, null, false, blocks);
    }

    static boolean isOffer(SpellAbility sa) {
        return sa != null && sa.getApi() == ApiType.Play;
    }

    /**
     * Casts the spell a Play effect offers once a card has been picked: Forge's AI picks a card, then may decline to cast
     * it after all (an optional free cast it does not rate), and the pick is lost. The search pilot casts what it picked,
     * in its game and in a copy alike, with targets chosen as for a cast it must make.
     */
    static boolean castChosen(PlayerControllerAi pc, Player p, Game game, SpellAbility tgtSA) {
        if (!(tgtSA instanceof forge.game.spellability.Spell spell)) {
            return true;
        }
        boolean free = tgtSA.hasParam("WithoutManaCost");
        if (pc.getAi().canPlayFromEffectAI(spell, false, free) != forge.ai.AiPlayDecision.WillPlay) {
            // a cast Forge's AI would not make: its targets as for a cast it must make, and legal ones if it chose none
            if (pc.getAi().canPlayFromEffectAI(spell, true, free) != forge.ai.AiPlayDecision.WillPlay) {
                return false;
            }
            aimWherever(p, tgtSA);
        }
        int before = game.getStack().size();
        // a spell that fails to target goes back where it was, and playStack still says it was played
        return forge.ai.ComputerUtil.playStack(tgtSA, p, game) && game.getStack().size() > before;
    }

    /** Fills the targets a part of a spell still lacks with legal ones: the opponents and theirs first. */
    private static void aimWherever(Player p, SpellAbility sa) {
        for (SpellAbility a = sa; a != null; a = a.getSubAbility()) {
            if (!a.usesTargeting() || a.isTargetNumberValid()) {
                continue;
            }
            try {
                List<GameEntity> options = new ArrayList<>(a.getTargetRestrictions().getAllCandidates(a, false));
                options.sort((x, y) -> Boolean.compare(!theirs(p, x), !theirs(p, y)));
                for (GameEntity e : options) {
                    if (a.isMinTargetChosen()) {
                        break;
                    }
                    if (!a.getTargets().contains(e) && a.canTarget(e)) {
                        a.getTargets().add(e);
                    }
                }
            } catch (RuntimeException ignored) {
                // the cast fails to target, and is counted as not made
            }
        }
    }

    private static boolean theirs(Player p, GameEntity e) {
        return e instanceof Player o ? p.isOpponentOf(o) : e instanceof Card c && p.isOpponentOf(c.getController());
    }

    @Override
    public boolean playSaFromPlayEffect(SpellAbility tgtSA) {
        Card host = tgtSA.getHostCard();
        if (castCard != null && host != null && host.getId() == castCard.getId()) {
            castCard = null;
            boolean cast = castChosen(this, player, getGame(), tgtSA);
            if (!cast && mode == Mode.OFFER) {
                castFailed = true; // the candidate's card cannot be cast in the copy
            }
            return cast;
        }
        return super.playSaFromPlayEffect(tgtSA);
    }

    @Override
    public <T extends GameEntity> T chooseSingleEntityForEffect(FCollectionView<T> optionList, DelayedReveal delayedReveal,
            SpellAbility sa, String title, boolean isOptional, Player targetedPlayer, Map<String, Object> params) {
        if (mode == Mode.TRIGGER && !pending && castCard == null && isOffer(sa)) {
            // after "yes", the offer inside the trigger: the heuristic picks, and what it picks is cast (as in the game,
            // where the search pilot decides that offer and casts what it decides)
            T pick = super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
            if (pick instanceof Card c && !(!isOptional && optionList.size() == 1)) {
                castCard = c;
            }
            return pick;
        }
        if (mode != Mode.OFFER || !pending || !isOffer(sa)) {
            return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
        }
        if (!isOptional && optionList.size() == 1) {
            // a lone card: Forge asks "cast it?" next (confirmAction), where the forced answer is given
            T only = optionList.get(0);
            if (offer != null && only != offer) {
                mismatch = true;
                pending = false;
            }
            return only;
        }
        pending = false;
        consumed = true;
        if (offer == null) {
            if (!isOptional) {
                mismatch = true; // an effect that does not let it decline
                return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, false, targetedPlayer, params);
            }
            return null;
        }
        for (T o : optionList) {
            if (o == offer) {
                castCard = offer;
                return o;
            }
        }
        mismatch = true;
        return super.chooseSingleEntityForEffect(optionList, delayedReveal, sa, title, isOptional, targetedPlayer, params);
    }

    @Override
    public boolean confirmAction(SpellAbility sa, PlayerActionConfirmMode confirmMode, String message, List<String> options,
            Card cardToShow, Map<String, Object> params) {
        if (mode == Mode.OFFER && pending && isOffer(sa)) {
            pending = false;
            consumed = true;
            if (offer != null && cardToShow != null && cardToShow != offer) {
                mismatch = true;
            }
            if (offer != null) {
                castCard = offer;
            }
            return offer != null;
        }
        if (mode == Mode.TRIGGER && !pending && castCard == null && isOffer(sa) && cardToShow != null) {
            boolean yes = super.confirmAction(sa, confirmMode, message, options, cardToShow, params);
            if (yes) {
                castCard = cardToShow;
            }
            return yes;
        }
        return super.confirmAction(sa, confirmMode, message, options, cardToShow, params);
    }

    @Override
    public boolean confirmTrigger(WrappedAbility wrapper) {
        if (mode == Mode.TRIGGER && pending) {
            pending = false;
            consumed = true;
            return answer;
        }
        if (mode == Mode.OFFER && pending) {
            return true; // the offer is made while the trigger resolves: in the game it was already accepted
        }
        return super.confirmTrigger(wrapper);
    }

    @Override
    public void declareBlockers(Player defender, Combat combat) {
        if (mode != Mode.BLOCKS || !pending || !defender.equals(player)) {
            super.declareBlockers(defender, combat);
            return;
        }
        pending = false;
        consumed = true;
        for (Card b : new ArrayList<>(combat.getAllBlockers())) {
            if (b.getController().equals(defender)) {
                combat.undoBlockingAssignment(b);
            }
        }
        for (Map.Entry<Card, Card> e : blocks.entrySet()) {
            if (CombatUtil.canBlock(e.getValue(), e.getKey(), combat)) {
                combat.addBlocker(e.getValue(), e.getKey());
            } else {
                mismatch = true;
            }
        }
    }
}
