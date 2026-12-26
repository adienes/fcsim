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
import forge.game.phase.PhaseHandler;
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
 *     cards also go in "library" (top first), "graveyard", "their_battlefield" and "their_hand"; then the creatures in
 *     "combat_damage", if any, deal combat damage to the opponent. Result: what was played, the sources of what resolved
 *     in order, the pilot's seat as a game's record has it ("tracked"), and each player's zones (with "combat_damage": the extra turns owed to the pilot and the opponent's life).
 *   - "turn": the pilot's turn goes on from "phase" as in a game, priority and all, until the phase "until" (default: the turn
 *     is over). Result: the zones, and what was decided for the pilot without a question ("unasked");
 *   - "respond": the opponent's hand, lands, enters the battlefield on their turn, and the pilot takes priority before each
 *     trigger resolves; after the first, the opponent casts "their_spell", if one is named. Result: what resolved, in order;
 *   - "state": the state as the pilot is shown it;
 *   - "rounds": turns begin as "turns" lists them, [seat, extra?] each, with a round cap of "max_rounds". Result: the
 *     round after each turn, and whether the cap ended the game;
 *   - "damage": the first battlefield card attacks the opponent, every creature on their battlefield blocks it, and the
 *     pilot divides its combat damage. Result: what each blocker (by name) and the player ("player") are assigned.
 * Every result also counts the decisions handed to Forge's AI ("ai_fallbacks").
 */
final class BridgeProbe {
    private BridgeProbe() {}

    static JsonObject run(JsonObject cmd, BridgeProtocol protocol) {
        String kind = cmd.get("probe").getAsString();
        if ("copy_after_elimination".equals(kind)) {
            return copyAfterElimination(cmd);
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
        LlmLobbyPlayer pilot = new LlmLobbyPlayer("Probe", Collections.emptySet(), protocol, 0);
        List<RegisteredPlayer> players = new ArrayList<>();
        // the pilot and one opponent, or "opponents" of them with the pilot at the place "seat"
        int opponents = cmd.has("opponents") ? cmd.get("opponents").getAsInt() : 1;
        int seat = cmd.has("seat") ? cmd.get("seat").getAsInt() : 0;
        for (int i = 1; i <= opponents; i++) {
            players.add(new RegisteredPlayer(new Deck()).setPlayer(new LobbyPlayerAi(i == 1 ? "Opponent" : "Opponent " + i, null)));
        }
        players.add(seat, new RegisteredPlayer(new Deck()).setPlayer(pilot));
        GameRules rules = new GameRules(GameType.Constructed);
        Game game = new Game(players, rules, new Match(rules, players, "probe"));
        Player me = game.getPlayers().get(seat);
        game.setAge(GameStage.Play);
        game.getPhaseHandler().devModeSet(PhaseType.MAIN1, me);

        Player them = game.getPlayers().get((seat + 1) % game.getPlayers().size());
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
            case "face_down_exile" -> {
                // the "exile" cards go to the pilot's exile face down; those in "may_look" the pilot may look at.
                // Result: each player's view of the pilot's exile
                List<Card> exiled = place(game, me, cmd, "exile", ZoneType.Exile);
                java.util.Set<String> mayLook = new java.util.HashSet<>();
                if (cmd.has("may_look")) cmd.getAsJsonArray("may_look").forEach(e -> mayLook.add(e.getAsString()));
                for (Card c : exiled) {
                    c.turnFaceDown(true);
                    if (mayLook.contains(c.getName(c.getState(forge.card.CardStateName.Original)))) {
                        c.addMayLookAt(game.getNextTimestamp(), List.of(me));
                    }
                }
                for (Player viewer : List.of(me, them)) {
                    JsonObject seen = StateSerializer.serialize(game, viewer, 0);
                    for (var pe : seen.getAsJsonArray("players")) {
                        JsonObject po = pe.getAsJsonObject();
                        if (po.get("name").getAsString().equals(me.getName())) {
                            res.add(viewer == me ? "pilot_sees" : "opponent_sees", po.has("exile") ? po.get("exile") : new JsonArray());
                        }
                    }
                }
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
                GameTracker tracker = new GameTracker(game, 1000);
                game.subscribeToEvents(tracker);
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
                // "combat_damage": then each of these creatures deals combat damage equal to its power to the opponent, as
                // the combat damage step deals it, and what that triggers resolves (Surge to Victory's copies).
                if (cmd.has("combat_damage")) {
                    game.getPhaseHandler().devModeSet(PhaseType.COMBAT_DAMAGE, me);
                    forge.game.card.CardDamageTable damage = new forge.game.card.CardDamageTable();
                    for (JsonElement e : cmd.getAsJsonArray("combat_damage")) {
                        Card c = me.getCardsIn(ZoneType.Battlefield).stream().filter(x -> x.getName().equals(e.getAsString()))
                                .findFirst().orElseThrow(() -> new IllegalArgumentException("no " + e.getAsString() + " in play"));
                        damage.put(c, them, c.getNetPower());
                    }
                    game.getAction().dealDamage(true, damage, new forge.game.card.CardDamageTable(),
                            new forge.game.GameEntityCounterTable(), null);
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
                    res.addProperty("extra_turns", game.getPhaseHandler().getExtraTurnForPlayer(me));
                    res.addProperty("their_life", them.getLife());
                }
                res.add("tracked", tracker.toJson().getAsJsonArray("seats").get(0));
                res.add("played", played);
                res.add("resolved", resolved);
                res.add("zones", zones(me));
                res.add("their_zones", zones(them));
                res.addProperty("stack_left", game.getStack().size());
            }
            case "turn" -> {
                for (Card c : battlefield) {
                    c.setSickness(false);
                }
                game.getTriggerHandler().resetActiveTriggers();
                PhaseHandler phases = game.getPhaseHandler();
                PhaseType until = cmd.has("until") ? PhaseType.valueOf(cmd.get("until").getAsString()) : null;
                int turn = phases.getTurn();
                phases.onStackResolved(); // the players have priority
                for (int step = 0; step < 20000 && !game.isGameOver() && phases.getTurn() == turn && phases.isPlayerTurn(me) && phases.getPhase() != until; step++) {
                    phases.mainLoopStep();
                }
                ctrl.ask.seat.addTo(res);
                res.add("zones", zones(me));
                res.add("their_zones", zones(them));
                res.addProperty("mana_pool", me.getManaPool().totalMana());
                res.addProperty("over", game.isGameOver());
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
            }
            case "state" -> res.add("result", StateSerializer.serialize(game, me, 0));
            case "respond" -> {
                game.getPhaseHandler().devModeSet(PhaseType.MAIN1, them);
                game.getTriggerHandler().resetActiveTriggers();
                for (Card land : new ArrayList<>(them.getCardsIn(ZoneType.Hand))) {
                    game.getAction().moveToPlay(land, them, null, forge.game.ability.AbilityKey.newMap());
                }
                JsonArray resolved = new JsonArray();
                boolean cast = !cmd.has("their_spell");
                while (resolved.size() < 2000) {
                    game.getTriggerHandler().runWaitingTriggers();
                    game.getStack().addAllTriggeredAbilitiesToStack();
                    if (resolved.size() == 1 && !cast) {
                        cast = true;
                        Card spell = placeArray(game, them, cmd.getAsJsonArray("their_spell"), ZoneType.Hand).get(0);
                        SpellAbility sa = spell.getFirstSpellAbility();
                        sa.setActivatingPlayer(them);
                        sa.setHostCard(game.getAction().moveToStack(spell, sa));
                        game.getStack().add(sa);
                    }
                    if (game.getStack().isEmpty()) {
                        break;
                    }
                    ctrl.chooseSpellAbilityToPlay();
                    resolved.add(game.getStack().peek().getSourceCard().getName());
                    game.getStack().resolveStack();
                    game.getAction().checkStateEffects(true);
                }
                res.add("resolved", resolved);
            }
            case "rounds" -> {
                GameTracker tracker = new GameTracker(game, cmd.get("max_rounds").getAsInt());
                JsonArray rounds = new JsonArray();
                for (JsonElement e : cmd.getAsJsonArray("turns")) {
                    Player p = game.getPlayers().get(e.getAsJsonArray().get(0).getAsInt());
                    p.setExtraTurn(e.getAsJsonArray().get(1).getAsBoolean());
                    tracker.onTurnBegan(new forge.game.event.GameEventTurnBegan(p.getView(), rounds.size() + 1));
                    rounds.add(StateSerializer.serialize(game, me, 0).get("round").getAsInt());
                }
                res.add("result", rounds);
                res.addProperty("capped", game.isGameOver());
            }
            case "damage" -> {
                Card attacker = battlefield.get(0);
                attacker.setSickness(false);
                Combat combat = new Combat(me);
                game.getPhaseHandler().devModeSet(PhaseType.COMBAT_DAMAGE, me);
                game.getPhaseHandler().setCombat(combat);
                combat.addAttacker(attacker, them);
                forge.game.card.CardCollection blockers = new forge.game.card.CardCollection(them.getCreaturesInPlay());
                for (Card b : blockers) {
                    combat.addBlocker(attacker, b);
                }
                Map<Card, Integer> split = ctrl.assignCombatDamage(attacker, blockers, blockers,
                        attacker.getNetCombatDamage(), them, false);
                JsonObject got = new JsonObject();
                split.forEach((who, n) -> got.addProperty(who == null ? "player" : who.getName(), n));
                res.add("result", got);
            }
            default -> throw new IllegalArgumentException("unknown probe " + probe);
        }
        res.addProperty("ai_fallbacks", ctrl.ask.seat.fallbacks());
        return res;
    }

    /**
     * A copy of the game, after a player has left a three-player game, in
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
