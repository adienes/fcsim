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
    /** OFFER: the candidate's card was picked, and its cast is still to come (Forge's AI casts a card picked). */
    private boolean castPending;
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

    @Override
    public boolean playSaFromPlayEffect(SpellAbility tgtSA) {
        Card host = tgtSA.getHostCard();
        boolean forced = castPending && offer != null && host != null && host.getId() == offer.getId();
        boolean cast = super.playSaFromPlayEffect(tgtSA);
        if (forced) {
            castPending = false;
            if (!cast) {
                castFailed = true; // the candidate's card cannot be cast in the copy
            }
        }
        return cast;
    }

    /** The candidate's card is the pick: Forge's AI casts it (PlayerControllerAi.playSaFromPlayEffect). */
    private void pick(Card c) {
        setPlayEffectPick(c);
        castPending = c != null;
    }

    @Override
    public <T extends GameEntity> T chooseSingleEntityForEffect(FCollectionView<T> optionList, DelayedReveal delayedReveal,
            SpellAbility sa, String title, boolean isOptional, Player targetedPlayer, Map<String, Object> params) {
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
            pick(null);
            return null;
        }
        for (T o : optionList) {
            if (o == offer) {
                pick(offer);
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
            pick(offer);
            return offer != null;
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
