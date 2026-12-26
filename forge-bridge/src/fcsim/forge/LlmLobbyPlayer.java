package fcsim.forge;

import forge.ai.AIOption;
import forge.ai.LobbyPlayerAi;
import forge.ai.PlayerControllerAi;
import forge.game.Game;
import forge.game.player.Player;
import forge.game.player.PlayerController;

import java.util.Set;

/**
 * LobbyPlayer that attaches an LlmPlayerController to its ingame Player, keeping a handle
 * so BridgeMain can read LLM call / fallback telemetry when the game ends.
 *
 * <p>Only the real game's player is the LLM's: a copy of the game (Forge's AI simulating) gets
 * Forge's AI.
 */
public final class LlmLobbyPlayer extends LobbyPlayerAi {
    private final Seat seat;
    private final PuzzleMode puzzle;
    private Game realGame;
    private LlmPlayerController lastController;

    LlmLobbyPlayer(String name, Set<AIOption> options, BridgeProtocol protocol, int seatIndex) {
        this(name, options, protocol, seatIndex, PuzzleMode.off());
    }

    LlmLobbyPlayer(String name, Set<AIOption> options, BridgeProtocol protocol, int seatIndex, PuzzleMode puzzle) {
        super(name, options);
        this.seat = new Seat(protocol, seatIndex, name);
        this.puzzle = puzzle;
    }

    @Override
    public Player createIngamePlayer(Game game, int id) {
        Player p = new Player(getName(), game, id);
        if (realGame != null && realGame != game) {
            p.setFirstController(new PlayerControllerAi(game, p, this));
            return p;
        }
        realGame = game;
        LlmPlayerController ctrl = new LlmPlayerController(game, p, this, seat, puzzle);
        this.lastController = ctrl;
        p.setFirstController(ctrl);
        return p;
    }

    /** Mindslaver, Emrakul, Sorin Markov, Word of Command: whoever controls a player makes that player's decisions. Until
     *  2026-12-24 Forge's AI made them. */
    @Override
    public PlayerController createMindSlaveController(Player master, Player slave) {
        return slave.getGame() == realGame ? lastController.decidingFor(slave) : super.createMindSlaveController(master, slave);
    }

    LlmPlayerController getLastController() {
        return lastController;
    }
}
