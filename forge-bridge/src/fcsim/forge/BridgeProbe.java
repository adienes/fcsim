package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import forge.ai.LobbyPlayerAi;
import forge.deck.Deck;
import forge.game.Game;
import forge.game.GameRules;
import forge.game.GameStage;
import forge.game.GameType;
import forge.game.Match;
import forge.game.card.Card;
import forge.game.card.CardCollection;
import forge.game.combat.Combat;
import forge.game.phase.PhaseType;
import forge.game.player.Player;
import forge.game.player.RegisteredPlayer;
import forge.game.spellability.SpellAbility;
import forge.game.trigger.Trigger;
import forge.game.zone.ZoneType;
import forge.item.PaperCard;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Asks one of the bridge's questions in a game set up by hand, so tests can see the frames the bridge builds without
 * playing a game to the point where it comes up. Seat 0 is piloted over the protocol and holds the cards the command
 * names; seat 1 is Forge's AI. Probes:
 *   - "play_offer": the "you may cast" effect of a trigger on the first battlefield card offers the cards named in "offer"
 *     (one card: the yes-or-no question Forge asks then; more: the choice among them);
 *   - "number": a number from "min" to "max";
 *   - "attack": the battlefield's creatures declare attackers.
 */
final class BridgeProbe {
    private BridgeProbe() {}

    static JsonObject run(JsonObject cmd, BridgeProtocol protocol) {
        LlmLobbyPlayer pilot = new LlmLobbyPlayer("Probe", Collections.emptySet(), protocol, 0, "full");
        List<RegisteredPlayer> players = new ArrayList<>();
        players.add(new RegisteredPlayer(new Deck()).setPlayer(pilot));
        players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi("Opponent", null)));
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, me);

        List<Card> battlefield = place(game, me, cmd, "battlefield", ZoneType.Battlefield);
        place(game, me, cmd, "hand", ZoneType.Hand);
        List<Card> offer = place(game, me, cmd, "offer", ZoneType.Hand);
        game.getAction().checkStaticAbilities();
        LlmPlayerController ctrl = pilot.getLastController();

        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        String probe = cmd.get("probe").getAsString();
        switch (probe) {
            case "play_offer" -> {
                SpellAbility play = null;
                for (Trigger t : battlefield.get(0).getTriggers()) {
                    SpellAbility sa = t.ensureAbility();
                    if (sa != null && sa.getApi() == forge.game.ability.ApiType.Play) {
                        play = sa;
                        break;
                    }
                }
                if (play == null) {
                    throw new IllegalArgumentException("no \"you may cast\" trigger on " + battlefield.get(0));
                }
                play.setActivatingPlayer(me);
                if (offer.size() == 1) {
                    boolean yes = ctrl.confirmAction(play, null, "Do you want to play " + offer.get(0).getName() + "?",
                            null, offer.get(0), null);
                    res.addProperty("result", yes ? offer.get(0).getName() : "");
                } else {
                    Card c = ctrl.chooseSingleEntityForEffect(new CardCollection(offer), null, play, "Select a card to play",
                            true, null, null);
                    res.addProperty("result", c != null ? c.getName() : "");
                }
            }
            case "number" -> res.addProperty("result", ctrl.chooseNumber(null, "Choose a number",
                    cmd.get("min").getAsInt(), cmd.get("max").getAsInt()));
            case "attack" -> {
                for (Card c : battlefield) {
                    c.setSickness(false);
                }
                Combat combat = new Combat(me);
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_DECLARE_ATTACKERS, me);
                ctrl.declareAttackers(me, combat);
                JsonArray attacks = new JsonArray();
                for (Card a : combat.getAttackers()) {
                    attacks.add(a.getName() + " -> " + combat.getDefenderByAttacker(a).getName());
                }
                res.add("result", attacks);
            }
            default -> throw new IllegalArgumentException("unknown probe " + probe);
        }
        return res;
    }

    private static List<Card> place(Game game, Player p, JsonObject cmd, String key, ZoneType zone) {
        List<Card> out = new ArrayList<>();
        if (!cmd.has(key)) {
            return out;
        }
        for (JsonElement el : cmd.getAsJsonArray(key)) {
            PaperCard pc = BridgeMain.lookupCard(el.getAsString());
            if (pc == null) {
                throw new IllegalArgumentException("unknown card " + el.getAsString());
            }
            Card c = Card.fromPaperCard(pc, p);
            c.setGameTimestamp(game.getNextTimestamp());
            p.getZone(zone).add(c);
            out.add(c);
        }
        return out;
    }
}
