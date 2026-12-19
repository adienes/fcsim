package fcsim.forge;

import forge.ai.AIOption;
import forge.ai.LobbyPlayerAi;
import forge.ai.PlayerControllerAi;
import forge.game.Game;
import forge.game.player.Player;

import java.util.Set;

/**
 * LobbyPlayer for a dual-process hybrid seat: installs {@link HybridPlayerController} on the real game
 * and plain {@link PlayerControllerAi} on every simulation copy so rollouts never invoke the LLM or recurse.
 */
public final class HybridLobbyPlayer extends LobbyPlayerAi {
    private final BridgeProtocol protocol;
    private final int seatIndex;
    private final SearchConfig searchCfg;
    private final HybridConfig hybridCfg;
    private final DeckBrain brain;
    private Game realGame;
    private HybridPlayerController controller;

    public HybridLobbyPlayer(String name, Set<AIOption> options, BridgeProtocol protocol, int seatIndex,
            SearchConfig searchCfg, HybridConfig hybridCfg) {
        this(name, options, protocol, seatIndex, searchCfg, hybridCfg, null);
    }

    public HybridLobbyPlayer(String name, Set<AIOption> options, BridgeProtocol protocol, int seatIndex,
            SearchConfig searchCfg, HybridConfig hybridCfg, DeckBrain brain) {
        super(name, options);
        this.protocol = protocol;
        this.seatIndex = seatIndex;
        this.searchCfg = searchCfg;
        this.hybridCfg = hybridCfg;
        this.brain = brain;
    }

    @Override
    public Player createIngamePlayer(Game game, int id) {
        Player p = new Player(getName(), game, id);
        if (realGame != null && realGame != game) {
            if (brain != null && !brain.tutors.isEmpty()) {
                p.setFirstController(new SearchLobbyPlayer.BrainRolloutController(game, p, this, brain));
            } else {
                p.setFirstController(new PlayerControllerAi(game, p, this));
            }
            return p;
        }
        realGame = game;
        controller = new HybridPlayerController(game, p, this, protocol, seatIndex, searchCfg, hybridCfg, brain);
        p.setFirstController(controller);
        return p;
    }

    public HybridPlayerController getController() {
        return controller;
    }

    DeckBrain brain() {
        return brain;
    }
}
