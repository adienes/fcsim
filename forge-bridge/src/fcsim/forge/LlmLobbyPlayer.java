package fcsim.forge;

import forge.ai.AIOption;
import forge.ai.LobbyPlayerAi;
import forge.ai.PlayerControllerAi;
import forge.game.Game;
import forge.game.player.Player;

import java.util.Set;

/**
 * LobbyPlayer that attaches an LlmPlayerController to its ingame Player, keeping a handle
 * so BridgeMain can read LLM call / fallback telemetry when the game ends.
 *
 * <p>Only the real game's player is the LLM's: a copy of the game (Forge's AI simulating, the search's rollouts) gets
 * Forge's AI, as {@link SearchLobbyPlayer} does. With {@code facts}, the search budget, the controller simulates the
 * options of the decisions it puts to the pilot (see {@link SearchPlayerController#playFacts}).
 */
public final class LlmLobbyPlayer extends LobbyPlayerAi {
    private final BridgeProtocol protocol;
    private final int seatIndex;
    private final String scope;
    private final SearchConfig facts;
    private Game realGame;
    private LlmPlayerController lastController;

    public LlmLobbyPlayer(String name, Set<AIOption> options, BridgeProtocol protocol, int seatIndex, String scope) {
        this(name, options, protocol, seatIndex, scope, null);
    }

    public LlmLobbyPlayer(String name, Set<AIOption> options, BridgeProtocol protocol, int seatIndex, String scope,
            SearchConfig facts) {
        super(name, options);
        this.protocol = protocol;
        this.seatIndex = seatIndex;
        this.scope = scope;
        this.facts = facts;
    }

    @Override
    public Player createIngamePlayer(Game game, int id) {
        Player p = new Player(getName(), game, id);
        if (realGame != null && realGame != game) {
            p.setFirstController(new PlayerControllerAi(game, p, this));
            return p;
        }
        realGame = game;
        LlmPlayerController ctrl = new LlmPlayerController(game, p, this, protocol, seatIndex, scope);
        if (facts != null) {
            ctrl.setAdvisor(new SearchPlayerController(game, p, this, facts, seatIndex));
        }
        this.lastController = ctrl;
        p.setFirstController(ctrl);
        return p;
    }

    public LlmPlayerController getLastController() {
        return lastController;
    }
}
