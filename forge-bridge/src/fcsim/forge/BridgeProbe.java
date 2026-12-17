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
 *   - "attack": the battlefield's creatures declare attackers;
 *   - "play": the pilot takes priority "steps" times (default 1) in "phase" (default MAIN1) and its plays are made as a
 *     game makes them, paid for with the mana on the battlefield, triggers and all, the stack resolving after each;
 *     cards also go in "library" (top first), "graveyard", "their_battlefield" and "their_hand". Result: what was
 *     played, the sources of what resolved in order, and each player's zones.
 */
final class BridgeProbe {
    private BridgeProbe() {}

    /**
     * The search's override and allocation rule (SearchRace) on given rollout values: {"values": [[candidate 0's value on
     * each seed, null where not played], ...], "z", "floor", "need", "contenders"} -> each challenger's paired gain and
     * bounds, the candidate taken, and the challengers that would get the next seed.
     */
    private static JsonObject searchRace(JsonObject cmd) {
        com.google.gson.JsonArray rows = cmd.getAsJsonArray("values");
        double[][] val = new double[rows.size()][];
        for (int i = 0; i < rows.size(); i++) {
            com.google.gson.JsonArray row = rows.get(i).getAsJsonArray();
            val[i] = new double[row.size()];
            for (int r = 0; r < row.size(); r++) {
                val[i][r] = row.get(r).isJsonNull() ? Double.NaN : row.get(r).getAsDouble();
            }
        }
        double z = cmd.get("z").getAsDouble();
        double floor = cmd.get("floor").getAsDouble();
        int need = cmd.has("need") ? cmd.get("need").getAsInt() : 1;
        int max = cmd.has("contenders") ? cmd.get("contenders").getAsInt() : 2;
        List<SearchRace.Gain> gains = SearchRace.gains(val, z, need);
        JsonObject out = new JsonObject();
        com.google.gson.JsonArray ga = new com.google.gson.JsonArray();
        for (SearchRace.Gain g : gains) {
            JsonObject o = new JsonObject();
            o.addProperty("index", g.index());
            o.addProperty("mean", g.mean());
            o.addProperty("pairs", g.pairs());
            if (Double.isFinite(g.lower())) o.addProperty("lower", g.lower());
            if (Double.isFinite(g.upper())) o.addProperty("upper", g.upper());
            ga.add(o);
        }
        out.add("gains", ga);
        int pick = SearchRace.choice(gains, floor);
        out.addProperty("choice", pick < 0 ? 0 : pick);
        com.google.gson.JsonArray next = new com.google.gson.JsonArray();
        for (int i : SearchRace.contenders(gains, floor, max)) next.add(i);
        out.add("contenders", next);
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        res.add("result", out);
        return res;
    }

    static JsonObject run(JsonObject cmd, BridgeProtocol protocol) {
        String kind = cmd.get("probe").getAsString();
        if ("search_eval".equals(kind)) {
            return searchEval(cmd);
        }
        if ("search_play".equals(kind)) {
            return searchPlay(cmd);
        }
        if ("search_race".equals(kind)) {
            return searchRace(cmd);
        }
        if ("copy_after_elimination".equals(kind)) {
            return copyAfterElimination(cmd);
        }
        if ("position".equals(kind)) {
            return position(cmd);
        }
        if ("copy_stack".equals(kind)) {
            return copyStack(cmd);
        }
        if ("copy_extra_turns".equals(kind)) {
            return copyExtraTurns(cmd);
        }
        if ("copy_exile_play".equals(kind)) {
            return copyExilePlay(cmd);
        }
        if ("copy_token".equals(kind)) {
            return copyToken(cmd);
        }
        if ("hybrid_probe".equals(kind)) {
            return hybridProbe(cmd, protocol);
        }
        // "llm_facts": a search budget, as run_game's "search": the pilot's options carry the search's facts
        SearchConfig facts = cmd.has("llm_facts")
                ? SearchConfig.fromJson(cmd.getAsJsonObject("llm_facts"), cmd.has("seed") ? cmd.get("seed").getAsLong() : 1)
                : null;
        LlmLobbyPlayer pilot = new LlmLobbyPlayer("Probe", Collections.emptySet(), protocol, 0, facts);
        List<RegisteredPlayer> players = new ArrayList<>();
        players.add(new RegisteredPlayer(new Deck()).setPlayer(pilot));
        players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi("Opponent", null)));
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, me);

        Player them = game.getPlayers().get(1);
        if (cmd.has("my_life")) me.setLife(cmd.get("my_life").getAsInt(), null);
        if (cmd.has("their_life")) them.setLife(cmd.get("their_life").getAsInt(), null);
        List<Card> battlefield = place(game, me, cmd, "battlefield", ZoneType.Battlefield);
        place(game, me, cmd, "hand", ZoneType.Hand);
        List<Card> offer = place(game, me, cmd, "offer", ZoneType.Hand);
        List<Card> library = place(game, me, cmd, "library", ZoneType.Library);
        Collections.reverse(library); // listed top first; each card placed goes on top
        for (Card c : library) {
            me.getZone(ZoneType.Library).remove(c);
            me.getZone(ZoneType.Library).add(c, 0);
        }
        place(game, me, cmd, "graveyard", ZoneType.Graveyard);
        place(game, them, cmd, "their_library", ZoneType.Library);
        place(game, them, cmd, "their_battlefield", ZoneType.Battlefield);
        place(game, them, cmd, "their_hand", ZoneType.Hand);
        if (cmd.has("phase")) {
            game.getPhaseHandler().devModeSet(PhaseType.valueOf(cmd.get("phase").getAsString()), me);
        }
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
            case "priority" -> {
                List<SpellAbility> chosen = ctrl.chooseSpellAbilityToPlay();
                res.addProperty("result", chosen == null || chosen.isEmpty() ? "pass" : chosen.get(0).getHostCard().getName());
                if (ctrl.getAdvisor() != null) {
                    res.add("facts", ctrl.getAdvisor().stats.toJson());
                }
            }
            case "cast_and_resolve" -> {
                // "cast": the pilot's spells from hand, cast in this order as if paid for, each one that targets aimed
                // at the spell cast before it; triggers go on the stack after each cast; then the stack resolves to
                // empty, the pilot answering every decision. Result: hand, graveyard, extra turns owed to the pilot.
                SpellAbility prev = null;
                for (JsonElement e : cmd.getAsJsonArray("cast")) {
                    String name = e.getAsString();
                    Card card = me.getCardsIn(ZoneType.Hand).stream().filter(c -> c.getName().equals(name)).findFirst()
                            .orElseThrow(() -> new IllegalArgumentException("no " + name + " in hand"));
                    SpellAbility sa = card.getFirstSpellAbility();
                    sa.setActivatingPlayer(me);
                    if (sa.usesTargeting()) {
                        if (prev == null) {
                            throw new IllegalArgumentException(name + " targets, and no spell was cast before it");
                        }
                        sa.getTargets().add(prev);
                    }
                    Card onStack = game.getAction().moveToStack(card, sa);
                    sa.setHostCard(onStack);
                    game.getStack().add(sa);
                    game.getTriggerHandler().runWaitingTriggers();
                    game.getStack().addAllTriggeredAbilitiesToStack();
                    prev = sa;
                }
                int guard = 0;
                while (!game.getStack().isEmpty() && guard++ < 30) {
                    game.getStack().resolveStack();
                    game.getAction().checkStateEffects(true);
                    game.getStack().addAllTriggeredAbilitiesToStack();
                }
                JsonArray hand = new JsonArray();
                me.getCardsIn(ZoneType.Hand).forEach(c -> hand.add(c.getName()));
                JsonArray grave = new JsonArray();
                me.getCardsIn(ZoneType.Graveyard).forEach(c -> grave.add(c.getName()));
                res.add("hand", hand);
                res.add("graveyard", grave);
                res.addProperty("extra_turns", game.getPhaseHandler().getExtraTurnForPlayer(me));
                res.addProperty("stack_left", game.getStack().size());
            }
            case "combat_begin" -> {
                // the pilot's beginning-of-combat triggers go on the stack, then the stack resolves to empty with the
                // triggers each resolution makes (a spell Gandalf, Party Guest casts, and that spell's cast triggers)
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_BEGIN, me);
                game.getPhaseHandler().setCombat(new Combat(me));
                game.getTriggerHandler().resetActiveTriggers();
                game.getTriggerHandler().runTrigger(forge.game.trigger.TriggerType.Phase,
                        forge.game.ability.AbilityKey.mapFromPlayer(me), false);
                JsonArray resolved = new JsonArray();
                int guard = 0;
                do {
                    game.getTriggerHandler().runWaitingTriggers();
                    game.getStack().addAllTriggeredAbilitiesToStack();
                    if (game.getStack().isEmpty()) {
                        break;
                    }
                    resolved.add(game.getStack().peek().getSourceCard().getName());
                    game.getStack().resolveStack();
                    game.getAction().checkStateEffects(true);
                } while (guard++ < 30);
                res.add("resolved", resolved);
                res.add("zones", zones(me));
                res.addProperty("stack_left", game.getStack().size());
            }
            case "play" -> {
                for (Card c : battlefield) {
                    c.setSickness(false);
                }
                int steps = cmd.has("steps") ? cmd.get("steps").getAsInt() : 1;
                JsonArray played = new JsonArray();
                JsonArray resolved = new JsonArray();
                for (int s = 0; s < steps; s++) {
                    List<SpellAbility> chosen = ctrl.chooseSpellAbilityToPlay();
                    if (chosen == null || chosen.isEmpty()) {
                        played.add("pass");
                        break;
                    }
                    for (SpellAbility sa : chosen) {
                        played.add(sa.getHostCard().getName());
                        ctrl.playChosenSpellAbility(sa);
                    }
                    int guard = 0;
                    do {
                        game.getTriggerHandler().runWaitingTriggers();
                        game.getStack().addAllTriggeredAbilitiesToStack();
                        if (game.getStack().isEmpty()) {
                            break;
                        }
                        resolved.add(game.getStack().peek().getSourceCard().getName());
                        game.getStack().resolveStack();
                        game.getAction().checkStateEffects(true);
                    } while (guard++ < 30);
                }
                res.add("played", played);
                res.add("resolved", resolved);
                res.add("zones", zones(me));
                res.add("their_zones", zones(them));
                res.addProperty("stack_left", game.getStack().size());
            }
            case "number" -> res.addProperty("result", ctrl.chooseNumber(null, "Choose a number",
                    cmd.get("min").getAsInt(), cmd.get("max").getAsInt()));
            case "attack" -> {
                for (Card c : battlefield) {
                    c.setSickness(false);
                }
                Combat combat = new Combat(me);
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_DECLARE_ATTACKERS, me);
                game.getPhaseHandler().setCombat(combat);
                ctrl.declareAttackers(me, combat);
                JsonArray attacks = new JsonArray();
                for (Card a : combat.getAttackers()) {
                    attacks.add(a.getName() + " -> " + combat.getDefenderByAttacker(a).getName());
                }
                res.add("result", attacks);
                if (ctrl.getAdvisor() != null) {
                    res.add("facts", ctrl.getAdvisor().stats.toJson());
                }
            }
            case "block" -> {
                List<Card> attackers = place(game, them, cmd, "attackers", ZoneType.Battlefield);
                for (Card c : battlefield) {
                    c.setSickness(false);
                }
                game.getAction().checkStaticAbilities();
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_DECLARE_BLOCKERS, them);
                Combat combat = new Combat(them);
                for (Card a : attackers) {
                    a.setSickness(false);
                    combat.addAttacker(a, me);
                }
                game.getPhaseHandler().setCombat(combat);
                ctrl.declareBlockers(me, combat);
                JsonArray blocks = new JsonArray();
                for (Card b : combat.getAllBlockers()) {
                    blocks.add(b.getName() + " -> " + combat.getAttackersBlockedBy(b).get(0).getName());
                }
                res.add("result", blocks);
                if (ctrl.getAdvisor() != null) {
                    res.add("facts", ctrl.getAdvisor().stats.toJson());
                }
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
     * The decision ("decision"): a priority play in seat 0's main phase ("phase", default MAIN1), its beginning-of-combat
     * triggers, its attack, or its blocks. The result is the decision: each candidate's label and mean value, and the one
     * taken.
     */
    private static JsonObject searchPlay(JsonObject cmd) {
        long seed = cmd.has("seed") ? cmd.get("seed").getAsLong() : 1;
        String decision = cmd.has("decision") ? cmd.get("decision").getAsString() : "priority";
        SearchConfig cfg = SearchConfig.fromJson(cmd.has("search") ? cmd.getAsJsonObject("search") : null, seed);
        if (("mulligan".equals(decision) || "bottom".equals(decision))
                && (!cmd.has("search") || !cmd.getAsJsonObject("search").has("decisions"))) {
            cfg.searchMulligans = true;
        }
        DeckBrain brain = cmd.has("brain") && cmd.get("brain").isJsonObject()
                ? DeckBrain.fromJson(cmd.getAsJsonObject("brain"), null) : null;
        forge.util.MyRandom.setRandom(new java.util.Random(seed));
        SearchLobbyPlayer pilot = new SearchLobbyPlayer("Searcher", 0, cfg, brain);
        List<RegisteredPlayer> players = new ArrayList<>();
        players.add(new RegisteredPlayer(new Deck()).setPlayer(pilot));
        // "opponents" (default 1) seats of Forge's AI, each with the "their_*" cards; "their_lives" gives each its life
        int opponents = cmd.has("opponents") ? Math.max(1, cmd.get("opponents").getAsInt()) : 1;
        for (int i = 0; i < opponents; i++) {
            players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi(i == 0 ? "Opponent" : "Opponent " + (i + 1), null)));
        }
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        Player them = game.getPlayers().get(1);
        game.setAge(GameStage.Play);
        Player active = cmd.has("their_turn") && cmd.get("their_turn").getAsBoolean() ? them : me;
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, active);
        if (cmd.has("my_life")) me.setLife(cmd.get("my_life").getAsInt(), null);
        List<Card> bf = place(game, me, cmd, "battlefield", ZoneType.Battlefield);
        if (cmd.has("commanders")) {
            boolean out = cmd.has("commander_out") && cmd.get("commander_out").getAsBoolean();
            for (Card c : place(game, me, cmd, "commanders", out ? ZoneType.Battlefield : ZoneType.Command)) {
                me.addCommander(c);
            }
        }
        place(game, me, cmd, "hand", ZoneType.Hand);
        place(game, me, cmd, "graveyard", ZoneType.Graveyard);
        place(game, me, cmd, "library", ZoneType.Library);
        boolean theirTapped = cmd.has("their_tapped") && cmd.get("their_tapped").getAsBoolean();
        for (int i = 0; i < opponents; i++) {
            Player o = game.getPlayers().get(1 + i);
            if (cmd.has("their_lives")) o.setLife(cmd.getAsJsonArray("their_lives").get(i).getAsInt(), null);
            else if (cmd.has("their_life")) o.setLife(cmd.get("their_life").getAsInt(), null);
            List<Card> oppBf;
            if (cmd.has("their_battlefields")) {
                oppBf = placeArray(game, o, cmd.getAsJsonArray("their_battlefields").get(i).getAsJsonArray(), ZoneType.Battlefield);
            } else {
                oppBf = place(game, o, cmd, "their_battlefield", ZoneType.Battlefield);
            }
            if (theirTapped) {
                for (Card c : oppBf) {
                    c.setTapped(true);
                }
            }
            place(game, o, cmd, "their_hand", ZoneType.Hand);
            place(game, o, cmd, "their_library", ZoneType.Library);
        }
        for (Card c : game.getCardsIn(ZoneType.Battlefield)) {
            c.setSickness(false);
        }
        game.getAction().checkStaticAbilities();
        if (cmd.has("phase")) {
            game.getPhaseHandler().devModeSet(PhaseType.valueOf(cmd.get("phase").getAsString()), active);
        }
        if (cmd.has("incoming_attackers")) {
            List<Card> incoming = place(game, them, cmd, "incoming_attackers", ZoneType.Battlefield);
            Combat combat = new Combat(them);
            for (Card a : incoming) {
                a.setSickness(false);
                combat.addAttacker(a, me);
            }
            game.getPhaseHandler().setCombat(combat);
            game.getAction().checkStaticAbilities();
        }
        if (cmd.has("stack_spell")) {
            String spName = cmd.get("stack_spell").getAsString();
            Card spCard = Card.fromPaperCard(BridgeMain.lookupCard(spName), them);
            spCard.setGameTimestamp(game.getNextTimestamp());
            them.getZone(ZoneType.Hand).add(spCard);
            SpellAbility spSa = spCard.getFirstSpellAbility();
            spSa.setActivatingPlayer(them);
            if (spSa.usesTargeting() && spSa.canTarget(me)) {
                spSa.getTargets().add(me);
            }
            Card onStack = game.getAction().moveToStack(spCard, spSa);
            spSa.setHostCard(onStack);
            game.getStack().add(spSa);
        }
        SearchPlayerController ctrl = pilot.getController();
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        JsonObject result;
        switch (decision) {
            case "priority" -> {
                List<SpellAbility> chosen = ctrl.chooseSpellAbilityToPlay();
                result = ctrl.lastDecision != null ? ctrl.lastDecision.deepCopy() : new JsonObject();
                result.addProperty("play", chosen == null || chosen.isEmpty() ? "pass" : chosen.get(0).getHostCard().getName());
                if (chosen != null && !chosen.isEmpty()) {
                    result.addProperty("play_text", String.valueOf(chosen.get(0).getStackDescription()));
                    if (chosen.get(0).getXManaCostPaid() != null) {
                        result.addProperty("play_x", chosen.get(0).getXManaCostPaid());
                    }
                    JsonArray targets = new JsonArray();
                    for (SpellAbility a = chosen.get(0); a != null; a = a.getSubAbility()) {
                        if (a.usesTargeting()) {
                            for (forge.game.GameObject t : a.getTargets()) {
                                targets.add(SearchPlayerController.nameOf(t));
                            }
                        }
                    }
                    result.add("play_targets", targets);
                }
            }
            case "repeat_priority" -> {
                int times = cmd.has("times") ? cmd.get("times").getAsInt() : 2;
                JsonArray plays = new JsonArray();
                for (int i = 0; i < times; i++) {
                    List<SpellAbility> chosen = ctrl.chooseSpellAbilityToPlay();
                    plays.add(chosen == null || chosen.isEmpty() ? "pass" : chosen.get(0).getHostCard().getName());
                }
                result = new JsonObject();
                result.add("plays", plays);
            }
            case "cast_and_resolve" -> {
                SpellAbility prev = null;
                for (JsonElement e : cmd.getAsJsonArray("cast")) {
                    String name = e.getAsString();
                    Card card = me.getCardsIn(ZoneType.Hand).stream().filter(c -> c.getName().equals(name)).findFirst()
                            .orElseThrow(() -> new IllegalArgumentException("no " + name + " in hand"));
                    SpellAbility sa = card.getFirstSpellAbility();
                    sa.setActivatingPlayer(me);
                    if (sa.usesTargeting()) {
                        if (prev == null) {
                            throw new IllegalArgumentException(name + " targets, and no spell was cast before it");
                        }
                        sa.getTargets().add(prev);
                    }
                    Card onStack = game.getAction().moveToStack(card, sa);
                    sa.setHostCard(onStack);
                    game.getStack().add(sa);
                    game.getTriggerHandler().runWaitingTriggers();
                    game.getStack().addAllTriggeredAbilitiesToStack();
                    prev = sa;
                }
                int guard = 0;
                while (!game.getStack().isEmpty() && guard++ < 30) {
                    game.getStack().resolveStack();
                    game.getAction().checkStateEffects(true);
                    game.getStack().addAllTriggeredAbilitiesToStack();
                }
                result = new JsonObject();
                JsonArray hand = new JsonArray();
                me.getCardsIn(ZoneType.Hand).forEach(c -> hand.add(c.getName()));
                JsonArray grave = new JsonArray();
                me.getCardsIn(ZoneType.Graveyard).forEach(c -> grave.add(c.getName()));
                result.add("hand", hand);
                result.add("graveyard", grave);
                result.addProperty("extra_turns", game.getPhaseHandler().getExtraTurnForPlayer(me));
                result.addProperty("stack_left", game.getStack().size());
            }
            case "leader" -> {
                Player lead = ctrl.leader(game.getPlayers());
                result = new JsonObject();
                result.addProperty("leader", lead != null ? lead.getName() : "");
            }
            case "config" -> {
                result = new JsonObject();
                result.add("config", cfg.toJson());
            }
            case "survival_tie_breaker" -> {
                double winProb = cmd.get("win_prob").getAsDouble();
                double eps = cmd.has("eps") ? cmd.get("eps").getAsDouble() : cfg.survivalTieBreaker;
                result = new JsonObject();
                result.addProperty("utility", SearchEval.withSurvivalTieBreaker(game, me, winProb, eps));
            }
            case "mulligan" -> {
                // before the first turn, seat 0 (going first) keeps its "hand" or takes a mulligan
                game.setAge(GameStage.Mulligan);
                boolean keep = ctrl.mulliganKeepHand(me, 0);
                result = ctrl.lastDecision != null ? ctrl.lastDecision.deepCopy() : new JsonObject();
                result.addProperty("keep", keep);
            }
            case "bottom" -> {
                // after a mulligan, seat 0 puts "bottom" cards of its "hand" on the bottom of its library
                game.setAge(GameStage.Mulligan);
                forge.game.card.CardCollectionView out = ctrl.tuckCardsViaMulligan(me.getCardsIn(ZoneType.Hand),
                        cmd.get("bottom").getAsInt());
                result = ctrl.lastDecision != null ? ctrl.lastDecision.deepCopy() : new JsonObject();
                JsonArray names = new JsonArray();
                for (Card c : out) {
                    names.add(c.getName());
                }
                result.add("bottomed", names);
            }
            case "combat_trigger" -> {
                // the beginning-of-combat triggers of seat 0's permanents go on the stack, and the top one resolves
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_BEGIN, me);
                game.getPhaseHandler().setCombat(new Combat(me)); // as the beginning of combat makes it
                game.getTriggerHandler().resetActiveTriggers();
                game.getTriggerHandler().runTrigger(forge.game.trigger.TriggerType.Phase,
                        forge.game.ability.AbilityKey.mapFromPlayer(me), false);
                game.getStack().addAllTriggeredAbilitiesToStack();
                game.getStack().resolveStack();
                result = new JsonObject();
                JsonArray stack = new JsonArray();
                for (forge.game.spellability.SpellAbilityStackInstance si : game.getStack()) {
                    stack.add(si.getSourceCard().getName());
                }
                result.add("stack", stack);
            }
            case "attack" -> {
                // seat 0 declares its attackers
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_DECLARE_ATTACKERS, me);
                Combat combat = new Combat(me);
                game.getPhaseHandler().setCombat(combat);
                ctrl.declareAttackers(me, combat);
                result = ctrl.lastDecision != null ? ctrl.lastDecision.deepCopy() : new JsonObject();
                JsonArray attackers = new JsonArray();
                for (Card a : combat.getAttackers()) {
                    attackers.add(a.getName() + " -> " + SearchPlayerController.nameOf(combat.getDefenderByAttacker(a)));
                }
                result.add("attackers", attackers);
            }
            case "block" -> {
                // seat 1 attacks seat 0 with "attackers" (placed on its battlefield), and seat 0 declares its blockers
                List<Card> attackers = place(game, them, cmd, "attackers", ZoneType.Battlefield);
                game.getAction().checkStaticAbilities();
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_DECLARE_BLOCKERS, them);
                Combat combat = new Combat(them);
                for (Card a : attackers) {
                    a.setSickness(false);
                    combat.addAttacker(a, me);
                }
                game.getPhaseHandler().setCombat(combat);
                try {
                    java.lang.reflect.Method m = forge.game.phase.PhaseHandler.class
                            .getDeclaredMethod("declareBlockersTurnBasedAction");
                    m.setAccessible(true);
                    m.invoke(game.getPhaseHandler());
                } catch (ReflectiveOperationException e) {
                    throw new IllegalStateException(e);
                }
                result = new JsonObject();
                JsonArray blocks = new JsonArray();
                for (Card b : combat.getAllBlockers()) {
                    blocks.add(b.getName() + " -> " + combat.getAttackersBlockedBy(b).get(0).getName());
                }
                result.add("blocks", blocks);
            }
            case "tutor" -> {
                // Cast a tutor from seat 0's hand (default "Gifts Ungiven"), resolve it, and inspect resulting zones
                String spellName = cmd.has("cast") ? cmd.get("cast").getAsString() : "Gifts Ungiven";
                Card card = me.getCardsIn(ZoneType.Hand).stream()
                        .filter(c -> c.getName().equals(spellName)).findFirst()
                        .orElseThrow(() -> new IllegalArgumentException("no " + spellName + " in hand"));
                SpellAbility sa = card.getFirstSpellAbility();
                sa.setActivatingPlayer(me);
                for (SpellAbility cur = sa; cur != null; cur = cur.getSubAbility()) {
                    cur.setActivatingPlayer(me);
                    if (cur.usesTargeting() && cur.getTargets().isEmpty() && cur.canTarget(them)) {
                        cur.getTargets().add(them);
                    }
                }
                Card onStack = game.getAction().moveToStack(card, sa);
                sa.setHostCard(onStack);
                game.getStack().add(sa);
                int guard = 0;
                while (!game.getStack().isEmpty() && guard++ < 20) {
                    game.getStack().resolveStack();
                    game.getAction().checkStateEffects(true);
                    game.getStack().addAllTriggeredAbilitiesToStack();
                }
                result = new JsonObject();
                JsonArray hand = new JsonArray();
                me.getCardsIn(ZoneType.Hand).forEach(c -> hand.add(c.getName()));
                JsonArray grave = new JsonArray();
                me.getCardsIn(ZoneType.Graveyard).forEach(c -> grave.add(c.getName()));
                JsonArray lib = new JsonArray();
                me.getCardsIn(ZoneType.Library).forEach(c -> lib.add(c.getName()));
                result.add("hand", hand);
                result.add("graveyard", grave);
                result.add("library", lib);
            }
            case "loop" -> {
                int maxSteps = cmd.has("max_steps") ? cmd.get("max_steps").getAsInt() : 40;
                JsonArray actions = new JsonArray();
                for (int step = 0; step < maxSteps; step++) {
                    List<SpellAbility> chosen = ctrl.chooseSpellAbilityToPlay();
                    if (chosen == null || chosen.isEmpty()) {
                        if (!game.getStack().isEmpty()) {
                            game.getStack().resolveStack();
                            game.getAction().checkStateEffects(true);
                            game.getStack().addAllTriggeredAbilitiesToStack();
                            continue;
                        }
                        break;
                    }
                    SpellAbility sa = chosen.get(0);
                    actions.add(sa.getHostCard().getName() + ": " + sa.getDescription());
                    ctrl.playChosenSpellAbility(sa);
                    while (!game.getStack().isEmpty()) {
                        game.getStack().resolveStack();
                        game.getAction().checkStateEffects(true);
                        game.getStack().addAllTriggeredAbilitiesToStack();
                    }
                }
                result = new JsonObject();
                result.add("actions", actions);
                result.addProperty("pool_mana", me.getManaPool().totalMana());
            }
            default -> throw new IllegalArgumentException("unknown search decision " + decision);
        }
        result.add("decisions", ctrl.recentDecisions.deepCopy());
        result.add("stats", ctrl.stats.toJson());
        if (ctrl.brain != null) {
            result.add("brain", ctrl.brainStats.toJson());
        }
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

    /**
     * Cards in exile that seat 0 may play, in the game and in a rollout's copy. Seat 0 has "battlefield", "hand" and
     * "library", seat 1 "opponent_library" (else "library" too); seat 0 casts the hand card named "cast" as Forge's AI
     * would, paying for it, its adventure half if it has one, and the stack resolves (an adventure card goes to exile on
     * its adventure; Flameshape also exiles two cards face down that the owner may play while it controls a Wizard; an
     * Elf entering under Maralen, Fae Ascendant exiles the top two of the opponent's library). The result: for each card
     * in exile, in the game and in the copy, its name, whether it is face down or on an adventure, what exiled it, its
     * play permissions, and the plays seat 0 has from it; and how many of those plays were made, each in its own copy.
     */
    private static JsonObject copyExilePlay(JsonObject cmd) {
        long seed = cmd.has("seed") ? cmd.get("seed").getAsLong() : 1;
        forge.util.MyRandom.setRandom(new java.util.Random(seed));
        List<RegisteredPlayer> players = new ArrayList<>();
        for (String n : new String[]{"Seat0", "Seat1"}) {
            players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi(n, null)));
        }
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        Player other = game.getPlayers().get(1);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, me);
        place(game, me, cmd, "battlefield", ZoneType.Battlefield);
        place(game, me, cmd, "hand", ZoneType.Hand);
        place(game, me, cmd, "library", ZoneType.Library);
        place(game, other, cmd, cmd.has("opponent_library") ? "opponent_library" : "library", ZoneType.Library);
        for (Card c : game.getCardsIn(ZoneType.Battlefield)) {
            c.setSickness(false);
        }
        game.getAction().checkStaticAbilities();
        String name = cmd.get("cast").getAsString();
        Card card = me.getCardsIn(ZoneType.Hand).stream().filter(c -> c.getName().equals(name)).findFirst()
                .orElseThrow(() -> new IllegalArgumentException("no " + name + " in hand"));
        SpellAbility adventure = null;
        for (SpellAbility sa : card.getAllPossibleAbilities(me, true)) {
            if (sa.isSpell() && (adventure == null || sa.isAdventure())) {
                adventure = sa;
            }
        }
        if (adventure == null) {
            throw new IllegalArgumentException(name + " has no spell to cast");
        }
        adventure.setActivatingPlayer(me);
        boolean cast = forge.ai.ComputerUtil.handlePlayingSpellAbility(me, adventure, null);
        // the spell, then what it triggered (Maralen's when the Elf enters), until nothing is left
        for (int guard = 0; guard < 20; guard++) {
            game.getAction().checkStateEffects(true);
            game.getStack().addAllTriggeredAbilitiesToStack();
            if (game.getStack().isEmpty()) {
                break;
            }
            game.getStack().resolveStack();
        }
        game.getAction().checkStateEffects(true);
        game.getAction().checkStaticAbilities();
        JsonObject result = new JsonObject();
        result.addProperty("cast", cast);
        result.add("game", describeExile(me));
        try {
            forge.ai.simulation.GameSimulator sim = forge.ai.simulation.GameSimulator.forRollout(game, me, false);
            result.add("copy", describeExile(sim.getSimulatedAiPlayer()));
            int played = 0;
            for (Card c : game.getCardsIn(ZoneType.Exile)) {
                for (SpellAbility sa : c.getAllPossibleAbilities(me, true)) {
                    if (sa.isLandAbility() || sa.isSpell()) {
                        forge.ai.simulation.GameSimulator s2 = forge.ai.simulation.GameSimulator.forRollout(game, me, false);
                        sa.setActivatingPlayer(me);
                        if (sa.usesTargeting() && !sa.isTargetNumberValid()) {
                            sa.getTargets().add(other); // as the AI would have chosen before offering the play
                        }
                        boolean ok = s2.applySpellAbility(sa, true);
                        if (ok) {
                            played++;
                        }
                        result.addProperty("play: " + sa.getDescription(), ok);
                    }
                }
            }
            result.addProperty("plays_made_in_copies", played);
        } catch (RuntimeException e) {
            result.addProperty("error", e.toString());
        }
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        res.add("result", result);
        return res;
    }

    private static JsonArray describeExile(Player p) {
        JsonArray out = new JsonArray();
        for (Card c : p.getGame().getCardsIn(ZoneType.Exile)) {
            JsonObject o = new JsonObject();
            o.addProperty("name", c.getName());
            o.addProperty("face_down", c.isFaceDown());
            o.addProperty("on_adventure", c.isOnAdventure());
            o.addProperty("exiled_with", c.getExiledWith() == null ? "" : c.getExiledWith().getName());
            o.addProperty("may_play", c.getMayPlay().size());
            JsonArray plays = new JsonArray();
            for (SpellAbility sa : c.getAllPossibleAbilities(p, true)) {
                if (sa.isLandAbility() || sa.isSpell()) {
                    plays.add(sa.getDescription());
                }
            }
            o.add("plays", plays);
            out.add(o);
        }
        return out;
    }

    /**
     * A copy of the game, as the search pilot makes for a rollout, with abilities on the stack and effects in the command
     * zone. Seat 0 (Forge's AI, as in every copy) has "battlefield", "hand", "library" and "graveyard". Then, in order:
     * "surge" casts Surge to Victory from the hand at the first instant or sorcery in the graveyard and resolves it (its
     * effect has the combat damage trigger); "monarch" makes seat 0 the monarch (an effect with an end-step trigger);
     * "activate" puts that permanent (a card name, or a token script such as "c_a_clue_draw") onto the battlefield and
     * activates its first non-mana ability as Forge's AI does, paying the cost (a Clue is sacrificed), leaving the ability
     * on the stack; "combat" moves to seat 0's beginning of combat and puts the triggers that start there on the stack;
     * "resolve_first" resolves the top of the stack once (Gandalf's trigger casts the free spell). The result: the stack,
     * and the command zone's triggers and chosen numbers, in the original and in the copy, and with "resolve", what
     * resolving the copy's stack with the copy's AIs did (each spell cast, and the hand after).
     */
    private static JsonObject copyStack(JsonObject cmd) {
        long seed = cmd.has("seed") ? cmd.get("seed").getAsLong() : 1;
        forge.util.MyRandom.setRandom(new java.util.Random(seed));
        List<RegisteredPlayer> players = new ArrayList<>();
        for (String n : new String[]{"Seat0", "Seat1"}) {
            players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi(n, null)));
        }
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        Player other = game.getPlayers().get(1);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, me);
        place(game, me, cmd, "battlefield", ZoneType.Battlefield);
        place(game, me, cmd, "hand", ZoneType.Hand);
        place(game, me, cmd, "library", ZoneType.Library);
        place(game, me, cmd, "graveyard", ZoneType.Graveyard);
        place(game, other, cmd, "library", ZoneType.Library);
        for (Card c : game.getCardsIn(ZoneType.Battlefield)) {
            c.setSickness(false);
        }
        game.getAction().checkStaticAbilities();

        if (cmd.has("surge") && cmd.get("surge").getAsBoolean()) {
            Card surge = me.getCardsIn(ZoneType.Hand).stream().filter(c -> c.getName().equals("Surge to Victory")).findFirst()
                    .orElseThrow(() -> new IllegalArgumentException("no Surge to Victory in hand"));
            Card target = me.getCardsIn(ZoneType.Graveyard).stream().filter(c -> c.isInstant() || c.isSorcery()).findFirst()
                    .orElseThrow(() -> new IllegalArgumentException("no instant or sorcery in the graveyard"));
            SpellAbility sa = surge.getFirstSpellAbility();
            sa.setActivatingPlayer(me);
            sa.getTargets().add(target);
            Card onStack = game.getAction().moveToStack(surge, sa);
            sa.setHostCard(onStack);
            game.getStack().add(sa);
            game.getStack().resolveStack();
            game.getAction().checkStateEffects(true);
        }
        if (cmd.has("monarch") && cmd.get("monarch").getAsBoolean()) {
            game.getAction().becomeMonarch(me, null);
        }
        if (cmd.has("activate")) {
            String what = cmd.get("activate").getAsString();
            Card source;
            PaperCard pc = BridgeMain.lookupCard(what);
            if (pc != null) {
                source = Card.fromPaperCard(pc, me);
            } else {
                forge.item.PaperToken token = forge.StaticData.instance().getAllTokens().getToken(what);
                if (token == null) {
                    throw new IllegalArgumentException("unknown card or token " + what);
                }
                source = forge.game.card.CardFactory.getCard(token, me, game);
                source.setGamePieceType(forge.card.GamePieceType.TOKEN);
            }
            source.setGameTimestamp(game.getNextTimestamp());
            me.getZone(ZoneType.Battlefield).add(source);
            game.getAction().checkStaticAbilities();
            boolean activated = false;
            for (SpellAbility sa : source.getSpellAbilities()) {
                if (sa.isActivatedAbility() && !sa.isManaAbility()) {
                    // activated as Forge's AI does, paying the cost: the source is sacrificed, the mana from the lands
                    sa.setActivatingPlayer(me);
                    activated = forge.ai.ComputerUtil.handlePlayingSpellAbility(me, sa, null);
                    break;
                }
            }
            if (!activated) {
                throw new IllegalArgumentException("could not activate " + what);
            }
            game.getAction().checkStateEffects(true);
        }
        if (cmd.has("combat") && cmd.get("combat").getAsBoolean()) {
            game.getPhaseHandler().devModeSet(PhaseType.COMBAT_BEGIN, me);
            game.getTriggerHandler().resetActiveTriggers();
            game.getTriggerHandler().runTrigger(forge.game.trigger.TriggerType.Phase,
                    forge.game.ability.AbilityKey.mapFromPlayer(me), false);
            game.getStack().addAllTriggeredAbilitiesToStack();
        }

        if (cmd.has("resolve_first") && cmd.get("resolve_first").getAsBoolean()) {
            game.getStack().resolveStack();
            game.getStack().addAllTriggeredAbilitiesToStack();
        }

        JsonObject result = new JsonObject();
        result.add("orig_stack", describeStack(game));
        result.add("orig_effects", describeEffects(game));
        try {
            GameCopier copier = new GameCopier(game).withStack(true);  // as GameSimulator.forRollout copies
            Game copy = copier.makeCopy();
            result.addProperty("copied", true);
            result.add("copy_stack", describeStack(copy));
            result.add("copy_effects", describeEffects(copy));
            result.addProperty("dropped", copier.getStackEntriesDropped());
            result.addProperty("drop_reason", String.valueOf(copier.getLastStackDropReason()));
            result.addProperty("orig_spells_cast_this_turn", me.getSpellsCastThisTurn());
            result.addProperty("copy_spells_cast_this_turn", copy.getPlayer(me.getId()).getSpellsCastThisTurn());
            if (cmd.has("resolve") && cmd.get("resolve").getAsBoolean()) {
                Player meCopy = copy.getPlayer(me.getId());
                JsonArray cast = new JsonArray();
                int guard = 0;
                while (!copy.getStack().isEmpty() && guard++ < 20) {
                    int before = copy.getStack().size();
                    copy.getStack().resolveStack();
                    copy.getStack().addAllTriggeredAbilitiesToStack();
                    if (copy.getStack().size() >= before) {
                        // the top resolved and put something on the stack: a spell cast while it resolved
                        cast.add(copy.getStack().peekAbility().getHostCard().getName());
                    }
                }
                result.add("copy_cast", cast);
                JsonArray hand = new JsonArray();
                for (Card c : meCopy.getCardsIn(ZoneType.Hand)) {
                    hand.add(c.getName());
                }
                result.add("copy_hand_after", hand);
                result.addProperty("orig_stack_after", game.getStack().size());
            }
        } catch (RuntimeException e) {
            result.addProperty("copied", false);
            result.addProperty("error", e.toString());
        }
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        res.add("result", result);
        return res;
    }

    private static JsonArray describeStack(Game game) {
        JsonArray out = new JsonArray();
        for (forge.game.spellability.SpellAbilityStackInstance si : game.getStack()) {
            SpellAbility sa = si.getSpellAbility();
            JsonObject o = new JsonObject();
            o.addProperty("source", sa.getHostCard().getName());
            o.addProperty("kind", sa.isSpell() ? "spell" : sa.isTrigger() ? "trigger" : "ability");
            o.addProperty("in_zone", sa.getHostCard().getZone() != null ? sa.getHostCard().getZone().getZoneType().name() : "none");
            o.addProperty("same_game", sa.getHostCard().getGame() == game);
            o.addProperty("controller", sa.getActivatingPlayer().getName());
            if (sa.isSpell()) {
                o.addProperty("cast_sa", sa.getHostCard().getCastSA() == sa);
            }
            out.add(o);
        }
        return out;
    }

    private static JsonArray describeEffects(Game game) {
        JsonArray out = new JsonArray();
        for (Card c : game.getCardsIn(ZoneType.Command)) {
            JsonObject o = new JsonObject();
            o.addProperty("name", c.getName());
            JsonArray modes = new JsonArray();
            for (Trigger t : c.getTriggers()) {
                modes.add(t.getMode().name());
            }
            o.add("triggers", modes);
            if (c.hasChosenNumber()) {
                o.addProperty("chosen_number", c.getChosenNumber());
            }
            out.add(o);
        }
        return out;
    }

    /** A copy of a two-player game in which seat 0 is owed "extra_turns" extra turns: each player's count, and who is next. */
    private static JsonObject copyExtraTurns(JsonObject cmd) {
        List<RegisteredPlayer> players = new ArrayList<>();
        for (String n : new String[]{"Seat0", "Seat1"}) {
            players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi(n, null)));
        }
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, me);
        int n = cmd.has("extra_turns") ? cmd.get("extra_turns").getAsInt() : 1;
        for (int i = 0; i < n; i++) {
            game.getPhaseHandler().addExtraTurn(me);
        }
        Game copy = new GameCopier(game).makeCopy();
        JsonObject result = new JsonObject();
        for (Game g : new Game[]{game, copy}) {
            JsonObject o = new JsonObject();
            for (Player p : g.getPlayers()) {
                o.addProperty(p.getName(), g.getPhaseHandler().getExtraTurnForPlayer(p));
            }
            o.addProperty("next", g.getPhaseHandler().getNextTurn().getName());
            result.add(g == game ? "original" : "copy", o);
        }
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        res.add("result", result);
        return res;
    }

    /**
     * A copy of a two-player game in which seat 0 controls a token copy of the card "card" (the card's own states, as
     * Forge's copy effects make one), with "chosen_type" chosen as it entered: the token's name, types, keywords and
     * chosen type, in the original and in the copy, or the copier's error.
     */
    private static JsonObject copyToken(JsonObject cmd) {
        List<RegisteredPlayer> players = new ArrayList<>();
        for (String n : new String[]{"Seat0", "Seat1"}) {
            players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi(n, null)));
        }
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, me);
        PaperCard pc = BridgeMain.lookupCard(cmd.get("card").getAsString());
        Card token = forge.game.card.CardFactory.getCard(pc, me, game.nextCardId(), game);
        token.setGamePieceType(forge.card.GamePieceType.TOKEN);
        if (cmd.has("chosen_type")) {
            token.setChosenType(cmd.get("chosen_type").getAsString());
        }
        token.setGameTimestamp(game.getNextTimestamp());
        me.getZone(ZoneType.Battlefield).add(token);
        game.getAction().checkStaticAbilities();
        JsonObject result = new JsonObject();
        result.add("original", describeToken(game));
        try {
            Game copy = new GameCopier(game).makeCopy();
            copy.getAction().checkStaticAbilities();
            result.add("copy", describeToken(copy));
        } catch (RuntimeException e) {
            result.addProperty("error", e.toString());
        }
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        res.add("result", result);
        return res;
    }

    private static JsonObject describeToken(Game g) {
        Card c = g.getPlayers().get(0).getCardsIn(ZoneType.Battlefield).getFirst();
        JsonObject o = new JsonObject();
        o.addProperty("name", c.getName());
        o.addProperty("token", c.isToken());
        o.addProperty("types", c.getType().toString());
        JsonArray kws = new JsonArray();
        for (forge.game.keyword.KeywordInterface k : c.getKeywords()) {
            kws.add(k.getOriginal());
        }
        o.add("keywords", kws);
        o.addProperty("chosen_type", c.getChosenType());
        return o;
    }

    /** A player's zones by name (the library top first), a tapped card and a card's chosen name marked, and life. */
    private static JsonObject zones(Player p) {
        JsonObject o = new JsonObject();
        for (ZoneType z : List.of(ZoneType.Battlefield, ZoneType.Hand, ZoneType.Library, ZoneType.Graveyard, ZoneType.Exile)) {
            JsonArray names = new JsonArray();
            for (Card c : p.getCardsIn(z)) {
                String named = c.getNamedCard();
                names.add(c.getName() + (z == ZoneType.Battlefield && c.isTapped() ? " (tapped)" : "")
                        + (named != null && !named.isEmpty() ? " (naming " + named + ")" : ""));
            }
            o.add(z.name().toLowerCase(), names);
        }
        o.addProperty("life", p.getLife());
        return o;
    }

    /**
     * Probe a {@link HybridPlayerController} in a hand-built game: seat 0 is hybrid, seat 1 is Forge AI.
     * Supports "decision": "priority", "attack", "block", "combat_trigger", "tutor", "number", "cast_and_resolve".
     */
    private static JsonObject hybridProbe(JsonObject cmd, BridgeProtocol protocol) {
        long seed = cmd.has("seed") ? cmd.get("seed").getAsLong() : 1;
        SearchConfig searchCfg = SearchConfig.fromJson(cmd.has("search") ? cmd.getAsJsonObject("search") : null, seed);
        HybridConfig hybridCfg = HybridConfig.fromJson(cmd.has("hybrid") ? cmd.getAsJsonObject("hybrid") : null);
        java.util.Random savedRandom = forge.util.MyRandom.getRandom();
        forge.util.MyRandom.setRandom(new java.util.Random(seed));
        try {
            return runHybridProbe(cmd, protocol, searchCfg, hybridCfg);
        } finally {
            forge.util.MyRandom.setRandom(savedRandom);
        }
    }

    private static JsonObject runHybridProbe(JsonObject cmd, BridgeProtocol protocol, SearchConfig searchCfg,
            HybridConfig hybridCfg) {
        HybridLobbyPlayer pilot = new HybridLobbyPlayer("Hybrid", Collections.emptySet(), protocol, 0, searchCfg, hybridCfg);
        List<RegisteredPlayer> players = new ArrayList<>();
        players.add(new RegisteredPlayer(new Deck()).setPlayer(pilot));
        players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi("Opponent", null)));
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(0);
        Player opp = game.getPlayers().get(1);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, me);
        if (cmd.has("my_life")) me.setLife(cmd.get("my_life").getAsInt(), null);
        if (cmd.has("their_life")) opp.setLife(cmd.get("their_life").getAsInt(), null);
        List<Card> battlefield = place(game, me, cmd, "battlefield", ZoneType.Battlefield);
        place(game, me, cmd, "hand", ZoneType.Hand);
        place(game, me, cmd, "library", ZoneType.Library);
        place(game, opp, cmd, "their_battlefield", ZoneType.Battlefield);
        place(game, opp, cmd, "their_hand", ZoneType.Hand);
        place(game, opp, cmd, "their_library", ZoneType.Library);
        for (Card c : game.getCardsIn(ZoneType.Battlefield)) {
            c.setSickness(false);
        }
        game.getAction().checkStaticAbilities();
        if (cmd.has("phase")) {
            game.getPhaseHandler().devModeSet(PhaseType.valueOf(cmd.get("phase").getAsString()), me);
        }

        HybridPlayerController ctrl = pilot.getController();
        String decision = cmd.has("decision") ? cmd.get("decision").getAsString() : "priority";
        JsonObject result = new JsonObject();
        switch (decision) {
            case "priority" -> {
                List<SpellAbility> chosen = ctrl.chooseSpellAbilityToPlay();
                result.addProperty("play", chosen == null || chosen.isEmpty() ? "pass" : chosen.get(0).getHostCard().getName());
            }
            case "attack" -> {
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_DECLARE_ATTACKERS, me);
                Combat combat = new Combat(me);
                game.getPhaseHandler().setCombat(combat);
                ctrl.declareAttackers(me, combat);
                JsonArray attackers = new JsonArray();
                for (Card a : combat.getAttackers()) {
                    attackers.add(a.getName() + " -> " + combat.getDefenderByAttacker(a).getName());
                }
                result.add("attackers", attackers);
            }
            case "block" -> {
                List<Card> attackers = place(game, opp, cmd, "attackers", ZoneType.Battlefield);
                game.getAction().checkStaticAbilities();
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_DECLARE_BLOCKERS, opp);
                Combat combat = new Combat(opp);
                for (Card a : attackers) {
                    a.setSickness(false);
                    combat.addAttacker(a, me);
                }
                game.getPhaseHandler().setCombat(combat);
                ctrl.declareBlockers(me, combat);
                JsonArray blocks = new JsonArray();
                for (Card b : combat.getAllBlockers()) {
                    blocks.add(b.getName() + " -> " + combat.getAttackersBlockedBy(b).get(0).getName());
                }
                result.add("blocks", blocks);
            }
            case "combat_trigger" -> {
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_BEGIN, me);
                game.getPhaseHandler().setCombat(new Combat(me));
                game.getTriggerHandler().resetActiveTriggers();
                game.getTriggerHandler().runTrigger(forge.game.trigger.TriggerType.Phase,
                        forge.game.ability.AbilityKey.mapFromPlayer(me), false);
                game.getStack().addAllTriggeredAbilitiesToStack();
                game.getStack().resolveStack();
                JsonArray stack = new JsonArray();
                for (forge.game.spellability.SpellAbilityStackInstance si : game.getStack()) {
                    stack.add(si.getSourceCard().getName());
                }
                result.add("stack", stack);
            }
            case "tutor" -> {
                Card tutorCard = Card.fromPaperCard(BridgeMain.lookupCard("Demonic Tutor"), me);
                SpellAbility tutorSa = tutorCard.getFirstSpellAbility();
                tutorSa.setActivatingPlayer(me);
                CardCollection lib = new CardCollection(me.getCardsIn(ZoneType.Library));
                Card picked = ctrl.chooseSingleCardForZoneChange(ZoneType.Hand, List.of(ZoneType.Library), tutorSa,
                        lib, null, "Search your library for a card", false, me);
                result.addProperty("picked", picked != null ? picked.getName() : "");
            }
            case "number" -> {
                int v = ctrl.chooseNumber(null, "Choose X", cmd.get("min").getAsInt(), cmd.get("max").getAsInt());
                result.addProperty("value", v);
            }
            case "cast_and_resolve" -> {
                SpellAbility prev = null;
                for (JsonElement e : cmd.getAsJsonArray("cast")) {
                    String name = e.getAsString();
                    Card card = me.getCardsIn(ZoneType.Hand).stream().filter(c -> c.getName().equals(name)).findFirst()
                            .orElseThrow(() -> new IllegalArgumentException("no " + name + " in hand"));
                    SpellAbility sa = card.getFirstSpellAbility();
                    sa.setActivatingPlayer(me);
                    if (sa.usesTargeting()) {
                        if (prev != null) {
                            sa.getTargets().add(prev);
                        } else {
                            sa.getTargets().add(opp);
                        }
                    }
                    Card onStack = game.getAction().moveToStack(card, sa);
                    sa.setHostCard(onStack);
                    game.getStack().add(sa);
                    game.getTriggerHandler().runWaitingTriggers();
                    game.getStack().addAllTriggeredAbilitiesToStack();
                    prev = sa;
                }
                int guard = 0;
                while (!game.getStack().isEmpty() && guard++ < 30) {
                    game.getStack().resolveStack();
                    game.getAction().checkStateEffects(true);
                    game.getStack().addAllTriggeredAbilitiesToStack();
                }
                JsonArray hand = new JsonArray();
                me.getCardsIn(ZoneType.Hand).forEach(c -> hand.add(c.getName()));
                result.add("hand", hand);
                result.addProperty("extra_turns", game.getPhaseHandler().getExtraTurnForPlayer(me));
            }
            default -> throw new IllegalArgumentException("unknown hybrid decision " + decision);
        }
        result.add("hybrid", ctrl.stats.toJson());
        result.add("disagreements", ctrl.stats.disagreementLog.deepCopy());
        result.addProperty("llm_calls", ctrl.getLlmController().getLlmCalls());
        result.add("search", ctrl.getSearchController().stats.toJson());
        JsonObject res = new JsonObject();
        res.addProperty("kind", "probe_result");
        res.add("result", result);
        return res;
    }

    private static List<Card> place(Game game, Player p, JsonObject cmd, String key, ZoneType zone) {
        if (!cmd.has(key)) {
            return new ArrayList<>();
        }
        return placeArray(game, p, cmd.getAsJsonArray(key), zone);
    }

    private static List<Card> placeArray(Game game, Player p, JsonArray arr, ZoneType zone) {
        List<Card> out = new ArrayList<>();
        for (JsonElement el : arr) {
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
