package fcsim.forge;

import forge.ai.LobbyPlayerAi;
import forge.ai.PlayerControllerAi;
import forge.game.Game;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.card.CardCollectionView;
import forge.game.player.DelayedReveal;
import forge.game.player.Player;
import forge.game.spellability.SpellAbility;
import forge.game.zone.ZoneType;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * A seat played by the search pilot. Forge's game copies keep each seat's lobby player and ask it for a controller while
 * the copy is being built, before it is marked as a copy, so this one hands the search controller only to the first game
 * it sees (the real one) and a plain heuristic controller to every copy: rollouts never search. When a {@link DeckBrain}
 * with tutor rules is attached, rollout copies still apply those fast (<0.1ms) tutor rules so simulating a tutor
 * reflects the deck's actual tutor lines.
 */
public final class SearchLobbyPlayer extends LobbyPlayerAi {
    private final SearchConfig cfg;
    private final int seatIndex;
    private final DeckBrain brain;
    private Game realGame;
    private SearchPlayerController controller;

    SearchLobbyPlayer(String name, int seatIndex, SearchConfig cfg) {
        this(name, seatIndex, cfg, null);
    }

    SearchLobbyPlayer(String name, int seatIndex, SearchConfig cfg, DeckBrain brain) {
        super(name, null);
        this.cfg = cfg;
        this.seatIndex = seatIndex;
        this.brain = brain;
    }

    @Override
    public Player createIngamePlayer(Game game, int id) {
        Player p = new Player(getName(), game, id);
        if (realGame == null || realGame == game) {
            realGame = game;
            controller = new SearchPlayerController(game, p, this, cfg, seatIndex, brain);
            p.setFirstController(controller);
        } else if (brain != null && !brain.tutors.isEmpty()) {
            p.setFirstController(new BrainRolloutController(game, p, this, brain));
        } else {
            p.setFirstController(new PlayerControllerAi(game, p, this));
        }
        return p;
    }

    SearchPlayerController getController() {
        return controller;
    }

    DeckBrain brain() {
        return brain;
    }

    /** Lightweight rollout controller that applies only DeckBrain tutor rules inside simulation copies. */
    private static final class BrainRolloutController extends PlayerControllerAi {
        private final Game game;
        private final DeckBrain brain;

        BrainRolloutController(Game game, Player p, LobbyPlayerAi lp, DeckBrain brain) {
            super(game, p, lp);
            this.game = game;
            this.brain = brain;
        }

        @Override
        public Card chooseSingleCardForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                                  CardCollection fetchList, DelayedReveal delayedReveal,
                                                  String selectPrompt, boolean isOptional, Player decider) {
            if (SearchPlayerController.isOwnLibrarySearch(player, origin, sa, fetchList, decider)) {
                Card pick = brain.chooseSingleTutor(game, player, sa, fetchList);
                if (pick != null) {
                    return pick;
                }
            }
            return super.chooseSingleCardForZoneChange(destination, origin, sa, fetchList, delayedReveal, selectPrompt, isOptional, decider);
        }

        @Override
        public List<Card> chooseCardsForZoneChange(ZoneType destination, List<ZoneType> origin, SpellAbility sa,
                                                   CardCollection fetchList, int min, int max, DelayedReveal delayedReveal,
                                                   String selectPrompt, Player decider) {
            if (SearchPlayerController.isOwnLibrarySearch(player, origin, sa, fetchList, decider)) {
                boolean diffNames = sa != null && sa.hasParam("DifferentNames");
                List<Card> picks = brain.chooseMultiTutor(game, player, sa, fetchList, min, max, diffNames, true);
                if (picks != null && picks.size() >= min) {
                    return picks;
                }
            }
            return super.chooseCardsForZoneChange(destination, origin, sa, fetchList, min, max, delayedReveal, selectPrompt, decider);
        }

        @Override
        public CardCollectionView chooseCardsForEffect(CardCollectionView sourceList, SpellAbility sa, String title,
                                                       int min, int max, boolean isOptional, Map<String, Object> params) {
            if (SearchPlayerController.isPositiveOwnLibraryDig(player, sa, sourceList)) {
                boolean diffNames = sa != null && sa.hasParam("DifferentNames");
                List<Card> picks = brain.chooseMultiTutor(game, player, sa, new ArrayList<>(sourceList),
                        isOptional ? 0 : min, max, diffNames, false);
                if (picks != null && picks.size() >= (isOptional ? 0 : min)) {
                    return new CardCollection(picks);
                }
            }
            return super.chooseCardsForEffect(sourceList, sa, title, min, max, isOptional, params);
        }
    }
}
