package fcsim.forge;

import forge.ai.LobbyPlayerAi;
import forge.ai.PlayerControllerAi;
import forge.game.Game;
import forge.game.player.Player;

/**
 * A seat played by the search pilot. Forge's game copies keep each seat's lobby player and ask it for a controller while
 * the copy is being built, before it is marked as a copy, so this one hands the search controller only to the first game
 * it sees (the real one) and a plain heuristic controller to every copy: rollouts never search.
 */
public final class SearchLobbyPlayer extends LobbyPlayerAi {
    private final SearchConfig cfg;
    private final int seatIndex;
    private Game realGame;
    private SearchPlayerController controller;

    SearchLobbyPlayer(String name, int seatIndex, SearchConfig cfg) {
        super(name, null);
        this.cfg = cfg;
        this.seatIndex = seatIndex;
    }

    @Override
    public Player createIngamePlayer(Game game, int id) {
        Player p = new Player(getName(), game, id);
        if (realGame == null || realGame == game) {
            realGame = game;
            controller = new SearchPlayerController(game, p, this, cfg, seatIndex);
            p.setFirstController(controller);
        } else {
            p.setFirstController(new PlayerControllerAi(game, p, this));
        }
        return p;
    }

    SearchPlayerController getController() {
        return controller;
    }
}
