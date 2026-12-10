package fcsim.forge;

import forge.ai.AIOption;
import forge.ai.LobbyPlayerAi;
import forge.game.Game;
import forge.game.player.Player;

import java.util.Set;

/**
 * LobbyPlayer that attaches an LlmPlayerController to its ingame Player, keeping a handle
 * so BridgeMain can read LLM call / fallback telemetry when the game ends.
 */
public final class LlmLobbyPlayer extends LobbyPlayerAi {
    private final BridgeProtocol protocol;
    private final int seatIndex;
    private final String scope;
    private LlmPlayerController lastController;

    public LlmLobbyPlayer(String name, Set<AIOption> options, BridgeProtocol protocol, int seatIndex, String scope) {
        super(name, options);
        this.protocol = protocol;
        this.seatIndex = seatIndex;
        this.scope = scope;
    }

    @Override
    public Player createIngamePlayer(Game game, int id) {
        Player p = new Player(getName(), game, id);
        LlmPlayerController ctrl = new LlmPlayerController(game, p, this, protocol, seatIndex, scope);
        this.lastController = ctrl;
        p.setFirstController(ctrl);
        return p;
    }

    public LlmPlayerController getLastController() {
        return lastController;
    }
}
