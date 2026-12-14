package fcsim.forge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import forge.ai.LobbyPlayerAi;
import forge.ai.simulation.GameCopier;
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
import java.util.Map;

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
        String kind = cmd.get("probe").getAsString();
        if ("search_eval".equals(kind)) {
            return searchEval(cmd);
        }
        if ("search_play".equals(kind)) {
            return searchPlay(cmd);
        }
        if ("copy_after_elimination".equals(kind)) {
            return copyAfterElimination(cmd);
        }
        if ("position".equals(kind)) {
            return position(cmd);
        }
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

    /** SearchEval.probabilities on the numbers given ("scores", "alive", "winner", "temperature"). */
    private static JsonObject searchEval(JsonObject cmd) {
        JsonArray sj = cmd.getAsJsonArray("scores");
        JsonArray aj = cmd.getAsJsonArray("alive");
        double[] scores = new double[sj.size()];
        boolean[] alive = new boolean[sj.size()];
        for (int i = 0; i < scores.length; i++) {
            scores[i] = sj.get(i).getAsDouble();
            alive[i] = aj.get(i).getAsBoolean();
        }
        double[] p = SearchEval.probabilities(scores, alive, cmd.has("winner") ? cmd.get("winner").getAsInt() : -1,
                cmd.has("temperature") ? cmd.get("temperature").getAsDouble() : 400);
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        JsonArray out = new JsonArray();
        for (double v : p) {
            out.add(v);
        }
        res.add("result", out);
        return res;
    }

    /**
     * One priority decision of the search pilot in a game set up by hand: seat 0 searches, with the cards named in
     * "battlefield" and "hand", at "my_life"; seat 1 (Forge's AI) has "their_battlefield", "their_hand", "their_life".
     * The result is the decision: each candidate's label and mean value, and the one taken.
     */
    private static JsonObject searchPlay(JsonObject cmd) {
        long seed = cmd.has("seed") ? cmd.get("seed").getAsLong() : 1;
        SearchConfig cfg = SearchConfig.fromJson(cmd.has("search") ? cmd.getAsJsonObject("search") : null, seed);
        forge.util.MyRandom.setRandom(new java.util.Random(seed));
        SearchLobbyPlayer pilot = new SearchLobbyPlayer("Searcher", 0, cfg);
        List<RegisteredPlayer> players = new ArrayList<>();
        players.add(new RegisteredPlayer(new Deck()).setPlayer(pilot));
        players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi("Opponent", null)));
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        Player them = game.getPlayers().get(1);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, me);
        if (cmd.has("my_life")) me.setLife(cmd.get("my_life").getAsInt(), null);
        if (cmd.has("their_life")) them.setLife(cmd.get("their_life").getAsInt(), null);
        place(game, me, cmd, "battlefield", ZoneType.Battlefield);
        place(game, me, cmd, "hand", ZoneType.Hand);
        place(game, me, cmd, "library", ZoneType.Library);
        place(game, them, cmd, "their_battlefield", ZoneType.Battlefield);
        place(game, them, cmd, "their_hand", ZoneType.Hand);
        place(game, them, cmd, "their_library", ZoneType.Library);
        for (Card c : game.getCardsIn(ZoneType.Battlefield)) {
            c.setSickness(false);
        }
        game.getAction().checkStaticAbilities();
        SearchPlayerController ctrl = pilot.getController();
        List<SpellAbility> chosen = ctrl.chooseSpellAbilityToPlay();
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        JsonObject result = ctrl.lastDecision != null ? ctrl.lastDecision.deepCopy() : new JsonObject();
        result.addProperty("play", chosen == null || chosen.isEmpty() ? "pass" : chosen.get(0).getHostCard().getName());
        result.add("stats", ctrl.stats.toJson());
        res.add("result", result);
        return res;
    }

    /**
     * A copy of the game, as the search pilot makes for each rollout, after a player has left a three-player game, in
     * the states that broke Forge's GameCopier: the departed player's commander ("departed_commander") had dealt seat 0
     * commander damage; seat 0 had activated an ability of a permanent the departed player owned ("stolen", under seat
     * 0's control), which left the game with its owner while the ability stays on the stack; the monarch had passed
     * from seat 0 to seat 1 (seat 0 keeps a stale effect card); and, with "combat", seat 0's combat had listed the
     * departed player as attackable. The result: whether the copy was made (or its error), the copy's players in
     * registration order with whether each is in the game, seat 0's commander damage, the stack and the monarch.
     */
    private static JsonObject copyAfterElimination(JsonObject cmd) {
        List<RegisteredPlayer> players = new ArrayList<>();
        for (String n : new String[]{"Seat0", "Seat1", "Departed"}) {
            players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi(n, null)));
        }
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        Player other = game.getPlayers().get(1);
        Player gone = game.getPlayers().get(2);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, me);
        place(game, me, cmd, "library", ZoneType.Library);
        place(game, other, cmd, "library", ZoneType.Library);

        Card commander = place(game, gone, cmd, "departed_commander", ZoneType.Battlefield).get(0);
        gone.addCommander(commander);
        int damage = cmd.has("commander_damage") ? cmd.get("commander_damage").getAsInt() : 7;
        if (damage > 0) {
            me.addCommanderDamage(commander, damage);
        }

        JsonObject result = new JsonObject();
        if (cmd.has("stolen")) {
            Card stolen = Card.fromPaperCard(BridgeMain.lookupCard(cmd.get("stolen").getAsString()), gone);
            stolen.setGameTimestamp(game.getNextTimestamp());
            stolen.setController(me, game.getNextTimestamp());
            me.getZone(ZoneType.Battlefield).add(stolen);
            for (SpellAbility sa : stolen.getSpellAbilities()) {
                if (sa.isActivatedAbility() && !sa.isManaAbility()) {
                    sa.setActivatingPlayer(me);
                    game.getStack().add(sa);
                    break;
                }
            }
        }
        if (cmd.has("monarch") && cmd.get("monarch").getAsBoolean()) {
            game.getAction().becomeMonarch(me, null);
            game.getAction().becomeMonarch(other, null);
        }
        if (cmd.has("combat") && cmd.get("combat").getAsBoolean()) {
            game.getPhaseHandler().devModeSet(PhaseType.COMBAT_DECLARE_ATTACKERS, me);
            game.getPhaseHandler().setCombat(new Combat(me));
        }
        game.getAction().checkStaticAbilities();

        gone.concede();
        game.onPlayerLost(gone);
        result.addProperty("orig_in_game", game.getPlayers().size());
        result.addProperty("orig_stack", game.getStack().size());

        try {
            Game copy = new GameCopier(game).withStack(true).makeCopy();  // as GameSimulator copies for a rollout
            result.addProperty("copied", true);
            JsonArray reg = new JsonArray();
            for (Player p : copy.getRegisteredPlayers()) {
                JsonObject o = new JsonObject();
                o.addProperty("name", p.getName());
                o.addProperty("in_game", p.isInGame());
                o.addProperty("cards", p.getZone(ZoneType.Library).size() + p.getZone(ZoneType.Battlefield).size());
                reg.add(o);
            }
            result.add("players", reg);
            result.addProperty("in_game", copy.getPlayers().size());
            int copied = 0;
            for (Map.Entry<Card, Integer> e : copy.getPlayer(me.getId()).getCommanderDamage()) {
                copied += e.getValue();
            }
            result.addProperty("my_commander_damage", copied);
            result.addProperty("stack", copy.getStack().size());
            result.addProperty("monarch", copy.getMonarch() != null ? copy.getMonarch().getName() : "");
        } catch (RuntimeException e) {
            result.addProperty("copied", false);
            result.addProperty("error", e.toString());
        }
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        res.add("result", result);
        return res;
    }

    /**
     * Every player's {@link PositionFeatures} in a game set up by hand (seat 0: "battlefield", "hand", "my_life"; seat 1:
     * "their_battlefield", "their_hand", "their_life"; seat 0's turn), and, given "eval_weights", the learned evaluator's
     * probabilities.
     */
    private static JsonObject position(JsonObject cmd) {
        List<RegisteredPlayer> players = new ArrayList<>();
        players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi("Me", null)));
        players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi("Them", null)));
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        Player them = game.getPlayers().get(1);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN2, me);
        if (cmd.has("my_life")) me.setLife(cmd.get("my_life").getAsInt(), null);
        if (cmd.has("their_life")) them.setLife(cmd.get("their_life").getAsInt(), null);
        place(game, me, cmd, "battlefield", ZoneType.Battlefield);
        place(game, me, cmd, "hand", ZoneType.Hand);
        place(game, them, cmd, "their_battlefield", ZoneType.Battlefield);
        place(game, them, cmd, "their_hand", ZoneType.Hand);
        game.getAction().checkStaticAbilities();
        JsonObject result = new JsonObject();
        JsonArray names = new JsonArray();
        for (String s : PositionFeatures.NAMES) names.add(s);
        result.add("features", names);
        JsonArray table = new JsonArray();
        for (double[] row : PositionFeatures.table(game, me)) {
            JsonArray r = new JsonArray();
            for (double v : row) r.add(v);
            table.add(r);
        }
        result.add("table", table);
        if (cmd.has("eval_weights")) {
            JsonArray p = new JsonArray();
            for (double v : SearchEval.learned(game, LearnedEval.fromJson(cmd.getAsJsonObject("eval_weights")))) p.add(v);
            result.add("probabilities", p);
        }
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        res.add("result", result);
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
