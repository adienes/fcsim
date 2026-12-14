/*
 * fcsim overlay of Forge's forge-ai/src/main/java/forge/ai/simulation/GameCopier.java.
 *
 * Base: adienes/forge 06d369b2d5937231612ad4adb371cd804d4eea9d (branch fix/changezone-ai-own-graveyard-exile, on
 * Card-Forge/forge 8826a7c3). The unpatched copy compiles (javac -g --release 17) to bytecode identical to the classes in
 * forge-gui-desktop-2.0.17-SNAPSHOT-jar-with-dependencies.jar built 2026-12-12. Compiled into forge-bridge/build, which
 * comes before the jar on the bridge's classpath, so this class replaces the jar's.
 *
 * Changes, all for copies made after a player has left a multiplayer game (marked "fcsim:" below):
 *  1. Every registered player is mapped, not only the ones still in the game, and a player who has left is marked as
 *     lost in the copy too. Before, the copy brought them back as a living player with no cards (taking turns until an
 *     empty library ended them), and anything still pointing at them (a card they own or control, a combat's
 *     attackable entries) had no counterpart: a NullPointerException in addCard or "Couldn't map" in Combat.
 *  2. Commanders and the players' effect cards (monarch, initiative, ...) are wired to the copy with a lenient map:
 *     Player.copyCommandersToSnapshot and copyEffectCardsToSnapshot already skip a card mapped to null ("Ceased to
 *     exist?"), but were handed find(), which throws. Commander damage dealt by the commander of a player who has
 *     left, and a stale monarch effect card, threw "Couldn't map" and lost the whole copy.
 *  3. copyStack looks up the source card of a stack entry only for the spells it copies. It looked it up for every
 *     entry, so an ability of a card that is gone (a sacrificed Clue or Food token) threw before being dropped.
 *
 * Changes for the search pilot's rollouts, which copy the game at every decision (also marked "fcsim:"):
 *  4. copyStack copies triggered and activated abilities too, not only spells (note 3's entries were dropped): the
 *     ability rebuilt on its source in the copy, or on a copy of what was last known of a source that has ceased to
 *     exist, with its controller, the choices made when it was put on the stack (X, modes, targets, sub-abilities'
 *     included), its triggering objects, costs paid, optional decider, and a delayed trigger's remembered objects.
 *     Spells keep their modes and X too, and a copy of a spell stays a copy. No trigger runs while the stack is put
 *     back. Before, a rollout taken with Gandalf's beginning-of-combat trigger on the stack played on without it.
 *  5. The spells cast this turn are copied (an upstream TODO): every copy started the turn with none cast.
 *  6. Effect cards (and emblems) keep their triggers, replacement effects, SVars and choices: Surge to Victory's damage
 *     trigger and the monarch's end-step draw were lost in every copy, and Kaza, Roil Chaser's cost reduction was 0.
 *     The chosen number of any card is copied (it was not).
 *  7. Cards in exile keep what exiled them ("exiled with", an upstream TODO, and "exiled by"), and an effect keeps its
 *     source as the effect saw it: the mapped card, or a last-known copy of it in the face the original showed. An
 *     adventure card in exile was no longer on its adventure in a copy, and the cards Flameshape exiles face down could
 *     not be played there: GameSimulator finds a play by its description, which names the effect's source, "by
 *     Flameshape (6)" in the game and "by Gandalf, Goblins' Bane (6)" in the copy. Every such play failed in every
 *     rollout, so the search never chose one. A card keeps the list of cards it exiled (Maralen, Fae Ascendant casts
 *     "from among cards exiled with" it), and a source no longer in the game (a copy of Apex of Power cast by Mizzix's
 *     Mastery) gets a stand-in made in the copy: the effect named nothing there, and its cards could not be cast.
 *  8. Pending extra turns are copied. PhaseHandler keeps them in a private stack with no accessor, read here by
 *     reflection; the copy had none, so a rollout begun after Time Warp resolved never took the turn and the copy's
 *     players showed no extra turn coming. Each turn keeps its player; delayed triggers tied to an extra turn and its
 *     skip-untap ability are not copied (none of the decks tested here has one).
 */
package forge.ai.simulation;

import com.google.common.collect.*;
import forge.LobbyPlayer;
import forge.ai.AIOption;
import forge.ai.LobbyPlayerAi;
import forge.card.CardRarity;
import forge.card.CardRules;
import forge.card.CardType;
import forge.card.CardStateName;
import forge.game.*;
import forge.game.ability.AbilityFactory;
import forge.game.ability.AbilityKey;
import forge.game.ability.effects.CharmEffect;
import forge.game.ability.effects.DetachedCardEffect;
import forge.game.card.*;
import forge.game.card.token.TokenInfo;
import forge.game.combat.Combat;
import forge.game.mana.Mana;
import forge.game.phase.PhaseHandler;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.player.RegisteredPlayer;
import forge.game.replacement.ReplacementEffect;
import forge.game.spellability.SpellAbility;
import forge.game.spellability.SpellAbilityStackInstance;
import forge.game.staticability.StaticAbility;
import forge.game.trigger.Trigger;
import forge.game.trigger.TriggerType;
import forge.game.trigger.WrappedAbility;
import forge.game.zone.PlayerZoneBattlefield;
import forge.game.zone.Zone;
import forge.game.zone.ZoneType;
import forge.item.PaperCard;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

public class GameCopier {
    private static final ZoneType[] ZONES = new ZoneType[] {
        ZoneType.Battlefield,
        ZoneType.Hand,
        ZoneType.Graveyard,
        ZoneType.Library,
        ZoneType.Exile,
        ZoneType.Stack,
        ZoneType.Command,
    };

    private Game origGame;
    private BiMap<Player, Player> playerMap = HashBiMap.create();
    private BiMap<Card, Card> cardMap = HashBiMap.create();
    private CopiedGameObjectMap gameObjectMap;
    private GameSnapshot snapshot = null;
    /** Copy the spells on the stack too (see {@link GameSimulator#COPY_STACK}); decided per copier. */
    private boolean copyStack = GameSimulator.COPY_STACK;
    private final Map<SpellAbility, SpellAbility> stackMap = new HashMap<>();

    public GameCopier(Game origGame) {
        this.origGame = origGame;
        if (origGame.EXPERIMENTAL_RESTORE_SNAPSHOT) {
            this.snapshot = new GameSnapshot(origGame);
        }
    }

    /** Makes {@link #makeCopy} copy the spells on the stack, so that a decision with a spell on the stack can be simulated. */
    public GameCopier withStack(final boolean copy) {
        this.copyStack = copy;
        return this;
    }

    public Game getOriginalGame() {
        return origGame;
    }

    /**
     * Cuts every link to the game this copy was made from (and the maps between the two). Only the copied game stays
     * alive. For search nodes that are kept for a long time; after this {@link #find} and {@link #reverseFind} find
     * nothing, and {@link #makeCopy} must not be called again.
     */
    public void release() {
        if (gameObjectMap != null) {
            releasedGame = gameObjectMap.getGame();
        }
        origGame = null;
        playerMap = HashBiMap.create();
        cardMap = HashBiMap.create();
        stackMap.clear();
        gameObjectMap = null;
        snapshot = null;
    }

    private Game releasedGame;

    public Game getCopiedGame() {
        return gameObjectMap != null ? gameObjectMap.getGame() : releasedGame;
    }

    public Game makeCopy() {
        return makeCopy(null, null);
    }
    public Game makeCopy(PhaseType advanceToPhase, Player aiPlayer) {
        if (origGame.EXPERIMENTAL_RESTORE_SNAPSHOT) {
            // How do we advance to phase when using restores?
            return snapshot.makeCopy();
        }

        List<RegisteredPlayer> origPlayers = origGame.getMatch().getPlayers();
        List<RegisteredPlayer> newPlayers = new ArrayList<>();
        for (RegisteredPlayer p : origPlayers) {
            newPlayers.add(clonePlayer(p));
        }

        GameRules currentRules = origGame.getRules();
        Match newMatch = new Match(currentRules, newPlayers, origGame.getView().getTitle());
        Game newGame = new Game(newPlayers, currentRules, newMatch);
        newGame.markAsSimulationCopy();
        newGame.setNoGUIUser();
        newGame.dangerouslySetTimestamp(origGame.getTimestamp());

        // fcsim: every registered player, those who have left the game too (marked lost below)
        for (int i = 0; i < origGame.getRegisteredPlayers().size(); i++) {
            Player origPlayer = origGame.getRegisteredPlayers().get(i);
            Player newPlayer = newGame.getPlayer(origPlayer.getId());
            newPlayer.setTeam(origPlayer.getTeam());
            newPlayer.setLife(origPlayer.getLife(), null);
            newPlayer.setLifeLostLastTurn(origPlayer.getLifeLostLastTurn());
            newPlayer.setLifeLostThisTurn(origPlayer.getLifeLostThisTurn());
            newPlayer.setLifeGainedThisTurn(origPlayer.getLifeGainedThisTurn());
            newPlayer.setCommitedCrimeThisTurn(origPlayer.getCommittedCrimeThisTurn());
            newPlayer.setDilemmasFacedThisTurn(origPlayer.getDilemmasFacedThisTurn());
            newPlayer.setLifeStartedThisTurnWith(origPlayer.getLifeStartedThisTurnWith());
            newPlayer.setDamageReceivedThisTurn(origPlayer.getDamageReceivedThisTurn());
            newPlayer.setLandsPlayedThisTurn(origPlayer.getLandsPlayedThisTurn());
            newPlayer.setCounters(HashMultiset.create(origPlayer.getCounters()));
            newPlayer.setSpeed(origPlayer.getSpeed());
            // Blessing state travels with the copied command-zone effect card
            // (wired via copyEffectCardsToSnapshot below); calling setBlessing
            // here would create a second effect card the zone copy duplicates.
            newPlayer.setDescended(origPlayer.getDescended());
            newPlayer.setLibrarySearched(origPlayer.getLibrarySearched());
            newPlayer.setSpellsCastLastTurn(origPlayer.getSpellsCastLastTurn());
            for (int j = 0; j < origPlayer.getSpellsCastThisTurn(); j++) {
                newPlayer.addSpellCastThisTurn();
            }
            newPlayer.setMaxHandSize(origPlayer.getMaxHandSize());
            newPlayer.setUnlimitedHandSize(origPlayer.isUnlimitedHandSize());
            newPlayer.setCrankCounter(origPlayer.getCrankCounter());
            // TODO creatureAttackedThisTurn
            for (Mana m : origPlayer.getManaPool()) {
                newPlayer.getManaPool().addManaNoEvent(m);
            }
            playerMap.put(origPlayer, newPlayer);
        }
        // fcsim: a player who has left the game stays out of it in the copy. Done while the copy has no cards, so
        // leaving moves nothing and triggers nothing.
        for (Player origPlayer : origGame.getRegisteredPlayers()) {
            if (origPlayer.isInGame()) {
                continue;
            }
            Player newPlayer = playerMap.get(origPlayer);
            final forge.game.player.PlayerOutcome out = origPlayer.getOutcome();
            if (out.lossState == null || !newPlayer.loseConditionMet(out.lossState, out.loseConditionSpell)) {
                newPlayer.concede();
            }
            newGame.onPlayerLost(newPlayer);
        }

        PhaseHandler origPhaseHandler = origGame.getPhaseHandler();
        Player newPlayerTurn = playerMap.get(origPhaseHandler.getPlayerTurn());
        newGame.getPhaseHandler().devModeSet(origPhaseHandler.getPhase(), newPlayerTurn, origPhaseHandler.getTurn());
        copyExtraTurns(origPhaseHandler, newGame);  // fcsim: note 8
        newGame.getTriggerHandler().suppressMode(TriggerType.ChangesZone);
        for (Player p : newGame.getPlayers()) {
            ((PlayerZoneBattlefield) p.getZone(ZoneType.Battlefield)).setTriggers(false);
        }

        copyGameState(newGame, aiPlayer);

        // fcsim: what the copy does not have (the commander of a player who has left, a stale effect card) maps to
        // null, which these methods skip, instead of throwing
        final IEntityMap orNull = lenientMap(newGame);
        for (Player origPlayer : playerMap.keySet()) {
            Player newPlayer = playerMap.get(origPlayer);
            if (origPlayer.isInGame()) {
                origPlayer.copyCommandersToSnapshot(newPlayer, c -> (Card) orNull.map(c));
                origPlayer.copyKnownTopCardToSnapshot(newPlayer, gameObjectMap::map);
                origPlayer.copyEffectCardsToSnapshot(newPlayer, c -> (Card) orNull.map(c));
            }
            ((PlayerZoneBattlefield) newPlayer.getZone(ZoneType.Battlefield)).setTriggers(true);
        }
        newGame.getTriggerHandler().clearSuppression(TriggerType.ChangesZone);

        for (Map.Entry<Card, Card> entry : cardMap.entrySet()) {
            Card origCard = entry.getKey();
            Card c = entry.getValue();
            if (origCard.hasRemembered()) {
                for (Object o : origCard.getRemembered()) {
                    if (o instanceof GameObject) {
                        // Sometimes, a spell can "remember" a token card that's not in any zone
                        // (and thus wouldn't have been copied) - for example Swords to Plowshares
                        // remembering its target for LKI. Skip these to not crash in find().
                        if (o instanceof Card && ((Card)o).getZone() == null) {
                           continue;
                        }
                        // The same for an ability (a spell remembering itself or the ability that created it): the copy of
                        // the stack is only made below, so there is nothing to map it to yet.
                        if (o instanceof SpellAbility) {
                            continue;
                        }
                        c.addRemembered(find((GameObject) o));
                    } else {
                        System.err.println(c + " Remembered: " + o + "/" + o.getClass());
                        c.addRemembered(o);
                    }
                }
            }
            for (SpellAbility sa : c.getSpellAbilities()) {
                Player activatingPlayer = sa.getActivatingPlayer();
                if (activatingPlayer != null && activatingPlayer.getGame() != newGame) {
                    sa.setActivatingPlayer(gameObjectMap.map(activatingPlayer));
                }
            }
        }

        // Undo effects first before calculating them below, to avoid them applying twice.
        // The effects hold the card they came from as it was when the state was last checked, and GameAction checks
        // with the copies a zone change made ("TODO filter out old copies from zone change"): such a source is a
        // different object than the card in the zone, with the same id. Find it by id too, and skip an effect whose
        // card is no longer in the game at all, there is nothing to undo for it in the copy.
        final IEntityMap lenient = lenientMap(newGame);
        for (StaticEffect effect : origGame.getStaticEffects().getEffects()) {
            if (lenient.map(effect.getSource()) != null) {
                effect.removeMapped(lenient);
            }
        }

        if (origPhaseHandler.getCombat() != null) {
            newGame.getPhaseHandler().setCombat(new Combat(origPhaseHandler.getCombat(), gameObjectMap));
        }

        newGame.getAction().checkStateEffects(true); //ensure state based effects and triggers are updated
        newGame.getTriggerHandler().resetActiveTriggers();

        // The combat was copied while continuous effects were still undone, so a card that is not a creature right now
        // (a god without devotion) was listed as a possible attacker. Rebuild the constraints now they are applied.
        if (newGame.getPhaseHandler().getCombat() != null) {
            newGame.getPhaseHandler().getCombat().refreshAttackConstraints();
        }

        if (copyStack)
            copyStack(origGame, newGame, gameObjectMap);

        // fcsim: the spells cast this turn, which "the first instant each turn", storm and the like count
        copyCastThisTurn(newGame);

        if (advanceToPhase != null) {
            newGame.getPhaseHandler().devAdvanceToPhase(advanceToPhase, () -> GameSimulator.resolveStack(newGame, aiPlayer.getWeakestOpponent()));
        }

        return newGame;
    }

    /** fcsim: what the stack copy did with the last copy's entries, for a caller's statistics. */
    private int stackEntriesCopied;
    private int stackEntriesDropped;
    private String lastStackDropReason;

    public int getStackEntriesCopied() {
        return stackEntriesCopied;
    }

    public int getStackEntriesDropped() {
        return stackEntriesDropped;
    }

    public String getLastStackDropReason() {
        return lastStackDropReason;
    }

    private void copyStack(Game origGame, Game newGame, IEntityMap map) {
        // The stack is listed from the top; copy it from the bottom up, because a spell that targets another spell
        // (a counterspell) can only be pointed at the copy of that spell once the copy exists.
        final List<SpellAbilityStackInstance> entries = new ArrayList<>();
        for (SpellAbilityStackInstance origEntry : origGame.getStack()) {
            entries.add(origEntry);
        }
        Collections.reverse(entries);
        // fcsim: putting an entry back on the stack is not casting or activating it again, so no cast, copy or
        // becomes-target triggers run (a spell on the stack made Talrand a second Drake and fired ward again in every
        // copy). The entry keeps its stack id, which also keeps MagicStack from treating it as a fresh activation.
        newGame.getTriggerHandler().setSuppressAllTriggers(true);
        try {
            for (SpellAbilityStackInstance origEntry : entries) {
                SpellAbility origSa = origEntry.getSpellAbility();
                SpellAbility newSa;
                try {
                    newSa = origSa.isSpell() ? copySpellEntry(origSa, map, newGame) : copyAbilityEntry(origSa, newGame);
                } catch (final RuntimeException e) {
                    // something the copy does not have (a target that left the game): leave this entry out rather than
                    // lose the whole copy
                    lastStackDropReason = e.toString();
                    newSa = null;
                }
                if (newSa == null) {
                    stackEntriesDropped++;
                    if (origSa.isSpell()) {
                        // its card would sit in the stack zone with nothing on the stack to resolve it, and with no
                        // cast ability, which Game.onPlayerLost reads (a NullPointerException in rollouts)
                        final Card orphan = cardMap.get(origSa.getHostCard());
                        if (orphan != null && orphan.isInZone(ZoneType.Stack)) {
                            newGame.getStackZone().remove(orphan);
                        }
                    }
                    continue;
                }
                newGame.getStack().add(newSa, new SpellAbilityStackInstance(newSa, origEntry.getId()));
                stackMap.put(origSa, newSa);
                stackEntriesCopied++;
            }
        } finally {
            newGame.getTriggerHandler().setSuppressAllTriggers(false);
        }
    }

    /**
     * fcsim: a spell on the stack as it was cast: its card's own ability with the choices made when it was cast (X,
     * optional costs, modes, which are chained as when cast) and its targets, sub-abilities' included. A copy of a spell
     * stays a copy (it ceases to exist when it resolves). Before, only the first ability's targets were kept: a modal
     * spell resolved with no mode and an X spell with X=0.
     */
    private SpellAbility copySpellEntry(SpellAbility origSa, IEntityMap map, Game newGame) {
        final Card origHost = origSa.getHostCard();
        final Card newCard = map.map(origHost);
        if (origHost.isCopiedSpell()) {
            newCard.setGamePieceType(origHost.getGamePieceType());
        }
        final Player activator = map.map(origSa.getActivatingPlayer());
        SpellAbility newSa = findSAInCard(origSa, newCard);
        if (newSa != null) {
            newSa.setActivatingPlayer(activator);
            newSa = withChoices(origSa, newSa, activator);
            if (newSa == null) {
                return null;
            }
            newSa.setCopied(origSa.isCopied());
            SpellAbilityChoiceCopier.copyTargets(origSa, newSa, this::findOnStack);
        } else {
            // cast in a way the card's own abilities do not describe (without paying its mana cost, evoked, its modes
            // in the description): the spell itself, copied onto the card
            newSa = deepCopy(origSa, newCard, activator);
            wireTo(origSa, newSa, newGame);
        }
        // as casting it sets them: what resolving it, or its controller leaving the game, reads from the card
        newCard.setCastSA(newSa);
        final Zone from = origHost.getCastFrom();
        final Player fromOwner = from == null || from.getPlayer() == null ? null : playerMap.get(from.getPlayer());
        if (fromOwner != null) {
            newCard.setCastFrom(fromOwner.getZone(from.getZoneType()));
        }
        return newSa;
    }

    /**
     * fcsim: a triggered or activated ability on the stack. Its source is the card in the copy (by identity, then by id:
     * a card that changed zones is a new object with the same id), or, when the source has ceased to exist (a sacrificed
     * token), a copy rebuilt from what was last known of it, as the original game's ability still holds it. A triggered
     * ability is made as TriggerHandler makes one, from the source's own trigger, with the triggering objects, the
     * optional decider, the modes, X and targets of the original; an activated one as MagicStack copies an activation.
     * When the source in the copy has no such trigger or ability (a delayed trigger, an ability granted by an effect that
     * has ended), the original ability is copied onto it, as CardFactory.getCopiedTriggeredAbility copies a trigger.
     */
    private SpellAbility copyAbilityEntry(SpellAbility origSa, Game newGame) {
        final Card newHost = hostInCopy(origSa.getHostCard(), newGame);
        final Player activator = playerMap.get(origSa.getActivatingPlayer());
        if (newHost == null || activator == null) {
            lastStackDropReason = "no source or controller for " + origSa;
            return null;
        }
        if (origSa instanceof WrappedAbility wrapped) {
            return copyTriggered(wrapped, newHost, activator, newGame);
        }
        if (origSa.isWrapper() || origSa.isTrigger()) {
            lastStackDropReason = "unknown kind of triggered ability: " + origSa;
            return null;
        }
        final SpellAbility own = findSAInCard(origSa, newHost);
        SpellAbility newSa;
        if (own != null) {
            newSa = own.copy(newHost, activator, false, true);
            newSa.setOriginalAbility(own);
            newSa = withChoices(origSa, newSa, activator);
            if (newSa == null) {
                return null;
            }
        } else {
            newSa = deepCopy(origSa, newHost, activator);
        }
        wireTo(origSa, newSa, newGame);
        return newSa;
    }

    private SpellAbility copyTriggered(WrappedAbility wrapped, Card newHost, Player activator, Game newGame) {
        final Trigger origTrig = wrapped.getTrigger();
        final SpellAbility origInner = wrapped.getWrappedAbility();
        Trigger trig = null;
        for (final Trigger t : newHost.getTriggers()) {
            if (t.getMode() == origTrig.getMode() && t.getMapParams().equals(origTrig.getMapParams())) {
                trig = t;
                break;
            }
        }
        SpellAbility inner = null;
        if (trig != null) {
            SpellAbility base = trig.getOverridingAbility();
            if (base == null && trig.hasParam("Execute") && newHost.getCurrentState().hasSVar(trig.getParam("Execute"))) {
                base = AbilityFactory.getAbility(newHost, trig.getParam("Execute"));
                trig.setOverridingAbility(base);
            }
            if (base != null) {
                inner = base.copy(newHost, activator, false, true);
                inner = withChoices(origInner, inner, activator);
                if (inner == null) {
                    return null;
                }
            }
        }
        if (inner == null) {
            if (trig == null) {
                trig = origTrig.copy(newHost, true);
                if (!remapTriggerRemembered(origTrig, trig, newGame)) {
                    lastStackDropReason = "remembered objects of " + origTrig + " not in the copy";
                    return null;
                }
            }
            inner = deepCopy(origInner, newHost, activator);
        }
        inner.setTrigger(trig);
        inner.setOptionalTrigger(origInner.isOptionalTrigger());
        wireTo(origInner, inner, newGame);
        final Player decider = wrapped.getDecider() == null ? null : playerMap.get(wrapped.getDecider());
        final WrappedAbility copy = new WrappedAbility(trig, inner, decider);
        copy.setStackDescription(wrapped.getStackDescription());
        return copy;
    }

    /** The original ability itself, copied onto the new source; what it holds of the original game is rewired by wireTo. */
    private static SpellAbility deepCopy(SpellAbility origSa, Card newHost, Player activator) {
        final SpellAbility copy = origSa.copy(newHost, activator, false, true);
        // the mana that paid for it belongs to the original game, and putting it on the stack applies that mana's
        // effects again (to the original's mana abilities)
        copy.getPayingMana().clear();
        return copy;
    }

    /** The choices made when the ability was cast or activated, or null if a chosen mode is not on the copy. */
    private SpellAbility withChoices(SpellAbility origSa, SpellAbility newSa, Player activator) {
        final SpellAbility chosen = SpellAbilityChoiceCopier.copyCastChoices(origSa, newSa, activator);
        if (chosen == null) {
            lastStackDropReason = "a chosen mode of " + origSa + " is not on the copy";
            return null;
        }
        if (chosen.getChosenList() != null && chosen.getSubAbility() == null) {
            // as CharmEffect does when the modes are chosen
            CharmEffect.chainAbilities(chosen, new ArrayList<>(chosen.getChosenList()));
        }
        return chosen;
    }

    /** Points what an ability holds of the original game at the copy: targets, triggering objects, costs paid, last state. */
    private void wireTo(SpellAbility origSa, SpellAbility newSa, Game newGame) {
        SpellAbilityChoiceCopier.copyTargets(origSa, newSa, this::findOnStack);
        final Map<AbilityKey, Object> objects = AbilityKey.newMap();
        for (final Map.Entry<AbilityKey, Object> e : origSa.getTriggeringObjects().entrySet()) {
            final Object mapped = mapHeld(e.getValue(), newGame);
            if (mapped != null) {
                objects.put(e.getKey(), mapped);
            }
        }
        newSa.setTriggeringObjects(objects);
        final TreeBasedTable<String, Boolean, CardCollection> paid = TreeBasedTable.create();
        for (final Table.Cell<String, Boolean, CardCollection> cell : origSa.getPaidHash().cellSet()) {
            paid.put(cell.getRowKey(), cell.getColumnKey(), (CardCollection) mapHeld(cell.getValue(), newGame));
        }
        newSa.setPaidHash(paid);
        if (origSa.getLastStateBattlefield() != null) {
            newSa.setLastStateBattlefield((CardCollection) mapHeld(origSa.getLastStateBattlefield(), newGame));
        }
        if (origSa.getLastStateGraveyard() != null) {
            newSa.setLastStateGraveyard((CardCollection) mapHeld(origSa.getLastStateGraveyard(), newGame));
        }
        newSa.setStackDescription(origSa.getStackDescription());
    }

    /**
     * What an ability holds (a triggering object, a cost paid, a remembered object) as the copy has it: cards and
     * players mapped, spells and abilities on the stack mapped to their copies, collections element by element, and
     * plain values (numbers, names, enums) as they are. Null for anything else, which the caller leaves out.
     */
    private Object mapHeld(Object o, Game newGame) {
        if (o == null) {
            return null;
        }
        if (o instanceof Card c) {
            return hostInCopy(c, newGame);
        }
        if (o instanceof Player p) {
            return playerMap.get(p);
        }
        if (o instanceof SpellAbility sa) {
            return stackMap.get(sa);
        }
        if (o instanceof CardCollectionView cards) {
            final CardCollection out = new CardCollection();
            for (final Card c : cards) {
                final Card m = hostInCopy(c, newGame);
                if (m != null) {
                    out.add(m);
                }
            }
            return out;
        }
        if (o instanceof Iterable<?> items) {
            final List<Object> out = new ArrayList<>();
            for (final Object item : items) {
                final Object m = mapHeld(item, newGame);
                if (m != null) {
                    out.add(m);
                }
            }
            return out;
        }
        if (o instanceof Number || o instanceof String || o instanceof Boolean || o instanceof Enum<?>) {
            return o;
        }
        return null;
    }

    /** A card as the copy has it: the same object's copy, the card with its id, or a copy rebuilt from what was last known of it. */
    private Card hostInCopy(Card c, Game newGame) {
        final Card same = cardMap.get(c);
        if (same != null) {
            return same;
        }
        final Card byId = newGame.findById(c.getId());
        if (byId != null) {
            return byId;
        }
        final Player owner = playerMap.get(c.getOwner());
        if (owner == null) {
            return null;
        }
        // ceased to exist (a token) or never in a zone (a last-known copy): rebuilt, in no zone, as copyLeftThisTurn does
        final Card lki = CardCopyService.getLKICopy(createCardCopy(newGame, owner, c, null));
        final Player controller = c.getController() == null ? null : playerMap.get(c.getController());
        if (controller != null && !controller.equals(lki.getController())) {
            lki.setController(controller, lki.getGameTimestamp());
        }
        return lki;
    }

    /** A target as the copy has it, a spell or ability on the stack included; throws for one the copy does not have. */
    private GameObject findOnStack(GameObject o) {
        if (o instanceof SpellAbility) {
            final SpellAbility m = stackMap.get(o);
            if (m == null) {
                throw new RuntimeException("Couldn't map target " + o);
            }
            return m;
        }
        return find(o);
    }

    /**
     * A delayed or reflexive trigger copied onto a new source shares its list of remembered objects with the original
     * (Trigger.copy is a shallow clone): give the copy its own list, mapped, so resolving it in the copy cannot reach
     * the original game. False if an object cannot be mapped.
     */
    private boolean remapTriggerRemembered(Trigger origTrig, Trigger copy, Game newGame) {
        final List<Object> mapped = new ArrayList<>();
        for (final Object o : origTrig.getTriggerRemembered()) {
            final Object m = mapHeld(o, newGame);
            if (m == null) {
                return false;
            }
            mapped.add(m);
        }
        try {
            final java.lang.reflect.Field f = Trigger.class.getDeclaredField("triggerRemembered");
            f.setAccessible(true);
            f.set(copy, mapped);
            return true;
        } catch (final ReflectiveOperationException | RuntimeException e) {
            return origTrig.getTriggerRemembered().isEmpty();
        }
    }

    /**
     * fcsim: the spells cast this turn (MagicStack's thisTurnCast), from which Player.getSpellsCastThisTurn counts.
     * Before, a copy had none (an upstream TODO), so in every rollout the next instant was "the first this turn" again
     * (Alania, Divergent Storm copied it again) and storm counted from zero. Each is the original's history entry on its
     * card in the copy; history is a refinement, so an entry that cannot be rebuilt is left out.
     */
    private void copyCastThisTurn(Game newGame) {
        final List<SpellAbility> cast = newGame.getStack().getSpellsCastThisTurn();
        cast.clear();
        for (final SpellAbility o : origGame.getStack().getSpellsCastThisTurn()) {
            try {
                final Card host = hostInCopy(o.getHostCard(), newGame);
                final Player p = playerMap.get(o.getActivatingPlayer());
                if (host != null && p != null) {
                    cast.add(o.copy(host, p, true));
                }
            } catch (final RuntimeException e) {
                // left out
            }
        }
    }

    private RegisteredPlayer clonePlayer(RegisteredPlayer p) {
        RegisteredPlayer clone = new RegisteredPlayer(p.getDeck());
        LobbyPlayer lp = p.getPlayer();
        if (!(lp instanceof LobbyPlayerAi)) {
            // TODO should probably also override them if they're normal AI
            lp = new LobbyPlayerAi(p.getPlayer().getName(), Sets.newHashSet(AIOption.USE_FULL_SIMULATION));
        }
        clone.setPlayer(lp);
        return clone;
    }

    private void copyGameState(Game newGame, Player aiPlayer) {
        // Copied cards keep their original ids (id order is AI-visible via
        // Card.compareTo and id-keyed collections; renumbering makes forked
        // games deterministically diverge from the mainline). Sync the fresh-id
        // counters first so ids created during or after the copy cannot collide.
        newGame.dangerouslySyncCardIdCounters(origGame);
        newGame.EXPERIMENTAL_RESTORE_SNAPSHOT = origGame.EXPERIMENTAL_RESTORE_SNAPSHOT;
        newGame.AI_TIMEOUT = origGame.AI_TIMEOUT;
        newGame.setAge(origGame.getAge());

        // TODO countersAddedThisTurn

        if (origGame.getStartingPlayer() != null) {
            newGame.setStartingPlayer(playerMap.get(origGame.getStartingPlayer()));
        }
        if (origGame.getMonarch() != null) {
            newGame.setMonarch(playerMap.get(origGame.getMonarch()));
        }
        if (origGame.getMonarchBeginTurn() != null) {
            newGame.setMonarchBeginTurn(playerMap.get(origGame.getMonarchBeginTurn()));
        }
        if (origGame.getHasInitiative() != null) {
            newGame.setHasInitiative(playerMap.get(origGame.getHasInitiative()));
        }
        if (origGame.getDayTime() != null) {
            newGame.setDayTime(origGame.getDayTime());
        }

        final CardCollectionView battlefield = origGame.getCardsIncludePhasingIn(ZoneType.Battlefield);
        for (ZoneType zone : ZONES) {
            final CardCollectionView cards = zone == ZoneType.Battlefield ? battlefield : origGame.getCardsIn(zone);
            for (Card card : cards) {
                addCard(newGame, zone, card, aiPlayer);
            }
            // TODO CardsAddedThisTurn is now messed up
        }
        gameObjectMap = new CopiedGameObjectMap(newGame);

        for (Card card : battlefield) {
            Card otherCard = cardMap.get(card);
            otherCard.setGameTimestamp(card.getGameTimestamp());
            otherCard.setLayerTimestamp(card.getLayerTimestamp());
            otherCard.setSickness(card.hasSickness());
            otherCard.setState(card.getCurrentStateName(), false);
            if (card.isAttachedToEntity()) {
                final GameEntity host = card.getEntityAttachedTo();
                // A phased-out attachment can still point to a token that ceased to exist.
                final GameEntity copiedHost = card.isPhasedOut() && host instanceof Card
                        ? cardMap.get(host) : gameObjectMap.map(host);
                if (copiedHost != null) {
                    otherCard.setEntityAttachedTo(copiedHost);
                    copiedHost.addAttachedCard(otherCard);
                }
            }
            if (card.getCrewedByThisTurn() != null) {
                otherCard.setCrewedByThisTurn(card.getCrewedByThisTurn());
            }
            if (card.getCloneOrigin() != null) {
                otherCard.setCloneOrigin(cardMap.get(card.getCloneOrigin()));
            }
            if (card.getHaunting() != null) {
                otherCard.setHaunting(cardMap.get(card.getHaunting()));
            }
            if (card.getSaddledByThisTurn() != null) {
                otherCard.setSaddledByThisTurn(card.getSaddledByThisTurn());
            }
            if (card.isPaired()) {
                otherCard.setPairedWith(cardMap.get(card.getPairedWith()));
            }
            if (card.getCopiedPermanent() != null) {
                // TODO would it be safe to simply reuse the prototype?
                otherCard.setCopiedPermanent(new CardCopyService(card.getCopiedPermanent()).copyCard(false));
            }
            // TODO: Verify that the above relationships are preserved bi-directionally or not.
        }

        for (Card card : origGame.getCardsIn(ZoneType.Command)) {
            Card otherCard = cardMap.get(card);
            if (card.getEffectSource() != null) {
                // this matters for correct MayPlay matching
                // fcsim: as the effect saw its source (note 7)
                otherCard.setEffectSource(mapAsSeen(card.getEffectSource(), newGame));
            }
        }
        // fcsim: which card exiled each exiled card, and who (note 7): an adventure card on its adventure, and the cards
        // "exiled with" a card that lets its owner play them.
        for (Card card : origGame.getCardsIn(ZoneType.Exile)) {
            Card otherCard = cardMap.get(card);
            if (otherCard == null) {
                continue;
            }
            if (card.getExiledWith() != null) {
                Card with = mapAsSeen(card.getExiledWith(), newGame);
                if (with != null) {
                    otherCard.setExiledWith(with);
                }
            }
            if (card.getExiledBy() != null && playerMap.containsKey(card.getExiledBy())) {
                otherCard.setExiledBy(playerMap.get(card.getExiledBy()));
            }
        }
        // and the other side of it: the cards each card has exiled ("cards exiled with Maralen")
        for (Map.Entry<Card, Card> entry : cardMap.entrySet()) {
            if (entry.getKey().hasExiledCard()) {
                for (Card exiled : entry.getKey().getExiledCards()) {
                    Card c = cardMap.get(exiled);
                    if (c != null) {
                        entry.getValue().addExiledCard(c);
                    }
                }
            }
        }

        // Planechase: the planes sit in the command zone, but which of them are face up is a field of the game
        if (origGame.getActivePlanes() != null) {
            final List<Card> planes = new ArrayList<>();
            for (Card plane : origGame.getActivePlanes()) {
                planes.add(plane == null ? null : cardMap.get(plane));
            }
            newGame.setActivePlanes(planes);
        }

        copyLeftThisTurn(newGame, aiPlayer);
    }

    /**
     * What left the battlefield and the graveyard this turn: revolt (Fatal Push, Narnam Renegade), morbid and the like
     * read it. Without it a play that depends on it is judged in a game where nothing has happened this turn.
     */
    private void copyLeftThisTurn(Game newGame, Player aiPlayer) {
        for (int pass = 0; pass < 2; pass++) {
            final List<Card> origList = pass == 0 ? origGame.getLeftBattlefieldThisTurn() : origGame.getLeftGraveyardThisTurn();
            for (Card lki : new ArrayList<>(origList)) {
                try {
                    final Card now = origGame.findById(lki.getId());
                    Card base = now == null ? null : cardMap.get(now);
                    if (base == null) {
                        // a token (it ceased to exist): rebuild it from the last known information
                        final Player owner = playerMap.get(lki.getOwner());
                        if (owner == null) {
                            continue;
                        }
                        base = createCardCopy(newGame, owner, lki, aiPlayer);
                    }
                    final Card copy = CardCopyService.getLKICopy(base);
                    final Player controller = lki.getController() == null ? null : playerMap.get(lki.getController());
                    if (controller != null && !controller.equals(copy.getController())) {
                        copy.setController(controller, copy.getGameTimestamp());
                    }
                    if (pass == 0) {
                        newGame.addLeftBattlefieldThisTurn(copy);
                    } else {
                        newGame.addLeftGraveyardThisTurn(copy);
                    }
                } catch (final RuntimeException e) {
                    // history is a refinement: a card that cannot be rebuilt is left out
                }
            }
        }
    }

    private static PaperCard hidden_info_card = new PaperCard(CardRules.fromScript(Lists.newArrayList("Name:hidden", "Types:Artifact", "Oracle:")), "", CardRarity.Common);
    private static final boolean PRUNE_HIDDEN_INFO = false;
    private static final boolean USE_FROM_PAPER_CARD = true;
    private Card createCardCopy(Game newGame, Player newOwner, Card c, Player aiPlayer) {
        if (c.isToken() && !c.isImmutable()) {
            Card result = new TokenInfo(c).makeOneToken(newOwner, c.getId());
            new CardCopyService(c).copyCopiableCharacteristics(result, null, null);
            // a token copy of a transforming (or otherwise multi-faced) permanent has its other faces too, and may be
            // showing one of them: without them it cannot be put back in the state it is in
            for (final CardStateName state : c.getStates()) {
                if (!result.hasState(state)) {
                    result.addAlternateState(state, false);
                    result.getState(state).copyFrom(c.getState(state), false);
                }
            }
            result.setBackSide(c.isBackSide());
            return result;
        }
        if (USE_FROM_PAPER_CARD && !c.isImmutable() && c.getPaperCard() != null) {
            Card newCard;
            if (PRUNE_HIDDEN_INFO && aiPlayer != null && !c.getView().canBeShownTo(aiPlayer.getView())
                    && c != c.getOwner().getKnownTopCard()) {
                // TODO also check REVEALED_CARDS memory
                newCard = new Card(c.getId(), hidden_info_card, newGame);
                newCard.setOwner(newOwner);
            } else {
                newCard = CardFactory.getCard(c.getPaperCard(), newOwner, c.getId(), newGame);
            }
            newCard.setCommander(c.isCommander());
            return newCard;
        }

        // TODO: The above is very expensive and accounts for the vast majority of GameCopier execution time.
        // The issue is that it requires parsing the original card from scratch from the paper card. We should
        // improve the copier to accurately copy the card from its actual state, so that the paper card shouldn't
        // be needed. Once the below code accurately copies the card, remove the USE_FROM_PAPER_CARD code path.
        Card newCard;
        if (c instanceof DetachedCardEffect)
            newCard = new DetachedCardEffect((DetachedCardEffect) c, newGame, false);
        else
            newCard = new Card(c.getId(), c.getPaperCard(), newGame);
        newCard.setGamePieceType(c.getGamePieceType());
        newCard.setOwner(newOwner);
        newCard.setName(c.getName());
        newCard.setCommander(c.isCommander());
        newCard.setType(new CardType(c.getType()));
        for (StaticAbility stAb : c.getStaticAbilities()) {
            newCard.addStaticAbility(stAb.copy(newCard, true));
        }
        for (SpellAbility sa : c.getSpellAbilities()) {
            SpellAbility saCopy = sa.copy(newCard, true);
            if (saCopy != null) {
                newCard.addSpellAbility(saCopy);
            } else {
                System.err.println(sa.toString());
            }
        }
        // fcsim: an effect's triggers and replacement effects too, and the SVars they run. Effects (and emblems) come
        // this way, and their triggers were lost: in every copy Surge to Victory's "whenever a creature you control deals
        // combat damage to a player this turn, copy the exiled card" and the monarch's end-step draw never happened.
        newCard.setSVars(c.getSVars());
        for (Trigger t : c.getCurrentState().getTriggers()) {
            final Trigger copy = t.copy(newCard, true);
            if (remapTriggerRemembered(t, copy, newGame)) {
                newCard.addTrigger(copy);
            }
        }
        for (ReplacementEffect re : c.getCurrentState().getReplacementEffects()) {
            newCard.addReplacementEffect(re.copy(newCard, true, false));
        }

        return newCard;
    }

    private void addCard(Game newGame, ZoneType zone, Card c, Player aiPlayer) {
        final Player owner = playerMap.get(c.getOwner());
        final Card newCard = createCardCopy(newGame, owner, c, aiPlayer);
        cardMap.put(c, newCard);

        // TODO ExiledWith

        Player zoneOwner = owner;
        // everything the CreatureEvaluator checks must be set here
        if (zone == ZoneType.Battlefield) {
            // TODO: Controllers' list with timestamps should be copied.
            zoneOwner = playerMap.get(c.getController());
            newCard.setController(zoneOwner, 0);

            if (c.isPhasedOut()) {
                newCard.setPhasedOut(playerMap.get(c.getPhasedOut()));
                newCard.setDirectlyPhasedOut(c.isDirectlyPhasedOut());
                newCard.setWontPhaseInNormal(c.isWontPhaseInNormal());
            }

            if (c.isBattle()) {
                newCard.setProtectingPlayer(playerMap.get(c.getProtectingPlayer()));
            }

            newCard.setCameUnderControlSinceLastUpkeep(c.cameUnderControlSinceLastUpkeep());

            newCard.setPTTable(c.getSetPTTable());
            newCard.setPTCharacterDefiningTable(c.getSetPTCharacterDefiningTable());

            newCard.setPTBoost(c.getPTBoostTable());
            // TODO copy by map
            newCard.setDamage(c.getDamage());
            newCard.setDamageReceivedThisTurn(c.getDamageReceivedThisTurn());

            newCard.copyFrom(c);
            newCard.updateKeywordsCache();

            if (c.isTapped()) {
                newCard.setTapped(true);
            }
            if (c.isFaceDown()) {
                newCard.turnFaceDown(true);
                if (c.isManifested()) {
                    newCard.setManifested(c.getManifestedSA());
                }
                if (c.isCloaked()) {
                    newCard.setCloaked(c.getCloakedSA());
                }
            }
            if (c.isMonstrous()) {
                newCard.setMonstrous(true);
            }
            if (c.isRenowned()) {
                newCard.setRenowned(true);
            }
            if (c.isSolved()) {
                newCard.setSolved(true);
            }
            if (c.isSaddled()) {
                newCard.setSaddled(true);
            }
            if (c.isSuspected()) {
                newCard.setSuspected(true);
            }
            if (c.isPlaneswalker()) {
                for (SpellAbility sa : c.getAllSpellAbilities()) {
                    int active = sa.getActivationsThisTurn();
                    if (sa.isPwAbility() && active > 0) {
                        SpellAbility newSa = findSAInCard(sa, newCard);
                        if (newSa != null) {
                            for (int i = 0; i < active; i++) {
                                newCard.addAbilityActivated(newSa);
                            }
                        }
                    }
                }
            }

            newCard.setFlipped(c.isFlipped());
            for (Map.Entry<Long, CardCloneStates> e : c.getCloneStates().entrySet()) {
                newCard.addCloneState(e.getValue().copy(newCard, true), e.getKey());
            }

            Multiset<CounterType> counters = c.getCounters();
            if (!counters.isEmpty()) {
                newCard.setCounters(HashMultiset.create(counters));
            }
            copyChoices(c, newCard);

            newCard.setSprocket(c.getSprocket());

            newCard.setSVars(c.getSVars());
            newCard.copyChangedSVarsFrom(c);
        }

        if (zone == ZoneType.Command) {
            // fcsim: an effect's choices too. Kaza, Roil Chaser's "the next instant or sorcery spell costs {X} less"
            // keeps X as the effect's chosen number: a copy reduced by 0, and the spell the seat could cast could not
            // be paid for in any rollout.
            copyChoices(c, newCard);
        }

        if (zone == ZoneType.Exile && c.isFaceDown()) {
            // Face-down exile state (foretell, "exile face down" effects) must
            // survive the copy: cards rebuilt from their paper card default to
            // face up, leaking hidden information into the copied game.
            newCard.turnFaceDownNoUpdate();
            if (c.isForetold()) {
                newCard.setForetold(true);
                if (c.isForetoldCostByEffect()) {
                    newCard.setForetoldCostByEffect(true);
                }
            }
        }

        if (zone == ZoneType.Stack) {
            newGame.getStackZone().add(newCard);
        } else {
            zoneOwner.getZone(zone).add(newCard);
        }
    }

    /** The choices made for a card (a player, a creature type, a color, a name, a number), as the copy has them. */
    private void copyChoices(Card c, Card newCard) {
        if (c.hasChosenPlayer()) {
            newCard.setChosenPlayer(playerMap.get(c.getChosenPlayer()));
        }
        if (c.hasChosenType()) {
            newCard.setChosenType(c.getChosenType());
        }
        if (c.hasChosenType2()) {
            newCard.setChosenType2(c.getChosenType2());
        }
        if (c.hasChosenColor()) {
            newCard.setChosenColors(Lists.newArrayList(c.getChosenColors()));
        }
        if (c.hasNamedCard()) {
            newCard.setNamedCards(Lists.newArrayList(c.getNamedCards()));
        }
        // fcsim: and the chosen number, which was not copied at all
        if (c.hasChosenNumber()) {
            newCard.setChosenNumber(c.getChosenNumber());
        }
    }

    private static SpellAbility findSAInCard(SpellAbility sa, Card c) {
        String saDesc = sa.getDescription();
        for (SpellAbility cardSa : c.getAllSpellAbilities()) {
            if (saDesc.equals(cardSa.getDescription())) {
                return cardSa;
            }
        }
        return null;
    }

    /**
     * fcsim: the copy of a card as another object saw it (note 7). An effect's source and an exiled card's "exiled with"
     * are the card as it was then: an adventure exiled from the stack was its adventure half, a different face from the
     * card in exile now. The copy gets a last-known copy of the mapped card in that face, so the effect names the same
     * source (a play it grants is found in the copy by its description, which ends "by Flameshape (6)") and an adventure
     * card in exile is still on its adventure. A card that is no longer in the game (a copy of a spell that resolved, a
     * token gone) gets a stand-in made in the copy, in no zone, as it was: "until end of turn, you may cast the cards
     * exiled this way" from a copy of Apex of Power names it. Null if not even that can be made.
     */
    private Card mapAsSeen(Card orig, Game newGame) {
        Card mapped = cardMap.get(orig);
        if (mapped == null) {
            return standIns.computeIfAbsent(orig.getId(), id -> standIn(orig, newGame));
        }
        CardStateName face = orig.getCurrentStateName();
        if (face != mapped.getCurrentStateName() && mapped.hasState(face)) {
            Card seen = CardCopyService.getLKICopy(mapped);
            seen.setState(face, true); // and its view: the description names the card as its view prints it
            return seen;
        }
        return mapped;
    }

    /** fcsim: the stand-ins mapAsSeen made in this copy, by card id, so every reference to one card gets the same one. */
    private final Map<Integer, Card> standIns = new HashMap<>();

    private Card standIn(Card orig, Game newGame) {
        try {
            Player owner = playerMap.get(orig.getOwner());
            if (owner == null) {
                return null;
            }
            Card c = createCardCopy(newGame, owner, orig, null);
            if (c.hasState(orig.getCurrentStateName()) && c.getCurrentStateName() != orig.getCurrentStateName()) {
                c.setState(orig.getCurrentStateName(), true);
            }
            c.setGameTimestamp(orig.getGameTimestamp());
            return c;
        } catch (RuntimeException e) {
            return null;
        }
    }

    private class CopiedGameObjectMap implements IEntityMap {
        private final Game copiedGame;

        public CopiedGameObjectMap(Game copiedGame) {
            this.copiedGame = copiedGame;
        }

        @Override
        public Game getGame() {
            return copiedGame;
        }

        @Override
        public GameObject map(GameObject o) {
            return find(o);
        }
    }

    /**
     * Maps what a static effect refers to, as far as the copy has it: a card is looked up by identity, then by id (a
     * card that changed zones is a new object with the same id), and what is not there is left out instead of throwing.
     * Only for undoing effects; {@link #find} stays strict for everything that must exist in the copy.
     */
    private IEntityMap lenientMap(final Game newGame) {
        final Map<Integer, Card> byId = new HashMap<>();
        for (final Card c : newGame.getCardsInGame()) {
            byId.put(c.getId(), c);
        }
        return new IEntityMap() {
            @Override
            public Game getGame() {
                return newGame;
            }

            @Override
            public GameObject map(final GameObject o) {
                if (o instanceof Card) {
                    final Card found = cardMap.get(o);
                    return found != null ? found : byId.get(((Card) o).getId());
                }
                if (o instanceof Player) {
                    return playerMap.get(o);
                }
                return null;
            }

            @Override
            public CardCollection mapCollection(final CardCollectionView cards) {
                final CardCollection out = new CardCollection();
                for (final Card c : cards) {
                    final Card m = map(c);
                    if (m != null) {
                        out.add(m);
                    }
                }
                return out;
            }

            @Override
            @SuppressWarnings("unchecked")
            public <T extends GameObject> List<T> mapList(final List<T> objects) {
                final List<T> out = new ArrayList<>();
                for (final T o : objects) {
                    final GameObject m = map(o);
                    if (m != null) {
                        out.add((T) m);
                    }
                }
                return out;
            }
        };
    }

    public <T extends GameObject> T find(T o) {
        if (origGame != null && origGame.EXPERIMENTAL_RESTORE_SNAPSHOT) {
            return (T) snapshot.find(o);
        }

        T result = null;
        if (o instanceof Card) {
            result = (T) cardMap.get(o);
            if (result != null) {
                return result;
            } else {
                System.out.println("Couldn't map " + o + "/" + System.identityHashCode(o));
            }
        } else if (o instanceof Player) {
            result = (T) playerMap.get(o);
            if (result != null)
                return result;
        } else if (o instanceof SpellAbility) {
            // a spell on the stack (the target of a counterspell), only known when the stack was copied
            result = (T) stackMap.get(o);
            if (result != null)
                return result;
        }
        if (o != null)
            throw new RuntimeException("Couldn't map " + o + "/" + System.identityHashCode(o));
        return result;
    }
    public GameObject reverseFind(GameObject o) {
        if (origGame != null && origGame.EXPERIMENTAL_RESTORE_SNAPSHOT) {
            return snapshot.reverseFind(o);
        }

        GameObject result = cardMap.inverse().get(o);
        if (result != null)
            return result;
        // TODO: Have only one GameObject map?
        return playerMap.inverse().get(o);
    }

    /** fcsim (note 8): the original's pending extra turns, bottom of the stack first, for the copy's players. */
    @SuppressWarnings("unchecked")
    private void copyExtraTurns(PhaseHandler from, Game newGame) {
        try {
            java.lang.reflect.Field f = PhaseHandler.class.getDeclaredField("extraTurns");
            f.setAccessible(true);
            java.util.Stack<forge.game.phase.ExtraTurn> src = (java.util.Stack<forge.game.phase.ExtraTurn>) f.get(from);
            java.util.Stack<forge.game.phase.ExtraTurn> dst =
                    (java.util.Stack<forge.game.phase.ExtraTurn>) f.get(newGame.getPhaseHandler());
            dst.clear();
            for (forge.game.phase.ExtraTurn et : src) {
                Player p = playerMap.get(et.getPlayer());
                if (p != null) {
                    dst.push(new forge.game.phase.ExtraTurn(p));
                }
            }
            for (Player p : newGame.getPlayers()) {
                p.setExtraTurnCount(newGame.getPhaseHandler().getExtraTurnForPlayer(p));
            }
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("fcsim: cannot read PhaseHandler.extraTurns", e);
        }
    }
}
